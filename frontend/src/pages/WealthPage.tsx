import { useEffect, useMemo, useState } from 'react'
import {
  Camera,
  CheckCircle2,
  Coins,
  Home,
  Landmark,
  Plus,
  RefreshCw,
  RotateCcw,
  Shield,
  SlidersHorizontal,
  Trash2,
  TrendingUp,
  Wallet,
  X,
} from 'lucide-react'
import type * as echarts from 'echarts'
import { api, fmtMoney } from '../api'
import { AccountCascader } from '../components/AccountCascader'
import { EChartBox } from '../components/EChartBox'
import { DepositsTab } from '../components/wealth/DepositsTab'
import { GoalsAndBudgetTab } from '../components/wealth/GoalsAndBudgetTab'
import {
  ASSET_CLASS_OPTIONS,
  PositionsTab,
  RealizedAndTradesTab,
} from '../components/wealth/PositionsAndTradesPanel'
import type {
  Account,
  AssetPosition,
  AssetTradeItem,
  LiabilityItem,
  WealthOverview,
} from '../types'

interface WealthPageProps {
  accounts: Account[]
  refreshKey: number
  onDataChanged: () => void
}

const CLASS_DEFAULT_UNITS: Record<string, string> = {
  stock: '股',
  fx: '元',
  gold: '公克',
  deposit: '元',
}

type SubTabId = 'positions' | 'realized' | 'deposits' | 'goals' | 'liabilities' | 'snapshots'

