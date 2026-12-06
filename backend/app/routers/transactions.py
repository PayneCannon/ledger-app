from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import (
    Account,
    AdvanceItem,
    AdvanceSettlement,
    AssetTrade,
    Category,
    Liability,
    LoanPayment,
    TermDeposit,
    Transaction,
)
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

    acc_cur = (acc.currency or "TWD").strip().upper()
    req_cur = payload.currency.strip().upper() if payload.currency and payload.currency.strip() else acc_cur
    if req_cur != acc_cur:
        raise HTTPException(
            status_code=400,
            detail=f"交易幣別（{req_cur}）與帳戶「{acc.name}」幣別（{acc_cur}）不符；跨幣別換匯請使用「轉帳」類型並指定不同幣別帳戶",
        )

    to_acc = db.get(Account, payload.to_account_id) if payload.to_account_id else None
    if payload.to_account_id and not to_acc:
        raise HTTPException(status_code=400, detail="找不到轉入／目標帳戶")
    req_to_cur: Optional[str] = None
    if to_acc:
        to_acc_cur = (to_acc.currency or "TWD").strip().upper()
        req_to_cur = (
            payload.to_currency.strip().upper()
            if payload.to_currency and payload.to_currency.strip()
            else to_acc_cur
        )
        if req_to_cur != to_acc_cur:
            raise HTTPException(
                status_code=400,
                detail=f"轉入幣別（{req_to_cur}）與轉入帳戶「{to_acc.name}」幣別（{to_acc_cur}）不符",
            )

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
                currency=acc_cur,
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
                currency=acc_cur,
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
    is_cross = bool(payload.tx_type == "transfer" and to_acc and acc_cur != (to_acc.currency or "TWD").strip().upper())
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
        currency=acc_cur,
        to_amount=round(to_amount, 2) if to_amount is not None else None,
        to_currency=req_to_cur,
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


def _find_legacy_loan_payment(db: Session, tx: Transaction) -> Optional[LoanPayment]:
    """Fallback lookup for pre-migration principal balance_adjust rows without principal_tx_id."""
    if tx.source != "loan_payment" or tx.tx_type != "balance_adjust":
        return None
    tx_abs = round(abs(float(tx.amount)), 2)
    candidates = list(
        db.scalars(
            select(LoanPayment)
            .options(joinedload(LoanPayment.liability))
            .where(
                LoanPayment.principal_tx_id.is_(None),
                LoanPayment.payment_date == tx.occurred_at.date(),
            )
        ).all()
    )
    for cand in candidates:
        if abs(float(cand.principal_paid) - tx_abs) <= 0.02 and (
            not cand.liability or (tx.note and cand.liability.name in tx.note)
        ):
            return cand
    return None


def _get_wealth_link_label(db: Session, tx: Transaction) -> Optional[str]:
    """Return Chinese label if tx is linked to AssetTrade, TermDeposit, or LoanPayment."""
    if db.scalar(select(AssetTrade.id).where(AssetTrade.linked_tx_id == tx.id).limit(1)) is not None:
        return "投資交易（AssetTrade）"
    if (
        db.scalar(
            select(TermDeposit.id)
            .where(
                or_(
                    TermDeposit.open_tx_id == tx.id,
                    TermDeposit.redeem_tx_id == tx.id,
                    TermDeposit.interest_tx_id == tx.id,
                )
            )
            .limit(1)
        )
        is not None
    ):
        return "定存單（TermDeposit）"
    if (
        db.scalar(
            select(LoanPayment.id)
            .where(or_(LoanPayment.tx_id == tx.id, LoanPayment.principal_tx_id == tx.id))
            .limit(1)
        )
        is not None
        or _find_legacy_loan_payment(db, tx) is not None
    ):
        return "貸款還款（LoanPayment）"
    return None


