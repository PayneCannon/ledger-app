"""Taiwan Uniform Invoice (統一發票) lottery draw fetcher, prize checker, and Telegram notifier."""
import json
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from typing import Any, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import AppSetting, InvoiceDraw, InvoiceMeta, SyncLog, Transaction

MOF_INVOICE_RSS_URL = "https://invoice.etax.nat.gov.tw/invoice.xml"
INVOICE_NO_RE = re.compile(r"^[A-Z]{2}\d{8}$")

PRIZE_TIERS_BY_FIRST_MATCH = {
    8: ("first", "頭獎", 200_000),
    7: ("second", "二獎", 40_000),
    6: ("third", "三獎", 10_000),
    5: ("fourth", "四獎", 4_000),
    4: ("fifth", "五獎", 1_000),
    3: ("sixth", "六獎", 200),
}


def normalize_invoice_no(raw: Optional[str]) -> Optional[str]:
    """Normalize a Taiwan invoice number (e.g. 'ab-12345678' -> 'AB12345678')."""
    if not raw:
        return None
    cleaned = re.sub(r"[\s\-_]+", "", raw.strip().upper())
    if INVOICE_NO_RE.match(cleaned):
        return cleaned
    return None


def format_invoice_no(invoice_no: str) -> str:
    norm = normalize_invoice_no(invoice_no)
    if not norm:
        return invoice_no
    return f"{norm[:2]}-{norm[2:]}"


def period_from_date(dt: date) -> tuple[str, str]:
    """Return (period_code, period_label), e.g. ('11509', '115年09-10月')."""
    roc_year = dt.year - 1911
    start_month = dt.month if dt.month % 2 == 1 else dt.month - 1
    end_month = start_month + 1
    return f"{roc_year:03d}{start_month:02d}", f"{roc_year}年{start_month:02d}-{end_month:02d}月"


def _add_months_day(year: int, month: int, add_months: int, day: int) -> date:
    total = (year * 12 + (month - 1)) + add_months
    y = total // 12
    m = (total % 12) + 1
    return date(y, m, day)


def period_dates_info(period: str) -> dict[str, Any]:
    """Compute date bounds, draw date, and claim window for a 5-digit ROC period code like '11509'."""
    m = re.match(r"^(\d{2,3})(\d{2})$", period.strip())
    if not m:
        raise ValueError(f"無效的發票期別代碼：{period}（範例：11509）")
    roc_year = int(m.group(1))
    start_month = int(m.group(2))
    if start_month not in (1, 3, 5, 7, 9, 11):
        raise ValueError(f"發票期別起始月必須為單數月（01/03/05/07/09/11）：{period}")

    ad_year = roc_year + 1911
    end_month = start_month + 1
    period_code = f"{roc_year:03d}{start_month:02d}"
    period_label = f"{roc_year}年{start_month:02d}-{end_month:02d}月"

    start_dt = date(ad_year, start_month, 1)
    next_period_start = _add_months_day(ad_year, start_month, 2, 1)
    end_dt = next_period_start - timedelta(days=1)

    # Drawn on the 25th of the month following end_month (start_month + 2)
    draw_dt = _add_months_day(ad_year, start_month, 2, 25)
    # Claimable from 6th of month after draw_dt for 3 months (until 5th)
    claim_start = _add_months_day(draw_dt.year, draw_dt.month, 1, 6)
    claim_end = _add_months_day(claim_start.year, claim_start.month, 3, 5)

    return {
        "period": period_code,
        "period_label": period_label,
        "start_date": start_dt,
        "end_date": end_dt,
        "draw_date": draw_dt,
        "claim_start": claim_start,
        "claim_end": claim_end,
    }


