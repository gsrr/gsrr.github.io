/**
 * End-to-end smoke flow with two users (desktop admin/banker + mobile depositor).
 * Runs against an isolated test stack (see e2e/run-e2e.sh); never against production data.
 */
import { devices, expect, test, type Page } from '@playwright/test'
import http from 'node:http'
import { register } from './helpers'

const BASE_URL = process.env.BASE_URL ?? 'http://localhost:8081'

/** Raw WebSocket handshake to /api/ws (through nginx); returns the HTTP status (101 = accepted). */
function wsHandshake(base: string, origin: string): Promise<number> {
  return new Promise((resolve, reject) => {
    const u = new URL('/api/ws', base)
    const req = http.request({
      host: u.hostname, port: u.port, path: u.pathname,
      headers: { Connection: 'Upgrade', Upgrade: 'websocket', 'Sec-WebSocket-Version': '13', 'Sec-WebSocket-Key': 'dGhlIHNhbXBsZSBub25jZQ==', Origin: origin },
    })
    req.on('response', (res) => {
      res.resume()
      resolve(res.statusCode ?? 0)
    })
    req.on('upgrade', (_res, socket) => {
      socket.destroy()
      resolve(101)
    })
    req.on('error', reject)
    req.end()
  })
}

const ALICE = 'alice_e2e'
const BOB = 'bob_e2e'
const SHOTS = 'screenshots'

function taipeiDate(offsetDays = 0): string {
  const d = new Date(Date.now() + offsetDays * 86_400_000)
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit' }).format(d)
}

async function noHorizontalScroll(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  expect(overflow).toBeLessThanOrEqual(0)
}

/** Raw API call from inside the page (same cookies + CSRF), to probe server-side authorization. */
async function apiFromPage(page: Page, method: string, path: string, body?: unknown) {
  return page.evaluate(
    async ({ method, path, body }) => {
      const csrf = document.cookie.split('; ').find((c) => c.startsWith('fh_csrf='))?.slice(8) ?? ''
      const r = await fetch(`/api${path}`, {
        method,
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': decodeURIComponent(csrf) },
        body: body === undefined ? undefined : JSON.stringify(body),
      })
      return r.status
    },
    { method, path, body },
  )
}

test('page Referrer-Policy lets map tile servers see the origin', async ({ request }) => {
  // OpenStreetMap blocks tile requests without a Referer ("Access blocked" tiles), and
  // 'same-origin' / 'no-referrer' send none cross-origin. Only the origin is sent, never the path.
  const res = await request.get(`${BASE_URL}/`)
  expect(res.headers()['referrer-policy']).toBe('strict-origin-when-cross-origin')
})

