import { useMemo, useState } from 'react'
import {
  AlertTriangle,
  ArrowDownToLine,
  Edit3,
  Link2,
  Plus,
  RefreshCw,
  Settings2,
  Trash2,
  X,
} from 'lucide-react'
import { api, fmtMoney } from '../../api'
import { AccountCascader } from '../AccountCascader'
import type {
  Account,
  DepositSummary,
  TermDepositItem,
  WealthCurrencyConfig,
} from '../../types'

interface DepositsTabProps {
  deposits: TermDepositItem[]
  summary: DepositSummary | null
  accounts: Account[]
  currencies: WealthCurrencyConfig[]
  symbolMap: Record<string, string>
  fxRates: Record<string, number>
  onSaved: (msg: string) => void
}

const DEFAULT_BANKS = ['台灣銀行', '玉山銀行', '郵局', '中國銀行']

const CURRENCY_QUICK_PRESETS: WealthCurrencyConfig[] = [
  { code: 'EUR', label: '歐元', symbol: '€', default_fx_rate: 34.5, is_active: true },
  { code: 'AUD', label: '澳幣', symbol: 'A$', default_fx_rate: 21.0, is_active: true },
  { code: 'GBP', label: '英鎊', symbol: '£', default_fx_rate: 41.0, is_active: true },
  { code: 'HKD', label: '港幣', symbol: 'HK$', default_fx_rate: 4.1, is_active: true },
  { code: 'SGD', label: '新幣', symbol: 'S$', default_fx_rate: 24.0, is_active: true },
]