def expected_latest_drawn_period(today: Optional[date] = None) -> str:
    """Return the most recent ROC period code whose official draw date (odd-month 25th) has passed."""
    d = today or date.today()
    # Current period's start month (odd)
    cur_odd = d.month if d.month % 2 == 1 else d.month - 1
    # If today is an odd month and day >= 25, the previous bi-monthly period (cur_odd - 2) was drawn today or earlier.
    # Otherwise, the latest drawn period is (cur_odd - 4) when odd month day < 25, or (cur_odd - 2) when even month.
    if d.month % 2 == 1 and d.day < 25:
        drawn_start = _add_months_day(d.year, cur_odd, -4, 1)
    else:
        drawn_start = _add_months_day(d.year, cur_odd, -2, 1)
    code, _ = period_from_date(drawn_start)
    return code


def parse_mof_rss_xml(xml_text: str) -> list[dict[str, Any]]:
    """Parse MOF official Uniform Invoice RSS feed into normalized draw dicts."""
    root = ET.fromstring(xml_text)
    draws: list[dict[str, Any]] = []

    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc_raw = (item.findtext("description") or "").strip()

        period_code: Optional[str] = None
        m_link = re.search(r"ETW183W2_(\d{4,5})", link)
        if m_link:
            raw_p = m_link.group(1)
            period_code = raw_p.zfill(5)
        else:
            m_title = re.search(r"(\d{2,3})\s*年\s*(\d{1,2})\s*[~～\-]\s*(\d{1,2})\s*月", title)
            if m_title:
                period_code = f"{int(m_title.group(1)):03d}{int(m_title.group(2)):02d}"

        if not period_code:
            continue

        # Strip HTML tags to plain lines
        plain = re.sub(r"</p\s*>|<br\s*/?>", "\n", desc_raw, flags=re.IGNORECASE)
        plain = re.sub(r"<[^>]+>", "", plain)

        m_special = re.search(r"特別獎[：:\s]*(\d{8})", plain)
        m_grand = re.search(r"(?<!特)特獎[：:\s]*(\d{8})", plain)
        m_first = re.search(r"頭獎[：:\s]*([^\n]+)", plain)
        m_add6 = re.search(r"增開六獎[：:\s]*([^\n]+)", plain)

        if not (m_special and m_grand and m_first):
            continue

        first_prizes = re.findall(r"\d{8}", m_first.group(1))
        if not first_prizes:
            continue

        additional_sixth = re.findall(r"\d{3}", m_add6.group(1)) if m_add6 else []

        try:
            info = period_dates_info(period_code)
        except ValueError:
            continue

        draws.append(
            {
                "period": info["period"],
                "period_label": info["period_label"],
                "special_prize": m_special.group(1),
                "grand_prize": m_grand.group(1),
                "first_prizes": first_prizes,
                "additional_sixth": additional_sixth,
                "claim_start": info["claim_start"],
                "claim_end": info["claim_end"],
                "source": "mof_rss",
                "source_url": link or MOF_INVOICE_RSS_URL,
            }
        )

    draws.sort(key=lambda x: x["period"], reverse=True)
    return draws


def evaluate_invoice_prize(invoice_no: str, draw: InvoiceDraw) -> dict[str, Any]:
    """Evaluate a paper invoice against a single InvoiceDraw (returns highest matching tier)."""
    norm = normalize_invoice_no(invoice_no)
    if not norm:
        return {
            "won": False,
            "prize_tier": None,
            "prize_name": None,
            "prize_amount": 0,
            "matched_suffix": None,
        }

    num = norm[2:]  # 8 digits

    if draw.special_prize and num == draw.special_prize.strip():
        return {
            "won": True,
            "prize_tier": "special",
            "prize_name": "特別獎",
            "prize_amount": 10_000_000,
            "matched_suffix": num,
        }

    if draw.grand_prize and num == draw.grand_prize.strip():
        return {
            "won": True,
            "prize_tier": "grand",
            "prize_name": "特獎",
            "prize_amount": 2_000_000,
            "matched_suffix": num,
        }

    try:
        first_prizes: list[str] = json.loads(draw.first_prizes_json or "[]")
    except Exception:
        first_prizes = []

    best_match_len = 0
    for fp in first_prizes:
        fp_s = str(fp).strip()
        if len(fp_s) != 8:
            continue
        for match_len in range(8, 2, -1):
            if num[-match_len:] == fp_s[-match_len:]:
                if match_len > best_match_len:
                    best_match_len = match_len
                break

    if best_match_len >= 3:
        tier, name, amount = PRIZE_TIERS_BY_FIRST_MATCH[best_match_len]
        return {
            "won": True,
            "prize_tier": tier,
            "prize_name": name,
            "prize_amount": amount,
            "matched_suffix": num[-best_match_len:],
        }

    try:
        add_sixth: list[str] = json.loads(draw.additional_sixth_json or "[]")
    except Exception:
        add_sixth = []

    for s3 in add_sixth:
        s3_s = str(s3).strip()
        if len(s3_s) == 3 and num[-3:] == s3_s:
            return {
                "won": True,
                "prize_tier": "additional_sixth",
                "prize_name": "增開六獎",
                "prize_amount": 200,
                "matched_suffix": num[-3:],
            }

    return {
        "won": False,
        "prize_tier": None,
        "prize_name": None,
        "prize_amount": 0,
        "matched_suffix": None,
    }


