"""Canvas registration games: challenge generation and server-side replay validation.

The client never reports a score. It reports every tap as (t ms since game start, x, y) in a fixed
logical coordinate system (W x H units, independent of screen size). The server replays the taps
against the parameters it generated and decides whether the game was completed.

This module is mirrored by frontend/src/features/registration/games/logic.ts. Both sides must use the
same formulas in the same operation order so they agree on every hit. Shared numeric constants:
"""

import math
import secrets
from dataclasses import dataclass
from typing import Any

W = 320
H = 320
HIT_PAD = 6  # extra radius for finger/mouse imprecision
LAGS_MS = (0, 50, 100, 150)  # network/render latency tolerance for moving targets
MIN_GAP_MS = 50  # taps closer than this are not humanly produced
MIN_TOTAL_MS = 1500  # completing any game faster than this is rejected
MAX_EVENTS = 200
CLOCK_SLACK_MS = 1500  # client timeline may not exceed server-observed elapsed time + slack
MAX_MISSES_MOVING = 15  # random tapping must not complete a game
MAX_MISSES_BUBBLES = 12
MAX_MISSES_WHACK = 8  # holes cover a large part of the board, so random taps often land on one

STATIC_GAMES = ("number_sequence", "shape_matching", "odd_one_out")  # keyboard-operable alternatives
SHAPES = ("circle", "square", "triangle", "star", "diamond", "hexagon", "heart", "cross")

_rng = secrets.SystemRandom()


@dataclass(frozen=True)
class Tap:
    t: int
    x: float
    y: float


@dataclass(frozen=True)
class Result:
    passed: bool
    reason: str = ""
    progress: int = 0


# ---------------------------------------------------------------- shared math (mirror in TS)

def fold(v: float, lo: float, hi: float) -> float:
    """Reflect v into [lo, hi] (a point bouncing between two walls)."""
    span = hi - lo
    period = 2 * span
    m = math.fmod(v - lo, period)
    if m < 0:
        m += period
    return lo + (m if m <= span else period - m)


def is_hit(tap: Tap, cx: float, cy: float, r: float) -> bool:
    dx = tap.x - cx
    dy = tap.y - cy
    rr = r + HIT_PAD
    return dx * dx + dy * dy <= rr * rr


def ball_pos(seg: dict[str, float], r: float, tau: float) -> tuple[float, float]:
    x = fold(seg["x"] + seg["vx"] * tau / 1000, r, W - r)
    y = fold(seg["y"] + seg["vy"] * tau / 1000, r, H - r)
    return x, y


def bubble_y(b: dict[str, float], t: float) -> float:
    return H + b["r"] - b["speed"] * (t - b["at"]) / 1000


# ---------------------------------------------------------------- generation helpers

def _r2(v: float) -> float:
    return round(v, 2)


def _scatter(n: int, r: float, gap: float = 8) -> list[tuple[float, float]]:
    """n non-overlapping centres inside the board (rejection sampling with restarts)."""
    lo, hi = r + 6, W - r - 6
    for _ in range(200):
        pts: list[tuple[float, float]] = []
        for _ in range(400):
            p = (_r2(_rng.uniform(lo, hi)), _r2(_rng.uniform(lo, hi)))
            if all(math.dist(p, q) >= 2 * r + gap for q in pts):
                pts.append(p)
                if len(pts) == n:
                    return pts
    raise RuntimeError("could not place targets")  # pragma: no cover


def _grid(cols: int, rows: int, n: int, jitter: float) -> list[tuple[float, float]]:
    cells = [(c, r) for r in range(rows) for c in range(cols)]
    _rng.shuffle(cells)
    out = []
    for c, r in cells[:n]:
        x = W / cols * (c + 0.5) + _rng.uniform(-jitter, jitter)
        y = H / rows * (r + 0.5) + _rng.uniform(-jitter, jitter)
        out.append((_r2(x), _r2(y)))
    return out


def gen_moving_ball() -> dict[str, Any]:
    r, required = 28, 5
    segs = []
    for _ in range(required):
        speed = _rng.uniform(70, 120)
        angle = math.radians(_rng.uniform(20, 70) + 90 * _rng.randrange(4))
        segs.append({
            "x": _r2(_rng.uniform(r + 10, W - r - 10)), "y": _r2(_rng.uniform(r + 10, H - r - 10)),
            "vx": _r2(speed * math.cos(angle)), "vy": _r2(speed * math.sin(angle)),
        })
    return {"w": W, "h": H, "r": r, "required": required, "segments": segs}


