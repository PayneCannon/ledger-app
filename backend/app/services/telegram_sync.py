"""Local Telegram + Google Apps Script (Scheme B) sync service and invoice commit workflow."""
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, AdvanceItem, AdvanceSettlement, AppSetting, SyncLog, Transaction
from app.services.invoice_lottery import format_invoice_no, normalize_invoice_no, upsert_invoice_meta
from app.services.invoice_ocr import decode_any_invoice_image_bytes
from app.services.invoice_qr import parse_tw_einvoice_qrs
from app.services.text_parser import (
    _load_accounts,
    commit_parsed_action,
    match_account,
    parse_quick_message,
    suggest_category_for_text,
)

logger = logging.getLogger("ledger.sync")

UNDO_MAX_AGE_HOURS = 48
TELEGRAM_UNDOABLE_SOURCES = ("tg_text", "tg_photo")
PROCESSED_SYNC_STATUSES = ("ok", "duplicate", "undone", "rejected", "error")


class TransientSyncError(RuntimeError):
    """Retryable network/upstream error where the cloud inbox row should be retained for the next sync."""


def _is_transient_sync_error(exc: Exception) -> bool:
    if isinstance(exc, TransientSyncError):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code if exc.response is not None else 0
        return status in (408, 429) or status >= 500
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError, ConnectionError, TimeoutError)):
        return True
    return False

SYNC_SETTING_KEYS = (
    "tg_bot_token",
    "tg_user_id",
    "gas_webhook_url",
    "gas_sync_secret",
    "auto_sync_on_startup",
    "auto_sync_interval_sec",
)


def get_sync_config(db: Session, mask_secrets: bool = False) -> dict[str, Any]:
    raw: dict[str, str] = {}
    for k in SYNC_SETTING_KEYS:
        row = db.get(AppSetting, k)
        raw[k] = row.value if row else ""

    def _mask(s: str) -> str:
        if not s:
            return ""
        if len(s) <= 8:
            return "****"
        return s[:4] + "****" + s[-4:]

    return {
        "tg_bot_token": _mask(raw["tg_bot_token"]) if mask_secrets else raw["tg_bot_token"],
        "has_tg_bot_token": bool(raw["tg_bot_token"]),
        "tg_user_id": raw["tg_user_id"],
        "gas_webhook_url": raw["gas_webhook_url"],
        "gas_sync_secret": _mask(raw["gas_sync_secret"]) if mask_secrets else raw["gas_sync_secret"],
        "has_gas_sync_secret": bool(raw["gas_sync_secret"]),
        "auto_sync_on_startup": raw["auto_sync_on_startup"] != "false",
        "auto_sync_interval_sec": int(raw["auto_sync_interval_sec"] or "0"),
    }


def save_sync_config(db: Session, updates: dict[str, Any]) -> dict[str, Any]:
    for k in SYNC_SETTING_KEYS:
        if k not in updates or updates[k] is None:
            continue
        val = updates[k]
        # Skip masked placeholders so users can update other fields without re-typing secrets
        if k in ("tg_bot_token", "gas_sync_secret") and isinstance(val, str) and "****" in val:
            continue
        if isinstance(val, bool):
            str_val = "true" if val else "false"
        else:
            str_val = str(val).strip()

        row = db.get(AppSetting, k)
        if row is None:
            db.add(AppSetting(key=k, value=str_val))
        else:
            row.value = str_val
    db.commit()
    return get_sync_config(db, mask_secrets=True)