def _serialize_draw(draw: InvoiceDraw, today: Optional[date] = None) -> dict[str, Any]:
    d = today or date.today()
    info = period_dates_info(draw.period)
    claim_start = draw.claim_start or info["claim_start"]
    claim_end = draw.claim_end or info["claim_end"]
    days_left = (claim_end - d).days if claim_end else None

    try:
        first_prizes = json.loads(draw.first_prizes_json or "[]")
    except Exception:
        first_prizes = []
    try:
        add_sixth = json.loads(draw.additional_sixth_json or "[]")
    except Exception:
        add_sixth = []

    return {
        "period": draw.period,
        "period_label": draw.period_label,
        "special_prize": draw.special_prize,
        "grand_prize": draw.grand_prize,
        "first_prizes": first_prizes,
        "additional_sixth": add_sixth,
        "draw_date": info["draw_date"].isoformat(),
        "claim_start": claim_start.isoformat() if claim_start else None,
        "claim_end": claim_end.isoformat() if claim_end else None,
        "days_left_to_claim": days_left,
        "is_expired": bool(days_left is not None and days_left < 0),
        "source": draw.source,
        "source_url": draw.source_url,
        "fetched_at": draw.fetched_at.isoformat() if draw.fetched_at else None,
        "notified_at": draw.notified_at.isoformat() if draw.notified_at else None,
    }


def _set_app_setting(db: Session, key: str, value: str) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def fetch_and_store_mof_draws(
    db: Session,
    mark_past_periods_notified: bool = True,
) -> dict[str, Any]:
    """Fetch official MOF Uniform Invoice RSS and upsert into local SQLite."""
    with httpx.Client(follow_redirects=True, timeout=15) as client:
        resp = client.get(
            MOF_INVOICE_RSS_URL,
            headers={"User-Agent": "PersonalLedgerApp/2.0 (Local Invoice Checker)"},
        )
        resp.raise_for_status()
        xml_text = resp.text

    parsed_draws = parse_mof_rss_xml(xml_text)
    if not parsed_draws:
        raise ValueError("從財政部 RSS 未解析出有效的開獎號碼，請稍後重試或改用手動輸入。")

    latest_expected = expected_latest_drawn_period()
    had_any_draws_before = db.scalar(select(InvoiceDraw.period).limit(1)) is not None
    new_periods: list[str] = []
    updated_periods: list[str] = []
    now = datetime.now()

    for d in parsed_draws:
        existing = db.get(InvoiceDraw, d["period"])
        if existing is None:
            # On initial seeding, avoid spamming old historical periods; only leave the latest period un-notified.
            should_pre_mark = mark_past_periods_notified and (
                d["period"] < latest_expected and not had_any_draws_before
            )
            row = InvoiceDraw(
                period=d["period"],
                period_label=d["period_label"],
                special_prize=d["special_prize"],
                grand_prize=d["grand_prize"],
                first_prizes_json=json.dumps(d["first_prizes"], ensure_ascii=False),
                additional_sixth_json=json.dumps(d["additional_sixth"], ensure_ascii=False),
                claim_start=d["claim_start"],
                claim_end=d["claim_end"],
                source="mof_rss",
                source_url=d["source_url"],
                fetched_at=now,
                notified_at=now if should_pre_mark else None,
            )
            db.add(row)
            new_periods.append(d["period"])
        else:
            existing.period_label = d["period_label"]
            existing.special_prize = d["special_prize"]
            existing.grand_prize = d["grand_prize"]
            existing.first_prizes_json = json.dumps(d["first_prizes"], ensure_ascii=False)
            existing.additional_sixth_json = json.dumps(d["additional_sixth"], ensure_ascii=False)
            existing.claim_start = d["claim_start"]
            existing.claim_end = d["claim_end"]
            existing.source = "mof_rss"
            existing.source_url = d["source_url"]
            existing.fetched_at = now
            updated_periods.append(d["period"])

    _set_app_setting(db, "invoice_rss_last_fetch_at", now.isoformat())
    db.commit()

    return {
        "fetched": len(parsed_draws),
        "new_periods": new_periods,
        "updated_periods": updated_periods,
        "latest_period": parsed_draws[0]["period"],
    }


