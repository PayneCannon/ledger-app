import { useEffect, useMemo, useState } from 'react'
import {
  CheckCircle2,
  CreditCard,
  Edit3,
  Plus,
  RotateCcw,
  Search,
  Trash2,
} from 'lucide-react'
import { api, fmtMoney, TX_TYPE_LABELS } from '../api'
import { AccountCascader } from '../components/AccountCascader'
import { CategoryCascader } from '../components/CategoryCascader'
import type { Account, Category, DrilldownFilter, Transaction, TransactionsResponse } from '../types'

interface TransactionsPageProps {
  accounts: Account[]
  categories: Category[]
  initialFilter: DrilldownFilter | null
  onClearInitialFilter: () => void
  onOpenNew: () => void
  onEditTx: (tx: Transaction) => void
  refreshKey: number
  onDataChanged: () => void
}

export function TransactionsPage({
  accounts,
  categories,
  initialFilter,
  onClearInitialFilter,
  onOpenNew,
  onEditTx,
  refreshKey,
  onDataChanged,
}: TransactionsPageProps) {
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [accountId, setAccountId] = useState<string>('')
  const [categoryId, setCategoryId] = useState<string>('')
  const [parentCategory, setParentCategory] = useState<string>('')
  const [txType, setTxType] = useState<string>('all')
  const [reconciled, setReconciled] = useState<string>('all')
  const [excludeAdvances, setExcludeAdvances] = useState<boolean>(false)
  const [keyword, setKeyword] = useState<string>('')
  const [page, setPage] = useState<number>(1)

  // Credit card reconciliation helper
  const [reconcileMode, setReconcileMode] = useState(false)
  const [statementAmount, setStatementAmount] = useState<string>('')
  const [selectedIds, setSelectedIds] = useState<number[]>([])

  const [resp, setResp] = useState<TransactionsResponse | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (initialFilter) {
      setStartDate(initialFilter.start_date ?? '')
      setEndDate(initialFilter.end_date ?? '')
      setParentCategory(initialFilter.parent_category ?? '')
      setCategoryId(initialFilter.category_id ? String(initialFilter.category_id) : '')
      setTxType(initialFilter.tx_type ?? 'all')
      setExcludeAdvances(Boolean(initialFilter.exclude_advances))
      setPage(1)
      onClearInitialFilter()
    }
  }, [initialFilter, onClearInitialFilter])

  const selectedAccount = useMemo(
    () => accounts.find((a) => String(a.id) === accountId),
    [accounts, accountId],
  )

  useEffect(() => {
    let active = true
    setLoading(true)
    api
      .getTransactions({
        start_date: startDate || undefined,
        end_date: endDate || undefined,
        account_id: accountId || undefined,
        category_id: categoryId || undefined,
        parent_category: parentCategory || undefined,
        tx_type: txType !== 'all' ? txType : undefined,
        reconciled: reconciled !== 'all' ? reconciled : undefined,
        exclude_advances: excludeAdvances,
        keyword: keyword.trim() || undefined,
        page,
        page_size: reconcileMode ? 200 : 50,
      })
      .then((res) => {
        if (active) {
          setResp(res)
          setSelectedIds([])
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [
    startDate,
    endDate,
    accountId,
    categoryId,
    parentCategory,
    txType,
    reconciled,
    excludeAdvances,
    keyword,
    page,
    reconcileMode,
    refreshKey,
  ])

  const resetFilters = () => {
    setStartDate('')
    setEndDate('')
    setAccountId('')
    setCategoryId('')
    setParentCategory('')
    setTxType('all')
    setReconciled('all')
    setExcludeAdvances(false)
    setKeyword('')
    setPage(1)
  }

  const toggleReconcileSingle = async (tx: Transaction) => {
    const nextFlag = !tx.is_reconciled
    // Optimistically update in place so checkmark & summary react instantly with zero scroll jump
    setResp((prev) => {
      if (!prev) return prev
      const deltaCount = nextFlag ? 1 : -1
      const expDelta = tx.tx_type === 'expense' ? (nextFlag ? tx.amount : -tx.amount) : 0
      return {
        ...prev,
        items: prev.items.map((item) =>
          item.id === tx.id ? { ...item, is_reconciled: nextFlag } : item,
        ),
        summary: {
          ...prev.summary,
          reconciled_count: Math.max(0, prev.summary.reconciled_count + deltaCount),
          reconciled_expense_sum: Math.round((prev.summary.reconciled_expense_sum + expDelta) * 100) / 100,
          unreconciled_expense_sum: Math.round((prev.summary.unreconciled_expense_sum - expDelta) * 100) / 100,
        },
      }
    })
    try {
      await api.updateTransaction(tx.id, { is_reconciled: nextFlag })
      onDataChanged()
    } catch (err) {
      alert(err instanceof Error ? err.message : '更新核對狀態失敗')
      onDataChanged()
    }
  }

  const handleBatchReconcile = async (flag: boolean) => {
    if (selectedIds.length === 0) return
    const idSet = new Set(selectedIds)
    setResp((prev) => {
      if (!prev) return prev
      let deltaCount = 0
      let expDelta = 0
      const nextItems = prev.items.map((item) => {
        if (!idSet.has(item.id) || item.is_reconciled === flag) return item
        deltaCount += flag ? 1 : -1
        if (item.tx_type === 'expense') expDelta += flag ? item.amount : -item.amount
        return { ...item, is_reconciled: flag }
      })
      return {
        ...prev,
        items: nextItems,
        summary: {
          ...prev.summary,
          reconciled_count: Math.max(0, prev.summary.reconciled_count + deltaCount),
          reconciled_expense_sum: Math.round((prev.summary.reconciled_expense_sum + expDelta) * 100) / 100,
          unreconciled_expense_sum: Math.round((prev.summary.unreconciled_expense_sum - expDelta) * 100) / 100,
        },
      }
    })
    try {
      await api.batchReconcile(selectedIds, flag)
      setSelectedIds([])
      onDataChanged()
    } catch (err) {
      alert(err instanceof Error ? err.message : '批次核對失敗')
      onDataChanged()
    }
  }

  const handleDelete = async (tx: Transaction) => {
    const extraHint =
      tx.tx_type === 'advance_settle'
        ? '\n\n若此筆為代墊核銷入帳，刪除後對應的代墊項目將自動還原為「未收回」狀態。'
        : tx.tx_type === 'advance_out' || tx.tx_type === 'advance_reimburse'
          ? '\n\n若此筆代墊尚未核銷，將同步刪除「代墊款追蹤看板」中的對應項目。'
          : ''
    if (
      !confirm(
        `確定刪除這筆紀錄？（${tx.occurred_at.slice(0, 10)} ${fmtMoney(tx.amount, tx.currency)}）${extraHint}`,
      )
    ) {
      return
    }
    try {
      await api.deleteTransaction(tx.id)
      onDataChanged()
    } catch (err) {
      alert(err instanceof Error ? err.message : '刪除失敗')
    }
  }

  const creditCards = useMemo(() => {
    const activeCards = accounts.filter((a) => a.account_type === 'credit_card' && a.is_active)
    return activeCards.length > 0 ? activeCards : accounts.filter((a) => a.account_type === 'credit_card')
  }, [accounts])

  const stmtNum = parseFloat(statementAmount)
  const reconciledSum = resp?.summary.reconciled_expense_sum ?? 0
  const stmtDiff = Number.isNaN(stmtNum) ? null : Math.round((reconciledSum - stmtNum) * 100) / 100

  return (
    <div className="space-y-4">
      {/* Header & Credit Card Reconcile Toggle */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">明細管理與對帳中心</h2>
          <p className="text-xs text-slate-500">
            支援 10 年全歷史關鍵字檢索、行內編輯、與信用卡對帳核銷模式
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => {
              const next = !reconcileMode
              setReconcileMode(next)
              if (next && !accountId && creditCards[0]) {
                setAccountId(String(creditCards[0].id))
              }
            }}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2 text-xs font-semibold transition ${
              reconcileMode
                ? 'border-indigo-600 bg-indigo-50 text-indigo-700'
                : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
            }`}
          >
            <CreditCard className="h-4 w-4" />
            {reconcileMode ? '離開信用卡對帳模式' : '信用卡對帳模式'}
          </button>
          <button
            onClick={onOpenNew}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
          >
            <Plus className="h-4 w-4" />
            新增交易／拆帳
          </button>
        </div>
      </div>

      {/* Credit Card Reconciliation Bar */}
      {reconcileMode && (
        <div className="rounded-2xl border border-indigo-200 bg-indigo-50/70 p-4">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-3">
              <div className="text-xs font-semibold text-indigo-900">選擇對帳卡片：</div>
              <div className="flex flex-wrap gap-1.5">
                {creditCards.map((cc) => (
                  <button
                    key={cc.id}
                    onClick={() => {
                      setAccountId(String(cc.id))
                      setPage(1)
                    }}
                    className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
                      accountId === String(cc.id)
                        ? 'bg-indigo-600 text-white'
                        : 'bg-white text-slate-700 hover:bg-indigo-100'
                    }`}
                  >
                    {cc.name}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-4 text-xs">
              <div>
                <span className="text-slate-600">銀行本期帳單金額：</span>
                <input
                  type="number"
                  value={statementAmount}
                  onChange={(e) => setStatementAmount(e.target.value)}
                  placeholder="輸入帳單總額"
                  className="ml-1 w-32 rounded-lg border border-indigo-300 bg-white px-2.5 py-1 text-sm font-semibold tabular-nums"
                />
              </div>
              <div className="rounded-lg bg-white px-3 py-1.5 shadow-xs">
                <span className="text-slate-500">已核對總額：</span>
                <span className="font-bold text-indigo-700 tabular-nums">{fmtMoney(reconciledSum)}</span>
              </div>
              {stmtDiff !== null && (
                <div
                  className={`rounded-lg px-3 py-1.5 font-bold tabular-nums ${
                    Math.abs(stmtDiff) < 0.01
                      ? 'bg-emerald-100 text-emerald-800'
                      : 'bg-rose-100 text-rose-700'
                  }`}
                >
                  {Math.abs(stmtDiff) < 0.01 ? '帳單完全吻合 ✓' : `差額：${stmtDiff > 0 ? '+' : ''}${fmtMoney(stmtDiff)}`}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Filters */}
      <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <div className="relative lg:col-span-2">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              value={keyword}
              onChange={(e) => {
                setKeyword(e.target.value)
                setPage(1)
              }}
              placeholder="搜尋備註、商家、分類、發票號碼..."
              className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-xs focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <input
            type="date"
            value={startDate}
            onChange={(e) => {
              setStartDate(e.target.value)
              setPage(1)
            }}
            className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
          />
          <input
            type="date"
            value={endDate}
            onChange={(e) => {
              setEndDate(e.target.value)
              setPage(1)
            }}
            className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
          />

          <AccountCascader
            accounts={accounts}
            value={accountId ? Number(accountId) : 0}
            onChange={(id) => {
              setAccountId(id ? String(id) : '')
              setPage(1)
            }}
            emptyLabel="全部帳戶"
            placeholder="全部帳戶"
            excludeTypes={[]}
            size="sm"
          />

          <select
            value={txType}
            onChange={(e) => {
              setTxType(e.target.value)
              setPage(1)
            }}
            className="rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
          >
            <option value="all">全部類型</option>
            <option value="expense">支出</option>
            <option value="income">收入</option>
            <option value="transfer">轉帳</option>
            <option value="advance_out">代墊借出</option>
            <option value="advance_reimburse">代墊報銷</option>
            <option value="advance_settle">代墊收回</option>
            <option value="balance_adjust">餘額校正</option>
            <option value="liability_adjust">負債校正</option>
          </select>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-xs">
          <div className="flex flex-wrap items-center gap-3">
            <CategoryCascader
              categories={categories}
              txType="all"
              value={categoryId ? Number(categoryId) : 0}
              parentValue={parentCategory}
              allowParentSelect={true}
              emptyLabel="全部分類"
              placeholder="全部分類"
              onChange={(cid, pName) => {
                setCategoryId(cid ? String(cid) : '')
                setParentCategory(pName ?? '')
                setPage(1)
              }}
              size="sm"
              className="min-w-[220px]"
            />

            <select
              value={reconciled}
              onChange={(e) => {
                setReconciled(e.target.value)
                setPage(1)
              }}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
            >
              <option value="all">對帳狀態：全部</option>
              <option value="false">未核對</option>
              <option value="true">已核對</option>
            </select>

            <label className="inline-flex cursor-pointer items-center gap-1.5 text-slate-600">
              <input
                type="checkbox"
                checked={excludeAdvances}
                onChange={(e) => {
                  setExcludeAdvances(e.target.checked)
                  setPage(1)
                }}
                className="rounded accent-indigo-600"
              />
              排除「代墊費用」分類
            </label>

            {parentCategory && (
              <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2.5 py-1 font-medium text-indigo-700">
                主分類：{parentCategory}
                <button onClick={() => setParentCategory('')} className="ml-1 hover:text-indigo-900">
                  ×
                </button>
              </span>
            )}
          </div>

          <button
            onClick={resetFilters}
            className="inline-flex items-center gap-1 text-slate-500 hover:text-slate-800"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            重設篩選
          </button>
        </div>
      </div>

      {/* Summary & Batch Action Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-100 px-4 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-4 text-slate-700 tabular-nums">
          <span>
            篩選結果：<b>{resp?.summary.total_count ?? 0}</b> 筆
          </span>
          <span>
            支出合計：<b className="text-rose-600">{fmtMoney(resp?.summary.expense_sum, selectedAccount?.currency ?? 'TWD')}</b>
          </span>
          <span>
            收入合計：<b className="text-emerald-600">{fmtMoney(resp?.summary.income_sum, selectedAccount?.currency ?? 'TWD')}</b>
          </span>
          <span>
            已核對：<b>{resp?.summary.reconciled_count ?? 0}</b> 筆
          </span>
        </div>

        {selectedIds.length > 0 && (
          <div className="flex items-center gap-2">
            <span className="font-medium text-indigo-700">已選 {selectedIds.length} 筆</span>
            <button
              onClick={() => handleBatchReconcile(true)}
              className="rounded-lg bg-emerald-600 px-2.5 py-1 font-medium text-white hover:bg-emerald-700"
            >
              標記已核對
            </button>
            <button
              onClick={() => handleBatchReconcile(false)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50"
            >
              取消核對
            </button>
          </div>
        )}
      </div>

      {/* Table */}
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
              <tr>
                <th className="w-10 px-3 py-3 text-center">
                  <input
                    type="checkbox"
                    checked={
                      (resp?.items.length ?? 0) > 0 &&
                      selectedIds.length === (resp?.items.length ?? 0)
                    }
                    onChange={(e) => {
                      if (e.target.checked && resp) {
                        setSelectedIds(resp.items.map((i) => i.id))
                      } else {
                        setSelectedIds([])
                      }
                    }}
                    className="rounded accent-indigo-600"
                  />
                </th>
                <th className="px-3 py-3 font-medium">日期</th>
                <th className="px-3 py-3 font-medium">類型</th>
                <th className="px-3 py-3 font-medium">分類 / 轉帳動向</th>
                <th className="px-3 py-3 font-medium">帳戶</th>
                <th className="px-3 py-3 font-medium">備註 / 商家</th>
                <th className="px-3 py-3 text-right font-medium">金額</th>
                <th className="px-3 py-3 text-center font-medium">核對</th>
                <th className="px-3 py-3 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className={`divide-y divide-slate-100 transition-opacity ${loading && resp ? 'opacity-80' : ''}`}>
              {loading && !resp && (
                <tr>
                  <td colSpan={9} className="py-10 text-center text-sm text-slate-400">
                    載入中...
                  </td>
                </tr>
              )}
              {(!loading || resp) && (resp?.items ?? []).length === 0 && (
                <tr>
                  <td colSpan={9} className="py-10 text-center text-sm text-slate-400">
                    找不到符合條件的交易紀錄
                  </td>
                </tr>
              )}
              {(resp?.items ?? []).map((tx) => {
                  const badge = TX_TYPE_LABELS[tx.tx_type] ?? {
                    label: tx.tx_type,
                    color: 'bg-slate-100 text-slate-700 border-slate-200',
                  }
                  const checked = selectedIds.includes(tx.id)
                  return (
                    <tr
                      key={tx.id}
                      className={`hover:bg-slate-50 ${tx.is_reconciled ? 'bg-emerald-50/20' : ''}`}
                    >
                      <td className="px-3 py-2.5 text-center">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) => {
                            if (e.target.checked) setSelectedIds([...selectedIds, tx.id])
                            else setSelectedIds(selectedIds.filter((x) => x !== tx.id))
                          }}
                          className="rounded accent-indigo-600"
                        />
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-xs text-slate-600 tabular-nums">
                        <div>{tx.occurred_at.slice(0, 10)}</div>
                        <div className="text-[11px] text-slate-400">{tx.occurred_at.slice(11, 16)}</div>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5">
                        <span
                          className={`inline-block rounded-full border px-2 py-0.5 text-[11px] font-medium ${badge.color}`}
                        >
                          {badge.label}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-xs">
                        {tx.category_name ? (
                          <div>
                            <span className="font-medium text-slate-800">{tx.parent_category}</span>
                            <span className="text-slate-400"> / {tx.category_name}</span>
                            {tx.is_advance_category && (
                              <span className="ml-1.5 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] text-amber-800">
                                代墊
                              </span>
                            )}
                          </div>
                        ) : tx.to_account_name ? (
                          <div className="text-slate-700">
                            {tx.account_name} → <span className="font-medium">{tx.to_account_name}</span>
                            {tx.is_cross_currency && (
                              <span className="ml-1.5 rounded bg-sky-100 px-1.5 py-0.5 text-[10px] text-sky-700">
                                跨幣別
                              </span>
                            )}
                          </div>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-xs text-slate-700">
                        {tx.account_name || '—'}
                      </td>
                      <td className="max-w-xs px-3 py-2.5 text-xs text-slate-600">
                        <div className="truncate" title={tx.note ?? ''}>
                          {tx.note || '—'}
                        </div>
                        {tx.merchant && <div className="text-[11px] text-slate-400">{tx.merchant}</div>}
                      </td>
                      <td
                        className={`whitespace-nowrap px-3 py-2.5 text-right text-sm font-semibold tabular-nums ${
                          tx.tx_type === 'income' || tx.tx_type === 'advance_settle'
                            ? 'text-emerald-600'
                            : tx.tx_type === 'expense'
                              ? 'text-rose-600'
                              : 'text-slate-800'
                        }`}
                      >
                        {fmtMoney(tx.amount, tx.currency)}
                        {tx.is_cross_currency && tx.to_amount != null && tx.to_currency && (
                          <div className="text-[11px] font-normal text-sky-600">
                            → {fmtMoney(tx.to_amount, tx.to_currency)}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-center">
                        <button
                          onClick={() => toggleReconcileSingle(tx)}
                          title={tx.is_reconciled ? '點擊取消核對' : '點擊標記已核對'}
                          className={`rounded-full p-1 transition ${
                            tx.is_reconciled
                              ? 'text-emerald-600 hover:bg-emerald-50'
                              : 'text-slate-300 hover:bg-slate-100 hover:text-slate-500'
                          }`}
                        >
                          <CheckCircle2 className="h-4 w-4" />
                        </button>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right">
                        <button
                          onClick={() => onEditTx(tx)}
                          className="mr-1 rounded-md p-1 text-slate-400 hover:bg-indigo-50 hover:text-indigo-600"
                          title="編輯"
                        >
                          <Edit3 className="h-4 w-4" />
                        </button>
                        <button
                          onClick={() => handleDelete(tx)}
                          className="rounded-md p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                          title="刪除"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </td>
                    </tr>
                  )
                })}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {resp && resp.pagination.total_pages > 1 && (
          <div className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-xs text-slate-600">
            <span>
              第 {resp.pagination.page} / {resp.pagination.total_pages} 頁（共 {resp.pagination.total} 筆）
            </span>
            <div className="flex gap-1.5">
              <button
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="rounded-lg border border-slate-300 px-3 py-1 disabled:opacity-40"
              >
                上一頁
              </button>
              <button
                disabled={page >= resp.pagination.total_pages}
                onClick={() => setPage((p) => p + 1)}
                className="rounded-lg border border-slate-300 px-3 py-1 disabled:opacity-40"
              >
                下一頁
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
