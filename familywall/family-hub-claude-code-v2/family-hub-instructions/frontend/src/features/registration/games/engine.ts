/**
 * Shared HTML5 Canvas game engine used by all registration games.
 *
 * - rendering: a fixed logical board (W x H units) scaled to the element; crisp on HiDPI screens
 * - responsive canvas: ResizeObserver keeps the backing store in sync with the CSS size
 * - animation loop: requestAnimationFrame, game time in ms since start (performance.now)
 * - input: Pointer Events (mouse, touch and pen with one code path), mapped to board coordinates
 * - lifecycle: start / stop / destroy; taps are recorded for server verification
 * - collision detection and scoring live in logic.ts (shared with the server)
 */
import { H, W, type Tap } from './logic'

export interface GameView {
  /** Draw the board at game time `t` (ms). Called every frame while running. */
  draw(ctx: CanvasRenderingContext2D, t: number): void
}

export function toBoard(clientX: number, clientY: number, rect: { left: number; top: number; width: number; height: number }) {
  return {
    x: ((clientX - rect.left) / rect.width) * W,
    y: ((clientY - rect.top) / rect.height) * H,
  }
}

export class GameEngine {
  private ctx: CanvasRenderingContext2D | null
  private raf = 0
  private t0 = 0
  private running = false
  private frozenAt = 0
  private ro: ResizeObserver | null = null
  private readonly onPointer = (e: PointerEvent) => {
    if (!this.running || e.button > 0) return
    e.preventDefault()
    const p = toBoard(e.clientX, e.clientY, this.canvas.getBoundingClientRect())
    this.tap(p.x, p.y)
  }

  constructor(
    private readonly canvas: HTMLCanvasElement,
    private view: GameView,
    private readonly onTap: (tap: Tap) => void,
  ) {
    this.ctx = canvas.getContext('2d')
    canvas.addEventListener('pointerdown', this.onPointer)
    if (typeof ResizeObserver !== 'undefined') {
      this.ro = new ResizeObserver(() => this.resize())
      this.ro.observe(canvas)
    }
    this.resize()
  }

  setView(view: GameView) {
    this.view = view
  }

  /** Game time in ms since start(). */
  now(): number {
    return Math.round(performance.now() - this.t0)
  }

  isRunning() {
    return this.running
  }

  start() {
    this.t0 = performance.now()
    this.frozenAt = 0
    this.running = true
    cancelAnimationFrame(this.raf)
    const frame = () => {
      if (!this.running) return
      this.render()
      this.raf = requestAnimationFrame(frame)
    }
    this.raf = requestAnimationFrame(frame)
  }

  stop() {
    if (this.running) this.frozenAt = this.now()
    this.running = false
    cancelAnimationFrame(this.raf)
    this.render()
  }

  /** Record a tap at board coordinates (also used by the keyboard alternative). */
  tap(x: number, y: number) {
    if (!this.running) return
    this.onTap({ t: this.now(), x: Math.round(x * 100) / 100, y: Math.round(y * 100) / 100 })
  }

  destroy() {
    this.stop()
    this.canvas.removeEventListener('pointerdown', this.onPointer)
    this.ro?.disconnect()
  }

  private resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 3)
    const cssW = this.canvas.clientWidth || W
    this.canvas.width = Math.round(cssW * dpr)
    this.canvas.height = Math.round(cssW * (H / W) * dpr)
    this.render()
  }

  private render() {
    const ctx = this.ctx
    if (!ctx) return
    ctx.setTransform(this.canvas.width / W, 0, 0, this.canvas.height / H, 0, 0)
    ctx.clearRect(0, 0, W, H)
    this.view.draw(ctx, this.running ? this.now() : this.frozenAt)
  }
}