def _extract_caption_hints(
    db: Session,
    caption: str,
    allow_amount: bool = False,
) -> dict[str, Any]:
    """Parse optional caption attached to an invoice photo, e.g. '國旅', '墊學校 國旅', or '便當 120 現金'."""
    accounts_by_name = _load_accounts(db)
    default_cash = accounts_by_name.get("現金") or next(iter(accounts_by_name.values()), None)

    chosen_acc: Optional[Account] = None
    advance_group: Optional[str] = None
    caption_amount: Optional[float] = None
    extra_notes: list[str] = []

    norm = re.sub(r"line\s+pay", "linepay", (caption or "").strip(), flags=re.IGNORECASE)
    for tok in norm.split():
        m_adv = re.match(r"^(?:代墊|墊)(.+)$", tok)
        if m_adv and advance_group is None:
            advance_group = m_adv.group(1).strip()
            continue
        acc = match_account(tok, accounts_by_name)
        if acc and chosen_acc is None:
            chosen_acc = acc
            continue
        if allow_amount and caption_amount is None:
            # 1. Standalone amount token: 120, $120, NT$120, 120元, 120.5 (never matches 7-11, 85度C, 50嵐)
            m_amt = re.match(r"^(?:NT\$|\$)?(\d{1,6}(?:\.\d{1,2})?)(?:元|塊)?$", tok, flags=re.IGNORECASE)
            if m_amt:
                val = float(m_amt.group(1))
                if 0 < val <= 1_000_000:
                    caption_amount = round(val, 2)
                    continue
            # 2. Chinese item + trailing amount without space: e.g. 便當120, 咖啡85元
            m_zh_amt = re.match(
                r"^([\u4e00-\u9fff]+)(?:NT\$|\$)?(\d{1,6}(?:\.\d{1,2})?)(?:元|塊)?$",
                tok,
                flags=re.IGNORECASE,
            )
            if m_zh_amt:
                val = float(m_zh_amt.group(2))
                if 0 < val <= 1_000_000:
                    caption_amount = round(val, 2)
                    extra_notes.append(m_zh_amt.group(1))
                    continue
        extra_notes.append(tok)

    chosen_acc = chosen_acc or default_cash
    return {
        "account": chosen_acc,
        "advance_group": advance_group,
        "caption_amount": caption_amount,
        "extra_note": " ".join(extra_notes).strip(),
    }


def analyze_decoded_invoice(
    db: Session,
    decoded: dict[str, Any],
    caption: str = "",
) -> dict[str, Any]:
    """Enrich a decoded Taiwan e-invoice or traditional OCR invoice with duplicate check & suggestions."""
    invoice_no = normalize_invoice_no(decoded["invoice_no"]) or decoded["invoice_no"].strip().upper()
    existing_tx = db.scalar(select(Transaction).where(Transaction.invoice_no == invoice_no))

    invoice_kind = decoded.get("invoice_kind") or "einvoice_qr"
    hints = _extract_caption_hints(db, caption, allow_amount=(invoice_kind == "traditional_ocr"))
    acc: Optional[Account] = hints["account"]
    advance_group: Optional[str] = hints["advance_group"]

    total_amount = float(decoded.get("total_amount") or 0)
    warnings = list(decoded.get("ocr_warnings") or [])

    if invoice_kind == "traditional_ocr":
        if hints["caption_amount"] is not None:
            total_amount = hints["caption_amount"]
            # Clear OCR amount-missing/estimation warnings since user explicitly provided amount in caption
            warnings = [w for w in warnings if "金額" not in w]
            warnings.append(f"已採用附註金額 NT${total_amount:,.0f}。")
        # Option 3: prefer user's caption note directly instead of polluting with generic placeholder
        text_for_cat = hints["extra_note"] or decoded.get("summary_note", "")
        combined_note = hints["extra_note"] if hints["extra_note"] else decoded.get("summary_note", f"傳統發票 {invoice_no}")
    else:
        text_for_cat = f"{decoded['summary_note']} {hints['extra_note']}".strip()
        note_parts = [decoded["summary_note"]]
        if hints["extra_note"]:
            note_parts.append(hints["extra_note"])
        combined_note = " · ".join(p for p in note_parts if p)

    suggested_cat = suggest_category_for_text(db, text_for_cat, "expense")

    return {
        **decoded,
        "invoice_no": invoice_no,
        "total_amount": total_amount,
        "invoice_kind": invoice_kind,
        "ocr_engine": decoded.get("ocr_engine"),
        "ocr_raw_text": decoded.get("ocr_raw_text", ""),
        "ocr_warnings": warnings,
        "is_duplicate": existing_tx is not None,
        "duplicate_tx_id": existing_tx.id if existing_tx else None,
        "suggested_account_id": acc.id if acc else None,
        "suggested_account_name": acc.name if acc else "現金",
        "suggested_category_id": suggested_cat.id if suggested_cat else None,
        "suggested_category_label": (
            f"{suggested_cat.parent_name}/{suggested_cat.name}" if suggested_cat else "未分類"
        ),
        "advance_group": advance_group,
        "suggested_note": combined_note,
    }


