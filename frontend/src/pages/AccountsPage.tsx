import { useEffect, useMemo, useState } from 'react'
import {
  Archive,
  Banknote,
  Calendar,
  Check,
  CheckCircle2,
  DatabaseBackup,
  Download,
  Edit3,
  FolderTree,
  Landmark,
  Plus,
  RotateCcw,
  Save,
  Search,
  Upload,
  X,
} from 'lucide-react'
import { ACCOUNT_TYPE_LABELS, ACCOUNT_TYPE_ORDER, api, fmtMoney } from '../api'
import type { Account, AccountsResponse, Category } from '../types'

interface AccountsPageProps {
  accountsData: AccountsResponse | null
  categories: Category[]
  onDataChanged: () => void
}

export function AccountsPage({ accountsData, categories, onDataChanged }: AccountsPageProps) {
  const [section, setSection] = useState<'accounts' | 'categories'>('accounts')
  const [baselineDate, setBaselineDate] = useState(accountsData?.baseline_date ?? '2026-11-01')
  const [draftBalances, setDraftBalances] = useState<Record<number, string>>({})
  const [savingBaseline, setSavingBaseline] = useState(false)
  const [toast, setToast] = useState<string | null>(null)

  // Account filter
  const [accTypeFilter, setAccTypeFilter] = useState<string>('all')
  const [showInactiveAccs, setShowInactiveAccs] = useState<boolean>(true)

  // Cash count modal
  const [countTarget, setCountTarget] = useState<Account | null>(null)
  const [actualBalance, setActualBalance] = useState('')
  const [countNote, setCountNote] = useState('')
  const [counting, setCounting] = useState(false)

  // New account modal
  const [newAccOpen, setNewAccOpen] = useState(false)
  const [newName, setNewName] = useState('')
  const [newType, setNewType] = useState('bank')
  const [newCurrency, setNewCurrency] = useState('TWD')
  const [newOpening, setNewOpening] = useState('0')

  // Edit account modal
  const [editAccTarget, setEditAccTarget] = useState<Account | null>(null)
  const [editAccName, setEditAccName] = useState('')
  const [editAccType, setEditAccType] = useState('bank')
  const [editAccCurrency, setEditAccCurrency] = useState('TWD')
  const [editAccActive, setEditAccActive] = useState(true)
  const [savingAccEdit, setSavingAccEdit] = useState(false)

  // Import / Restore state
  const [importing, setImporting] = useState(false)
  const [restoring, setRestoring] = useState(false)

  // Category management state
  const [catTypeTab, setCatTypeTab] = useState<'expense' | 'income'>('expense')
  const [catSearch, setCatSearch] = useState('')
  const [showInactiveCats, setShowInactiveCats] = useState(true)

  // New / Edit Category modal
  const [catModalOpen, setCatModalOpen] = useState(false)
  const [editingCat, setEditingCat] = useState<Category | null>(null)
  const [catFormType, setCatFormType] = useState<'expense' | 'income'>('expense')
  const [catFormParent, setCatFormParent] = useState('')
  const [catFormName, setCatFormName] = useState('')
  const [catFormAdvance, setCatFormAdvance] = useState(false)
  const [catFormActive, setCatFormActive] = useState(true)
  const [savingCat, setSavingCat] = useState(false)

  useEffect(() => {
    if (!accountsData) return
    setBaselineDate(accountsData.baseline_date)
    const b: Record<number, string> = {}
    for (const a of accountsData.accounts) {
      b[a.id] = String(a.opening_balance)
    }
    setDraftBalances(b)
  }, [accountsData])

  const showToast = (msg: string) => {
    setToast(msg)
    setTimeout(() => setToast(null), 4500)
  }

  const setFirstOfThisMonth = () => {
    const d = new Date()
    const m = String(d.getMonth() + 1).padStart(2, '0')
    setBaselineDate(`${d.getFullYear()}-${m}-01`)
  }

  const handleSaveBaseline = async () => {
    if (!accountsData) return
    setSavingBaseline(true)
    try {
      const items = accountsData.accounts.map((a) => ({
        account_id: a.id,
        opening_balance: parseFloat(draftBalances[a.id] ?? '0') || 0,
        is_active: a.is_active,
      }))
      await api.batchUpdateBaseline({ baseline_date: baselineDate, items })
      onDataChanged()
      showToast(`已更新基準起算日為 ${baselineDate} 並重算所有帳戶餘額`)
    } catch (err) {
      alert(err instanceof Error ? err.message : '儲存失敗')
    } finally {
      setSavingBaseline(false)
    }
  }

  const handleToggleAccountActive = async (acc: Account) => {
    const nextActive = !acc.is_active
    try {
      await api.updateAccount(acc.id, { is_active: nextActive })
      onDataChanged()
      showToast(
        nextActive
          ? `已重新啟用帳戶「${acc.name}」`
          : `已停用封存帳戶「${acc.name}」（新增記帳選單將自動隱藏，歷史帳務完整保留）`,
      )
    } catch (err) {
      alert(err instanceof Error ? err.message : '更新失敗')
    }
  }

  const handleQuickChangeAccountType = async (acc: Account, nextType: string) => {
    if (nextType === acc.account_type) return
    try {
      await api.updateAccount(acc.id, { account_type: nextType })
      onDataChanged()
      showToast(
        `已將「${acc.name}」歸類至「${ACCOUNT_TYPE_LABELS[nextType] ?? nextType}」`,
      )
    } catch (err) {
      alert(err instanceof Error ? err.message : '更新主類別失敗')
    }
  }

  const openEditAccount = (acc: Account) => {
    setEditAccTarget(acc)
    setEditAccName(acc.name)
    setEditAccType(acc.account_type)
    setEditAccCurrency(acc.currency)
    setEditAccActive(acc.is_active)
  }

  const handleSaveAccountEdit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!editAccTarget || !editAccName.trim()) return
    setSavingAccEdit(true)
    try {
      await api.updateAccount(editAccTarget.id, {
        name: editAccName.trim(),
        account_type: editAccType,
        currency: editAccCurrency,
        is_active: editAccActive,
      })
      setEditAccTarget(null)
      onDataChanged()
      showToast(`已更新帳戶「${editAccName.trim()}」設定`)
    } catch (err) {
      alert(err instanceof Error ? err.message : '更新失敗')
    } finally {
      setSavingAccEdit(false)
    }
  }

  const handleCashCount = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!countTarget) return
    const val = parseFloat(actualBalance)
    if (Number.isNaN(val)) return
    setCounting(true)
    try {
      const res = await api.cashCount(countTarget.id, {
        actual_balance: val,
        note: countNote.trim() || undefined,
      })
      showToast(res.message)
      setCountTarget(null)
      setActualBalance('')
      setCountNote('')
      onDataChanged()
    } catch (err) {
      alert(err instanceof Error ? err.message : '盤點失敗')
    } finally {
      setCounting(false)
    }
  }

  const handleToggleAccountReconcile = async (acc: Account) => {
    const unrec = acc.unreconciled_count ?? 0
    const nextFlag = unrec > 0
    const todayStr = new Date().toISOString().slice(0, 10)
    const msg = nextFlag
      ? `確定將「${acc.name}」截至今日（${todayStr}）的 ${unrec} 筆未核對明細全部標記為已對帳？`
      : `「${acc.name}」目前截至今日已全數對帳，確定取消這些明細的對帳勾選？`
    if (!confirm(msg)) return
    try {
      const res = await api.reconcileAccount(acc.id, { is_reconciled: nextFlag })
      onDataChanged()
      showToast(res.message)
    } catch (err) {
      alert(err instanceof Error ? err.message : '更新對帳狀態失敗')
    }
  }

  const handleBatchReconcileFiltered = async () => {
    const targets = sortedFilteredAccounts.filter((a) => (a.unreconciled_count ?? 0) > 0)
    if (targets.length === 0) return
    const typeLabel =
      accTypeFilter === 'all' ? '目前顯示帳戶' : ACCOUNT_TYPE_LABELS[accTypeFilter] ?? accTypeFilter
    const todayStr = new Date().toISOString().slice(0, 10)
    if (
      !confirm(
        `確定將「${typeLabel}」共 ${targets.length} 個帳戶截至今日（${todayStr}）的所有未核對明細批次標記為已對帳？`,
      )
    ) {
      return
    }
    try {
      const res = await api.batchReconcileAccounts({
        account_ids: targets.map((a) => a.id),
        is_reconciled: true,
      })
      onDataChanged()
      showToast(
        `已將 ${res.account_count} 個帳戶截至 ${res.up_to_date} 的 ${res.updated_count} 筆明細全部標記為已對帳`,
      )
    } catch (err) {
      alert(err instanceof Error ? err.message : '批次對帳失敗')
    }
  }

  const handleCreateAccount = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newName.trim()) return
    try {
      await api.createAccount({
        name: newName.trim(),
        account_type: newType,
        currency: newCurrency,
        opening_balance: parseFloat(newOpening) || 0,
        opening_date: baselineDate,
      })
      setNewAccOpen(false)
      setNewName('')
      setNewOpening('0')
      onDataChanged()
      showToast(`已新增帳戶「${newName.trim()}」`)
    } catch (err) {
      alert(err instanceof Error ? err.message : '新增失敗')
    }
  }

  const handleImportFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setImporting(true)
    try {
      const stats = await api.importSuishouji(file)
      onDataChanged()
      showToast(
        `匯入完成！新增 ${stats.inserted} 筆、略過重複 ${stats.skipped_duplicates} 筆（共 ${stats.total_rows} 筆）`,
      )
    } catch (err) {
      alert(err instanceof Error ? err.message : '匯入失敗')
    } finally {
      setImporting(false)
      e.target.value = ''
    }
  }

  const handleBackup = async () => {
    try {
      const res = await api.backupDb()
      showToast(`備份成功：${res.filename}（${Math.round(res.size_bytes / 1024)} KB）`)
    } catch (err) {
      alert(err instanceof Error ? err.message : '備份失敗')
    }
  }

  const handleRestoreDb = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    if (
      !confirm(
        `確定要從備份檔「${file.name}」還原資料庫嗎？\n\n此操作會覆蓋目前所有帳務資料（系統會在覆蓋前自動將現有資料庫備份至 data/backups/）。`,
      )
    ) {
      return
    }
    setRestoring(true)
    try {
      const res = await api.restoreDb(file)
      onDataChanged()
      const preNote = res.pre_restore_backup
        ? `（原資料已先自動備份為 ${res.pre_restore_backup}）`
        : ''
      showToast(
        `還原完成！共載入 ${res.accounts} 個帳戶、${res.transactions} 筆交易${preNote}`,
      )
    } catch (err) {
      alert(err instanceof Error ? err.message : '還原備份失敗')
    } finally {
      setRestoring(false)
    }
  }

  // --- Category handlers ---
  const openNewCategoryModal = (presetParent = '') => {
    setEditingCat(null)
    setCatFormType(catTypeTab)
    setCatFormParent(presetParent)
    setCatFormName('')
    setCatFormAdvance(false)
    setCatFormActive(true)
    setCatModalOpen(true)
  }

  const openEditCategoryModal = (cat: Category) => {
    setEditingCat(cat)
    setCatFormType(cat.tx_type)
    setCatFormParent(cat.parent_name)
    setCatFormName(cat.name)
    setCatFormAdvance(cat.is_advance_related)
    setCatFormActive(cat.is_active !== false)
    setCatModalOpen(true)
  }

  const handleSaveCategory = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!catFormParent.trim() || !catFormName.trim()) return
    setSavingCat(true)
    try {
      if (editingCat) {
        await api.updateCategory(editingCat.id, {
          parent_name: catFormParent.trim(),
          name: catFormName.trim(),
          tx_type: catFormType,
          is_advance_related: catFormAdvance,
          is_active: catFormActive,
        })
        showToast(`已更新分類「${catFormParent.trim()} / ${catFormName.trim()}」`)
      } else {
        await api.createCategory({
          parent_name: catFormParent.trim(),
          name: catFormName.trim(),
          tx_type: catFormType,
          is_advance_related: catFormAdvance,
          is_active: catFormActive,
        })
        showToast(`已新增分類「${catFormParent.trim()} / ${catFormName.trim()}」`)
      }
      setCatModalOpen(false)
      onDataChanged()
    } catch (err) {
      alert(err instanceof Error ? err.message : '儲存分類失敗')
    } finally {
      setSavingCat(false)
    }
  }

  const handleToggleCategoryActive = async (cat: Category) => {
    const nextActive = cat.is_active === false
    try {
      await api.updateCategory(cat.id, { is_active: nextActive })
      onDataChanged()
      showToast(
        nextActive
          ? `已重新啟用分類「${cat.parent_name} / ${cat.name}」`
          : `已停用封存分類「${cat.parent_name} / ${cat.name}」（新增記帳選單將隱藏，歷史報表不受影響）`,
      )
    } catch (err) {
      alert(err instanceof Error ? err.message : '更新分類失敗')
    }
  }

  const accounts = accountsData?.accounts ?? []

  const sortedFilteredAccounts = useMemo(() => {
    const orderIdx = (t: string) => {
      const idx = ACCOUNT_TYPE_ORDER.indexOf(t)
      return idx === -1 ? 999 : idx
    }
    return [...accounts]
      .filter((a) => {
        if (!showInactiveAccs && !a.is_active) return false
        if (accTypeFilter !== 'all' && a.account_type !== accTypeFilter) return false
        return true
      })
      .sort((a, b) => {
        if (a.is_active !== b.is_active) return a.is_active ? -1 : 1
        const typeDiff = orderIdx(a.account_type) - orderIdx(b.account_type)
        if (typeDiff !== 0) return typeDiff
        if (a.sort_order !== b.sort_order) return a.sort_order - b.sort_order
        return a.name.localeCompare(b.name, 'zh-Hant')
      })
  }, [accounts, accTypeFilter, showInactiveAccs])

  const activeAccCount = accounts.filter((a) => a.is_active).length
  const inactiveAccCount = accounts.length - activeAccCount

  // Category grouping
  const existingParentsForForm = useMemo(() => {
    const set = new Set<string>()
    for (const c of categories) {
      if (c.tx_type === catFormType) set.add(c.parent_name)
    }
    return [...set].sort((a, b) => a.localeCompare(b, 'zh-Hant'))
  }, [categories, catFormType])

  const groupedCategories = useMemo(() => {
    const q = catSearch.trim().toLowerCase()
    const map = new Map<string, Category[]>()
    for (const c of categories) {
      if (c.tx_type !== catTypeTab) continue
      if (!showInactiveCats && c.is_active === false) continue
      if (q && !c.name.toLowerCase().includes(q) && !c.parent_name.toLowerCase().includes(q)) continue
      const list = map.get(c.parent_name)
      if (list) list.push(c)
      else map.set(c.parent_name, [c])
    }
    return [...map.entries()].map(([parentName, items]) => ({
      parentName,
      items: items.sort((a, b) => {
        if ((a.is_active !== false) !== (b.is_active !== false)) {
          return a.is_active !== false ? -1 : 1
        }
        return a.name.localeCompare(b.name, 'zh-Hant')
      }),
    }))
  }, [categories, catTypeTab, catSearch, showInactiveCats])

  const expenseCatCounts = useMemo(() => {
    const list = categories.filter((c) => c.tx_type === 'expense')
    return { total: list.length, active: list.filter((c) => c.is_active !== false).length }
  }, [categories])

  const incomeCatCounts = useMemo(() => {
    const list = categories.filter((c) => c.tx_type === 'income')
    return { total: list.length, active: list.filter((c) => c.is_active !== false).length }
  }, [categories])

  const countDiff =
    countTarget && !Number.isNaN(parseFloat(actualBalance))
      ? Math.round((parseFloat(actualBalance) - countTarget.current_balance) * 100) / 100
      : null

  return (
    <div className="space-y-6">
      {toast && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
          <Check className="h-4 w-4 shrink-0" />
          <span>{toast}</span>
        </div>
      )}

      {/* Section Sub-Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-xl bg-slate-200/70 p-1">
          <button
            type="button"
            onClick={() => setSection('accounts')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold transition ${
              section === 'accounts'
                ? 'bg-white text-indigo-700 shadow-xs'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <Landmark className="h-4 w-4" />
            帳戶管理與基準盤點
            <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">
              {activeAccCount}/{accounts.length}
            </span>
          </button>
          <button
            type="button"
            onClick={() => setSection('categories')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold transition ${
              section === 'categories'
                ? 'bg-white text-indigo-700 shadow-xs'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <FolderTree className="h-4 w-4" />
            收支分類管理
            <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">
              {expenseCatCounts.active + incomeCatCounts.active}/{categories.length}
            </span>
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50">
            <Upload className="h-4 w-4" />
            {importing ? '匯入中...' : '匯入帳務檔 (.xlsx/.csv)'}
            <input
              type="file"
              accept=".xlsx,.xlsm,.csv"
              onChange={handleImportFile}
              disabled={importing}
              className="hidden"
            />
          </label>
          <a
            href={api.getImportTemplateUrl('xlsx')}
            download="import_template.xlsx"
            title="下載 Excel 匯入範本（examples/ 資料夾內亦附 .csv 範本）"
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <Download className="h-4 w-4" />
            下載範本
          </a>
          <button
            onClick={handleBackup}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <DatabaseBackup className="h-4 w-4" />
            一鍵備份資料庫
          </button>
          <label
            title="選擇 .db 備份檔還原資料庫（還原前會自動備份現有資料）"
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-amber-300 bg-amber-50/70 px-3 py-2 text-xs font-medium text-amber-800 hover:bg-amber-100/80"
          >
            <RotateCcw className="h-4 w-4" />
            {restoring ? '還原中...' : '還原備份 (.db)'}
            <input
              type="file"
              accept=".db,.sqlite,.sqlite3"
              onChange={handleRestoreDb}
              disabled={restoring}
              className="hidden"
            />
          </label>
        </div>
      </div>

      {/* ===================== SECTION 1: ACCOUNTS ===================== */}
      {section === 'accounts' && (
        <>
          {/* Top KPI Cards */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <div className="text-xs font-medium text-slate-500">台幣流動資產（現金＋銀行＋行動支付）</div>
              <div className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
                {fmtMoney(accountsData?.summary.twd_liquid_total)}
              </div>
              <div className="mt-1 text-xs text-slate-400">自基準日 {accountsData?.baseline_date} 起精準滾算</div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <div className="text-xs font-medium text-slate-500">信用卡目前未繳餘額</div>
              <div className="mt-2 text-2xl font-bold text-rose-600 tabular-nums">
                {fmtMoney(accountsData?.summary.twd_credit_card_total)}
              </div>
              <div className="mt-1 text-xs text-slate-400">負數代表未繳卡費，繳卡費轉帳後自動歸零</div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <div className="text-xs font-medium text-slate-500">扣除未繳卡費後淨現金</div>
              <div className="mt-2 text-2xl font-bold text-indigo-700 tabular-nums">
                {fmtMoney(accountsData?.summary.twd_net_cash_after_cards)}
              </div>
              <div className="mt-1 text-xs text-slate-400">不含股票投資部位與外幣帳戶</div>
            </div>
          </div>

          {/* Accounts Main Card */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-100 pb-4">
              <div>
                <h2 className="text-base font-semibold text-slate-900">
                  帳戶主類別歸屬、停用封存 &amp; 基準日餘額盤點
                </h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  取消勾選「啟用」即可停用封存不再使用的舊信用卡或帳戶（新增記帳選單會自動隱藏，歷史帳務與報表皆完整保留）；主類別變更即時生效。
                </p>
              </div>
              <button
                onClick={() => setNewAccOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
              >
                <Plus className="h-4 w-4" />
                新增帳戶
              </button>
            </div>

            {/* Baseline Bar */}
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl bg-slate-50 p-3.5">
              <div className="flex flex-wrap items-center gap-3 text-xs">
                <Calendar className="h-4 w-4 text-indigo-600" />
                <span className="font-semibold text-slate-700">餘額起算基準日：</span>
                <input
                  type="date"
                  value={baselineDate}
                  onChange={(e) => setBaselineDate(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-medium text-slate-800"
                />
                <button
                  onClick={setFirstOfThisMonth}
                  className="rounded-lg bg-white px-2.5 py-1.5 font-medium text-indigo-600 ring-1 ring-slate-200 hover:bg-indigo-50"
                >
                  設為本月 1 日
                </button>
              </div>

              <button
                onClick={handleSaveBaseline}
                disabled={savingBaseline}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                <Save className="h-4 w-4" />
                {savingBaseline ? '儲存中...' : '儲存基準日與期初餘額'}
              </button>
            </div>

            {/* Type Filter Pills */}
            <div className="mt-4 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setAccTypeFilter('all')}
                  className={`rounded-lg px-2.5 py-1 font-medium transition ${
                    accTypeFilter === 'all'
                      ? 'bg-indigo-600 text-white'
                      : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                  }`}
                >
                  全部類型 ({accounts.length})
                </button>
                {ACCOUNT_TYPE_ORDER.map((typeKey) => {
                  const cnt = accounts.filter((a) => a.account_type === typeKey).length
                  if (cnt === 0) return null
                  return (
                    <button
                      key={typeKey}
                      type="button"
                      onClick={() => setAccTypeFilter(typeKey)}
                      className={`rounded-lg px-2.5 py-1 font-medium transition ${
                        accTypeFilter === typeKey
                          ? 'bg-indigo-600 text-white'
                          : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                      }`}
                    >
                      {ACCOUNT_TYPE_LABELS[typeKey] ?? typeKey} ({cnt})
                    </button>
                  )
                })}
              </div>

              <div className="flex flex-wrap items-center gap-3">
                {sortedFilteredAccounts.some((a) => (a.unreconciled_count ?? 0) > 0) && (
                  <button
                    type="button"
                    onClick={handleBatchReconcileFiltered}
                    className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 font-medium text-emerald-700 hover:bg-emerald-100"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    將目前篩選帳戶全部對帳 (
                    {sortedFilteredAccounts.filter((a) => (a.unreconciled_count ?? 0) > 0).length} 戶)
                  </button>
                )}
                {inactiveAccCount > 0 && (
                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-slate-600">
                    <input
                      type="checkbox"
                      checked={showInactiveAccs}
                      onChange={(e) => setShowInactiveAccs(e.target.checked)}
                      className="rounded accent-indigo-600"
                    />
                    顯示已封存帳戶 ({inactiveAccCount})
                  </label>
                )}
              </div>
            </div>

            {/* Accounts Table */}
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 text-xs text-slate-500">
                  <tr>
                    <th className="py-2.5 pr-3 font-medium">啟用</th>
                    <th className="py-2.5 pr-3 font-medium">帳戶名稱</th>
                    <th className="py-2.5 pr-3 font-medium">主類別（可直改）</th>
                    <th className="py-2.5 pr-3 font-medium">幣別</th>
                    <th className="py-2.5 pr-3 text-right font-medium">基準日期初餘額</th>
                    <th className="py-2.5 pr-3 text-right font-medium">基準日後筆數</th>
                    <th className="py-2.5 pr-3 text-right font-medium">目前滾算餘額</th>
                    <th className="py-2.5 px-2 text-center font-medium">核對</th>
                    <th className="py-2.5 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {sortedFilteredAccounts.map((acc) => (
                    <tr
                      key={acc.id}
                      className={`hover:bg-slate-50 ${!acc.is_active ? 'bg-slate-50/60 opacity-60' : ''}`}
                    >
                      <td className="py-2.5 pr-3">
                        <input
                          type="checkbox"
                          checked={acc.is_active}
                          onChange={() => handleToggleAccountActive(acc)}
                          title={acc.is_active ? '點擊停用封存（新增記帳時隱藏）' : '點擊重新啟用'}
                          className="h-4 w-4 cursor-pointer rounded accent-indigo-600"
                        />
                      </td>
                      <td className="py-2.5 pr-3">
                        <div className="flex items-center gap-1.5">
                          <span className="font-semibold text-slate-800">{acc.name}</span>
                          {!acc.is_active && (
                            <span className="inline-flex items-center gap-0.5 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                              <Archive className="h-2.5 w-2.5" />
                              已封存
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="py-2.5 pr-3">
                        <select
                          value={acc.account_type}
                          onChange={(e) => handleQuickChangeAccountType(acc, e.target.value)}
                          className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs font-medium text-slate-700 hover:border-slate-300 focus:border-indigo-500 focus:outline-none"
                        >
                          {ACCOUNT_TYPE_ORDER.map((k) => (
                            <option key={k} value={k}>
                              {ACCOUNT_TYPE_LABELS[k] ?? k}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td className="py-2.5 pr-3 text-xs font-medium text-slate-600">{acc.currency}</td>
                      <td className="py-2.5 pr-3 text-right">
                        <input
                          type="number"
                          step="any"
                          value={draftBalances[acc.id] ?? String(acc.opening_balance)}
                          onChange={(e) =>
                            setDraftBalances({ ...draftBalances, [acc.id]: e.target.value })
                          }
                          className="w-28 rounded-lg border border-slate-300 px-2.5 py-1 text-right text-sm tabular-nums focus:border-indigo-500 focus:outline-none"
                        />
                      </td>
                      <td className="py-2.5 pr-3 text-right text-xs text-slate-500 tabular-nums">
                        {acc.tx_count_since_baseline} 筆
                        <span className="ml-1 text-slate-400">/ 共{acc.total_tx_count}</span>
                      </td>
                      <td
                        className={`py-2.5 pr-3 text-right font-bold tabular-nums ${
                          acc.current_balance < 0 ? 'text-rose-600' : 'text-slate-900'
                        }`}
                      >
                        {fmtMoney(acc.current_balance, acc.currency)}
                      </td>
                      <td className="py-2.5 px-2 text-center">
                        {(acc.tx_count_up_to_today ?? acc.total_tx_count) === 0 ? (
                          <span className="text-xs text-slate-300">—</span>
                        ) : (
                          <div className="inline-flex flex-col items-center">
                            <button
                              type="button"
                              onClick={() => handleToggleAccountReconcile(acc)}
                              title={
                                (acc.unreconciled_count ?? 0) === 0
                                  ? '截至今日已全數對帳（點擊取消核對）'
                                  : `尚有 ${acc.unreconciled_count} 筆未對帳（點擊一次標記截至今日已對帳）`
                              }
                              className={`rounded-full p-1 transition ${
                                (acc.unreconciled_count ?? 0) === 0
                                  ? 'text-emerald-600 hover:bg-emerald-50'
                                  : 'text-slate-300 hover:bg-slate-100 hover:text-slate-500'
                              }`}
                            >
                              <CheckCircle2 className="h-4 w-4" />
                            </button>
                            {(acc.unreconciled_count ?? 0) > 0 && (
                              <span className="text-[10px] leading-none text-slate-400 tabular-nums">
                                未對 {acc.unreconciled_count}
                              </span>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="whitespace-nowrap py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => openEditAccount(acc)}
                          title="編輯帳戶名稱與屬性"
                          className="mr-1.5 inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100"
                        >
                          <Edit3 className="h-3.5 w-3.5" />
                          編輯
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setCountTarget(acc)
                            setActualBalance(String(acc.current_balance))
                            setCountNote('')
                          }}
                          className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-medium ${
                            acc.account_type === 'cash'
                              ? 'bg-emerald-50 text-emerald-700 hover:bg-emerald-100'
                              : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                          }`}
                        >
                          <Banknote className="h-3.5 w-3.5" />
                          {acc.account_type === 'cash' ? '現金盤點' : '餘額校對'}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}

      {/* ===================== SECTION 2: CATEGORIES ===================== */}
      {section === 'categories' && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-100 pb-4">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                收支主分類與子分類管理
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                可新增分類、修改名稱或調整所屬主分類（既有帳務與圖表會自動連動更新）；停用封存後，新增記帳選單會隱藏該分類，歷史統計完整保留。
              </p>
            </div>
            <button
              type="button"
              onClick={() => openNewCategoryModal()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
            >
              <Plus className="h-4 w-4" />
              新增{catTypeTab === 'expense' ? '支出' : '收入'}分類
            </button>
          </div>

          {/* Filter Row */}
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex rounded-xl bg-slate-100 p-1 text-xs">
                <button
                  type="button"
                  onClick={() => setCatTypeTab('expense')}
                  className={`rounded-lg px-3.5 py-1.5 font-semibold transition ${
                    catTypeTab === 'expense'
                      ? 'bg-white text-rose-600 shadow-xs'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  支出分類 ({expenseCatCounts.active}/{expenseCatCounts.total})
                </button>
                <button
                  type="button"
                  onClick={() => setCatTypeTab('income')}
                  className={`rounded-lg px-3.5 py-1.5 font-semibold transition ${
                    catTypeTab === 'income'
                      ? 'bg-white text-emerald-700 shadow-xs'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  收入分類 ({incomeCatCounts.active}/{incomeCatCounts.total})
                </button>
              </div>

              <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-slate-600">
                <input
                  type="checkbox"
                  checked={showInactiveCats}
                  onChange={(e) => setShowInactiveCats(e.target.checked)}
                  className="rounded accent-indigo-600"
                />
                顯示已封存分類
              </label>
            </div>

            <div className="relative w-64">
              <Search className="pointer-events-none absolute left-3 top-2 h-4 w-4 text-slate-400" />
              <input
                value={catSearch}
                onChange={(e) => setCatSearch(e.target.value)}
                placeholder="搜尋主分類或子分類名稱..."
                className="w-full rounded-lg border border-slate-300 py-1.5 pl-9 pr-3 text-xs focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          {/* Parent Category Cards Grid */}
          <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
            {groupedCategories.map((group) => {
              const activeInGroup = group.items.filter((i) => i.is_active !== false).length
              return (
                <div
                  key={group.parentName}
                  className="overflow-hidden rounded-xl border border-slate-200 bg-slate-50/40"
                >
                  <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-2.5">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-bold text-slate-900">{group.parentName}</span>
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                        {activeInGroup} / {group.items.length} 啟用
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => openNewCategoryModal(group.parentName)}
                      className="inline-flex items-center gap-1 rounded-lg bg-indigo-50 px-2 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
                    >
                      <Plus className="h-3 w-3" />
                      新增子項
                    </button>
                  </div>

                  <div className="divide-y divide-slate-100 bg-white">
                    {group.items.map((cat) => {
                      const active = cat.is_active !== false
                      return (
                        <div
                          key={cat.id}
                          className={`flex items-center justify-between gap-2 px-4 py-2 text-xs transition hover:bg-slate-50 ${
                            !active ? 'bg-slate-50/80 opacity-60' : ''
                          }`}
                        >
                          <div className="flex min-w-0 items-center gap-2.5">
                            <input
                              type="checkbox"
                              checked={active}
                              onChange={() => handleToggleCategoryActive(cat)}
                              title={active ? '點擊停用封存' : '點擊重新啟用'}
                              className="h-3.5 w-3.5 cursor-pointer rounded accent-indigo-600"
                            />
                            <span className={`truncate font-medium ${active ? 'text-slate-800' : 'text-slate-500 line-through'}`}>
                              {cat.name}
                            </span>
                            {cat.is_advance_related && (
                              <span className="shrink-0 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                                代墊相關
                              </span>
                            )}
                            {!active && (
                              <span className="shrink-0 rounded bg-slate-200 px-1.5 py-0.5 text-[10px] text-slate-600">
                                已封存
                              </span>
                            )}
                          </div>

                          <div className="flex shrink-0 items-center gap-2">
                            <span className="text-[11px] text-slate-400 tabular-nums">
                              {cat.tx_count ?? 0} 筆
                            </span>
                            <button
                              type="button"
                              onClick={() => openEditCategoryModal(cat)}
                              className="rounded-md p-1 text-slate-400 hover:bg-indigo-50 hover:text-indigo-600"
                              title="編輯分類名稱或所屬主分類"
                            >
                              <Edit3 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                </div>
              )
            })}
          </div>

          {groupedCategories.length === 0 && (
            <div className="py-12 text-center text-xs text-slate-400">
              找不到符合條件的分類
            </div>
          )}
        </div>
      )}

      {/* Cash Count Modal */}
      {countTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">
                一鍵盤點校正 — {countTarget.name}
              </h3>
              <button onClick={() => setCountTarget(null)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleCashCount} className="mt-4 space-y-4">
              <div className="flex items-center justify-between rounded-xl bg-slate-50 px-4 py-3 text-sm">
                <span className="text-slate-600">目前帳面餘額</span>
                <span className="font-bold text-slate-900 tabular-nums">
                  {fmtMoney(countTarget.current_balance, countTarget.currency)}
                </span>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">
                  實際盤點餘額 ({countTarget.currency})
                </label>
                <input
                  type="number"
                  step="any"
                  required
                  autoFocus
                  value={actualBalance}
                  onChange={(e) => setActualBalance(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-lg font-bold tabular-nums focus:border-indigo-500 focus:outline-none"
                />
              </div>

              {countDiff !== null && (
                <div
                  className={`rounded-xl px-4 py-3 text-sm font-semibold tabular-nums ${
                    Math.abs(countDiff) < 0.01
                      ? 'bg-emerald-50 text-emerald-700'
                      : countDiff > 0
                        ? 'bg-sky-50 text-sky-700'
                        : 'bg-amber-50 text-amber-800'
                  }`}
                >
                  {Math.abs(countDiff) < 0.01
                    ? '實盤與帳面完全一致，無須調整！'
                    : `將自動產生「餘額校正」紀錄：${countDiff > 0 ? '+' : ''}${fmtMoney(countDiff, countTarget.currency)}（不影響日常消費趨勢圖）`}
                </div>
              )}

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">備註（選填）</label>
                <input
                  value={countNote}
                  onChange={(e) => setCountNote(e.target.value)}
                  placeholder="例如 錢包零錢盤點"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setCountTarget(null)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium text-slate-700"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={counting}
                  className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                >
                  {counting ? '處理中...' : '確認對齊餘額'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* New Account Modal */}
      {newAccOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">新增帳戶</h3>
              <button onClick={() => setNewAccOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleCreateAccount} className="mt-4 space-y-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">帳戶名稱</label>
                <input
                  required
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="例如 國泰世華銀行"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600">帳戶主類別</label>
                  <select
                    value={newType}
                    onChange={(e) => setNewType(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
                    {ACCOUNT_TYPE_ORDER.map((k) => (
                      <option key={k} value={k}>
                        {ACCOUNT_TYPE_LABELS[k] ?? k}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600">幣別</label>
                  <select
                    value={newCurrency}
                    onChange={(e) => setNewCurrency(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value="TWD">TWD</option>
                    <option value="USD">USD</option>
                    <option value="CNY">CNY</option>
                    <option value="JPY">JPY</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">期初餘額</label>
                <input
                  type="number"
                  step="any"
                  value={newOpening}
                  onChange={(e) => setNewOpening(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setNewAccOpen(false)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium text-slate-700"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  建立帳戶
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Edit Account Modal */}
      {editAccTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">編輯帳戶設定</h3>
              <button onClick={() => setEditAccTarget(null)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleSaveAccountEdit} className="mt-4 space-y-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">帳戶名稱</label>
                <input
                  required
                  value={editAccName}
                  onChange={(e) => setEditAccName(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600">主類別</label>
                  <select
                    value={editAccType}
                    onChange={(e) => setEditAccType(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
                    {ACCOUNT_TYPE_ORDER.map((k) => (
                      <option key={k} value={k}>
                        {ACCOUNT_TYPE_LABELS[k] ?? k}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600">幣別</label>
                  <select
                    value={editAccCurrency}
                    onChange={(e) => setEditAccCurrency(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value="TWD">TWD</option>
                    <option value="USD">USD</option>
                    <option value="CNY">CNY</option>
                    <option value="JPY">JPY</option>
                  </select>
                </div>
              </div>
              <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={editAccActive}
                  onChange={(e) => setEditAccActive(e.target.checked)}
                  className="h-4 w-4 rounded accent-indigo-600"
                />
                <span>啟用此帳戶（取消勾選即停用封存，新增記帳時隱藏）</span>
              </label>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setEditAccTarget(null)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium text-slate-700"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={savingAccEdit}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {savingAccEdit ? '儲存中...' : '儲存變更'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* New / Edit Category Modal */}
      {catModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-semibold text-slate-900">
                {editingCat ? '編輯收支分類' : '新增收支分類'}
              </h3>
              <button onClick={() => setCatModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleSaveCategory} className="mt-4 space-y-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">收支類型</label>
                <div className="grid grid-cols-2 gap-2 rounded-xl bg-slate-100 p-1">
                  {(
                    [
                      { id: 'expense', label: '支出' },
                      { id: 'income', label: '收入' },
                    ] as const
                  ).map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      disabled={Boolean(editingCat && (editingCat.tx_count ?? 0) > 0)}
                      onClick={() => setCatFormType(t.id)}
                      className={`rounded-lg py-1.5 text-xs font-semibold transition disabled:opacity-60 ${
                        catFormType === t.id
                          ? 'bg-white text-indigo-700 shadow-xs'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
                {editingCat && (editingCat.tx_count ?? 0) > 0 && (
                  <p className="mt-1 text-[11px] text-slate-400">
                    已有 {editingCat.tx_count} 筆歷史紀錄引用，為免報表錯亂僅可改名或調整主分類，不可切換收支類型。
                  </p>
                )}
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">
                  主分類（可選現有或直接輸入新名稱）
                </label>
                <input
                  required
                  list="existing-parent-categories"
                  value={catFormParent}
                  onChange={(e) => setCatFormParent(e.target.value)}
                  placeholder="例如 食品酒水、行車交通"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
                />
                <datalist id="existing-parent-categories">
                  {existingParentsForForm.map((p) => (
                    <option key={p} value={p} />
                  ))}
                </datalist>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">子分類名稱</label>
                <input
                  required
                  value={catFormName}
                  onChange={(e) => setCatFormName(e.target.value)}
                  placeholder="例如 咖啡飲料、外送餐費"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
                />
              </div>

              <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
                <label className="flex cursor-pointer items-center gap-2">
                  <input
                    type="checkbox"
                    checked={catFormActive}
                    onChange={(e) => setCatFormActive(e.target.checked)}
                    className="h-4 w-4 rounded accent-indigo-600"
                  />
                  <span>啟用此分類（取消勾選即停用封存，新增記帳時隱藏）</span>
                </label>
                <label className="flex cursor-pointer items-center gap-2">
                  <input
                    type="checkbox"
                    checked={catFormAdvance}
                    onChange={(e) => setCatFormAdvance(e.target.checked)}
                    className="h-4 w-4 rounded accent-amber-600"
                  />
                  <span>屬於「代墊相關」分類（消費分析圖表可勾選排除）</span>
                </label>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setCatModalOpen(false)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium text-slate-700"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={savingCat}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {savingCat ? '儲存中...' : editingCat ? '儲存變更' : '建立分類'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
