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


# ---------------------------------------------------------------------------
# 9. Wealth-linked transactions (AssetTrade / TermDeposit / LoanPayment):
#    PUT forbids amount/account_id/to_account_id/tx_type/occurred_at, allows note only
# ---------------------------------------------------------------------------


def test_put_wealth_linked_transactions_only_allows_note(
    client: TestClient, seeded_db: Session
):
    bank_id = _create_account(client, "理財扣款銀", "bank", "TWD", 500000.0)
    other_bank_id = _create_account(client, "備用銀行", "bank", "TWD", 100000.0)

    # A. AssetTrade linked tx
    asset_id = client.post(
        "/api/wealth/assets",
        json={"symbol": "0056", "name": "元大高股息"},
        headers=HEADERS,
    ).json()["id"]
    trade_tx_id = client.post(
        "/api/wealth/trades",
        json={
            "asset_id": asset_id,
            "cash_account_id": bank_id,
            "trade_date": "2026-11-11",
            "trade_type": "buy",
            "quantity": 100,
            "unit_price": 35,
        },
        headers=HEADERS,
    ).json()["linked_tx_id"]

    # B. TermDeposit linked txs (open, redeem, interest)
    dep_res = client.post(
        "/api/wealth/deposits",
        json={
            "bank_name": "台銀",
            "name": "一年期定存",
            "currency": "TWD",
            "principal": 50000.0,
            "annual_rate": 1.7,
            "start_date": "2026-01-10",
            "linked_account_id": bank_id,
            "sync_cash_tx": True,
        },
        headers=HEADERS,
    )
    assert dep_res.status_code == 200, dep_res.text
    dep_id = dep_res.json()["id"]
    dep_open_tx_id = dep_res.json()["open_tx_id"]

    redeem_res = client.post(
        f"/api/wealth/deposits/{dep_id}/redeem",
        json={
            "redeem_date": "2026-11-12",
            "interest_earned": 850.0,
            "deposit_account_id": bank_id,
            "sync_cash_tx": True,
        },
        headers=HEADERS,
    )
    assert redeem_res.status_code == 200, redeem_res.text
    dep_redeem_tx_id = redeem_res.json()["redeem_tx_id"]
    dep_interest_tx_id = redeem_res.json()["interest_tx_id"]

    # C. LoanPayment linked txs (interest + principal)
    loan_id = client.post(
        "/api/wealth/liabilities",
        json={"name": "車貸", "principal_total": 300000.0, "start_date": "2026-01-01"},
        headers=HEADERS,
    ).json()["id"]
    pay_res = client.post(
        f"/api/wealth/liabilities/{loan_id}/payments",
        json={
            "payment_date": "2026-11-15",
            "principal_paid": 5000.0,
            "interest_paid": 600.0,
            "cash_account_id": bank_id,
        },
        headers=HEADERS,
    ).json()
    loan_int_tx_id = pay_res["tx_id"]
    loan_pr_tx_id = pay_res["principal_tx_id"]

    linked_tx_ids = [
        trade_tx_id,
        dep_open_tx_id,
        dep_redeem_tx_id,
        dep_interest_tx_id,
        loan_int_tx_id,
        loan_pr_tx_id,
    ]
    assert all(tid is not None for tid in linked_tx_ids)

    forbidden_payloads = [
        {"amount": 9999.0},
        {"account_id": other_bank_id},
        {"to_account_id": other_bank_id},
        {"tx_type": "expense"},
        {"occurred_at": "2026-11-25T09:00:00"},
        {"note": "含禁止欄位", "amount": 123.0},
    ]

    for tid in linked_tx_ids:
        before = seeded_db.get(Transaction, tid)
        orig_amount = before.amount
        orig_acc = before.account_id
        orig_to_acc = before.to_account_id
        orig_type = before.tx_type
        orig_dt = before.occurred_at

        for bad_body in forbidden_payloads:
            r_bad = client.put(f"/api/transactions/{tid}", json=bad_body, headers=HEADERS)
            assert r_bad.status_code == 400, f"tx={tid} body={bad_body} got {r_bad.status_code}"

        seeded_db.refresh(before)
        assert before.amount == orig_amount
        assert before.account_id == orig_acc
        assert before.to_account_id == orig_to_acc
        assert before.tx_type == orig_type
        assert before.occurred_at == orig_dt

        # Modifying `note` alone MUST succeed
        r_ok = client.put(
            f"/api/transactions/{tid}",
            json={"note": f"已核對備註 #{tid}"},
            headers=HEADERS,
        )
        assert r_ok.status_code == 200, r_ok.text
        assert r_ok.json()["note"] == f"已核對備註 #{tid}"


# ---------------------------------------------------------------------------
# 10. Analytics currency=ALL warns & skips missing FX rates (never uses 1.0)
# ---------------------------------------------------------------------------


