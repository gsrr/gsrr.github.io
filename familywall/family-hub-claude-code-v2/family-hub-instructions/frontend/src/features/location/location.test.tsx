import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import type { LocationOverview } from '@/types'
import { distanceMeters, LocationReporter, type Fix, type UploadResult } from './reporter'

vi.mock('./LocationMap', () => ({
  LocationMap: ({ members }: { members: { display_name: string; location: unknown }[] }) => (
    <div data-testid="location-map">{members.filter((m) => m.location).map((m) => m.display_name).join(',')}</div>
  ),
}))

// ---------------------------------------------------------------- fake browser geolocation

class FakeGeo {
  watchCb: PositionCallback | null = null
  watchErr: PositionErrorCallback | null = null
  cleared: number[] = []
  currentRequests = 0
  watchPosition = vi.fn((ok: PositionCallback, err?: PositionErrorCallback | null) => {
    this.watchCb = ok
    this.watchErr = err ?? null
    return 7
  })
  getCurrentPosition = vi.fn(() => {
    this.currentRequests += 1
  })
  clearWatch = vi.fn((id: number) => this.cleared.push(id))
  emit(lat: number, lon: number, timestamp: number, accuracy = 10) {
    this.watchCb?.({ coords: { latitude: lat, longitude: lon, accuracy }, timestamp } as GeolocationPosition)
  }
  fail(code: number) {
    this.watchErr?.({ code, message: '', PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3 } as GeolocationPositionError)
  }
}

function makeReporter(opts: { upload?: (f: Fix) => Promise<UploadResult> } = {}) {
  const geo = new FakeGeo()
  let now = 1_000_000
  const statuses: string[] = []
  const uploads: Fix[] = []
  const listeners: Record<string, () => void> = {}
  const doc = {
    visibilityState: 'visible' as DocumentVisibilityState,
    addEventListener: (t: string, fn: () => void) => (listeners[t] = fn),
    removeEventListener: (t: string) => delete listeners[t],
  }
  const reporter = new LocationReporter(geo as unknown as Geolocation, {
    intervalMs: 60_000,
    thresholdMeters: 50,
    upload: opts.upload ?? (async (f) => (uploads.push(f), 'ok')),
    onStatus: (s) => statuses.push(s),
    now: () => now,
    doc: doc as unknown as Document,
  })
  return { geo, reporter, statuses, uploads, listeners, advance: (ms: number) => (now += ms), clock: () => now }
}

const flush = () => new Promise((r) => setTimeout(r, 0))