def commit_invoice_record(
    db: Session,
    invoice_no: str,
    invoice_date: str,
    amount: float,
    account_id: int,
    category_id: Optional[int],
    note: str,
    advance_group: Optional[str] = None,
    source: str = "web_invoice",
    invoice_kind: str = "einvoice_qr",
    buyer_ban: Optional[str] = None,
    seller_ban: Optional[str] = None,
    external_id: Optional[str] = None,
) -> dict[str, Any]:
    norm_no = normalize_invoice_no(invoice_no) or invoice_no.strip().upper()
    existing = db.scalar(select(Transaction).where(Transaction.invoice_no == norm_no))
    if existing:
        return {
            "status": "duplicate",
            "duplicate_tx_id": existing.id,
            "created_tx_ids": [],
            "summary": f"發票 {norm_no} 已存在於帳本（交易 #{existing.id}），已略過避免重複入帳。",
        }

    acc = db.get(Account, account_id)
    if not acc:
        raise ValueError("找不到指定帳戶")

    occurred_at = f"{invoice_date}T12:00:00"
    if advance_group and advance_group.strip():
        parsed = {
            "action": "advance",
            "occurred_at": occurred_at,
            "account_id": acc.id,
            "account_name": acc.name,
            "counterparty_group": advance_group.strip(),
            "counterparty_name": advance_group.strip(),
            "amount": round(float(amount), 2),
            "currency": acc.currency,
            "invoice_no": norm_no,
            "note": note,
            "preview": f"發票代墊：{norm_no} NT${amount:,.0f}（{advance_group.strip()} / {acc.name}）· {note}",
        }
    else:
        parsed = {
            "action": "expense",
            "occurred_at": occurred_at,
            "account_id": acc.id,
            "account_name": acc.name,
            "category_id": category_id,
            "amount": round(float(amount), 2),
            "currency": acc.currency,
            "invoice_no": norm_no,
            "note": note,
            "preview": f"紙本發票：{norm_no} NT${amount:,.0f}（{acc.name}）· {note}",
        }

    res = commit_parsed_action(db, parsed, source=source)
    if res["created_tx_ids"]:
        upsert_invoice_meta(
            db,
            tx_id=res["created_tx_ids"][0],
            invoice_no=norm_no,
            invoice_kind=invoice_kind,
            buyer_ban=buyer_ban,
            seller_ban=seller_ban,
        )
    db.add(
        SyncLog(
            source=source,
            external_id=external_id or norm_no,
            raw_input=note,
            status="ok",
            summary=res["summary"],
            created_tx_ids=",".join(str(i) for i in res["created_tx_ids"]),
        )
    )
    db.commit()
    return {"status": "ok", **res}


def _tg_send_message(
    client: httpx.Client,
    bot_token: str,
    chat_id: str,
    text: str,
    undo_tx_ids: Optional[list[int]] = None,
) -> None:
    if not bot_token or not chat_id:
        return
    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    if undo_tx_ids:
        id_str = ",".join(str(i) for i in undo_tx_ids)
        payload["reply_markup"] = {
            "inline_keyboard": [
                [{"text": "❌ 撤銷這筆入帳", "callback_data": f"undo:{id_str}"}]
            ]
        }
    try:
        client.post(f"https://api.telegram.org/bot{bot_token}/sendMessage", json=payload, timeout=15)
    except Exception as exc:
        logger.warning("Telegram sendMessage 失敗：%s", exc)


