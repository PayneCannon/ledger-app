import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  CloudDownload,
  KeyRound,
  MessageSquareText,
  PlugZap,
  RefreshCw,
  Save,
  Send,
  Sparkles,
  XCircle,
} from 'lucide-react'
import { api, fmtMoney } from '../api'
import { AccountCascader } from '../components/AccountCascader'
import { CategoryCascader } from '../components/CategoryCascader'
import { InvoiceLotteryPanel } from '../components/InvoiceLotteryPanel'
import type {
  Account,
  Category,
  QuickParsePreview,
  ScannedInvoice,
  SyncConfig,
  SyncLogItem,
} from '../types'

interface SyncCenterPageProps {
  accounts: Account[]
  categories: Category[]
  refreshKey: number
  onDataChanged: () => void
}

const EXAMPLE_COMMANDS = [
  '午餐 150',
  '全聯 520 國旅',
  '收入 鐘點 3200 玉山',
  '領錢 5000 玉山',
  '墊學校 文具 420 現金',
  '聚餐 1200 國旅 自己300 墊小明450 小華450',
  '/cash 1350',
]

const SOURCE_LABELS: Record<string, string> = {
  tg_text: 'Telegram 文字',
  tg_photo: 'Telegram 發票',
  tg_callback: 'Telegram 按鈕',
  web_quick: '網頁快記',
  web_invoice: '網頁發票掃描',
  invoice_lottery: '發票自動對獎',
}