def gen_whack_a_mole() -> dict[str, Any]:
    holes = [{"x": _r2(W / 3 * (c + 0.5)), "y": _r2(H / 3 * (rw + 0.5))} for rw in range(3) for c in range(3)]
    moles, t, recent = [], 600, []
    for _ in range(48):
        hole = _rng.choice([i for i in range(9) if i not in recent])
        recent = (recent + [hole])[-2:]
        moles.append({"hole": hole, "at": t, "dur": _rng.randint(1000, 1400)})
        t += _rng.randint(600, 900)
    return {"w": W, "h": H, "r": 36, "required": 5, "holes": holes, "moles": moles}


def gen_number_sequence() -> dict[str, Any]:
    r = 28
    pts = _scatter(9, r)
    return {"w": W, "h": H, "r": r, "items": [{"n": i + 1, "x": x, "y": y} for i, (x, y) in enumerate(pts)]}


def gen_shape_matching() -> dict[str, Any]:
    shapes = _rng.sample(SHAPES, 5)
    kinds = [shapes[0], shapes[0], shapes[1], shapes[1], shapes[2], shapes[2], shapes[3], shapes[4]]
    _rng.shuffle(kinds)
    pts = _grid(4, 2, 8, 10)
    tiles = [{"id": i, "shape": k, "x": x, "y": y} for i, (k, (x, y)) in enumerate(zip(kinds, pts, strict=True))]
    return {"w": W, "h": H, "r": 30, "required": 3, "tiles": tiles}


def gen_odd_one_out() -> dict[str, Any]:
    rounds = []
    for _ in range(5):
        common, odd_shape = _rng.sample(SHAPES, 2)
        odd = _rng.randrange(6)
        pts = _grid(3, 2, 6, 14)
        items = [{"x": x, "y": y, "shape": odd_shape if i == odd else common} for i, (x, y) in enumerate(pts)]
        rounds.append({"items": items, "odd": odd})
    return {"w": W, "h": H, "r": 30, "required": 5, "rounds": rounds}


def gen_bubble_pop() -> dict[str, Any]:
    bubbles, t = [], 0
    for _ in range(60):
        r = _rng.randint(24, 30)
        bubbles.append({"x": _r2(_rng.uniform(r + 4, W - r - 4)), "at": t, "speed": _r2(_rng.uniform(60, 95)), "r": r})
        t += _rng.randint(550, 850)
    return {"w": W, "h": H, "required": 10, "bubbles": bubbles}


# ---------------------------------------------------------------- replay validators (mirror in TS)

def val_moving_ball(p: dict[str, Any], taps: list[Tap]) -> Result:
    segs, r, required = p["segments"], p["r"], p["required"]
    k, start, misses = 0, 0, 0
    for tap in taps:
        if k >= required:
            break
        tau = tap.t - start
        hit = False
        for lag in LAGS_MS:
            tt = tau - lag
            if tt < 0:
                continue
            x, y = ball_pos(segs[k], r, tt)
            if is_hit(tap, x, y, r):
                hit = True
                break
        if hit:
            k += 1
            start = tap.t
        else:
            misses += 1
            if misses > MAX_MISSES_MOVING:
                return Result(False, "too_many_misses", k)
    return Result(k >= required, "" if k >= required else "incomplete", k)


def val_whack_a_mole(p: dict[str, Any], taps: list[Tap]) -> Result:
    holes, moles, r, required = p["holes"], p["moles"], p["r"], p["required"]
    hit_ids: set[int] = set()
    misses = 0
    for tap in taps:
        if len(hit_ids) >= required:
            break
        found = -1
        for i, m in enumerate(moles):
            if i in hit_ids:
                continue
            hole = holes[m["hole"]]
            if not is_hit(tap, hole["x"], hole["y"], r):
                continue
            if any(m["at"] <= tap.t - lag <= m["at"] + m["dur"] for lag in LAGS_MS):
                found = i
                break
        if found >= 0:
            hit_ids.add(found)
        else:
            misses += 1
            if misses > MAX_MISSES_WHACK:
                return Result(False, "too_many_misses", len(hit_ids))
    n = len(hit_ids)
    return Result(n >= required, "" if n >= required else "incomplete", n)


def _item_at(tap: Tap, items: list[dict[str, Any]], r: float, skip: set[int]) -> int:
    for i, it in enumerate(items):
        if i not in skip and is_hit(tap, it["x"], it["y"], r):
            return i
    return -1