export function WealthPage({ accounts, refreshKey, onDataChanged }: WealthPageProps) {
  const [savedOverview, setSavedOverview] = useState<WealthOverview | null>(null)
  const [simOverview, setSimOverview] = useState<WealthOverview | null>(null)
  const [trades, setTrades] = useState<AssetTradeItem[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  // What-If Simulator draft inputs
  const [draftPrices, setDraftPrices] = useState<Record<string, string>>({})
  const [draftFx, setDraftFx] = useState<Record<string, string>>({
    USD: '32',
    CNY: '4.45',
    JPY: '0.21',
  })
  const [isSimulating, setIsSimulating] = useState(false)
  const [snapDate, setSnapDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [snapNote, setSnapNote] = useState('')
  const [savingSnap, setSavingSnap] = useState(false)
  const [syncingQuotes, setSyncingQuotes] = useState(false)
  const [quoteSummary, setQuoteSummary] = useState<{
    synced_at: string
    updated_assets: { symbol: string; name: string; price: number; currency: string; source: string }[]
    updated_fx: { code: string; label: string; rate: number; source: string }[]
    skipped: { code: string; name: string; reason: string }[]
  } | null>(null)

  // Sub-tabs & toast
  const [subTab, setSubTab] = useState<SubTabId>('positions')
  const [toast, setToast] = useState<string | null>(null)

  // Asset Create / Edit Modal
  const [assetModalOpen, setAssetModalOpen] = useState(false)
  const [editingAsset, setEditingAsset] = useState<AssetPosition | null>(null)
  const [newSym, setNewSym] = useState('')
  const [newAssetName, setNewAssetName] = useState('')
  const [newAssetClass, setNewAssetClass] = useState<string>('stock')
  const [newAssetStrategy, setNewAssetStrategy] = useState('long_term')
  const [newAssetInstitution, setNewAssetInstitution] = useState('玉山證券')
  const [newAssetCurrency, setNewAssetCurrency] = useState('TWD')
  const [newAssetUnit, setNewAssetUnit] = useState('股')
  const [newAssetArchived, setNewAssetArchived] = useState(false)

  // Trade Create Modal (sync_cash_tx defaults to TRUE per user preference!)
  const [tradeModalOpen, setTradeModalOpen] = useState(false)
  const [tradeAssetId, setTradeAssetId] = useState<number>(0)
  const [tradeDate, setTradeDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [tradeType, setTradeType] = useState<
    'buy' | 'sell' | 'dividend' | 'interest' | 'rebate' | 'split' | 'rights'
  >('buy')
  const [tradeQty, setTradeQty] = useState('')
  const [tradePrice, setTradePrice] = useState('')
  const [tradeFee, setTradeFee] = useState('0')
  const [tradeTax, setTradeTax] = useState('0')
  const [tradeTotal, setTradeTotal] = useState('')
  const [tradeExitTag, setTradeExitTag] = useState('')
  const [tradeCashAccId, setTradeCashAccId] = useState<number>(0)
  const [tradeSyncCash, setTradeSyncCash] = useState(true)
  const [tradeNote, setTradeNote] = useState('')

  // Liabilities Modals
  const [liabModalOpen, setLiabModalOpen] = useState(false)
  const [liabName, setLiabName] = useState('房屋貸款')
  const [liabType, setLiabType] = useState('mortgage')
  const [liabPrincipal, setLiabPrincipal] = useState('')
  const [liabRemaining, setLiabRemaining] = useState('')
  const [liabRate, setLiabRate] = useState('2.15')
  const [liabMonths, setLiabMonths] = useState('360')
  const [liabStart, setLiabStart] = useState(() => new Date().toISOString().slice(0, 10))

  const [payModalTarget, setPayModalTarget] = useState<LiabilityItem | null>(null)
  const [payDate, setPayDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [payPrincipal, setPayPrincipal] = useState('')
  const [payInterest, setPayInterest] = useState('')
  const [payCashAccId, setPayCashAccId] = useState<number>(0)
  const [payNote, setPayNote] = useState('')

  const showToast = (msg: string) => {
    setToast(msg)
    setTimeout(() => setToast(null), 5000)
  }

  const syncDraftFromOverview = (ov: WealthOverview) => {
    const p: Record<string, string> = {}
    for (const pos of ov.positions ?? []) {
      p[pos.symbol] = String(pos.current_price)
    }
    setDraftPrices(p)
    const fxDraft: Record<string, string> = {}
    for (const c of ov.currencies ?? []) {
      if (c.code !== 'TWD') {
        fxDraft[c.code] = String(ov.fx_rates?.[c.code] ?? c.default_fx_rate)
      }
    }
    if (Object.keys(fxDraft).length === 0) {
      fxDraft.USD = String(ov.fx_rates?.USD ?? 32)
      fxDraft.CNY = String(ov.fx_rates?.CNY ?? 4.45)
      fxDraft.JPY = String(ov.fx_rates?.JPY ?? 0.21)
    }
    setDraftFx(fxDraft)
  }

  const loadAll = () => {
    setLoading(true)
    setLoadError(null)
    Promise.all([api.getWealthOverview(), api.getAssetTrades()])
      .then(([ov, tr]) => {
        if (!ov || !ov.kpis || !Array.isArray(ov.positions)) {
          throw new Error(
            '後端尚未載入最新投資 API！請先關閉原本開啟中的黑色命令視窗，再重新執行「啟動記帳系統.bat」後重整頁面。',
          )
        }
        setSavedOverview(ov)
        setSimOverview(ov)
        setTrades(Array.isArray(tr?.items) ? tr.items : [])
        syncDraftFromOverview(ov)
        setIsSimulating(false)
      })
      .catch((err) => {
        setLoadError(
          err instanceof Error
            ? err.message
            : '載入投資理財資料失敗，請重新啟動「啟動記帳系統.bat」後重試。',
        )
      })
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    loadAll()
  }, [refreshKey])

  useEffect(() => {
    if (!tradeCashAccId && accounts.length > 0) {
      const activePool = accounts.filter((a) => a.is_active && a.account_type !== 'advance_receivable')
      const pool = activePool.length > 0 ? activePool : accounts
      const bank =
        pool.find((a) => a.name === '玉山銀行') ??
        pool.find((a) => a.account_type === 'bank') ??
        pool[0]
      setTradeCashAccId(bank.id)
      setPayCashAccId(bank.id)
    }
  }, [accounts, tradeCashAccId])

  const collectNumericOverrides = () => {
    const asset_prices: Record<string, number> = {}
    for (const [k, v] of Object.entries(draftPrices)) {
      const n = parseFloat(v)
      if (!Number.isNaN(n) && n >= 0) asset_prices[k] = n
    }
    const fx_rates: Record<string, number> = {}
    for (const [k, v] of Object.entries(draftFx)) {
      const n = parseFloat(v)
      if (!Number.isNaN(n) && n > 0) fx_rates[k] = n
    }
    return { asset_prices, fx_rates }
  }

  const runWhatIfSimulation = async (
    nextPrices: Record<string, string>,
    nextFx: Record<string, string>,
  ) => {
    setIsSimulating(true)
    const asset_prices: Record<string, number> = {}
    for (const [k, v] of Object.entries(nextPrices)) {
      const n = parseFloat(v)
      if (!Number.isNaN(n) && n >= 0) asset_prices[k] = n
    }
    const fx_rates: Record<string, number> = {}
    for (const [k, v] of Object.entries(nextFx)) {
      const n = parseFloat(v)
      if (!Number.isNaN(n) && n > 0) fx_rates[k] = n
    }
    try {
      const res = await api.simulateWealth({ asset_prices, fx_rates })
      setSimOverview(res)
    } catch {
      // ignore invalid mid-typing values
    }
  }

  const handleResetSimulation = () => {
    if (!savedOverview) return
    setSimOverview(savedOverview)
    syncDraftFromOverview(savedOverview)
    setIsSimulating(false)
  }

  const handleSyncQuotes = async () => {
    setSyncingQuotes(true)
    try {
      const res = await api.syncWealthQuotes()
      setSavedOverview(res.overview)
      setSimOverview(res.overview)
      syncDraftFromOverview(res.overview)
      setIsSimulating(false)
      setQuoteSummary({
        synced_at: res.synced_at,
        updated_assets: res.updated_assets,
        updated_fx: res.updated_fx,
        skipped: res.skipped,
      })
      const skipNote = res.skipped.length > 0 ? `，略過 ${res.skipped.length} 筆` : ''
      showToast(
        `已同步並更新 ${res.updated_assets.length} 檔理財現價、${res.updated_fx.length} 種匯率${skipNote}`,
      )
    } catch (err) {
      alert(err instanceof Error ? err.message : '同步網路現價失敗，請確認網路連線後再試')
    } finally {
      setSyncingQuotes(false)
    }
  }

  const handleSaveSnapshot = async () => {
    setSavingSnap(true)
    try {
      const { asset_prices, fx_rates } = collectNumericOverrides()
      const updated = await api.saveWealthSnapshot({
        valuation_date: snapDate,
        asset_prices,
        fx_rates,
        note: snapNote,
      })
      setSavedOverview(updated)
      setSimOverview(updated)
      syncDraftFromOverview(updated)
      setIsSimulating(false)
      setSnapNote('')
      showToast(`已儲存最新報價與 ${snapDate} 資產快照（總淨值 ${fmtMoney(updated.kpis.net_worth_twd)}）`)
    } catch (err) {
      alert(err instanceof Error ? err.message : '儲存快照失敗')
    } finally {
      setSavingSnap(false)
    }
  }

  const overview = simOverview ?? savedOverview

  const currencySymbolMap = useMemo(() => {
    const m: Record<string, string> = {}
    for (const c of overview?.currencies ?? []) {
      if (c.symbol) m[c.code] = c.symbol
    }
    return m
  }, [overview?.currencies])

  const activeForeignCurrencies = useMemo(() => {
    const list = (overview?.currencies ?? []).filter((c) => c.code !== 'TWD' && c.is_active)
    if (list.length > 0) return list
    return [
      { code: 'USD', label: '美金', symbol: 'US$', default_fx_rate: 32, is_active: true },
      { code: 'CNY', label: '人民幣', symbol: '¥', default_fx_rate: 4.45, is_active: true },
      { code: 'JPY', label: '日圓', symbol: 'JP¥', default_fx_rate: 0.21, is_active: true },
    ]
  }, [overview?.currencies])

  const allocationOption = useMemo<echarts.EChartsOption>(() => {
    const items = overview?.allocation ?? []
    return {
      color: ['#4f46e5', '#0ea5e9', '#10b981', '#8b5cf6', '#ec4899', '#f59e0b', '#eab308', '#14b8a6', '#f43f5e'],
      tooltip: { trigger: 'item', formatter: '{b}<br/>折合台幣：<b>NT${c}</b> ({d}%)' },
      series: [
        {
          name: '資產配置',
          type: 'pie',
          radius: ['45%', '74%'],
          itemStyle: { borderRadius: 6, borderColor: '#fff', borderWidth: 2 },
          label: { show: true, formatter: '{b}\n{d}%', fontSize: 11 },
          data: items,
        },
      ],
    }
  }, [overview])

  const curveOption = useMemo<echarts.EChartsOption>(() => {
    const snaps = overview?.snapshots ?? []
    return {
      tooltip: { trigger: 'axis' },
      legend: { top: 0, data: ['總淨值', '總資產', '總負債'] },
      grid: { left: 58, right: 20, top: 38, bottom: 28 },
      xAxis: {
        type: 'category',
        data: snaps.map((s) => s.date),
        axisLabel: { color: '#64748b', fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        splitLine: { lineStyle: { color: '#f1f5f9' } },
        axisLabel: {
          color: '#64748b',
          fontSize: 11,
          formatter: (v: number) =>
            Math.abs(v) >= 10000 ? `${(v / 10000).toFixed(0)}萬` : String(v),
        },
      },
      series: [
        {
          name: '總淨值',
          type: 'line',
          smooth: true,
          areaStyle: { color: 'rgba(79,70,229,0.12)' },
          lineStyle: { width: 3, color: '#4f46e5' },
          itemStyle: { color: '#4f46e5' },
          data: snaps.map((s) => s.net_worth_twd),
        },
        {
          name: '總資產',
          type: 'line',
          smooth: true,
          lineStyle: { width: 2, type: 'dashed', color: '#10b981' },
          itemStyle: { color: '#10b981' },
          data: snaps.map((s) => s.total_assets_twd),
        },
        {
          name: '總負債',
          type: 'line',
          smooth: true,
          lineStyle: { width: 2, color: '#f43f5e' },
          itemStyle: { color: '#f43f5e' },
          data: snaps.map((s) => s.total_liabilities_twd),
        },
      ],
    }
  }, [overview])

  const openNewAssetModal = () => {
    setEditingAsset(null)
    setNewSym('')
    setNewAssetName('')
    setNewAssetClass('stock')
    setNewAssetStrategy('dca')
    setNewAssetInstitution('玉山證券')
    setNewAssetCurrency('TWD')
    setNewAssetUnit('股')
    setNewAssetArchived(false)
    setAssetModalOpen(true)
  }

  const openEditAssetModal = (pos: AssetPosition) => {
    setEditingAsset(pos)
    setNewSym(pos.symbol)
    setNewAssetName(pos.name)
    setNewAssetClass(pos.asset_class)
    setNewAssetStrategy(pos.strategy)
    setNewAssetInstitution(pos.institution)
    setNewAssetCurrency(pos.currency)
    setNewAssetUnit(pos.unit_label)
    setNewAssetArchived(pos.is_archived)
    setAssetModalOpen(true)
  }

  const handleSaveAsset = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      if (editingAsset) {
        await api.updateAsset(editingAsset.id, {
          name: newAssetName.trim(),
          asset_class: newAssetClass,
          strategy: newAssetStrategy,
          institution: newAssetInstitution.trim() || null,
          currency: newAssetCurrency,
          unit_label: newAssetUnit.trim() || CLASS_DEFAULT_UNITS[newAssetClass],
          is_archived: newAssetArchived,
        })
        showToast(`已更新標的「${editingAsset.symbol} ${newAssetName.trim()}」`)
      } else {
        await api.createAsset({
          symbol: newSym.trim(),
          name: newAssetName.trim(),
          asset_class: newAssetClass,
          strategy: newAssetStrategy,
          institution: newAssetInstitution.trim() || undefined,
          currency: newAssetCurrency,
          unit_label: newAssetUnit.trim() || CLASS_DEFAULT_UNITS[newAssetClass],
        })
        showToast('已新增投資標的')
      }
      setAssetModalOpen(false)
      loadAll()
    } catch (err) {
      alert(err instanceof Error ? err.message : '儲存失敗')
    }
  }

  const handleCreateTrade = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!tradeAssetId) return
    try {
      await api.createAssetTrade({
        asset_id: tradeAssetId,
        cash_account_id: tradeSyncCash && tradeType !== 'split' ? tradeCashAccId : null,
        sync_cash_tx: tradeSyncCash && tradeType !== 'split',
        trade_date: tradeDate,
        trade_type: tradeType,
        quantity: parseFloat(tradeQty) || 0,
        unit_price: parseFloat(tradePrice) || 0,
        fee: parseFloat(tradeFee) || 0,
        tax: parseFloat(tradeTax) || 0,
        total_amount: tradeTotal ? parseFloat(tradeTotal) : null,
        exit_tag: tradeExitTag.trim() || null,
        note: tradeNote.trim() || null,
      })
      setTradeModalOpen(false)
      setTradeQty('')
      setTradePrice('')
      setTradeTotal('')
      setTradeFee('0')
      setTradeTax('0')
      setTradeExitTag('')
      setTradeNote('')
      showToast(
        tradeSyncCash && tradeType !== 'split'
          ? '已記錄投資交易並同步產生銀行流水（自動防重複計算）'
          : '已記錄投資交易／事件',
      )
      onDataChanged()
      loadAll()
    } catch (err) {
      alert(err instanceof Error ? err.message : '新增失敗')
    }
  }

  const handleCreateLiability = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      await api.createLiability({
        name: liabName.trim(),
        loan_type: liabType,
        principal_total: parseFloat(liabPrincipal),
        remaining_principal: liabRemaining ? parseFloat(liabRemaining) : parseFloat(liabPrincipal),
        annual_rate: parseFloat(liabRate) || 0,
        total_months: parseInt(liabMonths, 10) || 360,
        start_date: liabStart,
      })
      setLiabModalOpen(false)
      setLiabPrincipal('')
      setLiabRemaining('')
      showToast('已新增負債／房貸項目')
      loadAll()
    } catch (err) {
      alert(err instanceof Error ? err.message : '新增失敗')
    }
  }

  const handleRecordLoanPayment = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!payModalTarget) return
    try {
      await api.recordLoanPayment(payModalTarget.id, {
        payment_date: payDate,
        principal_paid: parseFloat(payPrincipal) || 0,
        interest_paid: parseFloat(payInterest) || 0,
        cash_account_id: payCashAccId || null,
        note: payNote.trim() || null,
      })
      setPayModalTarget(null)
      setPayPrincipal('')
      setPayInterest('')
      setPayNote('')
      showToast('已記錄貸款還款並自動扣除剩餘本金')
      onDataChanged()
      loadAll()
    } catch (err) {
      alert(err instanceof Error ? err.message : '還款記錄失敗')
    }
  }

  const openQuickTrade = (pos: AssetPosition) => {
    setTradeAssetId(pos.id)
    setTradeType('buy')
    setTradePrice(pos.asset_class === 'deposit' ? '1' : String(pos.current_price || ''))
    setTradeSyncCash(true)
    setTradeExitTag('')
    setTradeModalOpen(true)
  }

  const handleDeleteTrade = async (t: AssetTradeItem) => {
    const msg = t.linked_tx_id
      ? `確定刪除 ${t.trade_date} ${t.symbol} 紀錄？（將同步刪除對應的銀行流水）`
      : `確定刪除 ${t.trade_date} ${t.symbol} 紀錄？`
    if (!confirm(msg)) return
    await api.deleteAssetTrade(t.id, true)
    onDataChanged()
    loadAll()
  }

  const openPosCount = (overview?.positions ?? []).filter((p) => p.status === 'open').length
  const maturingSoonCount = overview?.deposit_summary?.maturing_soon_count ?? 0

  return (
    <div className="space-y-6">
      {loadError && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-rose-200 bg-rose-50 px-5 py-4 text-sm text-rose-800">
          <div>
            <div className="font-semibold">無法載入「投資理財與試算」資料</div>
            <div className="mt-0.5 text-xs text-rose-700">{loadError}</div>
          </div>
          <button
            onClick={loadAll}
            className="rounded-xl bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-rose-700"
          >
            重新嘗試載入
          </button>
        </div>
      )}

      {toast && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{toast}</span>
        </div>
      )}

      {/* Top 5 Wealth KPIs */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>總資產 (折合台幣)</span>
            <Landmark className="h-4 w-4 text-emerald-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
            {loading ? '...' : fmtMoney(overview?.kpis.total_assets_twd)}
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            活存現金 {fmtMoney((overview?.kpis.twd_cash_bank ?? 0) + (overview?.kpis.fx_cash_bank_twd ?? 0))} · 定存{' '}
            {fmtMoney(overview?.kpis.deposits_market_twd)} · 投資 {fmtMoney(overview?.kpis.portfolio_market_twd)}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>總負債 (卡費＋貸款)</span>
            <Home className="h-4 w-4 text-rose-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-rose-600 tabular-nums">
            {loading ? '...' : fmtMoney(overview?.kpis.total_liabilities_twd)}
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            貸款 {fmtMoney(overview?.kpis.loan_remaining_total)} · 卡費{' '}
            {fmtMoney(overview?.kpis.credit_card_debt_twd)}
          </div>
        </div>

        <div className="rounded-2xl border border-indigo-200 bg-indigo-50/40 p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-semibold text-indigo-700">
            <span>總淨值 (Net Worth)</span>
            <Wallet className="h-4 w-4 text-indigo-600" />
          </div>
          <div className="mt-2 text-2xl font-bold text-indigo-900 tabular-nums">
            {loading ? '...' : fmtMoney(overview?.kpis.net_worth_twd)}
          </div>
          <div className="mt-1 text-[11px] text-indigo-700/80">
            {isSimulating ? '⚡ 目前顯示 What-If 試算淨值' : '活存＋定存＋投資＋代墊 − 負債'}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>活存預備金可支撐</span>
            <Shield className="h-4 w-4 text-sky-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
            {loading ? '...' : `${overview?.kpis.emergency_months ?? 0} 個月`}
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            台幣活存現金 {fmtMoney(overview?.kpis.twd_cash_bank)}（月均支出 {fmtMoney(overview?.kpis.avg_monthly_expense_twd)}）
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>今年被動收入 (去重)</span>
            <Coins className="h-4 w-4 text-amber-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-emerald-700 tabular-nums">
            {loading ? '...' : fmtMoney(overview?.kpis.passive_income_this_year_twd)}
          </div>
          <div className="mt-1 text-[11px] text-slate-400">
            定存預估年息 {fmtMoney(overview?.kpis.deposits_est_annual_interest_twd)}
          </div>
        </div>
      </div>

      {/* What-If Simulator & Snapshot Control Panel */}
      <div
        className={`rounded-2xl border p-4 shadow-xs transition ${
          isSimulating ? 'border-amber-300 bg-amber-50/70' : 'border-slate-200 bg-white'
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <div
              className={`flex h-9 w-9 items-center justify-center rounded-xl ${
                isSimulating ? 'bg-amber-200 text-amber-900' : 'bg-indigo-50 text-indigo-600'
              }`}
            >
              <SlidersHorizontal className="h-4 w-4" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold text-slate-900">
                  手動市值與匯率試算面板（What-If Simulator）
                </h2>
                {isSimulating && (
                  <span className="rounded-full bg-amber-200 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
                    純試算推演中（未更動資料庫）
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500">
                調整右側匯率或下方持股現價，定存匯差、圖表與總淨值即時重算；滿意後可存為資產快照。
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 text-xs">
            {activeForeignCurrencies.map((c) => (
              <label
                key={c.code}
                title={`${c.code} ${c.label} 對台幣匯率`}
                className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              >
                <span className="font-semibold text-slate-600">{c.code}</span>
                <span className="text-[10px] text-slate-400">{c.label}</span>
                <input
                  type="number"
                  step="any"
                  value={draftFx[c.code] ?? ''}
                  onChange={(e) => {
                    const nextFx = { ...draftFx, [c.code]: e.target.value }
                    setDraftFx(nextFx)
                    runWhatIfSimulation(draftPrices, nextFx)
                  }}
                  className="w-16 text-right font-semibold text-slate-900 tabular-nums focus:outline-none"
                />
              </label>
            ))}
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200/70 pt-3">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="text-slate-600">快照日期：</span>
            <input
              type="date"
              value={snapDate}
              onChange={(e) => setSnapDate(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            />
            <input
              value={snapNote}
              onChange={(e) => setSnapNote(e.target.value)}
              placeholder="快照備註（如：2026年11月底盤點）"
              className="w-52 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {isSimulating && (
              <button
                onClick={handleResetSimulation}
                className="inline-flex items-center gap-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                還原已儲存報價
              </button>
            )}
            <button
              onClick={handleSyncQuotes}
              disabled={syncingQuotes}
              title="從台灣證交所／櫃買中心與 Yahoo Finance 同步最新股價、匯率與金價"
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${syncingQuotes ? 'animate-spin' : ''}`} />
              {syncingQuotes ? '同步網路報價中...' : '同步網路現價'}
            </button>
            <button
              onClick={handleSaveSnapshot}
              disabled={savingSnap}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Camera className="h-4 w-4" />
              {savingSnap ? '儲存中...' : '存為最新資產快照'}
            </button>
          </div>
        </div>

        {quoteSummary && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200/80 bg-emerald-50/60 px-3.5 py-2 text-[11px] text-emerald-900">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="font-semibold">
                最近同步 {quoteSummary.synced_at.replace('T', ' ')}：
              </span>
              {quoteSummary.updated_fx.map((fx) => (
                <span key={fx.code} className="rounded bg-white/80 px-1.5 py-0.5 tabular-nums">
                  {fx.code} <b>{fx.rate}</b> ({fx.source})
                </span>
              ))}
              {quoteSummary.updated_assets.map((a) => (
                <span key={a.symbol} className="rounded bg-white/80 px-1.5 py-0.5 tabular-nums">
                  {a.symbol} <b>{a.price}</b>
                </span>
              ))}
              {quoteSummary.skipped.length > 0 && (
                <span className="text-amber-800">
                  略過：{quoteSummary.skipped.map((s) => s.code).join('、')}
                </span>
              )}
            </div>
            <button
              onClick={() => setQuoteSummary(null)}
              className="text-emerald-700/70 hover:text-emerald-900"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
      </div>

      {/* Charts Row: Asset Allocation + Net Worth Curve */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs lg:col-span-5">
          <h3 className="text-base font-semibold text-slate-900">資產配置比例</h3>
          <p className="text-xs text-slate-500">台幣活存現金、台幣定存、外幣定存、外幣現鈔活存、理財項目與代墊</p>
          {(overview?.allocation ?? []).length > 0 ? (
            <EChartBox option={allocationOption} height={270} />
          ) : (
            <div className="flex h-[270px] items-center justify-center text-xs text-slate-400">
              尚未有正向資產資料，請先建立定存單、持股或於「帳戶與分類管理」填入基準餘額。
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs lg:col-span-7">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-base font-semibold text-slate-900">長期淨資產成長曲線</h3>
              <p className="text-xs text-slate-500">含 2022–2026 歷史《撲滿》快照與未來每次封存點位</p>
            </div>
            <span className="text-xs text-slate-400">共 {overview?.snapshots.length ?? 0} 筆快照</span>
          </div>
          {(overview?.snapshots ?? []).length > 0 ? (
            <EChartBox option={curveOption} height={270} />
          ) : (
            <div className="flex h-[270px] flex-col items-center justify-center gap-2 text-center text-xs text-slate-400">
              <TrendingUp className="h-8 w-8 text-slate-300" />
              <span>點擊上方「存為最新資產快照」即可開始記錄你的淨資產成長曲線！</span>
            </div>
          )}
        </div>
      </div>

      {/* 6 Sub-Tabs Management Section */}
      <div className="rounded-2xl border border-slate-200 bg-white shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 pt-3">
          <div className="flex space-x-1 overflow-x-auto">
            {[
              { id: 'positions' as const, label: `理財項目 (${openPosCount})` },
              { id: 'realized' as const, label: `已實現戰績與流水 (${trades.length})` },
              {
                id: 'deposits' as const,
                label: `定存 (${overview?.deposit_summary?.active_count ?? 0})`,
                badge: maturingSoonCount > 0 ? `${maturingSoonCount}將到期` : undefined,
              },
              { id: 'goals' as const, label: '退休目標與固定開支' },
              { id: 'liabilities' as const, label: `房貸與負債 (${overview?.liabilities.length ?? 0})` },
              { id: 'snapshots' as const, label: `快照歷史 (${overview?.snapshots.length ?? 0})` },
            ].map((t) => (
              <button
                key={t.id}
                onClick={() => setSubTab(t.id)}
                className={`inline-flex items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2.5 text-xs font-semibold transition ${
                  subTab === t.id
                    ? 'border-indigo-600 text-indigo-700'
                    : 'border-transparent text-slate-500 hover:text-slate-800'
                }`}
              >
                <span>{t.label}</span>
                {t.badge && (
                  <span className="rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-800">
                    {t.badge}
                  </span>
                )}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2 pb-2">
            {subTab === 'liabilities' ? (
              <button
                onClick={() => setLiabModalOpen(true)}
                className="inline-flex items-center gap-1 rounded-xl bg-rose-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
              >
                <Plus className="h-3.5 w-3.5" />
                新增房貸／貸款
              </button>
            ) : subTab === 'positions' || subTab === 'realized' ? (
              <>
                <button
                  onClick={openNewAssetModal}
                  className="inline-flex items-center gap-1 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
                >
                  <Plus className="h-3.5 w-3.5" />
                  新增標的
                </button>
                {(overview?.positions.length ?? 0) > 0 && (
                  <button
                    onClick={() => {
                      const firstOpen =
                        overview!.positions.find((p) => p.status === 'open') ?? overview!.positions[0]
                      setTradeAssetId(firstOpen.id)
                      setTradeSyncCash(true)
                      setTradeModalOpen(true)
                    }}
                    className="inline-flex items-center gap-1 rounded-xl bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    記買賣／配息
                  </button>
                )}
              </>
            ) : null}
          </div>
        </div>

        {/* Sub-tab 1: 理財項目 */}
        {subTab === 'positions' && (
          <PositionsTab
            positions={overview?.positions ?? []}
            trades={trades}
            strategies={overview?.strategies ?? []}
            symbolMap={currencySymbolMap}
            portfolioCostTwd={overview?.kpis.portfolio_cost_twd ?? 0}
            portfolioUnrealizedTwd={overview?.kpis.portfolio_unrealized_twd ?? 0}
            draftPrices={draftPrices}
            onPriceChange={(symbol, val) => {
              const nextPrices = { ...draftPrices, [symbol]: val }
              setDraftPrices(nextPrices)
              runWhatIfSimulation(nextPrices, draftFx)
            }}
            onQuickTrade={openQuickTrade}
            onEditAsset={openEditAssetModal}
            onDeleteAsset={async (pos) => {
              if (!confirm(`確定刪除標的 ${pos.symbol} ${pos.name} 及其所有交易紀錄？`)) return
              await api.deleteAsset(pos.id, false)
              showToast(`已刪除標的 ${pos.symbol}`)
              loadAll()
            }}
            onDeleteTrade={handleDeleteTrade}
            onSettingsSaved={(msg) => {
              showToast(msg)
              loadAll()
            }}
          />
        )}

        {/* Sub-tab 2: Realized Leaderboard & Trades */}
        {subTab === 'realized' && (
          <RealizedAndTradesTab
            positions={overview?.positions ?? []}
            trades={trades}
            realizedSummary={overview?.realized_summary ?? null}
            realizedEvents={overview?.realized_events ?? []}
            cashIncomeEvents={overview?.cash_income_events ?? []}
            symbolMap={currencySymbolMap}
            onDeleteTrade={handleDeleteTrade}
          />
        )}

        {/* Sub-tab 3: 定存 */}
        {subTab === 'deposits' && (
          <DepositsTab
            deposits={overview?.deposits ?? []}
            summary={overview?.deposit_summary ?? null}
            accounts={accounts}
            currencies={overview?.currencies ?? []}
            symbolMap={currencySymbolMap}
            fxRates={overview?.fx_rates ?? { USD: 32, CNY: 4.45, JPY: 0.21 }}
            onSaved={(msg) => {
              showToast(msg)
              onDataChanged()
              loadAll()
            }}
          />
        )}

        {/* Sub-tab 4: Goals, Retirement & Fixed Expenses */}
        {subTab === 'goals' && (
          <GoalsAndBudgetTab
            recurringExpenses={overview?.recurring_expenses ?? []}
            recurringSummary={overview?.recurring_summary ?? null}
            milestones={overview?.milestones ?? []}
            cashflowCalendar={overview?.cashflow_calendar ?? []}
            kpis={overview?.kpis ?? null}
            netWorthTwd={overview?.kpis.net_worth_twd ?? 0}
            estMonthlyPassiveTwd={overview?.kpis.est_monthly_passive_twd ?? 0}
            onSaved={(msg) => {
              showToast(msg)
              loadAll()
            }}
          />
        )}

        {/* Sub-tab 5: Liabilities / Mortgages */}
        {subTab === 'liabilities' && (
          <div className="space-y-4 p-5">
            {(overview?.liabilities ?? []).map((lb) => (
              <div key={lb.id} className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-base font-bold text-slate-900">{lb.name}</span>
                      <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-medium text-rose-700">
                        年利率 {lb.annual_rate}% · {lb.total_months} 期
                      </span>
                      {!lb.is_active && (
                        <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
                          已結清
                        </span>
                      )}
                    </div>
                    <div className="mt-1 text-xs text-slate-500 tabular-nums">
                      起貸日 {lb.start_date} · 總本金 {fmtMoney(lb.principal_total)} · 試算月付金約{' '}
                      <b>{fmtMoney(lb.est_monthly_payment)}</b> · 累計已繳利息{' '}
                      {fmtMoney(lb.paid_interest_total)}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <div className="text-right">
                      <div className="text-[11px] text-slate-500">剩餘貸款本金</div>
                      <div className="text-lg font-bold text-rose-600 tabular-nums">
                        {fmtMoney(lb.remaining_principal)}
                      </div>
                    </div>
                    {lb.is_active && (
                      <button
                        onClick={() => {
                          const estInt = Math.round((lb.remaining_principal * (lb.annual_rate / 100)) / 12)
                          const estPrin = Math.max(0, Math.round(lb.est_monthly_payment - estInt))
                          setPayInterest(String(estInt))
                          setPayPrincipal(String(estPrin))
                          setPayModalTarget(lb)
                        }}
                        className="rounded-xl bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                      >
                        記一期還款
                      </button>
                    )}
                    <button
                      onClick={async () => {
                        if (!confirm(`確定刪除負債「${lb.name}」？`)) return
                        await api.deleteLiability(lb.id)
                        loadAll()
                      }}
                      className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
                <div className="mt-3">
                  <div className="mb-1 flex justify-between text-[11px] text-slate-500">
                    <span>還本進度</span>
                    <span className="tabular-nums">{lb.repaid_pct.toFixed(1)}%</span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
                    <div
                      className="h-full rounded-full bg-indigo-600 transition-all"
                      style={{ width: `${Math.min(100, Math.max(0, lb.repaid_pct))}%` }}
                    />
                  </div>
                </div>
              </div>
            ))}
            {(overview?.liabilities ?? []).length === 0 && (
              <div className="py-10 text-center text-xs text-slate-400">
                目前無房貸或長期負債（已預留完整房貸本利拆帳結構，未來買房時點擊右上角「新增房貸／貸款」即可啟用）。
              </div>
            )}
          </div>
        )}

        {/* Sub-tab 6: Snapshots History */}
        {subTab === 'snapshots' && (
          <div className="overflow-x-auto p-5">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="py-2 pr-3 font-medium">快照日期</th>
                  <th className="py-2 pr-3 text-right font-medium">總資產</th>
                  <th className="py-2 pr-3 text-right font-medium">總負債</th>
                  <th className="py-2 pr-3 text-right font-medium">總淨值</th>
                  <th className="py-2 pr-3 font-medium">資產細項組成 / 備註</th>
                  <th className="py-2 text-right font-medium">刪除</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {[...(overview?.snapshots ?? [])].reverse().map((s) => (
                  <tr key={s.id} className="hover:bg-slate-50">
                    <td className="py-2.5 pr-3 font-semibold tabular-nums">{s.date}</td>
                    <td className="py-2.5 pr-3 text-right tabular-nums">
                      {fmtMoney(s.total_assets_twd)}
                    </td>
                    <td className="py-2.5 pr-3 text-right text-rose-600 tabular-nums">
                      {fmtMoney(s.total_liabilities_twd)}
                    </td>
                    <td className="py-2.5 pr-3 text-right font-bold text-indigo-700 tabular-nums">
                      {fmtMoney(s.net_worth_twd)}
                    </td>
                    <td className="py-2.5 pr-3">
                      {s.breakdown && (
                        <div className="mb-1 flex flex-wrap gap-1">
                          {Object.entries(s.breakdown)
                            .filter(([, v]) => v > 0)
                            .map(([k, v]) => (
                              <span
                                key={k}
                                className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-700 tabular-nums"
                              >
                                {k} {v >= 10000 ? `${(v / 10000).toFixed(0)}萬` : fmtMoney(v)}
                              </span>
                            ))}
                        </div>
                      )}
                      <div className="text-[11px] text-slate-500">{s.note || '—'}</div>
                    </td>
                    <td className="py-2.5 text-right">
                      <button
                        onClick={async () => {
                          if (!confirm(`確定刪除 ${s.date} 的資產快照？`)) return
                          await api.deleteWealthSnapshot(s.id)
                          loadAll()
                        }}
                        className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
                {(overview?.snapshots ?? []).length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-10 text-center text-slate-400">
                      尚未建立任何資產快照
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modal: Create / Edit Asset */}
      {assetModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">
                {editingAsset ? `編輯標的 — ${editingAsset.symbol}` : '新增投資標的'}
              </h3>
              <button onClick={() => setAssetModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleSaveAsset} className="mt-4 space-y-3.5 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">理財分類按鈕</label>
                  <select
                    value={newAssetStrategy}
                    onChange={(e) => {
                      const sid = e.target.value
                      setNewAssetStrategy(sid)
                      const strat = (overview?.strategies ?? []).find((s) => s.id === sid)
                      if (strat && !editingAsset) {
                        setNewAssetClass(strat.asset_class)
                        setNewAssetUnit(strat.default_unit)
                      }
                    }}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  >
                    {(overview?.strategies ?? []).map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">圓餅圖資產大類</label>
                  <select
                    value={newAssetClass}
                    onChange={(e) => {
                      const cls = e.target.value
                      setNewAssetClass(cls)
                      const found = ASSET_CLASS_OPTIONS.find((o) => o.id === cls)
                      if (found && !editingAsset) setNewAssetUnit(found.defaultUnit)
                    }}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  >
                    {ASSET_CLASS_OPTIONS.map((opt) => (
                      <option key={opt.id} value={opt.id}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">代碼</label>
                  <input
                    required
                    disabled={Boolean(editingAsset)}
                    value={newSym}
                    onChange={(e) => setNewSym(e.target.value)}
                    placeholder="0050 / TLT"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs uppercase disabled:bg-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">幣別</label>
                  <select
                    value={newAssetCurrency}
                    onChange={(e) => setNewAssetCurrency(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
                  >
                    {(overview?.currencies ?? []).map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.code} {c.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">單位</label>
                  <input
                    required
                    value={newAssetUnit}
                    onChange={(e) => setNewAssetUnit(e.target.value)}
                    placeholder="股 / 張 / 單位 / 公克"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">名稱</label>
                  <input
                    required
                    value={newAssetName}
                    onChange={(e) => setNewAssetName(e.target.value)}
                    placeholder="元大台灣50"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">券商 / 銀行</label>
                  <input
                    value={newAssetInstitution}
                    onChange={(e) => setNewAssetInstitution(e.target.value)}
                    placeholder="玉山證券 / 台灣銀行"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                </div>
              </div>
              {editingAsset && (
                <label className="flex cursor-pointer items-center gap-2 font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={newAssetArchived}
                    onChange={(e) => setNewAssetArchived(e.target.checked)}
                    className="rounded accent-indigo-600"
                  />
                  封存標的（從目前持股列表隱藏，保留歷史戰績）
                </label>
              )}
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setAssetModalOpen(false)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  {editingAsset ? '儲存修改' : '建立標的'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: Record Trade / Dividend / Split / Rights */}
      {tradeModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">
                記錄投資買賣／配息／拆股／增資
              </h3>
              <button onClick={() => setTradeModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleCreateTrade} className="mt-4 space-y-3.5 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">投資標的</label>
                  <select
                    value={tradeAssetId}
                    onChange={(e) => setTradeAssetId(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  >
                    {(overview?.positions ?? []).map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.symbol} {p.name} ({p.currency})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">交易類型</label>
                  <select
                    value={tradeType}
                    onChange={(e) =>
                      setTradeType(
                        e.target.value as
                          | 'buy'
                          | 'sell'
                          | 'dividend'
                          | 'interest'
                          | 'rebate'
                          | 'split'
                          | 'rights',
                      )
                    }
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  >
                    <option value="buy">買入 / 加碼</option>
                    <option value="sell">賣出 / 減碼</option>
                    <option value="dividend">配息 / 現金股利</option>
                    <option value="rights">現金增資 / 配股</option>
                    <option value="split">股票拆分 (如 1 拆 5)</option>
                    <option value="interest">利息</option>
                    <option value="rebate">手續費折讓</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">日期</label>
                  <input
                    type="date"
                    value={tradeDate}
                    onChange={(e) => setTradeDate(e.target.value)}
                    required
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
                  />
                </div>
                {tradeType === 'split' ? (
                  <div className="col-span-2">
                    <label className="mb-1 block font-medium text-purple-700">
                      拆分倍率（例如 1 拆 5 填 5；股數×5、成本均價÷5）
                    </label>
                    <input
                      type="number"
                      step="any"
                      required
                      value={tradePrice}
                      onChange={(e) => setTradePrice(e.target.value)}
                      placeholder="5"
                      className="w-full rounded-lg border border-purple-300 px-3 py-2 text-sm font-semibold tabular-nums"
                    />
                  </div>
                ) : tradeType === 'buy' || tradeType === 'sell' || tradeType === 'rights' ? (
                  <>
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">數量 (股/克)</label>
                      <input
                        type="number"
                        step="any"
                        required
                        value={tradeQty}
                        onChange={(e) => setTradeQty(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">成交單價</label>
                      <input
                        type="number"
                        step="any"
                        required
                        value={tradePrice}
                        onChange={(e) => setTradePrice(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                      />
                    </div>
                  </>
                ) : (
                  <div className="col-span-2">
                    <label className="mb-1 block font-medium text-slate-600">實收配息／利息金額</label>
                    <input
                      type="number"
                      step="any"
                      required
                      value={tradeTotal}
                      onChange={(e) => setTradeTotal(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold tabular-nums"
                    />
                  </div>
                )}
              </div>

              {(tradeType === 'buy' || tradeType === 'sell' || tradeType === 'rights') && (
                <div className="grid grid-cols-3 gap-3">
                  <div>
                    <label className="mb-1 block font-medium text-slate-600">手續費</label>
                    <input
                      type="number"
                      step="any"
                      value={tradeFee}
                      onChange={(e) => setTradeFee(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-medium text-slate-600">交易稅</label>
                    <input
                      type="number"
                      step="any"
                      value={tradeTax}
                      onChange={(e) => setTradeTax(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-medium text-slate-600">實付／實收總額 (留空自動算)</label>
                    <input
                      type="number"
                      step="any"
                      value={tradeTotal}
                      onChange={(e) => setTradeTotal(e.target.value)}
                      placeholder="自動計算"
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                    />
                  </div>
                </div>
              )}

              {tradeType === 'sell' && (
                <div>
                  <label className="mb-1 block font-medium text-slate-600">賣出結算標籤（選填）</label>
                  <div className="flex flex-wrap gap-1.5">
                    {['獲利了結', '停損', '回本減碼', '換股調整'].map((tag) => (
                      <button
                        type="button"
                        key={tag}
                        onClick={() => setTradeExitTag(tradeExitTag === tag ? '' : tag)}
                        className={`rounded-lg px-2.5 py-1 text-[11px] font-medium ${
                          tradeExitTag === tag
                            ? 'bg-indigo-600 text-white'
                            : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                        }`}
                      >
                        {tag}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {tradeType !== 'split' && (
                <div className="rounded-xl bg-emerald-50/70 p-3">
                  <label className="flex cursor-pointer items-center gap-2 font-medium text-emerald-900">
                    <input
                      type="checkbox"
                      checked={tradeSyncCash}
                      onChange={(e) => setTradeSyncCash(e.target.checked)}
                      className="rounded accent-emerald-600"
                    />
                    自動同步產生銀行交割／配息流水（雙向綁定，系統已自動排除重複計算）
                  </label>
                  {tradeSyncCash && (
                    <AccountCascader
                      accounts={accounts}
                      value={tradeCashAccId}
                      onChange={setTradeCashAccId}
                      allowedTypes={['bank', 'cash']}
                      size="sm"
                      className="mt-2"
                    />
                  )}
                </div>
              )}

              <div>
                <label className="mb-1 block font-medium text-slate-600">備註</label>
                <input
                  value={tradeNote}
                  onChange={(e) => setTradeNote(e.target.value)}
                  placeholder="例如 定期定額、均線加碼、Q4 現金股利"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setTradeModalOpen(false)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  儲存紀錄
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: New Liability */}
      {liabModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">新增房貸／負債</h3>
              <button onClick={() => setLiabModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleCreateLiability} className="mt-4 space-y-3.5 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">貸款名稱</label>
                  <input
                    required
                    value={liabName}
                    onChange={(e) => setLiabName(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">類型</label>
                  <select
                    value={liabType}
                    onChange={(e) => setLiabType(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  >
                    <option value="mortgage">房屋貸款</option>
                    <option value="personal_loan">信用貸款</option>
                    <option value="other">其他負債</option>
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">貸款總額 (TWD)</label>
                  <input
                    type="number"
                    required
                    value={liabPrincipal}
                    onChange={(e) => setLiabPrincipal(e.target.value)}
                    placeholder="10000000"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">目前剩餘本金 (留空同總額)</label>
                  <input
                    type="number"
                    value={liabRemaining}
                    onChange={(e) => setLiabRemaining(e.target.value)}
                    placeholder="同貸款總額"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
                  />
                </div>
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">年利率 (%)</label>
                  <input
                    type="number"
                    step="any"
                    value={liabRate}
                    onChange={(e) => setLiabRate(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">總期數 (月)</label>
                  <input
                    type="number"
                    value={liabMonths}
                    onChange={(e) => setLiabMonths(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">起貸日</label>
                  <input
                    type="date"
                    value={liabStart}
                    onChange={(e) => setLiabStart(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-xs"
                  />
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setLiabModalOpen(false)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700"
                >
                  建立貸款
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: Record Loan Payment */}
      {payModalTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">
                記錄還款 — {payModalTarget.name}
              </h3>
              <button onClick={() => setPayModalTarget(null)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleRecordLoanPayment} className="mt-4 space-y-3.5 text-xs">
              <div className="rounded-xl bg-slate-50 px-3.5 py-2.5 text-slate-600">
                還款將自動拆分：「償還本金」扣減剩餘負債、「利息支出」計入現金流支出！
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">繳款日</label>
                  <input
                    type="date"
                    value={payDate}
                    onChange={(e) => setPayDate(e.target.value)}
                    required
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">償還本金</label>
                  <input
                    type="number"
                    step="any"
                    required
                    value={payPrincipal}
                    onChange={(e) => setPayPrincipal(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-semibold tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">利息支出</label>
                  <input
                    type="number"
                    step="any"
                    required
                    value={payInterest}
                    onChange={(e) => setPayInterest(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-semibold tabular-nums"
                  />
                </div>
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">扣款銀行帳戶</label>
                <AccountCascader
                  accounts={accounts}
                  value={payCashAccId}
                  onChange={setPayCashAccId}
                  allowedTypes={['bank', 'cash']}
                  emptyLabel="（僅更新負債餘額，不扣帳戶流水）"
                  placeholder="（僅更新負債餘額，不扣帳戶流水）"
                  size="sm"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">備註（選填）</label>
                <input
                  value={payNote}
                  onChange={(e) => setPayNote(e.target.value)}
                  placeholder="例如 第 12 期房貸"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setPayModalTarget(null)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  確認記帳還款
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
