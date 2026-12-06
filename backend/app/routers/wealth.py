import json
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import (
    Account,
    Asset,
    AssetTrade,
    Category,
    FinancialMilestone,
    Liability,
    LoanPayment,
    ManualValuation,
    RecurringExpense,
    TermDeposit,
    Transaction,
)
from app.services.market_quote import sync_market_quotes
from app.services.portfolio import (
    STRATEGY_LABELS,
    compute_wealth_overview,
    get_wealth_currencies,
    get_wealth_strategies,
    save_wealth_currencies,
    save_wealth_snapshot,
    save_wealth_strategies,
)

router = APIRouter(prefix="/api/wealth", tags=["wealth"])


# ----------------- Helpers -----------------


def _get_or_create_clearing_account(db: Session, name: str, currency: str = "TWD") -> Account:
    acc = db.scalar(select(Account).where(Account.name == name))
    if acc:
        return acc
    acc = Account(
        name=name,
        account_type="investment",
        currency=currency,
        opening_balance=0.0,
        is_active=True,
        sort_order=90,
    )
    db.add(acc)
    db.flush()
    return acc


def _get_income_category(db: Session, cat_name: str) -> Optional[Category]:
    return db.scalar(
        select(Category).where(Category.tx_type == "income", Category.name == cat_name)
    )


def _delete_tx_if_exists(db: Session, tx_id: Optional[int]) -> None:
    if not tx_id:
        return
    tx = db.get(Transaction, tx_id)
    if tx:
        db.delete(tx)


# ----------------- Pydantic Schemas -----------------


class AssetCreate(BaseModel):
    symbol: str
    name: str
    asset_class: str = "stock"  # stock | fx | gold | deposit
    strategy: str = "long_term"
    institution: Optional[str] = None
    currency: str = "TWD"
    unit_label: str = "股"


class AssetUpdate(BaseModel):
    name: Optional[str] = None
    asset_class: Optional[str] = None
    strategy: Optional[str] = None
    institution: Optional[str] = None
    currency: Optional[str] = None
    unit_label: Optional[str] = None
    is_archived: Optional[bool] = None


class TradeCreate(BaseModel):
    asset_id: int
    cash_account_id: Optional[int] = None
    sync_cash_tx: bool = True
    trade_date: date
    trade_type: str  # buy | sell | dividend | interest | rebate | split | rights
    quantity: float = Field(ge=0, default=0.0)
    unit_price: float = Field(ge=0, default=0.0)
    fee: float = Field(ge=0, default=0.0)
    tax: float = Field(ge=0, default=0.0)
    total_amount: Optional[float] = None
    fx_rate: Optional[float] = None
    exit_tag: Optional[str] = None
    note: Optional[str] = None


class DepositCreate(BaseModel):
    bank_name: str
    name: str
    currency: str = "TWD"
    principal: float = Field(gt=0)
    cost_fx_rate: float = Field(gt=0, default=1.0)
    cost_twd: Optional[float] = None
    annual_rate: float = Field(ge=0, default=0.0)
    start_date: date
    maturity_date: Optional[date] = None
    term_months: Optional[int] = None
    auto_renew: bool = False
    linked_account_id: Optional[int] = None
    sync_cash_tx: bool = True
    note: Optional[str] = None


class DepositUpdate(BaseModel):
    bank_name: Optional[str] = None
    name: Optional[str] = None
    currency: Optional[str] = None
    principal: Optional[float] = None
    cost_fx_rate: Optional[float] = None
    cost_twd: Optional[float] = None
    annual_rate: Optional[float] = None
    start_date: Optional[date] = None
    maturity_date: Optional[date] = None
    term_months: Optional[int] = None
    auto_renew: Optional[bool] = None
    linked_account_id: Optional[int] = None
    note: Optional[str] = None


class DepositRedeemRequest(BaseModel):
    redeem_date: date
    redeem_fx_rate: Optional[float] = None
    redeem_twd: Optional[float] = None
    interest_earned: float = Field(ge=0, default=0.0)
    deposit_account_id: Optional[int] = None
    sync_cash_tx: bool = True
    note: Optional[str] = None


class DepositRenewRequest(BaseModel):
    renew_date: date
    new_maturity_date: Optional[date] = None
    new_term_months: Optional[int] = None
    new_annual_rate: float = Field(ge=0)
    new_principal: Optional[float] = None
    interest_earned: float = Field(ge=0, default=0.0)
    interest_account_id: Optional[int] = None
    sync_cash_tx: bool = True
    auto_renew: bool = False
    note: Optional[str] = None


