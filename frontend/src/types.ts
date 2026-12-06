export interface Account {
  id: number
  name: string
  account_type: string
  currency: string
  opening_balance: number
  opening_date: string | null
  current_balance: number
  tx_count_since_baseline: number
  total_tx_count: number
  tx_count_up_to_today?: number
  unreconciled_count?: number
  is_active: boolean
  sort_order: number
}

export interface AccountsResponse {
  baseline_date: string
  accounts: Account[]
  summary: {
    twd_liquid_total: number
    twd_credit_card_total: number
    twd_net_cash_after_cards: number
  }
}

export interface Category {
  id: number
  parent_name: string
  name: string
  tx_type: 'expense' | 'income'
  is_advance_related: boolean
  is_active: boolean
  tx_count?: number
}

export interface Transaction {
  id: number
  occurred_at: string
  tx_type: string
  account_id: number | null
  account_name: string | null
  to_account_id: number | null
  to_account_name: string | null
  category_id: number | null
  parent_category: string | null
  category_name: string | null
  is_advance_category: boolean
  amount: number
  currency: string
  to_amount: number | null
  to_currency: string | null
  fx_rate: number | null
  invoice_no: string | null
  merchant: string | null
  member: string | null
  project: string | null
  note: string | null
  is_reconciled: boolean
  is_cross_currency: boolean
  source: string
}

export interface TransactionsResponse {
  items: Transaction[]
  pagination: {
    page: number
    page_size: number
    total: number
    total_pages: number
  }
  summary: {
    total_count: number
    reconciled_count: number
    expense_sum: number
    income_sum: number
    reconciled_expense_sum: number
    unreconciled_expense_sum: number
  }
}

export interface CategoryChildBreakdown {
  category_id: number | null
  name: string
  total: number
  count: number
  pct: number
}

export interface CategoryParentBreakdown {
  parent_name: string
  total: number
  count: number
  pct: number
  children: CategoryChildBreakdown[]
}

export interface AnalyticsSummary {
  range: {
    start_date: string
    end_date: string
    span_days: number
    granularity: string
    currency: string
    display_currency?: string
    is_fx_converted?: boolean
    exclude_advances: boolean
  }
  data_bounds: {
    min_date: string | null
    max_date: string | null
  }
  currency_counts: Record<string, number>
  fx_rates_used?: Record<string, number>
  missing_fx_currencies?: string[]
  warnings?: string[]
  by_currency?: Record<
    string,
    { income: number; expense: number; net_savings: number; tx_count: number }
  >
  kpis: {
    total_income: number
    total_expense: number
    net_savings: number
    savings_rate: number
    avg_daily_expense: number
    tx_count: number
    excluded_advance_expense: number
    excluded_advance_income: number
  }
  compare: {
    mode: string
    start_date: string
    end_date: string
    total_income: number
    total_expense: number
    net_savings: number
    savings_rate: number
    income_delta_pct: number | null
    expense_delta_pct: number | null
    savings_delta_pct: number | null
  } | null
  trend: { period: string; income: number; expense: number; net: number }[]
  expense_by_parent: CategoryParentBreakdown[]
  income_by_parent: CategoryParentBreakdown[]
  top_expenses: {
    id: number
    occurred_at: string
    amount: number
    amount_twd?: number | null
    currency: string
    account_name: string
    parent_category: string
    category_name: string
    note: string
  }[]
}

export interface AdvanceItem {
  id: number
  source_tx_id: number | null
  source_account_name: string | null
  occurred_at: string
  counterparty_group: string
  counterparty_name: string
  amount: number
  settled_amount: number
  remaining_amount: number
  status: 'open' | 'partial' | 'settled'
  days_open: number
  note: string
}

export interface AdvancesResponse {
  items: AdvanceItem[]
  summary: {
    total_unsettled_amount: number
    total_open_count: number
    by_group: {
      group: string
      open_count: number
      remaining_total: number
      max_days: number
    }[]
    all_groups: string[]
  }
}

