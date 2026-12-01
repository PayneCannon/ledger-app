import { useMemo, useState } from 'react'
import {
  Activity,
  Calculator,
  CalendarClock,
  CheckCircle2,
  Edit3,
  Flag,
  Plus,
  Receipt,
  Trash2,
  X,
} from 'lucide-react'
import type * as echarts from 'echarts'
import { api, fmtMoney } from '../../api'
import { EChartBox } from '../EChartBox'
import type {
  CashflowCalendarMonth,
  FinancialMilestoneItem,
  RecurringExpenseItem,
  RecurringSummary,
  WealthOverview,
} from '../../types'

interface GoalsAndBudgetTabProps {
  recurringExpenses: RecurringExpenseItem[]
  recurringSummary: RecurringSummary | null
  milestones: FinancialMilestoneItem[]
  cashflowCalendar: CashflowCalendarMonth[]
  kpis: WealthOverview['kpis'] | null
  netWorthTwd: number
  estMonthlyPassiveTwd: number
  onSaved: (msg: string) => void
}

const MILESTONE_TYPE_BADGES: Record<string, { label: string; color: string }> = {
  retirement: { label: '退休節點', color: 'bg-indigo-100 text-indigo-800' },
  net_worth: { label: '資產目標', color: 'bg-emerald-100 text-emerald-800' },
  housing: { label: '置產預留', color: 'bg-amber-100 text-amber-800' },
  passive_income: { label: '被動收入', color: 'bg-teal-100 text-teal-800' },
  other: { label: '人生里程碑', color: 'bg-slate-100 text-slate-700' },
}