@router.put("/{tx_id}")
def update_transaction(tx_id: int, payload: TransactionUpdate, db: Session = Depends(get_db)):
    tx = db.get(Transaction, tx_id)
    if not tx:
        raise HTTPException(status_code=404, detail="找不到交易紀錄")
    data = payload.model_dump(exclude_unset=True)

    # Transactions linked to AssetTrade / TermDeposit / LoanPayment only allow editing `note`
    wealth_link = _get_wealth_link_label(db, tx)
    if wealth_link is not None:
        disallowed = [k for k in data.keys() if k != "note"]
        if disallowed:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"此交易關聯至{wealth_link}，僅允許修改備註（note），"
                    f"禁止修改 {', '.join(disallowed)}；如需調整請至「投資理財」頁處理"
                ),
            )
        if "note" in data:
            tx.note = data["note"]
        db.commit()
        tx_loaded = db.scalar(
            select(Transaction)
            .options(joinedload(Transaction.account), joinedload(Transaction.to_account), joinedload(Transaction.category))
            .where(Transaction.id == tx.id)
        )
        return _serialize_tx(tx_loaded)

    linked_adv = list(db.scalars(select(AdvanceItem).where(AdvanceItem.source_tx_id == tx_id)).all())
    linked_settlements = list(
        db.scalars(select(AdvanceSettlement).where(AdvanceSettlement.settlement_tx_id == tx_id)).all()
    )

    if linked_settlements:
        if "amount" in data and data["amount"] is not None and abs(float(data["amount"]) - float(tx.amount)) > 0.005:
            raise HTTPException(
                status_code=400,
                detail="此交易為代墊核銷收回紀錄，請先刪除還原核銷後再重新核銷，勿直接修改金額",
            )
        if "tx_type" in data and data["tx_type"] != tx.tx_type:
            raise HTTPException(
                status_code=400,
                detail="此交易為代墊核銷收回紀錄，無法變更交易類型",
            )
        # Preserve linked receivable account if UI sends null for non-transfer types
        if "to_account_id" in data and data["to_account_id"] is None:
            data.pop("to_account_id", None)
            data.pop("to_currency", None)
            data.pop("to_amount", None)

    if linked_adv:
        if "tx_type" in data and data["tx_type"] not in ("advance_out", "advance_reimburse"):
            raise HTTPException(
                status_code=400,
                detail="此交易關聯至代墊項目，無法變更為非代墊交易類型",
            )
        if "amount" in data and data["amount"] is not None:
            new_amt = round(float(data["amount"]), 2)
            if new_amt <= 0:
                raise HTTPException(status_code=400, detail="代墊交易金額必須大於 0")
            if len(linked_adv) > 1:
                raise HTTPException(status_code=400, detail="此交易關聯多筆代墊項目，無法直接修改金額")
            adv_item = linked_adv[0]
            if new_amt < adv_item.settled_amount - 0.01:
                raise HTTPException(
                    status_code=400,
                    detail=f"新金額（{new_amt:g}）不可小於已核銷金額（{adv_item.settled_amount:g}）",
                )
        # Preserve linked receivable account if UI sends null for non-transfer types
        if "to_account_id" in data and data["to_account_id"] is None:
            data.pop("to_account_id", None)
            data.pop("to_currency", None)
            data.pop("to_amount", None)

    # Validate account & currency consistency before mutating
    next_acc_id = data["account_id"] if "account_id" in data else tx.account_id
    next_to_acc_id = data["to_account_id"] if "to_account_id" in data else tx.to_account_id
    target_acc = db.get(Account, next_acc_id) if next_acc_id else None
    if next_acc_id and not target_acc:
        raise HTTPException(status_code=400, detail="找不到付款／來源帳戶")
    target_to_acc = db.get(Account, next_to_acc_id) if next_to_acc_id else None
    if next_to_acc_id and not target_to_acc:
        raise HTTPException(status_code=400, detail="找不到轉入／目標帳戶")

    if target_acc:
        acc_cur = (target_acc.currency or "TWD").strip().upper()
        raw_cur = data["currency"] if ("currency" in data and data["currency"]) else tx.currency
        next_cur = (raw_cur or acc_cur).strip().upper()
        if next_cur != acc_cur:
            raise HTTPException(
                status_code=400,
                detail=f"交易幣別（{next_cur}）與帳戶「{target_acc.name}」幣別（{acc_cur}）不符",
            )
        data["currency"] = acc_cur

    if target_to_acc:
        to_acc_cur = (target_to_acc.currency or "TWD").strip().upper()
        raw_to_cur = data["to_currency"] if ("to_currency" in data and data["to_currency"]) else tx.to_currency
        next_to_cur = (raw_to_cur or to_acc_cur).strip().upper()
        if next_to_cur != to_acc_cur:
            raise HTTPException(
                status_code=400,
                detail=f"轉入幣別（{next_to_cur}）與轉入帳戶「{target_to_acc.name}」幣別（{to_acc_cur}）不符",
            )
        data["to_currency"] = to_acc_cur

    for k, v in data.items():
        if k == "amount" and v is not None:
            v = round(float(v), 2)
        elif k == "to_amount" and v is not None:
            v = round(float(v), 2)
        setattr(tx, k, v)

    tx.is_cross_currency = bool(
        target_acc
        and target_to_acc
        and (target_acc.currency or "TWD").strip().upper()
        != (target_to_acc.currency or "TWD").strip().upper()
    )
    if (
        tx.tx_type in ("transfer", "advance_out", "advance_reimburse", "advance_settle")
        and tx.to_account_id
        and not tx.is_cross_currency
    ):
        if "to_amount" not in data or data.get("to_amount") is None or tx.tx_type in ("advance_out", "advance_reimburse"):
            tx.to_amount = round(float(tx.amount), 2)

    # Sync linked AdvanceItem(s) after validating
    if linked_adv:
        if "amount" in data and data["amount"] is not None:
            adv_item = linked_adv[0]
            adv_item.amount = round(float(tx.amount), 2)
            if adv_item.settled_amount <= 0.01:
                adv_item.settled_amount = 0.0
                adv_item.status = "open"
            elif (adv_item.amount - adv_item.settled_amount) <= 0.01:
                adv_item.status = "settled"
            else:
                adv_item.status = "partial"
        if "occurred_at" in data and data["occurred_at"] is not None:
            for item in linked_adv:
                item.occurred_at = tx.occurred_at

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

    # Prevent deleting cash transactions linked to an AssetTrade directly from ledger list
    linked_trade = db.scalar(select(AssetTrade).where(AssetTrade.linked_tx_id == tx_id).limit(1))
    if linked_trade is not None:
        raise HTTPException(
            status_code=400,
            detail="此交易關聯至投資交易紀錄，請至「投資理財」頁刪除該筆投資交易（系統會同步刪除關聯現金流水）",
        )

    # Prevent deleting cash transactions linked to a TermDeposit directly from ledger list
    linked_deposit = db.scalar(
        select(TermDeposit)
        .where(
            or_(
                TermDeposit.open_tx_id == tx_id,
                TermDeposit.redeem_tx_id == tx_id,
                TermDeposit.interest_tx_id == tx_id,
            )
        )
        .limit(1)
    )
    if linked_deposit is not None:
        raise HTTPException(
            status_code=400,
            detail="此交易關聯至定存單紀錄，請至「投資理財 → 定存」頁刪除該筆定存單（系統會同步清除關聯流水）",
        )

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

    # Handle loan payment transactions (interest tx and/or principal tx)
    linked_loan_payments = list(
        db.scalars(
            select(LoanPayment).where(
                or_(LoanPayment.tx_id == tx_id, LoanPayment.principal_tx_id == tx_id)
            )
        ).all()
    )
    # Legacy fallback for pre-migration principal balance_adjust rows whose principal_tx_id was not stored
    if not linked_loan_payments:
        legacy_lp = _find_legacy_loan_payment(db, tx)
        if legacy_lp is not None:
            linked_loan_payments.append(legacy_lp)

    restored_principal = 0.0
    for lp in linked_loan_payments:
        is_principal_tx = (
            lp.principal_tx_id == tx_id
            or (lp.principal_tx_id is None and tx.tx_type == "balance_adjust")
        )
        is_interest_tx = lp.tx_id == tx_id and (lp.principal_tx_id != tx_id or tx.tx_type == "expense")

        if is_principal_tx and lp.principal_paid > 0.01:
            lb = db.get(Liability, lp.liability_id)
            if lb:
                lb.remaining_principal = round(
                    min(float(lb.principal_total), float(lb.remaining_principal) + float(lp.principal_paid)),
                    2,
                )
                if lb.remaining_principal > 0.01:
                    lb.is_active = True
                restored_principal = round(restored_principal + float(lp.principal_paid), 2)
            lp.principal_paid = 0.0
            lp.principal_tx_id = None
            if lp.tx_id == tx_id:
                lp.tx_id = None

        if is_interest_tx:
            lp.interest_paid = 0.0
            if lp.tx_id == tx_id:
                lp.tx_id = None

        if lp.principal_paid <= 0.01 and lp.interest_paid <= 0.01 and lp.tx_id is None and lp.principal_tx_id is None:
            db.delete(lp)

    db.flush()
    db.delete(tx)
    db.commit()
    return {
        "deleted": tx_id,
        "reverted_advances": reverted_advances,
        "restored_principal": restored_principal,
    }