export function SyncCenterPage({
  accounts,
  categories,
  refreshKey,
  onDataChanged,
}: SyncCenterPageProps) {
  // 1. Quick text parser state
  const [quickText, setQuickText] = useState('')
  const [quickPreview, setQuickPreview] = useState<QuickParsePreview | null>(null)
  const [quickError, setQuickError] = useState<string | null>(null)
  const [quickBusy, setQuickBusy] = useState(false)

  // 2. Offline invoice scanner state (E-Invoice QR + Traditional Receipt OCR)
  const [invCaption, setInvCaption] = useState('')
  const [scanning, setScanning] = useState(false)
  const [scanError, setScanError] = useState<string | null>(null)
  const [scanned, setScanned] = useState<ScannedInvoice | null>(null)
  const [invNoEdit, setInvNoEdit] = useState('')
  const [invDateEdit, setInvDateEdit] = useState('')
  const [invAmountEdit, setInvAmountEdit] = useState('')
  const [invAccountId, setInvAccountId] = useState<number>(0)
  const [invCategoryId, setInvCategoryId] = useState<number>(0)
  const [invNote, setInvNote] = useState('')
  const [invAdvanceGroup, setInvAdvanceGroup] = useState('')
  const [committingInv, setCommittingInv] = useState(false)

  // 3. GAS + Telegram sync config state
  const [cfg, setCfg] = useState<SyncConfig>({
    tg_bot_token: '',
    has_tg_bot_token: false,
    tg_user_id: '',
    gas_webhook_url: '',
    gas_sync_secret: '',
    has_gas_sync_secret: false,
    auto_sync_on_startup: true,
    auto_sync_interval_sec: 0,
  })
  const [savingCfg, setSavingCfg] = useState(false)
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState<{
    telegram: { ok: boolean; detail: string }
    gas: { ok: boolean; detail: string }
  } | null>(null)
  const [syncing, setSyncing] = useState(false)

  // 4. Logs & toast
  const [logs, setLogs] = useState<SyncLogItem[]>([])
  const [toast, setToast] = useState<string | null>(null)

  const expenseCategories = categories.filter((c) => c.tx_type === 'expense' && c.is_active !== false)

  const showToast = (msg: string) => {
    setToast(msg)
    setTimeout(() => setToast(null), 5000)
  }

  const loadSyncState = () => {
    Promise.all([api.getSyncConfig(), api.getSyncLogs(30)])
      .then(([c, l]) => {
        setCfg(c)
        setLogs(l.items)
      })
      .catch(() => {})
  }

  useEffect(() => {
    loadSyncState()
  }, [refreshKey])

  // --- Quick text handlers ---
  const handlePreviewText = async (inputText?: string) => {
    const val = (inputText ?? quickText).trim()
    if (!val) return
    setQuickError(null)
    setQuickBusy(true)
    try {
      const res = await api.quickParse(val)
      setQuickPreview(res)
    } catch (err) {
      setQuickPreview(null)
      setQuickError(err instanceof Error ? err.message : '解析失敗')
    } finally {
      setQuickBusy(false)
    }
  }

  const handleCommitText = async () => {
    if (!quickText.trim()) return
    setQuickError(null)
    setQuickBusy(true)
    try {
      const res = await api.quickCommit(quickText.trim())
      showToast(`已入帳：${res.summary}`)
      setQuickText('')
      setQuickPreview(null)
      onDataChanged()
      loadSyncState()
    } catch (err) {
      setQuickError(err instanceof Error ? err.message : '寫入失敗')
    } finally {
      setQuickBusy(false)
    }
  }

  // --- Invoice scan handlers ---
  const handleInvoiceFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setScanError(null)
    setScanned(null)
    setScanning(true)
    try {
      const res = await api.scanInvoicePhoto(file, invCaption)
      setScanned(res)
      setInvNoEdit(res.invoice_no)
      setInvDateEdit(res.invoice_date)
      setInvAmountEdit(res.total_amount > 0 ? String(res.total_amount) : '')
      setInvAccountId(res.suggested_account_id ?? accounts[0]?.id ?? 0)
      setInvCategoryId(res.suggested_category_id ?? expenseCategories[0]?.id ?? 0)
      setInvNote(res.suggested_note)
      setInvAdvanceGroup(res.advance_group ?? '')
    } catch (err) {
      setScanError(err instanceof Error ? err.message : '解碼失敗')
    } finally {
      setScanning(false)
      e.target.value = ''
    }
  }

  const handleCommitInvoice = async () => {
    if (!scanned) return
    const parsedAmt = parseFloat(invAmountEdit)
    if (!invNoEdit.trim()) {
      setScanError('請確認發票字軌號碼')
      return
    }
    if (Number.isNaN(parsedAmt) || parsedAmt <= 0) {
      setScanError('請輸入大於 0 的有效發票金額')
      return
    }
    setScanError(null)
    setCommittingInv(true)
    try {
      const res = await api.commitScannedInvoice({
        invoice_no: invNoEdit.trim().toUpperCase(),
        invoice_date: invDateEdit || scanned.invoice_date,
        amount: parsedAmt,
        account_id: invAccountId,
        category_id: invAdvanceGroup.trim() ? null : invCategoryId || null,
        note: invNote.trim() || scanned.summary_note,
        advance_group: invAdvanceGroup.trim() || null,
        invoice_kind: scanned.invoice_kind,
        buyer_ban: scanned.buyer_ban || null,
        seller_ban: scanned.seller_ban || null,
      })
      showToast(res.summary)
      setScanned(null)
      setInvCaption('')
      onDataChanged()
      loadSyncState()
    } catch (err) {
      setScanError(err instanceof Error ? err.message : '發票入帳失敗')
    } finally {
      setCommittingInv(false)
    }
  }

  // --- GAS / Telegram config handlers ---
  const handleSaveCfg = async (e: React.FormEvent) => {
    e.preventDefault()
    setSavingCfg(true)
    try {
      const updated = await api.saveSyncConfig(cfg)
      setCfg(updated)
      showToast('已儲存 Telegram 與 GAS 同步設定（僅存於本機 SQLite）')
    } catch (err) {
      alert(err instanceof Error ? err.message : '儲存失敗')
    } finally {
      setSavingCfg(false)
    }
  }

  const handleGenerateSecret = async () => {
    const { secret } = await api.generateSyncSecret()
    setCfg((prev) => ({ ...prev, gas_sync_secret: secret, has_gas_sync_secret: true }))
    showToast('已產生強隨機 Sync Secret，請一併貼入 Google Apps Script 指令碼屬性！')
  }

  const handleTestConn = async () => {
    setTesting(true)
    setTestResult(null)
    try {
      const res = await api.testSyncConnection()
      setTestResult(res)
    } finally {
      setTesting(false)
    }
  }

  const handleSyncNow = async () => {
    setSyncing(true)
    try {
      const res = await api.runSyncNow()
      showToast(
        res.pulled === 0
          ? '雲端暫存信箱目前是空的，無待同步項目。'
          : `同步完成！拉取 ${res.pulled} 筆、處理 ${res.processed} 筆，並已立即清空雲端暫存 ${res.wiped} 筆。`,
      )
      onDataChanged()
      loadSyncState()
    } catch (err) {
      alert(err instanceof Error ? err.message : '同步失敗')
    } finally {
      setSyncing(false)
    }
  }

  return (
    <div className="space-y-6">
      {toast && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{toast}</span>
        </div>
      )}

      {/* Top Row: Quick Text Parser + Offline Invoice Scanner */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Card 1: Local Smart Text Parser */}
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
              <MessageSquareText className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-slate-900">智慧文字快記（與 Telegram 同引擎）</h2>
              <p className="text-xs text-slate-500">
                零 AI 成本、已學習你 10 年歷史詞彙，支援一般記帳、領錢、拆帳代墊與現金盤點
              </p>
            </div>
          </div>

          <div className="mt-4 flex gap-2">
            <input
              value={quickText}
              onChange={(e) => setQuickText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  handlePreviewText()
                }
              }}
              placeholder="輸入例如：全聯 520 國旅、或 聚餐 1200 國旅 自己300 墊小明450 小華450"
              className="flex-1 rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:border-indigo-500 focus:outline-none"
            />
            <button
              type="button"
              onClick={() => handlePreviewText()}
              disabled={quickBusy || !quickText.trim()}
              className="inline-flex items-center gap-1 rounded-xl bg-slate-100 px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-200 disabled:opacity-40"
            >
              <Sparkles className="h-3.5 w-3.5" />
              解析預覽
            </button>
          </div>

          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {EXAMPLE_COMMANDS.map((cmd) => (
              <button
                key={cmd}
                type="button"
                onClick={() => {
                  setQuickText(cmd)
                  handlePreviewText(cmd)
                }}
                className="rounded-lg bg-slate-50 px-2 py-1 text-[11px] text-slate-600 ring-1 ring-slate-200 hover:bg-indigo-50 hover:text-indigo-700 hover:ring-indigo-200"
              >
                {cmd}
              </button>
            ))}
          </div>

          {quickError && (
            <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700">
              {quickError}
            </div>
          )}

          {quickPreview && (
            <div className="mt-4 rounded-xl border border-indigo-200 bg-indigo-50/60 p-4">
              <div className="text-xs font-medium text-indigo-700">解析結果預覽：</div>
              <div className="mt-1 text-sm font-semibold text-slate-900">{quickPreview.preview}</div>
              <div className="mt-3 flex justify-end">
                <button
                  type="button"
                  onClick={handleCommitText}
                  disabled={quickBusy}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  <Send className="h-3.5 w-3.5" />
                  確認寫入帳本
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Card 2: Offline Taiwan Paper Invoice Scanner (E-Invoice QR + Traditional OCR) */}
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-teal-50 text-teal-600">
              <Camera className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                紙本發票離線掃描（電子雙 QR ＋ 傳統發票 OCR）
              </h2>
              <p className="text-xs text-slate-500">
                100% 本機離線辨識（zxing-cpp ＋ RapidOCR），自動分流電子／傳統發票、字軌防重複並納入對獎
              </p>
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <input
              value={invCaption}
              onChange={(e) => setInvCaption(e.target.value)}
              placeholder="選填品名／金額／帳戶（如：便當 120 現金，或 國旅）"
              className="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-xs focus:border-teal-500 focus:outline-none"
            />
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl bg-teal-600 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-700">
              <Camera className="h-4 w-4" />
              {scanning ? '離線辨識中...' : '上傳發票照片'}
              <input
                type="file"
                accept="image/*"
                onChange={handleInvoiceFile}
                disabled={scanning}
                className="hidden"
              />
            </label>
          </div>

          {scanError && (
            <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700">
              {scanError}
            </div>
          )}

          {scanned && (
            <div className="mt-4 space-y-3 rounded-xl border border-teal-200 bg-teal-50/50 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  {scanned.invoice_kind === 'traditional_ocr' ? (
                    <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-800">
                      傳統發票離線 OCR（{scanned.ocr_engine === 'windows_ocr' ? 'Windows OCR' : 'RapidOCR'}）
                    </span>
                  ) : (
                    <span className="rounded-full bg-teal-100 px-2.5 py-0.5 text-[11px] font-semibold text-teal-800">
                      {scanned.has_right_qr ? '電子發票雙 QR 完整解碼' : '電子發票左 QR 解碼'}
                    </span>
                  )}
                  {scanned.buyer_ban && (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900">
                      統編 {scanned.buyer_ban}（將自動排除對獎）
                    </span>
                  )}
                </div>
                {Number(invAmountEdit) > 0 && (
                  <div className="text-base font-bold text-rose-600 tabular-nums">
                    {fmtMoney(Number(invAmountEdit))}
                  </div>
                )}
              </div>

              {/* Editable core fields (invoice_no, date, amount) for quick 2-sec verification */}
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                <div>
                  <label className="mb-0.5 block text-[10px] font-medium text-slate-500">發票字軌（10碼）</label>
                  <input
                    value={invNoEdit}
                    onChange={(e) => setInvNoEdit(e.target.value.toUpperCase())}
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs font-bold text-slate-900"
                  />
                </div>
                <div>
                  <label className="mb-0.5 block text-[10px] font-medium text-slate-500">發票日期</label>
                  <input
                    type="date"
                    value={invDateEdit}
                    onChange={(e) => setInvDateEdit(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="mb-0.5 block text-[10px] font-medium text-slate-500">合計金額（NT$）</label>
                  <input
                    type="number"
                    step="any"
                    value={invAmountEdit}
                    onChange={(e) => setInvAmountEdit(e.target.value)}
                    placeholder="請核對金額"
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold tabular-nums"
                  />
                </div>
              </div>

              {scanned.is_duplicate && (
                <div className="flex items-center gap-2 rounded-lg bg-amber-100 px-3 py-2 text-xs font-medium text-amber-900">
                  <AlertTriangle className="h-4 w-4 shrink-0" />
                  注意：此發票字軌已存在於帳本（交易 #{scanned.duplicate_tx_id}），系統將阻擋重複入帳。
                </div>
              )}

              {scanned.ocr_warnings && scanned.ocr_warnings.length > 0 && (
                <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">
                  {scanned.ocr_warnings.map((w, i) => (
                    <div key={i}>• {w}</div>
                  ))}
                </div>
              )}

              {scanned.items.length > 0 && (
                <div className="max-h-28 overflow-y-auto rounded-lg bg-white p-2.5 text-xs">
                  {scanned.items.map((it, idx) => (
                    <div key={idx} className="flex justify-between py-0.5 text-slate-700">
                      <span>
                        {it.name} ×{it.qty}
                      </span>
                      <span className="tabular-nums">{fmtMoney(it.subtotal)}</span>
                    </div>
                  ))}
                </div>
              )}

              {scanned.ocr_raw_text && (
                <details className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs">
                  <summary className="cursor-pointer font-medium text-slate-600 select-none">
                    檢視傳統發票 OCR 原始辨識文字（供核對字軌或參考品名）
                  </summary>
                  <pre className="mt-2 max-h-36 overflow-y-auto whitespace-pre-wrap break-all rounded bg-slate-50 p-2 font-mono text-[11px] text-slate-700">
                    {scanned.ocr_raw_text}
                  </pre>
                </details>
              )}

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                <AccountCascader
                  accounts={accounts}
                  value={invAccountId}
                  onChange={setInvAccountId}
                  size="sm"
                />
                <CategoryCascader
                  categories={categories}
                  txType="expense"
                  value={invCategoryId}
                  onChange={(id) => setInvCategoryId(id)}
                  disabled={Boolean(invAdvanceGroup.trim())}
                  size="sm"
                />
                <input
                  value={invAdvanceGroup}
                  onChange={(e) => setInvAdvanceGroup(e.target.value)}
                  placeholder="若是代墊，填對象如 學校"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                />
              </div>

              <div className="flex items-center gap-2">
                <input
                  value={invNote}
                  onChange={(e) => setInvNote(e.target.value)}
                  placeholder="購買項目／備註（可自行補充）"
                  className="flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                />
                <button
                  type="button"
                  onClick={handleCommitInvoice}
                  disabled={committingInv || scanned.is_duplicate}
                  className="rounded-xl bg-teal-600 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-700 disabled:opacity-40"
                >
                  {committingInv ? '寫入中...' : '確認入帳'}
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Card 3: GAS + Telegram Sync Configuration */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-sky-50 text-sky-600">
              <CloudDownload className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Telegram ＋ Google Apps Script 免費暫存信箱設定（方案 B）
              </h2>
              <p className="text-xs text-slate-500">
                關機時由免費 GAS 秒回暫存（不存歷史資料與照片）；開機後本機自動拉回入帳並立即清空雲端暫存。詳細步驟請見 docs/PHASE2_GAS_TELEGRAM_GUIDE.md
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleTestConn}
              disabled={testing}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <PlugZap className="h-4 w-4" />
              {testing ? '測試中...' : '測試連線'}
            </button>
            <button
              type="button"
              onClick={handleSyncNow}
              disabled={syncing}
              className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
            >
              <RefreshCw className={`h-4 w-4 ${syncing ? 'animate-spin' : ''}`} />
              {syncing ? '同步中...' : '立即同步並清空雲端暫存'}
            </button>
          </div>
        </div>

        {testResult && (
          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div
              className={`flex items-center gap-2 rounded-xl border px-4 py-3 text-xs font-medium ${
                testResult.telegram.ok
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                  : 'border-rose-200 bg-rose-50 text-rose-700'
              }`}
            >
              {testResult.telegram.ok ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}
              <span>Telegram Bot：{testResult.telegram.detail}</span>
            </div>
            <div
              className={`flex items-center gap-2 rounded-xl border px-4 py-3 text-xs font-medium ${
                testResult.gas.ok
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                  : 'border-rose-200 bg-rose-50 text-rose-700'
              }`}
            >
              {testResult.gas.ok ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}
              <span>GAS 暫存信箱：{testResult.gas.detail}</span>
            </div>
          </div>
        )}

        <form onSubmit={handleSaveCfg} className="mt-4 space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">
                Telegram Bot Token（向 @BotFather 取得）
              </label>
              <input
                value={cfg.tg_bot_token}
                onChange={(e) => setCfg({ ...cfg, tg_bot_token: e.target.value })}
                placeholder="例如 123456789:AAHxxxxxxxxxxxxxxxxxxxx"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">
                你的 Telegram User ID 白名單（純數字，防陌生人傳訊）
              </label>
              <input
                value={cfg.tg_user_id}
                onChange={(e) => setCfg({ ...cfg, tg_user_id: e.target.value })}
                placeholder="傳 /myid 給你的 Bot 即可取得"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">
                GAS 網頁應用程式網址（結尾為 /exec）
              </label>
              <input
                value={cfg.gas_webhook_url}
                onChange={(e) => setCfg({ ...cfg, gas_webhook_url: e.target.value })}
                placeholder="https://script.google.com/macros/s/xxxx/exec"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">
                GAS Sync Secret 同步密鑰（與 Apps Script 屬性一致）
              </label>
              <div className="flex gap-2">
                <input
                  value={cfg.gas_sync_secret}
                  onChange={(e) => setCfg({ ...cfg, gas_sync_secret: e.target.value })}
                  placeholder="點擊右側自動產生強隨機密鑰"
                  className="flex-1 rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs focus:border-indigo-500 focus:outline-none"
                />
                <button
                  type="button"
                  onClick={handleGenerateSecret}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  產生密鑰
                </button>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-4 border-t border-slate-100 pt-3">
            <div className="flex flex-wrap items-center gap-4 text-xs text-slate-700">
              <label className="inline-flex cursor-pointer items-center gap-2">
                <input
                  type="checkbox"
                  checked={cfg.auto_sync_on_startup}
                  onChange={(e) => setCfg({ ...cfg, auto_sync_on_startup: e.target.checked })}
                  className="rounded accent-indigo-600"
                />
                <span>啟動記帳系統時自動拉取雲端暫存</span>
              </label>

              <div className="flex items-center gap-1.5">
                <span>開啟期間背景定時輪詢：</span>
                <select
                  value={cfg.auto_sync_interval_sec}
                  onChange={(e) => setCfg({ ...cfg, auto_sync_interval_sec: Number(e.target.value) })}
                  className="rounded-lg border border-slate-300 px-2 py-1 text-xs"
                >
                  <option value={0}>關閉（僅開機／手動同步）</option>
                  <option value={30}>每 30 秒</option>
                  <option value={60}>每 1 分鐘</option>
                  <option value={300}>每 5 分鐘</option>
                </select>
              </div>
            </div>

            <button
              type="submit"
              disabled={savingCfg}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Save className="h-4 w-4" />
              {savingCfg ? '儲存中...' : '儲存設定'}
            </button>
          </div>
        </form>
      </div>

      {/* Card 4: Recent Sync Logs */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-base font-semibold text-slate-900">最近同步與快記紀錄</h2>
          <span className="text-xs text-slate-400">最近 {logs.length} 筆</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 text-slate-500">
              <tr>
                <th className="py-2 pr-3 font-medium">時間</th>
                <th className="py-2 pr-3 font-medium">來源</th>
                <th className="py-2 pr-3 font-medium">原始訊息／字軌</th>
                <th className="py-2 pr-3 font-medium">狀態</th>
                <th className="py-2 font-medium">處理結果摘要</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {logs.map((l) => (
                <tr key={l.id} className="hover:bg-slate-50">
                  <td className="whitespace-nowrap py-2.5 pr-3 text-slate-500 tabular-nums">
                    {l.synced_at.replace('T', ' ').slice(0, 16)}
                  </td>
                  <td className="whitespace-nowrap py-2.5 pr-3 font-medium text-slate-700">
                    {SOURCE_LABELS[l.source] ?? l.source}
                  </td>
                  <td className="max-w-xs truncate py-2.5 pr-3 text-slate-600">
                    {l.raw_input || l.external_id || '—'}
                  </td>
                  <td className="whitespace-nowrap py-2.5 pr-3">
                    {l.status === 'ok' ? (
                      <span className="rounded-full bg-emerald-50 px-2 py-0.5 font-medium text-emerald-700">
                        已入帳
                      </span>
                    ) : l.status === 'undone' ? (
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 font-medium text-slate-600">
                        已撤銷
                      </span>
                    ) : (
                      <span className="rounded-full bg-rose-50 px-2 py-0.5 font-medium text-rose-700">
                        {l.status}
                      </span>
                    )}
                  </td>
                  <td className="py-2.5 text-slate-700">{l.summary || l.error_message || '—'}</td>
                </tr>
              ))}
              {logs.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-slate-400">
                    尚無同步或快記紀錄，試試上方「智慧文字快記」或「上傳發票照片」！
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Card 5: Paper Invoice Lottery Center (moved to bottom due to bi-monthly usage) */}
      <InvoiceLotteryPanel refreshKey={refreshKey} onToast={showToast} />
    </div>
  )
}