export interface DrilldownFilter {
  start_date?: string
  end_date?: string
  parent_category?: string
  category_id?: number
  tx_type?: string
  currency?: string
  exclude_advances?: boolean
}

export interface SyncConfig {
  tg_bot_token: string
  has_tg_bot_token: boolean
  tg_user_id: string
  gas_webhook_url: string
  gas_sync_secret: string
  has_gas_sync_secret: boolean
  auto_sync_on_startup: boolean
  auto_sync_interval_sec: number
}

export interface SyncLogItem {
  id: number
  synced_at: string
  source: string
  external_id: string | null
  raw_input: string | null
  status: string
  summary: string | null
  created_tx_ids: string | null
  error_message: string | null
}

export interface QuickParsePreview {
  action: string
  occurred_at: string
  account_name?: string
  category_label?: string
  preview: string
  [key: string]: unknown
}

export interface ScannedInvoice {
  invoice_no: string
  invoice_date: string
  random_code: string
  sales_amount: number
  total_amount: number
  buyer_ban?: string
  seller_ban: string
  items: { name: string; qty: number; unit_price: number; subtotal: number }[]
  summary_note: string
  has_right_qr: boolean
  invoice_kind: 'einvoice_qr' | 'traditional_ocr' | string
  ocr_engine: string | null
  ocr_raw_text: string
  ocr_warnings: string[]
  is_duplicate: boolean
  duplicate_tx_id: number | null
  suggested_account_id: number | null
  suggested_account_name: string
  suggested_category_id: number | null
  suggested_category_label: string
  advance_group: string | null
  suggested_note: string
}

export interface InvoiceDraw {
  period: string
  period_label: string
  special_prize: string
  grand_prize: string
  first_prizes: string[]
  additional_sixth: string[]
  draw_date: string
  claim_start: string | null
  claim_end: string | null
  days_left_to_claim: number | null
  is_expired: boolean
  source: string
  source_url: string | null
  fetched_at: string | null
  notified_at: string | null
}

export interface InvoiceLotteryEntry {
  tx_id: number
  invoice_no: string
  invoice_no_formatted: string
  invoice_date: string
  period: string
  period_label: string
  amount: number
  currency: string
  tx_type: string
  account_name: string | null
  category_label: string | null
  note: string
  source: string
  invoice_kind: string
  buyer_ban: string | null
  is_excluded: boolean
  exclude_reason: string | null
  is_claimed: boolean
  claimed_at: string | null
  status: 'won' | 'claimed' | 'pending' | 'not_won' | 'excluded'
  won: boolean
  prize_tier: string | null
  prize_name: string | null
  prize_amount: number
  matched_suffix: string | null
}

export interface InvoicePeriodSummary {
  period: string
  period_label: string
  draw_date: string
  has_draw: boolean
  notified_at: string | null
  invoice_count: number
  eligible_count: number
  excluded_count: number
  won_count: number
  claimed_count: number
  unclaimed_won_count: number
  total_prize_amount: number
}

export interface InvoiceLotteryOverview {
  selected_period: string
  selected_period_label: string
  selected_draw_date: string
  selected_draw: InvoiceDraw | null
  selected_summary: {
    invoice_count: number
    eligible_count: number
    excluded_count: number
    won_count: number
    claimed_count: number
    unclaimed_won_count: number
    total_prize_amount: number
  }
  invoices: InvoiceLotteryEntry[]
  periods: InvoicePeriodSummary[]
  draws: InvoiceDraw[]
  expected_latest_drawn_period: string
  last_rss_fetch_at: string | null
  global_unclaimed_count: number
  global_unclaimed_amount: number
}

export interface WealthStrategyConfig {
  id: string
  label: string
  color: string
  asset_class: string
  default_unit: string
  is_active: boolean
}

export interface WealthCurrencyConfig {
  code: string
  label: string
  symbol: string
  default_fx_rate: number
  is_active: boolean
}

