/**
 * Game rules — a line-by-line mirror of backend app/services/canvas_games.py (validators only).
 * The server is authoritative: this replay is used to draw progress and to know when to submit.
 * Keep formulas and operation order identical so both sides agree on every hit.
 */

export const W = 320
export const H = 320
export const HIT_PAD = 6
export const LAGS_MS = [0, 50, 100, 150]
export const MAX_MISSES_MOVING = 15
export const MAX_MISSES_BUBBLES = 12
export const MAX_MISSES_WHACK = 8

export type GameId = 'moving_ball' | 'whack_a_mole' | 'number_sequence' | 'shape_matching' | 'odd_one_out' | 'bubble_pop'
export const STATIC_GAMES: GameId[] = ['number_sequence', 'shape_matching', 'odd_one_out']
export type Shape = 'circle' | 'square' | 'triangle' | 'star' | 'diamond' | 'hexagon' | 'heart' | 'cross'

export interface Tap { t: number; x: number; y: number }

export interface Segment { x: number; y: number; vx: number; vy: number }
export interface MovingBallParams { r: number; required: number; segments: Segment[] }
export interface Mole { hole: number; at: number; dur: number }
export interface WhackParams { r: number; required: number; holes: { x: number; y: number }[]; moles: Mole[] }
export interface NumberParams { r: number; items: { n: number; x: number; y: number }[] }
export interface Tile { id: number; shape: Shape; x: number; y: number }
export interface ShapeParams { r: number; required: number; tiles: Tile[] }
export interface OddItem { x: number; y: number; shape: Shape }
export interface OddParams { r: number; required: number; rounds: { items: OddItem[]; odd: number }[] }
export interface Bubble { x: number; at: number; speed: number; r: number }
export interface BubbleParams { required: number; bubbles: Bubble[] }

export interface Replay {
  progress: number
  required: number
  passed: boolean
  failed: boolean
  /** moving_ball: current segment start; number/shape/odd/whack/bubble: consumed indices */
  segStart: number
  done: Set<number>
  selected: number
}

// ---------------------------------------------------------------- shared math

export function fold(v: number, lo: number, hi: number): number {
  const span = hi - lo
  const period = 2 * span
  let m = (v - lo) % period // JS % is fmod, like math.fmod
  if (m < 0) m += period
  return lo + (m <= span ? m : period - m)
}

export function isHit(tap: Tap, cx: number, cy: number, r: number): boolean {
  const dx = tap.x - cx
  const dy = tap.y - cy
  const rr = r + HIT_PAD
  return dx * dx + dy * dy <= rr * rr
}

export function ballPos(seg: Segment, r: number, tau: number): [number, number] {
  const x = fold(seg.x + (seg.vx * tau) / 1000, r, W - r)
  const y = fold(seg.y + (seg.vy * tau) / 1000, r, H - r)
  return [x, y]
}

export function bubbleY(b: Bubble, t: number): number {
  return H + b.r - (b.speed * (t - b.at)) / 1000
}

// ---------------------------------------------------------------- replays

function base(required: number): Replay {
  return { progress: 0, required, passed: false, failed: false, segStart: 0, done: new Set(), selected: -1 }
}

function finish(r: Replay): Replay {
  r.passed = r.progress >= r.required
  return r
}

export function replayMovingBall(p: MovingBallParams, taps: Tap[]): Replay {
  const r = base(p.required)
  let misses = 0
  for (const tap of taps) {
    if (r.progress >= p.required) break
    const tau = tap.t - r.segStart
    let hit = false
    for (const lag of LAGS_MS) {
      const tt = tau - lag
      if (tt < 0) continue
      const [x, y] = ballPos(p.segments[r.progress], p.r, tt)
      if (isHit(tap, x, y, p.r)) {
        hit = true
        break
      }
    }
    if (hit) {
      r.progress += 1
      r.segStart = tap.t
    } else if (++misses > MAX_MISSES_MOVING) {
      r.failed = true
      return r
    }
  }
  return finish(r)
}

export function moleUp(m: Mole, t: number): boolean {
  return m.at <= t && t <= m.at + m.dur
}

export function replayWhack(p: WhackParams, taps: Tap[]): Replay {
  const r = base(p.required)
  let misses = 0
  for (const tap of taps) {
    if (r.done.size >= p.required) break
    let found = -1
    for (let i = 0; i < p.moles.length; i++) {
      if (r.done.has(i)) continue
      const m = p.moles[i]
      const hole = p.holes[m.hole]
      if (!isHit(tap, hole.x, hole.y, p.r)) continue
      if (LAGS_MS.some((lag) => moleUp(m, tap.t - lag))) {
        found = i
        break
      }
    }
    if (found >= 0) r.done.add(found)
    else if (++misses > MAX_MISSES_WHACK) {
      r.failed = true
      break
    }
  }
  r.progress = r.done.size
  return r.failed ? r : finish(r)
}

