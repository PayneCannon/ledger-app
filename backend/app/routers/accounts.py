from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, AppSetting, Transaction
from app.schemas import AccountCreate, AccountUpdate, BaselineBatchUpdate, CashCountRequest
from app.services.ledger import (
    compute_account_balances,
    compute_single_account_balance,
    get_baseline_date,
)

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


@router.get("")
def list_accounts(db: Session = Depends(get_db)):
    items = compute_account_balances(db)
    baseline = get_baseline_date(db)
    twd_liquid = sum(
        a["current_balance"]
        for a in items
        if a["is_active"]
        and a["currency"] == "TWD"
        and a["account_type"] in ("cash", "bank", "ewallet")
    )
    twd_credit_card = sum(
        a["current_balance"]
        for a in items
        if a["is_active"] and a["currency"] == "TWD" and a["account_type"] == "credit_card"
    )
    return {
        "baseline_date": baseline.isoformat(),
        "accounts": items,
        "summary": {
            "twd_liquid_total": round(twd_liquid, 2),
            "twd_credit_card_total": round(twd_credit_card, 2),
            "twd_net_cash_after_cards": round(twd_liquid + twd_credit_card, 2),
        },
    }


@router.post("")
def create_account(payload: AccountCreate, db: Session = Depends(get_db)):
    exists = db.scalar(select(Account).where(Account.name == payload.name.strip()))
    if exists:
        raise HTTPException(status_code=400, detail="帳戶名稱已存在")
    baseline = payload.opening_date or get_baseline_date(db)
    acc = Account(
        name=payload.name.strip(),
        account_type=payload.account_type,
        currency=payload.currency.upper(),
        opening_balance=payload.opening_balance,
        opening_date=baseline,
        is_active=payload.is_active,
    )
    db.add(acc)
    db.commit()
    db.refresh(acc)
    return compute_single_account_balance(db, acc.id)


@router.put("/{account_id}")
def update_account(account_id: int, payload: AccountUpdate, db: Session = Depends(get_db)):
    acc = db.get(Account, account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="找不到帳戶")
    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        cleaned = data["name"].strip()
        if not cleaned:
            raise HTTPException(status_code=400, detail="帳戶名稱不可為空")
        dup = db.scalar(select(Account).where(Account.id != account_id, Account.name == cleaned))
        if dup:
            raise HTTPException(status_code=400, detail="帳戶名稱已存在")
        data["name"] = cleaned
    for k, v in data.items():
        setattr(acc, k, v)
    db.commit()
    return compute_single_account_balance(db, acc.id)


@router.put("/baseline/batch")
def batch_update_baseline(payload: BaselineBatchUpdate, db: Session = Depends(get_db)):
    setting = db.get(AppSetting, "baseline_date")
    if setting is None:
        setting = AppSetting(key="baseline_date", value=payload.baseline_date.isoformat())
        db.add(setting)
    else:
        setting.value = payload.baseline_date.isoformat()

    for item in payload.items:
        acc = db.get(Account, item.account_id)
        if not acc:
            continue
        acc.opening_balance = float(item.opening_balance)
        acc.opening_date = payload.baseline_date
        if item.is_active is not None:
            acc.is_active = item.is_active

    db.commit()
    return list_accounts(db)


@router.post("/{account_id}/cash-count")
def cash_count_reconcile(account_id: int, payload: CashCountRequest, db: Session = Depends(get_db)):
    acc_info = compute_single_account_balance(db, account_id)
    if not acc_info:
        raise HTTPException(status_code=404, detail="找不到帳戶")

    book_balance = float(acc_info["current_balance"])
    actual_balance = float(payload.actual_balance)
    diff = round(actual_balance - book_balance, 2)

    if abs(diff) < 0.01:
        return {
            "adjusted": False,
            "diff": 0.0,
            "book_balance": book_balance,
            "actual_balance": actual_balance,
            "account": acc_info,
            "message": "實盤金額與帳面一致，不需產生盤差紀錄。",
        }

    counted_at = payload.counted_at or datetime.now().replace(microsecond=0)
    extra = f" — {payload.note.strip()}" if payload.note and payload.note.strip() else ""
    note_text = f"現金盤點校正（實盤 {actual_balance:,.0f} / 帳面 {book_balance:,.0f}）{extra}"

    tx = Transaction(
        occurred_at=counted_at,
        tx_type="balance_adjust",
        account_id=account_id,
        amount=diff,
        currency=acc_info["currency"],
        note=note_text,
        is_reconciled=True,
        source="cash_count",
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)

    updated_acc = compute_single_account_balance(db, account_id)
    return {
        "adjusted": True,
        "diff": diff,
        "book_balance": book_balance,
        "actual_balance": actual_balance,
        "transaction_id": tx.id,
        "account": updated_acc,
        "message": f"已建立現金盤差紀錄（{diff:+,.0f}），帳戶餘額已對齊至 {actual_balance:,.0f}。",
    }


class AccountReconcileRequest(BaseModel):
    is_reconciled: bool = True
    up_to_date: Optional[date] = None


class BatchAccountReconcileRequest(BaseModel):
    account_ids: list[int]
    is_reconciled: bool = True
    up_to_date: Optional[date] = None


@router.post("/reconcile/batch")
def batch_reconcile_accounts(payload: BatchAccountReconcileRequest, db: Session = Depends(get_db)):
    if not payload.account_ids:
        return {"updated_count": 0, "account_count": 0, "is_reconciled": payload.is_reconciled}
    cutoff = payload.up_to_date or date.today()
    cutoff_dt = datetime(cutoff.year, cutoff.month, cutoff.day, 23, 59, 59)

    rows = list(
        db.scalars(
            select(Transaction).where(
                or_(
                    Transaction.account_id.in_(payload.account_ids),
                    Transaction.to_account_id.in_(payload.account_ids),
                ),
                Transaction.occurred_at <= cutoff_dt,
                Transaction.is_reconciled.is_(not payload.is_reconciled),
            )
        ).all()
    )
    for tx in rows:
        tx.is_reconciled = payload.is_reconciled
    db.commit()
    return {
        "updated_count": len(rows),
        "account_count": len(payload.account_ids),
        "is_reconciled": payload.is_reconciled,
        "up_to_date": cutoff.isoformat(),
    }


@router.post("/{account_id}/reconcile")
def reconcile_account(account_id: int, payload: AccountReconcileRequest, db: Session = Depends(get_db)):
    acc = db.get(Account, account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="找不到帳戶")
    cutoff = payload.up_to_date or date.today()
    cutoff_dt = datetime(cutoff.year, cutoff.month, cutoff.day, 23, 59, 59)

    rows = list(
        db.scalars(
            select(Transaction).where(
                or_(Transaction.account_id == account_id, Transaction.to_account_id == account_id),
                Transaction.occurred_at <= cutoff_dt,
                Transaction.is_reconciled.is_(not payload.is_reconciled),
            )
        ).all()
    )
    for tx in rows:
        tx.is_reconciled = payload.is_reconciled
    db.commit()

    updated_acc = compute_single_account_balance(db, account_id)
    action_label = "標記為已對帳" if payload.is_reconciled else "取消對帳勾選"
    return {
        "account_id": account_id,
        "account_name": acc.name,
        "is_reconciled": payload.is_reconciled,
        "updated_count": len(rows),
        "up_to_date": cutoff.isoformat(),
        "account": updated_acc,
        "message": f"已將「{acc.name}」截至 {cutoff.isoformat()} 的 {len(rows)} 筆明細{action_label}。",
    }