class RecurringExpenseCreate(BaseModel):
    name: str
    amount: float = Field(ge=0)
    currency: str = "TWD"
    billing_cycle: str = "monthly"  # monthly | yearly
    expense_tier: str = "essential"  # essential | discretionary
    category_id: Optional[int] = None
    account_id: Optional[int] = None
    is_active: bool = True
    note: Optional[str] = None


class RecurringExpenseUpdate(BaseModel):
    name: Optional[str] = None
    amount: Optional[float] = None
    currency: Optional[str] = None
    billing_cycle: Optional[str] = None
    expense_tier: Optional[str] = None
    category_id: Optional[int] = None
    account_id: Optional[int] = None
    is_active: Optional[bool] = None
    note: Optional[str] = None


class MilestoneCreate(BaseModel):
    target_year: int
    target_age: Optional[int] = None
    title: str
    milestone_type: str = "net_worth"  # retirement | net_worth | housing | passive_income | other
    target_net_worth: Optional[float] = None
    target_passive_monthly: Optional[float] = None
    service_years: Optional[int] = None
    note: Optional[str] = None
    sort_order: int = 100


class MilestoneUpdate(BaseModel):
    target_year: Optional[int] = None
    target_age: Optional[int] = None
    title: Optional[str] = None
    milestone_type: Optional[str] = None
    target_net_worth: Optional[float] = None
    target_passive_monthly: Optional[float] = None
    service_years: Optional[int] = None
    note: Optional[str] = None
    sort_order: Optional[int] = None


class SimulateRequest(BaseModel):
    asset_prices: dict[str, float] = {}
    fx_rates: dict[str, float] = {}


class SnapshotRequest(BaseModel):
    valuation_date: Optional[date] = None
    asset_prices: dict[str, float] = {}
    fx_rates: dict[str, float] = {}
    note: Optional[str] = ""


class HistoricalSnapshotCreate(BaseModel):
    valuation_date: date
    net_worth_twd: float
    total_assets_twd: Optional[float] = None
    total_liabilities_twd: float = 0.0
    portfolio_market_twd: float = 0.0
    deposits_total_twd: float = 0.0
    breakdown: Optional[dict[str, float]] = None
    note: str = ""


class LiabilityCreate(BaseModel):
    name: str
    loan_type: str = "mortgage"
    principal_total: float = Field(gt=0)
    remaining_principal: Optional[float] = None
    annual_rate: float = Field(ge=0, default=2.1)
    total_months: int = Field(gt=0, default=360)
    start_date: date


class LiabilityUpdate(BaseModel):
    name: Optional[str] = None
    remaining_principal: Optional[float] = None
    annual_rate: Optional[float] = None
    total_months: Optional[int] = None
    is_active: Optional[bool] = None


class LoanPaymentCreate(BaseModel):
    payment_date: date
    principal_paid: float = Field(ge=0)
    interest_paid: float = Field(ge=0)
    cash_account_id: Optional[int] = None
    note: Optional[str] = None


class StrategyConfigItem(BaseModel):
    id: str
    label: str
    color: str = "indigo"
    asset_class: str = "stock"
    default_unit: str = "股"
    is_active: bool = True


class StrategiesUpdateRequest(BaseModel):
    items: list[StrategyConfigItem]


class CurrencyConfigItem(BaseModel):
    code: str
    label: str
    symbol: str = ""
    default_fx_rate: float = Field(gt=0, default=1.0)
    is_active: bool = True


class CurrenciesUpdateRequest(BaseModel):
    items: list[CurrencyConfigItem]


# ----------------- Overview / Settings / Simulator / Snapshots -----------------


@router.get("/overview")
def get_wealth_overview(db: Session = Depends(get_db)):
    return compute_wealth_overview(db)


@router.get("/settings")
def get_wealth_settings(db: Session = Depends(get_db)):
    return {
        "strategies": get_wealth_strategies(db),
        "currencies": get_wealth_currencies(db),
    }


@router.put("/settings/strategies")
def update_wealth_strategies(payload: StrategiesUpdateRequest, db: Session = Depends(get_db)):
    try:
        saved = save_wealth_strategies(db, [i.model_dump() for i in payload.items])
        return {"strategies": saved}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/settings/currencies")
def update_wealth_currencies(payload: CurrenciesUpdateRequest, db: Session = Depends(get_db)):
    try:
        saved = save_wealth_currencies(db, [i.model_dump() for i in payload.items])
        return {"currencies": saved}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/simulate")
def simulate_wealth(payload: SimulateRequest, db: Session = Depends(get_db)):
    """Pure What-If valuation simulator — does NOT write to SQLite."""
    return compute_wealth_overview(
        db,
        price_overrides=payload.asset_prices,
        fx_overrides=payload.fx_rates,
    )


