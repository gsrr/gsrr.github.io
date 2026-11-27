/**
 * Drawing for the six games. Every shape also has its own colour, but shapes are always
 * distinguishable by outline alone (no game depends only on colour).
 */
import type { GameView } from './engine'
import {
  ballPos, bubbleY, H, moleUp, W,
  type BubbleParams, type GameId, type MovingBallParams, type NumberParams, type OddParams, type Replay,
  type Shape, type ShapeParams, type WhackParams,
} from './logic'

export const SHAPE_COLOR: Record<Shape, string> = {
  circle: '#2563eb', square: '#059669', triangle: '#d97706', star: '#7c3aed',
  diamond: '#db2777', hexagon: '#0891b2', heart: '#dc2626', cross: '#4b5563',
}

export function shapePath(ctx: CanvasRenderingContext2D, shape: Shape, x: number, y: number, r: number) {
  ctx.beginPath()
  const poly = (n: number, rot: number, rad = r) => {
    for (let i = 0; i < n; i++) {
      const a = rot + (i * 2 * Math.PI) / n
      const px = x + rad * Math.cos(a)
      const py = y + rad * Math.sin(a)
      if (i) ctx.lineTo(px, py)
      else ctx.moveTo(px, py)
    }
    ctx.closePath()
  }
  switch (shape) {
    case 'circle':
      ctx.arc(x, y, r * 0.85, 0, Math.PI * 2)
      break
    case 'square':
      ctx.rect(x - r * 0.75, y - r * 0.75, r * 1.5, r * 1.5)
      break
    case 'triangle':
      poly(3, -Math.PI / 2, r * 0.95)
      break
    case 'diamond':
      poly(4, -Math.PI / 2, r * 0.95)
      break
    case 'hexagon':
      poly(6, 0, r * 0.9)
      break
    case 'star':
      for (let i = 0; i < 10; i++) {
        const a = -Math.PI / 2 + (i * Math.PI) / 5
        const rad = i % 2 ? r * 0.42 : r * 0.95
        const px = x + rad * Math.cos(a)
        const py = y + rad * Math.sin(a)
        if (i) ctx.lineTo(px, py)
        else ctx.moveTo(px, py)
      }
      ctx.closePath()
      break
    case 'heart': {
      const s = r * 0.9
      ctx.moveTo(x, y + s * 0.8)
      ctx.bezierCurveTo(x - s * 1.3, y - s * 0.1, x - s * 0.55, y - s * 1.05, x, y - s * 0.35)
      ctx.bezierCurveTo(x + s * 0.55, y - s * 1.05, x + s * 1.3, y - s * 0.1, x, y + s * 0.8)
      ctx.closePath()
      break
    }
    case 'cross': {
      const a = r * 0.3
      const b = r * 0.85
      ctx.moveTo(x - a, y - b)
      ctx.lineTo(x + a, y - b)
      ctx.lineTo(x + a, y - a)
      ctx.lineTo(x + b, y - a)
      ctx.lineTo(x + b, y + a)
      ctx.lineTo(x + a, y + a)
      ctx.lineTo(x + a, y + b)
      ctx.lineTo(x - a, y + b)
      ctx.lineTo(x - a, y + a)
      ctx.lineTo(x - b, y + a)
      ctx.lineTo(x - b, y - a)
      ctx.lineTo(x - a, y - a)
      ctx.closePath()
      break
    }
  }
}

function drawShape(ctx: CanvasRenderingContext2D, shape: Shape, x: number, y: number, r: number, highlight = false) {
  if (highlight) {
    ctx.beginPath()
    ctx.arc(x, y, r + 4, 0, Math.PI * 2)
    ctx.fillStyle = '#fde68a'
    ctx.fill()
    ctx.lineWidth = 3
    ctx.strokeStyle = '#1f2937'
    ctx.stroke()
  }
  shapePath(ctx, shape, x, y, r)
  ctx.fillStyle = SHAPE_COLOR[shape]
  ctx.fill()
  ctx.lineWidth = 2
  ctx.strokeStyle = '#111827'
  ctx.stroke()
}

