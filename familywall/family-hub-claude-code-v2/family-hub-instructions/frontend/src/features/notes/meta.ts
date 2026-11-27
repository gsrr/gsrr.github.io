import {
  Briefcase, Cake, Car, Dumbbell, Fish, GraduationCap, House, Lightbulb, Music, Plane, ShoppingCart, Stethoscope,
  StickyNote, Utensils, Wallet, Wrench, type LucideIcon,
} from 'lucide-react'
import type { Category, Note, NoteFilters, PeriodType } from '@/types'

export const CATEGORY_META: Record<Category, { label: string; icon: LucideIcon }> = {
  general: { label: '一般', icon: StickyNote },
  family: { label: '家庭', icon: House },
  education: { label: '教育', icon: GraduationCap },
  work: { label: '工作', icon: Briefcase },
  finance: { label: '財務', icon: Wallet },
  health: { label: '健康', icon: Stethoscope },
  travel: { label: '旅遊', icon: Plane },
  transport: { label: '交通', icon: Car },
  shopping: { label: '購物', icon: ShoppingCart },
  birthday: { label: '生日', icon: Cake },
  food: { label: '飲食', icon: Utensils },
  music: { label: '音樂', icon: Music },
  sport: { label: '運動', icon: Dumbbell },
  pet: { label: '寵物', icon: Fish },
  repair: { label: '維修', icon: Wrench },
  idea: { label: '點子', icon: Lightbulb },
}

export const PERIOD_LABEL: Record<PeriodType, string> = {
  daily: '每天',
  weekly: '每週',
  biweekly: '每兩週',
  monthly: '每月',
  quarterly: '每季',
  yearly: '每年',
}

export const DEFAULT_FILTERS: NoteFilters = {
  q: '',
  share: 'all',
  category: '',
  task_type: 'all',
  include_expired: true,
}

export function activeFilterCount(f: NoteFilters): number {
  return (
    (f.share !== 'all' ? 1 : 0) + (f.category ? 1 : 0) + (f.task_type !== 'all' ? 1 : 0) + (f.include_expired ? 0 : 1)
  )
}

/** Query params sent to the server (search/filtering is server-side). */
export function filtersToQuery(f: NoteFilters): Record<string, string> {
  const q: Record<string, string> = {}
  if (f.q.trim()) q.q = f.q.trim()
  if (f.share !== 'all') q.share = f.share
  if (f.category) q.category = f.category
  if (f.task_type !== 'all') q.task_type = f.task_type
  if (!f.include_expired) q.include_expired = 'false'
  return q
}

/** Client-side mirror of the server sort, used after optimistic edits. */
export function sortNotes(notes: Note[]): Note[] {
  const key = (n: Note): [number, number, string] => {
    const d = n.days_until
    if (d === null) return [1, 0, n.id]
    return d >= 0 ? [0, d, n.id] : [2, -d, n.id]
  }
  return [...notes].sort((a, b) => {
    const ka = key(a)
    const kb = key(b)
    return ka[0] - kb[0] || ka[1] - kb[1] || (ka[2] < kb[2] ? -1 : ka[2] > kb[2] ? 1 : 0)
  })
}