export interface RealizedEventItem {
  trade_id: number
  asset_id: number
  symbol: string
  asset_name: string
  strategy: string
  strategy_label: string
  currency: string
  unit_label: string
  sell_date: string
  first_buy_date: string | null
  quantity: number
  unit_price: number
  removed_cost: number
  removed_cost_twd: number
  net_proceeds: number
  net_proceeds_twd: number
  realized_pnl: number
  realized_pnl_twd: number
  fx_rate: number
  exit_tag: string
  holding_days: number | null
  note: string
}

export interface CashIncomeEventItem {
  trade_id: number
  asset_id: number
  symbol: string
  asset_name: string
  currency: string
  trade_date: string
  trade_type: string
  amount: number
  amount_twd: number
}

export interface AssetPosition {
  id: number
  symbol: string
  name: string
  asset_class: string
  asset_class_label: string
  strategy: string
  strategy_label: string
  institution: string
  currency: string
  unit_label: string
  is_archived: boolean
  status: 'open' | 'closed'
  quantity: number
  avg_cost: number
  cost_basis: number
  total_bought_cost: number
  total_sold_proceeds: number
  current_price: number
  fx_rate: number
  market_value: number
  market_value_twd: number
  cost_basis_twd: number
  unrealized_pnl: number
  unrealized_pnl_twd: number
  unrealized_pct: number
  realized_pnl: number
  realized_pnl_twd: number
  dividend_income: number
  interest_income: number
  rebate_income: number
  cash_income_total: number
  total_pnl: number
  total_pnl_twd: number
  total_return_pct: number
  recovered_amount: number
  payback_pct: number
  is_house_money: boolean
  first_buy_date: string | null
  last_sell_date: string | null
  last_trade_date: string | null
  holding_days: number | null
  last_exit_tag: string
  trade_count: number
}

export interface AssetTradeItem {
  id: number
  asset_id: number
  symbol: string
  asset_name: string
  asset_class: string
  strategy: string
  strategy_label: string
  currency: string
  unit_label: string
  cash_account_id: number | null
  cash_account_name: string
  linked_tx_id: number | null
  trade_date: string
  trade_type: 'buy' | 'sell' | 'dividend' | 'interest' | 'rebate' | 'split' | 'rights'
  quantity: number
  unit_price: number
  fee: number
  tax: number
  total_amount: number
  fx_rate: number | null
  exit_tag: string
  note: string
}

export interface RealizedSummary {
  total_realized_pnl_twd: number
  total_cash_income_twd: number
  total_realized_with_div_twd: number
  win_count: number
  loss_count: number
  win_rate_pct: number
  by_year: { year: string; realized_pnl_twd: number }[]
}

export interface TermDepositItem {
  id: number
  bank_name: string
  name: string
  currency: string
  principal: number
  cost_fx_rate: number
  cost_twd: number
  annual_rate: number
  start_date: string
  maturity_date: string | null
  term_months: number | null
  auto_renew: boolean
  status: 'active' | 'redeemed'
  redeem_date: string | null
  redeem_fx_rate: number | null
  redeem_twd: number | null
  interest_earned: number
  linked_account_id: number | null
  linked_account_name: string
  open_tx_id: number | null
  redeem_tx_id: number | null
  interest_tx_id: number | null
  note: string
  current_fx_rate: number
  current_value_twd: number
  fx_pnl_twd: number
  est_annual_interest: number
  est_annual_interest_twd: number
  days_to_maturity: number | null
  is_maturing_soon: boolean
}

export interface DepositSummary {
  active_count: number
  redeemed_count: number
  maturing_soon_count: number
  maturing_90d_count?: number
  maturing_90d_principal_twd?: number
  twd_active_total: number
  fx_active_total_twd: number
  total_active_twd: number
  total_active_cost_twd: number
  total_active_fx_pnl_twd: number
  est_annual_interest_twd: number
  redeemed_interest_this_year_twd: number
}

