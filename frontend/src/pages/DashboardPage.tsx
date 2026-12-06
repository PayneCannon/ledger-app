import { useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  Filter,
  PiggyBank,
  TrendingDown,
  TrendingUp,
  Wallet,
} from 'lucide-react'
import type * as echarts from 'echarts'
import { api, fmtMoney } from '../api'
import { EChartBox } from '../components/EChartBox'
import type { AnalyticsSummary, DrilldownFilter } from '../types'

interface DashboardPageProps {
  onDrilldown: (filter: DrilldownFilter) => void
  refreshKey: number
}

function pad2(n: number) {
  return String(n).padStart(2, '0')
}

function fmtDate(d: Date): string {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
}

const CHART_COLORS = [
  '#4f46e5',
  '#0ea5e9',
  '#10b981',
  '#f59e0b',
  '#f43f5e',
  '#8b5cf6',
  '#14b8a6',
  '#ec4899',
  '#84cc16',
  '#64748b',
  '#ea580c',
  '#06b6d4',
]

export function DashboardPage({ onDrilldown, refreshKey }: DashboardPageProps) {
  const now = new Date()
  const [startDate, setStartDate] = useState(`${now.getFullYear()}-01-01`)
  const [endDate, setEndDate] = useState(fmtDate(now))
  const [activePreset, setActivePreset] = useState<string>('this_year')
  const [excludeAdvances, setExcludeAdvances] = useState(true)
  const [currency, setCurrency] = useState('TWD')
  const [compare, setCompare] = useState('yoy')
  const [granularity, setGranularity] = useState('auto')
  const [breakdownMode, setBreakdownMode] = useState<'expense' | 'income'>('expense')
  const [expandedParent, setExpandedParent] = useState<string | null>(null)

  const [data, setData] = useState<AnalyticsSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    setLoading(true)
    setError(null)
    api
      .getAnalytics({
        start_date: startDate,
        end_date: endDate,
        exclude_advances: excludeAdvances,
        currency,
        compare,
        granularity,
      })
      .then((res) => {
        if (active) setData(res)
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : '載入失敗')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [startDate, endDate, excludeAdvances, currency, compare, granularity, refreshKey])

  const applyPreset = (key: string) => {
    setActivePreset(key)
    const today = new Date()
    const y = today.getFullYear()
    const m = today.getMonth()
    if (key === 'this_month') {
      setStartDate(fmtDate(new Date(y, m, 1)))
      setEndDate(fmtDate(today))
      setCompare('mom')
    } else if (key === 'last_month') {
      setStartDate(fmtDate(new Date(y, m - 1, 1)))
      setEndDate(fmtDate(new Date(y, m, 0)))
      setCompare('mom')
    } else if (key === 'last_3m') {
      setStartDate(fmtDate(new Date(y, m - 2, 1)))
      setEndDate(fmtDate(today))
      setCompare('yoy')
    } else if (key === 'this_year') {
      setStartDate(`${y}-01-01`)
      setEndDate(fmtDate(today))
      setCompare('yoy')
    } else if (key === 'last_year') {
      setStartDate(`${y - 1}-01-01`)
      setEndDate(`${y - 1}-12-31`)
      setCompare('yoy')
    } else if (key === 'last_3y') {
      setStartDate(`${y - 2}-01-01`)
      setEndDate(fmtDate(today))
      setCompare('none')
    } else if (key === 'all_10y') {
      setStartDate(data?.data_bounds.min_date ?? '2016-02-01')
      setEndDate(data?.data_bounds.max_date ?? fmtDate(today))
      setCompare('none')
    }
  }

  const trendOption = useMemo<echarts.EChartsOption>(() => {
    const trend = data?.trend ?? []
    return {
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
      },
      legend: {
        top: 0,
        data: ['收入', '支出', '淨儲蓄'],
      },
      grid: { left: 56, right: 20, top: 40, bottom: 32 },
      xAxis: {
        type: 'category',
        data: trend.map((t) => t.period),
        axisLine: { lineStyle: { color: '#cbd5e1' } },
        axisLabel: { color: '#475569', fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        splitLine: { lineStyle: { color: '#f1f5f9' } },
        axisLabel: {
          color: '#64748b',
          fontSize: 11,
          formatter: (v: number) => (Math.abs(v) >= 10000 ? `${(v / 10000).toFixed(0)}萬` : String(v)),
        },
      },
      series: [
        {
          name: '收入',
          type: 'bar',
          barMaxWidth: 26,
          itemStyle: { color: '#10b981', borderRadius: [4, 4, 0, 0] },
          data: trend.map((t) => t.income),
        },
        {
          name: '支出',
          type: 'bar',
          barMaxWidth: 26,
          itemStyle: { color: '#f43f5e', borderRadius: [4, 4, 0, 0] },
          data: trend.map((t) => t.expense),
        },
        {
          name: '淨儲蓄',
          type: 'line',
          smooth: true,
          symbolSize: 6,
          lineStyle: { width: 2.5, color: '#4f46e5' },
          itemStyle: { color: '#4f46e5' },
          data: trend.map((t) => t.net),
        },
      ],
    }
  }, [data])

  const breakdownList = useMemo(
    () => (breakdownMode === 'expense' ? data?.expense_by_parent ?? [] : data?.income_by_parent ?? []),
    [data, breakdownMode],
  )

  const pieOption = useMemo<echarts.EChartsOption>(() => {
    return {
      color: CHART_COLORS,
      tooltip: {
        trigger: 'item',
        formatter: '{b}<br/>金額：<b>{c}</b> ({d}%)',
      },
      series: [
        {
          name: breakdownMode === 'expense' ? '支出分類' : '收入分類',
          type: 'pie',
          radius: ['46%', '76%'],
          center: ['50%', '50%'],
          avoidLabelOverlap: true,
          itemStyle: { borderRadius: 6, borderColor: '#fff', borderWidth: 2 },
          label: {
            show: true,
            formatter: '{b} {d}%',
            fontSize: 11,
            color: '#334155',
          },
          data: breakdownList
            .filter((item) => item.total > 0)
            .map((item) => ({ name: item.parent_name, value: item.total })),
        },
      ],
    }
  }, [breakdownList, breakdownMode])

  const renderDelta = (pct: number | null | undefined, inverse = false) => {
    if (pct === null || pct === undefined) return <span className="text-xs text-slate-400">無同期資料</span>
    const positive = pct >= 0
    const good = inverse ? !positive : positive
    return (
      <span
        className={`inline-flex items-center gap-0.5 rounded-full px-2 py-0.5 text-xs font-medium tabular-nums ${
          good ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'
        }`}
      >
        {positive ? <ArrowUpRight className="h-3.5 w-3.5" /> : <ArrowDownRight className="h-3.5 w-3.5" />}
        {positive ? '+' : ''}
        {pct.toFixed(1)}%
      </span>
    )
  }

  return (
    <div className="space-y-6">
      {/* Control Toolbar */}
      <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {[
              { key: 'this_month', label: '本月' },
              { key: 'last_month', label: '上月' },
              { key: 'last_3m', label: '近 3 個月' },
              { key: 'this_year', label: '今年' },
              { key: 'last_year', label: '去年' },
              { key: 'last_3y', label: '近 3 年' },
              { key: 'all_10y', label: '全部 10 年' },
            ].map((p) => (
              <button
                key={p.key}
                onClick={() => applyPreset(p.key)}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  activePreset === p.key
                    ? 'bg-indigo-600 text-white shadow-xs'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <input
              type="date"
              value={startDate}
              onChange={(e) => {
                setActivePreset('custom')
                setStartDate(e.target.value)
              }}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-slate-700"
            />
            <span className="text-slate-400">至</span>
            <input
              type="date"
              value={endDate}
              onChange={(e) => {
                setActivePreset('custom')
                setEndDate(e.target.value)
              }}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-slate-700"
            />
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              checked={excludeAdvances}
              onChange={(e) => setExcludeAdvances(e.target.checked)}
              className="h-4 w-4 rounded accent-indigo-600"
            />
            <span>排除歷史代墊收支（「代墊費用」類目）</span>
            {data && excludeAdvances && (data.kpis.excluded_advance_expense > 0 || data.kpis.excluded_advance_income > 0) && (
              <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] text-amber-800">
                已排除 支出 {fmtMoney(data.kpis.excluded_advance_expense, currency)} / 收入{' '}
                {fmtMoney(data.kpis.excluded_advance_income, currency)}
              </span>
            )}
          </label>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <div className="flex items-center gap-1 rounded-lg bg-slate-100 p-0.5">
              {[
                { id: 'yoy', label: '去年同期 YoY' },
                { id: 'mom', label: '前期 MoM' },
                { id: 'none', label: '不比較' },
              ].map((c) => (
                <button
                  key={c.id}
                  onClick={() => setCompare(c.id)}
                  className={`rounded-md px-2.5 py-1 font-medium ${
                    compare === c.id ? 'bg-white text-indigo-700 shadow-xs' : 'text-slate-600'
                  }`}
                >
                  {c.label}
                </button>
              ))}
            </div>

            <select
              value={granularity}
              onChange={(e) => setGranularity(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-slate-700"
            >
              <option value="auto">顆粒度：自動</option>
              <option value="day">按日</option>
              <option value="week">按週</option>
              <option value="month">按月</option>
              <option value="year">按年</option>
            </select>

            <select
              value={currency}
              onChange={(e) => setCurrency(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-slate-700"
            >
              <option value="TWD">幣別：TWD ({data?.currency_counts.TWD ?? 0}筆)</option>
              <option value="CNY">幣別：CNY ({data?.currency_counts.CNY ?? 0}筆)</option>
              <option value="USD">幣別：USD ({data?.currency_counts.USD ?? 0}筆)</option>
              <option value="ALL">幣別：全部（換算 TWD）</option>
            </select>
          </div>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">{error}</div>
      )}

      {data?.warnings && data.warnings.length > 0 && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <div className="space-y-1">
            {data.warnings.map((w, idx) => (
              <div key={idx}>{w}</div>
            ))}
          </div>
        </div>
      )}

      {/* KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>總收入</span>
            <TrendingUp className="h-4 w-4 text-emerald-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
            {loading ? '...' : fmtMoney(data?.kpis.total_income, currency === 'ALL' ? 'TWD' : currency)}
          </div>
          <div className="mt-2 flex items-center justify-between">
            {data?.compare ? renderDelta(data.compare.income_delta_pct, false) : <span />}
            <span className="text-[11px] text-slate-400">
              {data?.compare ? `同期 ${fmtMoney(data.compare.total_income, currency === 'ALL' ? 'TWD' : currency)}` : ''}
            </span>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>真實總支出</span>
            <TrendingDown className="h-4 w-4 text-rose-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
            {loading ? '...' : fmtMoney(data?.kpis.total_expense, currency === 'ALL' ? 'TWD' : currency)}
          </div>
          <div className="mt-2 flex items-center justify-between">
            {data?.compare ? renderDelta(data.compare.expense_delta_pct, true) : <span />}
            <span className="text-[11px] text-slate-400">
              日均 {fmtMoney(data?.kpis.avg_daily_expense, currency === 'ALL' ? 'TWD' : currency)}
            </span>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>淨儲蓄（收入 − 支出）</span>
            <Wallet className="h-4 w-4 text-indigo-500" />
          </div>
          <div
            className={`mt-2 text-2xl font-bold tabular-nums ${
              (data?.kpis.net_savings ?? 0) >= 0 ? 'text-indigo-700' : 'text-rose-600'
            }`}
          >
            {loading ? '...' : fmtMoney(data?.kpis.net_savings, currency === 'ALL' ? 'TWD' : currency)}
          </div>
          <div className="mt-2 flex items-center justify-between">
            {data?.compare ? renderDelta(data.compare.savings_delta_pct, false) : <span />}
            <span className="text-[11px] text-slate-400">共 {data?.kpis.tx_count ?? 0} 筆收支</span>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>儲蓄率</span>
            <PiggyBank className="h-4 w-4 text-teal-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
            {loading ? '...' : `${(data?.kpis.savings_rate ?? 0).toFixed(1)}%`}
          </div>
          <div className="mt-2 text-[11px] text-slate-400">
            {data?.compare
              ? `同期儲蓄率 ${data.compare.savings_rate.toFixed(1)}%（${data.compare.start_date} ~ ${data.compare.end_date}）`
              : `區間共 ${data?.range.span_days ?? 0} 天`}
          </div>
        </div>
      </div>

      {/* Trend Chart */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-slate-900">收支趨勢圖</h2>
            <p className="text-xs text-slate-500">
              區間 {startDate} ～ {endDate}（目前按{' '}
              {data?.range.granularity === 'day'
                ? '日'
                : data?.range.granularity === 'week'
                  ? '週'
                  : data?.range.granularity === 'year'
                    ? '年'
                    : '月'}
              彙總）
            </p>
          </div>
        </div>
        <EChartBox option={trendOption} height={330} />
      </div>

      {/* Category Breakdown & Drill-down */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs lg:col-span-5">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="text-base font-semibold text-slate-900">分類佔比分析</h2>
              <p className="text-xs text-slate-500">點擊圓餅分類即可展開二級明細</p>
            </div>
            <div className="flex rounded-lg bg-slate-100 p-0.5 text-xs">
              <button
                onClick={() => {
                  setBreakdownMode('expense')
                  setExpandedParent(null)
                }}
                className={`rounded-md px-2.5 py-1 font-medium ${
                  breakdownMode === 'expense' ? 'bg-white text-rose-600 shadow-xs' : 'text-slate-600'
                }`}
              >
                支出
              </button>
              <button
                onClick={() => {
                  setBreakdownMode('income')
                  setExpandedParent(null)
                }}
                className={`rounded-md px-2.5 py-1 font-medium ${
                  breakdownMode === 'income' ? 'bg-white text-emerald-600 shadow-xs' : 'text-slate-600'
                }`}
              >
                收入
              </button>
            </div>
          </div>
          {breakdownList.length > 0 ? (
            <EChartBox
              option={pieOption}
              height={320}
              onChartClick={(p) => setExpandedParent((prev) => (prev === p.name ? null : p.name))}
            />
          ) : (
            <div className="flex h-[320px] items-center justify-center text-sm text-slate-400">
              此區間無收支紀錄
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs lg:col-span-7">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-base font-semibold text-slate-900">
              {breakdownMode === 'expense' ? '支出' : '收入'}一級／二級分類排行（可下鑽明細）
            </h2>
            <span className="text-xs text-slate-400">共 {breakdownList.length} 個主分類</span>
          </div>
          <div className="max-h-[340px] space-y-1.5 overflow-y-auto pr-1">
            {breakdownList.map((parent, idx) => {
              const isOpen = expandedParent === parent.parent_name
              const color = CHART_COLORS[idx % CHART_COLORS.length]
              return (
                <div key={parent.parent_name} className="rounded-xl border border-slate-100 bg-slate-50/60">
                  <div
                    onClick={() => setExpandedParent(isOpen ? null : parent.parent_name)}
                    className="flex cursor-pointer items-center justify-between px-3.5 py-2.5 hover:bg-slate-100/70"
                  >
                    <div className="flex items-center gap-2.5">
                      {isOpen ? (
                        <ChevronDown className="h-4 w-4 text-slate-400" />
                      ) : (
                        <ChevronRight className="h-4 w-4 text-slate-400" />
                      )}
                      <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: color }} />
                      <span className="text-sm font-semibold text-slate-800">{parent.parent_name}</span>
                      <span className="text-xs text-slate-400">{parent.count} 筆</span>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-xs font-medium text-slate-500 tabular-nums">{parent.pct.toFixed(1)}%</span>
                      <span className="min-w-[96px] text-right text-sm font-semibold text-slate-900 tabular-nums">
                        {fmtMoney(parent.total, currency === 'ALL' ? 'TWD' : currency)}
                      </span>
                      <button
                        title="下鑽查看此主分類明細"
                        onClick={(e) => {
                          e.stopPropagation()
                          onDrilldown({
                            start_date: startDate,
                            end_date: endDate,
                            parent_category: parent.parent_name,
                            tx_type: breakdownMode,
                            currency,
                            exclude_advances: excludeAdvances,
                          })
                        }}
                        className="rounded-md p-1 text-slate-400 hover:bg-indigo-50 hover:text-indigo-600"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                  {isOpen && (
                    <div className="space-y-1 border-t border-slate-200/70 bg-white px-4 py-2">
                      {parent.children.map((ch) => (
                        <div
                          key={`${ch.category_id}-${ch.name}`}
                          className="flex items-center justify-between py-1 text-xs"
                        >
                          <div className="flex items-center gap-2 text-slate-600">
                            <span>└ {ch.name}</span>
                            <span className="text-slate-400">({ch.count}筆)</span>
                          </div>
                          <div className="flex items-center gap-3">
                            <span className="text-slate-400 tabular-nums">{ch.pct.toFixed(1)}%</span>
                            <span className="min-w-[84px] text-right font-medium text-slate-800 tabular-nums">
                              {fmtMoney(ch.total, currency === 'ALL' ? 'TWD' : currency)}
                            </span>
                            {ch.category_id && (
                              <button
                                onClick={() =>
                                  onDrilldown({
                                    start_date: startDate,
                                    end_date: endDate,
                                    category_id: ch.category_id!,
                                    tx_type: breakdownMode,
                                    currency,
                                    exclude_advances: excludeAdvances,
                                  })
                                }
                                className="inline-flex items-center gap-0.5 rounded bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-700 hover:bg-indigo-100"
                              >
                                <Filter className="h-3 w-3" />
                                明細
                              </button>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      </div>

      {/* Top 10 Largest Expenses */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-base font-semibold text-slate-900">區間前 10 大支出明細</h2>
          <button
            onClick={() =>
              onDrilldown({
                start_date: startDate,
                end_date: endDate,
                tx_type: 'expense',
                currency,
                exclude_advances: excludeAdvances,
              })
            }
            className="text-xs font-medium text-indigo-600 hover:text-indigo-800"
          >
            查看區間全部支出 →
          </button>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-xs text-slate-500">
                <th className="py-2 pr-4 font-medium">日期</th>
                <th className="py-2 pr-4 font-medium">分類</th>
                <th className="py-2 pr-4 font-medium">帳戶</th>
                <th className="py-2 pr-4 font-medium">備註</th>
                <th className="py-2 text-right font-medium">金額</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(data?.top_expenses ?? []).map((tx) => (
                <tr key={tx.id} className="hover:bg-slate-50">
                  <td className="py-2.5 pr-4 text-xs text-slate-500 tabular-nums">
                    {tx.occurred_at.slice(0, 10)}
                  </td>
                  <td className="py-2.5 pr-4">
                    <span className="font-medium text-slate-800">{tx.parent_category}</span>
                    <span className="text-slate-400"> / {tx.category_name}</span>
                  </td>
                  <td className="py-2.5 pr-4 text-xs text-slate-600">{tx.account_name}</td>
                  <td className="max-w-xs truncate py-2.5 pr-4 text-xs text-slate-600">{tx.note || '—'}</td>
                  <td className="py-2.5 text-right font-semibold text-rose-600 tabular-nums">
                    {fmtMoney(tx.amount, tx.currency)}
                  </td>
                </tr>
              ))}
              {(data?.top_expenses ?? []).length === 0 && (
                <tr>
                  <td colSpan={5} className="py-6 text-center text-xs text-slate-400">
                    此區間無支出紀錄
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