@router.post("/sync-quotes")
def sync_online_quotes(db: Session = Depends(get_db)):
    """Fetch live/latest market prices for open positions & active foreign currencies and save as latest prices."""
    return sync_market_quotes(db, save=True)


@router.post("/snapshot")
def create_wealth_snapshot(payload: SnapshotRequest, db: Session = Depends(get_db)):
    v_date = payload.valuation_date or date.today()
    return save_wealth_snapshot(
        db=db,
        valuation_date=v_date,
        asset_prices=payload.asset_prices,
        fx_rates=payload.fx_rates,
        note=payload.note or "",
    )


@router.post("/snapshots/manual")
def create_manual_historical_snapshot(payload: HistoricalSnapshotCreate, db: Session = Depends(get_db)):
    snap_meta = {
        "total_assets_twd": round(
            payload.total_assets_twd if payload.total_assets_twd is not None else payload.net_worth_twd, 2
        ),
        "total_liabilities_twd": round(payload.total_liabilities_twd, 2),
        "portfolio_market_twd": round(payload.portfolio_market_twd, 2),
        "deposits_total_twd": round(payload.deposits_total_twd, 2),
        "breakdown": payload.breakdown,
        "note": payload.note.strip(),
    }
    snap = ManualValuation(
        valuation_date=payload.valuation_date,
        target_type="net_worth_snapshot",
        target_code="NET_WORTH_TWD",
        unit_price_or_rate=round(payload.net_worth_twd, 2),
        is_snapshot=True,
        note=json.dumps(snap_meta, ensure_ascii=False),
    )
    db.add(snap)
    db.commit()
    db.refresh(snap)
    return {"id": snap.id}


@router.delete("/snapshots/{snapshot_id}")
def delete_snapshot(snapshot_id: int, db: Session = Depends(get_db)):
    row = db.get(ManualValuation, snapshot_id)
    if not row or row.target_type != "net_worth_snapshot":
        raise HTTPException(status_code=404, detail="找不到資產快照")
    db.delete(row)
    db.commit()
    return {"deleted": snapshot_id}


# ----------------- Assets -----------------


@router.post("/assets")
def create_asset(payload: AssetCreate, db: Session = Depends(get_db)):
    sym = payload.symbol.strip().upper()
    if not sym:
        raise HTTPException(status_code=400, detail="代碼不可為空")
    exists = db.scalar(select(Asset).where(Asset.symbol == sym))
    if exists:
        raise HTTPException(status_code=400, detail=f"標的代碼 {sym} 已存在")
    asset = Asset(
        symbol=sym,
        name=payload.name.strip() or sym,
        asset_class=payload.asset_class,
        strategy=payload.strategy or ("gold" if payload.asset_class == "gold" else "long_term"),
        institution=payload.institution.strip() if payload.institution else None,
        currency=payload.currency.strip().upper() or "TWD",
        unit_label=payload.unit_label.strip() or "股",
        is_archived=False,
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return {"id": asset.id, "symbol": asset.symbol, "name": asset.name}


@router.put("/assets/{asset_id}")
def update_asset(asset_id: int, payload: AssetUpdate, db: Session = Depends(get_db)):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="找不到投資標的")
    for k, v in payload.model_dump(exclude_unset=True).items():
        if isinstance(v, str):
            v = v.strip()
        setattr(asset, k, v)
    db.commit()
    return {"id": asset.id, "symbol": asset.symbol, "name": asset.name}


@router.delete("/assets/{asset_id}")
def delete_asset(
    asset_id: int,
    delete_linked_tx: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="找不到投資標的")
    for t in list(asset.trades):
        if delete_linked_tx and t.linked_tx_id:
            _delete_tx_if_exists(db, t.linked_tx_id)
        db.delete(t)
    db.delete(asset)
    db.commit()
    return {"deleted": asset_id}


# ----------------- Asset Trades -----------------