test('two-user family, notes and bank flow', async ({ browser, request }) => {
  // ---------------------------------------------------------------- unauthenticated
  expect((await request.get('/api/families')).status()).toBe(401)
  expect((await request.get('/api/health')).status()).toBe(200)

  const aliceCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } })
  // Bob: phone with touch, and he will allow location access for the sharing test
  const bobCtx = await browser.newContext({
    ...devices['iPhone 13'],
    permissions: ['geolocation'],
    geolocation: { latitude: 24.1477, longitude: 120.6736, accuracy: 15 },
  })
  // never fetch real map tiles from the test run
  for (const ctx of [aliceCtx, bobCtx]) await ctx.route(/tile.openstreetmap.org/, (r) => r.abort())
  const alice = await aliceCtx.newPage()
  const bob = await bobCtx.newPage()

  // ---------------------------------------------------------------- register, create, invite, join
  // registration: canvas game (mouse on desktop) + email code from the isolated outbox
  await register(alice, ALICE, 'Alice', 'mouse')
  await alice.screenshot({ animations: 'disabled', path: `${SHOTS}/01-families-empty-desktop.png` })
  await alice.getByRole('button', { name: '建立家庭' }).first().click()
  await alice.getByRole('dialog').getByLabel('家庭名稱').fill('E2E 陳家')
  await alice.getByRole('dialog').getByRole('button', { name: '建立' }).click()
  await expect(alice).toHaveURL(/\/families\/[0-9a-f-]+$/)
  const familyUrl = alice.url()
  const familyId = familyUrl.split('/').pop()!

  await alice.getByRole('button', { name: '家庭設定' }).click()
  await alice.getByRole('button', { name: '建立邀請碼' }).click()
  const token = await alice.getByLabel('邀請碼', { exact: true }).inputValue()
  expect(token.length).toBeGreaterThan(20)
  await alice.screenshot({ animations: 'disabled', path: `${SHOTS}/02-family-settings-desktop.png` })
  await alice.keyboard.press('Escape')

  await register(bob, BOB, 'Bob', 'touch') // the game is played with touch taps
  await bob.getByRole('button', { name: '加入家庭' }).first().click()
  await bob.getByRole('dialog').getByLabel('邀請碼', { exact: true }).fill(token)
  await bob.getByRole('dialog').getByRole('button', { name: '加入' }).click()
  await expect(bob).toHaveURL(new RegExp(`/families/${familyId}$`))
  await expect(bob.getByText('2 位成員')).toBeVisible()
  await bob.screenshot({ animations: 'disabled', path: `${SHOTS}/03-family-home-mobile.png` })
  await noHorizontalScroll(bob)

  // invitation is single-use
  expect(await apiFromPage(bob, 'POST', '/families/join', { token })).toBe(422)

  // ---------------------------------------------------------------- notes
  await alice.reload()
  await alice.getByRole('link', { name: /家庭便利貼/ }).click()
  await expect(alice.getByText('還沒有便利貼')).toBeVisible()
  await alice.getByRole('button', { name: '新增便利貼' }).click()
  const dlg = alice.getByRole('dialog')
  await expect(dlg.locator('input, textarea, select')).toHaveCount(2) // only title + content
  await dlg.getByLabel('標題').fill('繳學費')
  await dlg.getByLabel('內容').fill('記得帶收據')
  await dlg.getByRole('button', { name: '儲存' }).click()
  const card = alice.getByTestId('note-card').filter({ hasText: '繳學費' })
  await expect(card).toBeVisible()
  await expect(card).toHaveCSS('background-color', 'rgb(255, 255, 255)') // undated -> white

  // inline category
  await card.getByRole('button', { name: '分類：一般' }).click()
  await alice.getByRole('option', { name: '教育' }).click()
  await expect(card.getByRole('button', { name: '分類：教育' })).toBeVisible()

  // inline date: 2 days from now -> yellow
  await card.getByRole('button', { name: /^日期：/ }).click()
  await alice.getByLabel('日期', { exact: true }).fill(taipeiDate(2))
  await expect(card).toHaveCSS('background-color', 'rgb(255, 228, 119)') // #FFE477

  // share + recurrence
  await card.getByRole('button', { name: /私人，點擊與家人共享/ }).click()
  await expect(card.getByRole('button', { name: /已與家人共享/ })).toBeVisible()
  await card.getByRole('button', { name: /開啟週期提醒/ }).click()
  await expect(card.getByRole('button', { name: /週期：每月，點擊變更/ })).toBeVisible()
  await card.getByRole('button', { name: /週期：每月，點擊變更/ }).click()
  await alice.getByRole('option', { name: '每週' }).click()
  await expect(card.getByRole('button', { name: /週期：每週，點擊變更/ })).toBeVisible()

  // weighted text limits: 21 CJK characters = 42 units > 40; nothing is truncated, saving is blocked
  await alice.getByRole('button', { name: '新增便利貼' }).click()
  const limitDlg = alice.getByRole('dialog')
  await limitDlg.getByLabel('標題').fill('一二三四五六七八九十一二三四五六七八九十一')
  await expect(limitDlg.getByTestId('counter-標題')).toContainText('42/40')
  await expect(limitDlg.getByText('標題超過上限（42/40）')).toBeVisible()
  await limitDlg.getByRole('button', { name: '儲存' }).click()
  await expect(limitDlg).toBeVisible()
  await expect(limitDlg.getByLabel('標題')).toHaveValue('一二三四五六七八九十一二三四五六七八九十一')
  await alice.screenshot({ animations: 'disabled', path: `${SHOTS}/04a-note-limit-desktop.png` })
  await alice.keyboard.press('Escape')
  // the server enforces it too
  expect(await apiFromPage(alice, 'POST', `/families/${familyId}/notes`, { title: '中'.repeat(21) })).toBe(422)

  // a private note that Bob must not see
  await alice.getByRole('button', { name: '新增便利貼' }).click()
  await alice.getByRole('dialog').getByLabel('標題').fill('私人筆記')
  await alice.getByRole('dialog').getByRole('button', { name: '儲存' }).click()
  await expect(alice.getByTestId('note-card')).toHaveCount(2)

  // search + filter
  await alice.getByRole('button', { name: '搜尋' }).click()
  await alice.getByLabel('搜尋標題或內容').fill('收據')
  await expect(alice.getByTestId('note-card')).toHaveCount(1)
  await alice.getByRole('button', { name: '關閉搜尋' }).click()
  await alice.getByRole('button', { name: '篩選' }).click()
  await alice.getByText('私人', { exact: true }).click()
  await expect(alice.getByTestId('note-card')).toHaveCount(1)
  await expect(alice.getByTestId('note-card')).toContainText('私人筆記')
  await alice.getByRole('button', { name: '清除篩選' }).click()
  await alice.keyboard.press('Escape')
  await expect(alice.getByTestId('note-card')).toHaveCount(2)
  await alice.screenshot({ animations: 'disabled', path: `${SHOTS}/04-notes-desktop.png` })

  // Bob sees only the shared note, read-only
  await bob.goto(`/families/${familyId}/notes`)
  const bobCard = bob.getByTestId('note-card')
  await expect(bobCard).toHaveCount(1)
  await expect(bobCard).toContainText('繳學費')
  await expect(bobCard.getByRole('button', { name: /家人共享（建立者：Alice）/ })).toBeDisabled()
  await expect(bobCard.getByRole('button', { name: /分類：教育/ })).toBeDisabled()
  await bobCard.getByRole('button', { name: /查看：繳學費/ }).click()
  await expect(bob.getByRole('dialog').getByText('由 Alice 分享，僅供檢視')).toBeVisible()
  await expect(bob.getByRole('dialog').getByRole('button', { name: '儲存' })).toHaveCount(0)
  await bob.screenshot({ animations: 'disabled', path: `${SHOTS}/05-notes-readonly-mobile.png` })
  await bob.keyboard.press('Escape')
  await noHorizontalScroll(bob)

  // ---------------------------------------------------------------- bank
  await alice.goto(familyUrl)
  await alice.getByRole('link', { name: /家庭銀行/ }).click()
  await alice.getByRole('button', { name: '開設家庭銀行' }).click()
  const bankDlg = alice.getByRole('dialog')
  await expect(bankDlg.getByRole('button', { name: '開設' })).toBeDisabled() // explicit confirmation required
  await bankDlg.getByRole('checkbox').check()
  await bankDlg.getByRole('button', { name: '開設' }).click()
  await expect(alice.getByText('還沒有帳戶')).toBeVisible()

  await alice.getByRole('button', { name: '新增帳戶' }).first().click()
  const accDlg = alice.getByRole('dialog')
  await accDlg.getByLabel('存款人').selectOption({ label: 'Bob' })
  await expect(accDlg.getByLabel('年利率（%）')).toHaveValue('5')
  await expect(accDlg.locator('input[type=date]')).toHaveCount(0) // v0.6: opening date is recorded by the system
  await accDlg.getByRole('button', { name: '建立' }).click()
  await expect(alice).toHaveURL(/\/bank\/accounts\/[0-9a-f-]+$/)
  const accountPath = new URL(alice.url()).pathname

  const accountId = accountPath.split('/').pop()!

  // ---- v0.6: deposits/withdrawals are requests; both sides get live updates over WebSocket (via nginx)
  async function bobRequest(kind: '存款' | '提款', amount: string) {
    await bob.getByRole('button', { name: kind, exact: true }).click()
    const d = bob.getByRole('dialog')
    await d.getByLabel('金額（NT$）').fill(amount)
    await d.getByRole('button', { name: '送出申請' }).click()
    await expect(d).toBeHidden()
  }
  await bob.goto(`/families/${familyId}/bank`)
  await expect(bob).toHaveURL(new RegExp(`${accountPath}$`)) // a single account opens directly
  await expect(bob.getByTestId('account-balance')).toHaveText('NT$ 0.00')
  await bobRequest('存款', '1000')
  await expect(bob.getByTestId('request-status').first()).toHaveText('等待銀行管理者確認')
  await expect(bob.getByTestId('account-balance')).toHaveText('NT$ 0.00') // pending: not booked
  // Alice is still on the account page: the request and the bell update live, without reloading
  await expect(alice.getByTestId('unread-badge')).toHaveText('1')
  await expect(alice.getByTestId('request-row')).toHaveCount(1)
  await alice.getByRole('button', { name: '確認已收到款項' }).click()
  await expect(alice.getByTestId('account-balance')).toHaveText('NT$ 1,000.00')
  await expect(bob.getByTestId('account-balance')).toHaveText('NT$ 1,000.00') // live on Bob's phone
  await expect(bob.getByTestId('unread-badge')).toHaveText('1')

  // withdrawal: reserved on request, deducted only after Bob confirms receipt
  await bobRequest('提款', '250.50')
  await expect(bob.getByTestId('available-balance')).toContainText('NT$ 749.50')
  await alice.getByRole('button', { name: '確認已交付款項' }).click()
  await expect(alice.getByTestId('request-status').first()).toHaveText('等待存款人確認收到')
  await expect(alice.getByTestId('account-balance')).toHaveText('NT$ 1,000.00') // not deducted yet
  await bob.getByRole('button', { name: '確認收到款項' }).click()
  await expect(bob.getByTestId('account-balance')).toHaveText('NT$ 749.50')
  await expect(alice.getByTestId('account-balance')).toHaveText('NT$ 749.50')
  await bob.screenshot({ animations: 'disabled', path: `${SHOTS}/07a-requests-depositor-mobile.png`, fullPage: true })

  // over-commitment is blocked in the UI; direct ledger writes are refused by the server
  await bob.getByRole('button', { name: '提款', exact: true }).click()
  await bob.getByRole('dialog').getByLabel('金額（NT$）').fill('10000')
  await expect(bob.getByRole('dialog').getByText('超過可用餘額')).toBeVisible()
  await bob.keyboard.press('Escape')
  const direct = { type: 'deposit', amount: '1.00', idempotency_key: 'direct-attempt-0001' }
  expect(await apiFromPage(alice, 'POST', `/families/${familyId}/bank/accounts/${accountId}/transactions`, direct)).toBe(409)
  expect(await apiFromPage(bob, 'POST', `/families/${familyId}/bank/accounts/${accountId}/transactions`, direct)).toBe(403)
  expect(await apiFromPage(bob, 'POST', `/families/${familyId}/bank/accounts/${accountId}/rates`, { annual_rate: '99' })).toBe(403)

  // manual interest (automatic monthly settlement is not activated in this stack)
  await alice.getByRole('button', { name: '新增利息' }).click()
  const intDlg = alice.getByRole('dialog')
  await expect(intDlg.getByText('存款', { exact: true })).toHaveCount(0) // bound account: no direct deposit
  await intDlg.getByLabel('金額（NT$）').fill('3.10')
  await intDlg.getByRole('button', { name: '記帳' }).click()
  await expect(intDlg).toBeHidden()
  await expect(alice.getByTestId('account-balance')).toHaveText('NT$ 752.60')
  await expect(alice.getByText('NT$ 3.10')).toBeVisible() // cumulative interest

  // reverse the interest entry (newest)
  await alice.getByRole('button', { name: '沖正此交易' }).first().click()
  await alice.getByRole('dialog').getByLabel('原因').fill('利息算錯')
  await alice.getByRole('dialog').getByRole('button', { name: '沖正' }).click()
  await expect(alice.getByTestId('account-balance')).toHaveText('NT$ 749.50')
  await expect(alice.getByText('已沖正')).toBeVisible()
  await alice.screenshot({ animations: 'disabled', path: `${SHOTS}/06-account-banker-desktop.png`, fullPage: true })

  // offline recovery: Bob leaves the app, Alice rejects his new request, Bob comes back
  await bobRequest('存款', '1')
  await bob.goto('about:blank') // app closed: WebSocket gone
  const pendingRow = alice.getByTestId('request-row').filter({ hasText: 'NT$ 1.00' })
  await pendingRow.getByRole('button', { name: '拒絕' }).click()
  await alice.getByRole('dialog').getByLabel('原因').fill('金額錯誤')
  await alice.getByRole('dialog').getByRole('button', { name: '拒絕申請' }).click()
  await bob.goto(accountPath)
  await expect(bob.getByTestId('unread-badge')).toHaveText('3') // deposit done, delivered, rejected
  await bob.getByTestId('notification-bell').click()
  const first = bob.getByTestId('notification-item').first()
  await expect(first).toContainText('存款申請遭拒絕')
  await expect(first).toContainText('金額錯誤')
  await bob.screenshot({ animations: 'disabled', path: `${SHOTS}/07b-notifications-mobile.png` })
  await bob.getByRole('button', { name: /全部標為已讀/ }).click()
  await expect(bob.getByTestId('unread-badge')).toHaveCount(0)
  await bob.keyboard.press('Escape')
  // reading notifications does not change any transaction; the read-only parts stay read-only
  await expect(bob.getByTestId('account-balance')).toHaveText('NT$ 749.50')
  await expect(bob.getByRole('button', { name: '沖正此交易' })).toHaveCount(0)
  await expect(bob.getByRole('button', { name: '調整年利率' })).toHaveCount(0)
  await bob.screenshot({ animations: 'disabled', path: `${SHOTS}/07-account-depositor-mobile.png`, fullPage: true })
  await noHorizontalScroll(bob)
  // the WebSocket refuses a foreign Origin (checked from the test runner, not the browser)
  expect(await wsHandshake(BASE_URL, 'https://evil.example')).toBe(403)

  // ---------------------------------------------------------------- family location
  await bob.goto(`/families/${familyId}`)
  await expect(bob.getByRole('link', { name: /家庭位置/ })).toContainText('尚無成員分享位置')
  await bob.getByRole('link', { name: /家庭位置/ }).click()
  await expect(bob.getByText('我沒有分享位置')).toBeVisible() // off by default
  await bob.getByRole('button', { name: /開始分享我的位置/ }).click()
  await expect(bob.getByRole('button', { name: /停止分享/ })).toBeVisible()
  await expect(bob.getByTestId('location-member').filter({ hasText: 'Bob' })).toContainText('約 15 公尺')
  await bob.screenshot({ animations: 'disabled', path: `${SHOTS}/09-location-mobile.png`, fullPage: true })
  await noHorizontalScroll(bob)

  await alice.goto(`/families/${familyId}/location`)
  const bobRow = alice.getByTestId('location-member').filter({ hasText: 'Bob' })
  await expect(bobRow).toContainText('分享中')
  await expect(bobRow).toContainText('24.14770, 120.67360')
  await expect(bobRow).toContainText('定位時間')
  await expect(alice.getByTestId('location-member').filter({ hasText: 'Alice' })).toContainText('未分享')
  await expect(alice.getByTestId('location-map')).toBeVisible()
  await expect(alice.locator('.leaflet-control-attribution')).toContainText('OpenStreetMap')
  await alice.screenshot({ animations: 'disabled', path: `${SHOTS}/10-location-desktop.png` })
  // Alice cannot report a position for Bob or switch his sharing
  expect(await apiFromPage(alice, 'PUT', `/families/${familyId}/location/me`, {
    latitude: 1, longitude: 1, accuracy: 1, captured_at: new Date().toISOString(), user_id: 'x',
  })).toBe(422)
  expect(await apiFromPage(alice, 'PUT', `/families/${familyId}/location/me`, {
    latitude: 1, longitude: 1, accuracy: 1, captured_at: new Date().toISOString(),
  })).toBe(403) // Alice herself is not sharing

  // Bob stops: his position disappears for everyone immediately
  await bob.getByRole('button', { name: /停止分享/ }).click()
  await expect(bob.getByRole('button', { name: /開始分享我的位置/ })).toBeVisible()
  await alice.reload()
  await expect(alice.getByTestId('location-member').filter({ hasText: 'Bob' })).toContainText('未分享')
  await expect(alice.getByText('24.14770, 120.67360')).toHaveCount(0)

  // ---------------------------------------------------------------- switching families + isolation
  await alice.goto('/')
  await alice.getByRole('button', { name: '建立家庭' }).first().click()
  await alice.getByRole('dialog').getByLabel('家庭名稱').fill('第二個家')
  await alice.getByRole('dialog').getByRole('button', { name: '建立' }).click()
  await alice.getByRole('link', { name: /家庭便利貼/ }).click()
  await expect(alice.getByText('還沒有便利貼')).toBeVisible() // notes of family 1 do not leak
  await alice.goto('/')
  await expect(alice.getByRole('article')).toHaveCount(2)
  await alice.screenshot({ animations: 'disabled', path: `${SHOTS}/08-families-desktop.png` })
  await alice.getByRole('link', { name: 'E2E 陳家' }).click()
  await expect(alice).toHaveURL(familyUrl)
  await alice.goBack() // browser back works
  await expect(alice.getByRole('heading', { name: '我的家庭' })).toBeVisible()

  // Bob cannot reach Alice's second family
  const secondId = await alice.evaluate(async () => {
    const r = await fetch('/api/families')
    const fams = (await r.json()) as { id: string; name: string }[]
    return fams.find((f) => f.name === '第二個家')!.id
  })
  expect(await apiFromPage(bob, 'GET', `/families/${secondId}`)).toBe(404)

  // ---------------------------------------------------------------- delete note
  await alice.goto(`/families/${familyId}/notes`)
  await alice.getByRole('button', { name: '編輯：私人筆記' }).click()
  await alice.getByRole('button', { name: '刪除便利貼' }).click()
  await alice.getByRole('dialog', { name: '刪除便利貼' }).getByRole('button', { name: '刪除' }).click()
  await expect(alice.getByTestId('note-card')).toHaveCount(1)

  // ---------------------------------------------------------------- logout
  await alice.getByRole('button', { name: '返回' }).click()
  await alice.goto('/')
  await alice.getByRole('button', { name: '帳號選單' }).click()
  await alice.getByRole('menuitem', { name: '登出' }).click()
  await expect(alice).toHaveURL(/\/login$/)
  await alice.goto(`/families/${familyId}`)
  await expect(alice).toHaveURL(/\/login$/)

  await aliceCtx.close()
  await bobCtx.close()
})
