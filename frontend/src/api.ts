import type {
  AccountsResponse,
  AdvancesResponse,
  AnalyticsSummary,
  AssetTradeItem,
  Category,
  InvoiceDraw,
  InvoiceLotteryOverview,
  QuickParsePreview,
  ScannedInvoice,
  SyncConfig,
  SyncLogItem,
  TransactionsResponse,
  WealthOverview,
} from './types'

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const headers = new Headers(options?.headers)
  headers.set('X-Ledger-Client', '1')
  if (!(options?.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const res = await fetch(url, {
    ...options,
    headers,
  })
  if (!res.ok) {
    let msg = `HTTP ${res.status}`
    try {
      const err = await res.json()
      msg = err.detail || JSON.stringify(err)
    } catch {
      // ignore
    }
    throw new Error(msg)
  }
  return res.json()
}

function toQuery(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') {
      sp.set(k, String(v))
    }
  }
  const qs = sp.toString()
  return qs ? `?${qs}` : ''
}

export const api = {
  health: () =>
    request<{
      status: string
      db_path: string
      transactions: number
      accounts: number
      categories: number
      open_advances: number
    }>('/api/health'),

  getAnalytics: (params: {
    start_date: string
    end_date: string
    exclude_advances: boolean
    currency: string
    compare: string
    granularity: string
  }) => request<AnalyticsSummary>(`/api/analytics/summary${toQuery(params)}`),

  getAccounts: () => request<AccountsResponse>('/api/accounts'),

  createAccount: (body: {
    name: string
    account_type: string
    currency: string
    opening_balance: number
    opening_date?: string
  }) => request('/api/accounts', { method: 'POST', body: JSON.stringify(body) }),

  updateAccount: (
    accountId: number,
    body: {
      name?: string
      account_type?: string
      currency?: string
      opening_balance?: number
      is_active?: boolean
      sort_order?: number
    },
  ) =>
    request(`/api/accounts/${accountId}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),

  batchUpdateBaseline: (body: {
    baseline_date: string
    items: { account_id: number; opening_balance: number; is_active?: boolean }[]
  }) =>
    request<AccountsResponse>('/api/accounts/baseline/batch', {
      method: 'PUT',
      body: JSON.stringify(body),
    }),

  cashCount: (accountId: number, body: { actual_balance: number; note?: string }) =>
    request<{
      adjusted: boolean
      diff: number
      message: string
    }>(`/api/accounts/${accountId}/cash-count`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  reconcileAccount: (accountId: number, body: { is_reconciled: boolean; up_to_date?: string }) =>
    request<{
      account_id: number
      account_name: string
      is_reconciled: boolean
      updated_count: number
      up_to_date: string
      message: string
    }>(`/api/accounts/${accountId}/reconcile`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  batchReconcileAccounts: (body: {
    account_ids: number[]
    is_reconciled: boolean
    up_to_date?: string
  }) =>
    request<{
      updated_count: number
      account_count: number
      is_reconciled: boolean
      up_to_date: string
    }>('/api/accounts/reconcile/batch', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  getCategories: () => request<{ items: Category[] }>('/api/categories'),

  createCategory: (body: {
    parent_name: string
    name: string
    tx_type: 'expense' | 'income'
    is_advance_related?: boolean
    is_active?: boolean
  }) =>
    request<Category>('/api/categories', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  updateCategory: (
    categoryId: number,
    body: {
      parent_name?: string
      name?: string
      tx_type?: 'expense' | 'income'
      is_advance_related?: boolean
      is_active?: boolean
    },
  ) =>
    request<Category>(`/api/categories/${categoryId}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),

  getTransactions: (params: {
    start_date?: string
    end_date?: string
    account_id?: number | string
    category_id?: number | string
    parent_category?: string
    tx_type?: string
    currency?: string
    keyword?: string
    reconciled?: string
    exclude_advances?: boolean
    sort_by?: string
    sort_dir?: string
    page?: number
    page_size?: number
  }) => request<TransactionsResponse>(`/api/transactions${toQuery(params)}`),

  createTransaction: (body: Record<string, unknown>) =>
    request('/api/transactions', { method: 'POST', body: JSON.stringify(body) }),

  updateTransaction: (id: number, body: Record<string, unknown>) =>
    request(`/api/transactions/${id}`, { method: 'PUT', body: JSON.stringify(body) }),

  deleteTransaction: (id: number) =>
    request<{ deleted: number; reverted_advances?: number }>(`/api/transactions/${id}`, {
      method: 'DELETE',
    }),

  batchReconcile: (transaction_ids: number[], is_reconciled: boolean) =>
    request('/api/transactions/reconcile/batch', {
      method: 'PATCH',
      body: JSON.stringify({ transaction_ids, is_reconciled }),
    }),

  getAdvances: (params: { status?: string; group?: string; keyword?: string }) =>
    request<AdvancesResponse>(`/api/advances${toQuery(params)}`),

  createAdvance: (body: {
    occurred_at: string
    counterparty_group: string
    counterparty_name: string
    amount: number
    paid_from_account_id?: number | null
    note?: string
  }) => request('/api/advances', { method: 'POST', body: JSON.stringify(body) }),

  batchSettleAdvances: (body: {
    advance_item_ids: number[]
    deposit_account_id: number
    settled_at: string
    custom_amounts?: Record<number, number>
    note?: string
  }) =>
    request<{
      settlement_tx_id: number
      settled_count: number
      total_settled_amount: number
      deposit_account_name: string
    }>('/api/advances/settle/batch', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  deleteAdvance: (id: number, deleteLinkedTx = true) =>
    request<{ deleted: number; deleted_source_tx_id: number | null }>(
      `/api/advances/${id}${toQuery({ delete_linked_tx: deleteLinkedTx })}`,
      { method: 'DELETE' },
    ),

  getImportTemplateUrl: (fmt: 'xlsx' | 'csv' = 'xlsx') => `/api/import/template?fmt=${fmt}`,

  importSuishouji: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<Record<string, unknown>>('/api/import/suishouji', {
      method: 'POST',
      body: fd,
    })
  },

  backupDb: () =>
    request<{ backup_file: string; filename: string; size_bytes: number }>('/api/system/backup', {
      method: 'POST',
    }),

  restoreDb: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<{
      status: string
      restored_from: string
      pre_restore_backup: string | null
      transactions: number
      accounts: number
      categories: number
    }>('/api/system/restore', {
      method: 'POST',
      body: fd,
    })
  },

  getSyncConfig: () => request<SyncConfig>('/api/sync/config'),

  saveSyncConfig: (body: Partial<SyncConfig>) =>
    request<SyncConfig>('/api/sync/config', { method: 'PUT', body: JSON.stringify(body) }),

  generateSyncSecret: () => request<{ secret: string }>('/api/sync/generate-secret', { method: 'POST' }),

  testSyncConnection: () =>
    request<{
      telegram: { ok: boolean; detail: string }
      gas: { ok: boolean; detail: string; pending_count?: number }
    }>('/api/sync/test', { method: 'POST' }),

  runSyncNow: () =>
    request<{
      pulled: number
      processed: number
      wiped: number
      results: { row_id: string; status: string; summary: string }[]
    }>('/api/sync/run', { method: 'POST' }),

  getSyncLogs: (limit = 30) => request<{ items: SyncLogItem[] }>(`/api/sync/logs?limit=${limit}`),

  quickParse: (text: string) =>
    request<QuickParsePreview>('/api/sync/quick-parse', {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),

  quickCommit: (text: string) =>
    request<{ parsed: QuickParsePreview; created_tx_ids: number[]; summary: string }>(
      '/api/sync/quick-commit',
      {
        method: 'POST',
        body: JSON.stringify({ text }),
      },
    ),

  scanInvoicePhoto: (file: File, caption = '') => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('caption', caption)
    return request<ScannedInvoice>('/api/sync/invoice/scan', {
      method: 'POST',
      body: fd,
    })
  },

  commitScannedInvoice: (body: {
    invoice_no: string
    invoice_date: string
    amount: number
    account_id: number
    category_id: number | null
    note: string
    advance_group: string | null
    invoice_kind?: string
    buyer_ban?: string | null
    seller_ban?: string | null
  }) =>
    request<{ status: string; created_tx_ids: number[]; summary: string }>('/api/sync/invoice/commit', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  getInvoiceLottery: (period?: string) =>
    request<InvoiceLotteryOverview>(`/api/invoices/lottery${toQuery({ period })}`),

  fetchMofDraws: () =>
    request<{
      fetched: number
      new_periods: string[]
      updated_periods: string[]
      latest_period: string
      notify?: { status: string; notified: boolean; period_label?: string }
    }>('/api/invoices/draws/fetch', { method: 'POST' }),

  saveManualDraw: (body: {
    period: string
    special_prize: string
    grand_prize: string
    first_prizes: string[]
    additional_sixth: string[]
  }) =>
    request<InvoiceDraw>('/api/invoices/draws/manual', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  notifyInvoiceDraw: (body: { period?: string; force_fetch?: boolean }) =>
    request<{
      period: string
      period_label?: string
      status: string
      notified: boolean
      detail?: string
    }>('/api/invoices/draws/notify', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  patchInvoiceMeta: (
    txId: number,
    body: { is_excluded?: boolean; exclude_reason?: string; is_claimed?: boolean },
  ) =>
    request(`/api/invoices/${txId}/meta`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),

  getWealthOverview: () => request<WealthOverview>('/api/wealth/overview'),

  saveWealthStrategies: (items: Record<string, unknown>[]) =>
    request<{ strategies: Record<string, unknown>[] }>('/api/wealth/settings/strategies', {
      method: 'PUT',
      body: JSON.stringify({ items }),
    }),

  saveWealthCurrencies: (items: Record<string, unknown>[]) =>
    request<{ currencies: Record<string, unknown>[] }>('/api/wealth/settings/currencies', {
      method: 'PUT',
      body: JSON.stringify({ items }),
    }),

  simulateWealth: (body: { asset_prices: Record<string, number>; fx_rates: Record<string, number> }) =>
    request<WealthOverview>('/api/wealth/simulate', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  syncWealthQuotes: () =>
    request<{
      synced_at: string
      saved: boolean
      updated_assets: { symbol: string; name: string; price: number; currency: string; source: string }[]
      updated_fx: { code: string; label: string; rate: number; source: string }[]
      skipped: { code: string; name: string; reason: string }[]
      overview: WealthOverview
    }>('/api/wealth/sync-quotes', { method: 'POST' }),

  saveWealthSnapshot: (body: {
    valuation_date: string
    asset_prices: Record<string, number>
    fx_rates: Record<string, number>
    note?: string
  }) =>
    request<WealthOverview>('/api/wealth/snapshot', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  deleteWealthSnapshot: (id: number) =>
    request(`/api/wealth/snapshots/${id}`, { method: 'DELETE' }),

  createAsset: (body: {
    symbol: string
    name: string
    asset_class: string
    strategy?: string
    institution?: string
    currency: string
    unit_label: string
  }) => request('/api/wealth/assets', { method: 'POST', body: JSON.stringify(body) }),

  updateAsset: (id: number, body: Record<string, unknown>) =>
    request(`/api/wealth/assets/${id}`, { method: 'PUT', body: JSON.stringify(body) }),

  deleteAsset: (id: number, deleteLinkedTx = false) =>
    request(`/api/wealth/assets/${id}${toQuery({ delete_linked_tx: deleteLinkedTx })}`, { method: 'DELETE' }),

  getAssetTrades: (assetId?: number) =>
    request<{ items: AssetTradeItem[] }>(`/api/wealth/trades${toQuery({ asset_id: assetId })}`),

  createAssetTrade: (body: Record<string, unknown>) =>
    request('/api/wealth/trades', { method: 'POST', body: JSON.stringify(body) }),

  deleteAssetTrade: (id: number, deleteLinkedTx = true) =>
    request(`/api/wealth/trades/${id}${toQuery({ delete_linked_tx: deleteLinkedTx })}`, { method: 'DELETE' }),

  createDeposit: (body: Record<string, unknown>) =>
    request('/api/wealth/deposits', { method: 'POST', body: JSON.stringify(body) }),

  updateDeposit: (id: number, body: Record<string, unknown>) =>
    request(`/api/wealth/deposits/${id}`, { method: 'PUT', body: JSON.stringify(body) }),

  redeemDeposit: (id: number, body: Record<string, unknown>) =>
    request(`/api/wealth/deposits/${id}/redeem`, { method: 'POST', body: JSON.stringify(body) }),

  renewDeposit: (id: number, body: Record<string, unknown>) =>
    request(`/api/wealth/deposits/${id}/renew`, { method: 'POST', body: JSON.stringify(body) }),

  deleteDeposit: (id: number, deleteLinkedTx = true) =>
    request(`/api/wealth/deposits/${id}${toQuery({ delete_linked_tx: deleteLinkedTx })}`, { method: 'DELETE' }),

  createRecurringExpense: (body: Record<string, unknown>) =>
    request('/api/wealth/recurring-expenses', { method: 'POST', body: JSON.stringify(body) }),

  updateRecurringExpense: (id: number, body: Record<string, unknown>) =>
    request(`/api/wealth/recurring-expenses/${id}`, { method: 'PUT', body: JSON.stringify(body) }),

  deleteRecurringExpense: (id: number) =>
    request(`/api/wealth/recurring-expenses/${id}`, { method: 'DELETE' }),

  createMilestone: (body: Record<string, unknown>) =>
    request('/api/wealth/milestones', { method: 'POST', body: JSON.stringify(body) }),

  updateMilestone: (id: number, body: Record<string, unknown>) =>
    request(`/api/wealth/milestones/${id}`, { method: 'PUT', body: JSON.stringify(body) }),

  deleteMilestone: (id: number) =>
    request(`/api/wealth/milestones/${id}`, { method: 'DELETE' }),

  createLiability: (body: Record<string, unknown>) =>
    request('/api/wealth/liabilities', { method: 'POST', body: JSON.stringify(body) }),

  deleteLiability: (id: number) => request(`/api/wealth/liabilities/${id}`, { method: 'DELETE' }),

  recordLoanPayment: (liabilityId: number, body: Record<string, unknown>) =>
    request(`/api/wealth/liabilities/${liabilityId}/payments`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
}

export function fmtMoney(
  val: number | null | undefined,
  currency = 'TWD',
  symbolMap?: Record<string, string>,
): string {
  const num = Number(val ?? 0)
  const code = (currency || 'TWD').toUpperCase()
  const prefix =
    symbolMap?.[code] ??
    (code === 'TWD'
      ? 'NT$'
      : code === 'USD'
        ? 'US$'
        : code === 'CNY'
          ? '¥'
          : code === 'JPY'
            ? 'JP¥'
            : code === 'EUR'
              ? '€'
              : code === 'GBP'
                ? '£'
                : `${code} `)
  const sign = num < 0 ? '-' : ''
  return `${sign}${prefix}${Math.abs(num).toLocaleString('zh-TW', {
    minimumFractionDigits: 0,
    maximumFractionDigits: code === 'TWD' || code === 'JPY' ? 0 : 2,
  })}`
}

export const TX_TYPE_LABELS: Record<string, { label: string; color: string }> = {
  expense: { label: '支出', color: 'bg-rose-50 text-rose-700 border-rose-200' },
  income: { label: '收入', color: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  transfer: { label: '轉帳', color: 'bg-sky-50 text-sky-700 border-sky-200' },
  advance_out: { label: '代墊借出', color: 'bg-amber-50 text-amber-800 border-amber-200' },
  advance_reimburse: { label: '代墊報銷', color: 'bg-amber-50 text-amber-800 border-amber-200' },
  advance_settle: { label: '代墊收回', color: 'bg-teal-50 text-teal-700 border-teal-200' },
  balance_adjust: { label: '餘額校正', color: 'bg-slate-100 text-slate-700 border-slate-300' },
  liability_adjust: { label: '負債校正', color: 'bg-slate-100 text-slate-700 border-slate-300' },
  receivable_adjust: { label: '債權校正', color: 'bg-slate-100 text-slate-700 border-slate-300' },
}

export const ACCOUNT_TYPE_ORDER: string[] = [
  'cash',
  'bank',
  'credit_card',
  'ewallet',
  'investment',
  'advance_receivable',
  'other',
]

export const ACCOUNT_TYPE_LABELS: Record<string, string> = {
  cash: '現金',
  bank: '銀行',
  credit_card: '信用卡',
  ewallet: '行動支付',
  investment: '投資帳戶',
  advance_receivable: '代墊債權',
  other: '其他',
}
