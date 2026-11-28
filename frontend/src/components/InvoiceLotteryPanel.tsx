import { useEffect, useState } from 'react'
import {
  Award,
  Ban,
  Bell,
  CalendarClock,
  CheckCircle2,
  Edit3,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Trophy,
} from 'lucide-react'
import { api, fmtMoney } from '../api'
import type { InvoiceLotteryEntry, InvoiceLotteryOverview } from '../types'

interface InvoiceLotteryPanelProps {
  refreshKey: number
  onToast: (msg: string) => void
}

const KIND_LABELS: Record<string, string> = {
  einvoice_qr: '電子 QR',
  traditional_ocr: '傳統 OCR',
  manual: '手動輸入',
}

export function InvoiceLotteryPanel({ refreshKey, onToast }: InvoiceLotteryPanelProps) {
  const [data, setData] = useState<InvoiceLotteryOverview | null>(null)
  const [selectedPeriod, setSelectedPeriod] = useState<string | undefined>(undefined)
  const [loading, setLoading] = useState(false)
  const [fetching, setFetching] = useState(false)
  const [notifying, setNotifying] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Manual draw entry fallback
  const [showManual, setShowManual] = useState(false)
  const [mPeriod, setMPeriod] = useState('')
  const [mSpecial, setMSpecial] = useState('')
  const [mGrand, setMGrand] = useState('')
  const [mFirst1, setMFirst1] = useState('')
  const [mFirst2, setMFirst2] = useState('')
  const [mFirst3, setMFirst3] = useState('')
  const [mAdd6, setMAdd6] = useState('')
  const [savingManual, setSavingManual] = useState(false)

  const loadOverview = (periodArg?: string) => {
    setLoading(true)
    setError(null)
    api
      .getInvoiceLottery(periodArg)
      .then((res) => {
        setData(res)
        setSelectedPeriod(res.selected_period)
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : '無法讀取發票對獎資料')
      })
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    loadOverview(selectedPeriod)
  }, [refreshKey])

  const handleSelectPeriod = (p: string) => {
    setSelectedPeriod(p)
    loadOverview(p)
  }

  const handleFetchMof = async () => {
    setFetching(true)
    setError(null)
    try {
      const res = await api.fetchMofDraws()
      const notifyNote =
        res.notify?.notified
          ? `，並已推播 ${res.notify.period_label ?? res.latest_period} 開獎結果至 Telegram`
          : ''
      onToast(`已從財政部同步最新 ${res.fetched} 期中獎號碼${notifyNote}！`)
      loadOverview(selectedPeriod)
    } catch (err) {
      setError(err instanceof Error ? err.message : '抓取財政部開獎號碼失敗')
    } finally {
      setFetching(false)
    }
  }

  const handleNotifyPeriod = async () => {
    if (!data) return
    setNotifying(true)
    setError(null)
    try {
      const res = await api.notifyInvoiceDraw({ period: data.selected_period })
      if (res.notified) {
        onToast(`已將 ${res.period_label ?? res.period} 對獎結果推播至 Telegram！`)
      } else if (res.status === 'checked_no_telegram') {
        onToast('對獎完成，但尚未設定 Telegram Bot Token／User ID，因此未發送推播。')
      } else {
        onToast(res.detail || `對獎狀態：${res.status}`)
      }
      loadOverview(data.selected_period)
    } catch (err) {
      setError(err instanceof Error ? err.message : '發送通知失敗')
    } finally {
      setNotifying(false)
    }
  }

  const handleOpenManualWithCurrent = () => {
    if (!showManual && data) {
      setMPeriod(data.selected_period)
      if (data.selected_draw) {
        setMSpecial(data.selected_draw.special_prize)
        setMGrand(data.selected_draw.grand_prize)
        setMFirst1(data.selected_draw.first_prizes[0] ?? '')
        setMFirst2(data.selected_draw.first_prizes[1] ?? '')
        setMFirst3(data.selected_draw.first_prizes[2] ?? '')
        setMAdd6(data.selected_draw.additional_sixth.join(','))
      } else {
        setMSpecial('')
        setMGrand('')
        setMFirst1('')
        setMFirst2('')
        setMFirst3('')
        setMAdd6('')
      }
    }
    setShowManual((v) => !v)
  }

  const handleSaveManualDraw = async (e: React.FormEvent) => {
    e.preventDefault()
    setSavingManual(true)
    setError(null)
    try {
      const firsts = [mFirst1, mFirst2, mFirst3].map((x) => x.trim()).filter(Boolean)
      const add6 = mAdd6
        .split(/[,，、\s]+/)
        .map((x) => x.trim())
        .filter(Boolean)
      const saved = await api.saveManualDraw({
        period: mPeriod.trim(),
        special_prize: mSpecial.trim(),
        grand_prize: mGrand.trim(),
        first_prizes: firsts,
        additional_sixth: add6,
      })
      onToast(`已手動儲存 ${saved.period_label} 開獎號碼並重新完成對獎！`)
      setShowManual(false)
      setSelectedPeriod(saved.period)
      loadOverview(saved.period)
    } catch (err) {
      setError(err instanceof Error ? err.message : '儲存開獎號碼失敗')
    } finally {
      setSavingManual(false)
    }
  }

  const handleToggleClaimed = async (entry: InvoiceLotteryEntry) => {
    try {
      const next = !entry.is_claimed
      await api.patchInvoiceMeta(entry.tx_id, { is_claimed: next })
      onToast(
        next
          ? `已將 ${entry.invoice_no_formatted} 標記為「已領獎」（獎金請於實際入帳後手動記帳）`
          : `已取消 ${entry.invoice_no_formatted} 的已領獎標記`,
      )
      loadOverview(selectedPeriod)
    } catch (err) {
      setError(err instanceof Error ? err.message : '更新領獎狀態失敗')
    }
  }

  const handleToggleExcluded = async (entry: InvoiceLotteryEntry) => {
    try {
      const next = !entry.is_excluded
      await api.patchInvoiceMeta(entry.tx_id, {
        is_excluded: next,
        exclude_reason: next ? '手動排除對獎' : undefined,
      })
      onToast(
        next
          ? `已將 ${entry.invoice_no_formatted} 排除對獎`
          : `已恢復 ${entry.invoice_no_formatted} 參與對獎`,
      )
      loadOverview(selectedPeriod)
    } catch (err) {
      setError(err instanceof Error ? err.message : '更新排除狀態失敗')
    }
  }

  const draw = data?.selected_draw ?? null
  const summary = data?.selected_summary

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-amber-50 text-amber-600">
            <Trophy className="h-5 w-5" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold text-slate-900">紙本發票自動對獎中心</h2>
              {data && data.global_unclaimed_count > 0 && (
                <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-bold text-amber-900">
                  <Sparkles className="h-3.5 w-3.5 text-amber-600" />
                  尚有 {data.global_unclaimed_count} 張待領獎（{fmtMoney(data.global_unclaimed_amount)}）
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500">
              每單月 25 日開獎後自動抓取財政部公開獎號並推播 Telegram；僅限紙本一般獎項（統編發票自動排除，領獎請保留紙本）
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={handleOpenManualWithCurrent}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Edit3 className="h-3.5 w-3.5" />
            {showManual ? '收合手動輸入' : '手動輸入獎號'}
          </button>
          {draw && (
            <button
              type="button"
              onClick={handleNotifyPeriod}
              disabled={notifying}
              className="inline-flex items-center gap-1.5 rounded-xl border border-sky-200 bg-sky-50 px-3 py-2 text-xs font-semibold text-sky-700 hover:bg-sky-100 disabled:opacity-50"
            >
              <Bell className="h-3.5 w-3.5" />
              {notifying ? '推播中...' : '推播本期結果至 Telegram'}
            </button>
          )}
          <button
            type="button"
            onClick={handleFetchMof}
            disabled={fetching}
            className="inline-flex items-center gap-1.5 rounded-xl bg-amber-500 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-600 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${fetching ? 'animate-spin' : ''}`} />
            {fetching ? '抓取財政部中...' : '更新財政部最新獎號'}
          </button>
        </div>
      </div>

      {error && (
        <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700">
          {error}
        </div>
      )}

      {/* Collapsible Manual Draw Form */}
      {showManual && (
        <form
          onSubmit={handleSaveManualDraw}
          className="mt-4 space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4"
        >
          <div className="text-xs font-semibold text-slate-700">
            離線備援：手動輸入或修正各期中獎號碼（期別代碼格式如 11509 代表 115年09-10月）
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-[11px] text-slate-600">期別代碼（5碼，如 11509）</label>
              <input
                required
                value={mPeriod}
                onChange={(e) => setMPeriod(e.target.value)}
                placeholder="11509"
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-600">特別獎（1,000萬，8碼）</label>
              <input
                required
                value={mSpecial}
                onChange={(e) => setMSpecial(e.target.value)}
                placeholder="8位數字"
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-600">特獎（200萬，8碼）</label>
              <input
                required
                value={mGrand}
                onChange={(e) => setMGrand(e.target.value)}
                placeholder="8位數字"
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-600">頭獎第 1 組（8碼）</label>
              <input
                required
                value={mFirst1}
                onChange={(e) => setMFirst1(e.target.value)}
                placeholder="8位數字"
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-600">頭獎第 2 組（8碼）</label>
              <input
                value={mFirst2}
                onChange={(e) => setMFirst2(e.target.value)}
                placeholder="8位數字"
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-600">頭獎第 3 組（8碼）</label>
              <input
                value={mFirst3}
                onChange={(e) => setMFirst3(e.target.value)}
                placeholder="8位數字"
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs"
              />
            </div>
          </div>
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="w-full sm:w-64">
              <label className="mb-1 block text-[11px] text-slate-600">增開六獎（選填，3碼，多組逗號分隔）</label>
              <input
                value={mAdd6}
                onChange={(e) => setMAdd6(e.target.value)}
                placeholder="例：123, 456（若當期無則留空）"
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs"
              />
            </div>
            <button
              type="submit"
              disabled={savingManual}
              className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {savingManual ? '儲存中...' : '儲存並立即對獎'}
            </button>
          </div>
        </form>
      )}

      {/* Period Selector Pills */}
      {data && (
        <div className="mt-4 flex flex-wrap items-center gap-1.5">
          {data.periods.slice(0, 12).map((p) => {
            const active = p.period === data.selected_period
            return (
              <button
                key={p.period}
                type="button"
                onClick={() => handleSelectPeriod(p.period)}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? 'bg-indigo-600 text-white shadow-xs'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                <span>{p.period_label}</span>
                <span
                  className={`rounded-full px-1.5 py-0.2 text-[10px] tabular-nums ${
                    active ? 'bg-white/20 text-white' : 'bg-white text-slate-600'
                  }`}
                >
                  {p.invoice_count}張
                </span>
                {p.won_count > 0 && (
                  <span className="rounded-full bg-amber-300 px-1.5 py-0.2 text-[10px] font-bold text-amber-950">
                    中{p.won_count}
                  </span>
                )}
              </button>
            )
          })}
        </div>
      )}

      {/* Winning Numbers Banner */}
      {data && (
        <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50/80 p-4">
          {draw ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-bold text-slate-900">{draw.period_label} 中獎號碼</span>
                  <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[10px] font-medium text-slate-700">
                    {draw.source === 'manual' ? '手動輸入' : '財政部官方 RSS'}
                  </span>
                  {draw.notified_at ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-medium text-emerald-800">
                      <CheckCircle2 className="h-3 w-3" />
                      Telegram 已通知（{draw.notified_at.replace('T', ' ').slice(0, 16)}）
                    </span>
                  ) : (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-medium text-amber-800">
                      尚未推播 Telegram
                    </span>
                  )}
                </div>

                {draw.claim_start && draw.claim_end && (
                  <div className="inline-flex items-center gap-1.5 text-xs text-slate-600 tabular-nums">
                    <CalendarClock className="h-3.5 w-3.5 text-slate-400" />
                    <span>
                      領獎期限：{draw.claim_start} ～ {draw.claim_end}
                    </span>
                    {draw.is_expired ? (
                      <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-semibold text-rose-700">
                        已逾期
                      </span>
                    ) : draw.days_left_to_claim !== null ? (
                      <span className="rounded-full bg-sky-100 px-2 py-0.5 text-[10px] font-semibold text-sky-800">
                        剩 {draw.days_left_to_claim} 天
                      </span>
                    ) : null}
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                <div className="rounded-lg border border-rose-200 bg-white px-3 py-2">
                  <div className="text-[11px] font-medium text-rose-600">特別獎（1,000 萬）</div>
                  <div className="mt-0.5 font-mono text-base font-bold tracking-wider text-rose-700">
                    {draw.special_prize}
                  </div>
                </div>
                <div className="rounded-lg border border-amber-200 bg-white px-3 py-2">
                  <div className="text-[11px] font-medium text-amber-700">特獎（200 萬）</div>
                  <div className="mt-0.5 font-mono text-base font-bold tracking-wider text-amber-800">
                    {draw.grand_prize}
                  </div>
                </div>
                <div className="rounded-lg border border-indigo-200 bg-white px-3 py-2">
                  <div className="text-[11px] font-medium text-indigo-700">
                    頭獎～六獎（20 萬 ～ 200 元）
                  </div>
                  <div className="mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5 font-mono text-sm font-bold tracking-wider text-indigo-900">
                    {draw.first_prizes.map((fp) => (
                      <span key={fp}>
                        {fp.slice(0, 5)}
                        <span className="text-rose-600">{fp.slice(5)}</span>
                      </span>
                    ))}
                  </div>
                </div>
              </div>

              {draw.additional_sixth.length > 0 && (
                <div className="text-xs text-slate-600">
                  增開六獎（200 元）：
                  <span className="ml-1 font-mono font-bold text-rose-600">
                    {draw.additional_sixth.join('、')}
                  </span>
                </div>
              )}
            </div>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-sm font-semibold text-slate-800">
                  {data.selected_period_label} 尚未取得開獎號碼
                </div>
                <div className="text-xs text-slate-500">
                  預計開獎日：{data.selected_draw_date}。若已過開獎日，請點右上角「更新財政部最新獎號」或「手動輸入獎號」。
                </div>
              </div>
              <span className="rounded-full bg-slate-200 px-3 py-1 text-xs font-medium text-slate-700">
                等待開獎中
              </span>
            </div>
          )}
        </div>
      )}

      {/* KPI Strip for Selected Period */}
      {summary && (
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white px-3.5 py-2.5">
            <div className="text-[11px] text-slate-500">本期收錄發票</div>
            <div className="mt-0.5 text-lg font-bold text-slate-900 tabular-nums">
              {summary.invoice_count} <span className="text-xs font-normal text-slate-500">張</span>
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white px-3.5 py-2.5">
            <div className="text-[11px] text-slate-500">參與對獎張數</div>
            <div className="mt-0.5 text-lg font-bold text-indigo-700 tabular-nums">
              {summary.eligible_count} <span className="text-xs font-normal text-slate-500">張</span>
            </div>
          </div>
          <div
            className={`rounded-xl border px-3.5 py-2.5 ${
              summary.won_count > 0
                ? 'border-amber-300 bg-amber-50/70'
                : 'border-slate-200 bg-white'
            }`}
          >
            <div className="text-[11px] text-slate-600">本期中獎 / 總獎金</div>
            <div
              className={`mt-0.5 text-lg font-bold tabular-nums ${
                summary.won_count > 0 ? 'text-amber-800' : 'text-slate-700'
              }`}
            >
              {summary.won_count} 張 · {fmtMoney(summary.total_prize_amount)}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white px-3.5 py-2.5">
            <div className="text-[11px] text-slate-500">統編／手動排除</div>
            <div className="mt-0.5 text-lg font-bold text-slate-600 tabular-nums">
              {summary.excluded_count} <span className="text-xs font-normal text-slate-500">張</span>
            </div>
          </div>
        </div>
      )}

      {/* Invoice List Table */}
      <div className="mt-4 overflow-x-auto">
        {loading && !data ? (
          <div className="py-8 text-center text-xs text-slate-400">載入發票對獎清單中...</div>
        ) : data && data.invoices.length > 0 ? (
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 text-slate-500">
              <tr>
                <th className="py-2 pr-3 font-medium">對獎狀態</th>
                <th className="py-2 pr-3 font-medium">發票字軌</th>
                <th className="py-2 pr-3 font-medium">消費日期</th>
                <th className="py-2 pr-3 text-right font-medium">消費金額</th>
                <th className="py-2 pr-3 font-medium">帳戶 / 備註</th>
                <th className="py-2 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.invoices.map((inv) => {
                const isHighlight = inv.status === 'won'
                return (
                  <tr
                    key={inv.tx_id}
                    className={
                      isHighlight
                        ? 'bg-amber-50/70 hover:bg-amber-50'
                        : inv.status === 'claimed'
                          ? 'bg-emerald-50/40 hover:bg-emerald-50/70'
                          : 'hover:bg-slate-50'
                    }
                  >
                    <td className="whitespace-nowrap py-2.5 pr-3">
                      {inv.status === 'won' && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-500 px-2.5 py-0.5 text-[11px] font-bold text-white shadow-xs">
                          <Award className="h-3 w-3" />
                          {inv.prize_name} {fmtMoney(inv.prize_amount)}
                        </span>
                      )}
                      {inv.status === 'claimed' && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800">
                          <CheckCircle2 className="h-3 w-3" />
                          已領獎（{inv.prize_name}）
                        </span>
                      )}
                      {inv.status === 'pending' && (
                        <span className="rounded-full bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-700">
                          待開獎
                        </span>
                      )}
                      {inv.status === 'not_won' && (
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-500">
                          未中獎
                        </span>
                      )}
                      {inv.status === 'excluded' && (
                        <span
                          title={inv.exclude_reason ?? ''}
                          className="inline-flex items-center gap-1 rounded-full bg-slate-200 px-2 py-0.5 text-[11px] text-slate-600"
                        >
                          <Ban className="h-3 w-3" />
                          {inv.buyer_ban ? `統編 ${inv.buyer_ban}` : '已排除'}
                        </span>
                      )}
                    </td>
                    <td className="whitespace-nowrap py-2.5 pr-3">
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono font-bold text-slate-900">
                          {inv.invoice_no_formatted}
                        </span>
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500">
                          {KIND_LABELS[inv.invoice_kind] ?? inv.invoice_kind}
                        </span>
                      </div>
                    </td>
                    <td className="whitespace-nowrap py-2.5 pr-3 text-slate-600 tabular-nums">
                      {inv.invoice_date}
                    </td>
                    <td className="whitespace-nowrap py-2.5 pr-3 text-right font-semibold text-slate-800 tabular-nums">
                      {fmtMoney(inv.amount, inv.currency)}
                    </td>
                    <td className="max-w-xs truncate py-2.5 pr-3 text-slate-600" title={inv.note}>
                      <span className="font-medium text-slate-700">{inv.account_name ?? '—'}</span>
                      {inv.note ? ` · ${inv.note}` : ''}
                    </td>
                    <td className="whitespace-nowrap py-2.5 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        {(inv.status === 'won' || inv.status === 'claimed') && (
                          <button
                            type="button"
                            onClick={() => handleToggleClaimed(inv)}
                            className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                              inv.is_claimed
                                ? 'border border-slate-300 bg-white text-slate-600 hover:bg-slate-100'
                                : 'bg-emerald-600 text-white hover:bg-emerald-700'
                            }`}
                          >
                            {inv.is_claimed ? '取消已領' : '標記已領獎'}
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => handleToggleExcluded(inv)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-100"
                          title={inv.is_excluded ? '恢復參與對獎' : '標記不參與對獎'}
                        >
                          {inv.is_excluded ? (
                            <>
                              <RotateCcw className="h-3 w-3" />
                              恢復對獎
                            </>
                          ) : (
                            '排除'
                          )}
                        </button>
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        ) : (
          <div className="py-8 text-center text-xs text-slate-400">
            本期尚無收錄任何紙本發票字軌（透過上方拍照掃描電子／傳統發票，或在「記一筆」填寫發票號碼就會自動出現在此對獎）。
          </div>
        )}
      </div>
    </div>
  )
}
