"""Accounting consistency regression tests covering all 8 scenario checks."""
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.main import CSRF_HEADER_NAME, CSRF_HEADER_VALUE
from app.models import (
    Account,
    AdvanceItem,
    AssetTrade,
    Category,
    Liability,
    LoanPayment,
    ManualValuation,
    SyncLog,
    Transaction,
)
from app.services.ledger import compute_account_balances
from app.services.telegram_sync import _undo_transactions

HEADERS = {CSRF_HEADER_NAME: CSRF_HEADER_VALUE}


def _create_account(
    client: TestClient,
    name: str,
    account_type: str = "bank",
    currency: str = "TWD",
    opening_balance: float = 0.0,
    opening_date: str = "2026-01-01",
) -> int:
    resp = client.post(
        "/api/accounts",
        json={
            "name": name,
            "account_type": account_type,
            "currency": currency,
            "opening_balance": opening_balance,
            "opening_date": opening_date,
        },
        headers=HEADERS,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def _get_balances(client: TestClient) -> dict[str, float]:
    resp = client.get("/api/accounts")
    assert resp.status_code == 200
    return {item["name"]: item["current_balance"] for item in resp.json()["accounts"]}


def _get_expense_cat_id(db: Session) -> int:
    cat = db.scalar(select(Category).where(Category.tx_type == "expense").limit(1))
    assert cat is not None
    return cat.id


# ---------------------------------------------------------------------------
# 1. Editing an advance transaction syncs AdvanceItem & receivable balance
# ---------------------------------------------------------------------------


def test_edit_advance_tx_syncs_advance_item_and_receivable_balance(
    client: TestClient, seeded_db: Session
):
    # Ensure baseline_date covers 2026-11 so auto-created 借出代墊 includes the transaction
    resp_set = client.put("/api/settings", json={"baseline_date": "2026-01-01"}, headers=HEADERS)
    assert resp_set.status_code == 200

    card_id = _create_account(client, "測試信用卡", "credit_card", "TWD", 0.0)
    bank_id = _create_account(client, "測試銀行", "bank", "TWD", 10000.0)
    cat_id = _get_expense_cat_id(seeded_db)

    r_create = client.post(
        "/api/transactions",
        json={
            "occurred_at": "2026-11-10T12:00:00",
            "tx_type": "expense",
            "account_id": card_id,
            "category_id": cat_id,
            "amount": 1200.0,
            "currency": "TWD",
            "advance_splits": [
                {"counterparty_group": "朋友", "counterparty_name": "小明", "amount": 450.0}
            ],
        },
        headers=HEADERS,
    )
    assert r_create.status_code == 200, r_create.text
    adv_tx_id = r_create.json()["created_ids"][1]

    bal_before = _get_balances(client)
    assert bal_before["測試信用卡"] == -1200.0
    assert bal_before["借出代墊"] == 450.0

    # Edit advance_out amount 450 -> 600
    r_edit = client.put(
        f"/api/transactions/{adv_tx_id}",
        json={"amount": 600.0},
        headers=HEADERS,
    )
    assert r_edit.status_code == 200, r_edit.text
    assert r_edit.json()["amount"] == 600.0
    assert r_edit.json()["to_amount"] == 600.0

    adv_item = seeded_db.scalar(select(AdvanceItem).where(AdvanceItem.source_tx_id == adv_tx_id))
    assert adv_item is not None
    assert adv_item.amount == 600.0
    assert adv_item.status == "open"

    bal_after = _get_balances(client)
    assert bal_after["測試信用卡"] == -1350.0
    assert bal_after["借出代墊"] == 600.0

    # Partial settle 300, then lowering amount below 300 must be rejected
    r_settle = client.post(
        "/api/advances/settle/batch",
        json={
            "advance_item_ids": [adv_item.id],
            "deposit_account_id": bank_id,
            "settled_at": "2026-11-15",
            "custom_amounts": {str(adv_item.id): 300.0},
        },
        headers=HEADERS,
    )
    assert r_settle.status_code == 200, r_settle.text
    settle_tx_id = r_settle.json()["settlement_tx_id"]

    r_too_low = client.put(
        f"/api/transactions/{adv_tx_id}",
        json={"amount": 200.0},
        headers=HEADERS,
    )
    assert r_too_low.status_code == 400

    # Editing amount down to exact settled amount (300) transitions status to settled
    r_exact = client.put(
        f"/api/transactions/{adv_tx_id}",
        json={"amount": 300.0},
        headers=HEADERS,
    )
    assert r_exact.status_code == 200, r_exact.text
    seeded_db.refresh(adv_item)
    assert adv_item.amount == 300.0
    assert adv_item.status == "settled"

    # Direct amount edit on advance_settle transaction must be rejected
    r_edit_settle = client.put(
        f"/api/transactions/{settle_tx_id}",
        json={"amount": 500.0},
        headers=HEADERS,
    )
    assert r_edit_settle.status_code == 400


# ---------------------------------------------------------------------------
# 2. Deleting a portfolio-linked cash transaction directly is blocked
# ---------------------------------------------------------------------------


def test_delete_portfolio_linked_tx_blocked_and_trade_delete_syncs(
    client: TestClient, seeded_db: Session
):
    bank_id = _create_account(client, "證券交割戶", "bank", "TWD", 10000.0)
    r_asset = client.post(
        "/api/wealth/assets",
        json={"symbol": "0050", "name": "元大台灣50"},
        headers=HEADERS,
    )
    assert r_asset.status_code == 200
    asset_id = r_asset.json()["id"]

    r_trade = client.post(
        "/api/wealth/trades",
        json={
            "asset_id": asset_id,
            "cash_account_id": bank_id,
            "trade_date": "2026-11-11",
            "trade_type": "buy",
            "quantity": 10,
            "unit_price": 100,
        },
        headers=HEADERS,
    )
    assert r_trade.status_code == 200, r_trade.text
    trade_id = r_trade.json()["id"]
    linked_tx_id = r_trade.json()["linked_tx_id"]
    assert linked_tx_id is not None
    assert _get_balances(client)["證券交割戶"] == 9000.0

    # Deleting the cash transaction directly must be rejected (400) so AssetTrade isn't orphaned
    r_del_tx = client.delete(f"/api/transactions/{linked_tx_id}", headers=HEADERS)
    assert r_del_tx.status_code == 400
    trade = seeded_db.get(AssetTrade, trade_id)
    assert trade is not None
    assert trade.linked_tx_id == linked_tx_id
    assert _get_balances(client)["證券交割戶"] == 9000.0

    # Deleting via wealth trades endpoint removes both trade & linked cash tx cleanly
    r_del_trade = client.delete(f"/api/wealth/trades/{trade_id}", headers=HEADERS)
    assert r_del_trade.status_code == 200
    assert seeded_db.get(AssetTrade, trade_id) is None
    assert seeded_db.get(Transaction, linked_tx_id) is None
    assert _get_balances(client)["證券交割戶"] == 10000.0


# ---------------------------------------------------------------------------
# 3. Deleting loan interest tx doesn't 500; deleting principal tx restores principal
# ---------------------------------------------------------------------------


def test_delete_loan_interest_and_principal_tx_restores_remaining_principal(
    client: TestClient, seeded_db: Session
):
    bank_id = _create_account(client, "房貸扣款戶", "bank", "TWD", 50000.0)
    r_loan = client.post(
        "/api/wealth/liabilities",
        json={"name": "房貸", "principal_total": 1000000.0, "start_date": "2026-01-01"},
        headers=HEADERS,
    )
    assert r_loan.status_code == 200
    lid = r_loan.json()["id"]

    r_pay = client.post(
        f"/api/wealth/liabilities/{lid}/payments",
        json={
            "payment_date": "2026-11-15",
            "principal_paid": 3000.0,
            "interest_paid": 1500.0,
            "cash_account_id": bank_id,
        },
        headers=HEADERS,
    )
    assert r_pay.status_code == 200, r_pay.text
    pay_data = r_pay.json()
    int_tx_id = pay_data["tx_id"]
    pr_tx_id = pay_data["principal_tx_id"]
    assert int_tx_id is not None and pr_tx_id is not None and int_tx_id != pr_tx_id
    assert _get_balances(client)["房貸扣款戶"] == 45500.0

    lb = seeded_db.get(Liability, lid)
    assert lb is not None and lb.remaining_principal == 997000.0

    # Delete interest tx: must succeed (200, never 500 FK error) and not alter remaining_principal
    r_del_int = client.delete(f"/api/transactions/{int_tx_id}", headers=HEADERS)
    assert r_del_int.status_code == 200, r_del_int.text
    seeded_db.refresh(lb)
    assert lb.remaining_principal == 997000.0
    assert _get_balances(client)["房貸扣款戶"] == 47000.0

    # Delete principal tx: must succeed and restore remaining_principal back to 1,000,000
    r_del_pr = client.delete(f"/api/transactions/{pr_tx_id}", headers=HEADERS)
    assert r_del_pr.status_code == 200, r_del_pr.text
    assert r_del_pr.json()["restored_principal"] == 3000.0
    seeded_db.refresh(lb)
    assert lb.remaining_principal == 1000000.0
    assert _get_balances(client)["房貸扣款戶"] == 50000.0
    assert seeded_db.scalar(select(LoanPayment).where(LoanPayment.liability_id == lid)) is None


def test_delete_loan_principal_tx_first_and_reactivates_paid_off_loan(
    client: TestClient, seeded_db: Session
):
    bank_id = _create_account(client, "信貸扣款戶", "bank", "TWD", 50000.0)
    r_loan = client.post(
        "/api/wealth/liabilities",
        json={"name": "小額貸款", "principal_total": 10000.0, "start_date": "2026-01-01"},
        headers=HEADERS,
    )
    lid = r_loan.json()["id"]

    # Pay off full principal + interest -> loan becomes inactive
    r_pay = client.post(
        f"/api/wealth/liabilities/{lid}/payments",
        json={
            "payment_date": "2026-11-20",
            "principal_paid": 10000.0,
            "interest_paid": 200.0,
            "cash_account_id": bank_id,
        },
        headers=HEADERS,
    )
    assert r_pay.status_code == 200
    int_tx_id = r_pay.json()["tx_id"]
    pr_tx_id = r_pay.json()["principal_tx_id"]

    lb = seeded_db.get(Liability, lid)
    assert lb.remaining_principal == 0.0
    assert lb.is_active is False

    # Delete principal tx first -> restores principal and reactivates loan
    r_del_pr = client.delete(f"/api/transactions/{pr_tx_id}", headers=HEADERS)
    assert r_del_pr.status_code == 200
    seeded_db.refresh(lb)
    assert lb.remaining_principal == 10000.0
    assert lb.is_active is True

    # Then delete interest tx -> succeeds and removes empty LoanPayment row
    r_del_int = client.delete(f"/api/transactions/{int_tx_id}", headers=HEADERS)
    assert r_del_int.status_code == 200
    assert seeded_db.scalar(select(LoanPayment).where(LoanPayment.liability_id == lid)) is None


# ---------------------------------------------------------------------------
# 4. Future-dated transactions must NOT affect current balance
# ---------------------------------------------------------------------------


def test_future_dated_transactions_excluded_from_current_balance(
    client: TestClient, seeded_db: Session
):
    bank_id = _create_account(client, "未來測試銀行", "bank", "TWD", 10000.0)
    cat_id = _get_expense_cat_id(seeded_db)

    future_dt = (datetime.now() + timedelta(days=60)).replace(microsecond=0)
    r_fut = client.post(
        "/api/transactions",
        json={
            "occurred_at": future_dt.isoformat(),
            "tx_type": "expense",
            "account_id": bank_id,
            "category_id": cat_id,
            "amount": 5000.0,
            "currency": "TWD",
        },
        headers=HEADERS,
    )
    assert r_fut.status_code == 200, r_fut.text

    # Current balance as of today must remain untouched
    assert _get_balances(client)["未來測試銀行"] == 10000.0

    # Balance evaluated on the future date includes the transaction
    future_balances = {
        b["name"]: b["current_balance"]
        for b in compute_account_balances(seeded_db, as_of=future_dt.date())
    }
    assert future_balances["未來測試銀行"] == 5000.0


# ---------------------------------------------------------------------------
# 5. Account currency vs transaction currency validation
# ---------------------------------------------------------------------------


def test_transaction_currency_must_match_account_currency(
    client: TestClient, seeded_db: Session
):
    bank_id = _create_account(client, "台幣主帳", "bank", "TWD", 10000.0)
    usd_id = _create_account(client, "美金主帳", "cash", "USD", 100.0)
    cat_id = _get_expense_cat_id(seeded_db)

    # Recording a USD expense directly on a TWD account must be rejected (400)
    r_bad = client.post(
        "/api/transactions",
        json={
            "occurred_at": "2026-11-10T12:00:00",
            "tx_type": "expense",
            "account_id": bank_id,
            "category_id": cat_id,
            "amount": 30.0,
            "currency": "USD",
        },
        headers=HEADERS,
    )
    assert r_bad.status_code == 400
    assert _get_balances(client)["台幣主帳"] == 10000.0

    # Omitting currency inherits account currency (USD)
    r_ok_usd = client.post(
        "/api/transactions",
        json={
            "occurred_at": "2026-11-10T12:00:00",
            "tx_type": "expense",
            "account_id": usd_id,
            "category_id": cat_id,
            "amount": 20.0,
        },
        headers=HEADERS,
    )
    assert r_ok_usd.status_code == 200, r_ok_usd.text
    assert r_ok_usd.json()["currency"] == "USD"
    tx_usd_id = r_ok_usd.json()["id"]
    assert _get_balances(client)["美金主帳"] == 80.0

    # Updating a USD transaction to a TWD account without matching currency must be rejected
    r_bad_update = client.put(
        f"/api/transactions/{tx_usd_id}",
        json={"account_id": bank_id},
        headers=HEADERS,
    )
    assert r_bad_update.status_code == 400

    # Cross-currency transfer between TWD bank and USD cash is allowed
    r_fx = client.post(
        "/api/transactions",
        json={
            "occurred_at": "2026-11-11T12:00:00",
            "tx_type": "transfer",
            "account_id": bank_id,
            "to_account_id": usd_id,
            "amount": 3200.0,
            "currency": "TWD",
            "to_amount": 100.0,
            "to_currency": "USD",
            "fx_rate": 32.0,
        },
        headers=HEADERS,
    )
    assert r_fx.status_code == 200, r_fx.text
    assert _get_balances(client)["台幣主帳"] == 6800.0
    assert _get_balances(client)["美金主帳"] == 180.0


# ---------------------------------------------------------------------------
# 6. Analytics currency=ALL converts via FX rates instead of raw-summing
# ---------------------------------------------------------------------------


def test_analytics_all_currency_converts_via_fx_instead_of_raw_sum(
    client: TestClient, seeded_db: Session
):
    bank_id = _create_account(client, "分析台幣", "bank", "TWD", 10000.0)
    usd_id = _create_account(client, "分析美金", "cash", "USD", 500.0)
    cat_id = _get_expense_cat_id(seeded_db)

    # Save explicit FX rate USD -> TWD = 31.5
    seeded_db.add(
        ManualValuation(
            valuation_date=date(2026, 11, 1),
            target_type="fx_rate",
            target_code="USD",
            unit_price_or_rate=31.5,
        )
    )
    seeded_db.commit()

    # TWD 750 + USD 20 (= 630 TWD at 31.5) -> total should be 1380.0 TWD, NOT 770.0
    assert (
        client.post(
            "/api/transactions",
            json={
                "occurred_at": "2026-11-10T12:00:00",
                "tx_type": "expense",
                "account_id": bank_id,
                "category_id": cat_id,
                "amount": 750.0,
                "currency": "TWD",
            },
            headers=HEADERS,
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/transactions",
            json={
                "occurred_at": "2026-11-12T12:00:00",
                "tx_type": "expense",
                "account_id": usd_id,
                "category_id": cat_id,
                "amount": 20.0,
                "currency": "USD",
            },
            headers=HEADERS,
        ).status_code
        == 200
    )

    resp = client.get(
        "/api/analytics/summary",
        params={
            "start_date": "2026-11-01",
            "end_date": "2026-11-30",
            "currency": "ALL",
            "exclude_advances": "false",
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["range"]["display_currency"] == "TWD"
    assert data["range"]["is_fx_converted"] is True
    assert data["kpis"]["total_expense"] == 1380.0
    assert data["fx_rates_used"]["USD"] == 31.5
    assert data["by_currency"]["TWD"]["expense"] == 750.0
    assert data["by_currency"]["USD"]["expense"] == 20.0
    assert data["currency_counts"] == {"TWD": 1, "USD": 1}


# ---------------------------------------------------------------------------
# 7. Floating-point accumulation precision regression test
# ---------------------------------------------------------------------------


def test_float_accumulation_balance_precision(client: TestClient, seeded_db: Session):
    usd_id = _create_account(client, "精度美金", "cash", "USD", 100.0)
    cat_id = _get_expense_cat_id(seeded_db)

    seeded_db.add(
        Transaction(
            occurred_at=datetime(2026, 11, 12, 12, 0, 0),
            tx_type="expense",
            account_id=usd_id,
            category_id=cat_id,
            amount=20.0,
            currency="USD",
        )
    )
    for _ in range(10):
        seeded_db.add(
            Transaction(
                occurred_at=datetime(2026, 11, 20, 12, 0, 0),
                tx_type="expense",
                account_id=usd_id,
                category_id=cat_id,
                amount=0.1,
                currency="USD",
            )
        )
    seeded_db.commit()

    # 100 - 20 - 10 * 0.1 = 79.0 exact (no 78.99999999999999 drift)
    assert _get_balances(client)["精度美金"] == 79.0


# ---------------------------------------------------------------------------
# 8. Telegram undo rejects partially settled advance without leaving orphan
# ---------------------------------------------------------------------------


def test_telegram_undo_rejects_partially_settled_advance_without_orphan(
    client: TestClient, seeded_db: Session
):
    card_id = _create_account(client, "代墊卡", "credit_card", "TWD", 0.0)
    bank_id = _create_account(client, "入帳銀", "bank", "TWD", 10000.0)
    cat_id = _get_expense_cat_id(seeded_db)

    r_create = client.post(
        "/api/transactions",
        json={
            "occurred_at": "2026-11-18T12:00:00",
            "tx_type": "expense",
            "account_id": card_id,
            "category_id": cat_id,
            "amount": 900.0,
            "currency": "TWD",
            "advance_splits": [
                {"counterparty_group": "學校", "counterparty_name": "學校", "amount": 900.0}
            ],
        },
        headers=HEADERS,
    )
    assert r_create.status_code == 200, r_create.text
    atx_id = r_create.json()["created_ids"][0]

    adv_item = seeded_db.scalar(select(AdvanceItem).where(AdvanceItem.source_tx_id == atx_id))
    assert adv_item is not None
    seeded_db.add(SyncLog(source="tg_text", status="ok", created_tx_ids=str(atx_id)))
    seeded_db.commit()

    # Partially settle 300 of 900
    r_settle = client.post(
        "/api/advances/settle/batch",
        json={
            "advance_item_ids": [adv_item.id],
            "deposit_account_id": bank_id,
            "settled_at": "2026-11-20",
            "custom_amounts": {str(adv_item.id): 300.0},
        },
        headers=HEADERS,
    )
    assert r_settle.status_code == 200, r_settle.text

    # Telegram undo must be rejected, preserving both Transaction and AdvanceItem.source_tx_id
    res = _undo_transactions(seeded_db, [atx_id])
    assert res["deleted_ids"] == []
    assert res["rejected_ids"] == [atx_id]
    assert "核銷" in res["message"]

    tx_still_exists = seeded_db.get(Transaction, atx_id)
    assert tx_still_exists is not None
    seeded_db.refresh(adv_item)
    assert adv_item.source_tx_id == atx_id
    assert adv_item.settled_amount == 300.0
    assert adv_item.status == "partial"
