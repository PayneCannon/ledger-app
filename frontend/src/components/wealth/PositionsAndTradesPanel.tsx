import { Fragment, useMemo, useState } from 'react'
import {
  ArrowDown,
  ArrowUp,
  Award,
  Calendar,
  ChevronDown,
  ChevronRight,
  Edit3,
  Link2,
  Plus,
  Settings2,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import { api, fmtMoney } from '../../api'
import type {
  AssetPosition,
  AssetTradeItem,
  CashIncomeEventItem,
  RealizedEventItem,
  RealizedSummary,
  WealthStrategyConfig,
} from '../../types'

export const COLOR_BADGE_MAP: Record<string, { label: string; cls: string }> = {
  indigo: { label: '靛藍', cls: 'bg-indigo-50 text-indigo-700' },
  sky: { label: '天藍', cls: 'bg-sky-50 text-sky-700' },
  amber: { label: '琥珀', cls: 'bg-amber-50 text-amber-800' },
  emerald: { label: '翠綠', cls: 'bg-emerald-50 text-emerald-700' },
  yellow: { label: '金黃', cls: 'bg-yellow-50 text-yellow-800' },
  purple: { label: '紫羅蘭', cls: 'bg-purple-50 text-purple-700' },
  rose: { label: '玫瑰紅', cls: 'bg-rose-50 text-rose-700' },
  teal: { label: '青綠', cls: 'bg-teal-50 text-teal-700' },
  slate: { label: '石墨灰', cls: 'bg-slate-100 text-slate-700' },
}

export const ASSET_CLASS_OPTIONS: { id: string; label: string; defaultUnit: string }[] = [
  { id: 'stock', label: '股票 / ETF', defaultUnit: '股' },
  { id: 'bond', label: '債券', defaultUnit: '張' },
  { id: 'fund', label: '基金', defaultUnit: '單位' },
  { id: 'gold', label: '黃金存摺', defaultUnit: '公克' },
  { id: 'fx', label: '外幣部位', defaultUnit: '元' },
  { id: 'other', label: '其他理財', defaultUnit: '單位' },
]

const STRATEGY_QUICK_PRESETS: WealthStrategyConfig[] = [
  { id: 'bond', label: '債券', color: 'purple', asset_class: 'bond', default_unit: '張', is_active: true },
  { id: 'fund', label: '基金', color: 'rose', asset_class: 'fund', default_unit: '單位', is_active: true },
  { id: 'us_etf', label: '美股ETF', color: 'sky', asset_class: 'stock', default_unit: '股', is_active: true },
  { id: 'insurance', label: '保單/儲蓄險', color: 'teal', asset_class: 'other', default_unit: '份', is_active: true },
]

export const TRADE_TYPE_LABELS: Record<string, { label: string; color: string }> = {
  buy: { label: '買入', color: 'bg-indigo-50 text-indigo-700' },
  sell: { label: '賣出', color: 'bg-rose-50 text-rose-700' },
  dividend: { label: '配息 / 股利', color: 'bg-emerald-50 text-emerald-700' },
  interest: { label: '利息', color: 'bg-teal-50 text-teal-700' },
  rebate: { label: '手續費折讓', color: 'bg-sky-50 text-sky-700' },
  split: { label: '股票拆分', color: 'bg-purple-50 text-purple-700' },
  rights: { label: '現金增資', color: 'bg-amber-50 text-amber-800' },
}

interface PositionsTabProps {
  positions: AssetPosition[]
  trades: AssetTradeItem[]
  strategies: WealthStrategyConfig[]
  symbolMap: Record<string, string>
  portfolioCostTwd: number
  portfolioUnrealizedTwd: number
  draftPrices: Record<string, string>
  onPriceChange: (symbol: string, value: string) => void
  onQuickTrade: (pos: AssetPosition) => void
  onEditAsset: (pos: AssetPosition) => void
  onDeleteAsset: (pos: AssetPosition) => void
  onDeleteTrade: (t: AssetTradeItem) => void
  onSettingsSaved: (msg: string) => void
}

export function PositionsTab({
  positions,
  trades,
  strategies,
  symbolMap,
  portfolioCostTwd,
  portfolioUnrealizedTwd,
  draftPrices,
  onPriceChange,
  onQuickTrade,
  onEditAsset,
  onDeleteAsset,
  onDeleteTrade,
  onSettingsSaved,
}: PositionsTabProps) {
  const [strategyFilter, setStrategyFilter] = useState<string>('all')
  const [showClosed, setShowClosed] = useState(false)
  const [expandedId, setExpandedId] = useState<number | null>(null)

  // Manage Strategies Modal
  const [manageOpen, setManageOpen] = useState(false)
  const [draftStrats, setDraftStrats] = useState<WealthStrategyConfig[]>([])
  const [newLabel, setNewLabel] = useState('')
  const [newColor, setNewColor] = useState('purple')
  const [newClass, setNewClass] = useState('bond')
  const [newUnit, setNewUnit] = useState('張')
  const [savingStrats, setSavingStrats] = useState(false)

  const usedStrategyIds = useMemo(
    () => new Set(positions.map((p) => p.strategy)),
    [positions],
  )

  const tradesByAsset = useMemo(() => {
    const map = new Map<number, AssetTradeItem[]>()
    for (const t of trades) {
      const list = map.get(t.asset_id) ?? []
      list.push(t)
      map.set(t.asset_id, list)
    }
    return map
  }, [trades])

  const visibleStrategyButtons = useMemo(() => {
    return strategies.filter((s) => s.is_active || usedStrategyIds.has(s.id))
  }, [strategies, usedStrategyIds])

  const filteredPositions = useMemo(() => {
    return positions.filter((p) => {
      if (!showClosed && (p.status === 'closed' || p.is_archived)) return false
      if (strategyFilter !== 'all' && p.strategy !== strategyFilter) return false
      return true
    })
  }, [positions, strategyFilter, showClosed])

  const filteredTotals = useMemo(() => {
    let marketTwd = 0
    let costTwd = 0
    let unrealizedTwd = 0
    let cashIncomeTwd = 0
    for (const p of filteredPositions) {
      marketTwd += p.market_value_twd
      costTwd += p.cost_basis_twd
      unrealizedTwd += p.unrealized_pnl_twd
      cashIncomeTwd += p.cash_income_total * p.fx_rate
    }
    const unrealizedPct = costTwd > 0.01 ? (unrealizedTwd / costTwd) * 100 : 0
    const activeLabel =
      strategyFilter === 'all'
        ? '全部項目'
        : strategies.find((s) => s.id === strategyFilter)?.label ?? strategyFilter
    return { marketTwd, costTwd, unrealizedTwd, unrealizedPct, cashIncomeTwd, activeLabel }
  }, [filteredPositions, strategyFilter, strategies])

  const closedCount = positions.filter((p) => p.status === 'closed' || p.is_archived).length

  const strategyBadge = (stratId: string) => {
    const found = strategies.find((s) => s.id === stratId)
    const colorKey = found?.color ?? 'slate'
    return COLOR_BADGE_MAP[colorKey]?.cls ?? 'bg-slate-100 text-slate-700'
  }

  const openManageModal = () => {
    setDraftStrats(strategies.map((s) => ({ ...s })))
    setNewLabel('')
    setNewColor('purple')
    setNewClass('bond')
    setNewUnit('張')
    setManageOpen(true)
  }

  const handleAddCustomStrategy = () => {
    const label = newLabel.trim()
    if (!label) return
    const slugBase = label
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '_')
      .replace(/^_|_$/g, '')
    let id = slugBase || `cat_${Date.now().toString(36)}`
    if (draftStrats.some((s) => s.id === id)) {
      id = `${id}_${Date.now().toString(36).slice(-3)}`
    }
    setDraftStrats([
      ...draftStrats,
      {
        id,
        label,
        color: newColor,
        asset_class: newClass,
        default_unit: newUnit.trim() || '單位',
        is_active: true,
      },
    ])
    setNewLabel('')
  }

  const handleAddPreset = (preset: WealthStrategyConfig) => {
    if (draftStrats.some((s) => s.id === preset.id || s.label === preset.label)) return
    setDraftStrats([...draftStrats, { ...preset }])
  }

  const moveDraft = (idx: number, dir: -1 | 1) => {
    const target = idx + dir
    if (target < 0 || target >= draftStrats.length) return
    const copy = [...draftStrats]
    ;[copy[idx], copy[target]] = [copy[target], copy[idx]]
    setDraftStrats(copy)
  }

  const handleSaveStrategies = async () => {
    setSavingStrats(true)
    try {
      await api.saveWealthStrategies(draftStrats as unknown as Record<string, unknown>[])
      setManageOpen(false)
      if (strategyFilter !== 'all' && !draftStrats.some((s) => s.id === strategyFilter)) {
        setStrategyFilter('all')
      }
      onSettingsSaved('已更新理財分類按鈕設定')
    } catch (err) {
      alert(err instanceof Error ? err.message : '儲存分類失敗')
    } finally {
      setSavingStrats(false)
    }
  }

  return (
    <div className="p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <button
            onClick={() => setStrategyFilter('all')}
            className={`rounded-lg px-2.5 py-1 font-medium transition ${
              strategyFilter === 'all'
                ? 'bg-indigo-600 text-white'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            全部項目
          </button>
          {visibleStrategyButtons.map((opt) => {
            const cnt = positions.filter(
              (p) => p.strategy === opt.id && (showClosed || (p.status === 'open' && !p.is_archived)),
            ).length
            return (
              <button
                key={opt.id}
                onClick={() => setStrategyFilter(opt.id)}
                className={`rounded-lg px-2.5 py-1 font-medium transition ${
                  strategyFilter === opt.id
                    ? 'bg-indigo-600 text-white'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                {opt.label}
                {cnt > 0 && <span className="ml-1 opacity-75">({cnt})</span>}
              </button>
            )
          })}
          <button
            onClick={openManageModal}
            title="新增、改名或排序分類按鈕（如債券、基金）"
            className="inline-flex items-center gap-1 rounded-lg border border-dashed border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-600 hover:border-indigo-400 hover:text-indigo-700"
          >
            <Settings2 className="h-3.5 w-3.5" />
            管理分類
          </button>
          {closedCount > 0 && (
            <label className="ml-2 inline-flex cursor-pointer items-center gap-1.5 text-slate-600">
              <input
                type="checkbox"
                checked={showClosed}
                onChange={(e) => setShowClosed(e.target.checked)}
                className="rounded accent-indigo-600"
              />
              顯示已清倉 ({closedCount})
            </label>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-x-2 text-xs text-slate-500 tabular-nums">
          {strategyFilter !== 'all' && (
            <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-semibold text-indigo-700">
              {filteredTotals.activeLabel}
            </span>
          )}
          <span>
            市值 <b className="text-slate-900">{fmtMoney(filteredTotals.marketTwd)}</b>
          </span>
          <span>·</span>
          <span>
            成本 {fmtMoney(strategyFilter === 'all' && !showClosed ? portfolioCostTwd : filteredTotals.costTwd)}
          </span>
          <span>·</span>
          <span>
            未實現{' '}
            <span
              className={
                filteredTotals.unrealizedTwd >= 0
                  ? 'font-bold text-emerald-600'
                  : 'font-bold text-rose-600'
              }
            >
              {filteredTotals.unrealizedTwd >= 0 ? '+' : ''}
              {fmtMoney(
                strategyFilter === 'all' && !showClosed
                  ? portfolioUnrealizedTwd
                  : filteredTotals.unrealizedTwd,
              )}
            </span>
          </span>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-200 text-slate-500">
            <tr>
              <th className="py-2.5 pr-3 font-medium">標的 / 分類（點列展開明細）</th>
              <th className="py-2.5 pr-3 text-right font-medium">持有數量</th>
              <th className="py-2.5 pr-3 text-right font-medium">平均成本</th>
              <th className="py-2.5 pr-3 text-right font-medium">目前現價 (即時試算)</th>
              <th className="py-2.5 pr-3 text-right font-medium">市值 (台幣)</th>
              <th className="py-2.5 pr-3 text-right font-medium">未實現損益</th>
              <th className="py-2.5 pr-3 text-right font-medium">累計息收</th>
              <th className="py-2.5 pr-3 text-right font-medium">含息總報酬率</th>
              <th className="py-2.5 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {filteredPositions.map((pos) => {
              const isExpanded = expandedId === pos.id
              const assetTrades = tradesByAsset.get(pos.id) ?? []
              return (
                <Fragment key={pos.id}>
                  <tr
                    className={`cursor-pointer hover:bg-slate-50 ${
                      pos.status === 'closed' ? 'bg-slate-50/40 opacity-70' : ''
                    }`}
                    onClick={() => setExpandedId(isExpanded ? null : pos.id)}
                  >
                    <td className="py-2.5 pr-3">
                      <div className="flex items-center gap-1.5">
                        {isExpanded ? (
                          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-indigo-600" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                        )}
                        <span className="font-bold text-slate-900">{pos.symbol}</span>
                        <span className="font-medium text-slate-700">{pos.name}</span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${strategyBadge(pos.strategy)}`}
                        >
                          {pos.strategy_label}
                        </span>
                        {pos.is_house_money && (
                          <span className="inline-flex items-center gap-0.5 rounded-full bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                            <Sparkles className="h-2.5 w-2.5" />
                            已回本
                          </span>
                        )}
                      </div>
                      <div className="pl-5 text-[11px] text-slate-400">
                        {pos.asset_class_label} · {pos.currency}
                        {pos.institution ? ` · ${pos.institution}` : ''}
                        {` · ${pos.trade_count} 筆紀錄`}
                        {pos.payback_pct > 0 && ` · 累計回收 ${pos.payback_pct}%`}
                      </div>
                    </td>
                    <td className="py-2.5 pr-3 text-right font-medium tabular-nums">
                      {pos.quantity.toLocaleString()} {pos.unit_label}
                    </td>
                    <td className="py-2.5 pr-3 text-right text-slate-600 tabular-nums">
                      <div>{pos.avg_cost > 0 ? pos.avg_cost.toLocaleString() : '—'}</div>
                      {pos.cost_basis_twd > 0 && (
                        <div className="text-[10px] text-slate-400">本 {fmtMoney(pos.cost_basis_twd)}</div>
                      )}
                    </td>
                    <td className="py-2.5 pr-3 text-right" onClick={(e) => e.stopPropagation()}>
                      {pos.status === 'open' ? (
                        <input
                          type="number"
                          step="any"
                          value={draftPrices[pos.symbol] ?? String(pos.current_price)}
                          onChange={(e) => onPriceChange(pos.symbol, e.target.value)}
                          className="w-24 rounded-lg border border-indigo-200 bg-indigo-50/30 px-2 py-1 text-right font-semibold text-indigo-900 tabular-nums focus:border-indigo-500 focus:bg-white focus:outline-none"
                        />
                      ) : (
                        <span className="text-slate-400">已清倉</span>
                      )}
                    </td>
                    <td className="py-2.5 pr-3 text-right font-bold text-slate-900 tabular-nums">
                      {fmtMoney(pos.market_value_twd)}
                    </td>
                    <td
                      className={`py-2.5 pr-3 text-right font-semibold tabular-nums ${
                        pos.unrealized_pnl_twd >= 0 ? 'text-emerald-600' : 'text-rose-600'
                      }`}
                    >
                      {pos.status === 'open' ? (
                        <>
                          {pos.unrealized_pnl_twd >= 0 ? '+' : ''}
                          {fmtMoney(pos.unrealized_pnl_twd)}
                          <div className="text-[10px] font-normal">
                            ({pos.unrealized_pct >= 0 ? '+' : ''}
                            {pos.unrealized_pct.toFixed(1)}%)
                          </div>
                        </>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </td>
                    <td className="py-2.5 pr-3 text-right text-emerald-700 tabular-nums">
                      {fmtMoney(pos.cash_income_total, pos.currency, symbolMap)}
                    </td>
                    <td
                      className={`py-2.5 pr-3 text-right font-bold tabular-nums ${
                        pos.total_return_pct >= 0 ? 'text-emerald-600' : 'text-rose-600'
                      }`}
                    >
                      {pos.total_return_pct >= 0 ? '+' : ''}
                      {pos.total_return_pct.toFixed(2)}%
                    </td>
                    <td
                      className="whitespace-nowrap py-2.5 text-right"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <button
                        onClick={() => onQuickTrade(pos)}
                        className="mr-1 rounded-lg bg-indigo-50 px-2 py-1 text-[11px] font-medium text-indigo-700 hover:bg-indigo-100"
                      >
                        + 交易/配息
                      </button>
                      <button
                        onClick={() => onEditAsset(pos)}
                        title="編輯分類與屬性"
                        className="mr-1 rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                      >
                        <Edit3 className="h-3.5 w-3.5" />
                      </button>
                      <button
                        onClick={() => onDeleteAsset(pos)}
                        className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>

                  {isExpanded && (
                    <tr className="bg-indigo-50/25">
                      <td colSpan={9} className="px-5 py-3">
                        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                          <div className="font-semibold text-indigo-900">
                            {pos.symbol} {pos.name} — 完整買賣、拆股、增資與配息紀錄（共 {assetTrades.length} 筆）
                          </div>
                          <div className="text-slate-500 tabular-nums">
                            累計買入 {fmtMoney(pos.total_bought_cost, pos.currency, symbolMap)} · 累計賣出{' '}
                            {fmtMoney(pos.total_sold_proceeds, pos.currency, symbolMap)} · 已實現損益{' '}
                            <b className={pos.realized_pnl >= 0 ? 'text-emerald-700' : 'text-rose-600'}>
                              {pos.realized_pnl >= 0 ? '+' : ''}
                              {fmtMoney(pos.realized_pnl, pos.currency, symbolMap)}
                            </b>
                          </div>
                        </div>
                        <div className="max-h-64 overflow-y-auto rounded-xl border border-indigo-100 bg-white">
                          <table className="w-full text-left text-[11px]">
                            <thead className="sticky top-0 border-b border-slate-100 bg-slate-50 text-slate-500">
                              <tr>
                                <th className="px-3 py-1.5">日期</th>
                                <th className="px-3 py-1.5">類型</th>
                                <th className="px-3 py-1.5 text-right">數量 / 倍率</th>
                                <th className="px-3 py-1.5 text-right">單價</th>
                                <th className="px-3 py-1.5 text-right">金額</th>
                                <th className="px-3 py-1.5">銀行連動</th>
                                <th className="px-3 py-1.5">備註 / 標籤</th>
                                <th className="px-3 py-1.5 text-right">刪除</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                              {assetTrades.map((t) => {
                                const tb = TRADE_TYPE_LABELS[t.trade_type] ?? {
                                  label: t.trade_type,
                                  color: 'bg-slate-100 text-slate-600',
                                }
                                return (
                                  <tr key={t.id} className="hover:bg-slate-50">
                                    <td className="px-3 py-1.5 text-slate-600 tabular-nums">{t.trade_date}</td>
                                    <td className="px-3 py-1.5">
                                      <span className={`rounded-full px-2 py-0.5 font-medium ${tb.color}`}>
                                        {tb.label}
                                      </span>
                                    </td>
                                    <td className="px-3 py-1.5 text-right tabular-nums">
                                      {t.trade_type === 'split'
                                        ? `1 拆 ${t.unit_price}`
                                        : t.quantity > 0
                                          ? `${t.quantity.toLocaleString()} ${t.unit_label}`
                                          : '—'}
                                    </td>
                                    <td className="px-3 py-1.5 text-right tabular-nums">
                                      {t.trade_type === 'split' || t.unit_price <= 0
                                        ? '—'
                                        : t.unit_price.toLocaleString()}
                                    </td>
                                    <td className="px-3 py-1.5 text-right font-semibold tabular-nums">
                                      {t.total_amount > 0
                                        ? fmtMoney(t.total_amount, t.currency, symbolMap)
                                        : '—'}
                                    </td>
                                    <td className="px-3 py-1.5">
                                      {t.linked_tx_id ? (
                                        <span className="inline-flex items-center gap-0.5 text-emerald-700">
                                          <Link2 className="h-3 w-3" />
                                          {t.cash_account_name || '已同步'}
                                        </span>
                                      ) : (
                                        <span className="text-slate-400">僅投資紀錄</span>
                                      )}
                                    </td>
                                    <td className="px-3 py-1.5 text-slate-500">
                                      {t.exit_tag && (
                                        <span className="mr-1 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-700">
                                          {t.exit_tag}
                                        </span>
                                      )}
                                      {t.note || '—'}
                                    </td>
                                    <td className="px-3 py-1.5 text-right">
                                      <button
                                        onClick={() => onDeleteTrade(t)}
                                        className="rounded p-0.5 text-slate-400 hover:text-rose-600"
                                      >
                                        <Trash2 className="h-3 w-3" />
                                      </button>
                                    </td>
                                  </tr>
                                )
                              })}
                              {assetTrades.length === 0 && (
                                <tr>
                                  <td colSpan={8} className="py-4 text-center text-slate-400">
                                    尚無交易明細
                                  </td>
                                </tr>
                              )}
                            </tbody>
                          </table>
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
            {filteredPositions.length === 0 && (
              <tr>
                <td colSpan={9} className="py-10 text-center text-slate-400">
                  此分類條件下尚無持有中的理財項目。
                </td>
              </tr>
            )}
          </tbody>
          {filteredPositions.length > 0 && (
            <tfoot className="border-t-2 border-slate-200 bg-slate-50/90 font-semibold text-slate-800">
              <tr>
                <td className="py-2.5 pr-3">
                  {filteredTotals.activeLabel} 小計（共 {filteredPositions.length} 檔）
                </td>
                <td className="py-2.5 pr-3 text-right" />
                <td className="py-2.5 pr-3 text-right text-slate-600 tabular-nums">
                  {fmtMoney(filteredTotals.costTwd)}
                </td>
                <td className="py-2.5 pr-3 text-right text-[11px] font-normal text-slate-400">
                  總持有成本
                </td>
                <td className="py-2.5 pr-3 text-right font-bold text-indigo-900 tabular-nums">
                  {fmtMoney(filteredTotals.marketTwd)}
                </td>
                <td
                  className={`py-2.5 pr-3 text-right tabular-nums ${
                    filteredTotals.unrealizedTwd >= 0 ? 'text-emerald-600' : 'text-rose-600'
                  }`}
                >
                  {filteredTotals.unrealizedTwd >= 0 ? '+' : ''}
                  {fmtMoney(filteredTotals.unrealizedTwd)}
                  <span className="ml-1 text-[10px] font-normal">
                    ({filteredTotals.unrealizedPct >= 0 ? '+' : ''}
                    {filteredTotals.unrealizedPct.toFixed(1)}%)
                  </span>
                </td>
                <td className="py-2.5 pr-3 text-right text-emerald-700 tabular-nums">
                  {fmtMoney(filteredTotals.cashIncomeTwd)}
                </td>
                <td className="py-2.5 pr-3 text-right" />
                <td className="py-2.5 text-right" />
              </tr>
            </tfoot>
          )}
        </table>
      </div>

      {/* Modal: Manage Custom 理財分類 Buttons */}
      {manageOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="flex max-h-[88vh] w-full max-w-2xl flex-col rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-base font-semibold text-slate-900">管理理財分類按鈕</h3>
                <p className="text-xs text-slate-500">
                  可改名、換色、調整排序，或新增「債券」「基金」等分類（同步連動資產配置圓餅圖）
                </p>
              </div>
              <button onClick={() => setManageOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="mt-4 flex-1 space-y-4 overflow-y-auto pr-1 text-xs">
              {/* Quick Add Presets */}
              <div className="flex flex-wrap items-center gap-1.5 rounded-xl bg-indigo-50/60 p-3">
                <span className="font-semibold text-indigo-900">快速加入常見資產：</span>
                {STRATEGY_QUICK_PRESETS.map((preset) => {
                  const exists = draftStrats.some((s) => s.id === preset.id || s.label === preset.label)
                  return (
                    <button
                      key={preset.id}
                      type="button"
                      disabled={exists}
                      onClick={() => handleAddPreset(preset)}
                      className="rounded-lg bg-white px-2.5 py-1 font-medium text-indigo-700 ring-1 ring-indigo-200 hover:bg-indigo-100 disabled:opacity-40"
                    >
                      + {preset.label}
                    </button>
                  )
                })}
              </div>

              {/* Existing Rows */}
              <div className="space-y-2">
                {draftStrats.map((item, idx) => {
                  const inUse = usedStrategyIds.has(item.id)
                  return (
                    <div
                      key={item.id}
                      className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-slate-50/50 p-2.5"
                    >
                      <input
                        type="checkbox"
                        checked={item.is_active}
                        title="顯示於上方按鈕列"
                        onChange={(e) => {
                          const next = [...draftStrats]
                          next[idx] = { ...item, is_active: e.target.checked }
                          setDraftStrats(next)
                        }}
                        className="h-4 w-4 rounded accent-indigo-600"
                      />
                      <input
                        value={item.label}
                        onChange={(e) => {
                          const next = [...draftStrats]
                          next[idx] = { ...item, label: e.target.value }
                          setDraftStrats(next)
                        }}
                        className="w-28 rounded-lg border border-slate-300 bg-white px-2 py-1 font-semibold text-slate-800"
                        placeholder="按鈕名稱"
                      />
                      <select
                        value={item.color}
                        onChange={(e) => {
                          const next = [...draftStrats]
                          next[idx] = { ...item, color: e.target.value }
                          setDraftStrats(next)
                        }}
                        className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-slate-700"
                      >
                        {Object.entries(COLOR_BADGE_MAP).map(([k, v]) => (
                          <option key={k} value={k}>
                            {v.label}
                          </option>
                        ))}
                      </select>
                      <select
                        value={item.asset_class}
                        onChange={(e) => {
                          const next = [...draftStrats]
                          next[idx] = { ...item, asset_class: e.target.value }
                          setDraftStrats(next)
                        }}
                        title="圓餅圖歸屬大類"
                        className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-slate-700"
                      >
                        {ASSET_CLASS_OPTIONS.map((opt) => (
                          <option key={opt.id} value={opt.id}>
                            圓餅：{opt.label}
                          </option>
                        ))}
                      </select>
                      <input
                        value={item.default_unit}
                        onChange={(e) => {
                          const next = [...draftStrats]
                          next[idx] = { ...item, default_unit: e.target.value }
                          setDraftStrats(next)
                        }}
                        className="w-16 rounded-lg border border-slate-200 bg-white px-2 py-1 text-center text-slate-700"
                        placeholder="單位"
                      />
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          COLOR_BADGE_MAP[item.color]?.cls ?? 'bg-slate-100 text-slate-700'
                        }`}
                      >
                        預覽
                      </span>
                      <div className="ml-auto flex items-center gap-0.5">
                        <button
                          type="button"
                          onClick={() => moveDraft(idx, -1)}
                          disabled={idx === 0}
                          className="rounded p-1 text-slate-400 hover:bg-white hover:text-slate-700 disabled:opacity-30"
                        >
                          <ArrowUp className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => moveDraft(idx, 1)}
                          disabled={idx === draftStrats.length - 1}
                          className="rounded p-1 text-slate-400 hover:bg-white hover:text-slate-700 disabled:opacity-30"
                        >
                          <ArrowDown className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          disabled={inUse}
                          title={inUse ? '尚有既有標的屬於此分類，無法刪除（可取消勾選隱藏）' : '刪除此分類'}
                          onClick={() => setDraftStrats(draftStrats.filter((_, i) => i !== idx))}
                          className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-30"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  )
                })}
              </div>

              {/* Add Custom Row */}
              <div className="rounded-xl border border-dashed border-slate-300 p-3">
                <div className="mb-2 font-semibold text-slate-700">自訂新增分類按鈕</div>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    value={newLabel}
                    onChange={(e) => setNewLabel(e.target.value)}
                    placeholder="分類名稱 (如：債券、基金、美股)"
                    className="w-40 rounded-lg border border-slate-300 px-2.5 py-1.5"
                  />
                  <select
                    value={newColor}
                    onChange={(e) => setNewColor(e.target.value)}
                    className="rounded-lg border border-slate-300 px-2 py-1.5"
                  >
                    {Object.entries(COLOR_BADGE_MAP).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v.label}
                      </option>
                    ))}
                  </select>
                  <select
                    value={newClass}
                    onChange={(e) => {
                      setNewClass(e.target.value)
                      const found = ASSET_CLASS_OPTIONS.find((o) => o.id === e.target.value)
                      if (found) setNewUnit(found.defaultUnit)
                    }}
                    className="rounded-lg border border-slate-300 px-2 py-1.5"
                  >
                    {ASSET_CLASS_OPTIONS.map((opt) => (
                      <option key={opt.id} value={opt.id}>
                        圓餅：{opt.label}
                      </option>
                    ))}
                  </select>
                  <input
                    value={newUnit}
                    onChange={(e) => setNewUnit(e.target.value)}
                    placeholder="單位"
                    className="w-16 rounded-lg border border-slate-300 px-2 py-1.5 text-center"
                  />
                  <button
                    type="button"
                    onClick={handleAddCustomStrategy}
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
                onClick={() => setManageOpen(false)}
                className="rounded-lg border border-slate-300 px-4 py-2 text-xs"
              >
                取消
              </button>
              <button
                type="button"
                disabled={savingStrats}
                onClick={handleSaveStrategies}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {savingStrats ? '儲存中...' : '儲存分類設定'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

interface RealizedAndTradesTabProps {
  positions: AssetPosition[]
  trades: AssetTradeItem[]
  realizedSummary: RealizedSummary | null
  realizedEvents: RealizedEventItem[]
  cashIncomeEvents: CashIncomeEventItem[]
  symbolMap: Record<string, string>
  onDeleteTrade: (t: AssetTradeItem) => void
}

export function RealizedAndTradesTab({
  positions,
  trades,
  realizedSummary,
  realizedEvents,
  cashIncomeEvents,
  symbolMap,
  onDeleteTrade,
}: RealizedAndTradesTabProps) {
  const [selectedYear, setSelectedYear] = useState<string>('all')
  const [startDate, setStartDate] = useState<string>('')
  const [endDate, setEndDate] = useState<string>('')
  const [tradeTypeFilter, setTradeTypeFilter] = useState<string>('all')
  const [symbolFilter, setSymbolFilter] = useState<string>('all')

  const availableYears = useMemo(() => {
    const yrs = new Set<string>()
    for (const ev of realizedEvents) yrs.add(ev.sell_date.slice(0, 4))
    for (const t of trades) yrs.add(t.trade_date.slice(0, 4))
    return [...yrs].sort((a, b) => b.localeCompare(a))
  }, [realizedEvents, trades])

  const applyYearPreset = (yr: string) => {
    if (yr === 'all' || yr === selectedYear) {
      setSelectedYear('all')
      setStartDate('')
      setEndDate('')
    } else {
      setSelectedYear(yr)
      setStartDate(`${yr}-01-01`)
      setEndDate(`${yr}-12-31`)
    }
  }

  const isTimeFiltered = Boolean(startDate || endDate)

  const inRange = (d: string) => {
    if (startDate && d < startDate) return false
    if (endDate && d > endDate) return false
    return true
  }

  // Exact period metrics from sell events & cash income events
  const periodStats = useMemo(() => {
    const filteredSells = realizedEvents.filter((e) => inRange(e.sell_date))
    const filteredIncomes = cashIncomeEvents.filter((e) => inRange(e.trade_date))

    // Aggregate per asset for leaderboard
    const byAsset = new Map<
      number,
      {
        asset_id: number
        symbol: string
        name: string
        currency: string
        first_buy_date: string | null
        last_sell_date: string | null
        holding_days: number | null
        last_exit_tag: string
        removed_cost_twd: number
        net_proceeds_twd: number
        realized_pnl_twd: number
        cash_income_twd: number
        is_closed: boolean
      }
    >()

    const posMap = new Map(positions.map((p) => [p.id, p]))

    for (const ev of filteredSells) {
      const existing = byAsset.get(ev.asset_id)
      const pos = posMap.get(ev.asset_id)
      if (!existing) {
        byAsset.set(ev.asset_id, {
          asset_id: ev.asset_id,
          symbol: ev.symbol,
          name: ev.asset_name,
          currency: ev.currency,
          first_buy_date: ev.first_buy_date,
          last_sell_date: ev.sell_date,
          holding_days: ev.holding_days,
          last_exit_tag: ev.exit_tag,
          removed_cost_twd: ev.removed_cost_twd,
          net_proceeds_twd: ev.net_proceeds_twd,
          realized_pnl_twd: ev.realized_pnl_twd,
          cash_income_twd: 0,
          is_closed: pos?.status === 'closed',
        })
      } else {
        existing.removed_cost_twd += ev.removed_cost_twd
        existing.net_proceeds_twd += ev.net_proceeds_twd
        existing.realized_pnl_twd += ev.realized_pnl_twd
        if (!existing.last_sell_date || ev.sell_date >= existing.last_sell_date) {
          existing.last_sell_date = ev.sell_date
          if (ev.exit_tag) existing.last_exit_tag = ev.exit_tag
          if (ev.holding_days != null) existing.holding_days = ev.holding_days
        }
      }
    }

    // Attach period dividends/income to matching assets in leaderboard
    for (const inc of filteredIncomes) {
      const existing = byAsset.get(inc.asset_id)
      if (existing) {
        existing.cash_income_twd += inc.amount_twd
      }
    }

    const rows = [...byAsset.values()].sort((a, b) =>
      (b.last_sell_date || '').localeCompare(a.last_sell_date || ''),
    )

    const totalRealized = Math.round(filteredSells.reduce((s, e) => s + e.realized_pnl_twd, 0) * 100) / 100
    const totalIncome = Math.round(filteredIncomes.reduce((s, e) => s + e.amount_twd, 0) * 100) / 100
    const wins = rows.filter((r) => r.realized_pnl_twd + r.cash_income_twd > 0).length
    const losses = rows.filter((r) => r.realized_pnl_twd + r.cash_income_twd < 0).length
    const evalCnt = wins + losses

    return {
      totalRealized,
      totalIncome,
      totalCombined: Math.round((totalRealized + totalIncome) * 100) / 100,
      wins,
      losses,
      winRate: evalCnt > 0 ? Math.round((wins / evalCnt) * 1000) / 10 : 0,
      rows,
    }
  }, [realizedEvents, cashIncomeEvents, positions, startDate, endDate])

  const filteredTrades = useMemo(() => {
    return trades.filter((t) => {
      if (!inRange(t.trade_date)) return false
      if (tradeTypeFilter !== 'all' && t.trade_type !== tradeTypeFilter) return false
      if (symbolFilter !== 'all' && t.symbol !== symbolFilter) return false
      return true
    })
  }, [trades, startDate, endDate, tradeTypeFilter, symbolFilter])

  const symbols = useMemo(() => [...new Set(trades.map((t) => t.symbol))].sort(), [trades])

  const rangeLabel =
    selectedYear !== 'all'
      ? `${selectedYear} 年度`
      : startDate || endDate
        ? `${startDate || '起始'} ～ ${endDate || '至今'}`
        : '全歷史累計'

  return (
    <div className="space-y-5 p-5">
      {/* Lightweight Time Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-1.5">
          <Calendar className="h-3.5 w-3.5 text-indigo-600" />
          <span className="mr-1 font-semibold text-slate-600">查詢區間：</span>
          <button
            onClick={() => applyYearPreset('all')}
            className={`rounded-lg px-2.5 py-1 font-medium transition ${
              !isTimeFiltered
                ? 'bg-indigo-600 text-white'
                : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100'
            }`}
          >
            全部
          </button>
          {availableYears.map((yr) => (
            <button
              key={yr}
              onClick={() => applyYearPreset(yr)}
              className={`rounded-lg px-2.5 py-1 font-medium tabular-nums transition ${
                selectedYear === yr
                  ? 'bg-indigo-600 text-white'
                  : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100'
              }`}
            >
              {yr} 年
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <input
            type="date"
            value={startDate}
            onChange={(e) => {
              setSelectedYear('all')
              setStartDate(e.target.value)
            }}
            className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs"
          />
          <span className="text-slate-400">～</span>
          <input
            type="date"
            value={endDate}
            onChange={(e) => {
              setSelectedYear('all')
              setEndDate(e.target.value)
            }}
            className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs"
          />
          {isTimeFiltered && (
            <button
              onClick={() => applyYearPreset('all')}
              className="rounded-lg px-2 py-1 font-medium text-indigo-600 hover:bg-indigo-50"
            >
              清除
            </button>
          )}
        </div>
      </div>

      {/* Realized Summary KPI Strip (dynamically reflects period!) */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-3.5">
          <div className="flex items-center justify-between text-[11px] font-medium text-emerald-800">
            <span>{rangeLabel}已實現價差</span>
            <Award className="h-4 w-4 text-emerald-600" />
          </div>
          <div
            className={`mt-1 text-xl font-bold tabular-nums ${
              periodStats.totalRealized >= 0 ? 'text-emerald-700' : 'text-rose-600'
            }`}
          >
            {periodStats.totalRealized >= 0 ? '+' : ''}
            {fmtMoney(periodStats.totalRealized)}
          </div>
          <div className="mt-0.5 text-[11px] text-emerald-700/80">
            勝率 {periodStats.winRate}%（{periodStats.wins} 勝 {periodStats.losses} 敗）
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
          <div className="text-[11px] font-medium text-slate-500">{rangeLabel}配息＋利息＋折讓</div>
          <div className="mt-1 text-xl font-bold text-teal-700 tabular-nums">
            +{fmtMoney(periodStats.totalIncome)}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-400">依實收日期統計</div>
        </div>

        <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-3.5">
          <div className="text-[11px] font-medium text-indigo-800">{rangeLabel}已落袋總獲利</div>
          <div className="mt-1 text-xl font-bold text-indigo-900 tabular-nums">
            {periodStats.totalCombined >= 0 ? '+' : ''}
            {fmtMoney(periodStats.totalCombined)}
          </div>
          <div className="mt-0.5 text-[11px] text-indigo-600/80">已實現價差 ＋ 現金息收</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
          <div className="text-[11px] font-medium text-slate-500">各年度已實現價差 (點擊快篩)</div>
          <div className="mt-1.5 flex flex-wrap gap-1.5 text-[11px]">
            {(realizedSummary?.by_year ?? []).map((y) => {
              const active = selectedYear === y.year
              return (
                <button
                  key={y.year}
                  onClick={() => applyYearPreset(y.year)}
                  className={`rounded-lg px-2 py-0.5 font-semibold tabular-nums transition ${
                    active
                      ? 'bg-indigo-600 text-white ring-2 ring-indigo-300'
                      : y.realized_pnl_twd >= 0
                        ? 'bg-emerald-100 text-emerald-800 hover:bg-emerald-200'
                        : 'bg-rose-100 text-rose-700 hover:bg-rose-200'
                  }`}
                >
                  {y.year}: {y.realized_pnl_twd >= 0 ? '+' : ''}
                  {fmtMoney(y.realized_pnl_twd)}
                </button>
              )
            })}
            {(realizedSummary?.by_year ?? []).length === 0 && (
              <span className="text-slate-400">尚無賣出紀錄</span>
            )}
          </div>
        </div>
      </div>

      {/* Closed / Realized Leaderboard */}
      <div>
        <div className="mb-2.5 flex items-center justify-between">
          <h4 className="text-sm font-bold text-slate-900">
            波段／清倉已實現戰績表（{rangeLabel}，共 {periodStats.rows.length} 檔）
          </h4>
          {isTimeFiltered && (
            <span className="text-[11px] text-slate-400">依賣出實現日歸屬該區間之成本與損益</span>
          )}
        </div>
        <div className="overflow-x-auto rounded-xl border border-slate-200">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
              <tr>
                <th className="px-3 py-2 font-medium">標的</th>
                <th className="px-3 py-2 font-medium">狀態 / 結算標籤</th>
                <th className="px-3 py-2 font-medium">買進 ～ 實現賣出日</th>
                <th className="px-3 py-2 text-right font-medium">賣出對應成本</th>
                <th className="px-3 py-2 text-right font-medium">賣出總金額</th>
                <th className="px-3 py-2 text-right font-medium">已實現價差</th>
                <th className="px-3 py-2 text-right font-medium">區間配息</th>
                <th className="px-3 py-2 text-right font-medium">含息報酬率</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {periodStats.rows.map((r) => {
                const combined = r.realized_pnl_twd + r.cash_income_twd
                const roi = r.removed_cost_twd > 0 ? (combined / r.removed_cost_twd) * 100 : 0
                return (
                  <tr key={r.asset_id} className="hover:bg-slate-50">
                    <td className="px-3 py-2 font-bold text-slate-900">
                      {r.symbol} <span className="font-medium text-slate-700">{r.name}</span>
                    </td>
                    <td className="px-3 py-2">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          r.last_exit_tag === '停損'
                            ? 'bg-rose-100 text-rose-700'
                            : r.is_closed
                              ? 'bg-emerald-100 text-emerald-800'
                              : 'bg-sky-100 text-sky-700'
                        }`}
                      >
                        {r.last_exit_tag || (r.is_closed ? '已清倉' : '部分獲利')}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-slate-500 tabular-nums">
                      {r.first_buy_date || '—'} ～ {r.last_sell_date || '—'}
                      {r.holding_days != null && (
                        <span className="ml-1 text-[10px] text-slate-400">({r.holding_days}天)</span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-right text-slate-600 tabular-nums">
                      {fmtMoney(r.removed_cost_twd)}
                    </td>
                    <td className="px-3 py-2 text-right text-slate-700 tabular-nums">
                      {fmtMoney(r.net_proceeds_twd)}
                    </td>
                    <td
                      className={`px-3 py-2 text-right font-bold tabular-nums ${
                        r.realized_pnl_twd >= 0 ? 'text-emerald-600' : 'text-rose-600'
                      }`}
                    >
                      {r.realized_pnl_twd >= 0 ? '+' : ''}
                      {fmtMoney(r.realized_pnl_twd)}
                    </td>
                    <td className="px-3 py-2 text-right text-teal-700 tabular-nums">
                      {r.cash_income_twd > 0 ? `+${fmtMoney(r.cash_income_twd)}` : '—'}
                    </td>
                    <td
                      className={`px-3 py-2 text-right font-bold tabular-nums ${
                        roi >= 0 ? 'text-emerald-600' : 'text-rose-600'
                      }`}
                    >
                      {roi >= 0 ? '+' : ''}
                      {roi.toFixed(1)}%
                    </td>
                  </tr>
                )
              })}
              {periodStats.rows.length === 0 && (
                <tr>
                  <td colSpan={8} className="py-6 text-center text-slate-400">
                    此時間區間內無賣出實現紀錄
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Full Trade Log */}
      <div>
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-sm font-bold text-slate-900">
            交易與配息流水（{rangeLabel}，共 {filteredTrades.length} 筆）
          </h4>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select
              value={symbolFilter}
              onChange={(e) => setSymbolFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs"
            >
              <option value="all">全部標的</option>
              {symbols.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
            <select
              value={tradeTypeFilter}
              onChange={(e) => setTradeTypeFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs"
            >
              <option value="all">全部類型</option>
              <option value="buy">買入</option>
              <option value="sell">賣出</option>
              <option value="dividend">配息 / 股利</option>
              <option value="split">股票拆分</option>
              <option value="rights">現金增資</option>
              <option value="interest">利息</option>
              <option value="rebate">手續費折讓</option>
            </select>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 text-slate-500">
              <tr>
                <th className="py-2 pr-3 font-medium">日期</th>
                <th className="py-2 pr-3 font-medium">標的</th>
                <th className="py-2 pr-3 font-medium">類型</th>
                <th className="py-2 pr-3 text-right font-medium">數量</th>
                <th className="py-2 pr-3 text-right font-medium">單價</th>
                <th className="py-2 pr-3 text-right font-medium">總金額</th>
                <th className="py-2 pr-3 font-medium">帳務連動</th>
                <th className="py-2 pr-3 font-medium">備註</th>
                <th className="py-2 text-right font-medium">刪除</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredTrades.map((t) => {
                const badge = TRADE_TYPE_LABELS[t.trade_type] ?? {
                  label: t.trade_type,
                  color: 'bg-slate-100 text-slate-700',
                }
                return (
                  <tr key={t.id} className="hover:bg-slate-50">
                    <td className="py-2 pr-3 text-slate-500 tabular-nums">{t.trade_date}</td>
                    <td className="py-2 pr-3 font-semibold text-slate-800">
                      {t.symbol} {t.asset_name}
                    </td>
                    <td className="py-2 pr-3">
                      <span className={`rounded-full px-2 py-0.5 font-medium ${badge.color}`}>
                        {badge.label}
                      </span>
                    </td>
                    <td className="py-2 pr-3 text-right tabular-nums">
                      {t.trade_type === 'split'
                        ? `1 拆 ${t.unit_price}`
                        : t.quantity > 0
                          ? `${t.quantity.toLocaleString()} ${t.unit_label}`
                          : '—'}
                    </td>
                    <td className="py-2 pr-3 text-right tabular-nums">
                      {t.trade_type === 'split' || t.unit_price <= 0 ? '—' : t.unit_price.toLocaleString()}
                    </td>
                    <td className="py-2 pr-3 text-right font-semibold tabular-nums">
                      {t.total_amount > 0 ? fmtMoney(t.total_amount, t.currency, symbolMap) : '—'}
                    </td>
                    <td className="py-2 pr-3">
                      {t.linked_tx_id ? (
                        <span className="inline-flex items-center gap-0.5 text-[11px] font-medium text-emerald-700">
                          <Link2 className="h-3 w-3" />
                          {t.cash_account_name || '已同步'}
                        </span>
                      ) : (
                        <span className="text-[11px] text-slate-400">未連動</span>
                      )}
                    </td>
                    <td className="py-2 pr-3 text-slate-500">
                      {t.exit_tag && (
                        <span className="mr-1 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-700">
                          {t.exit_tag}
                        </span>
                      )}
                      {t.note || '—'}
                    </td>
                    <td className="py-2 text-right">
                      <button
                        onClick={() => onDeleteTrade(t)}
                        className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>
                )
              })}
              {filteredTrades.length === 0 && (
                <tr>
                  <td colSpan={9} className="py-8 text-center text-slate-400">
                    此篩選條件下尚無交易紀錄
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
