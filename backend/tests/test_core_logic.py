"""Unit tests for core financial calculations: text_parser, split advances, and moving-average cost."""
from datetime import date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, AdvanceItem, Asset, AssetTrade, Transaction
from app.services.ledger import compute_account_balances
from app.services.portfolio import compute_asset_positions
from app.services.text_parser import commit_parsed_action, parse_quick_message


# ---------------------------------------------------------------------------
# 1. Natural Language Text Parser (text_parser)
# ---------------------------------------------------------------------------


def test_text_parser_expense_income_transfer_fx(seeded_db: Session):
    when = datetime(2026, 12, 1, 12, 30, 0)

    # Simple expense -> defaults to cash & matches meal category
    exp = parse_quick_message(seeded_db, "午餐 150", occurred_at=when)
    assert exp["action"] == "expense"
    assert exp["amount"] == 150.0
    assert exp["account_name"] == "現金"
    assert "早午晚餐" in exp["category_label"]

    # Expense with account alias
    exp_card = parse_quick_message(seeded_db, "全聯 520 國旅", occurred_at=when)
    assert exp_card["action"] == "expense"
    assert exp_card["amount"] == 520.0
    assert exp_card["account_name"] == "聯邦國旅卡"
    assert "日常用品" in exp_card["category_label"]

    # Income
    inc = parse_quick_message(seeded_db, "收入 鐘點 3200 玉山", occurred_at=when)
    assert inc["action"] == "income"
    assert inc["amount"] == 3200.0
    assert inc["account_name"] == "玉山銀行"
    assert "鐘點收入" in inc["category_label"]

    # Same-currency transfer
    tr = parse_quick_message(seeded_db, "轉帳 17088 玉山 國旅", occurred_at=when)
    assert tr["action"] == "transfer"
    assert tr["account_name"] == "玉山銀行"
    assert tr["to_account_name"] == "聯邦國旅卡"
    assert tr["amount"] == 17088.0
    assert tr["to_amount"] == 17088.0

    # Cross-currency FX exchange
    fx = parse_quick_message(seeded_db, "換匯 32000 玉山 1000 美金", occurred_at=when)
    assert fx["action"] == "transfer"
    assert fx["amount"] == 32000.0
    assert fx["currency"] == "TWD"
    assert fx["to_amount"] == 1000.0
    assert fx["to_currency"] == "USD"
    assert fx["fx_rate"] == 32.0

    # ATM withdrawal
    atm = parse_quick_message(seeded_db, "領錢 5000 玉山", occurred_at=when)
    assert atm["action"] == "transfer"
    assert atm["account_name"] == "玉山銀行"
    assert atm["to_account_name"] == "現金"
    assert atm["amount"] == 5000.0

    # Missing amount raises ValueError
    with pytest.raises(ValueError):
        parse_quick_message(seeded_db, "只有文字沒有金額", occurred_at=when)


# ---------------------------------------------------------------------------
# 2. Split Advances (代墊拆帳)
# ---------------------------------------------------------------------------


def test_split_advance_parse_commit_and_balances(seeded_db: Session):
    when = datetime(2026, 12, 2, 19, 0, 0)
    parsed = parse_quick_message(
        seeded_db,
        "聚餐 1200 國旅 自己300 墊小明450 小華450",
        occurred_at=when,
    )
    assert parsed["action"] == "split_expense"
    assert parsed["account_name"] == "聯邦國旅卡"
    assert parsed["total_amount"] == 1200.0
    assert parsed["personal_amount"] == 300.0
    assert len(parsed["splits"]) == 2
    assert {(s["counterparty_name"], s["amount"]) for s in parsed["splits"]} == {
        ("小明", 450.0),
        ("小華", 450.0),
    }

    res = commit_parsed_action(seeded_db, parsed, source="tg_text")
    assert len(res["created_tx_ids"]) == 3

    # Verify DB records: 1 personal expense + 2 advance_out transactions + 2 open AdvanceItem rows
    txs = list(seeded_db.scalars(select(Transaction).order_by(Transaction.id.asc())).all())
    assert len(txs) == 3
    assert [t.tx_type for t in txs] == ["expense", "advance_out", "advance_out"]
    assert [t.amount for t in txs] == [300.0, 450.0, 450.0]

    adv_items = list(seeded_db.scalars(select(AdvanceItem).order_by(AdvanceItem.id.asc())).all())
    assert len(adv_items) == 2
    assert sum(a.amount for a in adv_items) == 900.0
    assert all(a.status == "open" and a.settled_amount == 0.0 for a in adv_items)

    # Verify account balances reflect full -1200 on credit card and +900 on advance receivable account
    balances = {b["name"]: b["current_balance"] for b in compute_account_balances(seeded_db)}
    assert balances["聯邦國旅卡"] == -1200.0
    assert balances["借出代墊"] == 900.0


