import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError } from './api'

function mockFetch(impl: (url: string, init: RequestInit) => Promise<Response>) {
  const fn = vi.fn(impl)
  vi.stubGlobal('fetch', fn)
  return fn
}

afterEach(() => {
  vi.unstubAllGlobals()
  document.cookie = 'fh_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/'
})

describe('api client', () => {
  it('sends the CSRF cookie value as a header on writes', async () => {
    document.cookie = 'fh_csrf=tok123; path=/'
    const f = mockFetch(async () => new Response(JSON.stringify({ ok: true }), { status: 201 }))
    await api.post('/families', { name: 'x' })
    const [url, init] = f.mock.calls[0]
    expect(url).toBe('/api/families')
    expect((init.headers as Record<string, string>)['X-CSRF-Token']).toBe('tok123')
    expect(init.credentials).toBe('same-origin')
  })

  it('fetches a CSRF token first when the cookie is missing', async () => {
    const f = mockFetch(async (url) =>
      url === '/api/auth/csrf'
        ? new Response(JSON.stringify({ csrf_token: 'fresh' }), { status: 200 })
        : new Response(null, { status: 204 }),
    )
    await api.delete('/families/1/notes/2')
    expect(f.mock.calls[0][0]).toBe('/api/auth/csrf')
    expect((f.mock.calls[1][1].headers as Record<string, string>)['X-CSRF-Token']).toBe('fresh')
  })

  it('maps server errors to ApiError with the server message', async () => {
    mockFetch(async () => new Response(JSON.stringify({ detail: '餘額不足', code: 'insufficient_balance' }), { status: 409 }))
    const err = await api.get<never>('/x').catch((e: ApiError) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect([err.status, err.code, err.message]).toEqual([409, 'insufficient_balance', '餘額不足'])
  })

  it('uses a fallback message for non-JSON errors', async () => {
    mockFetch(async () => new Response('<html>bad gateway</html>', { status: 502 }))
    const err = await api.get<never>('/x').catch((e: ApiError) => e)
    expect(err.message).toBe('伺服器錯誤（502）')
  })

  it('reports network failures', async () => {
    mockFetch(async () => {
      throw new TypeError('Failed to fetch')
    })
    const err = await api.get<never>('/x').catch((e: ApiError) => e)
    expect(err.code).toBe('network_error')
  })

  it('omits empty query params', async () => {
    const f = mockFetch(async () => new Response('[]', { status: 200 }))
    await api.get('/families/1/notes', { q: '', share: 'shared', category: undefined })
    expect(f.mock.calls[0][0]).toBe('/api/families/1/notes?share=shared')
  })
})
