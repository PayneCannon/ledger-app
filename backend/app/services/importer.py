import csv
import hashlib
import json
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

import openpyxl
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import MAPPING_PATH, get_default_baseline_date
from app.models import (
    Account,
    AdvanceItem,
    AdvanceSettlement,
    AppSetting,
    Category,
    Transaction,
)

TX_TYPE_MAP = {
    "支出": "expense",
    "收入": "income",
    "转账": "transfer",
    "轉帳": "transfer",
    "借出": "advance_out",
    "报销": "advance_reimburse",
    "報銷": "advance_reimburse",
    "收债": "advance_settle",
    "收債": "advance_settle",
    "余额变更": "balance_adjust",
    "餘額變更": "balance_adjust",
    "负债变更": "liability_adjust",
    "負債變更": "liability_adjust",
    "债权变更": "receivable_adjust",
    "債權變更": "receivable_adjust",
}

ACCOUNT_SORT_PRIORITY = {
    "cash": 10,
    "bank": 20,
    "ewallet": 30,
    "credit_card": 40,
    "investment": 50,
    "advance_receivable": 60,
    "other": 90,
}

ADVANCE_TAG_PATTERNS = [
    re.compile(r"#(?:代付|报销|報銷|收债|收債|借出)\s*[:：]\s*([^#]+)#"),
    re.compile(r"\[(?:代付|报销|報銷|收债|收債|借出)\]\s*([^\s,，;；]+)"),
]


def load_mapping(path: Path = MAPPING_PATH) -> dict[str, Any]:
    data: dict[str, Any] = {
        "accounts": {},
        "account_types": {},
        "account_currencies": {},
        "parent_categories": {},
        "child_categories": {},
        "advance_related_categories": ["代墊費用"],
        "counterparty_aliases": {},
        "counterparty_keywords": {},
    }
    if path.exists():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        for k, v in loaded.items():
            if isinstance(v, dict) and isinstance(data.get(k), dict):
                data[k].update(v)
            else:
                data[k] = v
    local_override = path.with_name("mapping.local.json")
    if local_override.exists():
        loaded_local = json.loads(local_override.read_text(encoding="utf-8"))
        for k, v in loaded_local.items():
            if isinstance(v, dict) and isinstance(data.get(k), dict):
                data[k].update(v)
            else:
                data[k] = v
    return data


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


