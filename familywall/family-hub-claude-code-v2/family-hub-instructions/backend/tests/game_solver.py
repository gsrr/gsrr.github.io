"""Test helper: produce a correct, human-paced tap sequence for a generated challenge."""

from typing import Any

from app.services.canvas_games import Tap, ball_pos, bubble_y


def solve(game: str, p: dict[str, Any], start: int = 600, step: int = 400) -> list[Tap]:
    taps: list[Tap] = []
    t = start
    if game == "moving_ball":
        seg_start = 0
        for seg in p["segments"]:
            x, y = ball_pos(seg, p["r"], t - seg_start)
            taps.append(Tap(t, x, y))
            seg_start = t
            t += step
    elif game == "whack_a_mole":
        for m in p["moles"][: p["required"]]:
            h = p["holes"][m["hole"]]
            taps.append(Tap(m["at"] + 300, h["x"], h["y"]))
    elif game == "number_sequence":
        for it in sorted(p["items"], key=lambda i: i["n"]):
            taps.append(Tap(t, it["x"], it["y"]))
            t += step
    elif game == "shape_matching":
        by_shape: dict[str, list[dict]] = {}
        for tile in p["tiles"]:
            by_shape.setdefault(tile["shape"], []).append(tile)
        for pair in [v for v in by_shape.values() if len(v) == 2]:
            for tile in pair:
                taps.append(Tap(t, tile["x"], tile["y"]))
                t += step
    elif game == "odd_one_out":
        for rnd in p["rounds"]:
            it = rnd["items"][rnd["odd"]]
            taps.append(Tap(t, it["x"], it["y"]))
            t += step
    elif game == "bubble_pop":
        for b in p["bubbles"][: p["required"]]:
            tt = b["at"] + 1500
            taps.append(Tap(tt, b["x"], bubble_y(b, tt)))
    else:  # pragma: no cover
        raise ValueError(game)
    return taps


def as_events(taps: list[Tap]) -> list[dict[str, float]]:
    return [{"t": tp.t, "x": tp.x, "y": tp.y} for tp in taps]
