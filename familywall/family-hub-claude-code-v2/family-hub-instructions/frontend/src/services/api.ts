/** Same-origin JSON client: session cookie + double-submit CSRF header. */
import { BASE_PATH } from '@/utils/basePath'

export class ApiError extends Error {
  status: number
  code: string
  /** full error body (e.g. attempts_left, resend_after) */
  data: Record<string, unknown>
  constructor(status: number, code: string, message: string, data: Record<string, unknown> = {}) {
    super(message)
    this.status = status
    this.code = code
    this.data = data
  }
}

const CSRF_COOKIE = 'fh_csrf'
let csrfPromise: Promise<string> | null = null

function readCookie(name: string): string | null {
  const m = document.cookie.split('; ').find((c) => c.startsWith(`${name}=`))
  return m ? decodeURIComponent(m.slice(name.length + 1)) : null
}

async function csrfToken(): Promise<string> {
  const existing = readCookie(CSRF_COOKIE)
  if (existing) return existing
  if (!csrfPromise) {
    csrfPromise = fetch(`${BASE_PATH}/api/auth/csrf`, { credentials: 'same-origin' })
      .then((r) => r.json())
      .then((d: { csrf_token: string }) => d.csrf_token)
      .finally(() => {
        csrfPromise = null
      })
  }
  return csrfPromise
}

const FALLBACK: Record<number, string> = {
  400: '請求格式錯誤',
  401: '請先登入',
  403: '沒有權限執行此操作',
  404: '找不到資料',
  409: '資料衝突，請重新整理後再試',
  422: '輸入資料格式不正確',
  429: '嘗試次數過多，請稍後再試',
}

export type Query = Record<string, string | number | boolean | null | undefined>

export async function request<T>(
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  path: string,
  body?: unknown,
  query?: Query,
): Promise<T> {
  const url = new URL(`${BASE_PATH}/api${path}`, window.location.origin)
  if (query) {
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, String(v))
    }
  }
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET') headers['X-CSRF-Token'] = await csrfToken()

  let res: Response
  try {
    res = await fetch(url.pathname + url.search, {
      method,
      headers,
      credentials: 'same-origin',
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'network_error', '無法連線到伺服器，請檢查網路')
  }
  if (res.status === 204) return undefined as T
  let data: unknown = null
  const text = await res.text()
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = null
    }
  }
  if (!res.ok) {
    const d = (data ?? {}) as { detail?: unknown; code?: string }
    const msg = typeof d.detail === 'string' ? d.detail : FALLBACK[res.status] ?? `伺服器錯誤（${res.status}）`
    throw new ApiError(res.status, d.code ?? "error", msg, (data ?? {}) as Record<string, unknown>)
  }
  return data as T
}

export const api = {
  get: <T>(path: string, query?: Query) => request<T>('GET', path, undefined, query),
  post: <T>(path: string, body?: unknown) => request<T>('POST', path, body ?? {}),
  put: <T>(path: string, body: unknown) => request<T>('PUT', path, body),
  patch: <T>(path: string, body: unknown) => request<T>('PATCH', path, body),
  delete: <T = void>(path: string) => request<T>('DELETE', path),
}

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.message
  if (e instanceof Error) return e.message
  return '發生未知錯誤'
}
