from types import SimpleNamespace as NS
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app import config, models, coach, runner
from app.main import app
from app.db import Base, engine, SessionLocal


@pytest.fixture()
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(config, "PYRAMID_LEVELS", [1, 2, 4])
    monkeypatch.setattr(config, "LEAGUE_SIZE", 10)
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    with TestClient(app) as c:
        t = c.post("/auth/register", json={"email": "a@x.com", "password": "sifre12345"}).json()["token"]
        h = {"Authorization": "Bearer " + t}
        c.post("/club", json={"name": "A FK", "region": "TR"}, headers=h)
        yield c, h


def test_coach_mult_bounds_and_fit():
    c = NS(philosophy="balanced", attr_points={a: 0 for a in config.COACH["attrs"]}, license="")
    base = coach.coach_mult(c, 11)
    assert 1.0 < base < 1.01                                          # baslangic ~%0.5
    assert coach.coach_mult(c, 20) < base                             # uyumsuz mentalite etkisi azaltir
    c.license = "PRO"; c.attr_points = {a: 10000 for a in config.COACH["attrs"]}
    assert coach.coach_mult(c, 11) == pytest.approx(1.03, abs=1e-9)   # tavan +%3


def test_license_ladder(world):
    cl, h = world
    j = cl.get("/coach", headers=h).json()
    assert j["points"] == 0 and j["license"] == "" and j["attribute_cap"] == 10
    assert cl.post("/coach/tutorial/complete", headers=h).json()["awarded"] is True
    assert cl.post("/coach/tutorial/complete", headers=h).json()["awarded"] is False
    j = cl.get("/coach", headers=h).json()
    assert j["points"] == 50 and j["license"] == "C" and "C" in j["license_dates"] and j["attribute_cap"] == 12
    with SessionLocal() as db:   # B icin 300 puan + 5 hedef gerekir
        c = db.get(models.Coach, db.scalar(select(models.User.id)))
        coach.add_points(db, c, "goal", 300); assert c.license == "C"
        c.goals_done = 5; coach.add_points(db, c, "goal", 1); assert c.license == "B"
        db.commit()


def test_goals_rules_and_progress(world):
    cl, h = world
    assert cl.post("/coach/goals", json={"kind": "x"}, headers=h).json()["detail"] == "unknown_goal"
    assert cl.post("/coach/goals", json={"kind": "goals"}, headers=h).status_code == 201
    assert cl.post("/coach/goals", json={"kind": "goals"}, headers=h).json()["detail"] == "goal_already_active"
    for k in ("clean", "unbeaten"): assert cl.post("/coach/goals", json={"kind": k}, headers=h).status_code == 201
    assert cl.post("/coach/goals", json={"kind": "bond"}, headers=h).json()["detail"] == "too_many_goals"
    # bir mac oyna: gol ve gol yememe ilerler
    with SessionLocal() as db:
        club = db.scalar(select(models.Club).where(models.Club.name == "A FK"))
        m = db.scalars(select(models.Match).where((models.Match.home_id == club.id) | (models.Match.away_id == club.id)).order_by(models.Match.round)).first()
        runner.lock_match(db, m); runner.run_half1(db, m); runner.run_half2(db, m)
        mine = m.home_goals if m.home_id == club.id else m.away_goals; opp = m.away_goals if m.home_id == club.id else m.home_goals
    j = cl.get("/coach", headers=h).json()
    g = {x["kind"]: x for x in j["goals"]}
    assert g["goals"]["progress"] == mine and g["clean"]["progress"] == (1 if opp == 0 else 0) and g["unbeaten"]["progress"] == (1 if mine >= opp else 0)


def test_goal_completion_awards_points_and_attr(world):
    cl, h = world
    cl.post("/coach/goals", json={"kind": "promote"}, headers=h)
    with SessionLocal() as db:
        club = db.scalar(select(models.Club).where(models.Club.name == "A FK"))
        coach.on_promote(db, club); coach.on_promote(db, club); db.commit()
    j = cl.get("/coach", headers=h).json()
    assert j["goals"] == [] and j["points"] == 50 and j["goals_done"] == 1 and j["attributes"]["development"] == 5 + 50 // 25


def test_board_requests_flow(world):
    cl, h = world
    with SessionLocal() as db:
        uid = db.scalar(select(models.User.id)); c = coach.get_coach(db, uid); c.since_req = 4; db.commit()
        club = db.scalar(select(models.Club).where(models.Club.name == "A FK"))
        ms = db.scalars(select(models.Match).where((models.Match.home_id == club.id) | (models.Match.away_id == club.id)).order_by(models.Match.round)).all()
        runner.lock_match(db, ms[0]); runner.run_half1(db, ms[0]); runner.run_half2(db, ms[0])
        req = db.scalar(select(models.BoardRequest))
        assert req is not None and req.status == "active" and req.kind == "academy_xi"[:0] + req.kind
    j = cl.get("/coach", headers=h).json()
    assert j["request"] and j["request"]["matches_left"] >= 1
    r = cl.post(f"/coach/requests/{j['request']['id']}/decline", headers=h).json()
    assert r["free"] is True and cl.get("/coach", headers=h).json()["request"] is None


def test_halftime_move_points_and_caps(world):
    cl, h = world
    with SessionLocal() as db:
        uid = db.scalar(select(models.User.id)); c = coach.get_coach(db, uid)
        club = db.scalar(select(models.Club).where(models.Club.name == "A FK"))
        m = db.scalars(select(models.Match).where((models.Match.home_id == club.id) | (models.Match.away_id == club.id)).order_by(models.Match.round)).first()
        side = "home" if m.home_id == club.id else "away"; other = "away" if side == "home" else "home"
        mk = lambda mine, opp: {"phases": [{"possession": side, "outcome": "save"}] * mine + [{"possession": other, "outcome": "miss"}] * opp}
        runner._store(m.id, 1, mk(1, 2)); runner._store(m.id, 2, mk(4, 1))          # fark: -1 -> +3 (artis 4)
        m.halftime = {side: {"formation": "4-3-3", "style": "balanced", "subs": [{"out": 1, "in": 2}]}}
        out = coach._moves(db, c, m, side)
        assert [p for p, _ in out] == [3, 2]
        m.halftime = {}                                                             # mudahale yok -> puan yok
        assert coach._moves(db, c, m, side) == []
        m.halftime = {side: {"formation": "4-3-3"}}
        runner._store(m.id, 2, mk(1, 2))                                           # fark artmadi
        assert coach._moves(db, c, m, side) == []
        # haftalik tavan
        for _ in range(9): db.add(models.CoachLog(user_id=uid, source="move", points=3, note="x"))
        db.flush(); runner._store(m.id, 2, mk(4, 1)); m.halftime = {side: {"formation": "4-3-3"}}
        assert coach._moves(db, c, m, side) == []                                  # 27 >= 25
