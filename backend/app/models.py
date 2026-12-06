from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    account_type: Mapped[str] = mapped_column(String(40), nullable=False, default="other")
    # cash | bank | credit_card | ewallet | investment | advance_receivable | other
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="TWD")
    opening_balance: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    opening_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("parent_name", "name", "tx_type", name="uq_category_parent_name_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    tx_type: Mapped[str] = mapped_column(String(20), nullable=False, default="expense")  # expense | income
    is_advance_related: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_tx_occurred_type", "occurred_at", "tx_type"),
        Index("ix_tx_account_occurred", "account_id", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    tx_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    # expense | income | transfer | advance_out | advance_reimburse | advance_settle
    # | balance_adjust | liability_adjust | receivable_adjust
    account_id: Mapped[Optional[int]] = mapped_column(ForeignKey("accounts.id"), nullable=True, index=True)
    to_account_id: Mapped[Optional[int]] = mapped_column(ForeignKey("accounts.id"), nullable=True, index=True)
    category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("categories.id"), nullable=True, index=True)

    amount: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="TWD")
    to_amount: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    to_currency: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    fx_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    invoice_no: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, index=True)
    merchant: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    member: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    project: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    is_reconciled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_cross_currency: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="manual")
    import_hash: Mapped[Optional[str]] = mapped_column(String(64), unique=True, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    account: Mapped[Optional[Account]] = relationship("Account", foreign_keys=[account_id])
    to_account: Mapped[Optional[Account]] = relationship("Account", foreign_keys=[to_account_id])
    category: Mapped[Optional[Category]] = relationship("Category")
    advance_items: Mapped[list["AdvanceItem"]] = relationship("AdvanceItem", back_populates="source_tx")
    invoice_meta: Mapped[Optional["InvoiceMeta"]] = relationship(
        "InvoiceMeta", back_populates="transaction", uselist=False, cascade="all, delete-orphan"
    )


class AdvanceItem(Base):
    __tablename__ = "advance_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_tx_id: Mapped[Optional[int]] = mapped_column(ForeignKey("transactions.id"), nullable=True, index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    counterparty_group: Mapped[str] = mapped_column(String(80), nullable=False, default="其他", index=True)
    counterparty_name: Mapped[str] = mapped_column(String(100), nullable=False, default="其他")
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    settled_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", index=True)
    # open | partial | settled
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    source_tx: Mapped[Optional[Transaction]] = relationship("Transaction", back_populates="advance_items")
    settlements: Mapped[list["AdvanceSettlement"]] = relationship(
        "AdvanceSettlement", back_populates="advance_item", cascade="all, delete-orphan"
    )


class AdvanceSettlement(Base):
    __tablename__ = "advance_settlements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    advance_item_id: Mapped[int] = mapped_column(ForeignKey("advance_items.id"), nullable=False, index=True)
    settlement_tx_id: Mapped[Optional[int]] = mapped_column(ForeignKey("transactions.id"), nullable=True, index=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    settled_at: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    advance_item: Mapped[AdvanceItem] = relationship("AdvanceItem", back_populates="settlements")
    settlement_tx: Mapped[Optional[Transaction]] = relationship("Transaction")


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    asset_class: Mapped[str] = mapped_column(String(20), nullable=False)  # stock | fx | gold | deposit
    strategy: Mapped[str] = mapped_column(String(40), nullable=False, default="long_term")
    # dca | ma_saving | swing | long_term | gold | fx | other
    institution: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="TWD")
    unit_label: Mapped[str] = mapped_column(String(20), nullable=False, default="股")
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    trades: Mapped[list["AssetTrade"]] = relationship("AssetTrade", back_populates="asset")


class AssetTrade(Base):
    __tablename__ = "asset_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), nullable=False, index=True)
    cash_account_id: Mapped[Optional[int]] = mapped_column(ForeignKey("accounts.id"), nullable=True)
    linked_tx_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    trade_type: Mapped[str] = mapped_column(String(20), nullable=False)
    # buy | sell | dividend | interest | rebate | split | rights
    quantity: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    fee: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    tax: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    fx_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    exit_tag: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    asset: Mapped[Asset] = relationship("Asset", back_populates="trades")


class TermDeposit(Base):
    __tablename__ = "term_deposits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bank_name: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="TWD")
    principal: Mapped[float] = mapped_column(Float, nullable=False)
    cost_fx_rate: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    cost_twd: Mapped[float] = mapped_column(Float, nullable=False)
    annual_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    start_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    maturity_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    term_months: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    auto_renew: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)
    # active | redeemed
    redeem_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    redeem_fx_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    redeem_twd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    interest_earned: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    linked_account_id: Mapped[Optional[int]] = mapped_column(ForeignKey("accounts.id"), nullable=True)
    open_tx_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    redeem_tx_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    interest_tx_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class RecurringExpense(Base):
    __tablename__ = "recurring_expenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="TWD")
    billing_cycle: Mapped[str] = mapped_column(String(20), nullable=False, default="monthly")
    # monthly | yearly
    expense_tier: Mapped[str] = mapped_column(String(20), nullable=False, default="essential")
    # essential | discretionary
    category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("categories.id"), nullable=True)
    account_id: Mapped[Optional[int]] = mapped_column(ForeignKey("accounts.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class FinancialMilestone(Base):
    __tablename__ = "financial_milestones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    target_age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    milestone_type: Mapped[str] = mapped_column(String(30), nullable=False, default="net_worth")
    # retirement | net_worth | housing | passive_income | other
    target_net_worth: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    target_passive_monthly: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    service_years: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class ManualValuation(Base):
    __tablename__ = "manual_valuations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    valuation_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(30), nullable=False)  # asset | fx_rate | net_worth_snapshot
    target_code: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    unit_price_or_rate: Mapped[float] = mapped_column(Float, nullable=False)
    is_snapshot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class Liability(Base):
    __tablename__ = "liabilities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    loan_type: Mapped[str] = mapped_column(String(30), nullable=False, default="mortgage")
    principal_total: Mapped[float] = mapped_column(Float, nullable=False)
    remaining_principal: Mapped[float] = mapped_column(Float, nullable=False)
    annual_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_months: Mapped[int] = mapped_column(Integer, nullable=False, default=360)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    payments: Mapped[list["LoanPayment"]] = relationship("LoanPayment", back_populates="liability")


class LoanPayment(Base):
    __tablename__ = "loan_payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    liability_id: Mapped[int] = mapped_column(ForeignKey("liabilities.id"), nullable=False, index=True)
    tx_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    principal_tx_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    payment_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    principal_paid: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    interest_paid: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    liability: Mapped[Liability] = relationship("Liability", back_populates="payments")


class SyncLog(Base):
    __tablename__ = "sync_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    source: Mapped[str] = mapped_column(String(30), nullable=False)  # tg_text | tg_photo | tg_callback | web_quick | web_invoice | invoice_lottery
    external_id: Mapped[Optional[str]] = mapped_column(String(120), nullable=True, index=True)
    raw_input: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ok")  # ok | duplicate | error | undone
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_tx_ids: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)  # comma-separated tx ids
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class InvoiceDraw(Base):
    __tablename__ = "invoice_draws"

    period: Mapped[str] = mapped_column(String(10), primary_key=True)  # e.g. "11509"
    period_label: Mapped[str] = mapped_column(String(30), nullable=False)  # e.g. "115年09-10月"
    special_prize: Mapped[str] = mapped_column(String(16), nullable=False)
    grand_prize: Mapped[str] = mapped_column(String(16), nullable=False)
    first_prizes_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    additional_sixth_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    claim_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    claim_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="mof_rss")  # mof_rss | manual
    source_url: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    notified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class InvoiceMeta(Base):
    __tablename__ = "invoice_meta"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tx_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    invoice_no: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    invoice_kind: Mapped[str] = mapped_column(String(30), nullable=False, default="einvoice_qr")
    # einvoice_qr | traditional_ocr | manual
    buyer_ban: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    seller_ban: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    is_excluded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    exclude_reason: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    is_claimed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)

    transaction: Mapped["Transaction"] = relationship("Transaction", back_populates="invoice_meta")