@router.get("/trades")
def list_trades(asset_id: Optional[int] = Query(default=None), db: Session = Depends(get_db)):
    q = (
        select(AssetTrade)
        .options(joinedload(AssetTrade.asset))
        .order_by(AssetTrade.trade_date.desc(), AssetTrade.id.desc())
    )
    if asset_id:
        q = q.where(AssetTrade.asset_id == asset_id)
    rows = list(db.scalars(q).all())
    acc_map = {a.id: a.name for a in db.scalars(select(Account)).all()}
    strat_map = {s["id"]: s["label"] for s in get_wealth_strategies(db)}
    return {
        "items": [
            {
                "id": t.id,
                "asset_id": t.asset_id,
                "symbol": t.asset.symbol if t.asset else "",
                "asset_name": t.asset.name if t.asset else "",
                "asset_class": t.asset.asset_class if t.asset else "",
                "strategy": t.asset.strategy if t.asset else "",
                "strategy_label": strat_map.get(t.asset.strategy, STRATEGY_LABELS.get(t.asset.strategy, "")) if t.asset else "",
                "currency": t.asset.currency if t.asset else "TWD",
                "unit_label": t.asset.unit_label if t.asset else "",
                "cash_account_id": t.cash_account_id,
                "cash_account_name": acc_map.get(t.cash_account_id, "") if t.cash_account_id else "",
                "linked_tx_id": t.linked_tx_id,
                "trade_date": t.trade_date.isoformat(),
                "trade_type": t.trade_type,
                "quantity": t.quantity,
                "unit_price": t.unit_price,
                "fee": t.fee,
                "tax": t.tax,
                "total_amount": round(t.total_amount, 2),
                "fx_rate": t.fx_rate,
                "exit_tag": t.exit_tag or "",
                "note": t.note or "",
            }
            for t in rows
        ]
    }


@router.post("/trades")
def create_trade(payload: TradeCreate, db: Session = Depends(get_db)):
    asset = db.get(Asset, payload.asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="找不到投資標的")

    if payload.trade_type == "split":
        total = 0.0
    elif payload.total_amount is not None and payload.total_amount > 0:
        total = round(float(payload.total_amount), 2)
    elif payload.trade_type in ("buy", "rights"):
        total = round(payload.quantity * payload.unit_price + payload.fee + payload.tax, 2)
    elif payload.trade_type == "sell":
        total = round(max(0.0, payload.quantity * payload.unit_price - payload.fee - payload.tax), 2)
    else:
        total = round(payload.quantity * payload.unit_price, 2)

    linked_tx_id: Optional[int] = None

    # Bi-directional sync with cash/bank accounts & ledger transactions
    if payload.sync_cash_tx and payload.cash_account_id and payload.trade_type != "split" and total > 0:
        cash_acc = db.get(Account, payload.cash_account_id)
        if cash_acc:
            tx_dt = datetime(payload.trade_date.year, payload.trade_date.month, payload.trade_date.day, 12, 0, 0)
            clearing_name = "黃金存摺中轉" if asset.asset_class == "gold" else "股票帳戶"
            clearing_acc = _get_or_create_clearing_account(db, clearing_name, currency=asset.currency)

            # Convert amount if cash account is TWD and asset is foreign currency with fx_rate
            cash_amount = total
            if cash_acc.currency.upper() == "TWD" and asset.currency.upper() != "TWD" and payload.fx_rate:
                cash_amount = round(total * payload.fx_rate, 2)

            if payload.trade_type in ("buy", "rights"):
                label = "現金增資" if payload.trade_type == "rights" else "投資買入"
                tx = Transaction(
                    occurred_at=tx_dt,
                    tx_type="transfer",
                    account_id=cash_acc.id,
                    to_account_id=clearing_acc.id,
                    amount=cash_amount,
                    currency=cash_acc.currency,
                    to_amount=total,
                    to_currency=clearing_acc.currency,
                    fx_rate=payload.fx_rate,
                    is_cross_currency=(cash_acc.currency.upper() != clearing_acc.currency.upper()),
                    note=f"{label} {asset.symbol} {asset.name} ({payload.quantity:g}{asset.unit_label})",
                    source="portfolio_trade",
                )
                db.add(tx)
                db.flush()
                linked_tx_id = tx.id
            elif payload.trade_type == "sell":
                tag_str = f" [{payload.exit_tag}]" if payload.exit_tag else ""
                tx = Transaction(
                    occurred_at=tx_dt,
                    tx_type="transfer",
                    account_id=clearing_acc.id,
                    to_account_id=cash_acc.id,
                    amount=total,
                    currency=clearing_acc.currency,
                    to_amount=cash_amount,
                    to_currency=cash_acc.currency,
                    fx_rate=payload.fx_rate,
                    is_cross_currency=(cash_acc.currency.upper() != clearing_acc.currency.upper()),
                    note=f"投資賣出 {asset.symbol} {asset.name} ({payload.quantity:g}{asset.unit_label}){tag_str}",
                    source="portfolio_trade",
                )
                db.add(tx)
                db.flush()
                linked_tx_id = tx.id
            elif payload.trade_type in ("dividend", "interest", "rebate"):
                cat_name = {"dividend": "股票獲利", "interest": "利息", "rebate": "證交折讓"}[
                    payload.trade_type
                ]
                cat = _get_income_category(db, cat_name)
                tx = Transaction(
                    occurred_at=tx_dt,
                    tx_type="income",
                    account_id=cash_acc.id,
                    category_id=cat.id if cat else None,
                    amount=cash_amount,
                    currency=cash_acc.currency,
                    note=f"{asset.symbol} {asset.name} {cat_name}",
                    source="portfolio_trade",
                )
                db.add(tx)
                db.flush()
                linked_tx_id = tx.id

    trade = AssetTrade(
        asset_id=asset.id,
        cash_account_id=payload.cash_account_id,
        linked_tx_id=linked_tx_id,
        trade_date=payload.trade_date,
        trade_type=payload.trade_type,
        quantity=payload.quantity,
        unit_price=payload.unit_price,
        fee=payload.fee,
        tax=payload.tax,
        total_amount=total,
        fx_rate=payload.fx_rate,
        exit_tag=payload.exit_tag.strip() if payload.exit_tag else None,
        note=payload.note.strip() if payload.note else None,
    )
    db.add(trade)
    db.commit()
    db.refresh(trade)
    return {"id": trade.id, "total_amount": total, "linked_tx_id": linked_tx_id}


