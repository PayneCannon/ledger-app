from collections import defaultdict
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import Account, AdvanceItem, AdvanceSettlement, Transaction
from app.schemas import AdvanceCreate, BatchSettleRequest

router = APIRouter(prefix="/api/advances", tags=["advances"])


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
def list_advances(
    status: str = Query(default="open_or_partial"),  # open_or_partial | open | partial | settled | all
    group: Optional[str] = Query(default=None),
    keyword: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    filters = []
    if status == "open_or_partial":
        filters.append(AdvanceItem.status.in_(["open", "partial"]))
    elif status != "all":
        filters.append(AdvanceItem.status == status)
    if group and group != "all":
        filters.append(AdvanceItem.counterparty_group == group)
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        filters.append(
            or_(
                AdvanceItem.counterparty_group.ilike(kw),
                AdvanceItem.counterparty_name.ilike(kw),
                AdvanceItem.note.ilike(kw),
            )
        )

    items = list(
        db.scalars(
            select(AdvanceItem)
            .options(joinedload(AdvanceItem.source_tx).joinedload(Transaction.account))
            .where(*filters)
            .order_by(AdvanceItem.occurred_at.desc(), AdvanceItem.id.desc())
        ).all()
    )

    today = date.today()
    # Global open summary by counterparty_group (independent of current filter)
    all_open = list(
        db.scalars(
            select(AdvanceItem).where(AdvanceItem.status.in_(["open", "partial"]))
        ).all()
    )
    groups_summary_map: dict[str, dict] = defaultdict(
        lambda: {"group": "", "open_count": 0, "remaining_total": 0.0, "max_days": 0}
    )
    total_unsettled = 0.0
    for it in all_open:
        rem = round(it.amount - it.settled_amount, 2)
        if rem <= 0.01:
            continue
        days = max(0, (today - it.occurred_at.date()).days)
        g = groups_summary_map[it.counterparty_group]
        g["group"] = it.counterparty_group
        g["open_count"] += 1
        g["remaining_total"] = round(g["remaining_total"] + rem, 2)
        g["max_days"] = max(g["max_days"], days)
        total_unsettled = round(total_unsettled + rem, 2)

    all_groups = sorted(
        set(db.scalars(select(AdvanceItem.counterparty_group).distinct()).all())
    )

    serialized = []
    for it in items:
        rem = round(max(0.0, it.amount - it.settled_amount), 2)
        days_open = max(0, (today - it.occurred_at.date()).days)
        src_acc_name = (
            it.source_tx.account.name if it.source_tx and it.source_tx.account else None
        )
        serialized.append(
            {
                "id": it.id,
                "source_tx_id": it.source_tx_id,
                "source_account_name": src_acc_name,
                "occurred_at": it.occurred_at.isoformat(),
                "counterparty_group": it.counterparty_group,
                "counterparty_name": it.counterparty_name,
                "amount": round(it.amount, 2),
                "settled_amount": round(it.settled_amount, 2),
                "remaining_amount": rem,
                "status": it.status,
                "days_open": days_open,
                "note": it.note or "",
            }
        )

    return {
        "items": serialized,
        "summary": {
            "total_unsettled_amount": total_unsettled,
            "total_open_count": len(all_open),
            "by_group": sorted(
                groups_summary_map.values(),
                key=lambda x: x["remaining_total"],
                reverse=True,
            ),
            "all_groups": all_groups,
        },
    }


@router.post("")
def create_advance(payload: AdvanceCreate, db: Session = Depends(get_db)):
    source_tx_id = None
    if payload.paid_from_account_id:
        paid_acc = db.get(Account, payload.paid_from_account_id)
        if not paid_acc:
            raise HTTPException(status_code=400, detail="找不到付款帳戶")
        adv_acc = _get_or_create_advance_account(db)
        tx = Transaction(
            occurred_at=payload.occurred_at,
            tx_type="advance_out",
            account_id=paid_acc.id,
            to_account_id=adv_acc.id,
            amount=round(payload.amount, 2),
            currency=paid_acc.currency,
            to_amount=round(payload.amount, 2),
            to_currency=adv_acc.currency,
            note=f"[代墊:{payload.counterparty_group}/{payload.counterparty_name}] {payload.note or ''}".strip(),
            source="manual_advance",
        )
        db.add(tx)
        db.flush()
        source_tx_id = tx.id

    item = AdvanceItem(
        source_tx_id=source_tx_id,
        occurred_at=payload.occurred_at,
        counterparty_group=payload.counterparty_group.strip() or "其他",
        counterparty_name=payload.counterparty_name.strip() or payload.counterparty_group.strip() or "其他",
        amount=round(payload.amount, 2),
        settled_amount=0.0,
        status="open",
        note=payload.note,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"id": item.id, "source_tx_id": source_tx_id}


@router.post("/settle/batch")
def batch_settle_advances(payload: BatchSettleRequest, db: Session = Depends(get_db)):
    if not payload.advance_item_ids:
        raise HTTPException(status_code=400, detail="請至少勾選一筆代墊款項")

    deposit_acc = db.get(Account, payload.deposit_account_id)
    if not deposit_acc:
        raise HTTPException(status_code=400, detail="找不到入帳帳戶")

    items = list(
        db.scalars(
            select(AdvanceItem).where(AdvanceItem.id.in_(payload.advance_item_ids))
        ).all()
    )
    if not items:
        raise HTTPException(status_code=404, detail="找不到指定的代墊項目")

    allocations: list[tuple[AdvanceItem, float]] = []
    total_settle = 0.0
    groups_touched: set[str] = set()

    for it in items:
        rem = round(it.amount - it.settled_amount, 2)
        if rem <= 0.01:
            continue
        custom_val = (
            payload.custom_amounts.get(it.id)
            if payload.custom_amounts and it.id in payload.custom_amounts
            else rem
        )
        alloc = round(min(rem, max(0.0, float(custom_val))), 2)
        if alloc <= 0.0:
            continue
        allocations.append((it, alloc))
        total_settle = round(total_settle + alloc, 2)
        groups_touched.add(it.counterparty_group)

    if total_settle <= 0.0:
        raise HTTPException(status_code=400, detail="勾選項目皆已全額核銷或核銷金額為 0")

    adv_acc = _get_or_create_advance_account(db)
    from datetime import datetime
    settled_dt = datetime(payload.settled_at.year, payload.settled_at.month, payload.settled_at.day, 12, 0, 0)
    group_label = "、".join(sorted(groups_touched))
    extra_note = f" — {payload.note.strip()}" if payload.note and payload.note.strip() else ""
    tx_note = f"代墊批次核銷（{group_label}，共 {len(allocations)} 筆）{extra_note}"

    settle_tx = Transaction(
        occurred_at=settled_dt,
        tx_type="advance_settle",
        account_id=adv_acc.id,
        to_account_id=deposit_acc.id,
        amount=total_settle,
        currency=deposit_acc.currency,
        to_amount=total_settle,
        to_currency=deposit_acc.currency,
        note=tx_note,
        is_reconciled=True,
        source="advance_settlement",
    )
    db.add(settle_tx)
    db.flush()

    for it, alloc in allocations:
        it.settled_amount = round(it.settled_amount + alloc, 2)
        it.status = "settled" if (it.amount - it.settled_amount) <= 0.01 else "partial"
        db.add(
            AdvanceSettlement(
                advance_item_id=it.id,
                settlement_tx_id=settle_tx.id,
                amount=alloc,
                settled_at=payload.settled_at,
            )
        )

    db.commit()
    return {
        "settlement_tx_id": settle_tx.id,
        "settled_count": len(allocations),
        "total_settled_amount": total_settle,
        "deposit_account_name": deposit_acc.name,
    }


@router.delete("/{advance_id}")
def delete_advance(
    advance_id: int,
    delete_linked_tx: bool = Query(default=True),
    db: Session = Depends(get_db),
):
    item = db.get(AdvanceItem, advance_id)
    if not item:
        raise HTTPException(status_code=404, detail="找不到代墊項目")

    has_settlements = (
        item.settled_amount > 0.01
        or db.scalar(
            select(AdvanceSettlement.id)
            .where(AdvanceSettlement.advance_item_id == advance_id)
            .limit(1)
        )
        is not None
    )
    if has_settlements:
        raise HTTPException(
            status_code=400,
            detail="此代墊款已有核銷紀錄，請先至「明細與對帳中心」刪除對應的「代墊收回」交易還原為未收回後，再刪除此代墊項目",
        )

    source_tx_id = item.source_tx_id
    deleted_tx_id = None

    db.delete(item)
    db.flush()

    if delete_linked_tx and source_tx_id:
        other_ref = db.scalar(
            select(AdvanceItem.id).where(AdvanceItem.source_tx_id == source_tx_id).limit(1)
        )
        if other_ref is None:
            src_tx = db.get(Transaction, source_tx_id)
            if src_tx is not None:
                db.delete(src_tx)
                deleted_tx_id = source_tx_id

    db.commit()
    return {"deleted": advance_id, "deleted_source_tx_id": deleted_tx_id}
