from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import Account, AdvanceItem, AdvanceSettlement, Category, Transaction
from app.schemas import BatchReconcileRequest, TransactionCreate, TransactionUpdate

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


def _serialize_tx(tx: Transaction) -> dict:
    return {
        "id": tx.id,
        "occurred_at": tx.occurred_at.isoformat(),
        "tx_type": tx.tx_type,
        "account_id": tx.account_id,
        "account_name": tx.account.name if tx.account else None,
        "to_account_id": tx.to_account_id,
        "to_account_name": tx.to_account.name if tx.to_account else None,
        "category_id": tx.category_id,
        "parent_category": tx.category.parent_name if tx.category else None,
        "category_name": tx.category.name if tx.category else None,
        "is_advance_category": bool(tx.category and tx.category.is_advance_related),
        "amount": round(float(tx.amount), 2),
        "currency": tx.currency,
        "to_amount": round(float(tx.to_amount), 2) if tx.to_amount is not None else None,
        "to_currency": tx.to_currency,
        "fx_rate": tx.fx_rate,
        "invoice_no": tx.invoice_no,
        "merchant": tx.merchant,
        "member": tx.member,
        "project": tx.project,
        "note": tx.note,
        "is_reconciled": tx.is_reconciled,
        "is_cross_currency": tx.is_cross_currency,
        "source": tx.source,
    }


def _get_or_create_advance_account(db: Session) -> Account:
    acc = db.scalar(select(Account).where(Account.name == "借出代墊"))
    if acc is None:
        acc = Account(
            name="借出代墊",
            account_type="advance_receivable",
            currency="TWD",
            opening_balance=0.0,
            is_active=True,
            sort_order=60,
        )
        db.add(acc)
        db.flush()
    return acc


