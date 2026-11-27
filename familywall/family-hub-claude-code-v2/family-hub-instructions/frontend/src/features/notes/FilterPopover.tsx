import { SlidersHorizontal } from 'lucide-react'
import type { ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip } from '@/components/ui/tooltip'
import { CATEGORIES, type Category, type NoteFilters } from '@/types'
import { cn } from '@/utils/cn'
import { activeFilterCount, CATEGORY_META, DEFAULT_FILTERS } from './meta'

function Segmented<T extends string>({
  legend, value, options, onChange,
}: { legend: string; value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <fieldset>
      <legend className="mb-1.5 text-xs font-medium text-slate-500">{legend}</legend>
      <div className="grid grid-flow-col gap-1 rounded-lg bg-slate-100 p-1">
        {options.map(([v, label]) => (
          <label
            key={v}
            className={cn(
              'relative cursor-pointer rounded-md px-2 py-1.5 text-center text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-slate-400',
              value === v ? 'bg-white font-medium shadow-sm' : 'text-slate-600',
            )}
          >
            <input type="radio" className="sr-only" name={legend} checked={value === v} onChange={() => onChange(v)} />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

export function FilterPopover({
  filters,
  onChange,
}: {
  filters: Omit<NoteFilters, 'q'>
  onChange: (f: Partial<NoteFilters>) => void
}) {
  const count = activeFilterCount({ ...filters, q: '' })
  const label = count ? `篩選（${count} 項啟用）` : '篩選'
  return (
    <Popover>
      <Tooltip label={label}>
        <PopoverTrigger
          aria-label={label}
          className="relative inline-flex h-10 w-10 items-center justify-center rounded-lg text-slate-600 hover:bg-black/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-400"
        >
          <SlidersHorizontal className="h-5 w-5" />
          {count > 0 && <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-rose-500" aria-hidden />}
        </PopoverTrigger>
      </Tooltip>
      <PopoverContent align="end" label="篩選便利貼" className="w-72 space-y-4">
        <Segmented
          legend="分享狀態"
          value={filters.share}
          options={[['all', '全部'], ['private', '私人'], ['shared', '共享']]}
          onChange={(share) => onChange({ share })}
        />
        <Segmented
          legend="類型"
          value={filters.task_type}
          options={[['all', '全部'], ['once', '單次'], ['periodic', '週期']]}
          onChange={(task_type) => onChange({ task_type })}
        />
        <div>
          <label htmlFor="filter-category" className="mb-1.5 block text-xs font-medium text-slate-500">分類</label>
          <Select
            id="filter-category"
            value={filters.category}
            onChange={(e) => onChange({ category: e.target.value as Category | '' })}
          >
            <option value="">全部分類</option>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>{CATEGORY_META[c].label}</option>
            ))}
          </Select>
        </div>
        <Field2 label="顯示已過期">
          <input
            type="checkbox"
            className="h-4 w-4 accent-slate-800"
            checked={filters.include_expired}
            onChange={(e) => onChange({ include_expired: e.target.checked })}
          />
        </Field2>
        {count > 0 && (
          <Button
            variant="ghost"
            size="sm"
            className="w-full"
            onClick={() => onChange({ share: DEFAULT_FILTERS.share, task_type: DEFAULT_FILTERS.task_type, category: '', include_expired: true })}
          >
            清除篩選
          </Button>
        )}
      </PopoverContent>
    </Popover>
  )
}

function Field2({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex cursor-pointer items-center justify-between text-sm">
      {label}
      {children}
    </label>
  )
}
