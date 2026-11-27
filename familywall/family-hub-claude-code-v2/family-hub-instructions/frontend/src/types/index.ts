export type UUID = string

export interface User {
  id: UUID
  username: string
  display_name: string
}

export type FamilyRole = 'admin' | 'member'

export interface Member {
  user_id: UUID
  display_name: string
  role: FamilyRole
  joined_at: string
}

export interface Family {
  id: UUID
  name: string
  my_role: FamilyRole
  member_count: number
  members: Member[]
  created_at?: string
}

export interface Invitation {
  id: UUID
  created_at: string
  expires_at: string
  created_by_name: string
  token?: string
}

export interface ModuleInfo {
  key: string
  name: string
  enabled: boolean
  summary: Record<string, unknown> | null
}

export const CATEGORIES = [
  'general', 'family', 'education', 'work', 'finance', 'health', 'travel', 'transport',
  'shopping', 'birthday', 'food', 'music', 'sport', 'pet', 'repair', 'idea',
] as const
export type Category = (typeof CATEGORIES)[number]

export const PERIOD_TYPES = ['daily', 'weekly', 'biweekly', 'monthly', 'quarterly', 'yearly'] as const
export type PeriodType = (typeof PERIOD_TYPES)[number]

export interface Note {
  id: UUID
  title: string
  content: string
  category: Category
  shared: boolean
  event_date: string | null
  effective_date: string | null
  days_until: number | null
  period_enabled: boolean
  period_type: PeriodType | null
  owner: { id: UUID; display_name: string }
  permissions: { can_edit: boolean }
  created_at: string
  updated_at: string
}

export type NotePatch = Partial<{
  title: string
  content: string
  category: Category
  shared: boolean
  event_date: string | null
  period_enabled: boolean
  period_type: PeriodType
}>

export interface NoteFilters {
  q: string
  share: 'all' | 'private' | 'shared'
  category: Category | ''
  task_type: 'all' | 'periodic' | 'once'
  include_expired: boolean
}

export interface PersonRef {
  id: UUID
  display_name: string
}

export type BankRole = 'banker' | 'depositor' | 'none'

export interface Bank {
  id: UUID
  name: string
  banker: PersonRef
  my_role: BankRole
  total_balance: string | null
  account_count: number | null
  created_at: string
}

export interface BankState {
  bank: Bank | null
  can_create: boolean
}

export interface Account {
  id: UUID
  display_name: string
  owner: PersonRef | null
  depositor_label: string | null
  currency: string
  opening_date: string
  balance: string
  annual_rate: string
  created_at: string
}

export interface Rate {
  id: UUID
  annual_rate: string
  effective_date: string
  created_at: string
}

export interface AccountDetail extends Account {
  cumulative_interest: string
  can_write: boolean
  rates: Rate[]
  balance_series: { date: string; balance: string }[]
  // v0.6
  reserved_amount: string
  available_balance: string
  is_depositor: boolean
  can_request: boolean
  direct_entry_types: ('deposit' | 'withdrawal' | 'interest')[]
  auto_interest: boolean
  settled_through: string | null
}

export type RequestKind = 'deposit' | 'withdrawal'
export type RequestStatus =
  | 'pending_banker_confirmation'
  | 'pending_depositor_confirmation'
  | 'completed'
  | 'rejected'
  | 'cancelled'

export interface BankRequest {
  id: UUID
  account_id: UUID
  account_name: string
  kind: RequestKind
  amount: string
  memo: string | null
  status: RequestStatus
  requested_by: PersonRef
  created_at: string
  banker_confirmed_at: string | null
  depositor_confirmed_at: string | null
  closed_at: string | null
  reject_reason: string | null
  ledger_transaction_id: UUID | null
  actions: { banker_confirm: boolean; reject: boolean; cancel: boolean; depositor_confirm: boolean }
}

export interface AppNotification {
  id: UUID
  family_id: UUID | null
  module: string
  event_type: string
  title: string
  message: string
  resource_type: string | null
  resource_id: string | null
  link: string | null
  created_at: string
  read_at: string | null
}

export interface NotificationPage {
  items: AppNotification[]
  has_more: boolean
  unread: number
}

export type TxType = 'deposit' | 'withdrawal' | 'interest' | 'reversal'

export interface Transaction {
  id: UUID
  sequence: number
  type: TxType
  signed_amount: string
  balance_after: string
  effective_date: string
  memo: string | null
  actor: PersonRef
  created_at: string
  reversal_of: UUID | null
  reversed_by: UUID | null
}

export interface TransactionPage {
  items: Transaction[]
  total: number
  limit: number
  offset: number
}

export interface MemberLocation {
  latitude: number
  longitude: number
  accuracy: number
  captured_at: string
  received_at: string
  stale: boolean
}

export interface LocationMember {
  user_id: UUID
  display_name: string
  is_me: boolean
  sharing: boolean
  location: MemberLocation | null
}

export interface LocationSettings {
  update_interval_seconds: number
  movement_threshold_meters: number
  stale_seconds: number
  poll_seconds: number
  tile_url: string
  tile_attribution: string
}

export interface LocationOverview {
  my_sharing: boolean
  members: LocationMember[]
  settings: LocationSettings
  server_time: string
}