function itemAt(tap: Tap, items: { x: number; y: number }[], radius: number, skip: Set<number>): number {
  for (let i = 0; i < items.length; i++) {
    if (!skip.has(i) && isHit(tap, items[i].x, items[i].y, radius)) return i
  }
  return -1
}

export function replayNumbers(p: NumberParams, taps: Tap[]): Replay {
  const r = base(p.items.length)
  let errors = 0
  for (const tap of taps) {
    if (r.done.size === p.items.length) break
    const i = itemAt(tap, p.items, p.r, r.done)
    if (i < 0) continue
    if (p.items[i].n === r.done.size + 1) r.done.add(i)
    else if (++errors > 3) {
      r.failed = true
      break
    }
  }
  r.progress = r.done.size
  return r.failed ? r : finish(r)
}

export function replayShapes(p: ShapeParams, taps: Tap[]): Replay {
  const r = base(p.required)
  let errors = 0
  for (const tap of taps) {
    if (r.progress >= p.required) break
    const i = itemAt(tap, p.tiles, p.r, r.done)
    if (i < 0) continue
    if (r.selected < 0) r.selected = i
    else if (r.selected === i) r.selected = -1
    else if (p.tiles[r.selected].shape === p.tiles[i].shape) {
      r.done.add(r.selected)
      r.done.add(i)
      r.progress += 1
      r.selected = -1
    } else {
      r.selected = -1
      if (++errors > 2) {
        r.failed = true
        return r
      }
    }
  }
  return finish(r)
}

export function replayOdd(p: OddParams, taps: Tap[]): Replay {
  const r = base(p.required)
  let errors = 0
  for (const tap of taps) {
    if (r.progress >= p.required) break
    const round = p.rounds[r.progress]
    const i = itemAt(tap, round.items, p.r, new Set())
    if (i < 0) continue
    if (i === round.odd) r.progress += 1
    else if (++errors > 3) {
      r.failed = true
      return r
    }
  }
  return finish(r)
}

export function replayBubbles(p: BubbleParams, taps: Tap[]): Replay {
  const r = base(p.required)
  let misses = 0
  for (const tap of taps) {
    if (r.done.size >= p.required) break
    let found = -1
    for (const lag of LAGS_MS) {
      const tt = tap.t - lag
      for (let i = 0; i < p.bubbles.length; i++) {
        const b = p.bubbles[i]
        if (r.done.has(i) || tt < b.at) continue
        const y = bubbleY(b, tt)
        if (y >= -b.r && isHit(tap, b.x, y, b.r)) {
          found = i
          break
        }
      }
      if (found >= 0) break
    }
    if (found >= 0) r.done.add(found)
    else if (++misses > MAX_MISSES_BUBBLES) {
      r.failed = true
      break
    }
  }
  r.progress = r.done.size
  return r.failed ? r : finish(r)
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function replay(game: GameId, params: any, taps: Tap[]): Replay {
  switch (game) {
    case 'moving_ball': return replayMovingBall(params, taps)
    case 'whack_a_mole': return replayWhack(params, taps)
    case 'number_sequence': return replayNumbers(params, taps)
    case 'shape_matching': return replayShapes(params, taps)
    case 'odd_one_out': return replayOdd(params, taps)
    case 'bubble_pop': return replayBubbles(params, taps)
  }
}

export const GAME_INFO: Record<GameId, { title: string; instruction: string }> = {
  moving_ball: { title: '捕捉移動圓球', instruction: '點擊移動中的圓球，共 5 次。' },
  whack_a_mole: { title: '打地鼠', instruction: '地鼠從洞裡冒出來時點擊牠，共 5 次。' },
  number_sequence: { title: '數字順序', instruction: '依照 1 到 9 的順序點擊數字。' },
  shape_matching: { title: '相同圖形配對', instruction: '先點一個圖案，再點另一個形狀相同的圖案，完成 3 組。' },
  odd_one_out: { title: '找出異類', instruction: '每回合點擊形狀與其他不同的那一個，共 5 回合。' },
  bubble_pop: { title: '戳破泡泡', instruction: '點擊上升中的泡泡，戳破 10 顆。' },
}

export const SHAPE_LABEL: Record<Shape, string> = {
  circle: '圓形', square: '正方形', triangle: '三角形', star: '星形', diamond: '菱形', hexagon: '六角形', heart: '愛心', cross: '十字',
}
