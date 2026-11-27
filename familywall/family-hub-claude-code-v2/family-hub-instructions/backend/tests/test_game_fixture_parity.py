"""The shared fixture (also used by the frontend replay test) still matches the server validators."""

import json
from pathlib import Path

from app.services import canvas_games as cg

FIXTURE = Path(__file__).parent / "fixtures" / "games.json"


def test_fixture_matches_server_validators():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert {d["game"] for d in data} == set(cg.GENERATORS)
    n = 0
    for d in data:
        for c in d["cases"]:
            taps = [cg.Tap(int(t["t"]), float(t["x"]), float(t["y"])) for t in c["taps"]]
            res = cg.VALIDATORS[d["game"]](d["params"], taps)
            assert (res.passed, res.progress) == (c["passed"], c["progress"]), d["game"]
            n += 1
    assert n >= 100