describe('LocationReporter', () => {
  beforeEach(() => vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] }))
  afterEach(() => vi.useRealTimers())

  it('prefers watchPosition, uploads the first fix with its device capture time', async () => {
    const { geo, reporter, uploads, statuses } = makeReporter()
    reporter.start()
    expect(geo.watchPosition).toHaveBeenCalledWith(expect.any(Function), expect.any(Function), expect.objectContaining({ maximumAge: 0 }))
    geo.emit(25.0, 121.5, 999_000)
    await flush()
    expect(uploads).toEqual([{ latitude: 25.0, longitude: 121.5, accuracy: 10, capturedAt: 999_000 }])
    expect(statuses).toContain('active')
  })

  it('ignores cached or duplicate fixes (capture time not newer)', async () => {
    const { geo, reporter, uploads, advance } = makeReporter()
    reporter.start()
    geo.emit(25, 121.5, 1000)
    await flush()
    advance(120_000)
    geo.emit(26, 122, 1000) // same timestamp, different coordinates: a cached position
    geo.emit(26, 122, 900)
    await flush()
    expect(uploads).toHaveLength(1)
  })

  it('uploads on >= 50 m movement or after the interval, not for small moves', async () => {
    const { geo, reporter, uploads, advance } = makeReporter()
    reporter.start()
    geo.emit(25, 121.5, 1)
    await flush()
    advance(5_000)
    geo.emit(25.0002, 121.5, 2) // ~22 m
    await flush()
    expect(uploads).toHaveLength(1)
    advance(5_000)
    geo.emit(25.0006, 121.5, 3) // ~67 m from the last upload
    await flush()
    expect(uploads).toHaveLength(2)
    advance(61_000)
    geo.emit(25.0006, 121.5, 4) // not moved, but the interval passed
    await flush()
    expect(uploads).toHaveLength(3)
  })

  it('asks for a fresh fix on a timer and when returning to the foreground', () => {
    const { geo, reporter, listeners } = makeReporter()
    reporter.start()
    vi.advanceTimersByTime(60_000)
    expect(geo.currentRequests).toBe(1)
    listeners.visibilitychange()
    expect(geo.currentRequests).toBe(2)
  })

  it('stop clears the watch, the timer and the visibility listener', () => {
    const { geo, reporter, listeners } = makeReporter()
    reporter.start()
    reporter.stop()
    expect(geo.cleared).toEqual([7])
    vi.advanceTimersByTime(300_000)
    expect(geo.currentRequests).toBe(0)
    expect(listeners.visibilitychange).toBeUndefined()
    expect(reporter.isRunning()).toBe(false)
  })

  it('permission denied stops reporting and reports the status', () => {
    const { geo, reporter, statuses } = makeReporter()
    reporter.start()
    geo.fail(1)
    expect(statuses.at(-1)).toBe('denied')
    expect(geo.cleared).toEqual([7])
    geo.fail(2)
    expect(statuses.at(-1)).toBe('denied') // stopped: later errors are ignored
  })

  it('backs off after failed uploads and never uploads concurrently', async () => {
    let calls = 0
    let release: (r: UploadResult) => void = () => {}
    const { geo, reporter, advance, statuses } = makeReporter({
      upload: () => {
        calls += 1
        return new Promise<UploadResult>((r) => (release = r))
      },
    })
    reporter.start()
    geo.emit(25, 121, 1)
    geo.emit(26, 121, 2) // far away, but the first upload is still in flight
    expect(calls).toBe(1)
    release('retry')
    await flush()
    expect(statuses.at(-1)).toBe('error')
    geo.emit(27, 121, 3) // within the 5 s back-off
    expect(calls).toBe(1)
    advance(6_000)
    geo.emit(28, 121, 4)
    expect(calls).toBe(2)
  })

  it('stops when the server says sharing is off', async () => {
    const { geo, reporter } = makeReporter({ upload: async () => 'stopped' })
    reporter.start()
    geo.emit(25, 121, 1)
    await flush()
    expect(reporter.isRunning()).toBe(false)
    expect(geo.cleared).toEqual([7])
  })

  it('reports unsupported browsers', () => {
    const statuses: string[] = []
    new LocationReporter(undefined, { intervalMs: 1, thresholdMeters: 1, upload: async () => 'ok', onStatus: (s) => statuses.push(s) }).start()
    expect(statuses).toEqual(['unsupported'])
  })

  it('distance is computed with the haversine formula', () => {
    expect(distanceMeters({ latitude: 25, longitude: 121 }, { latitude: 25, longitude: 121 })).toBe(0)
    const d = distanceMeters({ latitude: 25.033, longitude: 121.5654 }, { latitude: 24.1477, longitude: 120.6736 })
    expect(d).toBeGreaterThan(130_000)
    expect(d).toBeLessThan(135_000)
  })
})

// ---------------------------------------------------------------- page

const overview = (over: Partial<LocationOverview> = {}): LocationOverview => ({
  my_sharing: false,
  server_time: new Date().toISOString(),
  settings: {
    update_interval_seconds: 60, movement_threshold_meters: 50, stale_seconds: 300, poll_seconds: 45,
    tile_url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', tile_attribution: 'OpenStreetMap',
  },
  members: [
    { user_id: 'u1', display_name: 'Alice', is_me: true, sharing: false, location: null },
    {
      user_id: 'u2', display_name: 'Bob', is_me: false, sharing: true,
      location: { latitude: 24.1477, longitude: 120.6736, accuracy: 12.4, captured_at: '2026-11-27T02:00:00Z', received_at: '2026-11-27T02:00:05Z', stale: false },
    },
    {
      user_id: 'u3', display_name: 'Carol', is_me: false, sharing: true,
      location: { latitude: 25, longitude: 121, accuracy: 30, captured_at: '2026-11-27T01:00:00Z', received_at: '2026-11-27T01:00:01Z', stale: true },
    },
    { user_id: 'u4', display_name: 'Dan', is_me: false, sharing: false, location: null },
  ],
  ...over,
})

function mockApi(state: { data: LocationOverview }) {
  const calls: { method: string; path: string; body: unknown }[] = []
  document.cookie = 'fh_csrf=tok; path=/'
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit) => {
      const path = url.replace(/^\/api/, '')
      const body = init.body ? JSON.parse(String(init.body)) : null
      calls.push({ method: String(init.method), path, body })
      if (path.endsWith('/locations')) return new Response(JSON.stringify(state.data))
      if (path.endsWith('/location/sharing')) {
        state.data = { ...state.data, my_sharing: (body as { enabled: boolean }).enabled }
        return new Response(JSON.stringify(body))
      }
      if (path.endsWith('/location/me')) return new Response(JSON.stringify({ captured_at: '', received_at: '' }))
      if (path.endsWith('/modules')) return new Response(JSON.stringify([{ key: 'location', name: '家庭位置', enabled: true, summary: null }]))
      if (path === '/families/f1') return new Response(JSON.stringify({ id: 'f1', name: '陳家', my_role: 'member', member_count: 4, members: [] }))
      return new Response('{}', { status: 404 })
    }),
  )
  return calls
}

