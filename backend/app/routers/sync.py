import asyncio
import secrets
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import SyncLog
from app.services.invoice_ocr import decode_any_invoice_image_bytes
from app.services.invoice_qr import parse_tw_einvoice_qrs
from app.services.telegram_sync import (
    analyze_decoded_invoice,
    commit_invoice_record,
    get_sync_config,
    save_sync_config,
    sync_from_gas,
    test_sync_connection,
)
from app.services.text_parser import commit_parsed_action, parse_quick_message

router = APIRouter(prefix="/api/sync", tags=["sync"])


class SyncConfigUpdate(BaseModel):
    tg_bot_token: Optional[str] = None
    tg_user_id: Optional[str] = None
    gas_webhook_url: Optional[str] = None
    gas_sync_secret: Optional[str] = None
    auto_sync_on_startup: Optional[bool] = None
    auto_sync_interval_sec: Optional[int] = None


class QuickTextRequest(BaseModel):
    text: str


class ManualQRParseRequest(BaseModel):
    left_qr: str
    right_qr: Optional[str] = ""
    caption: Optional[str] = ""


class InvoiceCommitRequest(BaseModel):
    invoice_no: str
    invoice_date: str
    amount: float
    account_id: int
    category_id: Optional[int] = None
    note: str
    advance_group: Optional[str] = None
    invoice_kind: str = "einvoice_qr"
    buyer_ban: Optional[str] = None
    seller_ban: Optional[str] = None


@router.get("/config")
def read_sync_config(db: Session = Depends(get_db)):
    return get_sync_config(db, mask_secrets=True)


@router.put("/config")
def update_sync_config(payload: SyncConfigUpdate, db: Session = Depends(get_db)):
    return save_sync_config(db, payload.model_dump(exclude_unset=True))


@router.post("/generate-secret")
def generate_sync_secret():
    return {"secret": secrets.token_urlsafe(24)}


@router.post("/test")
def test_connection(db: Session = Depends(get_db)):
    return test_sync_connection(db)


@router.post("/run")
def run_sync(db: Session = Depends(get_db)):
    try:
        return sync_from_gas(db)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"同步連線異常：{exc}")


@router.get("/logs")
def list_sync_logs(limit: int = Query(default=30, ge=1, le=200), db: Session = Depends(get_db)):
    logs = list(
        db.scalars(select(SyncLog).order_by(SyncLog.synced_at.desc(), SyncLog.id.desc()).limit(limit)).all()
    )
    return {
        "items": [
            {
                "id": l.id,
                "synced_at": l.synced_at.isoformat(),
                "source": l.source,
                "external_id": l.external_id,
                "raw_input": l.raw_input,
                "status": l.status,
                "summary": l.summary,
                "created_tx_ids": l.created_tx_ids,
                "error_message": l.error_message,
            }
            for l in logs
        ]
    }


@router.post("/quick-parse")
def quick_parse_preview(payload: QuickTextRequest, db: Session = Depends(get_db)):
    try:
        return parse_quick_message(db, payload.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/quick-commit")
def quick_parse_commit(payload: QuickTextRequest, db: Session = Depends(get_db)):
    try:
        parsed = parse_quick_message(db, payload.text)
        res = commit_parsed_action(db, parsed, source="web_quick")
        db.add(
            SyncLog(
                source="web_quick",
                raw_input=payload.text.strip(),
                status="ok",
                summary=res["summary"],
                created_tx_ids=",".join(str(i) for i in res["created_tx_ids"]),
            )
        )
        db.commit()
        return {"parsed": parsed, **res}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/invoice/scan")
async def scan_invoice_photo(
    file: UploadFile = File(...),
    caption: str = Form(default=""),
    db: Session = Depends(get_db),
):
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="請上傳有效的發票圖片檔")
    try:
        decoded = await asyncio.to_thread(decode_any_invoice_image_bytes, content)
        return analyze_decoded_invoice(db, decoded, caption=caption)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/invoice/parse-qr")
def parse_invoice_qr_text(payload: ManualQRParseRequest, db: Session = Depends(get_db)):
    qrs = [payload.left_qr]
    if payload.right_qr and payload.right_qr.strip():
        qrs.append(payload.right_qr)
    try:
        decoded = parse_tw_einvoice_qrs(qrs)
        return analyze_decoded_invoice(db, decoded, caption=payload.caption or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/invoice/commit")
def commit_scanned_invoice(payload: InvoiceCommitRequest, db: Session = Depends(get_db)):
    try:
        return commit_invoice_record(
            db=db,
            invoice_no=payload.invoice_no,
            invoice_date=payload.invoice_date,
            amount=payload.amount,
            account_id=payload.account_id,
            category_id=payload.category_id,
            note=payload.note,
            advance_group=payload.advance_group,
            source="web_invoice",
            invoice_kind=payload.invoice_kind,
            buyer_ban=payload.buyer_ban,
            seller_ban=payload.seller_ban,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
