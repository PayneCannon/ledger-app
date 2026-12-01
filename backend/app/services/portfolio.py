"""Investment portfolio, term deposits, recurring budget, milestones, What-If simulator, and net-worth engine."""
import json
from collections import defaultdict
from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import (
    Account,
    AdvanceItem,
    AppSetting,
    Asset,
    AssetTrade,
    Category,
    FinancialMilestone,
    Liability,
    ManualValuation,
    RecurringExpense,
    TermDeposit,
    Transaction,
)
from app.services.ledger import compute_account_balances

DEFAULT_CURRENCIES: list[dict[str, Any]] = [
    {"code": "TWD", "label": "台幣", "symbol": "NT$", "default_fx_rate": 1.0, "is_active": True},
    {"code": "USD", "label": "美金", "symbol": "US$", "default_fx_rate": 32.0, "is_active": True},
    {"code": "CNY", "label": "人民幣", "symbol": "¥", "default_fx_rate": 4.45, "is_active": True},
    {"code": "JPY", "label": "日圓", "symbol": "JP¥", "default_fx_rate": 0.21, "is_active": True},
]

DEFAULT_FX_RATES: dict[str, float] = {
    c["code"]: float(c["default_fx_rate"]) for c in DEFAULT_CURRENCIES
}

ASSET_CLASS_LABELS: dict[str, str] = {
    "stock": "股票 / ETF",
    "bond": "債券",
    "fund": "基金",
    "fx": "外幣部位",
    "gold": "黃金存摺",
    "deposit": "定存 / 儲蓄險",
    "other": "其他理財",
}

DEFAULT_STRATEGIES: list[dict[str, Any]] = [
    {"id": "dca", "label": "定期定額", "color": "indigo", "asset_class": "stock", "default_unit": "股", "is_active": True},
    {"id": "ma_saving", "label": "均線存", "color": "sky", "asset_class": "stock", "default_unit": "股", "is_active": True},
    {"id": "swing", "label": "單張波段", "color": "amber", "asset_class": "stock", "default_unit": "股", "is_active": True},
    {"id": "long_term", "label": "長期存股", "color": "emerald", "asset_class": "stock", "default_unit": "股", "is_active": True},
    {"id": "gold", "label": "黃金存摺", "color": "yellow", "asset_class": "gold", "default_unit": "公克", "is_active": True},
    {"id": "fx", "label": "外幣部位", "color": "teal", "asset_class": "fx", "default_unit": "元", "is_active": True},
    {"id": "other", "label": "其他", "color": "slate", "asset_class": "other", "default_unit": "單位", "is_active": True},
]

STRATEGY_LABELS: dict[str, str] = {
    s["id"]: s["label"] for s in DEFAULT_STRATEGIES
}


def get_wealth_strategies(db: Session) -> list[dict[str, Any]]:
    row = db.get(AppSetting, "wealth_strategies")
    if row and row.value:
        try:
            data = json.loads(row.value)
            if isinstance(data, list) and len(data) > 0:
                cleaned = []
                for item in data:
                    if not isinstance(item, dict) or not item.get("id") or not item.get("label"):
                        continue
                    cleaned.append(
                        {
                            "id": str(item["id"]).strip(),
                            "label": str(item["label"]).strip(),
                            "color": str(item.get("color") or "indigo").strip(),
                            "asset_class": str(item.get("asset_class") or "stock").strip(),
                            "default_unit": str(item.get("default_unit") or "股").strip(),
                            "is_active": bool(item.get("is_active", True)),
                        }
                    )
                if cleaned:
                    return cleaned
        except Exception:
            pass
    return [dict(s) for s in DEFAULT_STRATEGIES]