export function DepositsTab({
  deposits,
  summary,
  accounts,
  currencies,
  symbolMap,
  fxRates,
  onSaved,
}: DepositsTabProps) {
  const [statusFilter, setStatusFilter] = useState<'active' | 'redeemed' | 'all'>('active')
  const [currencyFilter, setCurrencyFilter] = useState<string>('all')
  const [bankFilter, setBankFilter] = useState<string>('all')

  // Manage Currencies Modal
  const [currModalOpen, setCurrModalOpen] = useState(false)
  const [draftCurrs, setDraftCurrs] = useState<WealthCurrencyConfig[]>([])
  const [newCurrCode, setNewCurrCode] = useState('')
  const [newCurrLabel, setNewCurrLabel] = useState('')
  const [newCurrSym, setNewCurrSym] = useState('')
  const [newCurrRate, setNewCurrRate] = useState('30')
  const [savingCurrs, setSavingCurrs] = useState(false)

  // Create / Edit modal
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<TermDepositItem | null>(null)
  const [bankName, setBankName] = useState('台灣銀行')
  const [depName, setDepName] = useState('')
  const [currency, setCurrency] = useState('TWD')
  const [principal, setPrincipal] = useState('')
  const [costFxRate, setCostFxRate] = useState('1')
  const [costTwd, setCostTwd] = useState('')
  const [annualRate, setAnnualRate] = useState('1.7')
  const [startDate, setStartDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [maturityDate, setMaturityDate] = useState('')
  const [termMonths, setTermMonths] = useState('12')
  const [autoRenew, setAutoRenew] = useState(true)
  const [linkedAccId, setLinkedAccId] = useState<number>(0)
  const [syncCashTx, setSyncCashTx] = useState(true)
  const [depNote, setDepNote] = useState('')

  // Redeem modal
  const [redeemTarget, setRedeemTarget] = useState<TermDepositItem | null>(null)
  const [redeemDate, setRedeemDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [redeemFx, setRedeemFx] = useState('1')
  const [redeemTwd, setRedeemTwd] = useState('')
  const [redeemInterest, setRedeemInterest] = useState('0')
  const [redeemAccId, setRedeemAccId] = useState<number>(0)
  const [redeemSyncCash, setRedeemSyncCash] = useState(true)
  const [redeemNote, setRedeemNote] = useState('')

  // Renew modal
  const [renewTarget, setRenewTarget] = useState<TermDepositItem | null>(null)
  const [renewDate, setRenewDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [renewMaturity, setRenewMaturity] = useState('')
  const [renewMonths, setRenewMonths] = useState('12')
  const [renewRate, setRenewRate] = useState('1.7')
  const [renewPrincipal, setRenewPrincipal] = useState('')
  const [renewInterest, setRenewInterest] = useState('0')
  const [renewAccId, setRenewAccId] = useState<number>(0)
  const [renewSyncCash, setRenewSyncCash] = useState(true)
  const [renewAutoRenew, setRenewAutoRenew] = useState(true)
  const [renewNote, setRenewNote] = useState('')

  const usedCurrencyCodes = useMemo(
    () => new Set(deposits.map((d) => d.currency.toUpperCase())),
    [deposits],
  )

  const visibleCurrencies = useMemo(() => {
    return currencies.filter((c) => c.is_active || usedCurrencyCodes.has(c.code))
  }, [currencies, usedCurrencyCodes])

  const defaultBankId = useMemo(() => {
    const active = accounts.filter((a) => a.is_active && a.account_type === 'bank')
    return (
      active.find((a) => a.name === '玉山銀行')?.id ??
      active.find((a) => a.name === '台灣銀行')?.id ??
      active[0]?.id ??
      0
    )
  }, [accounts])

  const banks = useMemo(() => {
    const set = new Set<string>(deposits.map((d) => d.bank_name))
    return [...set].sort((a, b) => a.localeCompare(b, 'zh-Hant'))
  }, [deposits])

  const filtered = useMemo(() => {
    return deposits.filter((d) => {
      if (statusFilter !== 'all' && d.status !== statusFilter) return false
      if (currencyFilter !== 'all' && d.currency !== currencyFilter) return false
      if (bankFilter !== 'all' && d.bank_name !== bankFilter) return false
      return true
    })
  }, [deposits, statusFilter, currencyFilter, bankFilter])

  const isFiltered = currencyFilter !== 'all' || bankFilter !== 'all' || statusFilter !== 'active'

  const filteredStats = useMemo(() => {
    let totalValTwd = 0
    let twdVal = 0
    let fxValTwd = 0
    let totalCostTwd = 0
    let totalFxPnlTwd = 0
    let estAnnualIntTwd = 0
    let earnedIntTwd = 0
    let activeCnt = 0
    let redeemedCnt = 0
    let maturingSoonCnt = 0
    let weightedRateNum = 0
    let singleCurrencyPrincipal = 0

    for (const d of filtered) {
      totalValTwd += d.current_value_twd
      totalCostTwd += d.cost_twd
      if (d.currency !== 'TWD') {
        totalFxPnlTwd += d.fx_pnl_twd
      }
      if (d.currency === 'TWD') twdVal += d.current_value_twd
      else fxValTwd += d.current_value_twd

      if (d.status === 'active') {
        activeCnt += 1
        estAnnualIntTwd += d.est_annual_interest_twd
        weightedRateNum += d.current_value_twd * d.annual_rate
        if (d.is_maturing_soon) maturingSoonCnt += 1
      } else {
        redeemedCnt += 1
        earnedIntTwd += d.interest_earned * (d.redeem_fx_rate || d.current_fx_rate)
      }

      if (currencyFilter !== 'all') {
        singleCurrencyPrincipal += d.principal
      }
    }

    const activeValForRate = filtered
      .filter((d) => d.status === 'active')
      .reduce((s, d) => s + d.current_value_twd, 0)
    const weightedAvgRate = activeValForRate > 0 ? weightedRateNum / activeValForRate : 0

    const parts: string[] = []
    if (currencyFilter !== 'all') {
      const c = currencies.find((x) => x.code === currencyFilter)
      parts.push(c ? `${c.code} ${c.label}` : currencyFilter)
    }
    if (bankFilter !== 'all') parts.push(bankFilter)
    if (statusFilter === 'redeemed') parts.push('已解約/續存')
    else if (statusFilter === 'all') parts.push('全部狀態')

    return {
      filterLabel: parts.join(' · '),
      count: filtered.length,
      activeCnt,
      redeemedCnt,
      maturingSoonCnt,
      totalValTwd,
      twdVal,
      fxValTwd,
      totalCostTwd,
      totalFxPnlTwd,
      estAnnualIntTwd,
      earnedIntTwd,
      weightedAvgRate,
      singleCurrencyPrincipal,
    }
  }, [filtered, currencyFilter, bankFilter, statusFilter, currencies])

  const addMonthsToDate = (isoDate: string, months: number) => {
    if (!isoDate || !months) return ''
    const [y, m, d] = isoDate.split('-').map(Number)
    const dt = new Date(y, m - 1 + months, d)
    const yy = dt.getFullYear()
    const mm = String(dt.getMonth() + 1).padStart(2, '0')
    const dd = String(dt.getDate()).padStart(2, '0')
    return `${yy}-${mm}-${dd}`
  }

  const openManageCurrencies = () => {
    setDraftCurrs(currencies.map((c) => ({ ...c })))
    setNewCurrCode('')
    setNewCurrLabel('')
    setNewCurrSym('')
    setNewCurrRate('30')
    setCurrModalOpen(true)
  }

  const handleAddPresetCurrency = (preset: WealthCurrencyConfig) => {
    if (draftCurrs.some((c) => c.code === preset.code)) return
    setDraftCurrs([...draftCurrs, { ...preset }])
  }

  const handleAddCustomCurrency = () => {
    const code = newCurrCode.trim().toUpperCase()
    const label = newCurrLabel.trim() || code
    if (!code || draftCurrs.some((c) => c.code === code)) return
    setDraftCurrs([
      ...draftCurrs,
      {
        code,
        label,
        symbol: newCurrSym.trim() || `${code} `,
        default_fx_rate: Math.max(0.0001, parseFloat(newCurrRate) || 1),
        is_active: true,
      },
    ])
    setNewCurrCode('')
    setNewCurrLabel('')
    setNewCurrSym('')
    setNewCurrRate('30')
  }

  const handleSaveCurrencies = async () => {
    setSavingCurrs(true)
    try {
      await api.saveWealthCurrencies(draftCurrs as unknown as Record<string, unknown>[])
      setCurrModalOpen(false)
      if (currencyFilter !== 'all' && !draftCurrs.some((c) => c.code === currencyFilter)) {
        setCurrencyFilter('all')
      }
      onSaved('已更新外幣幣別設定（匯率試算面板與所有選單已同步更新）')
    } catch (err) {
      alert(err instanceof Error ? err.message : '儲存幣別失敗')
    } finally {
      setSavingCurrs(false)
    }
  }

  const openCreateModal = () => {
    const today = new Date().toISOString().slice(0, 10)
    const initialCurr = currencyFilter !== 'all' ? currencyFilter : 'TWD'
    const initFx = initialCurr === 'TWD' ? 1 : fxRates[initialCurr] ?? 32
    setEditing(null)
    setBankName('台灣銀行')
    setDepName(initialCurr === 'TWD' ? '台幣一年期定存' : `${initialCurr} 定存`)
    setCurrency(initialCurr)
    setPrincipal('')
    setCostFxRate(String(initFx))
    setCostTwd('')
    setAnnualRate(initialCurr === 'TWD' ? '1.7' : '4.0')
    setStartDate(today)
    setTermMonths('12')
    setMaturityDate(addMonthsToDate(today, 12))
    setAutoRenew(true)
    setLinkedAccId(defaultBankId)
    setSyncCashTx(true)
    setDepNote('')
    setModalOpen(true)
  }

  const openEditModal = (d: TermDepositItem) => {
    setEditing(d)
    setBankName(d.bank_name)
    setDepName(d.name)
    setCurrency(d.currency)
    setPrincipal(String(d.principal))
    setCostFxRate(String(d.cost_fx_rate))
    setCostTwd(String(d.cost_twd))
    setAnnualRate(String(d.annual_rate))
    setStartDate(d.start_date)
    setTermMonths(d.term_months ? String(d.term_months) : '')
    setMaturityDate(d.maturity_date ?? '')
    setAutoRenew(d.auto_renew)
    setLinkedAccId(d.linked_account_id ?? defaultBankId)
    setSyncCashTx(false)
    setDepNote(d.note)
    setModalOpen(true)
  }

  const handleSaveDeposit = async (e: React.FormEvent) => {
    e.preventDefault()
    const pVal = parseFloat(principal)
    if (!pVal || pVal <= 0) return
    const fxVal = currency === 'TWD' ? 1 : parseFloat(costFxRate) || fxRates[currency] || 1
    const twdVal = costTwd ? parseFloat(costTwd) : Math.round(pVal * fxVal * 100) / 100

    try {
      if (editing) {
        await api.updateDeposit(editing.id, {
          bank_name: bankName.trim(),
          name: depName.trim(),
          currency,
          principal: pVal,
          cost_fx_rate: fxVal,
          cost_twd: twdVal,
          annual_rate: parseFloat(annualRate) || 0,
          start_date: startDate,
          maturity_date: maturityDate || null,
          term_months: termMonths ? parseInt(termMonths, 10) : null,
          auto_renew: autoRenew,
          linked_account_id: linkedAccId || null,
          note: depNote.trim() || null,
        })
        setModalOpen(false)
        onSaved(`已更新定存單「${bankName} ${depName}」`)
      } else {
        await api.createDeposit({
          bank_name: bankName.trim(),
          name: depName.trim(),
          currency,
          principal: pVal,
          cost_fx_rate: fxVal,
          cost_twd: twdVal,
          annual_rate: parseFloat(annualRate) || 0,
          start_date: startDate,
          maturity_date: maturityDate || null,
          term_months: termMonths ? parseInt(termMonths, 10) : null,
          auto_renew: autoRenew,
          linked_account_id: linkedAccId || null,
          sync_cash_tx: syncCashTx,
          note: depNote.trim() || null,
        })
        setModalOpen(false)
        onSaved(
          syncCashTx
            ? `已建立定存單「${bankName} ${depName}」並同步寫入銀行轉帳流水`
            : `已建立定存單「${bankName} ${depName}」`,
        )
      }
    } catch (err) {
      alert(err instanceof Error ? err.message : '儲存定存單失敗')
    }
  }

  const openRedeemModal = (d: TermDepositItem) => {
    const today = new Date().toISOString().slice(0, 10)
    const fx = d.currency === 'TWD' ? 1 : d.current_fx_rate
    setRedeemTarget(d)
    setRedeemDate(today)
    setRedeemFx(String(fx))
    setRedeemTwd(String(Math.round(d.principal * fx)))
    setRedeemInterest(String(Math.round(d.est_annual_interest)))
    setRedeemAccId(d.linked_account_id || defaultBankId)
    setRedeemSyncCash(true)
    setRedeemNote('')
  }

  const handleRedeem = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!redeemTarget) return
    try {
      await api.redeemDeposit(redeemTarget.id, {
        redeem_date: redeemDate,
        redeem_fx_rate:
          redeemTarget.currency === 'TWD'
            ? 1
            : parseFloat(redeemFx) || redeemTarget.current_fx_rate,
        redeem_twd: redeemTwd ? parseFloat(redeemTwd) : null,
        interest_earned: parseFloat(redeemInterest) || 0,
        deposit_account_id: redeemAccId || null,
        sync_cash_tx: redeemSyncCash,
        note: redeemNote.trim() || null,
      })
      const name = `${redeemTarget.bank_name} ${redeemTarget.name}`
      setRedeemTarget(null)
      onSaved(
        redeemSyncCash
          ? `已完成定存解約「${name}」，本金與利息已同步回存銀行帳戶`
          : `已標記定存「${name}」為解約贖回`,
      )
    } catch (err) {
      alert(err instanceof Error ? err.message : '定存解約失敗')
    }
  }

  const openRenewModal = (d: TermDepositItem) => {
    const start = d.maturity_date || new Date().toISOString().slice(0, 10)
    const m = d.term_months || 12
    setRenewTarget(d)
    setRenewDate(start)
    setRenewMonths(String(m))
    setRenewMaturity(addMonthsToDate(start, m))
    setRenewRate(String(d.annual_rate))
    setRenewPrincipal(String(d.principal))
    setRenewInterest(String(Math.round(d.est_annual_interest)))
    setRenewAccId(d.linked_account_id || defaultBankId)
    setRenewSyncCash(true)
    setRenewAutoRenew(d.auto_renew)
    setRenewNote('')
  }

  const handleRenew = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!renewTarget) return
    try {
      await api.renewDeposit(renewTarget.id, {
        renew_date: renewDate,
        new_maturity_date: renewMaturity || null,
        new_term_months: renewMonths ? parseInt(renewMonths, 10) : null,
        new_annual_rate: parseFloat(renewRate) || 0,
        new_principal: renewPrincipal ? parseFloat(renewPrincipal) : renewTarget.principal,
        interest_earned: parseFloat(renewInterest) || 0,
        interest_account_id: renewAccId || null,
        sync_cash_tx: renewSyncCash,
        auto_renew: renewAutoRenew,
        note: renewNote.trim() || null,
      })
      const name = `${renewTarget.bank_name} ${renewTarget.name}`
      setRenewTarget(null)
      onSaved(`已完成定存續存「${name}」（舊存單已歸檔並開立新一期存單）`)
    } catch (err) {
      alert(err instanceof Error ? err.message : '定存續存失敗')
    }
  }

  return (
    <div className="space-y-4 p-5">
      {/* Top Deposit KPI Strip (dynamically linked to currency/bank/status filters!) */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div
          className={`rounded-xl border p-3.5 transition ${
            isFiltered ? 'border-indigo-200 bg-indigo-50/40' : 'border-slate-200 bg-slate-50/70'
          }`}
        >
          <div className="flex items-center justify-between gap-1 text-[11px] font-medium text-slate-500">
            <span>
              {statusFilter === 'redeemed' ? '已解約定存總額' : '定存總額 (折合台幣)'}
            </span>
            {isFiltered && filteredStats.filterLabel && (
              <span className="truncate rounded-full bg-indigo-100 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700">
                {filteredStats.filterLabel}
              </span>
            )}
          </div>
          <div className="mt-1 text-xl font-bold text-slate-900 tabular-nums">
            {fmtMoney(filteredStats.totalValTwd)}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500 tabular-nums">
            {currencyFilter !== 'all' && currencyFilter !== 'TWD' ? (
              <>
                原幣合計 {fmtMoney(filteredStats.singleCurrencyPrincipal, currencyFilter, symbolMap)}
                {' · '}全計息 {fmtMoney(summary?.total_active_twd)}
              </>
            ) : isFiltered ? (
              <>
                佔全部計息定存{' '}
                {summary?.total_active_twd
                  ? `${((filteredStats.totalValTwd / summary.total_active_twd) * 100).toFixed(1)}%`
                  : '0%'}
                {' · '}全計息 {fmtMoney(summary?.total_active_twd)}
              </>
            ) : (
              <>
                台幣 {fmtMoney(filteredStats.twdVal)} · 外幣 {fmtMoney(filteredStats.fxValTwd)}
              </>
            )}
          </div>
        </div>

        <div
          className={`rounded-xl border p-3.5 transition ${
            isFiltered ? 'border-indigo-200 bg-indigo-50/40' : 'border-slate-200 bg-slate-50/70'
          }`}
        >
          <div className="text-[11px] font-medium text-slate-500">
            {statusFilter === 'redeemed' ? '篩選區間實領利息' : '預估年領利息 (依現行利率)'}
          </div>
          <div className="mt-1 text-xl font-bold text-emerald-700 tabular-nums">
            {fmtMoney(
              statusFilter === 'redeemed' ? filteredStats.earnedIntTwd : filteredStats.estAnnualIntTwd,
            )}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500 tabular-nums">
            {statusFilter === 'redeemed' ? (
              '依贖回匯率折合台幣'
            ) : (
              <>
                平均每月約 {fmtMoney(filteredStats.estAnnualIntTwd / 12)} · 均利率{' '}
                {filteredStats.weightedAvgRate.toFixed(2)}%
              </>
            )}
          </div>
        </div>

        <div
          className={`rounded-xl border p-3.5 transition ${
            isFiltered ? 'border-indigo-200 bg-indigo-50/40' : 'border-slate-200 bg-slate-50/70'
          }`}
        >
          <div className="text-[11px] font-medium text-slate-500">外幣存單匯差損益 (即時試算)</div>
          <div
            className={`mt-1 text-xl font-bold tabular-nums ${
              currencyFilter === 'TWD'
                ? 'text-slate-400'
                : filteredStats.totalFxPnlTwd >= 0
                  ? 'text-emerald-600'
                  : 'text-rose-600'
            }`}
          >
            {currencyFilter === 'TWD'
              ? '—'
              : `${filteredStats.totalFxPnlTwd >= 0 ? '+' : ''}${fmtMoney(filteredStats.totalFxPnlTwd)}`}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500 tabular-nums">
            篩選原始成本 {fmtMoney(filteredStats.totalCostTwd)}
          </div>
        </div>

        <div
          className={`rounded-xl border p-3.5 transition ${
            isFiltered ? 'border-indigo-200 bg-indigo-50/40' : 'border-slate-200 bg-slate-50/70'
          }`}
        >
          <div className="text-[11px] font-medium text-slate-500">存單數量與到期提醒</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-xl font-bold text-slate-900 tabular-nums">
              {filteredStats.count} 張
            </span>
            <span className="text-xs text-slate-400">
              {isFiltered
                ? `計息 ${filteredStats.activeCnt} / 結清 ${filteredStats.redeemedCnt}`
                : `計息中 / ${summary?.redeemed_count ?? 0} 已結清`}
            </span>
          </div>
          <div className="mt-0.5 text-[11px]">
            {filteredStats.maturingSoonCnt > 0 ? (
              <span className="inline-flex items-center gap-1 font-semibold text-amber-700">
                <AlertTriangle className="h-3 w-3" />
                {filteredStats.maturingSoonCnt} 張將於 30 天內到期
              </span>
            ) : (
              <span className="text-slate-400">此篩選下無 30 天內到期存單</span>
            )}
          </div>
        </div>
      </div>

      {/* Filter Row 1: Currency Pills + Manage Currencies + Add Certificate */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <button
            onClick={() => setCurrencyFilter('all')}
            className={`rounded-lg px-2.5 py-1 font-medium transition ${
              currencyFilter === 'all'
                ? 'bg-indigo-600 text-white'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            全部幣別
          </button>
          {visibleCurrencies.map((c) => {
            const cnt = deposits.filter(
              (d) =>
                d.currency === c.code && (statusFilter === 'all' || d.status === statusFilter),
            ).length
            return (
              <button
                key={c.code}
                onClick={() => setCurrencyFilter(c.code)}
                className={`rounded-lg px-2.5 py-1 font-medium transition ${
                  currencyFilter === c.code
                    ? 'bg-indigo-600 text-white'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                {c.code} {c.label}
                {cnt > 0 && <span className="ml-1 opacity-75">({cnt})</span>}
              </button>
            )
          })}
          <button
            onClick={openManageCurrencies}
            title="新增、修改或隱藏外幣幣別（同步連動上方匯率試算）"
            className="inline-flex items-center gap-1 rounded-lg border border-dashed border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-600 hover:border-indigo-400 hover:text-indigo-700"
          >
            <Settings2 className="h-3.5 w-3.5" />
            管理幣別
          </button>
        </div>

        <button
          onClick={openCreateModal}
          className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
        >
          <Plus className="h-3.5 w-3.5" />
          新增定存單
        </button>
      </div>

      {/* Filter Row 2: Status & Bank */}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <div className="inline-flex rounded-lg bg-slate-100 p-0.5">
          {[
            { id: 'active' as const, label: `計息中 (${summary?.active_count ?? 0})` },
            { id: 'redeemed' as const, label: `已解約/續存 (${summary?.redeemed_count ?? 0})` },
            { id: 'all' as const, label: `全部 (${deposits.length})` },
          ].map((s) => (
            <button
              key={s.id}
              onClick={() => setStatusFilter(s.id)}
              className={`rounded-md px-2.5 py-1 font-medium transition ${
                statusFilter === s.id ? 'bg-white text-indigo-700 shadow-xs' : 'text-slate-600'
              }`}
            >
              {s.label}
            </button>
          ))}
        </div>

        <select
          value={bankFilter}
          onChange={(e) => setBankFilter(e.target.value)}
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700"
        >
          <option value="all">全部銀行</option>
          {banks.map((b) => (
            <option key={b} value={b}>
              {b}
            </option>
          ))}
        </select>
      </div>

      {/* Certificates Table */}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-200 text-slate-500">
            <tr>
              <th className="py-2.5 pr-3 font-medium">銀行 / 存單名稱</th>
              <th className="py-2.5 pr-3 text-right font-medium">原幣本金</th>
              <th className="py-2.5 pr-3 text-right font-medium">利率</th>
              <th className="py-2.5 pr-3 font-medium">起存 / 到期日</th>
              <th className="py-2.5 pr-3 text-right font-medium">買入匯率 / 成本</th>
              <th className="py-2.5 pr-3 text-right font-medium">目前估值 (台幣)</th>
              <th className="py-2.5 pr-3 text-right font-medium">匯差損益</th>
              <th className="py-2.5 pr-3 text-right font-medium">年息 / 已領息</th>
              <th className="py-2.5 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {filtered.map((d) => (
              <tr
                key={d.id}
                className={`hover:bg-slate-50 ${d.status === 'redeemed' ? 'bg-slate-50/50 opacity-75' : ''}`}
              >
                <td className="py-2.5 pr-3">
                  <div className="flex items-center gap-1.5 font-bold text-slate-900">
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600">
                      {d.bank_name}
                    </span>
                    <span>{d.name}</span>
                    {d.auto_renew && d.status === 'active' && (
                      <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-700">
                        自動續存
                      </span>
                    )}
                    {d.open_tx_id && (
                      <span title="已與銀行流水雙向連動" className="text-emerald-600">
                        <Link2 className="h-3 w-3" />
                      </span>
                    )}
                  </div>
                  {d.note && <div className="mt-0.5 text-[11px] text-slate-400">{d.note}</div>}
                </td>
                <td className="py-2.5 pr-3 text-right font-semibold text-slate-900 tabular-nums">
                  {fmtMoney(d.principal, d.currency, symbolMap)}
                </td>
                <td className="py-2.5 pr-3 text-right font-semibold text-teal-700 tabular-nums">
                  {d.annual_rate.toFixed(2)}%
                </td>
                <td className="py-2.5 pr-3 tabular-nums">
                  <div className="text-slate-600">{d.start_date}</div>
                  {d.status === 'active' ? (
                    <div className="text-[11px]">
                      {d.maturity_date ? (
                        <span
                          className={
                            d.is_maturing_soon ? 'font-bold text-amber-700' : 'text-slate-400'
                          }
                        >
                          到期 {d.maturity_date}
                          {d.days_to_maturity !== null &&
                            (d.days_to_maturity >= 0
                              ? ` (${d.days_to_maturity}天)`
                              : ` (已過期${Math.abs(d.days_to_maturity)}天)`)}
                        </span>
                      ) : (
                        <span className="text-slate-400">未填到期日</span>
                      )}
                    </div>
                  ) : (
                    <div className="text-[11px] text-slate-400">已結清 {d.redeem_date || ''}</div>
                  )}
                </td>
                <td className="py-2.5 pr-3 text-right text-slate-500 tabular-nums">
                  <div>{fmtMoney(d.cost_twd)}</div>
                  {d.currency !== 'TWD' && (
                    <div className="text-[10px] text-slate-400">@ {d.cost_fx_rate.toFixed(4)}</div>
                  )}
                </td>
                <td className="py-2.5 pr-3 text-right font-bold text-slate-900 tabular-nums">
                  {fmtMoney(d.current_value_twd)}
                </td>
                <td
                  className={`py-2.5 pr-3 text-right font-semibold tabular-nums ${
                    d.fx_pnl_twd > 0
                      ? 'text-emerald-600'
                      : d.fx_pnl_twd < 0
                        ? 'text-rose-600'
                        : 'text-slate-400'
                  }`}
                >
                  {d.currency === 'TWD'
                    ? '—'
                    : `${d.fx_pnl_twd >= 0 ? '+' : ''}${fmtMoney(d.fx_pnl_twd)}`}
                </td>
                <td className="py-2.5 pr-3 text-right text-emerald-700 tabular-nums">
                  {d.status === 'active' ? (
                    <>
                      <div className="font-semibold">{fmtMoney(d.est_annual_interest_twd)}</div>
                      <div className="text-[10px] text-slate-400">預估年息</div>
                    </>
                  ) : (
                    <>
                      <div className="font-semibold">
                        {fmtMoney(d.interest_earned, d.currency, symbolMap)}
                      </div>
                      <div className="text-[10px] text-slate-400">實領利息</div>
                    </>
                  )}
                </td>
                <td className="whitespace-nowrap py-2.5 text-right">
                  {d.status === 'active' && (
                    <>
                      <button
                        onClick={() => openRenewModal(d)}
                        title="到期續存（領息並開新單）"
                        className="mr-1 inline-flex items-center gap-0.5 rounded-lg bg-teal-50 px-2 py-1 text-[11px] font-medium text-teal-700 hover:bg-teal-100"
                      >
                        <RefreshCw className="h-3 w-3" />
                        續存
                      </button>
                      <button
                        onClick={() => openRedeemModal(d)}
                        title="到期解約回存銀行"
                        className="mr-1 inline-flex items-center gap-0.5 rounded-lg bg-emerald-50 px-2 py-1 text-[11px] font-medium text-emerald-700 hover:bg-emerald-100"
                      >
                        <ArrowDownToLine className="h-3 w-3" />
                        解約
                      </button>
                    </>
                  )}
                  <button
                    onClick={() => openEditModal(d)}
                    title="編輯存單"
                    className="mr-1 rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                  >
                    <Edit3 className="h-3.5 w-3.5" />
                  </button>
                  <button
                    onClick={async () => {
                      const hasLink = Boolean(d.open_tx_id || d.redeem_tx_id || d.interest_tx_id)
                      const ok = confirm(
                        hasLink
                          ? `確定刪除定存單「${d.bank_name} ${d.name}」？（將同步刪除對應的銀行連動流水）`
                          : `確定刪除定存單「${d.bank_name} ${d.name}」？`,
                      )
                      if (!ok) return
                      await api.deleteDeposit(d.id, true)
                      onSaved(`已刪除定存單「${d.bank_name} ${d.name}」`)
                    }}
                    className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={9} className="py-10 text-center text-slate-400">
                  此篩選條件下尚無定存單。點擊右上角「新增定存單」逐筆建立台銀、玉山或外幣定存！
                </td>
              </tr>
            )}
          </tbody>
          {filtered.length > 0 && (
            <tfoot className="border-t-2 border-slate-200 bg-slate-50/90 font-semibold text-slate-800">
              <tr>
                <td className="py-2.5 pr-3">
                  篩選小計（共 {filteredStats.count} 張
                  {filteredStats.filterLabel ? ` · ${filteredStats.filterLabel}` : ''}）
                </td>
                <td className="py-2.5 pr-3 text-right tabular-nums">
                  {currencyFilter !== 'all'
                    ? fmtMoney(filteredStats.singleCurrencyPrincipal, currencyFilter, symbolMap)
                    : '—'}
                </td>
                <td className="py-2.5 pr-3 text-right text-teal-700 tabular-nums">
                  {filteredStats.activeCnt > 0 ? `${filteredStats.weightedAvgRate.toFixed(2)}%` : '—'}
                </td>
                <td className="py-2.5 pr-3 text-[11px] font-normal text-slate-400">加權平均利率</td>
                <td className="py-2.5 pr-3 text-right text-slate-600 tabular-nums">
                  {fmtMoney(filteredStats.totalCostTwd)}
                </td>
                <td className="py-2.5 pr-3 text-right font-bold text-indigo-900 tabular-nums">
                  {fmtMoney(filteredStats.totalValTwd)}
                </td>
                <td
                  className={`py-2.5 pr-3 text-right tabular-nums ${
                    currencyFilter === 'TWD'
                      ? 'text-slate-400'
                      : filteredStats.totalFxPnlTwd >= 0
                        ? 'text-emerald-600'
                        : 'text-rose-600'
                  }`}
                >
                  {currencyFilter === 'TWD'
                    ? '—'
                    : `${filteredStats.totalFxPnlTwd >= 0 ? '+' : ''}${fmtMoney(filteredStats.totalFxPnlTwd)}`}
                </td>
                <td className="py-2.5 pr-3 text-right text-emerald-700 tabular-nums">
                  {fmtMoney(
                    statusFilter === 'redeemed'
                      ? filteredStats.earnedIntTwd
                      : filteredStats.estAnnualIntTwd,
                  )}
                </td>
                <td className="py-2.5 text-right" />
              </tr>
            </tfoot>
          )}
        </table>
      </div>

      {/* Modal: Manage Custom Currencies */}
      {currModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="flex max-h-[88vh] w-full max-w-2xl flex-col rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-base font-semibold text-slate-900">管理定存與試算幣別</h3>
                <p className="text-xs text-slate-500">
                  新增或修改外幣後，上方「匯率試算面板」與所有幣別選單都會自動同步生效
                </p>
              </div>
              <button onClick={() => setCurrModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="mt-4 flex-1 space-y-4 overflow-y-auto pr-1 text-xs">
              {/* Quick Add Presets */}
              <div className="flex flex-wrap items-center gap-1.5 rounded-xl bg-sky-50/70 p-3">
                <span className="font-semibold text-sky-900">快速加入常見外幣：</span>
                {CURRENCY_QUICK_PRESETS.map((preset) => {
                  const exists = draftCurrs.some((c) => c.code === preset.code)
                  return (
                    <button
                      key={preset.code}
                      type="button"
                      disabled={exists}
                      onClick={() => handleAddPresetCurrency(preset)}
                      className="rounded-lg bg-white px-2.5 py-1 font-medium text-sky-800 ring-1 ring-sky-200 hover:bg-sky-100 disabled:opacity-40"
                    >
                      + {preset.code} {preset.label}
                    </button>
                  )
                })}
              </div>

              {/* Existing Currency Rows */}
              <div className="space-y-2">
                {draftCurrs.map((c, idx) => {
                  const isTwd = c.code === 'TWD'
                  const inUse = usedCurrencyCodes.has(c.code)
                  return (
                    <div
                      key={c.code}
                      className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-slate-50/50 p-2.5"
                    >
                      <input
                        type="checkbox"
                        checked={c.is_active}
                        disabled={isTwd}
                        title={isTwd ? '本位幣 TWD 固定啟用' : '啟用並顯示於按鈕列與匯率試算'}
                        onChange={(e) => {
                          const next = [...draftCurrs]
                          next[idx] = { ...c, is_active: e.target.checked }
                          setDraftCurrs(next)
                        }}
                        className="h-4 w-4 rounded accent-indigo-600"
                      />
                      <span className="w-12 rounded-lg bg-slate-900 px-2 py-1 text-center font-bold text-white">
                        {c.code}
                      </span>
                      <input
                        value={c.label}
                        onChange={(e) => {
                          const next = [...draftCurrs]
                          next[idx] = { ...c, label: e.target.value }
                          setDraftCurrs(next)
                        }}
                        className="w-24 rounded-lg border border-slate-300 bg-white px-2 py-1 font-semibold text-slate-800"
                        placeholder="中文名稱"
                      />
                      <label className="flex items-center gap-1 text-slate-500">
                        <span>符號</span>
                        <input
                          value={c.symbol}
                          onChange={(e) => {
                            const next = [...draftCurrs]
                            next[idx] = { ...c, symbol: e.target.value }
                            setDraftCurrs(next)
                          }}
                          className="w-14 rounded-lg border border-slate-200 bg-white px-2 py-1 text-center font-medium text-slate-800"
                        />
                      </label>
                      <label className="flex items-center gap-1 text-slate-500">
                        <span>預設匯率</span>
                        <input
                          type="number"
                          step="any"
                          disabled={isTwd}
                          value={c.default_fx_rate}
                          onChange={(e) => {
                            const next = [...draftCurrs]
                            next[idx] = {
                              ...c,
                              default_fx_rate: parseFloat(e.target.value) || 1,
                            }
                            setDraftCurrs(next)
                          }}
                          className="w-20 rounded-lg border border-slate-200 bg-white px-2 py-1 text-right font-semibold text-slate-800 tabular-nums disabled:bg-slate-100"
                        />
                      </label>
                      <button
                        type="button"
                        disabled={isTwd || inUse}
                        title={
                          isTwd
                            ? '台幣不可刪除'
                            : inUse
                              ? '尚有既有存單使用此幣別，無法刪除（可取消勾選隱藏）'
                              : '刪除此幣別'
                        }
                        onClick={() => setDraftCurrs(draftCurrs.filter((_, i) => i !== idx))}
                        className="ml-auto rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-30"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  )
                })}
              </div>

              {/* Add Custom Currency Row */}
              <div className="rounded-xl border border-dashed border-slate-300 p-3">
                <div className="mb-2 font-semibold text-slate-700">自訂新增外幣</div>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    value={newCurrCode}
                    onChange={(e) => setNewCurrCode(e.target.value.toUpperCase())}
                    placeholder="代碼 (如 EUR)"
                    maxLength={6}
                    className="w-24 rounded-lg border border-slate-300 px-2.5 py-1.5 uppercase"
                  />
                  <input
                    value={newCurrLabel}
                    onChange={(e) => setNewCurrLabel(e.target.value)}
                    placeholder="名稱 (如 歐元)"
                    className="w-28 rounded-lg border border-slate-300 px-2.5 py-1.5"
                  />
                  <input
                    value={newCurrSym}
                    onChange={(e) => setNewCurrSym(e.target.value)}
                    placeholder="符號 (如 €)"
                    className="w-20 rounded-lg border border-slate-300 px-2 py-1.5 text-center"
                  />
                  <input
                    type="number"
                    step="any"
                    value={newCurrRate}
                    onChange={(e) => setNewCurrRate(e.target.value)}
                    placeholder="對台幣匯率"
                    className="w-24 rounded-lg border border-slate-300 px-2 py-1.5 text-right tabular-nums"
                  />
                  <button
                    type="button"
                    onClick={handleAddCustomCurrency}
                    className="inline-flex items-center gap-1 rounded-lg bg-indigo-50 px-3 py-1.5 font-semibold text-indigo-700 hover:bg-indigo-100"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    加入
                  </button>
                </div>
              </div>
            </div>

            <div className="mt-4 flex justify-end gap-2 border-t border-slate-100 pt-3">
              <button
                type="button"
                onClick={() => setCurrModalOpen(false)}
                className="rounded-lg border border-slate-300 px-4 py-2 text-xs"
              >
                取消
              </button>
              <button
                type="button"
                disabled={savingCurrs}
                onClick={handleSaveCurrencies}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {savingCurrs ? '儲存中...' : '儲存幣別設定'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal: Create / Edit Term Deposit */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">
                {editing ? '編輯定存單' : '新增定存單（逐筆追蹤利率與到期日）'}
              </h3>
              <button onClick={() => setModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleSaveDeposit} className="mt-4 space-y-3.5 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">銀行 / 機構</label>
                  <input
                    required
                    list="deposit-bank-options"
                    value={bankName}
                    onChange={(e) => setBankName(e.target.value)}
                    placeholder="台灣銀行 / 玉山銀行"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                  <datalist id="deposit-bank-options">
                    {DEFAULT_BANKS.map((b) => (
                      <option key={b} value={b} />
                    ))}
                  </datalist>
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">存單名稱</label>
                  <input
                    required
                    value={depName}
                    onChange={(e) => setDepName(e.target.value)}
                    placeholder="例如 台銀一年定存 #1、美金優利定存"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                </div>
              </div>

              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">幣別</label>
                  <select
                    value={currency}
                    onChange={(e) => {
                      const c = e.target.value
                      setCurrency(c)
                      const rate = c === 'TWD' ? 1 : fxRates[c] ?? 30
                      setCostFxRate(String(rate))
                      if (principal) {
                        setCostTwd(String(Math.round(parseFloat(principal) * rate)))
                      }
                    }}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
                  >
                    {currencies.map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.code} {c.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">原幣本金</label>
                  <input
                    type="number"
                    step="any"
                    required
                    value={principal}
                    onChange={(e) => {
                      setPrincipal(e.target.value)
                      const p = parseFloat(e.target.value)
                      const fx = currency === 'TWD' ? 1 : parseFloat(costFxRate) || 1
                      if (!Number.isNaN(p)) setCostTwd(String(Math.round(p * fx)))
                    }}
                    placeholder="500000"
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-semibold tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">年利率 (%)</label>
                  <input
                    type="number"
                    step="any"
                    required
                    value={annualRate}
                    onChange={(e) => setAnnualRate(e.target.value)}
                    placeholder="1.70"
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-semibold tabular-nums"
                  />
                </div>
              </div>

              {currency !== 'TWD' && (
                <div className="grid grid-cols-2 gap-3 rounded-xl bg-sky-50/70 p-3">
                  <div>
                    <label className="mb-1 block font-medium text-sky-900">買入匯率</label>
                    <input
                      type="number"
                      step="any"
                      value={costFxRate}
                      onChange={(e) => {
                        setCostFxRate(e.target.value)
                        const p = parseFloat(principal)
                        const fx = parseFloat(e.target.value)
                        if (!Number.isNaN(p) && !Number.isNaN(fx)) {
                          setCostTwd(String(Math.round(p * fx)))
                        }
                      }}
                      className="w-full rounded-lg border border-sky-200 bg-white px-2.5 py-1.5 text-xs tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-medium text-sky-900">原始支出台幣成本</label>
                    <input
                      type="number"
                      step="any"
                      value={costTwd}
                      onChange={(e) => setCostTwd(e.target.value)}
                      className="w-full rounded-lg border border-sky-200 bg-white px-2.5 py-1.5 text-xs font-semibold tabular-nums"
                    />
                  </div>
                </div>
              )}

              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">起存日</label>
                  <input
                    type="date"
                    required
                    value={startDate}
                    onChange={(e) => {
                      setStartDate(e.target.value)
                      const m = parseInt(termMonths, 10)
                      if (m > 0) setMaturityDate(addMonthsToDate(e.target.value, m))
                    }}
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">存期 (月)</label>
                  <input
                    type="number"
                    value={termMonths}
                    onChange={(e) => {
                      setTermMonths(e.target.value)
                      const m = parseInt(e.target.value, 10)
                      if (m > 0 && startDate) setMaturityDate(addMonthsToDate(startDate, m))
                    }}
                    placeholder="12"
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">到期日</label>
                  <input
                    type="date"
                    value={maturityDate}
                    onChange={(e) => setMaturityDate(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-xs"
                  />
                </div>
              </div>

              <label className="flex cursor-pointer items-center gap-2 font-medium text-slate-700">
                <input
                  type="checkbox"
                  checked={autoRenew}
                  onChange={(e) => setAutoRenew(e.target.checked)}
                  className="rounded accent-indigo-600"
                />
                到期自動續存（提醒檢視利率）
              </label>

              {!editing && (
                <div className="rounded-xl bg-slate-50 p-3">
                  <label className="flex cursor-pointer items-center gap-2 font-medium text-slate-700">
                    <input
                      type="checkbox"
                      checked={syncCashTx}
                      onChange={(e) => setSyncCashTx(e.target.checked)}
                      className="rounded accent-indigo-600"
                    />
                    自動同步產生銀行轉定存流水（從活存轉至「定存專用帳戶」，不重複計算淨值）
                  </label>
                  <div className="mt-2">
                    <div className="mb-1 text-[11px] text-slate-500">扣款／回存銀行活存帳戶：</div>
                    <AccountCascader
                      accounts={accounts}
                      value={linkedAccId}
                      onChange={setLinkedAccId}
                      allowedTypes={['bank', 'cash']}
                      size="sm"
                    />
                  </div>
                </div>
              )}

              <div>
                <label className="mb-1 block font-medium text-slate-600">備註</label>
                <input
                  value={depNote}
                  onChange={(e) => setDepNote(e.target.value)}
                  placeholder="例如 存單號碼、機動利率、備用購屋款"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalOpen(false)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  {editing ? '儲存修改' : '建立定存單'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: Redeem Deposit */}
      {redeemTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">
                定存解約回存 — {redeemTarget.bank_name} {redeemTarget.name}
              </h3>
              <button onClick={() => setRedeemTarget(null)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleRedeem} className="mt-4 space-y-3.5 text-xs">
              <div className="rounded-xl bg-emerald-50 px-3.5 py-2.5 text-emerald-800">
                本金 {fmtMoney(redeemTarget.principal, redeemTarget.currency, symbolMap)}（原始台幣成本{' '}
                {fmtMoney(redeemTarget.cost_twd)}）
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">解約／到期日</label>
                  <input
                    type="date"
                    required
                    value={redeemDate}
                    onChange={(e) => setRedeemDate(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">
                    實領利息 ({redeemTarget.currency})
                  </label>
                  <input
                    type="number"
                    step="any"
                    value={redeemInterest}
                    onChange={(e) => setRedeemInterest(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-semibold tabular-nums"
                  />
                </div>
              </div>
              {redeemTarget.currency !== 'TWD' && (
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1 block font-medium text-slate-600">贖回匯率</label>
                    <input
                      type="number"
                      step="any"
                      value={redeemFx}
                      onChange={(e) => {
                        setRedeemFx(e.target.value)
                        const fx = parseFloat(e.target.value)
                        if (!Number.isNaN(fx)) {
                          setRedeemTwd(String(Math.round(redeemTarget.principal * fx)))
                        }
                      }}
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-medium text-slate-600">贖回台幣金額</label>
                    <input
                      type="number"
                      step="any"
                      value={redeemTwd}
                      onChange={(e) => setRedeemTwd(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-semibold tabular-nums"
                    />
                  </div>
                </div>
              )}
              <div className="rounded-xl bg-slate-50 p-3">
                <label className="flex cursor-pointer items-center gap-2 font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={redeemSyncCash}
                    onChange={(e) => setRedeemSyncCash(e.target.checked)}
                    className="rounded accent-emerald-600"
                  />
                  同步回存本金＋記錄利息收入至銀行帳戶（自動防重複計算）
                </label>
                {redeemSyncCash && (
                  <AccountCascader
                    accounts={accounts}
                    value={redeemAccId}
                    onChange={setRedeemAccId}
                    allowedTypes={['bank', 'cash']}
                    size="sm"
                    className="mt-2"
                  />
                )}
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">備註</label>
                <input
                  value={redeemNote}
                  onChange={(e) => setRedeemNote(e.target.value)}
                  placeholder="選填"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setRedeemTarget(null)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                >
                  確認解約入帳
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: Renew Deposit */}
      {renewTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">
                到期續存 — {renewTarget.bank_name} {renewTarget.name}
              </h3>
              <button onClick={() => setRenewTarget(null)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleRenew} className="mt-4 space-y-3.5 text-xs">
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">續存起日</label>
                  <input
                    type="date"
                    required
                    value={renewDate}
                    onChange={(e) => {
                      setRenewDate(e.target.value)
                      const m = parseInt(renewMonths, 10)
                      if (m > 0) setRenewMaturity(addMonthsToDate(e.target.value, m))
                    }}
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">新存期 (月)</label>
                  <input
                    type="number"
                    value={renewMonths}
                    onChange={(e) => {
                      setRenewMonths(e.target.value)
                      const m = parseInt(e.target.value, 10)
                      if (m > 0 && renewDate) setRenewMaturity(addMonthsToDate(renewDate, m))
                    }}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">新到期日</label>
                  <input
                    type="date"
                    value={renewMaturity}
                    onChange={(e) => setRenewMaturity(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-xs"
                  />
                </div>
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">續存本金</label>
                  <input
                    type="number"
                    step="any"
                    required
                    value={renewPrincipal}
                    onChange={(e) => setRenewPrincipal(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-semibold tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">新利率 (%)</label>
                  <input
                    type="number"
                    step="any"
                    required
                    value={renewRate}
                    onChange={(e) => setRenewRate(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-semibold tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">本期領息</label>
                  <input
                    type="number"
                    step="any"
                    value={renewInterest}
                    onChange={(e) => setRenewInterest(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-semibold tabular-nums"
                  />
                </div>
              </div>
              <div className="rounded-xl bg-slate-50 p-3">
                <label className="flex cursor-pointer items-center gap-2 font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={renewSyncCash}
                    onChange={(e) => setRenewSyncCash(e.target.checked)}
                    className="rounded accent-teal-600"
                  />
                  本期利息同步寫入銀行活存流水
                </label>
                {renewSyncCash && (
                  <AccountCascader
                    accounts={accounts}
                    value={renewAccId}
                    onChange={setRenewAccId}
                    allowedTypes={['bank', 'cash']}
                    size="sm"
                    className="mt-2"
                  />
                )}
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setRenewTarget(null)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-teal-600 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-700"
                >
                  確認到期續存
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