function background(ctx: CanvasRenderingContext2D, color = '#f8fafc') {
  ctx.fillStyle = color
  ctx.fillRect(0, 0, W, H)
}

function disc(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, fill: string, stroke = '#111827') {
  ctx.beginPath()
  ctx.arc(x, y, r, 0, Math.PI * 2)
  ctx.fillStyle = fill
  ctx.fill()
  ctx.lineWidth = 2
  ctx.strokeStyle = stroke
  ctx.stroke()
}

function label(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, size = 22, color = '#ffffff') {
  ctx.fillStyle = color
  ctx.font = `bold ${size}px system-ui, sans-serif`
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.fillText(text, x, y + 1)
}

/** `state()` returns the current local replay (recomputed after every tap). */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function createView(game: GameId, params: any, state: () => Replay): GameView {
  switch (game) {
    case 'moving_ball': {
      const p = params as MovingBallParams
      return {
        draw(ctx, t) {
          background(ctx, '#eef2ff')
          const s = state()
          if (s.progress >= p.required) return
          const [x, y] = ballPos(p.segments[s.progress], p.r, Math.max(0, t - s.segStart))
          disc(ctx, x, y, p.r, '#4f46e5')
          label(ctx, String(p.required - s.progress), x, y, 20)
        },
      }
    }
    case 'whack_a_mole': {
      const p = params as WhackParams
      return {
        draw(ctx, t) {
          background(ctx, '#ecfccb')
          const s = state()
          p.holes.forEach((h) => disc(ctx, h.x, h.y + 10, p.r, '#78350f', '#451a03'))
          p.moles.forEach((m, i) => {
            if (s.done.has(i) || !moleUp(m, t)) return
            const h = p.holes[m.hole]
            disc(ctx, h.x, h.y, p.r * 0.8, '#a16207')
            disc(ctx, h.x - 9, h.y - 6, 4, '#111827')
            disc(ctx, h.x + 9, h.y - 6, 4, '#111827')
            disc(ctx, h.x, h.y + 6, 6, '#f9a8d4')
          })
        },
      }
    }
    case 'number_sequence': {
      const p = params as NumberParams
      return {
        draw(ctx) {
          background(ctx)
          const s = state()
          p.items.forEach((it, i) => {
            if (s.done.has(i)) return
            const next = it.n === s.done.size + 1
            disc(ctx, it.x, it.y, p.r, next ? '#1d4ed8' : '#334155')
            label(ctx, String(it.n), it.x, it.y, 24)
          })
        },
      }
    }
    case 'shape_matching': {
      const p = params as ShapeParams
      return {
        draw(ctx) {
          background(ctx)
          const s = state()
          p.tiles.forEach((tile, i) => {
            if (s.done.has(i)) return
            drawShape(ctx, tile.shape, tile.x, tile.y, p.r, s.selected === i)
          })
        },
      }
    }
    case 'odd_one_out': {
      const p = params as OddParams
      return {
        draw(ctx) {
          background(ctx)
          const s = state()
          const round = p.rounds[Math.min(s.progress, p.rounds.length - 1)]
          if (s.progress >= p.required) return
          round.items.forEach((it) => drawShape(ctx, it.shape, it.x, it.y, p.r))
          label(ctx, `${s.progress + 1} / ${p.required}`, W / 2, 14, 13, '#475569')
        },
      }
    }
    case 'bubble_pop': {
      const p = params as BubbleParams
      return {
        draw(ctx, t) {
          background(ctx, '#e0f2fe')
          const s = state()
          p.bubbles.forEach((b, i) => {
            if (s.done.has(i) || t < b.at) return
            const y = bubbleY(b, t)
            if (y < -b.r || y > H + b.r) return
            disc(ctx, b.x, y, b.r, 'rgba(14,165,233,0.35)', '#0369a1')
            disc(ctx, b.x - b.r * 0.35, y - b.r * 0.35, b.r * 0.2, '#ffffff', '#ffffff')
          })
        },
      }
    }
  }
}
