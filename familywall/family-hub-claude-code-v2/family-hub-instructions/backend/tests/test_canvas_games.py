"""Unit tests for the six canvas game generators and server-side replay validators."""

import math

import pytest

from app.services import canvas_games as cg
from app.services.canvas_games import Tap
from tests.game_solver import solve

GAMES = list(cg.GENERATORS)
LONG = 120_000  # server elapsed time large enough for the clock check


def test_all_six_games_exist():
    assert sorted(GAMES) == sorted(
        ["moving_ball", "whack_a_mole", "number_sequence", "shape_matching", "odd_one_out", "bubble_pop"]
    )
    assert set(cg.STATIC_GAMES) <= set(GAMES)


@pytest.mark.parametrize("game", GAMES)
def test_correct_play_passes(game):
    for _ in range(20):  # many random challenges
        p = cg.generate(game)
        taps = solve(game, p)
        assert cg.validate(game, p, taps, LONG).passed, game


@pytest.mark.parametrize("game", GAMES)
def test_parameters_are_randomised(game):
    assert cg.generate(game) != cg.generate(game)


@pytest.mark.parametrize("game", GAMES)
def test_random_taps_fail(game):
    p = cg.generate(game)
    taps = [Tap(600 + 120 * i, 5.0, 5.0) for i in range(60)]  # corner taps: never a target
    assert not cg.validate(game, p, taps, LONG).passed


@pytest.mark.parametrize("game", GAMES)
def test_incomplete_play_fails(game):
    p = cg.generate(game)
    taps = solve(game, p)[:-1]
    assert not cg.validate(game, p, taps, LONG).passed


@pytest.mark.parametrize("game", GAMES)
def test_duplicate_hits_do_not_count(game):
    """Tapping the same target repeatedly must not complete the game."""
    p = cg.generate(game)
    first = solve(game, p)[0]
    taps = [Tap(first.t + 100 * i, first.x, first.y) for i in range(15)]
    assert not cg.validate(game, p, taps, LONG).passed


@pytest.mark.parametrize("game", GAMES)
def test_timeline_checks(game):
    p = cg.generate(game)
    good = solve(game, p)
    # all taps at once (machine speed)
    assert cg.validate(game, p, [Tap(2000, t.x, t.y) for t in good], LONG).reason == "timing"
    # out of order
    assert cg.validate(game, p, list(reversed(good)), LONG).reason == "timing"
    # timeline longer than the time the server has seen since issuing the challenge
    assert cg.validate(game, p, good, server_elapsed_ms=good[-1].t - 5000).reason == "clock"
    # coordinates outside the board / not finite
    assert cg.validate(game, p, [Tap(2000, 900, 10)], LONG).reason == "bad_coordinates"
    assert cg.validate(game, p, [Tap(2000, math.nan, 10)], LONG).reason == "bad_coordinates"
    assert cg.validate(game, p, [], LONG).reason == "event_count"
    assert cg.validate(game, p, [Tap(1000 + 60 * i, 1, 1) for i in range(cg.MAX_EVENTS + 1)], LONG).reason == "event_count"


def test_too_fast_completion_rejected():
    p = cg.generate("odd_one_out")
    taps = solve("odd_one_out", p, start=100, step=60)  # 5 taps within 400 ms
    assert cg.validate("odd_one_out", p, taps, LONG).reason == "too_fast"


def test_moving_ball_position_matters():
    p = cg.generate("moving_ball")
    good = solve("moving_ball", p)
    # same times, but the taps are where the ball was 1.5 s earlier
    shifted = [Tap(t.t, *cg.ball_pos(p["segments"][0], p["r"], max(0, t.t - 1500))) for t in good]
    assert not cg.validate("moving_ball", p, shifted, LONG).passed


def test_moving_ball_latency_tolerance():
    p = cg.generate("moving_ball")
    taps, start = [], 0
    for i, seg in enumerate(p["segments"]):
        t = 700 + 500 * i
        x, y = cg.ball_pos(seg, p["r"], t - start - 120)  # player reacted to a frame 120 ms old
        taps.append(Tap(t, x, y))
        start = t
    assert cg.validate("moving_ball", p, taps, LONG).passed


def test_whack_a_mole_requires_mole_to_be_up():
    p = cg.generate("whack_a_mole")
    # right hole, but 200 ms before the mole appears (no earlier mole can still be up there)
    taps = [Tap(m["at"] - 200, p["holes"][m["hole"]]["x"], p["holes"][m["hole"]]["y"]) for m in p["moles"][:5]]
    r = cg.validate("whack_a_mole", p, taps, LONG)
    assert not r.passed and r.progress == 0


def test_number_sequence_wrong_order_errors():
    p = cg.generate("number_sequence")
    items = sorted(p["items"], key=lambda i: i["n"])
    wrong = [items[8], items[7], items[6], items[5]]  # 9,8,7,6 -> 4 errors
    taps = [Tap(600 + 300 * i, it["x"], it["y"]) for i, it in enumerate(wrong)]
    r = cg.validate("number_sequence", p, taps + solve("number_sequence", p, start=2000), LONG)
    assert not r.passed and r.reason == "too_many_errors"


def test_shape_matching_mismatch_errors():
    p = cg.generate("shape_matching")
    tiles = p["tiles"]
    a = tiles[0]
    b = next(t for t in tiles if t["shape"] != a["shape"])
    taps = []
    for i in range(5):
        taps += [Tap(600 + 400 * i, a["x"], a["y"]), Tap(800 + 400 * i, b["x"], b["y"])]
    assert cg.validate("shape_matching", p, taps, LONG).reason == "too_many_errors"


def test_odd_one_out_differs_by_shape_not_only_colour():
    for _ in range(10):
        p = cg.generate("odd_one_out")
        for rnd in p["rounds"]:
            shapes = [it["shape"] for it in rnd["items"]]
            odd = shapes[rnd["odd"]]
            assert shapes.count(odd) == 1 and len(set(shapes)) == 2


def test_targets_are_large_enough_for_touch():
    # rendered width is >= 280 CSS px for 320 units, so a 24-unit radius is >= 42 px across
    for game in GAMES:
        p = cg.generate(game)
        radii = [p["r"]] if "r" in p else [b["r"] for b in p["bubbles"]]
        assert min(radii) >= 24


def test_static_targets_do_not_overlap():
    for _ in range(20):
        p = cg.generate("number_sequence")
        pts = [(i["x"], i["y"]) for i in p["items"]]
        assert all(math.dist(a, b) >= 2 * p["r"] for i, a in enumerate(pts) for b in pts[i + 1 :])


@pytest.mark.parametrize("game", GAMES)
def test_random_tapping_almost_never_passes(game):
    """Monte Carlo: 400 bots tapping 40 random points at human pace; at most 3 % may pass."""
    import random

    rnd = random.Random(7)
    passes = 0
    for _ in range(400):
        p = cg.generate(game)
        times = sorted(rnd.sample(range(600, 30000, 60), 40))
        taps = [Tap(t, rnd.uniform(0, cg.W), rnd.uniform(0, cg.H)) for t in times]
        passes += cg.validate(game, p, taps, LONG).passed
    assert passes <= 12, f"{game}: {passes}/400 random runs passed"