export interface RecurringExpenseItem {
  id: number
  name: string
  amount: number
  currency: string
  billing_cycle: 'monthly' | 'yearly'
  expense_tier: 'essential' | 'discretionary'
  category_id: number | null
  account_id: number | null
  is_active: boolean
  note: string
  monthly_twd: number
  yearly_twd: number
}

export interface RecurringSummary {
  monthly_essential_twd: number
  yearly_essential_twd: number
  monthly_discretionary_twd: number
  yearly_discretionary_twd: number
  monthly_total_budget_twd: number
  yearly_total_budget_twd: number
  actual_trailing_12m_twd: number
  budget_vs_actual_diff_twd: number
}

export interface FinancialMilestoneItem {
  id: number
  target_year: number
  roc_year: number
  target_age: number | null
  title: string
  milestone_type: 'retirement' | 'net_worth' | 'housing' | 'passive_income' | 'other'
  target_net_worth: number | null
  target_passive_monthly: number | null
  service_years: number | null
  note: string
  sort_order: number
  years_left: number
  net_worth_progress_pct: number | null
  net_worth_gap_twd: number | null
  passive_progress_pct: number | null
}

export interface LiabilityItem {
  id: number
  name: string
  loan_type: string
  principal_total: number
  remaining_principal: number
  annual_rate: number
  total_months: number
  start_date: string
  is_active: boolean
  est_monthly_payment: number
  paid_principal_total: number
  paid_interest_total: number
  payments_count: number
  repaid_pct: number
}

export interface WealthSnapshotItem {
  id: number
  date: string
  net_worth_twd: number
  total_assets_twd: number
  total_liabilities_twd: number
  portfolio_market_twd: number
  deposits_total_twd: number
  breakdown: Record<string, number> | null
  note: string
}

export interface CashflowCalendarMonth {
  month: string
  label: string
  deposit_interest_twd: number
  est_dividend_twd: number
  total_passive_twd: number
  maturing_principal_twd: number
  maturing_count: number
  maturing_items: string[]
  dividend_items: string[]
}

export interface WealthOverview {
  kpis: {
    total_assets_twd: number
    total_liabilities_twd: number
    net_worth_twd: number
    twd_cash_bank: number
    fx_cash_bank_twd: number
    liquid_cash_total_twd?: number
    advances_receivable_twd: number
    portfolio_market_twd: number
    portfolio_cost_twd: number
    portfolio_unrealized_twd: number
    portfolio_total_pnl_twd: number
    deposits_market_twd: number
    deposits_twd_active: number
    deposits_fx_active_twd: number
    deposits_est_annual_interest_twd: number
    maturing_90d_count?: number
    maturing_90d_principal_twd?: number
    credit_card_debt_twd: number
    loan_remaining_total: number
    avg_monthly_expense_twd: number
    emergency_months: number
    passive_income_this_year_twd: number
    ledger_passive_this_year_twd: number
    portfolio_passive_this_year_twd: number
    est_annual_passive_twd: number
    est_monthly_passive_twd: number
    essential_coverage_pct?: number
    actual_coverage_pct?: number
    earning_assets_twd?: number
    idle_cash_twd?: number
    earning_asset_ratio_pct?: number
  }
  fx_rates: Record<string, number>
  strategies: WealthStrategyConfig[]
  currencies: WealthCurrencyConfig[]
  positions: AssetPosition[]
  realized_summary: RealizedSummary
  realized_events: RealizedEventItem[]
  cash_income_events: CashIncomeEventItem[]
  cashflow_calendar?: CashflowCalendarMonth[]
  deposits: TermDepositItem[]
  deposit_summary: DepositSummary
  recurring_expenses: RecurringExpenseItem[]
  recurring_summary: RecurringSummary
  milestones: FinancialMilestoneItem[]
  allocation: { name: string; value: number }[]
  liabilities: LiabilityItem[]
  snapshots: WealthSnapshotItem[]
}


