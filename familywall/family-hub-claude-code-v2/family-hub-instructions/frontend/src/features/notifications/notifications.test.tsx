import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { ME_KEY } from '@/features/auth/useAuth'
import type { AppNotification } from '@/types'
import { flattenNotifications, notificationKeys } from './hooks'
import { NotificationBell, notificationTime } from './NotificationBell'
import { RealtimeProvider, realtimeUrl, useRealtimeStatus } from './RealtimeProvider'

const n = (over: Partial<AppNotification> = {}): AppNotification => ({
  id: 'n1', family_id: 'f1', module: 'bank', event_type: 'bank.deposit_requested', title: '新存款申請',
  message: 'Bob 申請存款 NT$ 100.00，請確認', resource_type: 'bank_request', resource_id: 'r1',
  link: '/families/f1/bank/accounts/a1?request=r1', created_at: new Date().toISOString(), read_at: null, ...over,
})

function mockApi(state: { items: AppNotification[] }) {
  const calls: { method: string; path: string }[] = []
  document.cookie = 'fh_csrf=tok; path=/'
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit) => {
      const path = url.replace(/^\/api/, '').split('?')[0]
      calls.push({ method: String(init.method), path })
      const unread = () => state.items.filter((i) => !i.read_at).length
      if (path === '/notifications/unread-count') return new Response(JSON.stringify({ unread: unread() }))
      if (path === '/notifications') return new Response(JSON.stringify({ items: state.items, has_more: false, unread: unread() }))
      if (path === '/notifications/read-all') {
        state.items = state.items.map((i) => ({ ...i, read_at: i.read_at ?? 'now' }))
        return new Response(JSON.stringify({ unread: 0 }))
      }
      const m = path.match(/^\/notifications\/(.+)\/read$/)
      if (m) {
        state.items = state.items.map((i) => (i.id === m[1] ? { ...i, read_at: 'now' } : i))
        return new Response(JSON.stringify(state.items.find((i) => i.id === m[1])))
      }
      return new Response('{}', { status: 404 })
    }),
  )
  return calls
}