def _tg_download_photo_bytes(client: httpx.Client, bot_token: str, file_id: str) -> bytes:
    r = client.get(
        f"https://api.telegram.org/bot{bot_token}/getFile",
        params={"file_id": file_id},
        timeout=15,
    )
    r.raise_for_status()
    info = r.json()
    if not info.get("ok"):
        raise ValueError(f"Telegram getFile 失敗：{info}")
    file_path = info["result"]["file_path"]
    img_r = client.get(f"https://api.telegram.org/file/bot{bot_token}/{file_path}", timeout=30)
    img_r.raise_for_status()
    return img_r.content


def _get_undoable_tx_ids(db: Session, max_age_hours: int = UNDO_MAX_AGE_HOURS) -> set[int]:
    """Return transaction IDs created via Telegram within the allowed undo window."""
    cutoff = datetime.now() - timedelta(hours=max_age_hours)
    rows = db.scalars(
        select(SyncLog.created_tx_ids).where(
            SyncLog.source.in_(TELEGRAM_UNDOABLE_SOURCES),
            SyncLog.status == "ok",
            SyncLog.synced_at >= cutoff,
            SyncLog.created_tx_ids.is_not(None),
        )
    ).all()
    allowed: set[int] = set()
    for raw in rows:
        if not raw:
            continue
        for part in raw.split(","):
            part = part.strip()
            if part.isdigit():
                allowed.add(int(part))
    return allowed


def _undo_transactions(
    db: Session,
    tx_ids: list[int],
    max_age_hours: int = UNDO_MAX_AGE_HOURS,
) -> dict[str, Any]:
    unique_ids: list[int] = []
    seen: set[int] = set()
    for tid in tx_ids:
        if tid not in seen:
            seen.add(tid)
            unique_ids.append(tid)

    if not unique_ids:
        return {
            "deleted_ids": [],
            "rejected_ids": [],
            "message": "撤銷請求未包含有效的交易編號。",
        }

    allowed_ids = _get_undoable_tx_ids(db, max_age_hours=max_age_hours)
    eligible_ids = [tid for tid in unique_ids if tid in allowed_ids]
    not_allowed_ids = [tid for tid in unique_ids if tid not in allowed_ids]
    settled_blocked_ids: list[int] = []

    deleted_ids: list[int] = []
    for tid in eligible_ids:
        tx = db.get(Transaction, tid)
        if not tx:
            continue
        linked = list(db.scalars(select(AdvanceItem).where(AdvanceItem.source_tx_id == tid)).all())
        has_settled_adv = any(
            item.settled_amount > 0.01
            or db.scalar(
                select(AdvanceSettlement.id)
                .where(AdvanceSettlement.advance_item_id == item.id)
                .limit(1)
            )
            is not None
            for item in linked
        )
        if has_settled_adv:
            settled_blocked_ids.append(tid)
            continue
        for item in linked:
            db.delete(item)
        db.delete(tx)
        deleted_ids.append(tid)

    rejected_ids = not_allowed_ids + settled_blocked_ids

    if deleted_ids:
        db.commit()

    if not deleted_ids and settled_blocked_ids and not not_allowed_ids:
        msg = (
            f"拒絕撤銷：交易 #{', #'.join(str(i) for i in settled_blocked_ids)} "
            "關聯的代墊項目已有核銷紀錄，請先刪除對應的「代墊收回」交易後再處理。"
        )
    elif not eligible_ids:
        msg = (
            f"拒絕撤銷：僅允許撤銷最近 {max_age_hours} 小時內由 Telegram 建立的交易"
            f"（已略過 #{', #'.join(str(i) for i in not_allowed_ids)}）。"
        )
    elif not deleted_ids and not rejected_ids:
        msg = "找不到可撤銷的交易（可能先前已刪除）。"
    elif rejected_ids:
        parts = []
        if deleted_ids:
            parts.append(f"已撤銷刪除 {len(deleted_ids)} 筆交易（#{', #'.join(str(i) for i in deleted_ids)}）")
        if settled_blocked_ids:
            parts.append(
                f"已拒絕 {len(settled_blocked_ids)} 筆已有核銷紀錄的代墊交易"
                f"（#{', #'.join(str(i) for i in settled_blocked_ids)}）"
            )
        if not_allowed_ids:
            parts.append(
                f"已拒絕 {len(not_allowed_ids)} 筆非近 {max_age_hours} 小時 Telegram 交易"
                f"（#{', #'.join(str(i) for i in not_allowed_ids)}）"
            )
        msg = "；".join(parts) + "。"
    else:
        msg = f"已撤銷刪除 {len(deleted_ids)} 筆交易（#{', #'.join(str(i) for i in deleted_ids)}）。"

    return {
        "deleted_ids": deleted_ids,
        "rejected_ids": rejected_ids,
        "message": msg,
    }


