import { useEffect, useMemo, useState } from 'react'
import { CheckCircle2, Clock, Plus, Search, Trash2, Users, X } from 'lucide-react'
import { api, fmtMoney } from '../api'
import { AccountCascader } from '../components/AccountCascader'
import type { Account, AdvanceItem, AdvancesResponse } from '../types'

interface AdvancesPageProps {
  accounts: Account[]
  refreshKey: number
  onDataChanged: () => void
}

export function AdvancesPage({ accounts, refreshKey, onDataChanged }: AdvancesPageProps) {
  const [statusFilter, setStatusFilter] = useState('open_or_partial')
  const [groupFilter, setGroupFilter] = useState('all')
  const [keyword, setKeyword] = useState('')
  const [data, setData] = useState<AdvancesResponse | null>(null)
  const [loading, setLoading] = useState(true)

  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [depositAccountId, setDepositAccountId] = useState<number>(0)
  const [settledDate, setSettledDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [settleNote, setSettleNote] = useState('')
  const [settling, setSettling] = useState(false)
  const [toast, setToast] = useState<string | null>(null)

  // Add manual advance modal
  const [addOpen, setAddOpen] = useState(false)
  const [newDate, setNewDate] = useState(() => new Date().toISOString().slice(0, 16))
  const [newGroup, setNewGroup] = useState('學校')
  const [newPerson, setNewPerson] = useState('學校')
  const [newAmount, setNewAmount] = useState('')
  const [newPaidAcc, setNewPaidAcc] = useState<number>(0)
  const [newNote, setNewNote] = useState('')

  useEffect(() => {
    if (!depositAccountId && accounts.length > 0) {
      const activePool = accounts.filter((a) => a.is_active && a.account_type !== 'advance_receivable')
      const pool = activePool.length > 0 ? activePool : accounts
      const bank = pool.find((a) => a.name === '玉山銀行') ?? pool.find((a) => a.account_type === 'bank') ?? pool[0]
      setDepositAccountId(bank.id)
      const cash = pool.find((a) => a.name === '現金') ?? pool.find((a) => a.account_type === 'cash') ?? pool[0]
      setNewPaidAcc(cash.id)
    }
  }, [accounts, depositAccountId])

  useEffect(() => {
    let active = true
    setLoading(true)
    api
      .getAdvances({
        status: statusFilter,
        group: groupFilter !== 'all' ? groupFilter : undefined,
        keyword: keyword.trim() || undefined,
      })
      .then((res) => {
        if (active) {
          setData(res)
          setSelectedIds([])
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [statusFilter, groupFilter, keyword, refreshKey])

  const openSelectableItems = useMemo(
    () => (data?.items ?? []).filter((it) => it.status !== 'settled' && it.remaining_amount > 0.01),
    [data],
  )

  const selectedTotal = useMemo(() => {
    const map = new Map((data?.items ?? []).map((i) => [i.id, i.remaining_amount]))
    return selectedIds.reduce((sum, id) => sum + (map.get(id) ?? 0), 0)
  }, [selectedIds, data])

  const showToast = (msg: string) => {
    setToast(msg)
    setTimeout(() => setToast(null), 5000)
  }

  const handleBatchSettle = async () => {
    if (selectedIds.length === 0 || !depositAccountId) return
    setSettling(true)
    try {
      const res = await api.batchSettleAdvances({
        advance_item_ids: selectedIds,
        deposit_account_id: depositAccountId,
        settled_at: settledDate,
        note: settleNote.trim() || undefined,
      })
      showToast(
        `核銷完成！已合併 ${res.settled_count} 筆共 ${fmtMoney(res.total_settled_amount)} 入帳至「${res.deposit_account_name}」`,
      )
      setSelectedIds([])
      setSettleNote('')
      onDataChanged()
    } catch (err) {
      alert(err instanceof Error ? err.message : '核銷失敗')
    } finally {
      setSettling(false)
    }
  }

  const handleCreateAdvance = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newAmount || parseFloat(newAmount) <= 0) return
    try {
      await api.createAdvance({
        occurred_at: `${newDate}:00`,
        counterparty_group: newGroup.trim() || '其他',
        counterparty_name: newPerson.trim() || newGroup.trim() || '其他',
        amount: parseFloat(newAmount),
        paid_from_account_id: newPaidAcc || null,
        note: newNote.trim() || undefined,
      })
      setAddOpen(false)
      setNewAmount('')
      setNewNote('')
      onDataChanged()
      showToast('已新增代墊款項並同步扣減付款帳戶餘額')
    } catch (err) {
      alert(err instanceof Error ? err.message : '新增失敗')
    }
  }

  const handleDelete = async (it: AdvanceItem) => {
    if (it.settled_amount > 0.01 || it.status !== 'open') {
      alert(
        '此代墊款已有核銷紀錄，請先至「明細與對帳中心」刪除對應的「代墊收回」交易還原為未收回後，再刪除此代墊項目。',
      )
      return
    }
    const msg = it.source_tx_id
      ? `確定刪除這筆代墊紀錄？（${it.counterparty_group} ${fmtMoney(it.amount)}）\n\n將同步刪除「明細與對帳中心」對應的代墊交易並回補付款帳戶餘額。`
      : `確定刪除這筆代墊紀錄？（${it.counterparty_group} ${fmtMoney(it.amount)}）`
    if (!confirm(msg)) return
    try {
      const res = await api.deleteAdvance(it.id, true)
      onDataChanged()
      showToast(
        res.deleted_source_tx_id
          ? '已刪除代墊款項，並同步刪除對帳明細及回補帳戶餘額'
          : '已刪除代墊款項',
      )
    } catch (err) {
      alert(err instanceof Error ? err.message : '刪除失敗')
    }
  }

  return (
    <div className="space-y-6">
      {toast && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
          <CheckCircle2 className="h-4 w-4" />
          {toast}
        </div>
      )}

      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">代墊款追蹤與批次核銷看板</h2>
          <p className="text-xs text-slate-500">
            支援勾選多筆學校／單位／個人代墊款，一鍵合併核銷入帳至指定銀行或現金帳戶
          </p>
        </div>
        <button
          onClick={() => setAddOpen(true)}
          className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
        >
          <Plus className="h-4 w-4" />
          新增代墊款
        </button>
      </div>

      {/* Group Summary Cards */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <button
          onClick={() => setGroupFilter('all')}
          className={`rounded-2xl border p-4 text-left transition ${
            groupFilter === 'all'
              ? 'border-indigo-500 bg-indigo-50/70 ring-1 ring-indigo-500'
              : 'border-slate-200 bg-white hover:border-slate-300'
          }`}
        >
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>全部未收回代墊</span>
            <Users className="h-4 w-4 text-indigo-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
            {fmtMoney(data?.summary.total_unsettled_amount)}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            共 {data?.summary.total_open_count ?? 0} 筆未結清
          </div>
        </button>

        {(data?.summary.by_group ?? []).slice(0, 4).map((g) => (
          <button
            key={g.group}
            onClick={() => setGroupFilter(groupFilter === g.group ? 'all' : g.group)}
            className={`rounded-2xl border p-4 text-left transition ${
              groupFilter === g.group
                ? 'border-amber-500 bg-amber-50/70 ring-1 ring-amber-500'
                : 'border-slate-200 bg-white hover:border-slate-300'
            }`}
          >
            <div className="flex items-center justify-between text-xs font-medium text-slate-600">
              <span className="truncate font-semibold">{g.group}</span>
              <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] text-amber-800">
                {g.open_count} 筆
              </span>
            </div>
            <div className="mt-2 text-xl font-bold text-amber-900 tabular-nums">
              {fmtMoney(g.remaining_total)}
            </div>
            <div className="mt-1 flex items-center gap-1 text-[11px] text-slate-500">
              <Clock className="h-3 w-3" />
              最久已代墊 {g.max_days} 天
            </div>
          </button>
        ))}
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
        <div className="flex flex-wrap items-center gap-2">
          {[
            { id: 'open_or_partial', label: '未收回 / 部分收回' },
            { id: 'settled', label: '已結清歷史' },
            { id: 'all', label: '全部紀錄' },
          ].map((st) => (
            <button
              key={st.id}
              onClick={() => setStatusFilter(st.id)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                statusFilter === st.id
                  ? 'bg-indigo-600 text-white'
                  : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
              }`}
            >
              {st.label}
            </button>
          ))}

          <select
            value={groupFilter}
            onChange={(e) => setGroupFilter(e.target.value)}
            className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
          >
            <option value="all">全部群組</option>
            {(data?.summary.all_groups ?? []).map((g) => (
              <option key={g} value={g}>
                {g}
              </option>
            ))}
          </select>
        </div>

        <div className="relative w-64">
          <Search className="pointer-events-none absolute left-3 top-2 h-4 w-4 text-slate-400" />
          <input
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="搜尋對象或品項備註..."
            className="w-full rounded-lg border border-slate-300 py-1.5 pl-9 pr-3 text-xs"
          />
        </div>
      </div>

      {/* Batch Settlement Action Bar */}
      {selectedIds.length > 0 && (
        <div className="rounded-2xl border border-teal-300 bg-teal-50 p-4 shadow-sm">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <div className="text-xs font-medium text-teal-800">批次合併核銷入帳</div>
              <div className="mt-0.5 text-lg font-bold text-teal-950 tabular-nums">
                已勾選 {selectedIds.length} 筆，合計 {fmtMoney(selectedTotal)}
              </div>
            </div>

            <div className="flex flex-wrap items-end gap-3 text-xs">
              <div>
                <label className="mb-1 block text-teal-800">入帳帳戶</label>
                <AccountCascader
                  accounts={accounts}
                  value={depositAccountId}
                  onChange={setDepositAccountId}
                  size="sm"
                  className="min-w-[210px]"
                />
              </div>
              <div>
                <label className="mb-1 block text-teal-800">入帳日期</label>
                <input
                  type="date"
                  value={settledDate}
                  onChange={(e) => setSettledDate(e.target.value)}
                  className="rounded-lg border border-teal-300 bg-white px-2.5 py-2 text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-teal-800">核銷備註（選填）</label>
                <input
                  value={settleNote}
                  onChange={(e) => setSettleNote(e.target.value)}
                  placeholder="例如 學校撥款入帳"
                  className="w-40 rounded-lg border border-teal-300 bg-white px-2.5 py-2 text-xs"
                />
              </div>
              <button
                onClick={handleBatchSettle}
                disabled={settling}
                className="rounded-xl bg-teal-600 px-5 py-2 text-xs font-semibold text-white hover:bg-teal-700 disabled:opacity-50"
              >
                {settling ? '核銷中...' : '一鍵合併核銷入帳'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Advances Table */}
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
              <tr>
                <th className="w-10 px-3 py-3 text-center">
                  <input
                    type="checkbox"
                    checked={
                      openSelectableItems.length > 0 &&
                      selectedIds.length === openSelectableItems.length
                    }
                    onChange={(e) => {
                      if (e.target.checked) setSelectedIds(openSelectableItems.map((i) => i.id))
                      else setSelectedIds([])
                    }}
                    className="rounded accent-teal-600"
                  />
                </th>
                <th className="px-3 py-3 font-medium">代墊日期</th>
                <th className="px-3 py-3 font-medium">對象群組 / 人員</th>
                <th className="px-3 py-3 font-medium">付款帳戶</th>
                <th className="px-3 py-3 font-medium">品項與備註</th>
                <th className="px-3 py-3 text-right font-medium">原代墊金額</th>
                <th className="px-3 py-3 text-right font-medium">待收回餘額</th>
                <th className="px-3 py-3 text-center font-medium">狀態</th>
                <th className="px-3 py-3 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading && (
                <tr>
                  <td colSpan={9} className="py-10 text-center text-sm text-slate-400">
                    載入中...
                  </td>
                </tr>
              )}
              {!loading && (data?.items ?? []).length === 0 && (
                <tr>
                  <td colSpan={9} className="py-10 text-center text-sm text-slate-400">
                    目前沒有符合條件的代墊項目
                  </td>
                </tr>
              )}
              {!loading &&
                (data?.items ?? []).map((it) => {
                  const canSelect = it.status !== 'settled' && it.remaining_amount > 0.01
                  const checked = selectedIds.includes(it.id)
                  return (
                    <tr key={it.id} className="hover:bg-slate-50">
                      <td className="px-3 py-2.5 text-center">
                        {canSelect && (
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={(e) => {
                              if (e.target.checked) setSelectedIds([...selectedIds, it.id])
                              else setSelectedIds(selectedIds.filter((x) => x !== it.id))
                            }}
                            className="rounded accent-teal-600"
                          />
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-xs text-slate-600 tabular-nums">
                        <div>{it.occurred_at.slice(0, 10)}</div>
                        {canSelect && (
                          <div className="text-[11px] text-amber-600">已 {it.days_open} 天</div>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-xs">
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 font-semibold text-slate-800">
                          {it.counterparty_group}
                        </span>
                        {it.counterparty_name !== it.counterparty_group && (
                          <span className="ml-1.5 text-slate-600">{it.counterparty_name}</span>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-xs text-slate-600">
                        {it.source_account_name || '—'}
                      </td>
                      <td className="max-w-xs truncate px-3 py-2.5 text-xs text-slate-600" title={it.note}>
                        {it.note || '—'}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right text-xs text-slate-500 tabular-nums">
                        {fmtMoney(it.amount)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right text-sm font-bold text-amber-700 tabular-nums">
                        {fmtMoney(it.remaining_amount)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-center">
                        {it.status === 'settled' ? (
                          <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700">
                            已結清
                          </span>
                        ) : it.status === 'partial' ? (
                          <span className="rounded-full bg-sky-50 px-2.5 py-0.5 text-[11px] font-medium text-sky-700">
                            部分收回
                          </span>
                        ) : (
                          <span className="rounded-full bg-amber-50 px-2.5 py-0.5 text-[11px] font-medium text-amber-800">
                            未收回
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right">
                        <button
                          onClick={() => handleDelete(it)}
                          className="rounded-md p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                          title={
                            it.settled_amount > 0.01 || it.status !== 'open'
                              ? '已有核銷紀錄，請先至對帳中心刪除對應的代墊收回交易'
                              : it.source_tx_id
                                ? '刪除代墊與關聯對帳明細'
                                : '刪除'
                          }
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
      </div>

      {/* Add Advance Modal */}
      {addOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">新增代墊款項</h3>
              <button onClick={() => setAddOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleCreateAdvance} className="mt-4 space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600">日期時間</label>
                  <input
                    type="datetime-local"
                    value={newDate}
                    onChange={(e) => setNewDate(e.target.value)}
                    required
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600">金額 (TWD)</label>
                  <input
                    type="number"
                    step="any"
                    required
                    value={newAmount}
                    onChange={(e) => setNewAmount(e.target.value)}
                    placeholder="例如 420"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold tabular-nums"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600">對象群組</label>
                  <input
                    list="adv-groups"
                    value={newGroup}
                    onChange={(e) => {
                      setNewGroup(e.target.value)
                      setNewPerson(e.target.value)
                    }}
                    placeholder="例如 學校、專案"
                    required
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                  <datalist id="adv-groups">
                    {(data?.summary.all_groups ?? ['專案', '公司', '朋友', '代買', '個人']).map((g) => (
                      <option key={g} value={g} />
                    ))}
                  </datalist>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600">具體對象</label>
                  <input
                    value={newPerson}
                    onChange={(e) => setNewPerson(e.target.value)}
                    placeholder="例如 學校、小明"
                    required
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">代墊付款帳戶</label>
                <AccountCascader
                  accounts={accounts}
                  value={newPaidAcc}
                  onChange={setNewPaidAcc}
                  emptyLabel="（僅記錄待收，不扣帳戶餘額）"
                  placeholder="（僅記錄待收，不扣帳戶餘額）"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">備註品項</label>
                <input
                  value={newNote}
                  onChange={(e) => setNewNote(e.target.value)}
                  placeholder="例如 實驗材料、文具採購"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setAddOpen(false)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium text-slate-700"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  新增代墊
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