function renderUi(ui: ReactElement, qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return {
    qc,
    ...render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/']} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
          <TooltipProvider>
            <Routes>
              <Route path="/" element={ui} />
              <Route path="/families/:fid/bank/accounts/:aid" element={<p>帳戶頁面</p>} />
            </Routes>
          </TooltipProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('NotificationBell', () => {
  it('shows the unread count and the list with read/unread states and times', async () => {
    mockApi({ items: [n(), n({ id: 'n2', title: '存款已入帳', read_at: '2026-01-01T00:00:00Z', created_at: '2026-01-01T00:00:00Z' })] })
    renderUi(<NotificationBell />)
    expect(await screen.findByTestId('unread-badge')).toHaveTextContent('1')
    await userEvent.click(screen.getByRole('button', { name: '通知（1 則未讀）' }))
    const items = await screen.findAllByTestId('notification-item')
    expect(items.map((i) => i.dataset.unread)).toEqual(['true', 'false'])
    expect(items[0]).toHaveTextContent('未讀：新存款申請')
    expect(items[0]).toHaveTextContent('剛剛')
  })

  it('opening an item marks it read and navigates to the related transaction', async () => {
    const calls = mockApi({ items: [n()] })
    renderUi(<NotificationBell />)
    await userEvent.click(await screen.findByRole('button', { name: /通知/ }))
    await userEvent.click(await screen.findByTestId('notification-item'))
    expect(await screen.findByText('帳戶頁面')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST' && c.path === '/notifications/n1/read')).toBe(true)
  })

  it('mark all as read and empty state', async () => {
    const calls = mockApi({ items: [n(), n({ id: 'n2' })] })
    renderUi(<NotificationBell />)
    await userEvent.click(await screen.findByRole('button', { name: '通知（2 則未讀）' }))
    await userEvent.click(await screen.findByRole('button', { name: /全部標為已讀/ }))
    await waitFor(() => expect(screen.queryByTestId('unread-badge')).not.toBeInTheDocument())
    expect(calls.filter((c) => c.path === '/notifications/read-all')).toHaveLength(1)
    vi.unstubAllGlobals()
    mockApi({ items: [] })
    const { unmount } = renderUi(<NotificationBell />)
    unmount()
  })

  it('empty state', async () => {
    mockApi({ items: [] })
    renderUi(<NotificationBell />)
    await userEvent.click(await screen.findByRole('button', { name: '通知' }))
    expect(await screen.findByText('目前沒有通知')).toBeInTheDocument()
  })

  it('does not poll the server', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const calls = mockApi({ items: [n()] })
    renderUi(<NotificationBell />)
    await screen.findByTestId('unread-badge')
    const before = calls.length
    await act(async () => {
      vi.advanceTimersByTime(10 * 60_000)
    })
    expect(calls.length).toBe(before)
  })

  it('helpers: de-duplication and relative time', () => {
    expect(flattenNotifications([{ items: [n(), n({ id: 'n2' })], has_more: true, unread: 2 }, { items: [n({ id: 'n2' })], has_more: false, unread: 2 }]).map((x) => x.id)).toEqual(['n1', 'n2'])
    const now = Date.parse('2026-11-27T10:00:00Z')
    expect(notificationTime('2026-11-27T09:59:30Z', now)).toBe('剛剛')
    expect(notificationTime('2026-11-27T09:45:00Z', now)).toBe('15 分鐘前')
    expect(notificationTime('2026-11-27T07:00:00Z', now)).toBe('3 小時前')
  })
})

// ---------------------------------------------------------------- WebSocket client

class FakeSocket {
  static instances: FakeSocket[] = []
  readyState = 0
  sent: string[] = []
  closedWith: number | null = null
  onopen: (() => void) | null = null
  onmessage: ((m: { data: string }) => void) | null = null
  onclose: ((e: { code: number }) => void) | null = null
  onerror: (() => void) | null = null
  constructor(public url: string) {
    FakeSocket.instances.push(this)
  }
  send(s: string) {
    this.sent.push(s)
  }
  close(code = 1000) {
    if (this.readyState === 3) return
    this.readyState = 3
    this.closedWith = code
    this.onclose?.({ code })
  }
  // test helpers
  open() {
    this.readyState = 1
    this.onopen?.()
  }
  emit(ev: unknown) {
    this.onmessage?.({ data: JSON.stringify(ev) })
  }
  drop(code = 1006) {
    this.readyState = 3
    this.onclose?.({ code })
  }
}

function Status() {
  return <p data-testid="rt-status">{useRealtimeStatus()}</p>
}

const options = { url: 'ws://test/api/ws', createSocket: (u: string) => new FakeSocket(u) as unknown as WebSocket, minBackoffMs: 100, maxBackoffMs: 800, staleMs: 5000 }

function renderRealtime() {
  const qc = new QueryClient()
  const spy = vi.spyOn(qc, 'invalidateQueries')
  const utils = render(
    <QueryClientProvider client={qc}>
      <RealtimeProvider options={options}>
        <Status />
      </RealtimeProvider>
    </QueryClientProvider>,
  )
  return { qc, spy, ...utils }
}

const invalidated = (spy: { mock: { calls: unknown[][] } }) => spy.mock.calls.map((c) => JSON.stringify((c[0] as { queryKey: unknown }).queryKey))

describe('RealtimeProvider', () => {
  beforeEach(() => {
    FakeSocket.instances = []
    vi.stubGlobal('WebSocket', { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 })
    vi.useFakeTimers()
  })

  it('uses ws:// on http and wss:// on https, same host, no token in the URL', () => {
    expect(realtimeUrl({ protocol: 'http:', host: 'h:8080' })).toBe('ws://h:8080/api/ws')
    expect(realtimeUrl({ protocol: 'https:', host: 'family.example.com' })).toBe('wss://family.example.com/api/ws')
  })

  it('one shared connection; hello sets the unread count; events refresh notifications and bank data', () => {
    const { qc, spy } = renderRealtime()
    expect(FakeSocket.instances).toHaveLength(1)
    const ws = FakeSocket.instances[0]
    act(() => ws.open())
    expect(screen.getByTestId('rt-status')).toHaveTextContent('open')
    expect(invalidated(spy)).toEqual(expect.arrayContaining(['["notifications"]', '["bank"]'])) // sync after connect
    act(() => ws.emit({ type: 'hello', unread: 4 }))
    expect(qc.getQueryData(notificationKeys.unread)).toEqual({ unread: 4 })
    spy.mockClear()
    act(() => ws.emit({ type: 'notification', notification: { family_id: 'f1', module: 'bank' } }))
    expect(invalidated(spy)).toEqual(expect.arrayContaining(['["notifications"]', '["bank","f1"]']))
    spy.mockClear()
    act(() => ws.emit({ type: 'bank_changed', family_id: 'f2', account_id: 'a' }))
    expect(invalidated(spy)).toEqual(expect.arrayContaining(['["bank","f2"]', '["families","f2","modules"]']))
    act(() => ws.emit({ type: 'ping' }))
    expect(ws.sent).toEqual(['pong'])
  })

  it('reconnects with backoff after a lost connection and re-syncs', () => {
    const { spy } = renderRealtime()
    act(() => FakeSocket.instances[0].open())
    act(() => FakeSocket.instances[0].drop())
    expect(screen.getByTestId('rt-status')).toHaveTextContent('closed')
    act(() => vi.advanceTimersByTime(40))
    expect(FakeSocket.instances).toHaveLength(1) // not immediately (backoff)
    act(() => vi.advanceTimersByTime(200))
    expect(FakeSocket.instances).toHaveLength(2)
    act(() => FakeSocket.instances[1].drop()) // fails again: longer wait (100-200 ms with jitter)
    act(() => vi.advanceTimersByTime(90))
    expect(FakeSocket.instances).toHaveLength(2)
    act(() => vi.advanceTimersByTime(200))
    expect(FakeSocket.instances).toHaveLength(3)
    spy.mockClear()
    act(() => FakeSocket.instances[2].open())
    expect(invalidated(spy)).toEqual(expect.arrayContaining(['["notifications"]', '["bank"]'])) // offline recovery
  })

  it('a silent (dead) connection is closed by the watchdog and replaced', () => {
    renderRealtime()
    act(() => FakeSocket.instances[0].open())
    act(() => vi.advanceTimersByTime(5001))
    expect(FakeSocket.instances[0].closedWith).toBe(1000)
    act(() => vi.advanceTimersByTime(1000))
    expect(FakeSocket.instances).toHaveLength(2)
  })

  it('returning to the foreground reconnects immediately and re-syncs (iPhone background)', () => {
    const { spy } = renderRealtime()
    act(() => FakeSocket.instances[0].open())
    act(() => FakeSocket.instances[0].drop())
    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true })
    spy.mockClear()
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    expect(FakeSocket.instances).toHaveLength(2)
    expect(invalidated(spy)).toEqual(expect.arrayContaining(['["notifications"]', '["bank"]']))
  })

  it('session end / logout: no reconnect; unmount closes the socket', () => {
    const { qc, unmount } = renderRealtime()
    act(() => FakeSocket.instances[0].open())
    qc.setQueryData(ME_KEY, { id: 'u1', username: 'a', display_name: 'A' })
    act(() => FakeSocket.instances[0].emit({ type: 'session_ended' }))
    expect(qc.getQueryData(ME_KEY)).toBeNull()
    act(() => FakeSocket.instances[0].drop(4401))
    act(() => vi.advanceTimersByTime(10_000))
    expect(FakeSocket.instances).toHaveLength(1)
    unmount()

    FakeSocket.instances = []
    const second = renderRealtime()
    act(() => FakeSocket.instances[0].open())
    second.unmount()
    expect(FakeSocket.instances[0].closedWith).toBe(1000)
    act(() => vi.advanceTimersByTime(10_000))
    expect(FakeSocket.instances).toHaveLength(1)
  })
})

describe('header integration', () => {
  it('the bell lives in the shared header for signed-in users', async () => {
    mockApi({ items: [n()] })
    const { AppHeader } = await import('@/components/AppHeader')
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    qc.setQueryData(ME_KEY, { id: 'u1', username: 'a', display_name: 'A' })
    renderUi(<AppHeader title="任何頁面" />, qc)
    const header = screen.getByRole('banner')
    expect(await within(header).findByTestId('notification-bell')).toBeInTheDocument()
  })
})
