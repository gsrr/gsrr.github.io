/**
 * One registration per canvas game, in a real browser against the real backend.
 * run-e2e.sh restarts the isolated backend with a registration config that enables only E2E_GAME
 * (each game independently enabled), then runs this file. Skipped when E2E_GAME is not set.
 */
import { devices, expect, test } from '@playwright/test'
import { register, type InputMode } from './helpers'

const GAME = process.env.E2E_GAME
// input used per game: covers mouse, touch and keyboard across the six games
const MODE: Record<string, InputMode> = {
  number_sequence: 'keyboard',
  odd_one_out: 'mouse',
  shape_matching: 'touch',
  moving_ball: 'mouse',
  whack_a_mole: 'touch',
  bubble_pop: 'mouse',
}

test.skip(!GAME, 'E2E_GAME not set')

test(`registration with canvas game: ${GAME}`, async ({ browser }) => {
  const mode = MODE[GAME!]
  const ctx = await browser.newContext(mode === 'touch' ? { ...devices['Pixel 7'] } : { viewport: { width: 1280, height: 800 } })
  const page = await ctx.newPage()
  const started = Date.now()
  const played = await register(page, `g_${GAME!.replace(/_/g, '')}_${started % 100000}`, `玩家 ${GAME}`, mode)
  expect(played).toBe(GAME)
  test.info().annotations.push({ type: 'game', description: `${GAME} via ${mode} in ${Math.round((Date.now() - started) / 1000)} s` })
  await page.screenshot({ animations: 'disabled', path: `screenshots/game-${GAME}-done.png` })
  await ctx.close()
})