export function GoalsAndBudgetTab({
  recurringExpenses,
  recurringSummary,
  milestones,
  cashflowCalendar,
  kpis,
  netWorthTwd,
  estMonthlyPassiveTwd,
  onSaved,
}: GoalsAndBudgetTabProps) {
  const calendarChartOption = useMemo<echarts.EChartsOption>(() => {
    const rows = cashflowCalendar ?? []
    return {
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        formatter: (params: unknown) => {
          const list = Array.isArray(params) ? params : []
          if (list.length === 0) return ''
          const idx = (list[0] as { dataIndex?: number }).dataIndex ?? 0
          const row = rows[idx]
          if (!row) return ''
          const lines = [
            `<div style="font-weight:700;margin-bottom:4px">${row.month} 預估現金流</div>`,
            `定存領息：<b>NT$${Math.round(row.deposit_interest_twd).toLocaleString()}</b>`,
            `預估股息：<b>NT$${Math.round(row.est_dividend_twd).toLocaleString()}</b>`,
            `合計被動：<b>NT$${Math.round(row.total_passive_twd).toLocaleString()}</b>`,
          ]
          if (row.maturing_principal_twd > 0) {
            lines.push(
              `<div style="margin-top:4px;border-top:1px solid #e2e8f0;padding-top:4px">到期定存本金 (${row.maturing_count}張)：<b>NT$${Math.round(row.maturing_principal_twd).toLocaleString()}</b></div>`,
            )
          }
          if (row.dividend_items.length > 0) {
            lines.push(`<div style="color:#475569;font-size:11px">配息預估：${row.dividend_items.join('、')}</div>`)
          }
          return lines.join('<br/>')
        },
      },
      legend: { top: 0, data: ['定存到期息', '預估股息', '到期定存本金(右軸)'] },
      grid: { left: 56, right: 64, top: 38, bottom: 28 },
      xAxis: {
        type: 'category',
        data: rows.map((r) => r.label),
        axisLabel: { color: '#64748b', fontSize: 11 },
      },
      yAxis: [
        {
          type: 'value',
          name: '息收(元)',
          nameTextStyle: { color: '#64748b', fontSize: 10 },
          splitLine: { lineStyle: { color: '#f1f5f9' } },
          axisLabel: {
            color: '#64748b',
            fontSize: 10,
            formatter: (v: number) => (v >= 10000 ? `${(v / 10000).toFixed(1)}萬` : String(v)),
          },
        },
        {
          type: 'value',
          name: '到期本金',
          nameTextStyle: { color: '#d97706', fontSize: 10 },
          splitLine: { show: false },
          axisLabel: {
            color: '#d97706',
            fontSize: 10,
            formatter: (v: number) => (v >= 10000 ? `${(v / 10000).toFixed(0)}萬` : String(v)),
          },
        },
      ],
      series: [
        {
          name: '定存到期息',
          type: 'bar',
          stack: 'passive',
          barMaxWidth: 26,
          itemStyle: { color: '#10b981', borderRadius: [0, 0, 0, 0] },
          data: rows.map((r) => r.deposit_interest_twd),
        },
        {
          name: '預估股息',
          type: 'bar',
          stack: 'passive',
          barMaxWidth: 26,
          itemStyle: { color: '#4f46e5', borderRadius: [4, 4, 0, 0] },
          data: rows.map((r) => r.est_dividend_twd),
        },
        {
          name: '到期定存本金(右軸)',
          type: 'line',
          yAxisIndex: 1,
          smooth: false,
          symbol: 'circle',
          symbolSize: 7,
          lineStyle: { color: '#f59e0b', width: 2, type: 'dashed' },
          itemStyle: { color: '#f59e0b' },
          data: rows.map((r) => r.maturing_principal_twd),
        },
      ],
    }
  }, [cashflowCalendar])

  const calTotals = useMemo(() => {
    const depInt = cashflowCalendar.reduce((s, r) => s + r.deposit_interest_twd, 0)
    const divEst = cashflowCalendar.reduce((s, r) => s + r.est_dividend_twd, 0)
    const matPrin = cashflowCalendar.reduce((s, r) => s + r.maturing_principal_twd, 0)
    const matCnt = cashflowCalendar.reduce((s, r) => s + r.maturing_count, 0)
    return { depInt, divEst, totalPassive: depInt + divEst, matPrin, matCnt }
  }, [cashflowCalendar])
  // Interactive Retirement & Dividend Planner (from 養老思考)
  const [monthlyNeed, setMonthlyNeed] = useState('15000')
  const [divPerShareMonthly, setDivPerShareMonthly] = useState('0.1')
  const [targetSharePrice, setTargetSharePrice] = useState('30')
  const [monthlySaveStock, setMonthlySaveStock] = useState('30000')
  const [housingReserve, setHousingReserve] = useState('3000000')

  const retirementCalc = useMemo(() => {
    const need = Math.max(0, parseFloat(monthlyNeed) || 0)
    const dps = Math.max(0.001, parseFloat(divPerShareMonthly) || 0.1)
    const price = Math.max(1, parseFloat(targetSharePrice) || 30)
    const saveMonthly = Math.max(1, parseFloat(monthlySaveStock) || 30000)
    const reserve = Math.max(0, parseFloat(housingReserve) || 0)

    const yearlyNeed = need * 12
    const lotsNeeded = need / dps / 1000 // 張數
    const stockCapitalNeeded = lotsNeeded * 1000 * price
    const yieldPct = ((dps * 12) / price) * 100
    const yearsToStockGoal = stockCapitalNeeded / (saveMonthly * 12)
    const totalTargetWithReserve = stockCapitalNeeded + reserve
    const gapTotal = Math.max(0, totalTargetWithReserve - netWorthTwd)
    const yearsRemainingAtCurrent = gapTotal / (saveMonthly * 12)

    return {
      yearlyNeed,
      lotsNeeded,
      stockCapitalNeeded,
      yieldPct,
      yearsToStockGoal,
      totalTargetWithReserve,
      gapTotal,
      yearsRemainingAtCurrent,
      coveragePct: totalTargetWithReserve > 0 ? Math.min(100, (netWorthTwd / totalTargetWithReserve) * 100) : 0,
    }
  }, [monthlyNeed, divPerShareMonthly, targetSharePrice, monthlySaveStock, housingReserve, netWorthTwd])

  // Recurring Expense Modal
  const [recModalOpen, setRecModalOpen] = useState(false)
  const [editingRec, setEditingRec] = useState<RecurringExpenseItem | null>(null)
  const [recName, setRecName] = useState('')
  const [recAmount, setRecAmount] = useState('')
  const [recCycle, setRecCycle] = useState<'monthly' | 'yearly'>('monthly')
  const [recTier, setRecTier] = useState<'essential' | 'discretionary'>('essential')
  const [recActive, setRecActive] = useState(true)
  const [recNote, setRecNote] = useState('')

  // Milestone Modal
  const [msModalOpen, setMsModalOpen] = useState(false)
  const [editingMs, setEditingMs] = useState<FinancialMilestoneItem | null>(null)
  const [msYear, setMsYear] = useState('2033')
  const [msAge, setMsAge] = useState('52')
  const [msTitle, setMsTitle] = useState('')
  const [msType, setMsType] = useState<'retirement' | 'net_worth' | 'housing' | 'passive_income' | 'other'>('retirement')
  const [msTargetNw, setMsTargetNw] = useState('')
  const [msTargetPassive, setMsTargetPassive] = useState('')
  const [msServiceYrs, setMsServiceYrs] = useState('')
  const [msNote, setMsNote] = useState('')

  const openNewRec = () => {
    setEditingRec(null)
    setRecName('')
    setRecAmount('')
    setRecCycle('monthly')
    setRecTier('essential')
    setRecActive(true)
    setRecNote('')
    setRecModalOpen(true)
  }

  const openEditRec = (item: RecurringExpenseItem) => {
    setEditingRec(item)
    setRecName(item.name)
    setRecAmount(String(item.amount))
    setRecCycle(item.billing_cycle)
    setRecTier(item.expense_tier)
    setRecActive(item.is_active)
    setRecNote(item.note)
    setRecModalOpen(true)
  }

  const handleSaveRec = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      const payload = {
        name: recName.trim(),
        amount: parseFloat(recAmount) || 0,
        currency: 'TWD',
        billing_cycle: recCycle,
        expense_tier: recTier,
        is_active: recActive,
        note: recNote.trim() || null,
      }
      if (editingRec) {
        await api.updateRecurringExpense(editingRec.id, payload)
        onSaved(`已更新固定開支「${recName.trim()}」`)
      } else {
        await api.createRecurringExpense(payload)
        onSaved(`已新增固定開支「${recName.trim()}」`)
      }
      setRecModalOpen(false)
    } catch (err) {
      alert(err instanceof Error ? err.message : '儲存失敗')
    }
  }

  const openNewMs = () => {
    setEditingMs(null)
    setMsYear('2028')
    setMsAge('47')
    setMsTitle('')
    setMsType('net_worth')
    setMsTargetNw('')
    setMsTargetPassive('')
    setMsServiceYrs('')
    setMsNote('')
    setMsModalOpen(true)
  }

  const openEditMs = (m: FinancialMilestoneItem) => {
    setEditingMs(m)
    setMsYear(String(m.target_year))
    setMsAge(m.target_age != null ? String(m.target_age) : '')
    setMsTitle(m.title)
    setMsType(m.milestone_type)
    setMsTargetNw(m.target_net_worth != null ? String(m.target_net_worth) : '')
    setMsTargetPassive(m.target_passive_monthly != null ? String(m.target_passive_monthly) : '')
    setMsServiceYrs(m.service_years != null ? String(m.service_years) : '')
    setMsNote(m.note)
    setMsModalOpen(true)
  }

  const handleSaveMs = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      const payload = {
        target_year: parseInt(msYear, 10) || 2030,
        target_age: msAge ? parseInt(msAge, 10) : null,
        title: msTitle.trim(),
        milestone_type: msType,
        target_net_worth: msTargetNw ? parseFloat(msTargetNw) : null,
        target_passive_monthly: msTargetPassive ? parseFloat(msTargetPassive) : null,
        service_years: msServiceYrs ? parseInt(msServiceYrs, 10) : null,
        note: msNote.trim() || null,
      }
      if (editingMs) {
        await api.updateMilestone(editingMs.id, payload)
        onSaved(`已更新里程碑「${msTitle.trim()}」`)
      } else {
        await api.createMilestone(payload)
        onSaved(`已新增里程碑「${msTitle.trim()}」`)
      }
      setMsModalOpen(false)
    } catch (err) {
      alert(err instanceof Error ? err.message : '儲存失敗')
    }
  }

  return (
    <div className="space-y-6 p-5">
      {/* Section 0: Cash-Flow Health & Rolling 12-Month Passive Cashflow Calendar */}
      <div className="rounded-2xl border border-emerald-200/80 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-emerald-600 text-white">
              <Activity className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900">
                被動現金流健康度 ＆ 未來 12 個月領息／定存到期日曆
              </h3>
              <p className="text-xs text-slate-500">
                檢視被動收入對生活費的覆蓋比例、生息資產效率，以及每月預計回流的定存息、股息與到期本金
              </p>
            </div>
          </div>
          <div className="text-xs text-slate-500 tabular-nums">
            未來 12 月預估息收 <b className="text-emerald-700">{fmtMoney(calTotals.totalPassive)}</b>
            {calTotals.matCnt > 0 && (
              <>
                {' '}· 到期定存 <b className="text-amber-700">{calTotals.matCnt} 張 ({fmtMoney(calTotals.matPrin)})</b>
              </>
            )}
          </div>
        </div>

        {/* 3 Cashflow Health KPI Cards */}
        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3 text-xs">
          <div className="rounded-xl border border-emerald-100 bg-emerald-50/40 p-3.5">
            <div className="flex items-center justify-between text-[11px] font-medium text-emerald-800">
              <span>基本必要開銷覆蓋率</span>
              <span className="text-base font-bold tabular-nums">
                {(kpis?.essential_coverage_pct ?? 0).toFixed(1)}%
              </span>
            </div>
            <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-emerald-100">
              <div
                className="h-full rounded-full bg-emerald-500"
                style={{ width: `${Math.min(100, kpis?.essential_coverage_pct ?? 0)}%` }}
              />
            </div>
            <div className="mt-1.5 text-[11px] text-slate-600 tabular-nums">
              預估月被動 {fmtMoney(estMonthlyPassiveTwd)} ÷ 月必要開支 {fmtMoney(recurringSummary?.monthly_essential_twd)}
            </div>
          </div>

          <div className="rounded-xl border border-indigo-100 bg-indigo-50/40 p-3.5">
            <div className="flex items-center justify-between text-[11px] font-medium text-indigo-800">
              <span>真實月均花費覆蓋率</span>
              <span className="text-base font-bold tabular-nums">
                {(kpis?.actual_coverage_pct ?? 0).toFixed(1)}%
              </span>
            </div>
            <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-indigo-100">
              <div
                className="h-full rounded-full bg-indigo-500"
                style={{ width: `${Math.min(100, kpis?.actual_coverage_pct ?? 0)}%` }}
              />
            </div>
            <div className="mt-1.5 text-[11px] text-slate-600 tabular-nums">
              預估月被動 {fmtMoney(estMonthlyPassiveTwd)} ÷ 近一年月均實支 {fmtMoney(kpis?.avg_monthly_expense_twd)}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
            <div className="flex items-center justify-between text-[11px] font-medium text-slate-700">
              <span>生息／成長資產效率</span>
              <span className="text-base font-bold text-slate-900 tabular-nums">
                {(kpis?.earning_asset_ratio_pct ?? 0).toFixed(1)}%
              </span>
            </div>
            <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-slate-200">
              <div
                className="h-full rounded-full bg-teal-500"
                style={{ width: `${Math.min(100, kpis?.earning_asset_ratio_pct ?? 0)}%` }}
              />
            </div>
            <div className="mt-1.5 text-[11px] text-slate-600 tabular-nums">
              活存與現鈔緩衝 {fmtMoney(kpis?.idle_cash_twd)}
              {(kpis?.maturing_90d_count ?? 0) > 0 && (
                <> · 近90天到期 {fmtMoney(kpis?.maturing_90d_principal_twd)}</>
              )}
            </div>
          </div>
        </div>

        {/* 12-Month Projected Cashflow Chart */}
        <div className="mt-4">
          <EChartBox option={calendarChartOption} height={250} />
        </div>
      </div>

      {/* Section 1: Interactive Retirement & Dividend Planner (養老思考) */}
      <div className="rounded-2xl border border-indigo-200/80 bg-gradient-to-br from-indigo-50/60 via-white to-emerald-50/40 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-indigo-600 text-white">
              <Calculator className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900">
                養老配息與置產推演計算機（整合原《養老思考》）
              </h3>
              <p className="text-xs text-slate-500">
                即時調整生活費、配息假設與預留購屋定存，自動對照你目前的總淨值 {fmtMoney(netWorthTwd)}
              </p>
            </div>
          </div>
          <div className="rounded-xl bg-white px-3 py-1.5 text-xs shadow-xs ring-1 ring-slate-200">
            預估目前月被動收入：<b className="text-emerald-700">{fmtMoney(estMonthlyPassiveTwd)}</b> / 月
          </div>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-5 text-xs">
          <label className="rounded-xl border border-slate-200 bg-white p-2.5">
            <span className="block text-[11px] text-slate-500">每月生活費目標</span>
            <input
              type="number"
              value={monthlyNeed}
              onChange={(e) => setMonthlyNeed(e.target.value)}
              className="mt-1 w-full text-sm font-bold text-slate-900 tabular-nums focus:outline-none"
            />
          </label>
          <label className="rounded-xl border border-slate-200 bg-white p-2.5">
            <span className="block text-[11px] text-slate-500">每股月配息假設</span>
            <input
              type="number"
              step="0.01"
              value={divPerShareMonthly}
              onChange={(e) => setDivPerShareMonthly(e.target.value)}
              className="mt-1 w-full text-sm font-bold text-slate-900 tabular-nums focus:outline-none"
            />
          </label>
          <label className="rounded-xl border border-slate-200 bg-white p-2.5">
            <span className="block text-[11px] text-slate-500">存股均價 (元)</span>
            <input
              type="number"
              step="any"
              value={targetSharePrice}
              onChange={(e) => setTargetSharePrice(e.target.value)}
              className="mt-1 w-full text-sm font-bold text-slate-900 tabular-nums focus:outline-none"
            />
          </label>
          <label className="rounded-xl border border-slate-200 bg-white p-2.5">
            <span className="block text-[11px] text-slate-500">每月可存金額</span>
            <input
              type="number"
              value={monthlySaveStock}
              onChange={(e) => setMonthlySaveStock(e.target.value)}
              className="mt-1 w-full text-sm font-bold text-slate-900 tabular-nums focus:outline-none"
            />
          </label>
          <label className="rounded-xl border border-slate-200 bg-white p-2.5">
            <span className="block text-[11px] text-slate-500">預留購屋/安全定存</span>
            <input
              type="number"
              value={housingReserve}
              onChange={(e) => setHousingReserve(e.target.value)}
              className="mt-1 w-full text-sm font-bold text-slate-900 tabular-nums focus:outline-none"
            />
          </label>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-4 text-xs">
          <div className="rounded-xl bg-white/90 p-3 ring-1 ring-slate-200/80">
            <div className="text-[11px] text-slate-500">存股目標（年領 {fmtMoney(retirementCalc.yearlyNeed)}）</div>
            <div className="mt-1 text-lg font-bold text-indigo-700 tabular-nums">
              {retirementCalc.lotsNeeded.toFixed(0)} 張 · {fmtMoney(retirementCalc.stockCapitalNeeded)}
            </div>
            <div className="text-[11px] text-slate-400">
              相當年化配息率 {retirementCalc.yieldPct.toFixed(1)}%
            </div>
          </div>

          <div className="rounded-xl bg-white/90 p-3 ring-1 ring-slate-200/80">
            <div className="text-[11px] text-slate-500">含預留定存總目標</div>
            <div className="mt-1 text-lg font-bold text-slate-900 tabular-nums">
              {fmtMoney(retirementCalc.totalTargetWithReserve)}
            </div>
            <div className="text-[11px] text-slate-400">
              存股本金 ＋ 預留 {fmtMoney(parseFloat(housingReserve) || 0)}
            </div>
          </div>

          <div className="rounded-xl bg-white/90 p-3 ring-1 ring-slate-200/80">
            <div className="text-[11px] text-slate-500">目前總淨值覆蓋率</div>
            <div className="mt-1 text-lg font-bold text-emerald-700 tabular-nums">
              {retirementCalc.coveragePct.toFixed(1)}%
            </div>
            <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
              <div
                className="h-full rounded-full bg-emerald-500"
                style={{ width: `${Math.min(100, retirementCalc.coveragePct)}%` }}
              />
            </div>
          </div>

          <div className="rounded-xl bg-white/90 p-3 ring-1 ring-slate-200/80">
            <div className="text-[11px] text-slate-500">距離總目標預估年數</div>
            <div className="mt-1 text-lg font-bold text-slate-900 tabular-nums">
              {retirementCalc.gapTotal <= 0 ? (
                <span className="inline-flex items-center gap-1 text-emerald-700">
                  <CheckCircle2 className="h-4 w-4" /> 已達標！
                </span>
              ) : (
                `約 ${retirementCalc.yearsRemainingAtCurrent.toFixed(1)} 年`
              )}
            </div>
            <div className="text-[11px] text-slate-400">
              {retirementCalc.gapTotal > 0
                ? `尚差 ${fmtMoney(retirementCalc.gapTotal)}`
                : `從零存股需 ${retirementCalc.yearsToStockGoal.toFixed(1)} 年`}
            </div>
          </div>
        </div>
      </div>

      {/* Section 2: Retirement & Age Milestones Roadmap */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-slate-100">
          <div className="flex items-center gap-2">
            <Flag className="h-4 w-4 text-indigo-600" />
            <div>
              <h3 className="text-sm font-bold text-slate-900">
                人生階段與退休里程碑時間軸（2026–2039）
              </h3>
              <p className="text-xs text-slate-500">
                追蹤年度資產目標與關鍵退休節點（展期退／減額退／全額月退）
              </p>
            </div>
          </div>
          <button
            onClick={openNewMs}
            className="inline-flex items-center gap-1 rounded-xl bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
          >
            <Plus className="h-3.5 w-3.5" />
            新增里程碑
          </button>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
          {milestones.map((m) => {
            const badge = MILESTONE_TYPE_BADGES[m.milestone_type] ?? MILESTONE_TYPE_BADGES.other
            return (
              <div
                key={m.id}
                className="flex flex-col justify-between rounded-xl border border-slate-200 bg-slate-50/50 p-4"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="rounded-lg bg-slate-900 px-2 py-0.5 text-xs font-bold text-white tabular-nums">
                        {m.target_year} (民國{m.roc_year})
                      </span>
                      {m.target_age != null && (
                        <span className="rounded-lg bg-white px-2 py-0.5 text-xs font-semibold text-slate-700 ring-1 ring-slate-200">
                          {m.target_age} 歲
                        </span>
                      )}
                      <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${badge.color}`}>
                        {badge.label}
                      </span>
                    </div>
                    <div className="flex items-center gap-0.5">
                      <button
                        onClick={() => openEditMs(m)}
                        className="rounded p-1 text-slate-400 hover:bg-white hover:text-slate-700"
                      >
                        <Edit3 className="h-3.5 w-3.5" />
                      </button>
                      <button
                        onClick={async () => {
                          if (!confirm(`確定刪除里程碑「${m.title}」？`)) return
                          await api.deleteMilestone(m.id)
                          onSaved(`已刪除里程碑「${m.title}」`)
                        }}
                        className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  <div className="mt-2 text-sm font-bold text-slate-900">{m.title}</div>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                    <span className="inline-flex items-center gap-1">
                      <CalendarClock className="h-3 w-3" />
                      {m.years_left > 0 ? `還有 ${m.years_left} 年` : m.years_left === 0 ? '就是今年' : `已過 ${Math.abs(m.years_left)} 年`}
                    </span>
                    {m.service_years != null && <span>· 年資 {m.service_years} 年</span>}
                  </div>
                  {m.note && <div className="mt-1.5 text-xs text-slate-500">{m.note}</div>}
                </div>

                {m.target_net_worth != null && m.target_net_worth > 0 && (
                  <div className="mt-3 border-t border-slate-200/70 pt-2.5 text-xs">
                    <div className="flex justify-between">
                      <span className="text-slate-500">目標 {fmtMoney(m.target_net_worth)}</span>
                      <span className="font-bold text-indigo-700 tabular-nums">
                        {m.net_worth_progress_pct ?? 0}%
                      </span>
                    </div>
                    <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                      <div
                        className={`h-full rounded-full ${
                          (m.net_worth_progress_pct ?? 0) >= 100 ? 'bg-emerald-500' : 'bg-indigo-600'
                        }`}
                        style={{ width: `${Math.min(100, m.net_worth_progress_pct ?? 0)}%` }}
                      />
                    </div>
                    {m.net_worth_gap_twd != null && m.net_worth_gap_twd > 0 && (
                      <div className="mt-1 text-[11px] text-slate-400 tabular-nums">
                        尚差 {fmtMoney(m.net_worth_gap_twd)}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })}
          {milestones.length === 0 && (
            <div className="col-span-full py-8 text-center text-xs text-slate-400">
              尚未建立財務里程碑，點擊右上角新增你的年度資產與退休節點！
            </div>
          )}
        </div>
      </div>

      {/* Section 3: Fixed Recurring Expenses & Annual Budget Baseline (必要開支 + 總total左欄) */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-slate-100">
          <div className="flex items-center gap-2">
            <Receipt className="h-4 w-4 text-indigo-600" />
            <div>
              <h3 className="text-sm font-bold text-slate-900">
                固定開支、訂閱清單與年度預算基準
              </h3>
              <p className="text-xs text-slate-500">
                整合原《必要開支》與《撲滿》日常開銷表，自動換算年預算並與近 12 個月實際花費對照
              </p>
            </div>
          </div>
          <button
            onClick={openNewRec}
            className="inline-flex items-center gap-1 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
          >
            <Plus className="h-3.5 w-3.5" />
            新增開支 / 訂閱
          </button>
        </div>

        {/* Budget vs Actual Summary Strip */}
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-4 text-xs">
          <div className="rounded-xl bg-slate-50 p-3">
            <div className="text-[11px] text-slate-500">必要生活開銷基準</div>
            <div className="mt-1 text-lg font-bold text-slate-900 tabular-nums">
              {fmtMoney(recurringSummary?.monthly_essential_twd)}
              <span className="text-xs font-normal text-slate-400"> / 月</span>
            </div>
            <div className="text-[11px] text-slate-400">
              年計 {fmtMoney(recurringSummary?.yearly_essential_twd)}
            </div>
          </div>
          <div className="rounded-xl bg-slate-50 p-3">
            <div className="text-[11px] text-slate-500">旅行與奢侈金預算</div>
            <div className="mt-1 text-lg font-bold text-amber-700 tabular-nums">
              {fmtMoney(recurringSummary?.yearly_discretionary_twd)}
              <span className="text-xs font-normal text-slate-400"> / 年</span>
            </div>
            <div className="text-[11px] text-slate-400">
              月均 {fmtMoney(recurringSummary?.monthly_discretionary_twd)}
            </div>
          </div>
          <div className="rounded-xl bg-indigo-50/60 p-3">
            <div className="text-[11px] text-indigo-700">年度總預算 (必要＋奢侈)</div>
            <div className="mt-1 text-lg font-bold text-indigo-900 tabular-nums">
              {fmtMoney(recurringSummary?.yearly_total_budget_twd)}
            </div>
            <div className="text-[11px] text-indigo-600/80">
              月均 {fmtMoney(recurringSummary?.monthly_total_budget_twd)}
            </div>
          </div>
          <div className="rounded-xl bg-slate-50 p-3">
            <div className="text-[11px] text-slate-500">近 12 個月帳本真實支出</div>
            <div className="mt-1 text-lg font-bold text-slate-900 tabular-nums">
              {fmtMoney(recurringSummary?.actual_trailing_12m_twd)}
            </div>
            <div
              className={`text-[11px] font-medium ${
                (recurringSummary?.budget_vs_actual_diff_twd ?? 0) >= 0 ? 'text-emerald-600' : 'text-rose-600'
              }`}
            >
              {(recurringSummary?.budget_vs_actual_diff_twd ?? 0) >= 0
                ? `低於預算 ${fmtMoney(recurringSummary?.budget_vs_actual_diff_twd)}`
                : `超出預算 ${fmtMoney(Math.abs(recurringSummary?.budget_vs_actual_diff_twd ?? 0))}`}
            </div>
          </div>
        </div>

        {/* Recurring Table */}
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 text-slate-500">
              <tr>
                <th className="py-2 pr-3 font-medium">項目名稱</th>
                <th className="py-2 pr-3 font-medium">層級</th>
                <th className="py-2 pr-3 font-medium">週期</th>
                <th className="py-2 pr-3 text-right font-medium">單期金額</th>
                <th className="py-2 pr-3 text-right font-medium">換算月均</th>
                <th className="py-2 pr-3 text-right font-medium">換算年費</th>
                <th className="py-2 pr-3 font-medium">備註</th>
                <th className="py-2 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {recurringExpenses.map((r) => (
                <tr key={r.id} className={`hover:bg-slate-50 ${!r.is_active ? 'opacity-50' : ''}`}>
                  <td className="py-2 pr-3 font-semibold text-slate-900">
                    {r.name}
                    {!r.is_active && (
                      <span className="ml-1.5 rounded bg-slate-200 px-1.5 py-0.5 text-[10px] text-slate-600">
                        已停用
                      </span>
                    )}
                  </td>
                  <td className="py-2 pr-3">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                        r.expense_tier === 'discretionary'
                          ? 'bg-amber-50 text-amber-800'
                          : 'bg-sky-50 text-sky-700'
                      }`}
                    >
                      {r.expense_tier === 'discretionary' ? '旅行/奢侈金' : '必要開支'}
                    </span>
                  </td>
                  <td className="py-2 pr-3 text-slate-500">
                    {r.billing_cycle === 'yearly' ? '年繳' : '月繳'}
                  </td>
                  <td className="py-2 pr-3 text-right tabular-nums">
                    {r.amount > 0 ? fmtMoney(r.amount, r.currency) : <span className="text-slate-400">待補金額</span>}
                  </td>
                  <td className="py-2 pr-3 text-right font-medium text-slate-700 tabular-nums">
                    {fmtMoney(r.monthly_twd)}
                  </td>
                  <td className="py-2 pr-3 text-right font-semibold text-slate-900 tabular-nums">
                    {fmtMoney(r.yearly_twd)}
                  </td>
                  <td className="py-2 pr-3 text-slate-500">{r.note || '—'}</td>
                  <td className="whitespace-nowrap py-2 text-right">
                    <button
                      onClick={() => openEditRec(r)}
                      className="mr-1 rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                    >
                      <Edit3 className="h-3.5 w-3.5" />
                    </button>
                    <button
                      onClick={async () => {
                        if (!confirm(`確定刪除「${r.name}」？`)) return
                        await api.deleteRecurringExpense(r.id)
                        onSaved(`已刪除固定開支「${r.name}」`)
                      }}
                      className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Modal: Recurring Expense */}
      {recModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">
                {editingRec ? '編輯固定開支／訂閱' : '新增固定開支／訂閱'}
              </h3>
              <button onClick={() => setRecModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleSaveRec} className="mt-4 space-y-3.5 text-xs">
              <div>
                <label className="mb-1 block font-medium text-slate-600">項目名稱</label>
                <input
                  required
                  value={recName}
                  onChange={(e) => setRecName(e.target.value)}
                  placeholder="例如 YouTube、健身房、家用、2026旅行預算"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">金額 (TWD)</label>
                  <input
                    type="number"
                    step="any"
                    required
                    value={recAmount}
                    onChange={(e) => setRecAmount(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs font-semibold tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">週期</label>
                  <select
                    value={recCycle}
                    onChange={(e) => setRecCycle(e.target.value as 'monthly' | 'yearly')}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
                  >
                    <option value="monthly">每月</option>
                    <option value="yearly">每年</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">預算層級</label>
                  <select
                    value={recTier}
                    onChange={(e) => setRecTier(e.target.value as 'essential' | 'discretionary')}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs"
                  >
                    <option value="essential">必要開支</option>
                    <option value="discretionary">旅行/奢侈金</option>
                  </select>
                </div>
              </div>
              <label className="flex cursor-pointer items-center gap-2 font-medium text-slate-700">
                <input
                  type="checkbox"
                  checked={recActive}
                  onChange={(e) => setRecActive(e.target.checked)}
                  className="rounded accent-indigo-600"
                />
                計入目前年度預算（取消勾選代表已退訂）
              </label>
              <div>
                <label className="mb-1 block font-medium text-slate-600">備註</label>
                <input
                  value={recNote}
                  onChange={(e) => setRecNote(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setRecModalOpen(false)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  儲存
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: Milestone */}
      {msModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">
                {editingMs ? '編輯財務里程碑' : '新增財務／退休里程碑'}
              </h3>
              <button onClick={() => setMsModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleSaveMs} className="mt-4 space-y-3.5 text-xs">
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">西元年份</label>
                  <input
                    type="number"
                    required
                    value={msYear}
                    onChange={(e) => setMsYear(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">年齡 (選填)</label>
                  <input
                    type="number"
                    value={msAge}
                    onChange={(e) => setMsAge(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">類型</label>
                  <select
                    value={msType}
                    onChange={(e) =>
                      setMsType(
                        e.target.value as 'retirement' | 'net_worth' | 'housing' | 'passive_income' | 'other',
                      )
                    }
                    className="w-full rounded-lg border border-slate-300 px-2 py-2 text-xs"
                  >
                    <option value="retirement">退休節點</option>
                    <option value="net_worth">資產目標</option>
                    <option value="housing">置產預留</option>
                    <option value="passive_income">被動收入</option>
                    <option value="other">其他</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">里程碑名稱</label>
                <input
                  required
                  value={msTitle}
                  onChange={(e) => setMsTitle(e.target.value)}
                  placeholder="例如 展期/一次退、資產突破 1000 萬"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600">目標總資產 (元)</label>
                  <input
                    type="number"
                    value={msTargetNw}
                    onChange={(e) => setMsTargetNw(e.target.value)}
                    placeholder="10400000"
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">目標月配息</label>
                  <input
                    type="number"
                    value={msTargetPassive}
                    onChange={(e) => setMsTargetPassive(e.target.value)}
                    placeholder="15000"
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600">年資 (選填)</label>
                  <input
                    type="number"
                    value={msServiceYrs}
                    onChange={(e) => setMsServiceYrs(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs tabular-nums"
                  />
                </div>
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">備註</label>
                <input
                  value={msNote}
                  onChange={(e) => setMsNote(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setMsModalOpen(false)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  儲存
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
