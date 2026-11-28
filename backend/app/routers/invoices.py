"""Paper Invoice Lottery Center API endpoints."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.invoice_lottery import (
    check_and_notify_latest_draw,
    fetch_and_store_mof_draws,
    get_lottery_overview,
    update_invoice_meta_flags,
    upsert_manual_draw,
)

router = APIRouter(prefix="/api/invoices", tags=["invoices"])


class ManualDrawRequest(BaseModel):
    period: str
    special_prize: str
    grand_prize: str
    first_prizes: list[str]
    additional_sixth: list[str] = []


class InvoiceMetaPatchRequest(BaseModel):
    is_excluded: Optional[bool] = None
    exclude_reason: Optional[str] = None
    is_claimed: Optional[bool] = None


class NotifyDrawRequest(BaseModel):
    period: Optional[str] = None
    force_fetch: bool = False


@router.get("/lottery")
def read_lottery_overview(
    period: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    return get_lottery_overview(db, period=period)


@router.post("/draws/fetch")
def fetch_mof_draws(db: Session = Depends(get_db)):
    try:
        fetch_res = fetch_and_store_mof_draws(db, mark_past_periods_notified=True)
        # Also trigger notification check if the latest expected period hasn't been notified yet
        notify_res = check_and_notify_latest_draw(db, force_fetch=False, send_telegram=True)
        return {
            **fetch_res,
            "notify": notify_res,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"無法連線至財政部開獎來源：{exc}")


@router.post("/draws/manual")
def save_manual_draw(payload: ManualDrawRequest, db: Session = Depends(get_db)):
    try:
        return upsert_manual_draw(
            db=db,
            period=payload.period,
            special_prize=payload.special_prize,
            grand_prize=payload.grand_prize,
            first_prizes=payload.first_prizes,
            additional_sixth=payload.additional_sixth,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/draws/notify")
def notify_draw_now(payload: NotifyDrawRequest, db: Session = Depends(get_db)):
    try:
        return check_and_notify_latest_draw(
            db=db,
            force_period=payload.period,
            force_fetch=payload.force_fetch,
            send_telegram=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"發送對獎通知失敗：{exc}")


@router.patch("/{tx_id}/meta")
def patch_invoice_meta(
    tx_id: int,
    payload: InvoiceMetaPatchRequest,
    db: Session = Depends(get_db),
):
    try:
        return update_invoice_meta_flags(
            db=db,
            tx_id=tx_id,
            is_excluded=payload.is_excluded,
            exclude_reason=payload.exclude_reason,
            is_claimed=payload.is_claimed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