def save_wealth_strategies(db: Session, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        sid = str(item.get("id", "")).strip()
        label = str(item.get("label", "")).strip()
        if not sid or not label or sid in seen:
            continue
        seen.add(sid)
        cleaned.append(
            {
                "id": sid,
                "label": label,
                "color": str(item.get("color") or "indigo").strip(),
                "asset_class": str(item.get("asset_class") or "stock").strip(),
                "default_unit": str(item.get("default_unit") or "股").strip(),
                "is_active": bool(item.get("is_active", True)),
            }
        )
    if not cleaned:
        raise ValueError("至少需保留一個理財分類項目")

    # Prevent deleting a strategy still referenced by existing assets
    used_strategies = {
        a.strategy for a in db.scalars(select(Asset)).all() if a.strategy
    }
    missing = used_strategies - seen
    if missing:
        raise ValueError(
            f"分類代碼 {', '.join(sorted(missing))} 仍有既有理財標的在使用，請先將該標的改歸類，或改為「隱藏」而非刪除。"
        )

    payload = json.dumps(cleaned, ensure_ascii=False)
    row = db.get(AppSetting, "wealth_strategies")
    if row:
        row.value = payload
    else:
        db.add(AppSetting(key="wealth_strategies", value=payload))
    db.commit()
    return cleaned


def get_wealth_currencies(db: Session) -> list[dict[str, Any]]:
    row = db.get(AppSetting, "wealth_currencies")
    if row and row.value:
        try:
            data = json.loads(row.value)
            if isinstance(data, list) and len(data) > 0:
                cleaned = []
                has_twd = False
                for item in data:
                    if not isinstance(item, dict) or not item.get("code"):
                        continue
                    code = str(item["code"]).strip().upper()
                    if not code:
                        continue
                    if code == "TWD":
                        has_twd = True
                    cleaned.append(
                        {
                            "code": code,
                            "label": str(item.get("label") or code).strip(),
                            "symbol": str(item.get("symbol") or (f"{code} ")).strip(),
                            "default_fx_rate": 1.0 if code == "TWD" else max(0.0001, float(item.get("default_fx_rate") or 1.0)),
                            "is_active": True if code == "TWD" else bool(item.get("is_active", True)),
                        }
                    )
                if not has_twd:
                    cleaned.insert(0, dict(DEFAULT_CURRENCIES[0]))
                if cleaned:
                    return cleaned
        except Exception:
            pass
    return [dict(c) for c in DEFAULT_CURRENCIES]


def save_wealth_currencies(db: Session, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        code = str(item.get("code", "")).strip().upper()
        if not code or code in seen:
            continue
        seen.add(code)
        cleaned.append(
            {
                "code": code,
                "label": str(item.get("label") or code).strip(),
                "symbol": str(item.get("symbol") or f"{code} ").strip(),
                "default_fx_rate": 1.0 if code == "TWD" else max(0.0001, float(item.get("default_fx_rate") or 1.0)),
                "is_active": True if code == "TWD" else bool(item.get("is_active", True)),
            }
        )
    if "TWD" not in seen:
        cleaned.insert(0, dict(DEFAULT_CURRENCIES[0]))
        seen.add("TWD")

    # Prevent deleting a currency still referenced by existing term deposits or assets
    used_dep = {d.currency.upper() for d in db.scalars(select(TermDeposit)).all() if d.currency}
    used_ast = {a.currency.upper() for a in db.scalars(select(Asset)).all() if a.currency}
    missing = (used_dep | used_ast) - seen
    if missing:
        raise ValueError(
            f"幣別 {', '.join(sorted(missing))} 仍有既有定存或理財部位使用中，無法刪除（可改為取消勾選「啟用」隱藏）。"
        )

    payload = json.dumps(cleaned, ensure_ascii=False)
    row = db.get(AppSetting, "wealth_currencies")
    if row:
        row.value = payload
    else:
        db.add(AppSetting(key="wealth_currencies", value=payload))
    db.commit()
    return cleaned


def get_latest_manual_prices_and_fx(db: Session) -> tuple[dict[str, float], dict[str, float]]:
    """Return latest saved manual valuations for asset prices and FX rates."""
    currencies = get_wealth_currencies(db)
    fx_rates: dict[str, float] = {
        c["code"]: float(c["default_fx_rate"]) for c in currencies
    }
    rows = list(
        db.scalars(
            select(ManualValuation)
            .where(ManualValuation.target_type.in_(["asset", "fx_rate"]))
            .order_by(ManualValuation.valuation_date.asc(), ManualValuation.id.asc())
        ).all()
    )
    asset_prices: dict[str, float] = {}

    for r in rows:
        if r.target_type == "asset":
            asset_prices[r.target_code] = float(r.unit_price_or_rate)
        elif r.target_type == "fx_rate":
            fx_rates[r.target_code.upper()] = float(r.unit_price_or_rate)

    fx_rates["TWD"] = 1.0
    return asset_prices, fx_rates


def compute_asset_positions(
    db: Session,
    price_overrides: Optional[dict[str, float]] = None,
    fx_overrides: Optional[dict[str, float]] = None,
) -> tuple[list[dict[str, Any]], dict[str, float], dict[str, Any]]:
    """Compute moving-average cost, splits/rights, payback, unrealized/realized P&L, and TWD market value."""
    saved_prices, saved_fx = get_latest_manual_prices_and_fx(db)

    effective_fx = dict(saved_fx)
    if fx_overrides:
        for k, v in fx_overrides.items():
            if v is not None and float(v) > 0:
                effective_fx[k.upper()] = float(v)
    effective_fx["TWD"] = 1.0

    effective_prices = dict(saved_prices)
    if price_overrides:
        for k, v in price_overrides.items():
            if v is not None and float(v) >= 0:
                effective_prices[k] = float(v)

    assets = list(
        db.scalars(
            select(Asset)
            .options(joinedload(Asset.trades))
            .order_by(Asset.is_archived.asc(), Asset.asset_class.asc(), Asset.symbol.asc())
        )
        .unique()
        .all()
    )

    positions: list[dict[str, Any]] = []
    realized_events: list[dict[str, Any]] = []
    cash_income_events: list[dict[str, Any]] = []
    strategy_configs = get_wealth_strategies(db)
    strategy_label_map = {s["id"]: s["label"] for s in strategy_configs}
    today = date.today()
    this_year = today.year
    passive_this_year_twd = 0.0
    passive_all_time_twd = 0.0
    linked_passive_tx_ids: set[int] = set()
    realized_by_year: dict[str, float] = defaultdict(float)

    for a in assets:
        trades = sorted(a.trades, key=lambda t: (t.trade_date, t.id))
        qty = 0.0
        cost_basis = 0.0
        total_bought_cost = 0.0
        total_sold_proceeds = 0.0
        realized_pnl = 0.0
        dividend_income = 0.0
        interest_income = 0.0
        rebate_income = 0.0
        last_trade_price = 0.0
        first_buy_date: Optional[date] = None
        last_sell_date: Optional[date] = None
        last_trade_date: Optional[date] = None
        last_exit_tag: str = ""

        fx = effective_fx.get(a.currency.upper(), 1.0)
        strategy = a.strategy or ("gold" if a.asset_class == "gold" else "long_term")
        strat_label = strategy_label_map.get(strategy, STRATEGY_LABELS.get(strategy, strategy))

        for t in trades:
            last_trade_date = t.trade_date
            if t.trade_type in ("buy", "sell", "rights") and t.unit_price and t.unit_price > 0:
                last_trade_price = float(t.unit_price)

            if t.trade_type in ("buy", "rights"):
                if first_buy_date is None:
                    first_buy_date = t.trade_date
                gross = t.total_amount if t.total_amount > 0 else (t.quantity * t.unit_price + t.fee + t.tax)
                qty += float(t.quantity)
                cost_basis += float(gross)
                total_bought_cost += float(gross)
            elif t.trade_type == "split":
                # unit_price holds split ratio multiplier (e.g. 5 for 1-for-5 split)
                if t.unit_price and t.unit_price > 0:
                    qty = qty * float(t.unit_price)
                    if last_trade_price > 0:
                        last_trade_price = last_trade_price / float(t.unit_price)
                elif t.quantity != 0:
                    qty = max(0.0, qty + float(t.quantity))
            elif t.trade_type == "sell":
                sell_qty = float(t.quantity)
                last_sell_date = t.trade_date
                if t.exit_tag:
                    last_exit_tag = t.exit_tag
                net_proceeds = (
                    float(t.total_amount)
                    if t.total_amount > 0
                    else max(0.0, sell_qty * float(t.unit_price) - float(t.fee) - float(t.tax))
                )
                total_sold_proceeds += net_proceeds
                if qty > 1e-9 and sell_qty > 0:
                    avg_c = cost_basis / qty
                    matched_qty = min(sell_qty, qty)
                    removed_cost = avg_c * matched_qty
                    trade_pnl = net_proceeds - removed_cost
                    realized_pnl += trade_pnl
                    realized_by_year[str(t.trade_date.year)] += trade_pnl * fx
                    realized_events.append(
                        {
                            "trade_id": t.id,
                            "asset_id": a.id,
                            "symbol": a.symbol,
                            "asset_name": a.name,
                            "strategy": strategy,
                            "strategy_label": strat_label,
                            "currency": a.currency,
                            "unit_label": a.unit_label,
                            "sell_date": t.trade_date.isoformat(),
                            "first_buy_date": first_buy_date.isoformat() if first_buy_date else None,
                            "quantity": round(sell_qty, 4),
                            "unit_price": round(float(t.unit_price), 4),
                            "removed_cost": round(removed_cost, 2),
                            "removed_cost_twd": round(removed_cost * fx, 2),
                            "net_proceeds": round(net_proceeds, 2),
                            "net_proceeds_twd": round(net_proceeds * fx, 2),
                            "realized_pnl": round(trade_pnl, 2),
                            "realized_pnl_twd": round(trade_pnl * fx, 2),
                            "fx_rate": round(fx, 4),
                            "exit_tag": t.exit_tag or "",
                            "holding_days": max(0, (t.trade_date - first_buy_date).days)
                            if first_buy_date
                            else None,
                            "note": t.note or "",
                        }
                    )
                    qty = max(0.0, qty - sell_qty)
                    cost_basis = max(0.0, cost_basis - removed_cost)
                    if qty <= 1e-6:
                        qty = 0.0
                        cost_basis = 0.0
            elif t.trade_type in ("dividend", "interest", "rebate"):
                inc = float(t.total_amount if t.total_amount > 0 else t.quantity * t.unit_price)
                if t.trade_type == "dividend":
                    dividend_income += inc
                elif t.trade_type == "interest":
                    interest_income += inc
                else:
                    rebate_income += inc
                passive_all_time_twd += inc * fx
                if t.trade_date.year == this_year:
                    passive_this_year_twd += inc * fx
                if t.linked_tx_id:
                    linked_passive_tx_ids.add(t.linked_tx_id)
                cash_income_events.append(
                    {
                        "trade_id": t.id,
                        "asset_id": a.id,
                        "symbol": a.symbol,
                        "asset_name": a.name,
                        "currency": a.currency,
                        "trade_date": t.trade_date.isoformat(),
                        "trade_type": t.trade_type,
                        "amount": round(inc, 2),
                        "amount_twd": round(inc * fx, 2),
                    }
                )

        avg_cost = (cost_basis / qty) if qty > 1e-6 else 0.0
        is_open = qty > 1e-6
        if a.symbol in effective_prices:
            curr_price = effective_prices[a.symbol]
        elif a.asset_class == "deposit":
            curr_price = 1.0
        elif last_trade_price > 0:
            curr_price = last_trade_price
        else:
            curr_price = avg_cost

        market_value = qty * curr_price
        unrealized_pnl = (market_value - cost_basis) if is_open else 0.0
        cash_income = dividend_income + interest_income + rebate_income
        total_pnl = unrealized_pnl + realized_pnl + cash_income
        denom = cost_basis if (is_open and cost_basis > 0.01) else (total_bought_cost if total_bought_cost > 0.01 else 0.0)
        total_return_pct = round((total_pnl / denom) * 100.0, 2) if denom > 0.01 else 0.0
        unrealized_pct = round((unrealized_pnl / cost_basis) * 100.0, 2) if (is_open and cost_basis > 0.01) else 0.0

        recovered_amount = total_sold_proceeds + cash_income
        payback_pct = round((recovered_amount / total_bought_cost) * 100.0, 1) if total_bought_cost > 0.01 else 0.0
        is_house_money = bool(is_open and total_bought_cost > 0.01 and recovered_amount >= total_bought_cost)

        holding_days: Optional[int] = None
        if first_buy_date:
            end_ref = last_sell_date if (not is_open and last_sell_date) else today
            holding_days = max(0, (end_ref - first_buy_date).days)

        positions.append(
            {
                "id": a.id,
                "symbol": a.symbol,
                "name": a.name,
                "asset_class": a.asset_class,
                "asset_class_label": ASSET_CLASS_LABELS.get(a.asset_class, a.asset_class),
                "strategy": strategy,
                "strategy_label": strat_label,
                "institution": a.institution or "",
                "currency": a.currency,
                "unit_label": a.unit_label,
                "is_archived": bool(a.is_archived),
                "status": "open" if is_open else "closed",
                "quantity": round(qty, 4),
                "avg_cost": round(avg_cost, 4),
                "cost_basis": round(cost_basis, 2),
                "total_bought_cost": round(total_bought_cost, 2),
                "total_sold_proceeds": round(total_sold_proceeds, 2),
                "current_price": round(curr_price, 4),
                "fx_rate": round(fx, 4),
                "market_value": round(market_value, 2),
                "market_value_twd": round(market_value * fx, 2),
                "cost_basis_twd": round(cost_basis * fx, 2),
                "unrealized_pnl": round(unrealized_pnl, 2),
                "unrealized_pnl_twd": round(unrealized_pnl * fx, 2),
                "unrealized_pct": unrealized_pct,
                "realized_pnl": round(realized_pnl, 2),
                "realized_pnl_twd": round(realized_pnl * fx, 2),
                "dividend_income": round(dividend_income, 2),
                "interest_income": round(interest_income, 2),
                "rebate_income": round(rebate_income, 2),
                "cash_income_total": round(cash_income, 2),
                "total_pnl": round(total_pnl, 2),
                "total_pnl_twd": round(total_pnl * fx, 2),
                "total_return_pct": total_return_pct,
                "recovered_amount": round(recovered_amount, 2),
                "payback_pct": payback_pct,
                "is_house_money": is_house_money,
                "first_buy_date": first_buy_date.isoformat() if first_buy_date else None,
                "last_sell_date": last_sell_date.isoformat() if last_sell_date else None,
                "last_trade_date": last_trade_date.isoformat() if last_trade_date else None,
                "holding_days": holding_days,
                "last_exit_tag": last_exit_tag,
                "trade_count": len(trades),
            }
        )

    closed_or_realized = [
        p for p in positions if abs(p["realized_pnl_twd"]) > 0.01 or p["status"] == "closed"
    ]
    total_realized_twd = round(sum(p["realized_pnl_twd"] for p in positions), 2)
    win_count = sum(1 for p in closed_or_realized if (p["realized_pnl_twd"] + p["cash_income_total"] * p["fx_rate"]) > 0)
    loss_count = sum(1 for p in closed_or_realized if (p["realized_pnl_twd"] + p["cash_income_total"] * p["fx_rate"]) < 0)
    total_closed_eval = win_count + loss_count

    meta = {
        "portfolio_this_year_twd": round(passive_this_year_twd, 2),
        "portfolio_all_time_twd": round(passive_all_time_twd, 2),
        "linked_passive_tx_ids": linked_passive_tx_ids,
        "realized_events": realized_events,
        "cash_income_events": cash_income_events,
        "realized_summary": {
            "total_realized_pnl_twd": total_realized_twd,
            "total_cash_income_twd": round(passive_all_time_twd, 2),
            "total_realized_with_div_twd": round(total_realized_twd + passive_all_time_twd, 2),
            "win_count": win_count,
            "loss_count": loss_count,
            "win_rate_pct": round((win_count / total_closed_eval) * 100.0, 1) if total_closed_eval > 0 else 0.0,
            "by_year": [
                {"year": yr, "realized_pnl_twd": round(val, 2)}
                for yr, val in sorted(realized_by_year.items())
            ],
        },
    }
    return positions, effective_fx, meta


def compute_term_deposits(
    db: Session,
    effective_fx: dict[str, float],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = list(
        db.scalars(
            select(TermDeposit).order_by(
                TermDeposit.status.asc(),
                TermDeposit.maturity_date.asc().nullslast(),
                TermDeposit.bank_name.asc(),
                TermDeposit.id.desc(),
            )
        ).all()
    )
    acc_map = {a.id: a.name for a in db.scalars(select(Account)).all()}
    today = date.today()
    this_year = today.year

    items: list[dict[str, Any]] = []
    twd_active_total = 0.0
    fx_active_total_twd = 0.0
    total_active_cost_twd = 0.0
    total_active_fx_pnl_twd = 0.0
    est_annual_interest_total_twd = 0.0
    active_count = 0
    redeemed_count = 0
    maturing_soon_count = 0
    maturing_90d_count = 0
    maturing_90d_principal_twd = 0.0
    redeemed_interest_this_year_twd = 0.0
    linked_interest_tx_ids: set[int] = set()

    for d in rows:
        cur = d.currency.upper()
        fx = effective_fx.get(cur, 1.0)
        is_active = d.status == "active"

        if is_active:
            current_val_twd = round(d.principal * fx, 2)
            fx_pnl_twd = round(current_val_twd - d.cost_twd, 2)
            est_int_orig = round(d.principal * (d.annual_rate / 100.0), 2)
            est_int_twd = round(est_int_orig * fx, 2)
            days_left = (d.maturity_date - today).days if d.maturity_date else None
            maturing_soon = days_left is not None and days_left <= 30

            active_count += 1
            total_active_cost_twd += d.cost_twd
            total_active_fx_pnl_twd += fx_pnl_twd
            est_annual_interest_total_twd += est_int_twd
            if maturing_soon:
                maturing_soon_count += 1
            if days_left is not None and 0 <= days_left <= 90:
                maturing_90d_count += 1
                maturing_90d_principal_twd += current_val_twd
            if cur == "TWD":
                twd_active_total += current_val_twd
            else:
                fx_active_total_twd += current_val_twd
        else:
            redeemed_count += 1
            current_val_twd = round(d.redeem_twd if d.redeem_twd is not None else d.principal * (d.redeem_fx_rate or fx), 2)
            fx_pnl_twd = round(current_val_twd - d.cost_twd, 2)
            est_int_orig = 0.0
            est_int_twd = 0.0
            days_left = None
            maturing_soon = False
            if d.redeem_date and d.redeem_date.year == this_year and d.interest_earned > 0:
                eff_r = d.redeem_fx_rate if (cur != "TWD" and d.redeem_fx_rate) else fx
                redeemed_interest_this_year_twd += d.interest_earned * eff_r
            if d.interest_tx_id:
                linked_interest_tx_ids.add(d.interest_tx_id)

        items.append(
            {
                "id": d.id,
                "bank_name": d.bank_name,
                "name": d.name,
                "currency": cur,
                "principal": round(d.principal, 2),
                "cost_fx_rate": round(d.cost_fx_rate, 6),
                "cost_twd": round(d.cost_twd, 2),
                "annual_rate": round(d.annual_rate, 4),
                "start_date": d.start_date.isoformat(),
                "maturity_date": d.maturity_date.isoformat() if d.maturity_date else None,
                "term_months": d.term_months,
                "auto_renew": bool(d.auto_renew),
                "status": d.status,
                "redeem_date": d.redeem_date.isoformat() if d.redeem_date else None,
                "redeem_fx_rate": round(d.redeem_fx_rate, 6) if d.redeem_fx_rate else None,
                "redeem_twd": round(d.redeem_twd, 2) if d.redeem_twd is not None else None,
                "interest_earned": round(d.interest_earned, 2),
                "linked_account_id": d.linked_account_id,
                "linked_account_name": acc_map.get(d.linked_account_id, "") if d.linked_account_id else "",
                "open_tx_id": d.open_tx_id,
                "redeem_tx_id": d.redeem_tx_id,
                "interest_tx_id": d.interest_tx_id,
                "note": d.note or "",
                "current_fx_rate": round(fx, 4),
                "current_value_twd": current_val_twd,
                "fx_pnl_twd": fx_pnl_twd,
                "est_annual_interest": est_int_orig,
                "est_annual_interest_twd": est_int_twd,
                "days_to_maturity": days_left,
                "is_maturing_soon": maturing_soon,
            }
        )

    summary = {
        "active_count": active_count,
        "redeemed_count": redeemed_count,
        "maturing_soon_count": maturing_soon_count,
        "maturing_90d_count": maturing_90d_count,
        "maturing_90d_principal_twd": round(maturing_90d_principal_twd, 2),
        "twd_active_total": round(twd_active_total, 2),
        "fx_active_total_twd": round(fx_active_total_twd, 2),
        "total_active_twd": round(twd_active_total + fx_active_total_twd, 2),
        "total_active_cost_twd": round(total_active_cost_twd, 2),
        "total_active_fx_pnl_twd": round(total_active_fx_pnl_twd, 2),
        "est_annual_interest_twd": round(est_annual_interest_total_twd, 2),
        "redeemed_interest_this_year_twd": round(redeemed_interest_this_year_twd, 2),
        "linked_interest_tx_ids": linked_interest_tx_ids,
    }
    return items, summary


def compute_recurring_expenses(
    db: Session,
    effective_fx: dict[str, float],
    trailing_12m_expense: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = list(
        db.scalars(
            select(RecurringExpense).order_by(
                RecurringExpense.is_active.desc(),
                RecurringExpense.expense_tier.asc(),
                RecurringExpense.id.asc(),
            )
        ).all()
    )
    items: list[dict[str, Any]] = []
    monthly_essential = 0.0
    monthly_discretionary = 0.0

    for r in rows:
        fx = effective_fx.get(r.currency.upper(), 1.0)
        amt_twd = r.amount * fx
        monthly_twd = amt_twd / 12.0 if r.billing_cycle == "yearly" else amt_twd
        yearly_twd = amt_twd if r.billing_cycle == "yearly" else amt_twd * 12.0

        if r.is_active:
            if r.expense_tier == "discretionary":
                monthly_discretionary += monthly_twd
            else:
                monthly_essential += monthly_twd

        items.append(
            {
                "id": r.id,
                "name": r.name,
                "amount": round(r.amount, 2),
                "currency": r.currency,
                "billing_cycle": r.billing_cycle,
                "expense_tier": r.expense_tier,
                "category_id": r.category_id,
                "account_id": r.account_id,
                "is_active": bool(r.is_active),
                "note": r.note or "",
                "monthly_twd": round(monthly_twd, 2),
                "yearly_twd": round(yearly_twd, 2),
            }
        )

    yearly_essential = round(monthly_essential * 12.0, 2)
    yearly_discretionary = round(monthly_discretionary * 12.0, 2)
    yearly_total = round(yearly_essential + yearly_discretionary, 2)

    summary = {
        "monthly_essential_twd": round(monthly_essential, 2),
        "yearly_essential_twd": yearly_essential,
        "monthly_discretionary_twd": round(monthly_discretionary, 2),
        "yearly_discretionary_twd": yearly_discretionary,
        "monthly_total_budget_twd": round(monthly_essential + monthly_discretionary, 2),
        "yearly_total_budget_twd": yearly_total,
        "actual_trailing_12m_twd": round(trailing_12m_expense, 2),
        "budget_vs_actual_diff_twd": round(yearly_total - trailing_12m_expense, 2),
    }
    return items, summary


def compute_milestones(
    db: Session,
    net_worth_twd: float,
    est_monthly_passive_twd: float,
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(FinancialMilestone).order_by(
                FinancialMilestone.target_year.asc(),
                FinancialMilestone.sort_order.asc(),
                FinancialMilestone.id.asc(),
            )
        ).all()
    )
    this_year = date.today().year
    out = []
    for m in rows:
        nw_pct = None
        nw_gap = None
        if m.target_net_worth and m.target_net_worth > 0:
            nw_pct = round((net_worth_twd / m.target_net_worth) * 100.0, 1)
            nw_gap = round(max(0.0, m.target_net_worth - net_worth_twd), 2)

        passive_pct = None
        if m.target_passive_monthly and m.target_passive_monthly > 0:
            passive_pct = round((est_monthly_passive_twd / m.target_passive_monthly) * 100.0, 1)

        out.append(
            {
                "id": m.id,
                "target_year": m.target_year,
                "roc_year": m.target_year - 1911,
                "target_age": m.target_age,
                "title": m.title,
                "milestone_type": m.milestone_type,
                "target_net_worth": m.target_net_worth,
                "target_passive_monthly": m.target_passive_monthly,
                "service_years": m.service_years,
                "note": m.note or "",
                "sort_order": m.sort_order,
                "years_left": m.target_year - this_year,
                "net_worth_progress_pct": nw_pct,
                "net_worth_gap_twd": nw_gap,
                "passive_progress_pct": passive_pct,
            }
        )
    return out


def compute_monthly_loan_payment(principal: float, annual_rate_pct: float, total_months: int) -> float:
    if principal <= 0 or total_months <= 0:
        return 0.0
    r = (annual_rate_pct / 100.0) / 12.0
    if r <= 0:
        return round(principal / total_months, 2)
    factor = (1 + r) ** total_months
    return round(principal * (r * factor) / (factor - 1), 2)


def compute_cashflow_calendar(
    deposits: list[dict[str, Any]],
    positions: list[dict[str, Any]],
    cash_income_events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build a rolling 12-month projected passive cashflow calendar (CD interest/maturities + trailing dividend cadence)."""
    today = date.today()
    months: list[dict[str, Any]] = []
    month_map: dict[str, dict[str, Any]] = {}
    cal_month_to_key: dict[int, str] = {}

    for offset in range(12):
        y = today.year + (today.month - 1 + offset) // 12
        m = (today.month - 1 + offset) % 12 + 1
        key = f"{y:04d}-{m:02d}"
        entry = {
            "month": key,
            "label": f"{m}月" if y == today.year else f"{y % 100}/{m}月",
            "deposit_interest_twd": 0.0,
            "est_dividend_twd": 0.0,
            "total_passive_twd": 0.0,
            "maturing_principal_twd": 0.0,
            "maturing_count": 0,
            "maturing_items": [],
            "dividend_items": [],
        }
        months.append(entry)
        month_map[key] = entry
        cal_month_to_key[m] = key

    # 1. Active term deposits maturing in the 12-month window
    for d in deposits:
        if d["status"] != "active" or not d.get("maturity_date"):
            continue
        m_key = d["maturity_date"][:7]
        if m_key not in month_map:
            continue
        term_m = d.get("term_months") or 12
        term_interest_twd = round(d["est_annual_interest_twd"] * (term_m / 12.0), 2)
        bucket = month_map[m_key]
        bucket["deposit_interest_twd"] += term_interest_twd
        bucket["maturing_principal_twd"] += d["current_value_twd"]
        bucket["maturing_count"] += 1
        bucket["maturing_items"].append(
            f"{d['bank_name']} {d['name']} ({d['currency']} {d['principal']:,.0f})"
        )

    # 2. Trailing 12-month dividend cadence for currently open positions
    open_asset_ids = {p["id"] for p in positions if p["status"] == "open" and not p["is_archived"]}
    one_year_ago_str = date(today.year - 1, today.month, today.day).isoformat()
    # Deduplicate by (asset_id, cal_month) taking the most recent year's payout for each month
    latest_div_by_asset_month: dict[tuple[int, int], tuple[str, float, str]] = {}
    for ev in cash_income_events:
        if ev["trade_type"] != "dividend" or ev["asset_id"] not in open_asset_ids:
            continue
        if ev["trade_date"] < one_year_ago_str:
            continue
        cal_m = int(ev["trade_date"][5:7])
        k = (ev["asset_id"], cal_m)
        prev = latest_div_by_asset_month.get(k)
        if prev is None or ev["trade_date"] >= prev[0]:
            latest_div_by_asset_month[k] = (ev["trade_date"], float(ev["amount_twd"]), ev["symbol"])

    for (_, cal_m), (_, amt_twd, sym) in latest_div_by_asset_month.items():
        m_key = cal_month_to_key.get(cal_m)
        if not m_key:
            continue
        bucket = month_map[m_key]
        bucket["est_dividend_twd"] += amt_twd
        bucket["dividend_items"].append(f"{sym} (~NT${amt_twd:,.0f})")

    for b in months:
        b["deposit_interest_twd"] = round(b["deposit_interest_twd"], 2)
        b["est_dividend_twd"] = round(b["est_dividend_twd"], 2)
        b["total_passive_twd"] = round(b["deposit_interest_twd"] + b["est_dividend_twd"], 2)
        b["maturing_principal_twd"] = round(b["maturing_principal_twd"], 2)

    return months


def compute_wealth_overview(
    db: Session,
    price_overrides: Optional[dict[str, float]] = None,
    fx_overrides: Optional[dict[str, float]] = None,
) -> dict[str, Any]:
    positions, fx_rates, pos_meta = compute_asset_positions(db, price_overrides, fx_overrides)
    deposits, dep_summary = compute_term_deposits(db, fx_rates)
    accounts = compute_account_balances(db)

    # 1. Liquid cash & foreign currency bank/cash accounts (excluding investment clearing accounts)
    twd_cash_bank = 0.0
    fx_cash_bank_twd = 0.0
    credit_card_debt_twd = 0.0

    for acc in accounts:
        if not acc["is_active"]:
            continue
        bal = float(acc["current_balance"])
        fx = fx_rates.get(acc["currency"].upper(), 1.0)
        if acc["account_type"] in ("cash", "bank", "ewallet"):
            if acc["currency"].upper() == "TWD":
                twd_cash_bank += bal
            else:
                fx_cash_bank_twd += bal * fx
        elif acc["account_type"] == "credit_card" and bal < 0:
            credit_card_debt_twd += abs(bal) * fx

    # 2. Unsettled advances receivable
    open_advances = list(
        db.scalars(select(AdvanceItem).where(AdvanceItem.status.in_(["open", "partial"]))).all()
    )
    advances_receivable_twd = sum(max(0.0, it.amount - it.settled_amount) for it in open_advances)

    # 3. Portfolio assets by class (stocks, gold, fx positions, legacy deposit assets)
    by_class_twd: dict[str, float] = defaultdict(float)
    portfolio_market_twd = 0.0
    portfolio_cost_twd = 0.0
    portfolio_unrealized_twd = 0.0
    portfolio_total_pnl_twd = 0.0

    for p in positions:
        mv = p["market_value_twd"]
        by_class_twd[p["asset_class"]] += mv
        portfolio_market_twd += mv
        portfolio_cost_twd += p["cost_basis_twd"]
        portfolio_unrealized_twd += p["unrealized_pnl_twd"]
        portfolio_total_pnl_twd += p["total_pnl_twd"]

    # 4. Liabilities (mortgages / loans)
    liabs = list(
        db.scalars(
            select(Liability)
            .options(joinedload(Liability.payments))
            .order_by(Liability.is_active.desc(), Liability.id.asc())
        )
        .unique()
        .all()
    )
    liabilities_out = []
    loan_remaining_total = 0.0
    for lb in liabs:
        paid_principal = sum(p.principal_paid for p in lb.payments)
        paid_interest = sum(p.interest_paid for p in lb.payments)
        est_monthly = compute_monthly_loan_payment(lb.principal_total, lb.annual_rate, lb.total_months)
        if lb.is_active:
            loan_remaining_total += lb.remaining_principal
        liabilities_out.append(
            {
                "id": lb.id,
                "name": lb.name,
                "loan_type": lb.loan_type,
                "principal_total": round(lb.principal_total, 2),
                "remaining_principal": round(lb.remaining_principal, 2),
                "annual_rate": lb.annual_rate,
                "total_months": lb.total_months,
                "start_date": lb.start_date.isoformat(),
                "is_active": lb.is_active,
                "est_monthly_payment": est_monthly,
                "paid_principal_total": round(paid_principal, 2),
                "paid_interest_total": round(paid_interest, 2),
                "payments_count": len(lb.payments),
                "repaid_pct": round(
                    ((lb.principal_total - lb.remaining_principal) / lb.principal_total) * 100.0, 2
                )
                if lb.principal_total > 0
                else 0.0,
            }
        )

    # 5. Totals & Net Worth
    deposits_market_twd = dep_summary["total_active_twd"]
    total_assets_twd = round(
        twd_cash_bank
        + fx_cash_bank_twd
        + portfolio_market_twd
        + deposits_market_twd
        + advances_receivable_twd,
        2,
    )
    total_liabilities_twd = round(credit_card_debt_twd + loan_remaining_total, 2)
    net_worth_twd = round(total_assets_twd - total_liabilities_twd, 2)

    # 6. Emergency Fund Months (pure liquid TWD cash/bank/ewallet buffer without breaking CDs)
    today = date.today()
    one_year_ago = datetime(today.year - 1, today.month, today.day, 0, 0, 0)
    exp_rows = db.execute(
        select(Transaction.amount, Category.is_advance_related)
        .outerjoin(Category, Transaction.category_id == Category.id)
        .where(
            Transaction.tx_type == "expense",
            Transaction.currency == "TWD",
            Transaction.occurred_at >= one_year_ago,
        )
    ).all()
    trailing_12m_expense = sum(amt for amt, is_adv in exp_rows if not is_adv)
    avg_monthly_expense = round(trailing_12m_expense / 12.0, 2) if trailing_12m_expense > 0 else 0.0
    emergency_cash_pool = max(0.0, twd_cash_bank)
    emergency_months = (
        round(emergency_cash_pool / avg_monthly_expense, 1) if avg_monthly_expense > 0 else 0.0
    )

    # 7. Passive Income (ZERO double-counting: exclude ledger txs already linked to AssetTrade or TermDeposit)
    year_start = datetime(today.year, 1, 1, 0, 0, 0)
    linked_tx_ids = pos_meta["linked_passive_tx_ids"] | dep_summary["linked_interest_tx_ids"]
    ledger_passive_rows = db.execute(
        select(Transaction.id, Transaction.amount)
        .join(Category, Transaction.category_id == Category.id)
        .where(
            Transaction.tx_type == "income",
            Transaction.currency == "TWD",
            Transaction.occurred_at >= year_start,
            Category.parent_name == "投資所得",
        )
    ).all()
    ledger_passive_unlinked = round(
        sum(amt for tx_id, amt in ledger_passive_rows if tx_id not in linked_tx_ids), 2
    )
    portfolio_passive_this_year = round(
        pos_meta["portfolio_this_year_twd"] + dep_summary["redeemed_interest_this_year_twd"], 2
    )
    passive_income_this_year_twd = round(ledger_passive_unlinked + portfolio_passive_this_year, 2)
    est_annual_passive_twd = round(
        dep_summary["est_annual_interest_twd"] + pos_meta["portfolio_this_year_twd"], 2
    )
    est_monthly_passive_twd = round(est_annual_passive_twd / 12.0, 2)

    # 8. Allocation Breakdown (separating FX Term Deposits vs FX Cash/Bank!)
    raw_alloc = [
        {"name": "台幣活存與現金", "value": round(max(0.0, twd_cash_bank), 2)},
        {"name": "台幣定存", "value": round(max(0.0, dep_summary["twd_active_total"] + by_class_twd["deposit"]), 2)},
        {"name": "股票 / ETF", "value": round(max(0.0, by_class_twd["stock"]), 2)},
        {"name": "債券", "value": round(max(0.0, by_class_twd["bond"]), 2)},
        {"name": "基金", "value": round(max(0.0, by_class_twd["fund"]), 2)},
        {"name": "外幣定存", "value": round(max(0.0, dep_summary["fx_active_total_twd"]), 2)},
        {"name": "外幣現金與活存", "value": round(max(0.0, fx_cash_bank_twd + by_class_twd["fx"]), 2)},
        {"name": "黃金存摺", "value": round(max(0.0, by_class_twd["gold"]), 2)},
        {"name": "其他理財", "value": round(max(0.0, by_class_twd["other"]), 2)},
        {"name": "代墊應收款", "value": round(max(0.0, advances_receivable_twd), 2)},
    ]
    allocation = [item for item in raw_alloc if item["value"] > 0.01]

    # 9. Net Worth Snapshots history
    snap_rows = list(
        db.scalars(
            select(ManualValuation)
            .where(
                ManualValuation.target_type == "net_worth_snapshot",
                ManualValuation.is_snapshot.is_(True),
            )
            .order_by(ManualValuation.valuation_date.asc(), ManualValuation.id.asc())
        ).all()
    )
    snapshots = []
    for s in snap_rows:
        meta: dict[str, Any] = {}
        if s.note:
            try:
                meta = json.loads(s.note)
            except Exception:
                meta = {"note": s.note}
        snapshots.append(
            {
                "id": s.id,
                "date": s.valuation_date.isoformat(),
                "net_worth_twd": round(float(s.unit_price_or_rate), 2),
                "total_assets_twd": round(float(meta.get("total_assets_twd", s.unit_price_or_rate)), 2),
                "total_liabilities_twd": round(float(meta.get("total_liabilities_twd", 0.0)), 2),
                "portfolio_market_twd": round(float(meta.get("portfolio_market_twd", 0.0)), 2),
                "deposits_total_twd": round(float(meta.get("deposits_total_twd", 0.0)), 2),
                "breakdown": meta.get("breakdown", None),
                "note": meta.get("note", ""),
            }
        )

    # 10. Recurring expenses, milestones, cashflow health & customizable wealth settings
    recurring_items, recurring_summary = compute_recurring_expenses(db, fx_rates, trailing_12m_expense)
    milestones = compute_milestones(db, net_worth_twd, est_monthly_passive_twd)
    cashflow_calendar = compute_cashflow_calendar(deposits, positions, pos_meta["cash_income_events"])
    strategies = get_wealth_strategies(db)
    currencies = get_wealth_currencies(db)

    essential_monthly = recurring_summary["monthly_essential_twd"]
    essential_coverage_pct = (
        round((est_monthly_passive_twd / essential_monthly) * 100.0, 1) if essential_monthly > 0.01 else 0.0
    )
    actual_coverage_pct = (
        round((est_monthly_passive_twd / avg_monthly_expense) * 100.0, 1) if avg_monthly_expense > 0.01 else 0.0
    )
    earning_assets_twd = round(
        max(0.0, deposits_market_twd + by_class_twd["stock"] + by_class_twd["bond"] + by_class_twd["fund"] + by_class_twd["deposit"]),
        2,
    )
    idle_cash_twd = round(max(0.0, twd_cash_bank + fx_cash_bank_twd + by_class_twd["fx"]), 2)
    earning_asset_ratio_pct = (
        round((earning_assets_twd / total_assets_twd) * 100.0, 1) if total_assets_twd > 0.01 else 0.0
    )

    return {
        "kpis": {
            "total_assets_twd": total_assets_twd,
            "total_liabilities_twd": total_liabilities_twd,
            "net_worth_twd": net_worth_twd,
            "twd_cash_bank": round(twd_cash_bank, 2),
            "fx_cash_bank_twd": round(fx_cash_bank_twd, 2),
            "liquid_cash_total_twd": round(twd_cash_bank + fx_cash_bank_twd, 2),
            "advances_receivable_twd": round(advances_receivable_twd, 2),
            "portfolio_market_twd": round(portfolio_market_twd, 2),
            "portfolio_cost_twd": round(portfolio_cost_twd, 2),
            "portfolio_unrealized_twd": round(portfolio_unrealized_twd, 2),
            "portfolio_total_pnl_twd": round(portfolio_total_pnl_twd, 2),
            "deposits_market_twd": round(deposits_market_twd, 2),
            "deposits_twd_active": dep_summary["twd_active_total"],
            "deposits_fx_active_twd": dep_summary["fx_active_total_twd"],
            "deposits_est_annual_interest_twd": dep_summary["est_annual_interest_twd"],
            "maturing_90d_count": dep_summary["maturing_90d_count"],
            "maturing_90d_principal_twd": dep_summary["maturing_90d_principal_twd"],
            "credit_card_debt_twd": round(credit_card_debt_twd, 2),
            "loan_remaining_total": round(loan_remaining_total, 2),
            "avg_monthly_expense_twd": avg_monthly_expense,
            "emergency_months": emergency_months,
            "passive_income_this_year_twd": passive_income_this_year_twd,
            "ledger_passive_this_year_twd": ledger_passive_unlinked,
            "portfolio_passive_this_year_twd": portfolio_passive_this_year,
            "est_annual_passive_twd": est_annual_passive_twd,
            "est_monthly_passive_twd": est_monthly_passive_twd,
            "essential_coverage_pct": essential_coverage_pct,
            "actual_coverage_pct": actual_coverage_pct,
            "earning_assets_twd": earning_assets_twd,
            "idle_cash_twd": idle_cash_twd,
            "earning_asset_ratio_pct": earning_asset_ratio_pct,
        },
        "fx_rates": fx_rates,
        "strategies": strategies,
        "currencies": currencies,
        "positions": positions,
        "realized_summary": pos_meta["realized_summary"],
        "realized_events": pos_meta["realized_events"],
        "cash_income_events": pos_meta["cash_income_events"],
        "cashflow_calendar": cashflow_calendar,
        "deposits": deposits,
        "deposit_summary": {
            k: v for k, v in dep_summary.items() if k != "linked_interest_tx_ids"
        },
        "recurring_expenses": recurring_items,
        "recurring_summary": recurring_summary,
        "milestones": milestones,
        "allocation": allocation,
        "liabilities": liabilities_out,
        "snapshots": snapshots,
    }


def save_wealth_snapshot(
    db: Session,
    valuation_date: date,
    asset_prices: dict[str, float],
    fx_rates: dict[str, float],
    note: str = "",
) -> dict[str, Any]:
    """Persist manual asset prices, FX rates, and a timestamped Net Worth snapshot."""
    for sym, price in asset_prices.items():
        if price is not None and float(price) >= 0:
            db.add(
                ManualValuation(
                    valuation_date=valuation_date,
                    target_type="asset",
                    target_code=sym.strip(),
                    unit_price_or_rate=float(price),
                    is_snapshot=False,
                )
            )

    for code, rate in fx_rates.items():
        code_u = code.strip().upper()
        if code_u != "TWD" and rate is not None and float(rate) > 0:
            db.add(
                ManualValuation(
                    valuation_date=valuation_date,
                    target_type="fx_rate",
                    target_code=code_u,
                    unit_price_or_rate=float(rate),
                    is_snapshot=False,
                )
            )
    db.flush()

    overview = compute_wealth_overview(db, price_overrides=asset_prices, fx_overrides=fx_rates)
    kpis = overview["kpis"]
    breakdown = {item["name"]: item["value"] for item in overview["allocation"]}
    snap_meta = {
        "total_assets_twd": kpis["total_assets_twd"],
        "total_liabilities_twd": kpis["total_liabilities_twd"],
        "portfolio_market_twd": kpis["portfolio_market_twd"],
        "deposits_total_twd": kpis["deposits_market_twd"],
        "twd_cash_bank": kpis["twd_cash_bank"],
        "breakdown": breakdown,
        "note": note.strip(),
    }
    snap = ManualValuation(
        valuation_date=valuation_date,
        target_type="net_worth_snapshot",
        target_code="NET_WORTH_TWD",
        unit_price_or_rate=kpis["net_worth_twd"],
        is_snapshot=True,
        note=json.dumps(snap_meta, ensure_ascii=False),
    )
    db.add(snap)
    db.commit()
    return compute_wealth_overview(db)
