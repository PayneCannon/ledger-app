import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  Banknote,
  Check,
  ChevronDown,
  ChevronRight,
  CreditCard,
  HandCoins,
  Landmark,
  Search,
  Smartphone,
  TrendingUp,
  Wallet,
  X,
} from 'lucide-react'
import { ACCOUNT_TYPE_LABELS, ACCOUNT_TYPE_ORDER } from '../api'
import type { Account } from '../types'

interface AccountCascaderProps {
  accounts: Account[]
  value: number | null
  onChange: (accountId: number) => void
  emptyLabel?: string
  placeholder?: string
  excludeTypes?: string[]
  allowedTypes?: string[]
  hideInactiveByDefault?: boolean
  disabled?: boolean
  size?: 'sm' | 'md'
  className?: string
}

const TYPE_ICONS: Record<string, typeof Wallet> = {
  cash: Banknote,
  bank: Landmark,
  credit_card: CreditCard,
  ewallet: Smartphone,
  investment: TrendingUp,
  advance_receivable: HandCoins,
  other: Wallet,
}

const DEFAULT_EXCLUDE_TYPES = ['advance_receivable']

export function AccountCascader({
  accounts,
  value,
  onChange,
  emptyLabel,
  placeholder = '請選擇帳戶',
  excludeTypes = DEFAULT_EXCLUDE_TYPES,
  allowedTypes,
  hideInactiveByDefault = true,
  disabled = false,
  size = 'md',
  className = '',
}: AccountCascaderProps) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [showInactive, setShowInactive] = useState(!hideInactiveByDefault)
  const [activeType, setActiveType] = useState<string>('')
  const [panelPos, setPanelPos] = useState<{ top: number; left: number; width: number }>({
    top: 0,
    left: 0,
    width: 360,
  })

  const triggerRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const searchRef = useRef<HTMLInputElement>(null)

  const selectedAccount = useMemo(
    () => (value ? accounts.find((a) => a.id === value) ?? null : null),
    [accounts, value],
  )

  // Filter by allowedTypes / excludeTypes first (always keep currently selected account accessible)
  const typeEligibleAccounts = useMemo(() => {
    return accounts.filter((a) => {
      if (selectedAccount && a.id === selectedAccount.id) return true
      if (allowedTypes && allowedTypes.length > 0 && !allowedTypes.includes(a.account_type)) return false
      if (excludeTypes.includes(a.account_type)) return false
      return true
    })
  }, [accounts, allowedTypes, excludeTypes, selectedAccount])

  const inactiveCount = useMemo(
    () => typeEligibleAccounts.filter((a) => !a.is_active).length,
    [typeEligibleAccounts],
  )

  const visibleAccounts = useMemo(() => {
    return typeEligibleAccounts.filter((a) => {
      if (showInactive) return true
      if (selectedAccount && a.id === selectedAccount.id) return true
      return a.is_active
    })
  }, [typeEligibleAccounts, showInactive, selectedAccount])

  const groups = useMemo(() => {
    const map = new Map<string, Account[]>()
    for (const acc of visibleAccounts) {
      const key = acc.account_type || 'other'
      const list = map.get(key)
      if (list) list.push(acc)
      else map.set(key, [acc])
    }
    const orderedKeys = [
      ...ACCOUNT_TYPE_ORDER.filter((k) => map.has(k)),
      ...[...map.keys()].filter((k) => !ACCOUNT_TYPE_ORDER.includes(k)),
    ]
    return orderedKeys.map((typeKey) => ({
      typeKey,
      label: ACCOUNT_TYPE_LABELS[typeKey] ?? typeKey,
      items: map.get(typeKey)!,
    }))
  }, [visibleAccounts])

  const searchResults = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return []
    return visibleAccounts.filter((a) => {
      const typeLabel = (ACCOUNT_TYPE_LABELS[a.account_type] ?? a.account_type).toLowerCase()
      return (
        a.name.toLowerCase().includes(q) ||
        a.currency.toLowerCase().includes(q) ||
        typeLabel.includes(q)
      )
    })
  }, [visibleAccounts, query])

  // Sync activeType when opening or when groups change
  useEffect(() => {
    if (!open) return
    const preferred =
      selectedAccount && groups.some((g) => g.typeKey === selectedAccount.account_type)
        ? selectedAccount.account_type
        : groups[0]?.typeKey ?? ''
    setActiveType(preferred)
    setQuery('')
    setShowInactive(!hideInactiveByDefault)
  }, [open]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!open) return
    if (!groups.some((g) => g.typeKey === activeType)) {
      setActiveType(groups[0]?.typeKey ?? '')
    }
  }, [groups, activeType, open])

  // Compute smart fixed position for portal popover
  useLayoutEffect(() => {
    if (!open || !triggerRef.current) return
    const updatePosition = () => {
      if (!triggerRef.current) return
      const rect = triggerRef.current.getBoundingClientRect()
      const panelWidth = Math.min(Math.max(rect.width, 352), window.innerWidth - 16)
      const estHeight = 340
      let left = rect.left
      if (left + panelWidth > window.innerWidth - 8) {
        left = Math.max(8, window.innerWidth - panelWidth - 8)
      }
      const spaceBelow = window.innerHeight - rect.bottom - 8
      const spaceAbove = rect.top - 8
      const top =
        spaceBelow >= estHeight || spaceBelow >= spaceAbove
          ? rect.bottom + 6
          : Math.max(8, rect.top - Math.min(estHeight, spaceAbove) - 6)
      setPanelPos({ top, left, width: panelWidth })
    }
    updatePosition()
    window.addEventListener('resize', updatePosition)
    window.addEventListener('scroll', updatePosition, true)
    return () => {
      window.removeEventListener('resize', updatePosition)
      window.removeEventListener('scroll', updatePosition, true)
    }
  }, [open])

  // Focus search input and handle outside click / Escape
  useEffect(() => {
    if (!open) return
    const raf = requestAnimationFrame(() => searchRef.current?.focus())
    const handleMouseDown = (e: MouseEvent) => {
      const target = e.target as Node
      if (triggerRef.current?.contains(target) || panelRef.current?.contains(target)) return
      setOpen(false)
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        setOpen(false)
        triggerRef.current?.focus()
      }
    }
    document.addEventListener('mousedown', handleMouseDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      cancelAnimationFrame(raf)
      document.removeEventListener('mousedown', handleMouseDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [open])

  const activeGroup = groups.find((g) => g.typeKey === activeType) ?? groups[0]

  const selectAndClose = (id: number) => {
    onChange(id)
    setOpen(false)
  }

  const sizeClasses =
    size === 'sm'
      ? 'rounded-lg px-2.5 py-1.5 text-xs'
      : 'rounded-lg px-3 py-2 text-sm'

  return (
    <div className={`relative ${className}`}>
      <button
        ref={triggerRef}
        type="button"
        disabled={disabled}
        onClick={() => !disabled && setOpen((o) => !o)}
        className={`flex w-full items-center justify-between gap-2 border bg-white text-left transition focus:border-indigo-500 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${sizeClasses} ${
          open ? 'border-indigo-500 ring-2 ring-indigo-100' : 'border-slate-300 hover:border-slate-400'
        }`}
      >
        <div className="flex min-w-0 flex-1 items-center gap-1.5 truncate">
          {selectedAccount ? (
            <>
              <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">
                {ACCOUNT_TYPE_LABELS[selectedAccount.account_type] ?? selectedAccount.account_type}
              </span>
              <span className="truncate font-medium text-slate-900">{selectedAccount.name}</span>
              <span className="shrink-0 text-[11px] text-slate-400">({selectedAccount.currency})</span>
              {!selectedAccount.is_active && (
                <span className="shrink-0 rounded bg-amber-100 px-1 py-0.5 text-[10px] text-amber-800">
                  已停用
                </span>
              )}
            </>
          ) : (
            <span className="truncate text-slate-500">{emptyLabel ?? placeholder}</span>
          )}
        </div>
        <ChevronDown
          className={`h-4 w-4 shrink-0 text-slate-400 transition-transform ${open ? 'rotate-180' : ''}`}
        />
      </button>

      {open &&
        createPortal(
          <div
            ref={panelRef}
            style={{ top: panelPos.top, left: panelPos.left, width: panelPos.width }}
            className="fixed z-[100] overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl"
          >
            {/* Search bar */}
            <div className="border-b border-slate-100 bg-slate-50/70 p-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
                <input
                  ref={searchRef}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && query.trim() && searchResults.length > 0) {
                      e.preventDefault()
                      selectAndClose(searchResults[0].id)
                    }
                  }}
                  placeholder="搜尋帳戶名稱、類型或幣別..."
                  className="w-full rounded-lg border border-slate-200 bg-white py-1.5 pl-8 pr-7 text-xs text-slate-800 focus:border-indigo-400 focus:outline-none"
                />
                {query && (
                  <button
                    type="button"
                    onClick={() => setQuery('')}
                    className="absolute right-2 top-1.5 rounded p-0.5 text-slate-400 hover:text-slate-600"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>

            {/* Body: Search results OR Two-column Cascader */}
            {query.trim() ? (
              <div className="max-h-60 overflow-y-auto p-1.5">
                {searchResults.length === 0 ? (
                  <div className="py-8 text-center text-xs text-slate-400">找不到符合「{query}」的帳戶</div>
                ) : (
                  searchResults.map((acc) => {
                    const isSelected = value === acc.id
                    return (
                      <button
                        key={acc.id}
                        type="button"
                        onClick={() => selectAndClose(acc.id)}
                        className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition ${
                          isSelected
                            ? 'bg-indigo-50 font-semibold text-indigo-700'
                            : 'text-slate-700 hover:bg-slate-100'
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                            {ACCOUNT_TYPE_LABELS[acc.account_type] ?? acc.account_type}
                          </span>
                          <span className="truncate">{acc.name}</span>
                          <span className="shrink-0 text-[11px] text-slate-400">({acc.currency})</span>
                          {!acc.is_active && (
                            <span className="shrink-0 rounded bg-amber-100 px-1 text-[10px] text-amber-800">
                              已停用
                            </span>
                          )}
                        </div>
                        {isSelected && <Check className="h-3.5 w-3.5 shrink-0 text-indigo-600" />}
                      </button>
                    )
                  })
                )}
              </div>
            ) : (
              <div className="grid h-60 grid-cols-12 divide-x divide-slate-100">
                {/* Left Column: Account Main Types */}
                <div className="col-span-5 overflow-y-auto bg-slate-50/50 p-1.5">
                  {groups.map((g) => {
                    const Icon = TYPE_ICONS[g.typeKey] ?? Wallet
                    const isActive = activeGroup?.typeKey === g.typeKey
                    const hasSelected = selectedAccount?.account_type === g.typeKey
                    return (
                      <button
                        key={g.typeKey}
                        type="button"
                        onMouseEnter={() => setActiveType(g.typeKey)}
                        onClick={() => setActiveType(g.typeKey)}
                        className={`flex w-full items-center justify-between gap-1 rounded-lg px-2 py-2 text-left text-xs transition ${
                          isActive
                            ? 'bg-indigo-50 font-semibold text-indigo-700'
                            : hasSelected
                              ? 'font-medium text-indigo-600 hover:bg-slate-100'
                              : 'text-slate-700 hover:bg-slate-100'
                        }`}
                      >
                        <span className="flex min-w-0 items-center gap-1.5">
                          <Icon className="h-3.5 w-3.5 shrink-0 opacity-75" />
                          <span className="truncate">{g.label}</span>
                        </span>
                        <span className="flex shrink-0 items-center gap-0.5 text-[10px] text-slate-400">
                          {g.items.length}
                          <ChevronRight className="h-3 w-3" />
                        </span>
                      </button>
                    )
                  })}
                  {groups.length === 0 && (
                    <div className="py-8 text-center text-xs text-slate-400">無可用帳戶</div>
                  )}
                </div>

                {/* Right Column: Sub-accounts */}
                <div className="col-span-7 overflow-y-auto p-1.5">
                  {(activeGroup?.items ?? []).map((acc) => {
                    const isSelected = value === acc.id
                    return (
                      <button
                        key={acc.id}
                        type="button"
                        onClick={() => selectAndClose(acc.id)}
                        className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition ${
                          isSelected
                            ? 'bg-indigo-50 font-semibold text-indigo-700'
                            : 'text-slate-700 hover:bg-slate-100'
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span className="truncate">{acc.name}</span>
                          <span className="shrink-0 rounded bg-slate-100 px-1 py-0.5 text-[10px] font-medium text-slate-500">
                            {acc.currency}
                          </span>
                          {!acc.is_active && (
                            <span className="shrink-0 rounded bg-amber-100 px-1 text-[10px] text-amber-800">
                              停用
                            </span>
                          )}
                        </div>
                        {isSelected && <Check className="h-3.5 w-3.5 shrink-0 text-indigo-600" />}
                      </button>
                    )
                  })}
                </div>
              </div>
            )}

            {/* Footer: Empty option & Inactive toggle */}
            {(emptyLabel || (hideInactiveByDefault && inactiveCount > 0)) && (
              <div className="flex items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/70 px-2.5 py-1.5 text-[11px]">
                <div>
                  {emptyLabel && (
                    <button
                      type="button"
                      onClick={() => selectAndClose(0)}
                      className={`rounded-md px-2 py-0.5 font-medium transition ${
                        !value
                          ? 'bg-indigo-100 text-indigo-700'
                          : 'text-slate-600 hover:bg-slate-200 hover:text-slate-900'
                      }`}
                    >
                      {emptyLabel}
                    </button>
                  )}
                </div>
                {hideInactiveByDefault && inactiveCount > 0 && (
                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-slate-500 hover:text-slate-800">
                    <input
                      type="checkbox"
                      checked={showInactive}
                      onChange={(e) => setShowInactive(e.target.checked)}
                      className="h-3 w-3 rounded accent-indigo-600"
                    />
                    顯示已停用 ({inactiveCount})
                  </label>
                )}
              </div>
            )}
          </div>,
          document.body,
        )}
    </div>
  )
}