@router.delete("/trades/{trade_id}")
def delete_trade(
    trade_id: int,
    delete_linked_tx: bool = Query(default=True),
    db: Session = Depends(get_db),
):
    t = db.get(AssetTrade, trade_id)
    if not t:
        raise HTTPException(status_code=404, detail="找不到投資交易紀錄")
    linked_id = t.linked_tx_id
    db.delete(t)
    if delete_linked_tx and linked_id:
        _delete_tx_if_exists(db, linked_id)
    db.commit()
    return {"deleted": trade_id, "deleted_linked_tx_id": linked_id if delete_linked_tx else None}


# ----------------- Term Deposits (Per-Certificate) -----------------


@router.post("/deposits")
def create_deposit(payload: DepositCreate, db: Session = Depends(get_db)):
    cur = payload.currency.strip().upper() or "TWD"
    cost_fx = 1.0 if cur == "TWD" else float(payload.cost_fx_rate)
    cost_twd = round(
        payload.cost_twd if (payload.cost_twd is not None and payload.cost_twd > 0) else payload.principal * cost_fx,
        2,
    )

    open_tx_id: Optional[int] = None
    if payload.sync_cash_tx and payload.linked_account_id:
        cash_acc = db.get(Account, payload.linked_account_id)
        if cash_acc:
            clearing = _get_or_create_clearing_account(db, "定存專用帳戶", currency="TWD")
            tx_dt = datetime(payload.start_date.year, payload.start_date.month, payload.start_date.day, 12, 0, 0)
            out_amount = cost_twd if cash_acc.currency.upper() == "TWD" else round(payload.principal, 2)
            tx = Transaction(
                occurred_at=tx_dt,
                tx_type="transfer",
                account_id=cash_acc.id,
                to_account_id=clearing.id,
                amount=out_amount,
                currency=cash_acc.currency,
                to_amount=cost_twd,
                to_currency="TWD",
                fx_rate=cost_fx if cur != "TWD" else None,
                is_cross_currency=(cash_acc.currency.upper() != "TWD"),
                note=f"轉入定存 {payload.bank_name} {payload.name} ({cur} {payload.principal:g} @ {payload.annual_rate}%)",
                source="term_deposit",
            )
            db.add(tx)
            db.flush()
            open_tx_id = tx.id

    dep = TermDeposit(
        bank_name=payload.bank_name.strip(),
        name=payload.name.strip(),
        currency=cur,
        principal=round(payload.principal, 2),
        cost_fx_rate=cost_fx,
        cost_twd=cost_twd,
        annual_rate=round(payload.annual_rate, 4),
        start_date=payload.start_date,
        maturity_date=payload.maturity_date,
        term_months=payload.term_months,
        auto_renew=payload.auto_renew,
        status="active",
        linked_account_id=payload.linked_account_id,
        open_tx_id=open_tx_id,
        note=payload.note.strip() if payload.note else None,
    )
    db.add(dep)
    db.commit()
    db.refresh(dep)
    return {"id": dep.id, "open_tx_id": open_tx_id}


@router.put("/deposits/{deposit_id}")
def update_deposit(deposit_id: int, payload: DepositUpdate, db: Session = Depends(get_db)):
    dep = db.get(TermDeposit, deposit_id)
    if not dep:
        raise HTTPException(status_code=404, detail="找不到定存單")
    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        if isinstance(v, str):
            v = v.strip()
        setattr(dep, k, v)
    if dep.currency.upper() == "TWD":
        dep.cost_fx_rate = 1.0
        if "principal" in data and "cost_twd" not in data:
            dep.cost_twd = round(dep.principal, 2)
    db.commit()
    return {"id": dep.id}


