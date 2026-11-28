"""Free, zero-API-key online market quote fetcher for TW/US stocks, FX rates, and gold (TWD/g)."""
import re
from datetime import date, datetime
from typing import Any, Optional

import httpx
from sqlalchemy.orm import Session

from app.models import ManualValuation
from app.services.portfolio import (
    compute_asset_positions,
    compute_wealth_overview,
    get_wealth_currencies,
)

HTTP_HEADERS = {
    "User-Agent": "ledger-app/2.0 (personal-local-finance)",
    "Accept": "application/json, text/plain, */*",
}

TIMEOUT_SEC = 10.0
GRAMS_PER_TROY_OUNCE = 31.1034768


def _to_pos_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip().replace(",", "")
    if not s or s in ("-", "--", "N/A", "null"):
        return None
    try:
        num = float(s)
        return num if num > 0 else None
    except ValueError:
        return None


def _is_tw_symbol(symbol: str, currency: str) -> bool:
    if currency.upper() != "TWD":
        return False
    # Taiwan stock / ETF tickers start with 4-6 digits + optional suffix letter (e.g. 2330, 0050, 006208, 00981A, 00679B)
    return bool(re.match(r"^\d{4,6}[A-Z]?$", symbol.strip().upper()))


# ----------------- 1. TWSE / TPEX Official Stock Quotes -----------------


def fetch_twse_mis_quotes(client: httpx.Client, symbols: list[str]) -> dict[str, tuple[float, str]]:
    """Query TWSE official MIS real-time API for both TSE (上市) and OTC (上櫃) tickers."""
    if not symbols:
        return {}
    ex_parts: list[str] = []
    for sym in symbols:
        s = sym.strip().upper()
        ex_parts.append(f"tse_{s}.tw")
        ex_parts.append(f"otc_{s}.tw")

    url = f"https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch={'|'.join(ex_parts)}&json=1&delay=0"
    out: dict[str, tuple[float, str]] = {}
    try:
        resp = client.get(url, timeout=TIMEOUT_SEC)
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("msgArray") or []:
            code = str(item.get("c") or "").strip().upper()
            if not code:
                continue
            ex_label = "證交所即時" if item.get("ex") == "tse" else "櫃買中心即時"
            z_price = _to_pos_float(item.get("z"))
            if z_price:
                out[code] = (z_price, ex_label)
                continue
            y_price = _to_pos_float(item.get("y"))
            if y_price and code not in out:
                out[code] = (y_price, f"{'證交所' if item.get('ex') == 'tse' else '櫃買中心'}收盤")
    except Exception:
        pass
    return out


def fetch_twse_tpex_close_quotes(client: httpx.Client, needed: set[str]) -> dict[str, tuple[float, str]]:
    """Fallback to TWSE & TPEX OpenAPI daily closing prices."""
    if not needed:
        return {}
    out: dict[str, tuple[float, str]] = {}

    try:
        r1 = client.get("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL", timeout=TIMEOUT_SEC)
        if r1.status_code == 200:
            for row in r1.json():
                code = str(row.get("Code") or "").strip().upper()
                if code in needed:
                    px = _to_pos_float(row.get("ClosingPrice"))
                    if px:
                        out[code] = (px, "證交所每日收盤")
    except Exception:
        pass

    remaining = needed - set(out.keys())
    if not remaining:
        return out

    try:
        r2 = client.get("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes", timeout=TIMEOUT_SEC)
        if r2.status_code == 200:
            for row in r2.json():
                code = str(row.get("SecuritiesCompanyCode") or "").strip().upper()
                if code in remaining:
                    px = _to_pos_float(row.get("Close"))
                    if px:
                        out[code] = (px, "櫃買中心每日收盤")
    except Exception:
        pass

    return out


# ----------------- 2. Yahoo Finance & Open Exchange Rates API -----------------


def fetch_yahoo_price(client: httpx.Client, ticker: str) -> Optional[float]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1d&range=5d"
    try:
        resp = client.get(url, timeout=TIMEOUT_SEC)
        if resp.status_code != 200:
            return None
        data = resp.json()
        res_list = (data.get("chart") or {}).get("result") or []
        if not res_list:
            return None
        meta = res_list[0].get("meta") or {}
        return _to_pos_float(meta.get("regularMarketPrice")) or _to_pos_float(meta.get("chartPreviousClose"))
    except Exception:
        return None


def fetch_open_er_twd_rates(client: httpx.Client) -> dict[str, float]:
    """Fallback public FX API: returns {CODE: twd_per_1_unit}."""
    out: dict[str, float] = {}
    try:
        resp = client.get("https://open.er-api.com/v6/latest/TWD", timeout=TIMEOUT_SEC)
        if resp.status_code != 200:
            return out
        rates = resp.json().get("rates") or {}
        for code, per_twd in rates.items():
            val = _to_pos_float(per_twd)
            if val and val > 0:
                out[code.upper()] = round(1.0 / val, 4)
    except Exception:
        pass
    return out


# ----------------- Main Orchestrator -----------------