def test_sync_connection(db: Session) -> dict[str, Any]:
    cfg = get_sync_config(db, mask_secrets=False)
    result: dict[str, Any] = {
        "telegram": {"ok": False, "detail": "尚未設定 Bot Token"},
        "gas": {"ok": False, "detail": "尚未設定 GAS 網址或密鑰"},
    }
    with httpx.Client(follow_redirects=True, timeout=15) as client:
        if cfg["tg_bot_token"]:
            try:
                r = client.get(f"https://api.telegram.org/bot{cfg['tg_bot_token']}/getMe")
                j = r.json()
                if j.get("ok"):
                    bot_user = j["result"].get("username", "")
                    result["telegram"] = {"ok": True, "detail": f"連線成功：@{bot_user}"}
                else:
                    result["telegram"] = {"ok": False, "detail": f"驗證失敗：{j.get('description')}"}
            except Exception as exc:
                result["telegram"] = {"ok": False, "detail": str(exc)}

        if cfg["gas_webhook_url"] and cfg["gas_sync_secret"]:
            try:
                r = client.post(
                    cfg["gas_webhook_url"],
                    json={"action": "ping", "token": cfg["gas_sync_secret"]},
                )
                j = r.json()
                if j.get("ok"):
                    result["gas"] = {
                        "ok": True,
                        "detail": f"GAS 暫存信箱連線正常（目前待同步 {j.get('pending_count', 0)} 筆）",
                        "pending_count": j.get("pending_count", 0),
                    }
                else:
                    result["gas"] = {"ok": False, "detail": f"GAS 回傳錯誤：{j.get('error')}"}
            except Exception as exc:
                result["gas"] = {"ok": False, "detail": str(exc)}
    return result


