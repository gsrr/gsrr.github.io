/** Local business dates (Asia/Taipei) as ISO "YYYY-MM-DD" strings — never UTC midnight timestamps. */

export const APP_TZ = 'Asia/Taipei'

export function todayISO(now: Date = new Date()): string {
  // en-CA formats as YYYY-MM-DD
  return new Intl.DateTimeFormat('en-CA', { timeZone: APP_TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(now)
}

export function formatDate(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  return `${y}/${m}/${d}`
}

export function formatShortDate(iso: string, today: string = todayISO()): string {
  const [y, m, d] = iso.split('-').map(Number)
  return y === Number(today.slice(0, 4)) ? `${m}/${d}` : `${y}/${m}/${d}`
}

export function relativeDays(days: number | null): string {
  if (days === null) return ''
  if (days === 0) return '今天'
  if (days === 1) return '明天'
  if (days === -1) return '昨天'
  return days > 0 ? `${days} 天後` : `${-days} 天前`
}

/** Note background by days until the effective date (no colour stored server-side). Palette: theme/colors.ts */
export { noteColor } from '@/theme/colors'
