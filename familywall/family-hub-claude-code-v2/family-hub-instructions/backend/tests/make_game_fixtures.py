"""Dev tool: regenerate tests/fixtures/games.json (and copy it to the frontend).

    python -m tests.make_game_fixtures > tests/fixtures/games.json

For each game: a generated challenge plus several tap sequences (correct, jittered near target
edges, shifted, random) and the result of the SERVER validator. The frontend replay test asserts the
TypeScript mirror reaches exactly the same verdict and progress (cross-language parity)."""

import json
import math
import random
import sys

from app.services import canvas_games as cg
from tests.game_solver import solve

rnd = random.Random(20261127)


def case(game, params, taps):
    res = cg.VALIDATORS[game](params, taps)
    return {"taps": [{"t": t.t, "x": t.x, "y": t.y} for t in taps], "passed": res.passed, "progress": res.progress}


def main() -> None:
    out = []
    for game in cg.GENERATORS:
        for _ in range(3):
            p = cg.generate(game)
            good = solve(game, p)
            r = p.get("r", 26)
            cases = [case(game, p, good)]
            for spread in (r * 0.8, r + cg.HIT_PAD - 1, r + cg.HIT_PAD + 2, r * 1.6):
                jit = []
                for t in good:
                    a = rnd.uniform(0, 6.283)
                    jit.append(cg.Tap(t.t, round(t.x + spread * math.cos(a), 2), round(t.y + spread * math.sin(a), 2)))
                cases.append(case(game, p, jit))
            late = [cg.Tap(t.t + 170, t.x, t.y) for t in good]  # beyond the latency tolerance for movers
            cases.append(case(game, p, late))
            noise = sorted({rnd.randrange(600, 20000) for _ in range(40)})
            cases.append(case(game, p, [cg.Tap(t, round(rnd.uniform(0, 320), 2), round(rnd.uniform(0, 320), 2)) for t in noise]))
            out.append({"game": game, "params": p, "cases": cases})
    json.dump(out, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
