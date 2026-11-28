import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown, ChevronRight, FolderTree, Search, X } from 'lucide-react'
import type { Category } from '../types'

interface CategoryCascaderProps {
  categories: Category[]
  txType?: 'expense' | 'income' | 'all'
  value: number | null
  parentValue?: string
  onChange: (categoryId: number, parentName?: string) => void
  allowParentSelect?: boolean
  emptyLabel?: string
  placeholder?: string
  hideInactiveByDefault?: boolean
  disabled?: boolean
  size?: 'sm' | 'md'
  className?: string
}

export function CategoryCascader({
  categories,
  txType = 'expense',
  value,
  parentValue = '',
  onChange,
  allowParentSelect = false,
  emptyLabel,
  placeholder = '請選擇分類',
  hideInactiveByDefault = true,
  disabled = false,
  size = 'md',
  className = '',
}: CategoryCascaderProps) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [showInactive, setShowInactive] = useState(!hideInactiveByDefault)
  const [typeTab, setTypeTab] = useState<'all' | 'expense' | 'income'>(txType)
  const [activeParentKey, setActiveParentKey] = useState<string>('')
  const [panelPos, setPanelPos] = useState<{ top: number; left: number; width: number }>({
    top: 0,
    left: 0,
    width: 376,
  })

  const triggerRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const searchRef = useRef<HTMLInputElement>(null)

  const selectedCategory = useMemo(
    () => (value ? categories.find((c) => c.id === value) ?? null : null),
    [categories, value],
  )

  const effectiveTypeFilter = txType === 'all' ? typeTab : txType

  const typeEligibleCategories = useMemo(() => {
    return categories.filter((c) => {
      if (effectiveTypeFilter === 'all') return true
      return c.tx_type === effectiveTypeFilter
    })
  }, [categories, effectiveTypeFilter])

  const inactiveCount = useMemo(
    () => typeEligibleCategories.filter((c) => c.is_active === false).length,
    [typeEligibleCategories],
  )

  const visibleCategories = useMemo(() => {
    return typeEligibleCategories.filter((c) => {
      if (showInactive) return true
      if (selectedCategory && c.id === selectedCategory.id) return true
      return c.is_active !== false
    })
  }, [typeEligibleCategories, showInactive, selectedCategory])

  // Group by (tx_type + parent_name) so income & expense parents don't collide in 'all' mode
  const groups = useMemo(() => {
    const map = new Map<
      string,
      { key: string; txType: 'expense' | 'income'; parentName: string; items: Category[] }
    >()
    for (const c of visibleCategories) {
      const key = `${c.tx_type}::${c.parent_name}`
      const existing = map.get(key)
      if (existing) {
        existing.items.push(c)
      } else {
        map.set(key, {
          key,
          txType: c.tx_type,
          parentName: c.parent_name,
          items: [c],
        })
      }
    }
    return [...map.values()]
  }, [visibleCategories])

  const searchResults = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return []
    return visibleCategories.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.parent_name.toLowerCase().includes(q),
    )
  }, [visibleCategories, query])

  useEffect(() => {
    if (!open) return
    setTypeTab(txType)
    setQuery('')
    setShowInactive(!hideInactiveByDefault)
    if (selectedCategory) {
      setActiveParentKey(`${selectedCategory.tx_type}::${selectedCategory.parent_name}`)
    } else if (parentValue) {
      const match = groups.find((g) => g.parentName === parentValue)
      setActiveParentKey(match?.key ?? groups[0]?.key ?? '')
    } else {
      setActiveParentKey(groups[0]?.key ?? '')
    }
  }, [open]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!open) return
    if (!groups.some((g) => g.key === activeParentKey)) {
      setActiveParentKey(groups[0]?.key ?? '')
    }
  }, [groups, activeParentKey, open])

  useLayoutEffect(() => {
    if (!open || !triggerRef.current) return
    const updatePosition = () => {
      if (!triggerRef.current) return
      const rect = triggerRef.current.getBoundingClientRect()
      const panelWidth = Math.min(Math.max(rect.width, 376), window.innerWidth - 16)
      const estHeight = txType === 'all' ? 372 : 340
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
  }, [open, txType])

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

  const activeGroup = groups.find((g) => g.key === activeParentKey) ?? groups[0]

  const selectChild = (cat: Category) => {
    onChange(cat.id, '')
    setOpen(false)
  }

  const selectParentOnly = (parentName: string) => {
    onChange(0, parentName)
    setOpen(false)
  }

  const selectEmpty = () => {
    onChange(0, '')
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
          {selectedCategory ? (
            <>
              {txType === 'all' && (
                <span
                  className={`shrink-0 rounded px-1 py-0.5 text-[10px] font-medium ${
                    selectedCategory.tx_type === 'income'
                      ? 'bg-emerald-50 text-emerald-700'
                      : 'bg-rose-50 text-rose-700'
                  }`}
                >
                  {selectedCategory.tx_type === 'income' ? '收' : '支'}
                </span>
              )}
              <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">
                {selectedCategory.parent_name}
              </span>
              <span className="truncate font-medium text-slate-900">{selectedCategory.name}</span>
              {selectedCategory.is_active === false && (
                <span className="shrink-0 rounded bg-amber-100 px-1 py-0.5 text-[10px] text-amber-800">
                  已停用
                </span>
              )}
            </>
          ) : parentValue ? (
            <>
              <span className="shrink-0 rounded bg-indigo-50 px-1.5 py-0.5 text-[11px] font-medium text-indigo-700">
                主分類
              </span>
              <span className="truncate font-medium text-slate-900">{parentValue}（全部子項）</span>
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
            {/* Search bar (+ optional expense/income mini switcher in 'all' mode) */}
            <div className="space-y-1.5 border-b border-slate-100 bg-slate-50/70 p-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
                <input
                  ref={searchRef}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && query.trim() && searchResults.length > 0) {
                      e.preventDefault()
                      selectChild(searchResults[0])
                    }
                  }}
                  placeholder="搜尋主分類或子分類（例如：晚餐、交通）..."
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

              {txType === 'all' && (
                <div className="flex gap-1 text-[11px]">
                  {(
                    [
                      { id: 'all', label: '全部收支' },
                      { id: 'expense', label: '支出分類' },
                      { id: 'income', label: '收入分類' },
                    ] as const
                  ).map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setTypeTab(t.id)}
                      className={`rounded-md px-2 py-0.5 font-medium transition ${
                        typeTab === t.id
                          ? 'bg-indigo-600 text-white'
                          : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100'
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* Body: Search results OR Two-column Cascader */}
            {query.trim() ? (
              <div className="max-h-60 overflow-y-auto p-1.5">
                {searchResults.length === 0 ? (
                  <div className="py-8 text-center text-xs text-slate-400">找不到符合「{query}」的分類</div>
                ) : (
                  searchResults.map((cat) => {
                    const isSelected = value === cat.id
                    return (
                      <button
                        key={cat.id}
                        type="button"
                        onClick={() => selectChild(cat)}
                        className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition ${
                          isSelected
                            ? 'bg-indigo-50 font-semibold text-indigo-700'
                            : 'text-slate-700 hover:bg-slate-100'
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-1.5">
                          {txType === 'all' && (
                            <span
                              className={`shrink-0 rounded px-1 py-0.5 text-[10px] font-medium ${
                                cat.tx_type === 'income'
                                  ? 'bg-emerald-50 text-emerald-700'
                                  : 'bg-rose-50 text-rose-700'
                              }`}
                            >
                              {cat.tx_type === 'income' ? '收' : '支'}
                            </span>
                          )}
                          <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                            {cat.parent_name}
                          </span>
                          <span className="truncate">{cat.name}</span>
                          {cat.is_active === false && (
                            <span className="shrink-0 rounded bg-amber-100 px-1 text-[10px] text-amber-800">
                              停用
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
              <div className="grid h-64 grid-cols-12 divide-x divide-slate-100">
                {/* Left Column: Parent Categories */}
                <div className="col-span-5 overflow-y-auto bg-slate-50/50 p-1.5">
                  {groups.map((g) => {
                    const isActive = activeGroup?.key === g.key
                    const hasSelected =
                      (selectedCategory &&
                        selectedCategory.tx_type === g.txType &&
                        selectedCategory.parent_name === g.parentName) ||
                      (!selectedCategory && parentValue === g.parentName)
                    return (
                      <button
                        key={g.key}
                        type="button"
                        onMouseEnter={() => setActiveParentKey(g.key)}
                        onClick={() => setActiveParentKey(g.key)}
                        className={`flex w-full items-center justify-between gap-1 rounded-lg px-2 py-2 text-left text-xs transition ${
                          isActive
                            ? 'bg-indigo-50 font-semibold text-indigo-700'
                            : hasSelected
                              ? 'font-medium text-indigo-600 hover:bg-slate-100'
                              : 'text-slate-700 hover:bg-slate-100'
                        }`}
                      >
                        <span className="flex min-w-0 items-center gap-1">
                          {txType === 'all' && typeTab === 'all' && (
                            <span
                              className={`shrink-0 rounded px-1 text-[9px] font-semibold ${
                                g.txType === 'income'
                                  ? 'bg-emerald-100 text-emerald-700'
                                  : 'bg-rose-100 text-rose-700'
                              }`}
                            >
                              {g.txType === 'income' ? '收' : '支'}
                            </span>
                          )}
                          <span className="truncate">{g.parentName}</span>
                        </span>
                        <span className="flex shrink-0 items-center gap-0.5 text-[10px] text-slate-400">
                          {g.items.length}
                          <ChevronRight className="h-3 w-3" />
                        </span>
                      </button>
                    )
                  })}
                  {groups.length === 0 && (
                    <div className="py-8 text-center text-xs text-slate-400">無可用分類</div>
                  )}
                </div>

                {/* Right Column: Child Categories */}
                <div className="col-span-7 overflow-y-auto p-1.5">
                  {allowParentSelect && activeGroup && (
                    <button
                      type="button"
                      onClick={() => selectParentOnly(activeGroup.parentName)}
                      className={`mb-1 flex w-full items-center justify-between gap-2 rounded-lg border border-dashed px-2.5 py-1.5 text-left text-xs transition ${
                        !value && parentValue === activeGroup.parentName
                          ? 'border-indigo-400 bg-indigo-50 font-semibold text-indigo-700'
                          : 'border-slate-200 text-indigo-600 hover:bg-indigo-50/50'
                      }`}
                    >
                      <span className="flex min-w-0 items-center gap-1.5 truncate">
                        <FolderTree className="h-3.5 w-3.5 shrink-0" />
                        <span className="truncate">全部「{activeGroup.parentName}」</span>
                      </span>
                      {!value && parentValue === activeGroup.parentName && (
                        <Check className="h-3.5 w-3.5 shrink-0 text-indigo-600" />
                      )}
                    </button>
                  )}

                  {(activeGroup?.items ?? []).map((cat) => {
                    const isSelected = value === cat.id
                    return (
                      <button
                        key={cat.id}
                        type="button"
                        onClick={() => selectChild(cat)}
                        className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition ${
                          isSelected
                            ? 'bg-indigo-50 font-semibold text-indigo-700'
                            : 'text-slate-700 hover:bg-slate-100'
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span className="truncate">{cat.name}</span>
                          {cat.is_advance_related && (
                            <span className="shrink-0 rounded bg-amber-50 px-1 text-[10px] text-amber-700">
                              代墊
                            </span>
                          )}
                          {cat.is_active === false && (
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

            {/* Footer */}
            {(emptyLabel || (hideInactiveByDefault && inactiveCount > 0)) && (
              <div className="flex items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/70 px-2.5 py-1.5 text-[11px]">
                <div>
                  {emptyLabel && (
                    <button
                      type="button"
                      onClick={selectEmpty}
                      className={`rounded-md px-2 py-0.5 font-medium transition ${
                        !value && !parentValue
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