def upsert_manual_draw(
    db: Session,
    period: str,
    special_prize: str,
    grand_prize: str,
    first_prizes: list[str],
    additional_sixth: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Manually add or update winning numbers for a period (offline fallback)."""
    info = period_dates_info(period)
    sp = re.sub(r"\D", "", special_prize or "")
    gp = re.sub(r"\D", "", grand_prize or "")
    fps = [re.sub(r"\D", "", x) for x in first_prizes if re.sub(r"\D", "", x)]
    add6 = [re.sub(r"\D", "", x) for x in (additional_sixth or []) if re.sub(r"\D", "", x)]

    if len(sp) != 8:
        raise ValueError("特別獎必須為 8 位數字")
    if len(gp) != 8:
        raise ValueError("特獎必須為 8 位數字")
    if not fps or any(len(x) != 8 for x in fps):
        raise ValueError("頭獎必須包含至少 1 組（通常為 3 組）8 位數字")
    if any(len(x) != 3 for x in add6):
        raise ValueError("增開六獎每組必須為 3 位數字")

    now = datetime.now()
    existing = db.get(InvoiceDraw, info["period"])
    if existing is None:
        existing = InvoiceDraw(
            period=info["period"],
            period_label=info["period_label"],
            special_prize=sp,
            grand_prize=gp,
            first_prizes_json=json.dumps(fps, ensure_ascii=False),
            additional_sixth_json=json.dumps(add6, ensure_ascii=False),
            claim_start=info["claim_start"],
            claim_end=info["claim_end"],
            source="manual",
            source_url=None,
            fetched_at=now,
        )
        db.add(existing)
    else:
        existing.period_label = info["period_label"]
        existing.special_prize = sp
        existing.grand_prize = gp
        existing.first_prizes_json = json.dumps(fps, ensure_ascii=False)
        existing.additional_sixth_json = json.dumps(add6, ensure_ascii=False)
        existing.claim_start = info["claim_start"]
        existing.claim_end = info["claim_end"]
        existing.source = "manual"
        existing.fetched_at = now

    db.commit()
    db.refresh(existing)
    return _serialize_draw(existing)


def upsert_invoice_meta(
    db: Session,
    tx_id: int,
    invoice_no: str,
    invoice_kind: str = "einvoice_qr",
    buyer_ban: Optional[str] = None,
    seller_ban: Optional[str] = None,
) -> InvoiceMeta:
    """Create or update InvoiceMeta for a transaction; auto-excludes B2B invoices with buyer_ban."""
    norm = normalize_invoice_no(invoice_no) or invoice_no.strip().upper()
    clean_buyer_ban = (buyer_ban or "").strip()
    if clean_buyer_ban == "00000000":
        clean_buyer_ban = ""
    clean_seller_ban = (seller_ban or "").strip()

    meta = db.scalar(select(InvoiceMeta).where(InvoiceMeta.tx_id == tx_id))
    auto_exclude = bool(clean_buyer_ban)
    if meta is None:
        meta = InvoiceMeta(
            tx_id=tx_id,
            invoice_no=norm,
            invoice_kind=invoice_kind,
            buyer_ban=clean_buyer_ban or None,
            seller_ban=clean_seller_ban or None,
            is_excluded=auto_exclude,
            exclude_reason="統編發票（不可對獎）" if auto_exclude else None,
        )
        db.add(meta)
    else:
        meta.invoice_no = norm
        meta.invoice_kind = invoice_kind
        meta.buyer_ban = clean_buyer_ban or meta.buyer_ban
        meta.seller_ban = clean_seller_ban or meta.seller_ban
        if auto_exclude and not meta.is_excluded:
            meta.is_excluded = True
            meta.exclude_reason = "統編發票（不可對獎）"
    db.flush()
    return meta


def update_invoice_meta_flags(
    db: Session,
    tx_id: int,
    is_excluded: Optional[bool] = None,
    exclude_reason: Optional[str] = None,
    is_claimed: Optional[bool] = None,
) -> dict[str, Any]:
    tx = db.get(Transaction, tx_id)
    if not tx or not tx.invoice_no:
        raise ValueError("找不到含有發票號碼的交易紀錄")

    norm = normalize_invoice_no(tx.invoice_no)
    if not norm:
        raise ValueError(f"交易 #{tx_id} 的發票號碼格式無效：{tx.invoice_no}")

    meta = db.scalar(select(InvoiceMeta).where(InvoiceMeta.tx_id == tx_id))
    if meta is None:
        meta = InvoiceMeta(
            tx_id=tx_id,
            invoice_no=norm,
            invoice_kind="manual",
        )
        db.add(meta)

    if is_excluded is not None:
        meta.is_excluded = bool(is_excluded)
        if is_excluded:
            meta.exclude_reason = (exclude_reason or "").strip() or "手動排除對獎"
        else:
            meta.exclude_reason = None

    if is_claimed is not None:
        meta.is_claimed = bool(is_claimed)
        meta.claimed_at = datetime.now() if is_claimed else None

    db.commit()
    db.refresh(meta)
    return {
        "tx_id": meta.tx_id,
        "invoice_no": meta.invoice_no,
        "is_excluded": meta.is_excluded,
        "exclude_reason": meta.exclude_reason,
        "is_claimed": meta.is_claimed,
        "claimed_at": meta.claimed_at.isoformat() if meta.claimed_at else None,
    }


def _collect_all_invoice_entries(db: Session) -> list[dict[str, Any]]:
    """Load all transactions with valid Taiwan invoice numbers alongside optional InvoiceMeta."""
    txs = list(
        db.scalars(
            select(Transaction)
            .options(
                joinedload(Transaction.account),
                joinedload(Transaction.category),
                joinedload(Transaction.invoice_meta),
            )
            .where(Transaction.invoice_no.is_not(None), Transaction.invoice_no != "")
            .order_by(Transaction.occurred_at.desc(), Transaction.id.desc())
        ).all()
    )

    entries: list[dict[str, Any]] = []
    for tx in txs:
        norm = normalize_invoice_no(tx.invoice_no)
        if not norm:
            continue
        inv_date = tx.occurred_at.date()
        period_code, period_label = period_from_date(inv_date)
        meta = tx.invoice_meta
        entries.append(
            {
                "tx_id": tx.id,
                "invoice_no": norm,
                "invoice_no_formatted": format_invoice_no(norm),
                "invoice_date": inv_date.isoformat(),
                "period": period_code,
                "period_label": period_label,
                "amount": round(float(tx.amount), 2),
                "currency": tx.currency,
                "tx_type": tx.tx_type,
                "account_name": tx.account.name if tx.account else None,
                "category_label": (
                    f"{tx.category.parent_name}/{tx.category.name}" if tx.category else None
                ),
                "note": tx.note or "",
                "source": tx.source,
                "invoice_kind": meta.invoice_kind if meta else (
                    "einvoice_qr" if tx.source in ("tg_photo", "web_invoice") else "manual"
                ),
                "buyer_ban": meta.buyer_ban if meta else None,
                "is_excluded": bool(meta.is_excluded) if meta else False,
                "exclude_reason": meta.exclude_reason if meta else None,
                "is_claimed": bool(meta.is_claimed) if meta else False,
                "claimed_at": meta.claimed_at.isoformat() if (meta and meta.claimed_at) else None,
            }
        )
    return entries


def _evaluate_entries_for_period(
    entries: list[dict[str, Any]],
    draw: Optional[InvoiceDraw],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    evaluated: list[dict[str, Any]] = []
    eligible_count = 0
    excluded_count = 0
    won_count = 0
    claimed_count = 0
    unclaimed_won_count = 0
    total_prize_amount = 0

    for e in entries:
        item = dict(e)
        if item["is_excluded"]:
            excluded_count += 1
            item.update(
                {
                    "status": "excluded",
                    "won": False,
                    "prize_tier": None,
                    "prize_name": None,
                    "prize_amount": 0,
                    "matched_suffix": None,
                }
            )
        elif draw is None:
            eligible_count += 1
            item.update(
                {
                    "status": "pending",
                    "won": False,
                    "prize_tier": None,
                    "prize_name": None,
                    "prize_amount": 0,
                    "matched_suffix": None,
                }
            )
        else:
            eligible_count += 1
            res = evaluate_invoice_prize(item["invoice_no"], draw)
            item.update(res)
            if res["won"]:
                won_count += 1
                total_prize_amount += res["prize_amount"]
                if item["is_claimed"]:
                    claimed_count += 1
                    item["status"] = "claimed"
                else:
                    unclaimed_won_count += 1
                    item["status"] = "won"
            else:
                item["status"] = "not_won"
        evaluated.append(item)

    # Sort: unclaimed won -> claimed won -> pending -> not_won -> excluded; newest date first within group
    status_order = {"won": 0, "claimed": 1, "pending": 2, "not_won": 3, "excluded": 4}
    evaluated.sort(key=lambda x: (status_order.get(x["status"], 9), -int(x["invoice_date"].replace("-", "")), -x["tx_id"]))

    summary = {
        "invoice_count": len(entries),
        "eligible_count": eligible_count,
        "excluded_count": excluded_count,
        "won_count": won_count,
        "claimed_count": claimed_count,
        "unclaimed_won_count": unclaimed_won_count,
        "total_prize_amount": total_prize_amount,
    }
    return evaluated, summary


def get_lottery_overview(db: Session, period: Optional[str] = None) -> dict[str, Any]:
    """Return full Paper Invoice Lottery Center payload for the frontend."""
    today = date.today()
    draws = list(db.scalars(select(InvoiceDraw).order_by(InvoiceDraw.period.desc())).all())
    draws_by_period = {d.period: d for d in draws}

    all_entries = _collect_all_invoice_entries(db)
    entries_by_period: dict[str, list[dict[str, Any]]] = {}
    for e in all_entries:
        entries_by_period.setdefault(e["period"], []).append(e)

    current_period_code, _ = period_from_date(today)
    latest_drawn_expected = expected_latest_drawn_period(today)

    all_period_codes = sorted(
        set(draws_by_period.keys())
        | set(entries_by_period.keys())
        | {current_period_code, latest_drawn_expected},
        reverse=True,
    )

    periods_summary: list[dict[str, Any]] = []
    total_unclaimed_across_all = 0
    total_unclaimed_amount_across_all = 0

    for p_code in all_period_codes:
        info = period_dates_info(p_code)
        draw = draws_by_period.get(p_code)
        p_entries = entries_by_period.get(p_code, [])
        _, p_sum = _evaluate_entries_for_period(p_entries, draw)

        if draw is not None and p_sum["unclaimed_won_count"] > 0:
            # Only count non-expired unclaimed wins in global badge
            claim_end = draw.claim_end or info["claim_end"]
            if claim_end >= today:
                total_unclaimed_across_all += p_sum["unclaimed_won_count"]
                # Sum unclaimed prize amount
                ev, _ = _evaluate_entries_for_period(p_entries, draw)
                total_unclaimed_amount_across_all += sum(
                    x["prize_amount"] for x in ev if x["status"] == "won"
                )

        periods_summary.append(
            {
                "period": p_code,
                "period_label": info["period_label"],
                "draw_date": info["draw_date"].isoformat(),
                "has_draw": draw is not None,
                "notified_at": draw.notified_at.isoformat() if (draw and draw.notified_at) else None,
                **p_sum,
            }
        )

    # Choose active period
    if period and period in all_period_codes:
        selected_period = period
    elif draws:
        selected_period = draws[0].period
    else:
        selected_period = latest_drawn_expected

    selected_draw = draws_by_period.get(selected_period)
    selected_info = period_dates_info(selected_period)
    selected_entries, selected_summary = _evaluate_entries_for_period(
        entries_by_period.get(selected_period, []),
        selected_draw,
    )

    last_fetch_row = db.get(AppSetting, "invoice_rss_last_fetch_at")

    return {
        "selected_period": selected_period,
        "selected_period_label": selected_info["period_label"],
        "selected_draw_date": selected_info["draw_date"].isoformat(),
        "selected_draw": _serialize_draw(selected_draw, today) if selected_draw else None,
        "selected_summary": selected_summary,
        "invoices": selected_entries,
        "periods": periods_summary,
        "draws": [_serialize_draw(d, today) for d in draws],
        "expected_latest_drawn_period": latest_drawn_expected,
        "last_rss_fetch_at": last_fetch_row.value if last_fetch_row else None,
        "global_unclaimed_count": total_unclaimed_across_all,
        "global_unclaimed_amount": total_unclaimed_amount_across_all,
    }


def _send_telegram_lottery_message(db: Session, text: str) -> bool:
    """Send a Telegram message using saved SyncConfig credentials."""
    from app.services.telegram_sync import _tg_send_message, get_sync_config

    cfg = get_sync_config(db, mask_secrets=False)
    bot_token = cfg.get("tg_bot_token") or ""
    user_id = cfg.get("tg_user_id") or ""
    if not bot_token or not user_id:
        return False

    with httpx.Client(follow_redirects=True, timeout=15) as client:
        _tg_send_message(client, bot_token, user_id, text)
    return True


def build_draw_notification_text(
    draw: InvoiceDraw,
    evaluated_invoices: list[dict[str, Any]],
    summary: dict[str, Any],
) -> str:
    """Format a clear Telegram notification message for a completed draw period."""
    won_items = [x for x in evaluated_invoices if x["won"]]
    info = period_dates_info(draw.period)
    claim_start = (draw.claim_start or info["claim_start"]).isoformat()
    claim_end = (draw.claim_end or info["claim_end"]).isoformat()

    if won_items:
        lines = [
            f"🎉 統一發票開獎完成通知（{draw.period_label}）",
            f"本期對獎：{summary['eligible_count']} 張｜中獎 {summary['won_count']} 張｜總獎金 NT${summary['total_prize_amount']:,}",
        ]
        if summary["excluded_count"] > 0:
            lines.append(f"（已自動排除統編／略過：{summary['excluded_count']} 張）")
        lines.append("")
        lines.append("🏆 中獎紙本發票清單：")
        for w in won_items:
            note_part = f" · {w['note'][:36]}" if w["note"] else ""
            lines.append(
                f"• {w['invoice_no_formatted']}【{w['prize_name']} NT${w['prize_amount']:,}】\n"
                f"  日期：{w['invoice_date']}｜消費 NT${w['amount']:,.0f}{note_part}"
            )
        lines.append("")
        lines.append(f"📅 領獎期限：{claim_start} ～ {claim_end}")
        lines.append("請找出實體紙本證明聯妥善保存，領完後可回記帳網頁標記「已領獎」。")
        return "\n".join(lines)

    lines = [
        f"📋 統一發票開獎完成通知（{draw.period_label}）",
        f"本期已自動完成對獎：共比對 {summary['eligible_count']} 張紙本發票，本次未中獎。",
    ]
    if summary["excluded_count"] > 0:
        lines.append(f"（另有 {summary['excluded_count']} 張統編／略過發票未納入）")
    lines.append(f"開獎流程已確認完成，{draw.period_label} 的紙本發票可放心整理。")
    return "\n".join(lines)


def check_and_notify_latest_draw(
    db: Session,
    force_period: Optional[str] = None,
    force_fetch: bool = False,
    send_telegram: bool = True,
) -> dict[str, Any]:
    """Ensure the latest expected draw is fetched, evaluate it, and notify Telegram once per period."""
    today = date.today()
    target_period = force_period or expected_latest_drawn_period(today)
    draw = db.get(InvoiceDraw, target_period)

    fetched_info: Optional[dict[str, Any]] = None
    if draw is None or force_fetch:
        # Throttle background RSS fetches to at most once every 2 hours if offline / before MOF publishes
        should_fetch = force_fetch
        if not should_fetch:
            last_row = db.get(AppSetting, "invoice_rss_last_fetch_at")
            if not last_row or not last_row.value:
                should_fetch = True
            else:
                try:
                    last_dt = datetime.fromisoformat(last_row.value)
                    should_fetch = (datetime.now() - last_dt) >= timedelta(hours=2)
                except ValueError:
                    should_fetch = True

        if should_fetch:
            try:
                fetched_info = fetch_and_store_mof_draws(db, mark_past_periods_notified=True)
                draw = db.get(InvoiceDraw, target_period)
            except Exception as exc:
                if force_fetch:
                    raise
                return {
                    "period": target_period,
                    "status": "fetch_failed",
                    "detail": str(exc),
                    "notified": False,
                }

    if draw is None:
        return {
            "period": target_period,
            "status": "not_published_yet",
            "detail": f"{target_period} 尚未取得官方開獎號碼",
            "notified": False,
            "fetched": fetched_info,
        }

    # Skip if already notified (unless user explicitly requested a specific period re-notification)
    if draw.notified_at is not None and not force_period:
        return {
            "period": target_period,
            "status": "already_notified",
            "notified_at": draw.notified_at.isoformat(),
            "notified": False,
            "fetched": fetched_info,
        }

    all_entries = _collect_all_invoice_entries(db)
    period_entries = [e for e in all_entries if e["period"] == target_period]
    evaluated, summary = _evaluate_entries_for_period(period_entries, draw)
    msg_text = build_draw_notification_text(draw, evaluated, summary)

    sent = False
    if send_telegram:
        sent = _send_telegram_lottery_message(db, msg_text)

    if sent or not send_telegram:
        draw.notified_at = datetime.now()
        db.add(
            SyncLog(
                source="invoice_lottery",
                external_id=target_period,
                raw_input=draw.period_label,
                status="ok",
                summary=(
                    f"{draw.period_label} 對獎完成：共 {summary['eligible_count']} 張、"
                    f"中獎 {summary['won_count']} 張（NT${summary['total_prize_amount']:,}）"
                    + ("，已推播 Telegram" if sent else "（未設定 Telegram，僅本機完成）")
                ),
            )
        )
        db.commit()

    return {
        "period": target_period,
        "period_label": draw.period_label,
        "status": "notified" if sent else "checked_no_telegram",
        "notified": sent,
        "summary": summary,
        "message": msg_text,
        "fetched": fetched_info,
    }
