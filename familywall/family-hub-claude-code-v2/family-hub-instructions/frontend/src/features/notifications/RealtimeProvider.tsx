import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { ME_KEY } from '@/features/auth/useAuth'
import { familyKeys } from '@/features/family/hooks'
import { BASE_PATH } from '@/utils/basePath'
import { notificationKeys } from './hooks'

/**
 * One shared WebSocket per browser tab for the whole app (SPEC v0.6 NOTIFY-02). Modules do not open
 * their own connections. Events are only hints: on every event, (re)connect and return to the
 * foreground we re-fetch the authoritative data over HTTP (TanStack Query invalidation), so missed
 * or duplicated events cannot leave stale or double data. No periodic HTTP polling.
 */

export type RealtimeStatus = 'connecting' | 'open' | 'closed'
const StatusContext = createContext<RealtimeStatus>('closed')
export const useRealtimeStatus = () => useContext(StatusContext)

export interface RealtimeOptions {
  url?: string
  /** injectable for tests */
  createSocket?: (url: string) => WebSocket
  minBackoffMs?: number
  maxBackoffMs?: number
  /** no message (server pings every 25 s) for this long = dead connection */
  staleMs?: number
}

export function realtimeUrl(loc: Pick<Location, 'protocol' | 'host'> = window.location): string {
  return `${loc.protocol === 'https:' ? 'wss:' : 'ws:'}//${loc.host}${BASE_PATH}/api/ws`
}

type ServerEvent =
  | { type: 'hello'; unread: number }
  | { type: 'notification'; notification: { family_id: string | null; module: string } }
  | { type: 'notifications_changed' }
  | { type: 'bank_changed'; family_id: string; account_id: string }
  | { type: 'ping' }
  | { type: 'pong' }
  | { type: 'session_ended' }

export function applyEvent(qc: QueryClient, ev: ServerEvent, send: (s: string) => void): void {
  switch (ev.type) {
    case 'hello':
      qc.setQueryData(notificationKeys.unread, { unread: ev.unread })
      void qc.invalidateQueries({ queryKey: notificationKeys.list })
      break
    case 'notification':
      void qc.invalidateQueries({ queryKey: notificationKeys.all })
      if (ev.notification.module === 'bank' && ev.notification.family_id) {
        void qc.invalidateQueries({ queryKey: ['bank', ev.notification.family_id] })
      }
      break
    case 'notifications_changed':
      void qc.invalidateQueries({ queryKey: notificationKeys.all })
      break
    case 'bank_changed':
      void qc.invalidateQueries({ queryKey: ['bank', ev.family_id] })
      void qc.invalidateQueries({ queryKey: familyKeys.modules(ev.family_id) })
      break
    case 'ping':
      send('pong')
      break
    case 'session_ended':
      qc.setQueryData(ME_KEY, null) // RequireAuth redirects to /login
      break
  }
}

/** Re-fetch everything the realtime channel keeps fresh (after reconnect / foreground). */
function resync(qc: QueryClient) {
  void qc.invalidateQueries({ queryKey: notificationKeys.all })
  void qc.invalidateQueries({ queryKey: ['bank'] })
}

export function RealtimeProvider({ children, options }: { children: ReactNode; options?: RealtimeOptions }) {
  const qc = useQueryClient()
  const [status, setStatus] = useState<RealtimeStatus>('connecting')

  useEffect(() => {
    const url = options?.url ?? realtimeUrl()
    const create = options?.createSocket ?? ((u: string) => new WebSocket(u))
    const minB = options?.minBackoffMs ?? 1000
    const maxB = options?.maxBackoffMs ?? 30_000
    const staleMs = options?.staleMs ?? 70_000
    let ws: WebSocket | null = null
    let disposed = false
    let attempt = 0
    let retryTimer: ReturnType<typeof setTimeout> | null = null
    let watchdog: ReturnType<typeof setTimeout> | null = null
    let ended = false // session ended: do not reconnect

    const armWatchdog = () => {
      if (watchdog) clearTimeout(watchdog)
      watchdog = setTimeout(() => ws?.close(), staleMs)
    }

    const scheduleReconnect = () => {
      if (disposed || ended || retryTimer) return
      const base = Math.min(maxB, minB * 2 ** attempt)
      const delay = base / 2 + Math.random() * (base / 2) // jitter
      attempt += 1
      retryTimer = setTimeout(() => {
        retryTimer = null
        connect()
      }, delay)
    }

    const connect = () => {
      if (disposed || ended) return
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return
      setStatus('connecting')
      let sock: WebSocket
      try {
        sock = create(url)
      } catch {
        scheduleReconnect()
        return
      }
      ws = sock
      sock.onopen = () => {
        attempt = 0
        setStatus('open')
        armWatchdog()
        resync(qc) // recover anything missed while disconnected
      }
      sock.onmessage = (m) => {
        armWatchdog()
        let ev: ServerEvent
        try {
          ev = JSON.parse(String(m.data)) as ServerEvent
        } catch {
          return
        }
        if (ev.type === 'session_ended') ended = true
        applyEvent(qc, ev, (s) => sock.readyState === WebSocket.OPEN && sock.send(s))
      }
      sock.onclose = (e) => {
        if (ws === sock) ws = null
        if (watchdog) clearTimeout(watchdog)
        setStatus('closed')
        if (e.code === 4401 || e.code === 4403) {
          ended = true
          if (e.code === 4401) qc.setQueryData(ME_KEY, null)
          return
        }
        scheduleReconnect()
      }
      sock.onerror = () => sock.close()
    }

    const reconnectNow = () => {
      if (disposed || ended) return
      if (retryTimer) {
        clearTimeout(retryTimer)
        retryTimer = null
      }
      attempt = 0
      connect()
    }

    // iPhone Safari suspends/drops sockets in the background: on return, reconnect and re-sync.
    const onVisible = () => {
      if (document.visibilityState !== 'visible') return
      if (!ws || ws.readyState !== WebSocket.OPEN) reconnectNow()
      resync(qc)
    }
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('online', reconnectNow)
    connect()

    return () => {
      disposed = true
      document.removeEventListener('visibilitychange', onVisible)
      window.removeEventListener('online', reconnectNow)
      if (retryTimer) clearTimeout(retryTimer)
      if (watchdog) clearTimeout(watchdog)
      ws?.close(1000, 'logout') // unmounted on logout / leaving the authenticated area
    }
  }, [qc, options])

  return <StatusContext.Provider value={status}>{children}</StatusContext.Provider>
}
