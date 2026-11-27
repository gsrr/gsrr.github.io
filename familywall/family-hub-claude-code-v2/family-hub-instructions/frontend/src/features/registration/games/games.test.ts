import { describe, expect, it, vi } from 'vitest'
import fixtures from './__fixtures__/games.json'
import { GameEngine, toBoard } from './engine'
import { fold, H, replay, W, type GameId, type Tap } from './logic'

interface Fixture {
  game: GameId
  params: unknown
  cases: { taps: Tap[]; passed: boolean; progress: number }[]
}

describe('game rules mirror the server validators (shared fixture)', () => {
  const data = fixtures as unknown as Fixture[]
  it('covers all six games', () => {
    expect(new Set(data.map((d) => d.game))).toEqual(
      new Set(['moving_ball', 'whack_a_mole', 'number_sequence', 'shape_matching', 'odd_one_out', 'bubble_pop']),
    )
  })
  for (const d of data) {
    it(`${d.game}: same verdict and progress as the server for every case`, () => {
      for (const c of d.cases) {
        const r = replay(d.game, d.params, c.taps)
        expect([r.passed, Math.min(r.progress, r.required)]).toEqual([c.passed, c.progress])
      }
    })
  }
  it('includes both passing and failing sequences', () => {
    const verdicts = data.flatMap((d) => d.cases.map((c) => c.passed))
    expect(verdicts).toContain(true)
    expect(verdicts).toContain(false)
  })
})

describe('shared math', () => {
  it('fold reflects between walls like math.fmod on the server', () => {
    expect(fold(50, 10, 110)).toBe(50)
    expect(fold(130, 10, 110)).toBe(90)
    expect(fold(-20, 10, 110)).toBe(40)
    expect(fold(250, 10, 110)).toBe(50)
  })
})

describe('GameEngine input', () => {
  const rect = { left: 10, top: 20, width: 160, height: 160, right: 170, bottom: 180, x: 10, y: 20, toJSON() {} }

  it('maps screen pixels to the logical board regardless of display size', () => {
    expect(toBoard(10, 20, rect)).toEqual({ x: 0, y: 0 })
    expect(toBoard(170, 180, rect)).toEqual({ x: W, y: H })
    expect(toBoard(90, 100, rect)).toEqual({ x: 160, y: 160 })
  })

  function setup() {
    const canvas = document.createElement('canvas')
    canvas.getBoundingClientRect = () => rect as DOMRect
    const taps: Tap[] = []
    const engine = new GameEngine(canvas, { draw() {} }, (t) => taps.push(t))
    return { canvas, engine, taps }
  }

  const pointer = (canvas: HTMLCanvasElement, x: number, y: number, pointerType: string, button = 0) => {
    const e = new MouseEvent('pointerdown', { clientX: x, clientY: y, button, bubbles: true, cancelable: true })
    Object.defineProperty(e, 'pointerType', { value: pointerType })
    canvas.dispatchEvent(e)
  }

  it('records mouse and touch taps (one pointer code path) only while running', () => {
    const { canvas, engine, taps } = setup()
    pointer(canvas, 50, 60, 'mouse')
    expect(taps).toHaveLength(0) // not started
    vi.spyOn(performance, 'now').mockReturnValue(1000)
    engine.start()
    vi.spyOn(performance, 'now').mockReturnValue(1750)
    pointer(canvas, 50, 60, 'mouse')
    pointer(canvas, 90, 100, 'touch')
    pointer(canvas, 90, 100, 'mouse', 2) // right click ignored
    expect(taps).toEqual([
      { t: 750, x: 80, y: 80 },
      { t: 750, x: 160, y: 160 },
    ])
    engine.stop()
    pointer(canvas, 50, 60, 'touch')
    expect(taps).toHaveLength(2)
    engine.destroy()
    vi.restoreAllMocks()
  })

  it('keyboard alternative taps through the same engine', () => {
    const { engine, taps } = setup()
    engine.start()
    engine.tap(123.456, 7.891)
    expect(taps[0]).toMatchObject({ x: 123.46, y: 7.89 })
    engine.destroy()
  })
})