def test_split_advance_exceeding_total_raises_error(seeded_db: Session):
    with pytest.raises(ValueError, match="拆帳總額"):
        parse_quick_message(seeded_db, "聚餐 500 國旅 墊小明400 小華400")


# ---------------------------------------------------------------------------
# 3. Portfolio Moving Average Cost, Splits, Realized/Unrealized P&L & Dividends
# ---------------------------------------------------------------------------


def test_moving_average_cost_sell_split_and_dividend(seeded_db: Session):
    asset = Asset(
        symbol="0050",
        name="元大台灣50",
        asset_class="stock",
        strategy="dca",
        currency="TWD",
        unit_label="股",
    )
    seeded_db.add(asset)
    seeded_db.flush()

    trades = [
        # Buy 100 @ 100 + fee 20 = 10,020
        AssetTrade(
            asset_id=asset.id,
            trade_date=date(2026, 1, 10),
            trade_type="buy",
            quantity=100.0,
            unit_price=100.0,
            fee=20.0,
            tax=0.0,
            total_amount=10020.0,
        ),
        # Buy 100 @ 120 + fee 20 = 12,020 -> total qty=200, cost_basis=22,040, avg_cost=110.20
        AssetTrade(
            asset_id=asset.id,
            trade_date=date(2026, 2, 10),
            trade_type="buy",
            quantity=100.0,
            unit_price=120.0,
            fee=20.0,
            tax=0.0,
            total_amount=12020.0,
        ),
        # Sell 50 @ 150 -> net_proceeds=7,460; removed_cost = 110.20 * 50 = 5,510; realized_pnl = 1,950
        # Remaining qty=150, cost_basis=16,530, avg_cost=110.20
        AssetTrade(
            asset_id=asset.id,
            trade_date=date(2026, 3, 15),
            trade_type="sell",
            quantity=50.0,
            unit_price=150.0,
            fee=18.0,
            tax=22.0,
            total_amount=7460.0,
        ),
        # 1-for-2 stock split -> qty becomes 300, cost_basis stays 16,530, avg_cost becomes 55.10
        AssetTrade(
            asset_id=asset.id,
            trade_date=date(2026, 5, 1),
            trade_type="split",
            quantity=0.0,
            unit_price=2.0,
            total_amount=0.0,
        ),
        # Cash dividend of 1,500
        AssetTrade(
            asset_id=asset.id,
            trade_date=date(2026, 7, 20),
            trade_type="dividend",
            quantity=0.0,
            unit_price=0.0,
            total_amount=1500.0,
        ),
    ]
    seeded_db.add_all(trades)
    seeded_db.commit()

    # Evaluate at post-split price of 70.0 -> market_value = 300 * 70 = 21,000
    positions, _, meta = compute_asset_positions(seeded_db, price_overrides={"0050": 70.0})
    assert len(positions) == 1
    p = positions[0]

    assert p["quantity"] == 300.0
    assert p["cost_basis"] == pytest.approx(16530.0, abs=0.01)
    assert p["avg_cost"] == pytest.approx(55.10, abs=0.001)
    assert p["realized_pnl"] == pytest.approx(1950.0, abs=0.01)
    assert p["market_value"] == pytest.approx(21000.0, abs=0.01)
    assert p["unrealized_pnl"] == pytest.approx(21000.0 - 16530.0, abs=0.01)
    assert p["dividend_income"] == pytest.approx(1500.0, abs=0.01)
    assert p["total_pnl"] == pytest.approx((21000.0 - 16530.0) + 1950.0 + 1500.0, abs=0.01)
    assert len(meta["realized_events"]) == 1
    assert meta["realized_events"][0]["removed_cost"] == pytest.approx(5510.0, abs=0.01)