@router.post("/deposits/{deposit_id}/redeem")
def redeem_deposit(deposit_id: int, payload: DepositRedeemRequest, db: Session = Depends(get_db)):
    dep = db.get(TermDeposit, deposit_id)
    if not dep:
        raise HTTPException(status_code=404, detail="找不到定存單")
    if dep.status == "redeemed":
        raise HTTPException(status_code=400, detail="此定存單已解約贖回")

    cur = dep.currency.upper()
    fx = 1.0 if cur == "TWD" else float(payload.redeem_fx_rate or dep.cost_fx_rate or 1.0)
    redeem_twd = round(
        payload.redeem_twd if (payload.redeem_twd is not None and payload.redeem_twd > 0) else dep.principal * fx,
        2,
    )
    target_acc_id = payload.deposit_account_id or dep.linked_account_id

    redeem_tx_id: Optional[int] = None
    interest_tx_id: Optional[int] = None

    if payload.sync_cash_tx and target_acc_id:
        cash_acc = db.get(Account, target_acc_id)
        if cash_acc:
            clearing = _get_or_create_clearing_account(db, "定存專用帳戶", currency="TWD")
            tx_dt = datetime(payload.redeem_date.year, payload.redeem_date.month, payload.redeem_date.day, 12, 0, 0)
            in_amount = redeem_twd if cash_acc.currency.upper() == "TWD" else round(dep.principal, 2)
            tx_ret = Transaction(
                occurred_at=tx_dt,
                tx_type="transfer",
                account_id=clearing.id,
                to_account_id=cash_acc.id,
                amount=redeem_twd,
                currency="TWD",
                to_amount=in_amount,
                to_currency=cash_acc.currency,
                fx_rate=fx if cur != "TWD" else None,
                is_cross_currency=(cash_acc.currency.upper() != "TWD"),
                note=f"定存解約回存 {dep.bank_name} {dep.name}",
                source="term_deposit",
            )
            db.add(tx_ret)
            db.flush()
            redeem_tx_id = tx_ret.id

            if payload.interest_earned > 0.01:
                int_cat = _get_income_category(db, "利息")
                int_amount_acc = (
                    round(payload.interest_earned * fx, 2)
                    if (cash_acc.currency.upper() == "TWD" and cur != "TWD")
                    else round(payload.interest_earned, 2)
                )
                tx_int = Transaction(
                    occurred_at=tx_dt,
                    tx_type="income",
                    account_id=cash_acc.id,
                    category_id=int_cat.id if int_cat else None,
                    amount=int_amount_acc,
                    currency=cash_acc.currency,
                    note=f"定存利息 {dep.bank_name} {dep.name}",
                    source="term_deposit",
                )
                db.add(tx_int)
                db.flush()
                interest_tx_id = tx_int.id

    dep.status = "redeemed"
    dep.redeem_date = payload.redeem_date
    dep.redeem_fx_rate = fx
    dep.redeem_twd = redeem_twd
    dep.interest_earned = round(payload.interest_earned, 2)
    dep.redeem_tx_id = redeem_tx_id
    dep.interest_tx_id = interest_tx_id
    if payload.note and payload.note.strip():
        dep.note = f"{dep.note} | {payload.note.strip()}" if dep.note else payload.note.strip()

    db.commit()
    return {
        "id": dep.id,
        "redeem_twd": redeem_twd,
        "redeem_tx_id": redeem_tx_id,
        "interest_tx_id": interest_tx_id,
    }


