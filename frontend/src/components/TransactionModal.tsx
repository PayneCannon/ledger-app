import { useEffect, useMemo, useState } from 'react'
import { Plus, Trash2, X } from 'lucide-react'
import { api, fmtMoney } from '../api'
import { AccountCascader } from './AccountCascader'
import { CategoryCascader } from './CategoryCascader'
import type { Account, Category, Transaction } from '../types'

interface SplitRow {
  counterparty_group: string
  counterparty_name: string
  amount: string
  note: string
}

interface TransactionModalProps {
  open: boolean
  onClose: () => void
  onSaved: () => void
  accounts: Account[]
  categories: Category[]
  editingTx?: Transaction | null
  existingGroups?: string[]
}

function toLocalDatetimeInput(iso?: string): string {
  const d = iso ? new Date(iso) : new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export function TransactionModal({
  open,
  onClose,
  onSaved,
  accounts,
  categories,
  editingTx,
  existingGroups = ['專案', '公司', '朋友', '代買', '個人'],
}: TransactionModalProps) {
  const [txType, setTxType] = useState<string>('expense')
  const [occurredAt, setOccurredAt] = useState<string>(toLocalDatetimeInput())
  const [accountId, setAccountId] = useState<number>(accounts[0]?.id ?? 0)
  const [toAccountId, setToAccountId] = useState<number>(0)
  const [categoryId, setCategoryId] = useState<number>(0)
  const [amount, setAmount] = useState<string>('')
  const [toAmount, setToAmount] = useState<string>('')
  const [fxRate, setFxRate] = useState<string>('')
  const [merchant, setMerchant] = useState<string>('')
  const [invoiceNo, setInvoiceNo] = useState<string>('')
  const [note, setNote] = useState<string>('')
  const [isReconciled, setIsReconciled] = useState<boolean>(false)

  // Advance split mode (only on create expense)
  const [enableSplit, setEnableSplit] = useState<boolean>(false)
  const [splits, setSplits] = useState<SplitRow[]>([
    { counterparty_group: '學校', counterparty_name: '學校', amount: '', note: '' },
  ])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const filteredCategories = useMemo(
    () =>
      categories.filter(
        (c) =>
          c.tx_type === (txType === 'income' ? 'income' : 'expense') &&
          c.is_active !== false,
      ),
    [categories, txType],
  )

  const activeNormalAccounts = useMemo(
    () => accounts.filter((a) => a.is_active && a.account_type !== 'advance_receivable'),
    [accounts],
  )

  const selectedAcc = useMemo(() => accounts.find((a) => a.id === accountId), [accounts, accountId])
  const selectedToAcc = useMemo(() => accounts.find((a) => a.id === toAccountId), [accounts, toAccountId])
  const isCrossCurrency = Boolean(
    txType === 'transfer' && selectedAcc && selectedToAcc && selectedAcc.currency !== selectedToAcc.currency,
  )

  useEffect(() => {
    if (!open) return
    setError(null)
    if (editingTx) {
      setTxType(editingTx.tx_type)
      setOccurredAt(toLocalDatetimeInput(editingTx.occurred_at))
      setAccountId(editingTx.account_id ?? activeNormalAccounts[0]?.id ?? accounts[0]?.id ?? 0)
      setToAccountId(editingTx.to_account_id ?? 0)
      setCategoryId(editingTx.category_id ?? 0)
      setAmount(String(editingTx.amount))
      setToAmount(editingTx.to_amount != null ? String(editingTx.to_amount) : '')
      setFxRate(editingTx.fx_rate != null ? String(editingTx.fx_rate) : '')
      setMerchant(editingTx.merchant ?? '')
      setInvoiceNo(editingTx.invoice_no ?? '')
      setNote(editingTx.note ?? '')
      setIsReconciled(editingTx.is_reconciled)
      setEnableSplit(false)
    } else {
      const pool = activeNormalAccounts.length > 0 ? activeNormalAccounts : accounts
      const cashAcc = pool.find((a) => a.name === '現金') ?? pool.find((a) => a.account_type === 'cash') ?? pool[0]
      const bankAcc = pool.find((a) => a.account_type === 'bank') ?? pool[1] ?? pool[0]
      setTxType('expense')
      setOccurredAt(toLocalDatetimeInput())
      setAccountId(cashAcc?.id ?? 0)
      setToAccountId(bankAcc?.id ?? 0)
      const activeExpenseCats = categories.filter((c) => c.tx_type === 'expense' && c.is_active !== false)
      const expPool = activeExpenseCats.length > 0 ? activeExpenseCats : categories.filter((c) => c.tx_type === 'expense')
      const defaultCat = expPool.find((c) => c.name === '早午晚餐') ?? expPool[0]
      setCategoryId(defaultCat?.id ?? 0)
      setAmount('')
      setToAmount('')
      setFxRate('')
      setMerchant('')
      setInvoiceNo('')
      setNote('')
      setIsReconciled(false)
      setEnableSplit(false)
      setSplits([{ counterparty_group: '學校', counterparty_name: '學校', amount: '', note: '' }])
    }
  }, [open, editingTx, accounts, activeNormalAccounts, categories])

  useEffect(() => {
    if (!open || editingTx) return
    if (txType === 'expense' || txType === 'income') {
      const match = filteredCategories.find((c) => c.id === categoryId)
      if (!match && filteredCategories[0]) {
        setCategoryId(filteredCategories[0].id)
      }
    }
  }, [txType, filteredCategories, categoryId, open, editingTx])

  const totalNum = parseFloat(amount) || 0
  const splitSum = splits.reduce((acc, s) => acc + (parseFloat(s.amount) || 0), 0)
  const personalSelfAmount = Math.round((totalNum - splitSum) * 100) / 100

  const isWealthLinked = Boolean(
    editingTx &&
      (editingTx.source === 'portfolio_trade' ||
        editingTx.source === 'term_deposit' ||
        editingTx.source === 'loan_payment'),
  )

  if (!open) return null

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    if (isWealthLinked && editingTx) {
      setSaving(true)
      try {
        await api.updateTransaction(editingTx.id, { note: note.trim() || null })
        onSaved()
        onClose()
      } catch (err) {
        setError(err instanceof Error ? err.message : '儲存失敗')
      } finally {
        setSaving(false)
      }
      return
    }
    if (!accountId) {
      setError('請選擇帳戶')
      return
    }
    if (Number.isNaN(parseFloat(amount))) {
      setError('請輸入有效金額')
      return
    }
    if (txType === 'transfer' && (!toAccountId || toAccountId === accountId)) {
      setError('轉帳請選擇不同的轉入帳戶')
      return
    }

    const isMoveType =
      txType === 'transfer' ||
      txType === 'advance_out' ||
      txType === 'advance_reimburse' ||
      txType === 'advance_settle'
    const payload: Record<string, unknown> = {
      occurred_at: `${occurredAt}:00`,
      tx_type: txType,
      account_id: accountId,
      to_account_id: isMoveType ? (toAccountId || null) : null,
      category_id: txType === 'expense' || txType === 'income' ? (categoryId || null) : null,
      amount: parseFloat(amount),
      currency: selectedAcc?.currency ?? 'TWD',
      to_amount: isMoveType
        ? isCrossCurrency && toAmount
          ? parseFloat(toAmount)
          : !isCrossCurrency
            ? parseFloat(amount)
            : null
        : null,
      to_currency: isMoveType ? selectedToAcc?.currency ?? null : null,
      fx_rate: isCrossCurrency && fxRate ? parseFloat(fxRate) : null,
      merchant: merchant.trim() || null,
      invoice_no: invoiceNo.trim() || null,
      note: note.trim() || null,
      is_reconciled: isReconciled,
    }

    if (!editingTx && txType === 'expense' && enableSplit) {
      const validSplits = splits
        .filter((s) => (parseFloat(s.amount) || 0) > 0)
        .map((s) => ({
          counterparty_group: s.counterparty_group.trim() || '其他',
          counterparty_name: s.counterparty_name.trim() || s.counterparty_group.trim() || '其他',
          amount: parseFloat(s.amount),
          note: s.note.trim() || null,
        }))
      if (validSplits.length === 0) {
        setError('請至少輸入一筆大於 0 的代墊拆帳金額')
        return
      }
      if (personalSelfAmount < -0.01) {
        setError('代墊總額不可大於消費總額')
        return
      }
      payload.advance_splits = validSplits
    }

    setSaving(true)
    try {
      if (editingTx) {
        await api.updateTransaction(editingTx.id, payload)
      } else {
        await api.createTransaction(payload)
      }
      onSaved()
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : '儲存失敗')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
      <div className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <h3 className="text-lg font-semibold text-slate-900">
            {editingTx ? `編輯交易 #${editingTx.id}` : '新增記帳紀錄'}
          </h3>
          <button onClick={onClose} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600">
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-6">
          {isWealthLinked && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-800">
              此筆交易關聯至投資理財／定存／貸款紀錄，於此處僅可修改「備註」；若需變更金額、日期或帳戶，請至「投資理財」頁調整。
            </div>
          )}
          {error && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
              {error}
            </div>
          )}

          {/* Type tabs */}
          <div className="grid grid-cols-4 gap-2 rounded-xl bg-slate-100 p-1">
            {[
              { id: 'expense', label: '支出' },
              { id: 'income', label: '收入' },
              { id: 'transfer', label: '轉帳' },
              { id: 'balance_adjust', label: '餘額校正' },
            ].map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setTxType(t.id)}
                className={`rounded-lg py-2 text-sm font-medium transition ${
                  txType === t.id
                    ? 'bg-white text-indigo-700 shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">日期時間</label>
              <input
                type="datetime-local"
                value={occurredAt}
                onChange={(e) => setOccurredAt(e.target.value)}
                required
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">
                金額 ({selectedAcc?.currency ?? 'TWD'})
                {txType === 'expense' && <span className="ml-1 text-slate-400">(退款可填負數)</span>}
              </label>
              <input
                type="number"
                step="any"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                placeholder="例如 150"
                required
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold tabular-nums focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">
                {txType === 'transfer' ? '轉出帳戶' : txType === 'income' ? '入帳帳戶' : '付款帳戶'}
              </label>
              <AccountCascader
                accounts={accounts}
                value={accountId}
                onChange={setAccountId}
                placeholder="請選擇帳戶"
              />
            </div>

            {txType === 'transfer' ? (
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">轉入帳戶</label>
                <AccountCascader
                  accounts={accounts}
                  value={toAccountId}
                  onChange={setToAccountId}
                  emptyLabel="請選擇轉入帳戶"
                  placeholder="請選擇轉入帳戶"
                />
              </div>
            ) : (txType === 'expense' || txType === 'income') ? (
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">分類</label>
                <CategoryCascader
                  categories={categories}
                  txType={txType === 'income' ? 'income' : 'expense'}
                  value={categoryId}
                  onChange={(id) => setCategoryId(id)}
                  emptyLabel="未分類"
                  placeholder="請選擇分類"
                />
              </div>
            ) : (
              <div className="flex items-end text-xs text-slate-500">
                餘額校正可填正數或負數，不計入日常消費圖表。
              </div>
            )}
          </div>

          {/* Dual-currency transfer fields */}
          {isCrossCurrency && (
            <div className="grid grid-cols-2 gap-4 rounded-xl border border-sky-200 bg-sky-50/70 p-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-sky-900">
                  實際轉入金額 ({selectedToAcc?.currency})
                </label>
                <input
                  type="number"
                  step="any"
                  value={toAmount}
                  onChange={(e) => {
                    setToAmount(e.target.value)
                    const outVal = parseFloat(amount)
                    const inVal = parseFloat(e.target.value)
                    if (outVal > 0 && inVal > 0) {
                      setFxRate((outVal / inVal).toFixed(4))
                    }
                  }}
                  placeholder={`輸入入帳 ${selectedToAcc?.currency} 金額`}
                  className="w-full rounded-lg border border-sky-300 bg-white px-3 py-2 text-sm tabular-nums"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-sky-900">成交匯率 (自動換算)</label>
                <input
                  type="number"
                  step="any"
                  value={fxRate}
                  onChange={(e) => setFxRate(e.target.value)}
                  placeholder="例如 32.15"
                  className="w-full rounded-lg border border-sky-300 bg-white px-3 py-2 text-sm tabular-nums"
                />
              </div>
            </div>
          )}

          {/* Advance Split toggle on new expense */}
          {!editingTx && txType === 'expense' && (
            <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-4">
              <label className="flex cursor-pointer items-center justify-between">
                <div>
                  <div className="text-sm font-semibold text-amber-900">啟用「代墊款拆帳」</div>
                  <div className="text-xs text-amber-700">
                    將一筆付款拆成「個人真實支出」＋「代墊應收（進代墊看板追蹤，不污染消費圖表）」
                  </div>
                </div>
                <input
                  type="checkbox"
                  checked={enableSplit}
                  onChange={(e) => setEnableSplit(e.target.checked)}
                  className="h-4 w-4 rounded accent-amber-600"
                />
              </label>

              {enableSplit && (
                <div className="mt-3 space-y-2 border-t border-amber-200 pt-3">
                  {splits.map((sp, idx) => (
                    <div key={idx} className="grid grid-cols-12 gap-2">
                      <input
                        list="advance-group-options"
                        value={sp.counterparty_group}
                        onChange={(e) => {
                          const next = [...splits]
                          next[idx] = {
                            ...next[idx],
                            counterparty_group: e.target.value,
                            counterparty_name: next[idx].counterparty_name || e.target.value,
                          }
                          setSplits(next)
                        }}
                        placeholder="群組(如學校)"
                        className="col-span-3 rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs"
                      />
                      <input
                        value={sp.counterparty_name}
                        onChange={(e) => {
                          const next = [...splits]
                          next[idx] = { ...next[idx], counterparty_name: e.target.value }
                          setSplits(next)
                        }}
                        placeholder="對象(如小明)"
                        className="col-span-3 rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs"
                      />
                      <input
                        type="number"
                        step="any"
                        value={sp.amount}
                        onChange={(e) => {
                          const next = [...splits]
                          next[idx] = { ...next[idx], amount: e.target.value }
                          setSplits(next)
                        }}
                        placeholder="代墊金額"
                        className="col-span-3 rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs tabular-nums"
                      />
                      <input
                        value={sp.note}
                        onChange={(e) => {
                          const next = [...splits]
                          next[idx] = { ...next[idx], note: e.target.value }
                          setSplits(next)
                        }}
                        placeholder="品項備註"
                        className="col-span-2 rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs"
                      />
                      <button
                        type="button"
                        onClick={() => setSplits(splits.filter((_, i) => i !== idx))}
                        disabled={splits.length <= 1}
                        className="col-span-1 flex items-center justify-center rounded-lg text-amber-700 hover:bg-amber-100 disabled:opacity-30"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  ))}
                  <datalist id="advance-group-options">
                    {existingGroups.map((g) => (
                      <option key={g} value={g} />
                    ))}
                  </datalist>

                  <div className="flex items-center justify-between pt-1">
                    <button
                      type="button"
                      onClick={() =>
                        setSplits([
                          ...splits,
                          { counterparty_group: '個人', counterparty_name: '', amount: '', note: '' },
                        ])
                      }
                      className="inline-flex items-center gap-1 rounded-lg bg-amber-100 px-2.5 py-1 text-xs font-medium text-amber-900 hover:bg-amber-200"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      新增代墊對象
                    </button>
                    <div className="text-xs font-medium text-amber-900 tabular-nums">
                      個人自付：
                      <span className={personalSelfAmount < 0 ? 'text-rose-600' : 'text-emerald-700'}>
                        {fmtMoney(personalSelfAmount, selectedAcc?.currency ?? 'TWD')}
                      </span>
                      {' / '}代墊合計：{fmtMoney(splitSum, selectedAcc?.currency ?? 'TWD')}
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">商家（選填）</label>
              <input
                value={merchant}
                onChange={(e) => setMerchant(e.target.value)}
                placeholder="例如 全聯、7-11"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">發票號碼（選填）</label>
              <input
                value={invoiceNo}
                onChange={(e) => setInvoiceNo(e.target.value)}
                placeholder="例如 AB12345678"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600">備註</label>
            <input
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="輸入說明、品項明細或對象備註"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={isReconciled}
              onChange={(e) => setIsReconciled(e.target.checked)}
              className="h-4 w-4 rounded accent-indigo-600"
            />
            已核對帳單
          </label>

          <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-indigo-600 px-5 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {saving ? '儲存中...' : editingTx ? '儲存變更' : '新增紀錄'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