def sync_from_gas(db: Session) -> dict[str, Any]:
    """Pull pending items from GAS temporary inbox, process locally, notify Telegram, and wipe cloud rows."""
    cfg = get_sync_config(db, mask_secrets=False)
    if not cfg["gas_webhook_url"] or not cfg["gas_sync_secret"]:
        raise ValueError("請先設定 GAS 網頁應用程式網址與 Sync Secret。")
    if not cfg["tg_user_id"]:
        raise ValueError("請先設定你的 Telegram User ID 白名單。")

    with httpx.Client(follow_redirects=True, timeout=25) as client:
        pull_resp = client.post(
            cfg["gas_webhook_url"],
            json={"action": "pull", "token": cfg["gas_sync_secret"]},
        )
        pull_resp.raise_for_status()
        payload = pull_resp.json()
        if not payload.get("ok"):
            raise ValueError(f"拉取雲端暫存失敗：{payload.get('error')}")

        items = payload.get("items", [])
        if not items:
            return {"pulled": 0, "processed": 0, "wiped": 0, "results": []}

        ack_ids: list[str] = []
        results: list[dict[str, Any]] = []
        seen_row_ids: set[str] = set()

        for item in items:
            row_id = str(item.get("row_id", "")).strip()
            user_id = str(item.get("user_id", "")).strip()
            kind = str(item.get("kind", "text")).strip()
            text = str(item.get("text", "")).strip()
            file_id = str(item.get("file_id", "")).strip()
            received_at_str = str(item.get("received_at", "")).strip()

            # Double whitelist check on local PC
            if user_id != str(cfg["tg_user_id"]).strip():
                if row_id:
                    ack_ids.append(row_id)
                continue

            # Idempotency check: skip rows already processed (e.g. previous commit succeeded but ack failed)
            if row_id:
                if row_id in seen_row_ids:
                    ack_ids.append(row_id)
                    continue
                seen_row_ids.add(row_id)
                existing_log = db.scalar(
                    select(SyncLog).where(
                        SyncLog.external_id == row_id,
                        SyncLog.status.in_(PROCESSED_SYNC_STATUSES),
                    )
                )
                if existing_log is not None:
                    ack_ids.append(row_id)
                    results.append(
                        {
                            "row_id": row_id,
                            "status": "duplicate",
                            "summary": f"略過重複同步列（row_id={row_id} 已處理）",
                        }
                    )
                    continue

            try:
                occurred_at = (
                    datetime.fromisoformat(received_at_str.replace("Z", "+00:00"))
                    .astimezone()
                    .replace(tzinfo=None, microsecond=0)
                    if received_at_str
                    else datetime.now().replace(microsecond=0)
                )
            except Exception:
                occurred_at = datetime.now().replace(microsecond=0)

            try:
                if kind == "callback" and text.startswith("undo:"):
                    id_list = [int(x) for x in text[5:].split(",") if x.strip().isdigit()]
                    undo_res = _undo_transactions(db, id_list)
                    msg = undo_res["message"]
                    log_status = "undone" if undo_res["deleted_ids"] else "rejected"
                    db.add(
                        SyncLog(
                            source="tg_callback",
                            external_id=row_id,
                            raw_input=text,
                            status=log_status,
                            summary=msg,
                            created_tx_ids=",".join(str(i) for i in undo_res["deleted_ids"]),
                        )
                    )
                    db.commit()
                    prefix = "↩️" if undo_res["deleted_ids"] else "⚠️"
                    _tg_send_message(client, cfg["tg_bot_token"], user_id, f"{prefix} {msg}")
                    results.append({"row_id": row_id, "status": log_status, "summary": msg})

                elif kind == "photo" and file_id:
                    if not cfg["tg_bot_token"]:
                        raise TransientSyncError("尚未設定 Bot Token，無法向 Telegram 下載發票照片")
                    img_bytes = _tg_download_photo_bytes(client, cfg["tg_bot_token"], file_id)
                    decoded = decode_any_invoice_image_bytes(img_bytes)
                    # img_bytes is discarded immediately after decoding (never saved to disk)
                    del img_bytes

                    analyzed = analyze_decoded_invoice(db, decoded, caption=text)
                    if analyzed["invoice_kind"] == "traditional_ocr" and float(analyzed["total_amount"] or 0) <= 0:
                        raise ValueError(
                            f"傳統發票 OCR 已辨識出字軌 {format_invoice_no(analyzed['invoice_no'])}（{analyzed['invoice_date']}），"
                            "但未能辨識出合計金額。請重拍並在圖片附註寫上金額（例如「便當 120 現金」），或至網頁「＋記一筆」補填入帳。"
                        )

                    res = commit_invoice_record(
                        db=db,
                        invoice_no=analyzed["invoice_no"],
                        invoice_date=analyzed["invoice_date"],
                        amount=analyzed["total_amount"],
                        account_id=analyzed["suggested_account_id"],
                        category_id=analyzed["suggested_category_id"],
                        note=analyzed["suggested_note"],
                        advance_group=analyzed["advance_group"],
                        source="tg_photo",
                        invoice_kind=analyzed["invoice_kind"],
                        buyer_ban=analyzed.get("buyer_ban"),
                        seller_ban=analyzed.get("seller_ban"),
                        external_id=row_id or None,
                    )
                    if res["status"] == "duplicate":
                        if row_id:
                            db.add(
                                SyncLog(
                                    source="tg_photo",
                                    external_id=row_id,
                                    raw_input=text or file_id,
                                    status="duplicate",
                                    summary=res["summary"],
                                )
                            )
                            db.commit()
                        _tg_send_message(client, cfg["tg_bot_token"], user_id, f"⚠️ {res['summary']}")
                    else:
                        is_trad = analyzed["invoice_kind"] == "traditional_ocr"
                        header = (
                            "🧾 傳統發票離線 OCR 辨識並入帳成功！"
                            if is_trad
                            else "✅ 電子發票離線解碼並入帳成功！"
                        )
                        item_lines = "\n".join(
                            f"  • {it['name']} ×{it['qty']} (${it['subtotal']:,.0f})"
                            for it in analyzed["items"][:8]
                        )
                        card = (
                            f"{header}\n"
                            f"字軌：{format_invoice_no(analyzed['invoice_no'])}（{analyzed['invoice_date']}）\n"
                            f"金額：NT${analyzed['total_amount']:,.0f}\n"
                            f"帳戶：{analyzed['suggested_account_name']}\n"
                            f"分類：{analyzed['suggested_category_label']}\n"
                            f"備註：{analyzed['suggested_note']}"
                        )
                        if analyzed.get("buyer_ban"):
                            card += f"\n⚠️ 統編發票（{analyzed['buyer_ban']}）：已自動排除對獎"
                        if analyzed["advance_group"]:
                            card += f"\n代墊對象：{analyzed['advance_group']}"
                        if item_lines:
                            card += f"\n品項明細：\n{item_lines}"
                        if is_trad:
                            card += "\n💡 請核對上方傳統發票字軌與金額；若有誤差可點下方撤銷或至網頁修改。"
                            if analyzed.get("ocr_warnings"):
                                card += "\n註：" + "；".join(analyzed["ocr_warnings"])
                        _tg_send_message(
                            client,
                            cfg["tg_bot_token"],
                            user_id,
                            card,
                            undo_tx_ids=res["created_tx_ids"],
                        )
                    results.append({"row_id": row_id, "status": res["status"], "summary": res["summary"]})

                elif kind == "text" and text:
                    parsed = parse_quick_message(db, text, occurred_at=occurred_at)
                    res = commit_parsed_action(db, parsed, source="tg_text")
                    db.add(
                        SyncLog(
                            source="tg_text",
                            external_id=row_id,
                            raw_input=text,
                            status="ok",
                            summary=res["summary"],
                            created_tx_ids=",".join(str(i) for i in res["created_tx_ids"]),
                        )
                    )
                    db.commit()
                    _tg_send_message(
                        client,
                        cfg["tg_bot_token"],
                        user_id,
                        f"✅ 已本機入帳：\n{res['summary']}",
                        undo_tx_ids=res["created_tx_ids"],
                    )
                    results.append({"row_id": row_id, "status": "ok", "summary": res["summary"]})

                if row_id:
                    ack_ids.append(row_id)

            except Exception as exc:
                err_msg = str(exc)
                if _is_transient_sync_error(exc):
                    logger.warning("暫時性同步錯誤（保留雲端列待下次重試）row_id=%s: %s", row_id, exc)
                    db.add(
                        SyncLog(
                            source=f"tg_{kind}",
                            external_id=row_id,
                            raw_input=text or file_id,
                            status="retry",
                            error_message=err_msg,
                        )
                    )
                    db.commit()
                    results.append({"row_id": row_id, "status": "retry", "summary": err_msg})
                else:
                    logger.warning("解析或處理失敗（已清除雲端列並通知）row_id=%s: %s", row_id, exc)
                    db.add(
                        SyncLog(
                            source=f"tg_{kind}",
                            external_id=row_id,
                            raw_input=text or file_id,
                            status="error",
                            error_message=err_msg,
                        )
                    )
                    db.commit()
                    _tg_send_message(
                        client,
                        cfg["tg_bot_token"],
                        user_id,
                        f"⚠️ 無法自動入帳：「{text or '發票照片'}」\n原因：{err_msg}",
                    )
                    # Ack permanent/parse errors so cloud inbox stays clean; user sees error in Telegram & Web UI
                    if row_id:
                        ack_ids.append(row_id)
                    results.append({"row_id": row_id, "status": "error", "summary": err_msg})

        wiped = 0
        if ack_ids:
            ack_resp = client.post(
                cfg["gas_webhook_url"],
                json={"action": "ack", "token": cfg["gas_sync_secret"], "row_ids": ack_ids},
            )
            ack_resp.raise_for_status()
            wiped = ack_resp.json().get("deleted", len(ack_ids))

        return {
            "pulled": len(items),
            "processed": len(results),
            "wiped": wiped,
            "results": results,
        }