def val_number_sequence(p: dict[str, Any], taps: list[Tap]) -> Result:
    items, r = p["items"], p["r"]
    done: set[int] = set()
    errors = 0
    for tap in taps:
        if len(done) == len(items):
            break
        i = _item_at(tap, items, r, done)
        if i < 0:
            continue
        if items[i]["n"] == len(done) + 1:
            done.add(i)
        else:
            errors += 1
            if errors > 3:
                return Result(False, "too_many_errors", len(done))
    ok = len(done) == len(items)
    return Result(ok, "" if ok else "incomplete", len(done))


def val_shape_matching(p: dict[str, Any], taps: list[Tap]) -> Result:
    tiles, r, required = p["tiles"], p["r"], p["required"]
    matched: set[int] = set()
    selected = -1
    pairs = errors = 0
    for tap in taps:
        if pairs >= required:
            break
        i = _item_at(tap, tiles, r, matched)
        if i < 0:
            continue
        if selected < 0:
            selected = i
        elif selected == i:
            selected = -1
        elif tiles[selected]["shape"] == tiles[i]["shape"]:
            matched.update((selected, i))
            pairs += 1
            selected = -1
        else:
            errors += 1
            selected = -1
            if errors > 2:  # random tapping must not complete it (Monte Carlo test)
                return Result(False, "too_many_errors", pairs)
    return Result(pairs >= required, "" if pairs >= required else "incomplete", pairs)


def val_odd_one_out(p: dict[str, Any], taps: list[Tap]) -> Result:
    rounds, r, required = p["rounds"], p["r"], p["required"]
    k = errors = 0
    for tap in taps:
        if k >= required:
            break
        rnd = rounds[k]
        i = _item_at(tap, rnd["items"], r, set())
        if i < 0:
            continue
        if i == rnd["odd"]:
            k += 1
        else:
            errors += 1
            if errors > 3:
                return Result(False, "too_many_errors", k)
    return Result(k >= required, "" if k >= required else "incomplete", k)


def val_bubble_pop(p: dict[str, Any], taps: list[Tap]) -> Result:
    bubbles, required = p["bubbles"], p["required"]
    popped: set[int] = set()
    misses = 0
    for tap in taps:
        if len(popped) >= required:
            break
        found = -1
        for lag in LAGS_MS:
            tt = tap.t - lag
            for i, b in enumerate(bubbles):
                if i in popped or tt < b["at"]:
                    continue
                y = bubble_y(b, tt)
                if y >= -b["r"] and is_hit(tap, b["x"], y, b["r"]):
                    found = i
                    break
            if found >= 0:
                break
        if found >= 0:
            popped.add(found)
        else:
            misses += 1
            if misses > MAX_MISSES_BUBBLES:
                return Result(False, "too_many_misses", len(popped))
    n = len(popped)
    return Result(n >= required, "" if n >= required else "incomplete", n)


GENERATORS = {
    "moving_ball": gen_moving_ball,
    "whack_a_mole": gen_whack_a_mole,
    "number_sequence": gen_number_sequence,
    "shape_matching": gen_shape_matching,
    "odd_one_out": gen_odd_one_out,
    "bubble_pop": gen_bubble_pop,
}
VALIDATORS = {
    "moving_ball": val_moving_ball,
    "whack_a_mole": val_whack_a_mole,
    "number_sequence": val_number_sequence,
    "shape_matching": val_shape_matching,
    "odd_one_out": val_odd_one_out,
    "bubble_pop": val_bubble_pop,
}


def generate(game: str) -> dict[str, Any]:
    return GENERATORS[game]()


def check_timeline(taps: list[Tap], server_elapsed_ms: float) -> str | None:
    """Plausibility checks common to all games. Returns a reason when the timeline is rejected."""
    if not taps or len(taps) > MAX_EVENTS:
        return "event_count"
    prev = None
    for tap in taps:
        if not (math.isfinite(tap.x) and math.isfinite(tap.y)):
            return "bad_coordinates"
        if not (-10 <= tap.x <= W + 10 and -10 <= tap.y <= H + 10):
            return "bad_coordinates"
        if tap.t < 0 or (prev is not None and tap.t - prev < MIN_GAP_MS):
            return "timing"
        prev = tap.t
    if taps[-1].t < MIN_TOTAL_MS:
        return "too_fast"
    if taps[-1].t > server_elapsed_ms + CLOCK_SLACK_MS:
        return "clock"
    return None


def validate(game: str, params: dict[str, Any], taps: list[Tap], server_elapsed_ms: float) -> Result:
    reason = check_timeline(taps, server_elapsed_ms)
    if reason:
        return Result(False, reason)
    return VALIDATORS[game](params, taps)
