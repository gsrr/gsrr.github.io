/**
 * Central colour palette (Enhancement SPEC v0.5 §2). Change values here only.
 * The page background is also exposed to Tailwind as `bg-canvas` (tailwind.config.js imports this file).
 */
export const PAGE_BACKGROUND = '#F0EDE6'

/** Note card background by days until the effective date (Asia/Taipei). */
export const NOTE_COLORS = {
  later: '#A8D9A5', // more than 7 days
  week: '#FFD09A', // 4–7 days
  soon: '#FFE477', // 2–3 days
  tomorrow: '#F5B2CF', // 1 day
  today: '#F3A09A', // today
  expired: '#C9CDD2', // before today
  undated: '#FFFFFF', // no date
} as const

export function noteColor(days: number | null): string {
  if (days === null) return NOTE_COLORS.undated
  if (days < 0) return NOTE_COLORS.expired
  if (days === 0) return NOTE_COLORS.today
  if (days === 1) return NOTE_COLORS.tomorrow
  if (days <= 3) return NOTE_COLORS.soon
  if (days <= 7) return NOTE_COLORS.week
  return NOTE_COLORS.later
}
