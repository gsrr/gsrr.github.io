/**
 * Mirror of backend app/services/recurrence.py, used only for optimistic UI.
 * The server response always replaces the optimistic value.
 * All dates are ISO "YYYY-MM-DD" local business dates; arithmetic uses UTC date parts only.
 */
import type { Note, NotePatch, PeriodType } from '@/types'

const DAY_STEPS: Partial<Record<PeriodType, number>> = { daily: 1, weekly: 7, biweekly: 14 }
const MONTH_STEPS: Partial<Record<PeriodType, number>> = { monthly: 1, quarterly: 3, yearly: 12 }

function parts(iso: string): [number, number, number] {
  const [y, m, d] = iso.split('-').map(Number)
  return [y, m, d]
}

function iso(y: number, m: number, d: number): string {
  return `${String(y).padStart(4, '0')}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`
}

function toDayNumber(s: string): number {
  const [y, m, d] = parts(s)
  return Date.UTC(y, m - 1, d) / 86_400_000
}

function fromDayNumber(n: number): string {
  const dt = new Date(n * 86_400_000)
  return iso(dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate())
}

export function daysBetween(from: string, to: string): number {
  return toDayNumber(to) - toDayNumber(from)
}

function daysInMonth(y: number, m: number): number {
  return new Date(Date.UTC(y, m, 0)).getUTCDate()
}

export function addMonths(anchor: string, months: number): string {
  const [y, m, d] = parts(anchor)
  const total = y * 12 + (m - 1) + months
  const ny = Math.floor(total / 12)
  const nm = (total % 12) + 1
  return iso(ny, nm, Math.min(d, daysInMonth(ny, nm)))
}

export function nextOccurrence(anchor: string, period: PeriodType, today: string): string {
  if (anchor >= today) return anchor
  const dayStep = DAY_STEPS[period]
  if (dayStep) {
    const delta = daysBetween(anchor, today)
    const k = Math.ceil(delta / dayStep)
    return fromDayNumber(toDayNumber(anchor) + k * dayStep)
  }
  const monthStep = MONTH_STEPS[period]!
  const [ay, am] = parts(anchor)
  const [ty, tm] = parts(today)
  const monthsDiff = (ty - ay) * 12 + (tm - am)
  const n = Math.max(Math.floor(monthsDiff / monthStep), 0)
  let candidate = addMonths(anchor, n * monthStep)
  if (candidate < today) candidate = addMonths(anchor, (n + 1) * monthStep)
  return candidate
}

export function effectiveDate(eventDate: string | null, enabled: boolean, period: PeriodType | null, today: string): string | null {
  if (!eventDate) return null
  return enabled && period ? nextOccurrence(eventDate, period, today) : eventDate
}

/** Apply an inline patch the same way the server does (see backend notes.apply_patch). */
export function applyNotePatch(note: Note, patch: NotePatch, today: string): Note {
  const n: Note = { ...note, ...pick(patch, ['title', 'content', 'category', 'shared']) }
  const oldEff = effectiveDate(note.event_date, note.period_enabled, note.period_type, today)
  const enabledTarget = patch.period_enabled ?? note.period_enabled
  const dateGiven = 'event_date' in patch
  if (dateGiven) n.event_date = patch.event_date ?? null
  if (enabledTarget && !note.period_enabled) {
    n.event_date = n.event_date ?? today
    n.period_type = patch.period_type ?? 'monthly'
    n.period_enabled = true
  } else if (!enabledTarget && note.period_enabled) {
    if (!dateGiven) n.event_date = oldEff
    n.period_type = null
    n.period_enabled = false
  } else if (patch.period_type && enabledTarget && patch.period_type !== note.period_type) {
    if (!dateGiven) n.event_date = oldEff
    n.period_type = patch.period_type
  }
  n.effective_date = effectiveDate(n.event_date, n.period_enabled, n.period_type, today)
  n.days_until = n.effective_date ? daysBetween(today, n.effective_date) : null
  return n
}

function pick<T extends object, K extends keyof T>(o: T, keys: K[]): Partial<T> {
  const out: Partial<T> = {}
  for (const k of keys) if (k in o && o[k] !== undefined) out[k] = o[k]
  return out
}
