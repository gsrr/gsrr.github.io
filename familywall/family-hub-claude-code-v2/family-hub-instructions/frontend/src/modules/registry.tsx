/**
 * Frontend registry of family feature modules. Adding a module = add an entry here,
 * a route in App.tsx and a backend ModuleDef. Family Home renders only modules that are
 * both registered here and enabled for the family (no placeholder cards in production).
 */
import { Landmark, MapPin, StickyNote, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { formatMoney } from '@/utils/money'

export interface ModuleDef {
  key: string
  title: string
  icon: LucideIcon
  /** pastel card background + icon tint */
  card: string
  tint: string
  path: (familyId: string) => string
  summary: (s: Record<string, unknown> | null) => ReactNode
}

export const MODULES: ModuleDef[] = [
  {
    key: 'notes',
    title: '家庭便利貼',
    icon: StickyNote,
    card: 'bg-amber-200 border-amber-300/60 hover:bg-amber-300/80',
    tint: 'bg-white/60 text-amber-900',
    path: (fid) => `/families/${fid}/notes`,
    summary: (s) => {
      const count = typeof s?.count === 'number' ? s.count : 0
      return count ? `${count} 張便利貼` : '還沒有便利貼'
    },
  },
  {
    key: 'bank',
    title: '家庭銀行',
    icon: Landmark,
    card: 'bg-emerald-200 border-emerald-300/60 hover:bg-emerald-300/80',
    tint: 'bg-white/60 text-emerald-900',
    path: (fid) => `/families/${fid}/bank`,
    summary: (s) => {
      if (!s || s.exists === false) return '尚未開設'
      if (s.role === 'banker') return `管理 ${s.account_count as number} 個帳戶 · NT$ ${formatMoney(String(s.total_balance))}`
      if (s.role === 'depositor') return `我的存款 NT$ ${formatMoney(String(s.total_balance))}`
      return '虛擬記帳'
    },
  },
  {
    key: 'location',
    title: '家庭位置',
    icon: MapPin,
    card: 'bg-sky-200 border-sky-300/60 hover:bg-sky-300/80',
    tint: 'bg-white/60 text-sky-900',
    path: (fid) => `/families/${fid}/location`,
    summary: (s) => {
      const n = typeof s?.sharing_count === 'number' ? s.sharing_count : 0
      const mine = s?.my_sharing ? '我正在分享' : '我未分享'
      return n ? `${n} 位成員分享中 · ${mine}` : '尚無成員分享位置'
    },
  },
]
