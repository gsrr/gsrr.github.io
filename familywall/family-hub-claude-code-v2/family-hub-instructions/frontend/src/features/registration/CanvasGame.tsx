import { Keyboard, Play } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { GameEngine } from './games/engine'
import {
  GAME_INFO, H, replay, SHAPE_LABEL, STATIC_GAMES, W,
  type GameId, type NumberParams, type OddParams, type Replay, type ShapeParams, type Tap,
} from './games/logic'
import { createView } from './games/render'

export interface Challenge {
  id: string
  game: GameId
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  params: any
  attempts_left: number
  max_attempts: number
  games_required: number
  games_passed: number
}

interface Target { key: string; x: number; y: number; r: number; label: string }

/** Keyboard/screen-reader targets for the static games (positions match the canvas drawing). */
export function accessibleTargets(game: GameId, params: unknown, s: Replay): Target[] {
  if (game === 'number_sequence') {
    const p = params as NumberParams
    return p.items
      .map((it, i) => ({ it, i }))
      .filter(({ i }) => !s.done.has(i))
      .sort((a, b) => a.it.n - b.it.n)
      .map(({ it, i }) => ({ key: `n${i}`, x: it.x, y: it.y, r: p.r, label: `數字 ${it.n}` }))
  }
  if (game === 'shape_matching') {
    const p = params as ShapeParams
    return p.tiles
      .map((t, i) => ({ t, i }))
      .filter(({ i }) => !s.done.has(i))
      .map(({ t, i }) => ({
        key: `s${i}`, x: t.x, y: t.y, r: p.r,
        label: `${SHAPE_LABEL[t.shape]}${s.selected === i ? '（已選取）' : ''}`,
      }))
  }
  if (game === 'odd_one_out') {
    const p = params as OddParams
    const round = p.rounds[Math.min(s.progress, p.rounds.length - 1)]
    if (s.progress >= p.required) return []
    return round.items.map((it, i) => ({ key: `o${s.progress}-${i}`, x: it.x, y: it.y, r: p.r, label: SHAPE_LABEL[it.shape] }))
  }
  return []
}

const EMPTY: Replay = { progress: 0, required: 1, passed: false, failed: false, segStart: 0, done: new Set(), selected: -1 }

/**
 * One challenge. The player presses 「開始」, taps (mouse/touch/keyboard), and as soon as the local
 * replay says the game is won or lost, the full tap list goes to the server, which decides.
 */
export function CanvasGame({
  challenge,
  attempt,
  busy,
  onFinish,
  onRequestAccessible,
}: {
  challenge: Challenge
  /** increments when the server asks for another try (same challenge) */
  attempt: number
  busy: boolean
  onFinish: (taps: Tap[]) => void
  onRequestAccessible?: () => void
}) {
  const { game, params } = challenge
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const engineRef = useRef<GameEngine | null>(null)
  const tapsRef = useRef<Tap[]>([])
  const stateRef = useRef<Replay>(EMPTY)
  const finishRef = useRef(onFinish)
  finishRef.current = onFinish
  const [playing, setPlaying] = useState(false)
  const [state, setState] = useState<Replay>(EMPTY)
  const info = GAME_INFO[game]
  const isStatic = STATIC_GAMES.includes(game)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    tapsRef.current = []
    stateRef.current = replay(game, params, [])
    setState(stateRef.current)
    setPlaying(false)
    const engine = new GameEngine(canvas, createView(game, params, () => stateRef.current), (tap) => {
      tapsRef.current.push(tap)
      const s = replay(game, params, tapsRef.current)
      stateRef.current = s
      setState(s)
      if (s.passed || s.failed) {
        engine.stop()
        setPlaying(false)
        finishRef.current([...tapsRef.current])
      }
    })
    engineRef.current = engine
    return () => engine.destroy()
  }, [challenge.id, attempt, game, params])

  const start = () => {
    tapsRef.current = []
    stateRef.current = replay(game, params, [])
    setState(stateRef.current)
    engineRef.current?.start()
    setPlaying(true)
  }

  const targets = useMemo(() => (isStatic ? accessibleTargets(game, params, state) : []), [isStatic, game, params, state])

  return (
    <div className="space-y-3" data-testid="canvas-game" data-game={game}>
      <div>
        <p className="font-medium">{info.title}</p>
        <p className="text-sm text-slate-600" id="game-instruction">{info.instruction}</p>
      </div>
      <div className="relative mx-auto w-full max-w-[400px] select-none">
        <canvas
          ref={canvasRef}
          className="block aspect-square w-full touch-none rounded-xl border border-slate-300 bg-slate-50"
          role="img"
          aria-label={`${info.title}遊戲畫面。${info.instruction}`}
          data-testid="game-canvas"
        />
        {playing && isStatic && (
          <div className="pointer-events-none absolute inset-0" role="group" aria-label="鍵盤操作：依序按 Tab 選擇、Enter 點擊">
            {targets.map((t) => (
              <button
                key={t.key}
                type="button"
                aria-label={t.label}
                className="pointer-events-none absolute -translate-x-1/2 -translate-y-1/2 rounded-full focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-amber-400"
                style={{
                  left: `${(t.x / W) * 100}%`,
                  top: `${(t.y / H) * 100}%`,
                  width: `${((2 * t.r) / W) * 100}%`,
                  height: `${((2 * t.r) / H) * 100}%`,
                }}
                onClick={() => engineRef.current?.tap(t.x, t.y)}
              />
            ))}
          </div>
        )}
        {!playing && (
          <div className="absolute inset-0 flex items-center justify-center rounded-xl bg-white/70">
            <Button onClick={start} disabled={busy} autoFocus>
              <Play className="h-4 w-4" /> {busy ? '驗證中…' : attempt > 0 ? '再玩一次' : '開始'}
            </Button>
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <span className="tabular-nums text-slate-600" aria-live="polite" data-testid="game-progress">
          進度 {Math.min(state.progress, state.required)} / {state.required}
        </span>
        <span className="text-xs text-slate-500">剩餘嘗試 {challenge.attempts_left} 次</span>
      </div>
      {!isStatic && onRequestAccessible && (
        <button type="button" className="inline-flex items-center gap-1 text-sm text-slate-600 underline underline-offset-4" onClick={onRequestAccessible}>
          <Keyboard className="h-4 w-4" aria-hidden /> 改用可用鍵盤操作的遊戲
        </button>
      )}
    </div>
  )
}
