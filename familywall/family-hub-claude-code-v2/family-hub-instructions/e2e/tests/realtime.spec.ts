/**
 * Real-browser WebSocket behaviour through nginx (runs after smoke.spec.ts, reuses its users):
 * one shared connection, automatic reconnection after the connection is cut, and recovery of a
 * notification created while disconnected.
 */
import { expect, test, type WebSocketRoute } from '@playwright/test'
import { PASSWORD } from './helpers'

test('websocket reconnects and recovers missed notifications', async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } })
  const page = await ctx.newPage()
  const sockets: WebSocketRoute[] = []
  let networkDown = false
  let refused = 0
  // pass-through proxy so the test can cut the connection and keep it down like a network outage
  await page.routeWebSocket(/\/api\/ws$/, (ws) => {
    if (networkDown) {
      refused += 1
      void ws.close({ code: 4000, reason: 'network down' })
      return
    }
    ws.connectToServer()
    sockets.push(ws)
  })

  await page.goto('/login')
  await page.getByLabel('帳號').fill('alice_e2e')
  await page.getByLabel('密碼').fill(PASSWORD)
  await page.getByRole('button', { name: '登入' }).click()
  await expect(page.getByRole('heading', { name: '我的家庭' })).toBeVisible()
  await expect.poll(() => sockets.length).toBe(1)
  await page.getByRole('link', { name: 'E2E 陳家' }).click()
  await page.getByRole('link', { name: /家庭銀行/ }).click()
  await expect.poll(() => sockets.length).toBe(1) // navigation keeps the one shared connection
  await page.getByTestId('notification-bell').click()
  await page.getByRole('button', { name: /全部標為已讀/ }).click()
  await expect(page.getByTestId('unread-badge')).toHaveCount(0)
  await page.keyboard.press('Escape')

  // cut the connection; while it is down, Bob (other browser) submits a request
  networkDown = true
  await sockets[0].close({ code: 4000, reason: 'simulated network drop' })
  const bob = await browser.newContext()
  const bp = await bob.newPage()
  await bp.goto('/login')
  await bp.getByLabel('帳號').fill('bob_e2e')
  await bp.getByLabel('密碼').fill(PASSWORD)
  await bp.getByRole('button', { name: '登入' }).click()
  await expect(bp.getByRole('heading', { name: '我的家庭' })).toBeVisible()
  const status = await bp.evaluate(async () => {
    const csrf = decodeURIComponent(document.cookie.split('; ').find((c) => c.startsWith('fh_csrf='))?.slice(8) ?? '')
    const fams = (await (await fetch('/api/families')).json()) as { id: string; name: string }[]
    const fid = fams.find((f) => f.name === 'E2E 陳家')!.id
    const accs = (await (await fetch(`/api/families/${fid}/bank/accounts`)).json()) as { id: string }[]
    const r = await fetch(`/api/families/${fid}/bank/accounts/${accs[0].id}/requests`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify({ kind: 'deposit', amount: '5.00', idempotency_key: `reconnect-${Date.now()}` }),
    })
    return r.status
  })
  expect(status).toBe(201)
  await expect.poll(() => refused, { timeout: 15_000 }).toBeGreaterThanOrEqual(1) // the app keeps retrying (backoff)
  await expect(page.getByTestId('unread-badge')).toHaveCount(0) // nothing arrives while offline
  networkDown = false

  // the app reconnects by itself and re-syncs: the missed notification and the pending request appear
  await expect.poll(() => sockets.length, { timeout: 40_000 }).toBeGreaterThanOrEqual(2)
  await expect(page.getByTestId('unread-badge')).toHaveText('1', { timeout: 15_000 })
  await expect(page.getByTestId('request-row').filter({ hasText: 'NT$ 5.00' })).toBeVisible()

  // logout closes the connection (no reconnect afterwards)
  const reloadedFrom = sockets.length
  await page.goto('/') // full page load = a new connection
  await expect.poll(() => sockets.length).toBe(reloadedFrom + 1)
  const before = sockets.length
  await page.getByRole('button', { name: '帳號選單' }).click()
  await page.getByRole('menuitem', { name: '登出' }).click()
  await expect(page).toHaveURL(/\/login$/)
  await page.waitForTimeout(3000)
  expect(sockets.length).toBe(before)

  // the extra request stays pending: it is not part of the ledger, so the persistence check is unaffected
  await ctx.close()
  await bob.close()
})
