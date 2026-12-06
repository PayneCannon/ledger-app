from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import json
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.config import get_default_baseline_date
from app.models import Account, AppSetting, Category, ManualValuation, Transaction

DEFAULT_ANALYTICS_FX_RATES: dict[str, float] = {
    "TWD": 1.0,
    "USD": 32.0,
    "CNY": 4.45,
    "JPY": 0.21,
}


def _to_dec(val: Any) -> Decimal:
    return Decimal(str(val or 0.0))


def _dec_round2(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def get_fx_rates_to_twd(db: Session) -> dict[str, float]:
    """Resolve latest currency -> TWD exchange rates from wealth settings & manual valuations."""
    rates: dict[str, float] = dict(DEFAULT_ANALYTICS_FX_RATES)
    setting = db.get(AppSetting, "wealth_currencies")
    if setting and setting.value:
        try:
            data = json.loads(setting.value)
            if isinstance(data, list):
                for item in data:
                    if not isinstance(item, dict) or not item.get("code"):
                        continue
                    code = str(item["code"]).strip().upper()
                    fx = float(item.get("default_fx_rate") or 0.0)
                    if code and fx > 0:
                        rates[code] = fx
        except Exception:
            pass

    val_rows = db.scalars(
        select(ManualValuation)
        .where(ManualValuation.target_type == "fx_rate")
        .order_by(ManualValuation.valuation_date.asc(), ManualValuation.id.asc())
    ).all()
    for r in val_rows:
        code = (r.target_code or "").strip().upper()
        if code and float(r.unit_price_or_rate or 0.0) > 0:
            rates[code] = float(r.unit_price_or_rate)

    rates["TWD"] = 1.0
    return rates


def get_baseline_date(db: Session) -> date:
    setting = db.get(AppSetting, "baseline_date")
    if setting:
        try:
            return date.fromisoformat(setting.value)
        except ValueError:
            pass
    return date.fromisoformat(get_default_baseline_date())


def ensure_default_baseline_date(db: Session) -> str:
    """Persist a fixed baseline_date in app_settings on first boot if not already set."""
    setting = db.get(AppSetting, "baseline_date")
    if setting and setting.value and setting.value.strip():
        try:
            date.fromisoformat(setting.value.strip())
            return setting.value.strip()
        except ValueError:
            pass
    default_val = get_default_baseline_date()
    if setting is None:
        db.add(AppSetting(key="baseline_date", value=default_val))
    else:
        setting.value = default_val
    db.commit()
    return default_val


def compute_account_balances(db: Session, as_of: Optional[date] = None) -> list[dict[str, Any]]:
    global_baseline = get_baseline_date(db)
    accounts = list(
        db.scalars(select(Account).order_by(Account.sort_order.asc(), Account.name.asc())).all()
    )
    acc_map = {a.id: a for a in accounts}
    balances = {a.id: _to_dec(a.opening_balance) for a in accounts}
    effective_dates = {a.id: (a.opening_date or global_baseline) for a in accounts}
    tx_since_baseline = defaultdict(int)
    tx_total = defaultdict(int)
    tx_up_to_today = defaultdict(int)
    unreconciled_up_to_today = defaultdict(int)
    today = as_of or date.today()

    # Fetch lightweight tuples for fast aggregation across 6,700+ rows
    rows = db.execute(
        select(
            Transaction.occurred_at,
            Transaction.tx_type,
            Transaction.account_id,
            Transaction.to_account_id,
            Transaction.amount,
            Transaction.to_amount,
            Transaction.is_cross_currency,
            Transaction.is_reconciled,
        )
    ).all()

    for occurred_at, tx_type, acc_id, to_acc_id, amount, to_amount, is_cross, is_rec in rows:
        tx_date = occurred_at.date()
        is_upto_today = tx_date <= today
        if acc_id in acc_map:
            tx_total[acc_id] += 1
            if is_upto_today:
                tx_up_to_today[acc_id] += 1
                if not is_rec:
                    unreconciled_up_to_today[acc_id] += 1
        if to_acc_id in acc_map and to_acc_id != acc_id:
            tx_total[to_acc_id] += 1
            if is_upto_today:
                tx_up_to_today[to_acc_id] += 1
                if not is_rec:
                    unreconciled_up_to_today[to_acc_id] += 1

        if acc_id in acc_map and is_upto_today and tx_date >= effective_dates[acc_id]:
            tx_since_baseline[acc_id] += 1
            amt_dec = _to_dec(amount)
            if tx_type == "income":
                balances[acc_id] += amt_dec
            elif tx_type == "expense":
                balances[acc_id] -= amt_dec
            elif tx_type in ("transfer", "advance_out", "advance_reimburse", "advance_settle"):
                balances[acc_id] -= amt_dec
            elif tx_type in ("balance_adjust", "liability_adjust", "receivable_adjust"):
                balances[acc_id] += amt_dec

        if to_acc_id in acc_map and is_upto_today and tx_date >= effective_dates[to_acc_id]:
            tx_since_baseline[to_acc_id] += 1
            if tx_type in ("transfer", "advance_out", "advance_reimburse", "advance_settle"):
                if is_cross and to_amount is None:
                    # Skip raw amount on historical cross-currency transfers without target amount
                    pass
                else:
                    in_dec = _to_dec(to_amount if to_amount is not None else amount)
                    balances[to_acc_id] += in_dec

    result = []
    for a in accounts:
        result.append(
            {
                "id": a.id,
                "name": a.name,
                "account_type": a.account_type,
                "currency": a.currency,
                "opening_balance": _dec_round2(_to_dec(a.opening_balance)),
                "opening_date": effective_dates[a.id],
                "current_balance": _dec_round2(balances[a.id]),
                "tx_count_since_baseline": tx_since_baseline[a.id],
                "total_tx_count": tx_total[a.id],
                "tx_count_up_to_today": tx_up_to_today[a.id],
                "unreconciled_count": unreconciled_up_to_today[a.id],
                "is_active": a.is_active,
                "sort_order": a.sort_order,
            }
        )
    return result


def compute_single_account_balance(db: Session, account_id: int) -> Optional[dict[str, Any]]:
    for item in compute_account_balances(db):
        if item["id"] == account_id:
            return item
    return None


def _shift_date_months(d: date, months: int) -> date:
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    # Clamp day to end of month
    import calendar
    max_day = calendar.monthrange(y, m)[1]
    return date(y, m, min(d.day, max_day))


def _resolve_compare_range(start_date: date, end_date: date, compare: str) -> Optional[tuple[date, date]]:
    if compare == "yoy":
        return (_shift_date_months(start_date, -12), _shift_date_months(end_date, -12))
    if compare == "mom":
        # If it's roughly a calendar month range, shift by 1 month; otherwise shift by exact span
        span_days = (end_date - start_date).days + 1
        if start_date.day == 1 and 27 <= span_days <= 32:
            prev_start = _shift_date_months(start_date, -1)
            import calendar
            prev_end = date(prev_start.year, prev_start.month, calendar.monthrange(prev_start.year, prev_start.month)[1])
            return (prev_start, prev_end)
        prev_end = start_date - timedelta(days=1)
        prev_start = prev_end - timedelta(days=span_days - 1)
        return (prev_start, prev_end)
    return None


def _bucket_key(dt: datetime, granularity: str) -> str:
    if granularity == "day":
        return dt.strftime("%Y-%m-%d")
    if granularity == "week":
        iso = dt.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    if granularity == "year":
        return dt.strftime("%Y")
    return dt.strftime("%Y-%m")


def _pct_change(curr: float, prev: float) -> Optional[float]:
    if abs(prev) < 0.01:
        return None
    return round(((curr - prev) / abs(prev)) * 100.0, 2)


def compute_analytics(
    db: Session,
    start_date: date,
    end_date: date,
    exclude_advances: bool = True,
    currency: str = "TWD",
    compare: str = "yoy",
    granularity: str = "auto",
) -> dict[str, Any]:
    start_dt = datetime(start_date.year, start_date.month, start_date.day, 0, 0, 0)
    end_dt = datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59)

    span_days = (end_date - start_date).days + 1
    if granularity == "auto":
        if span_days <= 45:
            granularity = "day"
        elif span_days <= 180:
            granularity = "week"
        elif span_days <= 1100:
            granularity = "month"
        else:
            granularity = "month"

    # Global data bounds
    min_dt, max_dt = db.execute(
        select(func.min(Transaction.occurred_at), func.max(Transaction.occurred_at))
    ).one()

    def _query_period(p_start: datetime, p_end: datetime) -> list[Transaction]:
        q = (
            select(Transaction)
            .options(joinedload(Transaction.category), joinedload(Transaction.account))
            .where(
                Transaction.occurred_at >= p_start,
                Transaction.occurred_at <= p_end,
                Transaction.tx_type.in_(["expense", "income"]),
            )
            .order_by(Transaction.occurred_at.asc())
        )
        return list(db.scalars(q).all())

    all_rows = _query_period(start_dt, end_dt)

    # Track currency distribution in this range before filtering
    currency_counts: dict[str, int] = defaultdict(int)
    for tx in all_rows:
        currency_counts[tx.currency or "TWD"] += 1

    if currency != "ALL":
        rows = [tx for tx in all_rows if (tx.currency or "TWD") == currency]
        fx_rates: dict[str, float] = {}
    else:
        rows = all_rows
        fx_rates = get_fx_rates_to_twd(db)

    fx_rates_used: dict[str, float] = {}
    missing_fx_currencies: set[str] = set()
    missing_fx_tx_count = 0

    def _effective_amount(tx: Transaction, *, count_missing: bool = False) -> Optional[float]:
        nonlocal missing_fx_tx_count
        if currency != "ALL":
            return float(tx.amount)
        tx_cur = (tx.currency or "TWD").strip().upper()
        if tx_cur == "TWD":
            rate = 1.0
        elif tx.fx_rate and float(tx.fx_rate) > 0:
            rate = float(tx.fx_rate)
        elif tx_cur in fx_rates and fx_rates[tx_cur] > 0:
            rate = fx_rates[tx_cur]
        else:
            missing_fx_currencies.add(tx_cur)
            if count_missing:
                missing_fx_tx_count += 1
            return None
        fx_rates_used[tx_cur] = rate
        return float(tx.amount) * rate

    total_income = 0.0
    total_expense = 0.0
    excluded_adv_expense = 0.0
    excluded_adv_income = 0.0
    tx_count = 0

    trend_map: dict[str, dict[str, float]] = defaultdict(lambda: {"income": 0.0, "expense": 0.0})
    exp_parent_map: dict[str, dict[str, Any]] = {}
    inc_parent_map: dict[str, dict[str, Any]] = {}
    expense_txs: list[tuple[Transaction, float]] = []
    by_currency_raw: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"income": 0.0, "expense": 0.0, "tx_count": 0}
    )

    for tx in rows:
        cat = tx.category
        is_adv = bool(cat and cat.is_advance_related)
        if exclude_advances and is_adv:
            eff_adv = _effective_amount(tx, count_missing=False)
            if eff_adv is not None:
                if tx.tx_type == "expense":
                    excluded_adv_expense += eff_adv
                else:
                    excluded_adv_income += eff_adv
            continue

        tx_cur = (tx.currency or "TWD").strip().upper()
        by_currency_raw[tx_cur]["tx_count"] += 1
        if tx.tx_type == "income":
            by_currency_raw[tx_cur]["income"] += float(tx.amount)
        else:
            by_currency_raw[tx_cur]["expense"] += float(tx.amount)

        eff_amt = _effective_amount(tx, count_missing=True)
        if eff_amt is None:
            # Skip unconverted currencies from TWD aggregation instead of assuming rate=1.0
            continue

        tx_count += 1
        bkey = _bucket_key(tx.occurred_at, granularity)
        parent_name = cat.parent_name if cat else "未分類"
        child_name = cat.name if cat else "未分類"
        cat_id = cat.id if cat else None

        if tx.tx_type == "income":
            total_income += eff_amt
            trend_map[bkey]["income"] += eff_amt
            target_map = inc_parent_map
        else:
            total_expense += eff_amt
            trend_map[bkey]["expense"] += eff_amt
            target_map = exp_parent_map
            expense_txs.append((tx, eff_amt))

        if parent_name not in target_map:
            target_map[parent_name] = {"parent_name": parent_name, "total": 0.0, "count": 0, "children": {}}
        p_entry = target_map[parent_name]
        p_entry["total"] += eff_amt
        p_entry["count"] += 1

        c_key = (cat_id, child_name)
        if c_key not in p_entry["children"]:
            p_entry["children"][c_key] = {
                "category_id": cat_id,
                "name": child_name,
                "total": 0.0,
                "count": 0,
            }
        p_entry["children"][c_key]["total"] += eff_amt
        p_entry["children"][c_key]["count"] += 1

    net_savings = total_income - total_expense
    savings_rate = round((net_savings / total_income) * 100.0, 2) if total_income > 0.01 else 0.0
    avg_daily_expense = round(total_expense / max(span_days, 1), 2)

    def _finalize_breakdown(raw_map: dict[str, dict[str, Any]], grand_total: float) -> list[dict[str, Any]]:
        out = []
        denom = grand_total if abs(grand_total) > 0.01 else 1.0
        for p in sorted(raw_map.values(), key=lambda x: x["total"], reverse=True):
            children = []
            for c in sorted(p["children"].values(), key=lambda x: x["total"], reverse=True):
                children.append(
                    {
                        "category_id": c["category_id"],
                        "name": c["name"],
                        "total": round(c["total"], 2),
                        "count": c["count"],
                        "pct": round((c["total"] / denom) * 100.0, 2),
                    }
                )
            out.append(
                {
                    "parent_name": p["parent_name"],
                    "total": round(p["total"], 2),
                    "count": p["count"],
                    "pct": round((p["total"] / denom) * 100.0, 2),
                    "children": children,
                }
            )
        return out

    trend = []
    for period in sorted(trend_map.keys()):
        inc = round(trend_map[period]["income"], 2)
        exp = round(trend_map[period]["expense"], 2)
        trend.append({"period": period, "income": inc, "expense": exp, "net": round(inc - exp, 2)})

    # Top 10 largest expenses (sorted by converted TWD amount when currency == ALL)
    top_expenses = []
    for tx, eff_amt in sorted(expense_txs, key=lambda pair: pair[1], reverse=True)[:10]:
        top_expenses.append(
            {
                "id": tx.id,
                "occurred_at": tx.occurred_at.isoformat(),
                "amount": round(tx.amount, 2),
                "amount_twd": round(eff_amt, 2) if currency == "ALL" else None,
                "currency": tx.currency,
                "account_name": tx.account.name if tx.account else "",
                "parent_category": tx.category.parent_name if tx.category else "未分類",
                "category_name": tx.category.name if tx.category else "未分類",
                "note": tx.note or "",
            }
        )

    # Comparison period
    compare_data = None
    cmp_range = _resolve_compare_range(start_date, end_date, compare)
    if cmp_range:
        c_start, c_end = cmp_range
        c_rows = _query_period(
            datetime(c_start.year, c_start.month, c_start.day, 0, 0, 0),
            datetime(c_end.year, c_end.month, c_end.day, 23, 59, 59),
        )
        if currency != "ALL":
            c_rows = [tx for tx in c_rows if (tx.currency or "TWD") == currency]
        c_inc = 0.0
        c_exp = 0.0
        for tx in c_rows:
            if exclude_advances and tx.category and tx.category.is_advance_related:
                continue
            c_eff = _effective_amount(tx, count_missing=False)
            if c_eff is None:
                continue
            if tx.tx_type == "income":
                c_inc += c_eff
            else:
                c_exp += c_eff
        c_net = c_inc - c_exp
        c_rate = round((c_net / c_inc) * 100.0, 2) if c_inc > 0.01 else 0.0
        compare_data = {
            "mode": compare,
            "start_date": c_start.isoformat(),
            "end_date": c_end.isoformat(),
            "total_income": round(c_inc, 2),
            "total_expense": round(c_exp, 2),
            "net_savings": round(c_net, 2),
            "savings_rate": c_rate,
            "income_delta_pct": _pct_change(total_income, c_inc),
            "expense_delta_pct": _pct_change(total_expense, c_exp),
            "savings_delta_pct": _pct_change(net_savings, c_net),
        }

    by_currency = {
        cur: {
            "income": round(vals["income"], 2),
            "expense": round(vals["expense"], 2),
            "net_savings": round(vals["income"] - vals["expense"], 2),
            "tx_count": vals["tx_count"],
        }
        for cur, vals in sorted(by_currency_raw.items())
    }

    missing_list = sorted(missing_fx_currencies)
    warnings: list[str] = []
    if currency == "ALL" and missing_list:
        cur_str = "、".join(missing_list)
        if missing_fx_tx_count > 0:
            warnings.append(
                f"找不到 {cur_str} 對 TWD 的匯率，已略過 {missing_fx_tx_count} 筆該幣別收支（未以 1:1 混算）；請至「投資理財」頁新增該幣別匯率後再檢視。"
            )
        else:
            warnings.append(
                f"比較期間包含缺少對 TWD 匯率的幣別（{cur_str}），已略過未換算交易；請至「投資理財」頁設定匯率。"
            )

    return {
        "range": {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "span_days": span_days,
            "granularity": granularity,
            "currency": currency,
            "display_currency": "TWD" if currency == "ALL" else currency,
            "is_fx_converted": currency == "ALL",
            "exclude_advances": exclude_advances,
        },
        "data_bounds": {
            "min_date": min_dt.date().isoformat() if min_dt else None,
            "max_date": max_dt.date().isoformat() if max_dt else None,
        },
        "currency_counts": dict(currency_counts),
        "fx_rates_used": fx_rates_used if currency == "ALL" else {},
        "missing_fx_currencies": missing_list if currency == "ALL" else [],
        "warnings": warnings,
        "by_currency": by_currency,
        "kpis": {
            "total_income": round(total_income, 2),
            "total_expense": round(total_expense, 2),
            "net_savings": round(net_savings, 2),
            "savings_rate": savings_rate,
            "avg_daily_expense": avg_daily_expense,
            "tx_count": tx_count,
            "excluded_advance_expense": round(excluded_adv_expense, 2),
            "excluded_advance_income": round(excluded_adv_income, 2),
        },
        "compare": compare_data,
        "trend": trend,
        "expense_by_parent": _finalize_breakdown(exp_parent_map, total_expense),
        "income_by_parent": _finalize_breakdown(inc_parent_map, total_income),
        "top_expenses": top_expenses,
    }