@router.get("")
def list_transactions(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    account_id: Optional[int] = Query(default=None),
    category_id: Optional[int] = Query(default=None),
    parent_category: Optional[str] = Query(default=None),
    tx_type: Optional[str] = Query(default=None),
    currency: Optional[str] = Query(default=None),
    keyword: Optional[str] = Query(default=None),
    reconciled: Optional[str] = Query(default=None),  # true | false | all
    exclude_advances: bool = Query(default=False),
    sort_by: str = Query(default="occurred_at"),
    sort_dir: str = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    filters = []
    if start_date:
        filters.append(
            Transaction.occurred_at >= datetime(start_date.year, start_date.month, start_date.day, 0, 0, 0)
        )
    if end_date:
        filters.append(
            Transaction.occurred_at <= datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59)
        )
    if account_id:
        filters.append(
            or_(Transaction.account_id == account_id, Transaction.to_account_id == account_id)
        )
    if category_id:
        filters.append(Transaction.category_id == category_id)
    if parent_category:
        cat_ids = list(
            db.scalars(select(Category.id).where(Category.parent_name == parent_category)).all()
        )
        filters.append(Transaction.category_id.in_(cat_ids if cat_ids else [-1]))
    if tx_type and tx_type != "all":
        filters.append(Transaction.tx_type == tx_type)
    if currency and currency != "ALL":
        filters.append(Transaction.currency == currency)
    if reconciled == "true":
        filters.append(Transaction.is_reconciled.is_(True))
    elif reconciled == "false":
        filters.append(Transaction.is_reconciled.is_(False))
    if exclude_advances:
        adv_cat_ids = list(
            db.scalars(select(Category.id).where(Category.is_advance_related.is_(True))).all()
        )
        if adv_cat_ids:
            filters.append(
                or_(Transaction.category_id.is_(None), ~Transaction.category_id.in_(adv_cat_ids))
            )
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        matching_cats = list(
            db.scalars(
                select(Category.id).where(
                    or_(Category.name.ilike(kw), Category.parent_name.ilike(kw))
                )
            ).all()
        )
        kw_conds = [
            Transaction.note.ilike(kw),
            Transaction.merchant.ilike(kw),
            Transaction.invoice_no.ilike(kw),
            Transaction.project.ilike(kw),
        ]
        if matching_cats:
            kw_conds.append(Transaction.category_id.in_(matching_cats))
        filters.append(or_(*kw_conds))

    # Aggregate summary on full filtered set (especially helpful for Credit Card Reconciliation)
    all_summary_rows = db.execute(
        select(Transaction.tx_type, Transaction.amount, Transaction.is_reconciled, Transaction.account_id, Transaction.to_account_id)
        .where(*filters)
    ).all()

    total_count = len(all_summary_rows)
    expense_sum = 0.0
    income_sum = 0.0
    reconciled_expense = 0.0
    unreconciled_expense = 0.0
    reconciled_count = 0

    for t_type, amt, is_rec, acc_id, to_acc_id in all_summary_rows:
        if is_rec:
            reconciled_count += 1
        if t_type == "expense":
            expense_sum += amt
            if is_rec:
                reconciled_expense += amt
            else:
                unreconciled_expense += amt
        elif t_type == "income":
            income_sum += amt
        elif t_type in ("advance_out", "advance_reimburse"):
            # If filtering by a credit card account, advance paid by that card is still on the card statement
            if account_id and acc_id == account_id:
                expense_sum += amt
                if is_rec:
                    reconciled_expense += amt
                else:
                    unreconciled_expense += amt

    sort_col = Transaction.amount if sort_by == "amount" else Transaction.occurred_at
    order_expr = sort_col.asc() if sort_dir == "asc" else sort_col.desc()

    q = (
        select(Transaction)
        .options(
            joinedload(Transaction.account),
            joinedload(Transaction.to_account),
            joinedload(Transaction.category),
        )
        .where(*filters)
        .order_by(order_expr, Transaction.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list(db.scalars(q).all())

    return {
        "items": [_serialize_tx(tx) for tx in items],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total_count,
            "total_pages": max(1, (total_count + page_size - 1) // page_size),
        },
        "summary": {
            "total_count": total_count,
            "reconciled_count": reconciled_count,
            "expense_sum": round(expense_sum, 2),
            "income_sum": round(income_sum, 2),
            "reconciled_expense_sum": round(reconciled_expense, 2),
            "unreconciled_expense_sum": round(unreconciled_expense, 2),
        },
    }


@router.post("")
def create_transaction(payload: TransactionCreate, db: Session = Depends(get_db)):
    acc = db.get(Account, payload.account_id)
    if not acc:
        raise HTTPException(status_code=400, detail="找不到付款／來源帳戶")

    to_acc = db.get(Account, payload.to_account_id) if payload.to_account_id else None
    created_ids = []

    # Handle split advance transaction: e.g. $1200 total = personal ($300) + advances ($900)
    if payload.advance_splits and len(payload.advance_splits) > 0:
        adv_total = sum(s.amount for s in payload.advance_splits)
        personal_amount = round(payload.amount - adv_total, 2)
        if personal_amount < -0.01:
            raise HTTPException(status_code=400, detail="代墊拆帳總額超過總消費金額")

        if personal_amount > 0.01:
            personal_tx = Transaction(
                occurred_at=payload.occurred_at,
                tx_type=payload.tx_type,
                account_id=acc.id,
                category_id=payload.category_id,
                amount=personal_amount,
                currency=payload.currency or acc.currency,
                invoice_no=payload.invoice_no,
                merchant=payload.merchant,
                member=payload.member,
                project=payload.project,
                note=f"{payload.note or ''}（拆帳自付）".strip(),
                is_reconciled=payload.is_reconciled,
                source="manual_split",
            )
            db.add(personal_tx)
            db.flush()
            created_ids.append(personal_tx.id)

        adv_acc = _get_or_create_advance_account(db)
        for sp in payload.advance_splits:
            split_note = sp.note or payload.note or ""
            adv_tx = Transaction(
                occurred_at=payload.occurred_at,
                tx_type="advance_out",
                account_id=acc.id,
                to_account_id=adv_acc.id,
                amount=round(sp.amount, 2),
                currency=payload.currency or acc.currency,
                to_amount=round(sp.amount, 2),
                to_currency=adv_acc.currency,
                invoice_no=payload.invoice_no,
                merchant=payload.merchant,
                note=f"[代墊:{sp.counterparty_group}/{sp.counterparty_name}] {split_note}".strip(),
                is_reconciled=payload.is_reconciled,
                source="manual_split",
            )
            db.add(adv_tx)
            db.flush()
            created_ids.append(adv_tx.id)

            db.add(
                AdvanceItem(
                    source_tx_id=adv_tx.id,
                    occurred_at=payload.occurred_at,
                    counterparty_group=sp.counterparty_group.strip() or "其他",
                    counterparty_name=sp.counterparty_name.strip() or sp.counterparty_group.strip() or "其他",
                    amount=round(sp.amount, 2),
                    settled_amount=0.0,
                    status="open",
                    note=split_note or None,
                )
            )
        db.commit()
        return {"created_ids": created_ids, "split_count": len(payload.advance_splits)}

    # Standard single transaction
    is_cross = bool(payload.tx_type == "transfer" and to_acc and acc.currency != to_acc.currency)
    to_amount = payload.to_amount
    if payload.tx_type in ("transfer", "advance_out", "advance_reimburse", "advance_settle") and to_acc:
        if to_amount is None and not is_cross:
            to_amount = payload.amount

    tx = Transaction(
        occurred_at=payload.occurred_at,
        tx_type=payload.tx_type,
        account_id=acc.id,
        to_account_id=to_acc.id if to_acc else None,
        category_id=payload.category_id,
        amount=round(payload.amount, 2),
        currency=payload.currency or acc.currency,
        to_amount=round(to_amount, 2) if to_amount is not None else None,
        to_currency=payload.to_currency or (to_acc.currency if to_acc else None),
        fx_rate=payload.fx_rate,
        invoice_no=payload.invoice_no,
        merchant=payload.merchant,
        member=payload.member,
        project=payload.project,
        note=payload.note,
        is_reconciled=payload.is_reconciled,
        is_cross_currency=is_cross,
        source="manual",
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)
    tx_loaded = db.scalar(
        select(Transaction)
        .options(joinedload(Transaction.account), joinedload(Transaction.to_account), joinedload(Transaction.category))
        .where(Transaction.id == tx.id)
    )
    return _serialize_tx(tx_loaded)


@router.put("/{tx_id}")
def update_transaction(tx_id: int, payload: TransactionUpdate, db: Session = Depends(get_db)):
    tx = db.get(Transaction, tx_id)
    if not tx:
        raise HTTPException(status_code=404, detail="找不到交易紀錄")
    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(tx, k, v)
    if tx.tx_type == "transfer" and tx.to_account_id and tx.to_amount is None and not tx.is_cross_currency:
        tx.to_amount = tx.amount
    db.commit()
    tx_loaded = db.scalar(
        select(Transaction)
        .options(joinedload(Transaction.account), joinedload(Transaction.to_account), joinedload(Transaction.category))
        .where(Transaction.id == tx.id)
    )
    return _serialize_tx(tx_loaded)


@router.patch("/reconcile/batch")
def batch_reconcile(payload: BatchReconcileRequest, db: Session = Depends(get_db)):
    if not payload.transaction_ids:
        return {"updated": 0}
    txs = list(db.scalars(select(Transaction).where(Transaction.id.in_(payload.transaction_ids))).all())
    for tx in txs:
        tx.is_reconciled = payload.is_reconciled
    db.commit()
    return {"updated": len(txs), "is_reconciled": payload.is_reconciled}


@router.delete("/{tx_id}")
def delete_transaction(tx_id: int, db: Session = Depends(get_db)):
    tx = db.get(Transaction, tx_id)
    if not tx:
        raise HTTPException(status_code=404, detail="找不到交易紀錄")
    # Check if linked to advance items (as source advance_out / advance_reimburse tx)
    linked_adv = list(db.scalars(select(AdvanceItem).where(AdvanceItem.source_tx_id == tx_id)).all())
    for item in linked_adv:
        has_settlements = (
            item.settled_amount > 0.01
            or db.scalar(
                select(AdvanceSettlement.id)
                .where(AdvanceSettlement.advance_item_id == item.id)
                .limit(1)
            )
            is not None
        )
        if has_settlements:
            raise HTTPException(
                status_code=400,
                detail="此交易已有核銷紀錄，請先刪除對應的「代墊收回」交易還原核銷後再刪除",
            )
        db.delete(item)

    # Check if linked to advance settlements (as advance_settle tx)
    linked_settlements = list(
        db.scalars(select(AdvanceSettlement).where(AdvanceSettlement.settlement_tx_id == tx_id)).all()
    )
    reverted_advances = 0
    if linked_settlements:
        affected_item_ids = {s.advance_item_id for s in linked_settlements}
        for s in linked_settlements:
            db.delete(s)
        db.flush()
        for adv_id in affected_item_ids:
            adv_item = db.get(AdvanceItem, adv_id)
            if not adv_item:
                continue
            remaining_settled = db.scalar(
                select(func.coalesce(func.sum(AdvanceSettlement.amount), 0.0)).where(
                    AdvanceSettlement.advance_item_id == adv_id
                )
            )
            adv_item.settled_amount = round(float(remaining_settled or 0.0), 2)
            if adv_item.settled_amount <= 0.01:
                adv_item.settled_amount = 0.0
                adv_item.status = "open"
            elif (adv_item.amount - adv_item.settled_amount) <= 0.01:
                adv_item.status = "settled"
            else:
                adv_item.status = "partial"
            reverted_advances += 1

    db.delete(tx)
    db.commit()
    return {"deleted": tx_id, "reverted_advances": reverted_advances}
