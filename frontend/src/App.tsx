import { useCallback, useEffect, useState } from 'react'
import {
  BarChart3,
  HandCoins,
  Landmark,
  ListOrdered,
  Plus,
  QrCode,
  ShieldCheck,
  TrendingUp,
} from 'lucide-react'
import { api } from './api'
import { TransactionModal } from './components/TransactionModal'
import { AccountsPage } from './pages/AccountsPage'
import { AdvancesPage } from './pages/AdvancesPage'
import { DashboardPage } from './pages/DashboardPage'
import { SyncCenterPage } from './pages/SyncCenterPage'
import { TransactionsPage } from './pages/TransactionsPage'
import { WealthPage } from './pages/WealthPage'
import type { AccountsResponse, Category, DrilldownFilter, Transaction } from './types'

type TabId = 'dashboard' | 'transactions' | 'advances' | 'wealth' | 'accounts' | 'sync'

export default function App() {
  const [activeTab, setActiveTab] = useState<TabId>('dashboard')
  const [accountsData, setAccountsData] = useState<AccountsResponse | null>(null)
  const [categories, setCategories] = useState<Category[]>([])
  const [health, setHealth] = useState<{ transactions: number; open_advances: number } | null>(null)
  const [refreshKey, setRefreshKey] = useState(0)

  const [drillFilter, setDrillFilter] = useState<DrilldownFilter | null>(null)
  const [modalOpen, setModalOpen] = useState(false)
  const [editingTx, setEditingTx] = useState<Transaction | null>(null)

  const loadMeta = useCallback(() => {
    Promise.all([api.getAccounts(), api.getCategories(), api.health()])
      .then(([acc, cat, h]) => {
        setAccountsData(acc)
        setCategories(cat.items)
        setHealth({ transactions: h.transactions, open_advances: h.open_advances })
      })
      .catch(() => {
        // backend might still be starting
      })
  }, [])

  useEffect(() => {
    loadMeta()
  }, [loadMeta, refreshKey])

  const triggerRefresh = useCallback(() => {
    setRefreshKey((k) => k + 1)
  }, [])

  const handleDrilldown = (filter: DrilldownFilter) => {
    setDrillFilter(filter)
    setActiveTab('transactions')
  }

  const navItems: { id: TabId; label: string; icon: typeof BarChart3; badge?: number }[] = [
    { id: 'dashboard', label: '收支分析儀表板', icon: BarChart3 },
    { id: 'transactions', label: '明細與對帳中心', icon: ListOrdered },
    {
      id: 'advances',
      label: '代墊款追蹤看板',
      icon: HandCoins,
      badge: health?.open_advances || undefined,
    },
    { id: 'wealth', label: '投資理財與試算', icon: TrendingUp },
    { id: 'accounts', label: '帳戶與分類管理', icon: Landmark },
    { id: 'sync', label: 'Telegram 同步與發票', icon: QrCode },
  ]

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Top Navigation Bar */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur-xs">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-xs">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-sm font-bold text-slate-900 sm:text-base">
                個人本地記帳與資產視覺化系統
              </h1>
              <div className="flex items-center gap-2 text-[11px] text-slate-500">
                <span className="inline-flex items-center gap-1 text-emerald-700">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                  100% 本地 SQLite 離線儲存
                </span>
                {health && <span>· 共 {health.transactions.toLocaleString()} 筆歷史帳務</span>}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => {
                setEditingTx(null)
                setModalOpen(true)
              }}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs hover:bg-indigo-700"
            >
              <Plus className="h-4 w-4" />
              記一筆
            </button>
          </div>
        </div>

        {/* Tab Strip */}
        <div className="mx-auto max-w-7xl px-4 sm:px-6">
          <nav className="-mb-px flex space-x-1 overflow-x-auto">
            {navItems.map((item) => {
              const Icon = item.icon
              const active = activeTab === item.id
              return (
                <button
                  key={item.id}
                  onClick={() => setActiveTab(item.id)}
                  className={`inline-flex items-center gap-2 whitespace-nowrap border-b-2 px-4 py-2.5 text-sm font-medium transition ${
                    active
                      ? 'border-indigo-600 text-indigo-700'
                      : 'border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-900'
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  <span>{item.label}</span>
                  {item.badge !== undefined && item.badge > 0 && (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
                      {item.badge}
                    </span>
                  )}
                </button>
              )
            })}
          </nav>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        {activeTab === 'dashboard' && (
          <DashboardPage onDrilldown={handleDrilldown} refreshKey={refreshKey} />
        )}
        {activeTab === 'transactions' && (
          <TransactionsPage
            accounts={accountsData?.accounts ?? []}
            categories={categories}
            initialFilter={drillFilter}
            onClearInitialFilter={() => setDrillFilter(null)}
            onOpenNew={() => {
              setEditingTx(null)
              setModalOpen(true)
            }}
            onEditTx={(tx) => {
              setEditingTx(tx)
              setModalOpen(true)
            }}
            refreshKey={refreshKey}
            onDataChanged={triggerRefresh}
          />
        )}
        {activeTab === 'advances' && (
          <AdvancesPage
            accounts={accountsData?.accounts ?? []}
            refreshKey={refreshKey}
            onDataChanged={triggerRefresh}
          />
        )}
        {activeTab === 'wealth' && (
          <WealthPage
            accounts={accountsData?.accounts ?? []}
            refreshKey={refreshKey}
            onDataChanged={triggerRefresh}
          />
        )}
        {activeTab === 'accounts' && (
          <AccountsPage
            accountsData={accountsData}
            categories={categories}
            onDataChanged={triggerRefresh}
          />
        )}
        {activeTab === 'sync' && (
          <SyncCenterPage
            accounts={accountsData?.accounts ?? []}
            categories={categories}
            refreshKey={refreshKey}
            onDataChanged={triggerRefresh}
          />
        )}
      </main>

      <TransactionModal
        open={modalOpen}
        onClose={() => {
          setModalOpen(false)
          setEditingTx(null)
        }}
        onSaved={triggerRefresh}
        accounts={accountsData?.accounts ?? []}
        categories={categories}
        editingTx={editingTx}
      />
    </div>
  )
}
