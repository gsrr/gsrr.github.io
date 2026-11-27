import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/services/api'
import type { AppNotification, NotificationPage } from '@/types'

export const notificationKeys = {
  all: ['notifications'] as const,
  unread: ['notifications', 'unread'] as const,
  list: ['notifications', 'list'] as const,
}

/** No polling: kept fresh by WebSocket events, reconnects and returning to the foreground. */
export function useUnreadCount(enabled = true) {
  return useQuery({
    queryKey: notificationKeys.unread,
    queryFn: () => api.get<{ unread: number }>('/notifications/unread-count'),
    enabled,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  })
}

export function useNotificationList(enabled: boolean) {
  return useInfiniteQuery({
    queryKey: notificationKeys.list,
    queryFn: ({ pageParam }) => api.get<NotificationPage>('/notifications', { limit: 20, before: pageParam ?? undefined }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => (last.has_more ? last.items[last.items.length - 1]?.id ?? null : null),
    enabled,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  })
}

/** De-duplicated (by id) flat list of the loaded pages. */
export function flattenNotifications(pages: NotificationPage[] | undefined): AppNotification[] {
  const seen = new Set<string>()
  const out: AppNotification[] = []
  for (const p of pages ?? []) {
    for (const n of p.items) {
      if (!seen.has(n.id)) {
        seen.add(n.id)
        out.push(n)
      }
    }
  }
  return out
}

export function useMarkRead() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.post<AppNotification>(`/notifications/${id}/read`),
    onSuccess: () => qc.invalidateQueries({ queryKey: notificationKeys.all }),
  })
}

export function useMarkAllRead() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.post<{ unread: number }>('/notifications/read-all'),
    onSuccess: () => qc.invalidateQueries({ queryKey: notificationKeys.all }),
  })
}
