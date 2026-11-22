import random
from app import eventstream, engine


def test_offside_event_from_stop_tag():
    ph = [{"i": 0, "minute": 3, "possession": "home", "outcome": "none", "stop": "offside"},
          {"i": 1, "minute": 5, "possession": "away", "outcome": "none"}]
    ev = eventstream.build({1: {"duration_s": 100, "phases": ph}}, "halftime") if hasattr(eventstream, "build") else None
    assert ev is not None
    off = [e for e in ev if e["type"] == "offside"]
    assert len(off) == 1 and off[0]["side"] == "home" and off[0]["phase"] == 0
    assert "offside" in eventstream.TYPES and "offside" not in eventstream.NOT_PRODUCED


def test_throw_in_and_corner_events():
    ph = [{"i": 0, "minute": 3, "possession": "home", "outcome": "none", "stop": "throw_in"},
          {"i": 1, "minute": 5, "possession": "away", "outcome": "save", "corner": True, "player": {"id": 1, "name": "x"}}]
    ev = eventstream.build({1: {"duration_s": 100, "phases": ph}}, "halftime")
    t = [e for e in ev if e["type"] == "throw_in"]; c = [e for e in ev if e["type"] == "corner"]
    assert len(t) == 1 and t[0]["side"] == "away" and len(c) == 1 and c[0]["side"] == "away"
    for e in ev:
        if e["type"] == "shot": assert ev[e["seq"]]["type"] in ("goal", "save", "miss")


def test_disallowed_goal_keeps_score_consistent():
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools.calibrate_ratings import team
    n_dis = 0
    for m in range(60):
        h, a = team(m * 2 + 1, 60, 1), team(m * 2 + 2, 60, 2)
        e = engine.play_half(h, a, 1, m + 1, light=True)
        goals = sum(1 for p in e["phases"] if p["outcome"] == "goal")
        assert sum(e["score_after"]) == goals                                            # iptal edilen gol skora yansimaz
        for p in e["phases"]:
            if p.get("disallowed"):
                n_dis += 1; assert p["outcome"] == "none" and p["stop"] == "offside"
    assert n_dis > 0
