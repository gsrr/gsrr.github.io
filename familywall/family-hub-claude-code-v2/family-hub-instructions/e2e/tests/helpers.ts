/**
 * E2E helpers for the registration flow (Canvas game + email verification).
 *
 * Games are played the way a person would: static games through the target positions (mouse click,
 * touch tap or keyboard), moving games by looking at the rendered canvas pixels and tapping what is
 * drawn. (This also demonstrates the documented limitation: canvas games raise the cost of automated
 * sign-ups but do not make them impossible.)
 * Verification codes are read from the isolated E2E stack's file outbox (EMAIL_BACKEND=file).
 */
import { expect, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'

export type InputMode = 'mouse' | 'touch' | 'keyboard'
export const PASSWORD = 'e2e-password-123'
const OUTBOX = path.join(process.cwd(), 'outbox') // tests run with /e2e as working directory

async function progress(page: Page): Promise<[number, number]> {
  const t = (await page.getByTestId('game-progress').textContent()) ?? ''
  const m = t.match(/(\d+)\s*\/\s*(\d+)/)
  return m ? [Number(m[1]), Number(m[2])] : [0, 1]
}

// Human pace: the server rejects timelines that are faster than a person (see canvas_games.py).
const HUMAN_GAP_MS = 350

async function act(page: Page, mode: InputMode, name: string | RegExp) {
  const btn = page.getByRole('group').getByRole('button', { name, exact: typeof name === 'string' }).first()
  if (mode === 'keyboard') {
    await btn.focus()
    await page.keyboard.press('Enter')
  } else {
    const box = (await btn.boundingBox())!
    const x = box.x + box.width / 2
    const y = box.y + box.height / 2
    if (mode === 'touch') await page.touchscreen.tap(x, y)
    else await page.mouse.click(x, y)
  }
  await page.waitForTimeout(HUMAN_GAP_MS)
}

async function tapAt(page: Page, mode: InputMode, x: number, y: number, pace = true) {
  if (mode === 'touch') await page.touchscreen.tap(x, y)
  else await page.mouse.click(x, y)
  if (pace) await page.waitForTimeout(HUMAN_GAP_MS)
}

/** Centres (page coordinates) of blobs of one colour on the game canvas. */
async function findBlobs(page: Page, rgb: [number, number, number], tol = 14) {
  return page.evaluate(
    ({ rgb, tol }) => {
      const c = document.querySelector('[data-testid=game-canvas]') as HTMLCanvasElement
      const ctx = c.getContext('2d')!
      const { width: w, height: h } = c
      const d = ctx.getImageData(0, 0, w, h).data
      // connected components on a 2-px sampling grid (4-neighbourhood, flood fill)
      const S = 2
      const gw = Math.ceil(w / S)
      const gh = Math.ceil(h / S)
      const mask = new Uint8Array(gw * gh)
      for (let gy = 0; gy < gh; gy++) {
        for (let gx = 0; gx < gw; gx++) {
          const i = (gy * S * w + gx * S) * 4
          mask[gy * gw + gx] =
            Math.abs(d[i] - rgb[0]) <= tol && Math.abs(d[i + 1] - rgb[1]) <= tol && Math.abs(d[i + 2] - rgb[2]) <= tol ? 1 : 0
        }
      }
      const clusters: { sx: number; sy: number; n: number }[] = []
      for (let start = 0; start < mask.length; start++) {
        if (mask[start] !== 1) continue
        const k = { sx: 0, sy: 0, n: 0 }
        const stack = [start]
        mask[start] = 2
        while (stack.length) {
          const p = stack.pop()!
          const gx = p % gw
          const gy = (p - gx) / gw
          k.sx += gx * S
          k.sy += gy * S
          k.n += 1
          for (const q of [p - 1, p + 1, p - gw, p + gw]) {
            if (q < 0 || q >= mask.length || mask[q] !== 1) continue
            if ((q === p - 1 && gx === 0) || (q === p + 1 && gx === gw - 1)) continue
            mask[q] = 2
            stack.push(q)
          }
        }
        clusters.push(k)
      }
      const r = c.getBoundingClientRect()
      return clusters
        .filter((k) => k.n >= 4)
        .map((k) => ({ x: r.left + ((k.sx / k.n) * r.width) / w, y: r.top + ((k.sy / k.n) * r.height) / h, scale: r.width / 320 }))
    },
    { rgb, tol },
  )
}

async function playMoving(page: Page, game: string, mode: InputMode) {
  const colour: Record<string, [number, number, number]> = {
    moving_ball: [79, 70, 229],
    whack_a_mole: [161, 98, 7],
    bubble_pop: [255, 255, 255], // the highlight dot of each bubble
  }
  const deadline = Date.now() + 45_000
  let [done, required] = await progress(page)
  while (done < required && Date.now() < deadline) {
    const blobs = await findBlobs(page, colour[game])
    if (!blobs.length) {
      await page.waitForTimeout(80)
    } else {
      // bubbles: take one from the middle (not about to leave at the top, not half-hidden at the bottom)
      const b = game === 'bubble_pop' ? blobs.sort((p, q) => p.y - q.y)[Math.floor(blobs.length / 2)] : blobs[0]
      const off = game === 'bubble_pop' ? 9 * b.scale : 0 // highlight sits up-left of the centre
      await tapAt(page, mode, b.x + off, b.y + off) // human pace: faster runs are rejected as automated
    }
    if (!(await page.getByTestId('game-progress').isVisible())) return // game finished, next step shown
    ;[done, required] = await progress(page)
  }
}

export async function playGame(page: Page, mode: InputMode): Promise<string> {
  const area = page.getByTestId('canvas-game')
  await expect(area).toBeVisible()
  const game = (await area.getAttribute('data-game'))!
  await area.getByRole('button', { name: /開始|再玩一次/ }).click()
  await page.waitForTimeout(600)
  await area.screenshot({ animations: 'disabled', path: `screenshots/game-${game}-${mode}.png` })
  if (game === 'number_sequence') {
    for (let n = 1; n <= 9; n++) await act(page, mode, `數字 ${n}`)
  } else if (game === 'odd_one_out') {
    for (let round = 0; round < 5; round++) {
      const names = await page.getByRole('group').getByRole('button').evaluateAll((els) => els.map((e) => e.getAttribute('aria-label')!))
      const odd = names.find((n) => names.filter((m) => m === n).length === 1)!
      await act(page, mode === 'keyboard' ? 'keyboard' : mode, odd)
      if (round < 4) await expect(page.getByTestId('game-progress')).toContainText(`進度 ${round + 1} /`)
    }
  } else if (game === 'shape_matching') {
    const items = await page.getByRole('group').getByRole('button').evaluateAll((els) =>
      els.map((e) => {
        const r = e.getBoundingClientRect()
        return { label: e.getAttribute('aria-label')!, x: r.x + r.width / 2, y: r.y + r.height / 2 }
      }),
    )
    const pairs = Object.values(
      items.reduce<Record<string, typeof items>>((acc, it) => ((acc[it.label] ??= []).push(it), acc), {}),
    ).filter((g) => g.length === 2)
    for (const pair of pairs) for (const it of pair) await tapAt(page, mode === 'keyboard' ? 'mouse' : mode, it.x, it.y)
  } else {
    await playMoving(page, game, mode)
  }
  return game
}

export function latestCode(email: string, after: number): string | null {
  if (!fs.existsSync(OUTBOX)) return null
  const files = fs
    .readdirSync(OUTBOX)
    .map((f) => path.join(OUTBOX, f))
    .filter((f) => fs.statSync(f).mtimeMs >= after)
    .map((f) => ({ f, m: fs.statSync(f).mtimeMs, j: JSON.parse(fs.readFileSync(f, 'utf8')) as { to: string; body: string } }))
    .filter((x) => x.j.to === email)
    .sort((a, b) => b.m - a.m)
  return files[0]?.j.body.match(/\b(\d{6})\b/)?.[1] ?? null
}

/** Full registration through every enabled step. Returns the game that was played (if any). */
export async function register(page: Page, username: string, displayName: string, mode: InputMode = 'mouse') {
  const email = `${username}@e2e.test`
  const started = Date.now() - 2000
  await page.goto('/register')
  await page.getByLabel('帳號').fill(username)
  await page.getByLabel('顯示名稱').fill(displayName)
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('密碼').fill(PASSWORD)
  await page.getByRole('button', { name: '下一步' }).click()
  let game: string | null = null
  // wait until the next step (game or email code) is on screen; isVisible() alone does not wait
  await page.getByTestId('canvas-game').or(page.getByLabel('驗證碼')).first().waitFor({ timeout: 15_000 })
  if (await page.getByTestId('canvas-game').isVisible()) {
    game = await playGame(page, mode)
  }
  const codeBox = page.getByLabel('驗證碼')
  await expect(codeBox).toBeVisible({ timeout: 20_000 })
  await expect.poll(() => latestCode(email, started), { timeout: 10_000 }).not.toBeNull()
  await codeBox.fill(latestCode(email, started)!)
  await page.getByRole('button', { name: '驗證並建立帳號' }).click()
  await expect(page).toHaveURL(/\/$/)
  await expect(page.getByRole('heading', { name: '我的家庭' })).toBeVisible()
  return game
}
