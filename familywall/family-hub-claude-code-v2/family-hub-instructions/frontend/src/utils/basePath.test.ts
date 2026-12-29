import { afterEach, describe, expect, it, vi } from 'vitest'

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.resetModules()
})

async function load(baseUrl: string) {
  vi.resetModules()
  vi.stubEnv('BASE_URL', baseUrl)
  const { api } = await import('@/services/api')
  const { realtimeUrl } = await import('@/features/notifications/RealtimeProvider')
  return { api, realtimeUrl }
}

describe.each([
  ['/', ''],
  ['/familywall/', '/familywall'],
])('served under %s', (baseUrl, prefix) => {
  it('prefixes API, CSRF and WebSocket URLs', async () => {
    document.cookie = 'fh_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/'
    const f = vi.fn(async (_url: string) => new Response(JSON.stringify({ csrf_token: 't' })))
    vi.stubGlobal('fetch', f)
    const { api, realtimeUrl } = await load(baseUrl)
    await api.post('/families', { name: 'x' })
    expect(f.mock.calls.map((c) => c[0])).toEqual([`${prefix}/api/auth/csrf`, `${prefix}/api/families`])
    expect(realtimeUrl({ protocol: 'https:', host: 'example.com' })).toBe(`wss://example.com${prefix}/api/ws`)
  })
})
