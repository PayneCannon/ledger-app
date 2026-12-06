from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field


class AccountOut(BaseModel):
    id: int
    name: str
    account_type: str
    currency: str
    opening_balance: float
    opening_date: Optional[date]
    current_balance: float = 0.0
    tx_count_since_baseline: int = 0
    total_tx_count: int = 0
    is_active: bool
    sort_order: int


class AccountCreate(BaseModel):
    name: str
    account_type: str = "other"
    currency: str = "TWD"
    opening_balance: float = 0.0
    opening_date: Optional[date] = None
    is_active: bool = True


class AccountUpdate(BaseModel):
    name: Optional[str] = None
    account_type: Optional[str] = None
    currency: Optional[str] = None
    opening_balance: Optional[float] = None
    opening_date: Optional[date] = None
    is_active: Optional[bool] = None
    sort_order: Optional[int] = None


class BaselineItem(BaseModel):
    account_id: int
    opening_balance: float
    is_active: Optional[bool] = None


class BaselineBatchUpdate(BaseModel):
    baseline_date: date
    items: list[BaselineItem]


class CashCountRequest(BaseModel):
    actual_balance: float
    counted_at: Optional[datetime] = None
    note: Optional[str] = None


class CategoryOut(BaseModel):
    id: int
    parent_name: str
    name: str
    tx_type: str
    is_advance_related: bool
    is_active: bool = True
    tx_count: int = 0


class CategoryCreate(BaseModel):
    parent_name: str
    name: str
    tx_type: str = "expense"
    is_advance_related: bool = False
    is_active: bool = True


class CategoryUpdate(BaseModel):
    parent_name: Optional[str] = None
    name: Optional[str] = None
    tx_type: Optional[str] = None
    is_advance_related: Optional[bool] = None
    is_active: Optional[bool] = None


class AdvanceSplitInput(BaseModel):
    counterparty_group: str = "其他"
    counterparty_name: str = "其他"
    amount: float = Field(gt=0)
    note: Optional[str] = None


class TransactionCreate(BaseModel):
    occurred_at: datetime
    tx_type: str
    account_id: int
    to_account_id: Optional[int] = None
    category_id: Optional[int] = None
    amount: float
    currency: Optional[str] = None
    to_amount: Optional[float] = None
    to_currency: Optional[str] = None
    fx_rate: Optional[float] = None
    invoice_no: Optional[str] = None
    merchant: Optional[str] = None
    member: Optional[str] = None
    project: Optional[str] = None
    note: Optional[str] = None
    is_reconciled: bool = False
    advance_splits: Optional[list[AdvanceSplitInput]] = None


class TransactionUpdate(BaseModel):
    occurred_at: Optional[datetime] = None
    tx_type: Optional[str] = None
    account_id: Optional[int] = None
    to_account_id: Optional[int] = None
    category_id: Optional[int] = None
    amount: Optional[float] = None
    currency: Optional[str] = None
    to_amount: Optional[float] = None
    to_currency: Optional[str] = None
    fx_rate: Optional[float] = None
    invoice_no: Optional[str] = None
    merchant: Optional[str] = None
    member: Optional[str] = None
    project: Optional[str] = None
    note: Optional[str] = None
    is_reconciled: Optional[bool] = None


class BatchReconcileRequest(BaseModel):
    transaction_ids: list[int]
    is_reconciled: bool


class AdvanceCreate(BaseModel):
    occurred_at: datetime
    counterparty_group: str
    counterparty_name: str
    amount: float = Field(gt=0)
    paid_from_account_id: Optional[int] = None
    note: Optional[str] = None


class BatchSettleRequest(BaseModel):
    advance_item_ids: list[int]
    deposit_account_id: int
    settled_at: date
    custom_amounts: Optional[dict[int, float]] = None
    note: Optional[str] = None


class SettingUpdate(BaseModel):
    baseline_date: Optional[date] = None