@router.post("/deposits/{deposit_id}/renew")
def renew_deposit(deposit_id: int, payload: DepositRenewRequest, db: Session = Depends(get_db)):
    dep = db.get(TermDeposit, deposit_id)
    if not dep:
        raise HTTPException(status_code=404, detail="找不到定存單")
    if dep.status == "redeemed":
        raise HTTPException(status_code=400, detail="已解約定存單無法續存")

    cur = dep.currency.upper()
    target_acc_id = payload.interest_account_id or dep.linked_account_id
    interest_tx_id: Optional[int] = None

    if payload.sync_cash_tx and target_acc_id and payload.interest_earned > 0.01:
        cash_acc = db.get(Account, target_acc_id)
        if cash_acc:
            int_cat = _get_income_category(db, "利息")
            tx_dt = datetime(payload.renew_date.year, payload.renew_date.month, payload.renew_date.day, 12, 0, 0)
            int_amt = (
                round(payload.interest_earned * dep.cost_fx_rate, 2)
                if (cash_acc.currency.upper() == "TWD" and cur != "TWD")
                else round(payload.interest_earned, 2)
            )
            tx_int = Transaction(
                occurred_at=tx_dt,
                tx_type="income",
                account_id=cash_acc.id,
                category_id=int_cat.id if int_cat else None,
                amount=int_amt,
                currency=cash_acc.currency,
                note=f"定存續存利息 {dep.bank_name} {dep.name}",
                source="term_deposit",
            )
            db.add(tx_int)
            db.flush()
            interest_tx_id = tx_int.id

    # Mark previous certificate as rolled/redeemed
    dep.status = "redeemed"
    dep.redeem_date = payload.renew_date
    dep.redeem_fx_rate = dep.cost_fx_rate
    dep.redeem_twd = dep.cost_twd
    dep.interest_earned = round(payload.interest_earned, 2)
    dep.interest_tx_id = interest_tx_id
    dep.note = f"{dep.note} | 已到期續存" if dep.note else "已到期續存"

    new_principal = round(payload.new_principal if payload.new_principal else dep.principal, 2)
    new_cost_twd = round(dep.cost_twd * (new_principal / dep.principal), 2) if dep.principal > 0 else dep.cost_twd

    new_dep = TermDeposit(
        bank_name=dep.bank_name,
        name=dep.name,
        currency=dep.currency,
        principal=new_principal,
        cost_fx_rate=dep.cost_fx_rate,
        cost_twd=new_cost_twd,
        annual_rate=round(payload.new_annual_rate, 4),
        start_date=payload.renew_date,
        maturity_date=payload.new_maturity_date,
        term_months=payload.new_term_months or dep.term_months,
        auto_renew=payload.auto_renew,
        status="active",
        linked_account_id=target_acc_id,
        note=payload.note.strip() if payload.note else f"由 {dep.start_date.isoformat()} 存單續存",
    )
    db.add(new_dep)
    db.commit()
    db.refresh(new_dep)
    return {"old_id": dep.id, "new_id": new_dep.id, "interest_tx_id": interest_tx_id}


@router.delete("/deposits/{deposit_id}")
def delete_deposit(
    deposit_id: int,
    delete_linked_tx: bool = Query(default=True),
    db: Session = Depends(get_db),
):
    dep = db.get(TermDeposit, deposit_id)
    if not dep:
        raise HTTPException(status_code=404, detail="找不到定存單")
    tx_ids = [dep.open_tx_id, dep.redeem_tx_id, dep.interest_tx_id]
    db.delete(dep)
    if delete_linked_tx:
        for tid in tx_ids:
            _delete_tx_if_exists(db, tid)
    db.commit()
    return {"deleted": deposit_id}


# ----------------- Recurring Expenses & Budgets -----------------


@router.post("/recurring-expenses")
def create_recurring_expense(payload: RecurringExpenseCreate, db: Session = Depends(get_db)):
    item = RecurringExpense(
        name=payload.name.strip(),
        amount=round(payload.amount, 2),
        currency=payload.currency.strip().upper() or "TWD",
        billing_cycle=payload.billing_cycle,
        expense_tier=payload.expense_tier,
        category_id=payload.category_id,
        account_id=payload.account_id,
        is_active=payload.is_active,
        note=payload.note.strip() if payload.note else None,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"id": item.id}


@router.put("/recurring-expenses/{item_id}")
def update_recurring_expense(item_id: int, payload: RecurringExpenseUpdate, db: Session = Depends(get_db)):
    item = db.get(RecurringExpense, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="找不到固定開支項目")
    for k, v in payload.model_dump(exclude_unset=True).items():
        if isinstance(v, str):
            v = v.strip()
        setattr(item, k, v)
    db.commit()
    return {"id": item.id}


@router.delete("/recurring-expenses/{item_id}")
def delete_recurring_expense(item_id: int, db: Session = Depends(get_db)):
    item = db.get(RecurringExpense, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="找不到固定開支項目")
    db.delete(item)
    db.commit()
    return {"deleted": item_id}


# ----------------- Financial Milestones -----------------


