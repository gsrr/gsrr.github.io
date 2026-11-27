import { CalendarDays, Lock, Repeat, Users, X } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip } from '@/components/ui/tooltip'
import type { Category, Note, NotePatch, PeriodType } from '@/types'
import { CATEGORIES, PERIOD_TYPES } from '@/types'
import { cn } from '@/utils/cn'
import { formatShortDate, noteColor, relativeDays } from '@/utils/dates'
import { CATEGORY_META, PERIOD_LABEL } from './meta'

const ctrl =
  'inline-flex items-center justify-center rounded-lg text-slate-800 transition-colors hover:bg-black/10 disabled:cursor-default disabled:hover:bg-transparent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-500'

/**
 * Card layout (no extra rows):
 *   category (picker)                 private/shared toggle
 *   title + content (click -> edit dialog)
 *   calendar + date (picker)          repeat toggle [+ cycle text -> picker]
 */
export function NoteCard({
  note,
  onOpen,
  onPatch,
}: {
  note: Note
  onOpen: () => void
  onPatch: (patch: NotePatch) => void
}) {
  const ro = !note.permissions.can_edit
  const Cat = CATEGORY_META[note.category]?.icon ?? CATEGORY_META.general.icon
  const catLabel = CATEGORY_META[note.category]?.label ?? '一般'
  const ShareIcon = note.shared ? Users : Lock
  const shareLabel = note.shared
    ? ro
      ? `家人共享（建立者：${note.owner.display_name}）`
      : '已與家人共享，點擊改為私人'
    : '私人，點擊與家人共享'

  return (
    <article
      data-testid="note-card"
      className="flex h-56 flex-col overflow-hidden rounded-2xl border border-black/10 p-2 text-slate-900 shadow-card"
      style={{ backgroundColor: noteColor(note.days_until) }}
    >
      <div className="flex items-center justify-between">
        <CategoryPicker value={note.category} disabled={ro} onChange={(category) => onPatch({ category })}>
          <Cat className="h-5 w-5" aria-hidden />
          <span className="sr-only">分類：{catLabel}</span>
        </CategoryPicker>
        <Tooltip label={shareLabel}>
          <button
            type="button"
            className={cn(ctrl, 'h-9 w-9')}
            aria-label={shareLabel}
            aria-pressed={note.shared}
            disabled={ro}
            onClick={() => onPatch({ shared: !note.shared })}
          >
            <ShareIcon className="h-5 w-5" aria-hidden />
          </button>
        </Tooltip>
      </div>

      <button
        type="button"
        onClick={onOpen}
        className="my-1 min-h-0 flex-1 overflow-hidden rounded-lg px-1.5 py-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-500"
        aria-label={`${ro ? '查看' : '編輯'}：${note.title}`}
      >
        <h3 className="line-clamp-2 break-words font-semibold leading-snug" data-testid="note-title">{note.title}</h3>
        {note.content && <p className="mt-1 line-clamp-4 whitespace-pre-line break-words text-sm text-slate-800" data-testid="note-content">{note.content}</p>}
      </button>

      <div className="flex items-center justify-between gap-1">
        <DatePicker note={note} disabled={ro} onPatch={onPatch} />
        <PeriodControl note={note} disabled={ro} onPatch={onPatch} />
      </div>
    </article>
  )
}

function CategoryPicker({
  value, disabled, onChange, children,
}: { value: Category; disabled: boolean; onChange: (c: Category) => void; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <Tooltip label={disabled ? CATEGORY_META[value].label : '變更分類'}>
        <PopoverTrigger className={cn(ctrl, 'h-9 w-9')} disabled={disabled}>
          {children}
        </PopoverTrigger>
      </Tooltip>
      <PopoverContent align="start" label="選擇分類" className="w-64">
        <div className="grid grid-cols-4 gap-1" role="listbox" aria-label="分類">
          {CATEGORIES.map((c) => {
            const { icon: Icon, label } = CATEGORY_META[c]
            return (
              <button
                key={c}
                type="button"
                role="option"
                aria-selected={c === value}
                onClick={() => {
                  setOpen(false)
                  if (c !== value) onChange(c)
                }}
                className={cn(
                  'flex flex-col items-center gap-1 rounded-lg px-1 py-2 text-[11px] text-slate-600 hover:bg-slate-100',
                  c === value && 'bg-slate-800 text-white hover:bg-slate-700',
                )}
              >
                <Icon className="h-5 w-5" aria-hidden />
                {label}
              </button>
            )
          })}
        </div>
      </PopoverContent>
    </Popover>
  )
}