def test_analytics_all_warns_and_skips_missing_fx_rate(
    client: TestClient, seeded_db: Session
):
    twd_id = _create_account(client, "警告台幣", "bank", "TWD", 10000.0)
    eur_id = _create_account(client, "歐元現金", "cash", "EUR", 200.0)
    cat_id = _get_expense_cat_id(seeded_db)

    assert (
        client.post(
            "/api/transactions",
            json={
                "occurred_at": "2026-11-10T12:00:00",
                "tx_type": "expense",
                "account_id": twd_id,
                "category_id": cat_id,
                "amount": 1000.0,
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
                "account_id": eur_id,
                "category_id": cat_id,
                "amount": 50.0,
                "currency": "EUR",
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
    # Must NOT treat 50 EUR as 50 TWD (1.0)
    assert data["kpis"]["total_expense"] == 1000.0
    assert data["missing_fx_currencies"] == ["EUR"]
    assert "EUR" not in data["fx_rates_used"]
    assert len(data["warnings"]) == 1
    assert "EUR" in data["warnings"][0]
    assert data["by_currency"]["EUR"]["expense"] == 50.0

    # Once an EUR FX rate is configured, warning disappears and EUR is converted properly
    seeded_db.add(
        ManualValuation(
            valuation_date=date(2026, 11, 1),
            target_type="fx_rate",
            target_code="EUR",
            unit_price_or_rate=35.0,
        )
    )
    seeded_db.commit()

    resp2 = client.get(
        "/api/analytics/summary",
        params={
            "start_date": "2026-11-01",
            "end_date": "2026-11-30",
            "currency": "ALL",
            "exclude_advances": "false",
        },
    )
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["kpis"]["total_expense"] == 2750.0
    assert data2["missing_fx_currencies"] == []
    assert data2["warnings"] == []
    assert data2["fx_rates_used"]["EUR"] == 35.0


# ---------------------------------------------------------------------------
# 11. First startup persists a fixed baseline_date once into app_settings
# ---------------------------------------------------------------------------


def test_lifespan_persists_baseline_date_once_on_first_startup(monkeypatch):
    import asyncio
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    import app.main as main_module
    from app.database import Base
    from app.models import AppSetting

    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    async def _noop_bg_loop():
        await asyncio.sleep(3600)

    monkeypatch.setattr(main_module, "engine", eng)
    monkeypatch.setattr(main_module, "SessionLocal", TestSession)
    monkeypatch.setattr(main_module, "_background_sync_loop", _noop_bg_loop)

    async def _boot_once():
        async with main_module.lifespan(main_module.app):
            pass

    # First startup: no baseline_date in app_settings -> writes fixed date
    monkeypatch.setenv("LEDGER_BASELINE_DATE", "2026-03-01")
    asyncio.run(_boot_once())
    with TestSession() as db:
        row = db.get(AppSetting, "baseline_date")
        assert row is not None
        assert row.value == "2026-03-01"

    # Second startup in a later month/env -> MUST NOT overwrite persisted baseline_date
    monkeypatch.setenv("LEDGER_BASELINE_DATE", "2026-09-01")
    asyncio.run(_boot_once())
    with TestSession() as db:
        row2 = db.get(AppSetting, "baseline_date")
        assert row2 is not None
        assert row2.value == "2026-03-01"

    eng.dispose()


# ---------------------------------------------------------------------------
# 12. Import template download & end-to-end import of examples/import_template.*
# ---------------------------------------------------------------------------


def test_import_templates_download_and_import_cleanly(client: TestClient, seeded_db: Session):
    # Template download endpoints
    r_xlsx = client.get("/api/import/template", params={"fmt": "xlsx"})
    assert r_xlsx.status_code == 200
    assert r_xlsx.content.startswith(b"PK")  # valid zip/xlsx

    r_csv = client.get("/api/import/template", params={"fmt": "csv"})
    assert r_csv.status_code == 200
    assert "交易類型" in r_csv.content.decode("utf-8-sig")

    r_bad = client.get("/api/import/template", params={"fmt": "txt"})
    assert r_bad.status_code == 400

    # Upload xlsx template -> imports all 9 sample rows cleanly
    r_up1 = client.post(
        "/api/import/suishouji",
        files={"file": ("import_template.xlsx", r_xlsx.content, "application/octet-stream")},
        headers=HEADERS,
    )
    assert r_up1.status_code == 200, r_up1.text
    s1 = r_up1.json()
    assert s1["total_rows"] == 9
    assert s1["inserted"] == 9
    assert s1["skipped_duplicates"] == 0

    # Re-uploading equivalent csv template skips duplicates cleanly
    r_up2 = client.post(
        "/api/import/suishouji",
        files={"file": ("import_template.csv", r_csv.content, "text/csv")},
        headers=HEADERS,
    )
    assert r_up2.status_code == 200, r_up2.text
    s2 = r_up2.json()
    assert s2["total_rows"] == 9
    assert s2["inserted"] == 0
    assert s2["skipped_duplicates"] == 9


# ---------------------------------------------------------------------------
# 13. Restore DB backup validates, auto-backs up live DB, restores & migrates
# ---------------------------------------------------------------------------


def test_restore_db_backup_validates_auto_backups_and_restores(
    client: TestClient, tmp_path, monkeypatch
):
    import sqlite3
    from sqlalchemy import create_engine
    from app.database import Base
    from app.routers import system as system_router

    live_db = tmp_path / "live.db"
    backups_dir = tmp_path / "backups"
    incoming_db = tmp_path / "incoming_backup.db"
    wrong_schema_db = tmp_path / "other.db"

    # Build a live DB with 1 marker account ("舊正式帳本帳戶")
    live_eng = create_engine(f"sqlite:///{live_db.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=live_eng)
    with sqlite3.connect(str(live_db)) as conn:
        conn.execute(
            "INSERT INTO accounts (name, account_type, currency, opening_balance, is_active, sort_order, created_at) "
            "VALUES ('舊正式帳本帳戶', 'bank', 'TWD', 999.0, 1, 10, '2026-11-01 00:00:00')"
        )
        conn.commit()

    # Build an incoming older-schema backup DB (missing loan_payments.principal_tx_id)
    in_eng = create_engine(f"sqlite:///{incoming_db.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=in_eng)
    in_eng.dispose()
    with sqlite3.connect(str(incoming_db)) as conn:
        conn.execute("DROP TABLE loan_payments")
        conn.execute(
            "CREATE TABLE loan_payments ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "liability_id INTEGER NOT NULL, "
            "tx_id INTEGER, "
            "payment_date DATE NOT NULL, "
            "principal_paid FLOAT NOT NULL DEFAULT 0, "
            "interest_paid FLOAT NOT NULL DEFAULT 0, "
            "created_at DATETIME)"
        )
        conn.execute(
            "INSERT INTO accounts (name, account_type, currency, opening_balance, is_active, sort_order, created_at) "
            "VALUES ('還原來源帳戶', 'cash', 'TWD', 8888.0, 1, 10, '2026-11-01 00:00:00')"
        )
        conn.commit()

    # Build an unrelated SQLite file missing required tables
    with sqlite3.connect(str(wrong_schema_db)) as conn:
        conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
        conn.commit()

    monkeypatch.setattr(system_router, "DB_PATH", live_db)
    monkeypatch.setattr(system_router, "BACKUP_DIR", backups_dir)
    monkeypatch.setattr(system_router, "engine", live_eng)

    try:
        # 1. Missing CSRF header -> 403
        r_csrf = client.post(
            "/api/system/restore",
            files={"file": ("backup.db", incoming_db.read_bytes(), "application/octet-stream")},
        )
        assert r_csrf.status_code == 403

        # 2. Invalid extension -> 400
        r_ext = client.post(
            "/api/system/restore",
            files={"file": ("bad.txt", b"hello", "text/plain")},
            headers=HEADERS,
        )
        assert r_ext.status_code == 400

        # 3. Non-SQLite bytes with .db extension -> 400
        r_magic = client.post(
            "/api/system/restore",
            files={"file": ("fake.db", b"not a sqlite file", "application/octet-stream")},
            headers=HEADERS,
        )
        assert r_magic.status_code == 400

        # 4. Valid SQLite but missing ledger tables -> 400
        r_schema = client.post(
            "/api/system/restore",
            files={"file": ("other.db", wrong_schema_db.read_bytes(), "application/octet-stream")},
            headers=HEADERS,
        )
        assert r_schema.status_code == 400

        # 5. Valid backup restore succeeds, creates pre_restore safety backup, and migrates schema
        r_ok = client.post(
            "/api/system/restore",
            files={"file": ("incoming_backup.db", incoming_db.read_bytes(), "application/octet-stream")},
            headers=HEADERS,
        )
        assert r_ok.status_code == 200, r_ok.text
        res = r_ok.json()
        assert res["status"] == "ok"
        assert res["accounts"] == 1
        assert res["pre_restore_backup"] is not None
        pre_backup_path = backups_dir / res["pre_restore_backup"]
        assert pre_backup_path.is_file()

        # Verify pre_restore backup still holds old live account
        with sqlite3.connect(str(pre_backup_path)) as conn:
            old_names = [r[0] for r in conn.execute("SELECT name FROM accounts").fetchall()]
            assert old_names == ["舊正式帳本帳戶"]

        # Verify live_db now holds restored account AND has migrated loan_payments.principal_tx_id
        with sqlite3.connect(str(live_db)) as conn:
            new_names = [r[0] for r in conn.execute("SELECT name FROM accounts").fetchall()]
            assert new_names == ["還原來源帳戶"]
            lp_cols = {r[1] for r in conn.execute("PRAGMA table_info(loan_payments)").fetchall()}
            assert "principal_tx_id" in lp_cols
    finally:
        live_eng.dispose()