async function renderPage() {
  const { LocationPage } = await import('./LocationPage')
  const { LocationSharingProvider } = await import('./LocationSharingProvider')
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/families/f1/location']} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <TooltipProvider>
          <LocationSharingProvider>
            <Routes>
              <Route path="/families/:familyId/location" element={<LocationPage />} />
            </Routes>
          </LocationSharingProvider>
        </TooltipProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function setSecure(v: boolean) {
  Object.defineProperty(window, 'isSecureContext', { value: v, configurable: true })
}

function setGeo(geo: Partial<Geolocation> | undefined) {
  Object.defineProperty(navigator, 'geolocation', { value: geo, configurable: true })
}

afterEach(() => {
  vi.unstubAllGlobals()
  setGeo(undefined)
})

describe('LocationPage', () => {
  it('shows each member with sharing status, accuracy, capture and update time; stale is marked', async () => {
    mockApi({ data: overview() })
    setSecure(true)
    await renderPage()
    const rows = await screen.findAllByTestId('location-member')
    const byName = (n: string) => rows.find((r) => r.textContent?.includes(n))!
    expect(byName('Alice')).toHaveTextContent('未分享')
    expect(byName('Dan')).toHaveTextContent('未分享')
    const bob = within(byName('Bob'))
    expect(bob.getByText('分享中')).toBeInTheDocument()
    expect(bob.getByText('約 12 公尺')).toBeInTheDocument()
    expect(bob.getByText('24.14770, 120.67360')).toBeInTheDocument()
    expect(bob.getByText('定位時間')).toBeInTheDocument()
    expect(bob.getByText('更新時間')).toBeInTheDocument()
    expect(within(byName('Carol')).getByText('位置可能已過期')).toBeInTheDocument()
    expect(screen.getByTestId('location-map')).toHaveTextContent('Bob,Carol')
    expect(screen.getByText(/不是即時位置/)).toBeInTheDocument()
  })

  it('sharing is opt-in: enabling asks the browser first, then turns sharing on and uploads', async () => {
    const state = { data: overview() }
    const calls = mockApi(state)
    setSecure(true)
    const watch = vi.fn(() => 1)
    setGeo({
      getCurrentPosition: (ok: PositionCallback) => ok({ coords: { latitude: 25.1, longitude: 121.6, accuracy: 9 }, timestamp: Date.now() } as GeolocationPosition),
      watchPosition: watch,
      clearWatch: vi.fn(),
    })
    await renderPage()
    await userEvent.click(await screen.findByRole('button', { name: /開始分享我的位置/ }))
    await screen.findByRole('button', { name: /停止分享/ })
    const writes = calls.filter((c) => c.method === 'PUT')
    expect(writes[0]).toMatchObject({ path: '/families/f1/location/sharing', body: { enabled: true } })
    expect(writes[1].path).toBe('/families/f1/location/me')
    expect(writes[1].body).toMatchObject({ latitude: 25.1, longitude: 121.6, accuracy: 9 })
    expect(Object.keys(writes[1].body as object)).not.toContain('user_id')
    await waitFor(() => expect(watch).toHaveBeenCalled()) // background reporter started for the active family
  })

  it('permission denied keeps sharing off and explains why', async () => {
    const calls = mockApi({ data: overview() })
    setSecure(true)
    setGeo({
      getCurrentPosition: (_ok: PositionCallback, err?: PositionErrorCallback | null) =>
        err?.({ code: 1, message: 'denied' } as GeolocationPositionError),
      watchPosition: vi.fn(),
      clearWatch: vi.fn(),
    })
    await renderPage()
    await userEvent.click(await screen.findByRole('button', { name: /開始分享我的位置/ }))
    expect(await screen.findByText(/拒絕了定位權限/)).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PUT')).toBe(false)
  })

  it('explains that plain HTTP cannot use geolocation', async () => {
    mockApi({ data: overview() })
    setSecure(false)
    await renderPage()
    await userEvent.click(await screen.findByRole('button', { name: /開始分享我的位置/ }))
    expect(await screen.findByText(/需要 HTTPS/)).toBeInTheDocument()
  })

  it('stopping sharing turns it off on the server and stops the watcher', async () => {
    const state = { data: overview({ my_sharing: true }) }
    const calls = mockApi(state)
    setSecure(true)
    const clearWatch = vi.fn()
    setGeo({ getCurrentPosition: vi.fn(), watchPosition: vi.fn(() => 42), clearWatch })
    await renderPage()
    await userEvent.click(await screen.findByRole('button', { name: /停止分享/ }))
    await screen.findByRole('button', { name: /開始分享我的位置/ })
    expect(calls.find((c) => c.method === 'PUT')).toMatchObject({ body: { enabled: false } })
    await waitFor(() => expect(clearWatch).toHaveBeenCalledWith(42))
  })
})