function DatePicker({ note, disabled, onPatch }: { note: Note; disabled: boolean; onPatch: (p: NotePatch) => void }) {
  const [open, setOpen] = useState(false)
  const eff = note.effective_date
  const label = eff ? `${formatShortDate(eff)}（${relativeDays(note.days_until)}）` : '未設定日期'
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <Tooltip label={disabled ? label : `設定日期：${label}`}>
        <PopoverTrigger className={cn(ctrl, 'h-9 gap-1.5 px-2 text-sm')} disabled={disabled} aria-label={`日期：${label}`}>
          <CalendarDays className={cn('h-5 w-5', !eff && 'opacity-40')} aria-hidden />
          {eff && <span className="tabular-nums">{formatShortDate(eff)}</span>}
        </PopoverTrigger>
      </Tooltip>
      <PopoverContent align="start" label="選擇日期" className="w-60 space-y-2">
        <Input
          type="date"
          aria-label="日期"
          defaultValue={eff ?? ''}
          onChange={(e) => {
            const v = e.target.value
            if (/^\d{4}-\d{2}-\d{2}$/.test(v) && v !== eff) {
              onPatch({ event_date: v })
              setOpen(false)
            }
          }}
        />
        {note.period_enabled ? (
          <p className="text-xs text-slate-500">週期提醒必須有日期；修改日期會成為新的起始日。</p>
        ) : (
          eff && (
            <Button
              variant="ghost"
              size="sm"
              className="w-full"
              onClick={() => {
                onPatch({ event_date: null })
                setOpen(false)
              }}
            >
              <X className="h-4 w-4" /> 清除日期
            </Button>
          )
        )}
      </PopoverContent>
    </Popover>
  )
}

function PeriodControl({ note, disabled, onPatch }: { note: Note; disabled: boolean; onPatch: (p: NotePatch) => void }) {
  const [open, setOpen] = useState(false)
  const active = note.period_enabled && note.period_type
  const toggleLabel = active ? `週期：${PERIOD_LABEL[note.period_type!]}，點擊關閉週期` : '開啟週期提醒（預設每月）'
  return (
    <div className="flex items-center">
      {active && (
        <Popover open={open} onOpenChange={setOpen}>
          <Tooltip label={disabled ? PERIOD_LABEL[note.period_type!] : '變更週期'}>
            <PopoverTrigger className={cn(ctrl, 'h-9 px-1.5 text-xs font-medium')} disabled={disabled} aria-label={`週期：${PERIOD_LABEL[note.period_type!]}，點擊變更`}>
              {PERIOD_LABEL[note.period_type!]}
            </PopoverTrigger>
          </Tooltip>
          <PopoverContent align="end" label="選擇週期" className="w-40 p-1">
            <div role="listbox" aria-label="週期">
              {PERIOD_TYPES.map((p: PeriodType) => (
                <button
                  key={p}
                  type="button"
                  role="option"
                  aria-selected={p === note.period_type}
                  onClick={() => {
                    setOpen(false)
                    if (p !== note.period_type) onPatch({ period_type: p })
                  }}
                  className={cn(
                    'block w-full rounded-lg px-3 py-2 text-left text-sm hover:bg-slate-100',
                    p === note.period_type && 'bg-slate-800 text-white hover:bg-slate-700',
                  )}
                >
                  {PERIOD_LABEL[p]}
                </button>
              ))}
            </div>
          </PopoverContent>
        </Popover>
      )}
      <Tooltip label={toggleLabel}>
        <button
          type="button"
          className={cn(ctrl, 'h-9 w-9', !active && 'opacity-40 hover:opacity-80')}
          aria-label={toggleLabel}
          aria-pressed={!!active}
          disabled={disabled}
          onClick={() => onPatch({ period_enabled: !active })}
        >
          <Repeat className="h-5 w-5" aria-hidden />
        </button>
      </Tooltip>
    </div>
  )
}