@router.post("/milestones")
def create_milestone(payload: MilestoneCreate, db: Session = Depends(get_db)):
    m = FinancialMilestone(
        target_year=payload.target_year,
        target_age=payload.target_age,
        title=payload.title.strip(),
        milestone_type=payload.milestone_type,
        target_net_worth=payload.target_net_worth,
        target_passive_monthly=payload.target_passive_monthly,
        service_years=payload.service_years,
        note=payload.note.strip() if payload.note else None,
        sort_order=payload.sort_order,
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    return {"id": m.id}


@router.put("/milestones/{milestone_id}")
def update_milestone(milestone_id: int, payload: MilestoneUpdate, db: Session = Depends(get_db)):
    m = db.get(FinancialMilestone, milestone_id)
    if not m:
        raise HTTPException(status_code=404, detail="找不到財務里程碑")
    for k, v in payload.model_dump(exclude_unset=True).items():
        if isinstance(v, str):
            v = v.strip()
        setattr(m, k, v)
    db.commit()
    return {"id": m.id}


@router.delete("/milestones/{milestone_id}")
def delete_milestone(milestone_id: int, db: Session = Depends(get_db)):
    m = db.get(FinancialMilestone, milestone_id)
    if not m:
        raise HTTPException(status_code=404, detail="找不到財務里程碑")
    db.delete(m)
    db.commit()
    return {"deleted": milestone_id}


# ----------------- Liabilities / Mortgages -----------------


@router.post("/liabilities")
def create_liability(payload: LiabilityCreate, db: Session = Depends(get_db)):
    rem = payload.remaining_principal if payload.remaining_principal is not None else payload.principal_total
    lb = Liability(
        name=payload.name.strip(),
        loan_type=payload.loan_type,
        principal_total=round(payload.principal_total, 2),
        remaining_principal=round(rem, 2),
        annual_rate=payload.annual_rate,
        total_months=payload.total_months,
        start_date=payload.start_date,
        is_active=True,
    )
    db.add(lb)
    db.commit()
    db.refresh(lb)
    return {"id": lb.id, "name": lb.name}


@router.put("/liabilities/{liability_id}")
def update_liability(liability_id: int, payload: LiabilityUpdate, db: Session = Depends(get_db)):
    lb = db.get(Liability, liability_id)
    if not lb:
        raise HTTPException(status_code=404, detail="找不到負債／貸款項目")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(lb, k, v)
    db.commit()
    return {"id": lb.id}


@router.delete("/liabilities/{liability_id}")
def delete_liability(liability_id: int, db: Session = Depends(get_db)):
    lb = db.get(Liability, liability_id)
    if not lb:
        raise HTTPException(status_code=404, detail="找不到負債／貸款項目")
    for p in list(lb.payments):
        db.delete(p)
    db.delete(lb)
    db.commit()
    return {"deleted": liability_id}


@router.post("/liabilities/{liability_id}/payments")
def record_loan_payment(liability_id: int, payload: LoanPaymentCreate, db: Session = Depends(get_db)):
    lb = db.get(Liability, liability_id)
    if not lb:
        raise HTTPException(status_code=404, detail="找不到負債／貸款項目")

    tx_id = None
    principal_tx_id = None
    pay_dt = datetime(payload.payment_date.year, payload.payment_date.month, payload.payment_date.day, 12, 0, 0)
    extra = f" — {payload.note.strip()}" if payload.note and payload.note.strip() else ""

    if payload.cash_account_id:
        cash_acc = db.get(Account, payload.cash_account_id)
        if not cash_acc:
            raise HTTPException(status_code=400, detail="找不到扣款帳戶")

        if payload.interest_paid > 0.01:
            int_cat = db.scalar(
                select(Category).where(Category.tx_type == "expense", Category.name == "利息支出")
            )
            int_tx = Transaction(
                occurred_at=pay_dt,
                tx_type="expense",
                account_id=cash_acc.id,
                category_id=int_cat.id if int_cat else None,
                amount=round(payload.interest_paid, 2),
                currency=cash_acc.currency,
                note=f"{lb.name} 貸款利息{extra}",
                source="loan_payment",
            )
            db.add(int_tx)
            db.flush()
            tx_id = int_tx.id

        if payload.principal_paid > 0.01:
            pr_tx = Transaction(
                occurred_at=pay_dt,
                tx_type="balance_adjust",
                account_id=cash_acc.id,
                amount=-round(payload.principal_paid, 2),
                currency=cash_acc.currency,
                note=f"{lb.name} 償還本金{extra}",
                source="loan_payment",
            )
            db.add(pr_tx)
            db.flush()
            principal_tx_id = pr_tx.id
            if tx_id is None:
                tx_id = pr_tx.id

    lp = LoanPayment(
        liability_id=lb.id,
        tx_id=tx_id,
        principal_tx_id=principal_tx_id,
        payment_date=payload.payment_date,
        principal_paid=round(payload.principal_paid, 2),
        interest_paid=round(payload.interest_paid, 2),
    )
    db.add(lp)
    lb.remaining_principal = round(max(0.0, lb.remaining_principal - payload.principal_paid), 2)
    if lb.remaining_principal <= 0.01:
        lb.is_active = False

    db.commit()
    return {
        "payment_id": lp.id,
        "remaining_principal": lb.remaining_principal,
        "tx_id": tx_id,
        "principal_tx_id": principal_tx_id,
    }