def _parse_datetime(val: Any) -> Optional[datetime]:
    if isinstance(val, datetime):
        return val.replace(microsecond=0)
    if isinstance(val, date):
        return datetime(val.year, val.month, val.day)
    s = _clean_str(val)
    if not s:
        return None
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d",
    ):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _parse_float(val: Any) -> float:
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = _clean_str(val).replace(",", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_counterparty(
    note: str,
    aliases: dict[str, str],
    keywords: Optional[dict[str, str]] = None,
) -> tuple[str, str]:
    if not note:
        return ("其他", "其他")
    for pat in ADVANCE_TAG_PATTERNS:
        m = pat.search(note)
        if m:
            raw = m.group(1).strip()
            if raw:
                normalized = aliases.get(raw, raw)
                return (normalized, normalized)
    if keywords:
        for kw, group in keywords.items():
            if kw and kw in note:
                return (group, group)
    if "學校" in note or "学校" in note:
        return ("學校", "學校")
    if "公司" in note:
        return ("公司", "公司")
    if "專案" in note or "项目" in note:
        return ("專案", "專案")
    if "代買" in note or "代买" in note:
        return ("代買", "代買")
    return ("其他", "其他")


def _extract_rows_from_xlsx(file_path: Path) -> list[dict[str, Any]]:
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    records: list[dict[str, Any]] = []
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows_iter = ws.iter_rows(values_only=True)
            header = next(rows_iter, None)
            if not header:
                continue
            header_len = len([h for h in header if h is not None])
            is_13_col = header_len <= 13
            for r in rows_iter:
                if not r or not any(v is not None and str(v).strip() != "" for v in r):
                    continue
                rec = _row_to_record(r, is_13_col, fallback_type=sheet_name)
                if rec:
                    records.append(rec)
    finally:
        wb.close()
    return records


def _extract_rows_from_csv(file_path: Path) -> list[dict[str, Any]]:
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5"):
        try:
            text = file_path.read_text(encoding=enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("無法解析檔案編碼，請確認為 UTF-8 或 GB18030 CSV 檔案")

    reader = csv.reader(text.splitlines())
    records: list[dict[str, Any]] = []
    is_13_col = True
    for r in reader:
        if not r or not any(c.strip() for c in r):
            continue
        first = _clean_str(r[0])
        if first in ("交易类型", "交易類型"):
            non_empty = [c.strip() for c in r if c.strip()]
            is_13_col = len(non_empty) <= 13
            continue
        if first in TX_TYPE_MAP:
            rec = _row_to_record(r, is_13_col, fallback_type=first)
            if rec:
                records.append(rec)
    return records


def _row_to_record(r: tuple[Any, ...] | list[Any], is_13_col: bool, fallback_type: str) -> Optional[dict[str, Any]]:
    def get(idx: int) -> Any:
        return r[idx] if idx < len(r) else None

    raw_type = _clean_str(get(0)) or fallback_type
    tx_type = TX_TYPE_MAP.get(raw_type)
    if not tx_type:
        return None

    occurred_at = _parse_datetime(get(1))
    if occurred_at is None:
        return None

    parent_cat = _clean_str(get(2))
    child_cat = _clean_str(get(3))

    if is_13_col:
        acc1 = _clean_str(get(4))
        acc2 = ""
        currency = _clean_str(get(5)) or "TWD"
        amount = _parse_float(get(6))
        member = _clean_str(get(7))
        merchant = _clean_str(get(8))
        project = _clean_str(get(10)) or _clean_str(get(9))
        note = _clean_str(get(12))
    else:
        acc1 = _clean_str(get(4))
        acc2 = _clean_str(get(5))
        currency = _clean_str(get(6)) or "TWD"
        amount = _parse_float(get(7))
        member = _clean_str(get(8))
        merchant = _clean_str(get(9))
        project = _clean_str(get(11)) or _clean_str(get(10))
        note = _clean_str(get(13))

    return {
        "raw_type": raw_type,
        "tx_type": tx_type,
        "occurred_at": occurred_at,
        "parent_cat": parent_cat,
        "child_cat": child_cat,
        "acc1": acc1,
        "acc2": acc2,
        "currency": currency,
        "amount": amount,
        "member": member or None,
        "merchant": merchant or None,
        "project": project or None,
        "note": note or None,
    }


def _get_or_create_account(
    db: Session,
    cache: dict[str, Account],
    raw_name: str,
    row_currency: str,
    mapping: dict[str, Any],
    baseline_date: date,
) -> Optional[Account]:
    if not raw_name:
        return None
    name = mapping.get("accounts", {}).get(raw_name, raw_name)
    if name in cache:
        return cache[name]

    acc = db.scalar(select(Account).where(Account.name == name))
    if acc is None:
        acc_type = mapping.get("account_types", {}).get(name, "other")
        currency = mapping.get("account_currencies", {}).get(name, row_currency or "TWD")
        acc = Account(
            name=name,
            account_type=acc_type,
            currency=currency,
            opening_balance=0.0,
            opening_date=baseline_date,
            is_active=True,
            sort_order=ACCOUNT_SORT_PRIORITY.get(acc_type, 90),
        )
        db.add(acc)
        db.flush()
    cache[name] = acc
    return acc


def _get_or_create_category(
    db: Session,
    cache: dict[tuple[str, str, str], Category],
    raw_parent: str,
    raw_child: str,
    tx_type: str,
    mapping: dict[str, Any],
) -> Optional[Category]:
    if tx_type not in ("expense", "income"):
        return None
    if not raw_parent and not raw_child:
        return None
    parent = mapping.get("parent_categories", {}).get(raw_parent, raw_parent) or "未分類"
    child = mapping.get("child_categories", {}).get(raw_child, raw_child) or parent
    key = (parent, child, tx_type)
    if key in cache:
        return cache[key]

    cat = db.scalar(
        select(Category).where(
            Category.parent_name == parent,
            Category.name == child,
            Category.tx_type == tx_type,
        )
    )
    if cat is None:
        adv_list = set(mapping.get("advance_related_categories", ["代墊費用"]))
        cat = Category(
            parent_name=parent,
            name=child,
            tx_type=tx_type,
            is_advance_related=(child in adv_list),
        )
        db.add(cat)
        db.flush()
    cache[key] = cat
    return cat


def import_suishouji_file(
    db: Session,
    file_path: Path,
    mapping_path: Path = MAPPING_PATH,
) -> dict[str, Any]:
    mapping = load_mapping(mapping_path)
    suffix = file_path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        records = _extract_rows_from_xlsx(file_path)
    elif suffix in (".csv", ".txt"):
        records = _extract_rows_from_csv(file_path)
    else:
        raise ValueError(f"不支援的檔案格式: {suffix}（請使用 .xlsx 或 .csv）")

    # Sort chronologically so FIFO advance settlement matching is deterministic
    records.sort(key=lambda x: (x["occurred_at"], x["tx_type"], x["amount"]))

    # Ensure baseline_date setting exists
    setting = db.get(AppSetting, "baseline_date")
    if setting is None:
        setting = AppSetting(key="baseline_date", value=get_default_baseline_date())
        db.add(setting)
        db.flush()
    baseline_date = date.fromisoformat(setting.value)

    account_cache: dict[str, Account] = {
        a.name: a for a in db.scalars(select(Account)).all()
    }
    category_cache: dict[tuple[str, str, str], Category] = {
        (c.parent_name, c.name, c.tx_type): c for c in db.scalars(select(Category)).all()
    }
    existing_hashes: set[str] = set(
        db.scalars(select(Transaction.import_hash).where(Transaction.import_hash.is_not(None))).all()
    )

    sig_counter: Counter[str] = Counter()
    stats = {
        "total_rows": len(records),
        "inserted": 0,
        "skipped_duplicates": 0,
        "by_type": Counter(),
        "accounts_count": 0,
        "categories_count": 0,
        "advance_items_created": 0,
        "advance_settlements_matched": 0,
        "cross_currency_transfers": 0,
        "min_date": None,
        "max_date": None,
    }

    aliases = mapping.get("counterparty_aliases", {})
    cp_keywords = mapping.get("counterparty_keywords", {})
    new_settle_txs: list[tuple[Transaction, str]] = []

    for rec in records:
        base_sig = "|".join(
            [
                rec["tx_type"],
                rec["occurred_at"].strftime("%Y-%m-%d %H:%M:%S"),
                rec["parent_cat"],
                rec["child_cat"],
                rec["acc1"],
                rec["acc2"],
                rec["currency"],
                f"{rec['amount']:.4f}",
                rec["note"] or "",
            ]
        )
        sig_counter[base_sig] += 1
        full_sig = f"{base_sig}#{sig_counter[base_sig]}"
        imp_hash = hashlib.sha256(full_sig.encode("utf-8")).hexdigest()

        if imp_hash in existing_hashes:
            stats["skipped_duplicates"] += 1
            continue

        acc1 = _get_or_create_account(
            db, account_cache, rec["acc1"], rec["currency"], mapping, baseline_date
        )
        acc2 = _get_or_create_account(
            db, account_cache, rec["acc2"], rec["currency"], mapping, baseline_date
        )
        cat = _get_or_create_category(
            db,
            category_cache,
            rec["parent_cat"],
            rec["child_cat"],
            rec["tx_type"],
            mapping,
        )

        tx_type = rec["tx_type"]
        currency = acc1.currency if acc1 else rec["currency"]
        to_currency = acc2.currency if acc2 else None
        is_cross_currency = bool(
            tx_type == "transfer" and acc1 and acc2 and acc1.currency != acc2.currency
        )
        to_amount = None
        if tx_type in ("transfer", "advance_out", "advance_reimburse", "advance_settle") and acc2:
            if not is_cross_currency:
                to_amount = rec["amount"]
            else:
                stats["cross_currency_transfers"] += 1

        tx = Transaction(
            occurred_at=rec["occurred_at"],
            tx_type=tx_type,
            account_id=acc1.id if acc1 else None,
            to_account_id=acc2.id if acc2 else None,
            category_id=cat.id if cat else None,
            amount=rec["amount"],
            currency=rec["currency"] or currency,
            to_amount=to_amount,
            to_currency=to_currency,
            fx_rate=None,
            merchant=rec["merchant"],
            member=rec["member"],
            project=rec["project"],
            note=rec["note"],
            is_reconciled=False,
            is_cross_currency=is_cross_currency,
            source="suishouji_import",
            import_hash=imp_hash,
        )
        db.add(tx)
        db.flush()
        existing_hashes.add(imp_hash)

        stats["inserted"] += 1
        stats["by_type"][tx_type] += 1

        # Create AdvanceItem for historical 借出 / 报销
        if tx_type in ("advance_out", "advance_reimburse") and rec["amount"] > 0:
            group, person = parse_counterparty(rec["note"] or "", aliases, cp_keywords)
            adv = AdvanceItem(
                source_tx_id=tx.id,
                occurred_at=rec["occurred_at"],
                counterparty_group=group,
                counterparty_name=person,
                amount=rec["amount"],
                settled_amount=0.0,
                status="open",
                note=rec["note"],
            )
            db.add(adv)
            stats["advance_items_created"] += 1

        elif tx_type == "advance_settle" and rec["amount"] > 0:
            group, _ = parse_counterparty(rec["note"] or "", aliases, cp_keywords)
            new_settle_txs.append((tx, group))

    db.flush()

    # Auto-match historical 收债 rows against open AdvanceItems (exact match first, then FIFO)
    for settle_tx, group in new_settle_txs:
        remaining = float(settle_tx.amount)
        if remaining <= 0:
            continue

        candidates = list(
            db.scalars(
                select(AdvanceItem)
                .where(
                    AdvanceItem.status.in_(["open", "partial"]),
                    AdvanceItem.counterparty_group == group,
                    AdvanceItem.occurred_at <= settle_tx.occurred_at,
                )
                .order_by(AdvanceItem.occurred_at.asc(), AdvanceItem.id.asc())
            ).all()
        )
        # Try exact unpaid amount match first
        exact = next(
            (c for c in candidates if abs((c.amount - c.settled_amount) - remaining) < 0.01),
            None,
        )
        ordered = ([exact] + [c for c in candidates if c.id != exact.id]) if exact else candidates

        for item in ordered:
            if remaining <= 0.001:
                break
            unpaid = item.amount - item.settled_amount
            if unpaid <= 0.001:
                continue
            alloc = min(unpaid, remaining)
            item.settled_amount = round(item.settled_amount + alloc, 2)
            item.status = "settled" if (item.amount - item.settled_amount) <= 0.01 else "partial"
            db.add(
                AdvanceSettlement(
                    advance_item_id=item.id,
                    settlement_tx_id=settle_tx.id,
                    amount=round(alloc, 2),
                    settled_at=settle_tx.occurred_at.date(),
                )
            )
            remaining = round(remaining - alloc, 2)
            stats["advance_settlements_matched"] += 1

    db.commit()

    stats["by_type"] = dict(stats["by_type"])
    stats["accounts_count"] = len(account_cache)
    stats["categories_count"] = len(category_cache)
    if records:
        stats["min_date"] = records[0]["occurred_at"].strftime("%Y-%m-%d")
        stats["max_date"] = records[-1]["occurred_at"].strftime("%Y-%m-%d")
    return stats
