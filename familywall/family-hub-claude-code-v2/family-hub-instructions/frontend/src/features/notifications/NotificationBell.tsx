import { Bell, CheckCheck } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip } from '@/components/ui/tooltip'
import type { AppNotification } from '@/types'
import { cn } from '@/utils/cn'
import { flattenNotifications, useMarkAllRead, useMarkRead, useNotificationList, useUnreadCount } from './hooks'

const timeFmt = new Intl.DateTimeFormat('zh-TW', {
  timeZone: 'Asia/Taipei', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
})

export function notificationTime(iso: string, now = Date.now()): string {
  const diff = Math.max(0, now - new Date(iso).getTime())
  if (diff < 60_000) return '剛剛'
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分鐘前`
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小時前`
  return timeFmt.format(new Date(iso))
}

/**
 * Shared header bell (all modules). Opening the list or marking a notification read never changes
 * the related transaction: pending requests stay pending until their workflow completes.
 */
export function NotificationBell() {
  const [open, setOpen] = useState(false)
  const unread = useUnreadCount().data?.unread ?? 0
  const list = useNotificationList(open)
  const markRead = useMarkRead()
  const markAll = useMarkAllRead()
  const navigate = useNavigate()
  const items = flattenNotifications(list.data?.pages)
  const label = unread ? `通知（${unread} 則未讀）` : '通知'

  const openItem = (n: AppNotification) => {
    if (!n.read_at) markRead.mutate(n.id)
    setOpen(false)
    if (n.link) navigate(n.link)
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <Tooltip label={label}>
        <PopoverTrigger
          aria-label={label}
          data-testid="notification-bell"
          className="relative inline-flex h-10 w-10 items-center justify-center rounded-lg text-slate-700 hover:bg-black/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-400"
        >
          <Bell className="h-5 w-5" aria-hidden />
          {unread > 0 && (
            <span
              className="absolute right-1 top-1 min-w-[1.1rem] rounded-full bg-rose-600 px-1 text-center text-[10px] font-semibold leading-[1.1rem] text-white"
              data-testid="unread-badge"
              aria-hidden
            >
              {unread > 99 ? '99+' : unread}
            </span>
          )}
        </PopoverTrigger>
      </Tooltip>
      <PopoverContent align="end" label="通知中心" className="w-[min(22rem,calc(100vw-1.5rem))] p-0">
        <div className="flex items-center justify-between border-b border-slate-100 px-3 py-2">
          <p className="text-sm font-semibold">通知</p>
          <button
            type="button"
            className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-slate-600 hover:bg-slate-100 disabled:opacity-40"
            disabled={unread === 0 || markAll.isPending}
            onClick={() => markAll.mutate()}
          >
            <CheckCheck className="h-3.5 w-3.5" aria-hidden /> 全部標為已讀
          </button>
        </div>
        <div className="max-h-[min(28rem,70dvh)] overflow-y-auto" data-testid="notification-list">
          {list.isPending ? (
            <p className="px-3 py-6 text-center text-sm text-slate-500">載入中…</p>
          ) : items.length === 0 ? (
            <p className="px-3 py-8 text-center text-sm text-slate-500">目前沒有通知</p>
          ) : (
            <ul className="divide-y divide-slate-100">
              {items.map((n) => (
                <li key={n.id}>
                  <button
                    type="button"
                    onClick={() => openItem(n)}
                    className={cn('flex w-full gap-2 px-3 py-2.5 text-left hover:bg-slate-50', !n.read_at && 'bg-sky-50/70')}
                    data-testid="notification-item"
                    data-unread={!n.read_at}
                  >
                    <span className={cn('mt-1.5 h-2 w-2 shrink-0 rounded-full', n.read_at ? 'bg-transparent' : 'bg-sky-600')} aria-hidden />
                    <span className="min-w-0 flex-1">
                      <span className={cn('block text-sm', !n.read_at && 'font-semibold')}>
                        {!n.read_at && <span className="sr-only">未讀：</span>}
                        {n.title}
                      </span>
                      <span className="block text-xs text-slate-600">{n.message}</span>
                      <span className="mt-0.5 block text-[11px] text-slate-400">{notificationTime(n.created_at)}</span>
                    </span>
                  </button>
                  {!n.read_at && (
                    <div className="-mt-2 flex justify-end px-3 pb-2">
                      <button type="button" className="text-[11px] text-slate-500 underline-offset-2 hover:underline" onClick={() => markRead.mutate(n.id)}>
                        標為已讀
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
          {list.hasNextPage && (
            <button type="button" className="w-full py-2 text-xs text-slate-600 hover:bg-slate-50" onClick={() => list.fetchNextPage()} disabled={list.isFetchingNextPage}>
              載入更多
            </button>
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}