def sync_market_quotes(db: Session, save: bool = True) -> dict[str, Any]:
    """Fetch latest online market prices for open assets & active foreign currencies, saving as latest quotes."""
    positions, current_fx, _ = compute_asset_positions(db)
    currencies = get_wealth_currencies(db)

    open_positions = [p for p in positions if p["status"] == "open" and not p["is_archived"]]
    active_fx_codes = [c for c in currencies if c["code"] != "TWD" and c["is_active"]]

    updated_fx: list[dict[str, Any]] = []
    updated_assets: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    fetched_fx: dict[str, tuple[float, str]] = {}
    fetched_assets: dict[str, tuple[float, str]] = {}

    with httpx.Client(headers=HTTP_HEADERS, follow_redirects=True) as client:
        # 1. Foreign Exchange Rates: Yahoo Finance ({CODE}TWD=X) -> open.er-api.com fallback
        er_fallback: Optional[dict[str, float]] = None
        for c in active_fx_codes:
            code = c["code"].upper()
            y_fx = fetch_yahoo_price(client, f"{code}TWD=X")
            if y_fx:
                fetched_fx[code] = (round(y_fx, 4), "Yahoo 外匯即期")
            else:
                if er_fallback is None:
                    er_fallback = fetch_open_er_twd_rates(client)
                if code in er_fallback:
                    fetched_fx[code] = (er_fallback[code], "OpenER 外匯")
                else:
                    skipped.append({"code": code, "name": c["label"], "reason": "無法取得匯率報價"})

        # 2. Classify open assets
        tw_stocks = [
            p for p in open_positions
            if p["asset_class"] != "gold" and _is_tw_symbol(p["symbol"], p["currency"])
        ]
        gold_assets = [
            p for p in open_positions
            if p["asset_class"] == "gold" or p["symbol"].upper() == "GOLD"
        ]
        other_assets = [
            p for p in open_positions if p not in tw_stocks and p not in gold_assets
        ]

        # 2a. Taiwan stocks / ETFs: TWSE MIS -> TWSE/TPEX OpenAPI -> Yahoo (.TW / .TWO)
        if tw_stocks:
            tw_syms = [p["symbol"].upper() for p in tw_stocks]
            mis_map = fetch_twse_mis_quotes(client, tw_syms)
            for sym, val in mis_map.items():
                fetched_assets[sym] = val

            missing_tw = {s for s in tw_syms if s not in fetched_assets}
            if missing_tw:
                close_map = fetch_twse_tpex_close_quotes(client, missing_tw)
                for sym, val in close_map.items():
                    fetched_assets[sym] = val

            still_missing_tw = [s for s in tw_syms if s not in fetched_assets]
            for sym in still_missing_tw:
                px = fetch_yahoo_price(client, f"{sym}.TW") or fetch_yahoo_price(client, f"{sym}.TWO")
                if px:
                    fetched_assets[sym] = (round(px, 4), "Yahoo Finance 台股")

        # 2b. Gold Passbook (International Gold GC=F converted to TWD/gram)
        if gold_assets:
            gc_usd = fetch_yahoo_price(client, "GC=F")
            usd_twd = fetched_fx.get("USD", (current_fx.get("USD", 32.0), ""))[0]
            if gc_usd and usd_twd:
                gold_twd_g = round((gc_usd / GRAMS_PER_TROY_OUNCE) * usd_twd, 0)
                for p in gold_assets:
                    fetched_assets[p["symbol"].upper()] = (gold_twd_g, "國際金價換算(台幣/克)")

        # 2c. US / International Stocks & ETFs (Yahoo Finance)
        for p in other_assets:
            sym = p["symbol"].upper()
            if re.match(r"^[A-Z0-9.\-^]{1,12}$", sym):
                px = fetch_yahoo_price(client, sym)
                if px:
                    fetched_assets[sym] = (round(px, 4), "Yahoo Finance")

    today = date.today()
    curr_by_code = {c["code"].upper(): c for c in active_fx_codes}

    # Save as latest manual valuations without creating a Net Worth snapshot (Scheme A)
    for code, (rate, src) in fetched_fx.items():
        rate_r = round(float(rate), 4)
        updated_fx.append(
            {
                "code": code,
                "label": curr_by_code.get(code, {}).get("label", code),
                "rate": rate_r,
                "source": src,
            }
        )
        if save:
            db.add(
                ManualValuation(
                    valuation_date=today,
                    target_type="fx_rate",
                    target_code=code,
                    unit_price_or_rate=rate_r,
                    is_snapshot=False,
                    note=f"自動同步：{src}",
                )
            )

    for p in open_positions:
        sym = p["symbol"].upper()
        if sym in fetched_assets:
            px, src = fetched_assets[sym]
            px_r = round(float(px), 4)
            updated_assets.append(
                {
                    "symbol": sym,
                    "name": p["name"],
                    "price": px_r,
                    "currency": p["currency"],
                    "source": src,
                }
            )
            if save:
                db.add(
                    ManualValuation(
                        valuation_date=today,
                        target_type="asset",
                        target_code=sym,
                        unit_price_or_rate=px_r,
                        is_snapshot=False,
                        note=f"自動同步：{src}",
                    )
                )
        else:
            skipped.append(
                {
                    "code": sym,
                    "name": p["name"],
                    "reason": "無對應公開市場代碼或暫時無法連線（已保留原價）",
                }
            )

    if save and (updated_assets or updated_fx):
        db.commit()

    overview = compute_wealth_overview(db)
    return {
        "synced_at": datetime.now().isoformat(timespec="seconds"),
        "saved": save,
        "updated_assets": updated_assets,
        "updated_fx": updated_fx,
        "skipped": skipped,
        "overview": overview,
    }
