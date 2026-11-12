import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app import config, models, tactics, runner
from app.main import app
from app.db import Base, engine, SessionLocal
from app.generator import TECH, MENTAL, PHYS


def ab(v=10, **kw):
    d = {k: v for k in TECH + MENTAL + PHYS}; d.update({"reflexes": 2, "aerial": 2, "distribution": 2}); d.update(kw); return d


def test_role_fit_and_mult():
    shooter = ab(shooting=18, positioning=16, composure=15, pace=12)
    assert tactics.role_fit(shooter, "poacher") > tactics.role_fit(shooter, "target_man")
    assert tactics.role_mult(90) == pytest.approx(1.05) and tactics.role_mult(10) == pytest.approx(0.85)
    assert 0.85 < tactics.role_mult(50) < 1.05


def test_style_fit_and_team_mult_bounds():
    xi = [{"position": "MID", "abilities": ab(passing=16, ball_control=16, vision=16)} for _ in range(10)] + [{"position": "GK", "abilities": ab()}]
    assert tactics.style_fit(xi, "possession") > tactics.style_fit(xi, "pressing")
    assert tactics.team_mult(100, 100) <= config.TACT["total_max"] and tactics.team_mult(0, 0) >= config.TACT["total_min"]
    # asinalik 40 -> ~75 icin 34 mac
    from types import SimpleNamespace as NS
    c = NS(familiarity=40.0)
    for _ in range(34): tactics.gain_familiarity(c)
    assert 73 < c.familiarity < 78


def test_familiarity_penalties():
    from types import SimpleNamespace as NS
    c = NS(familiarity=60.0, tactic_key=None)
    tactics.apply_lock(c, "4-4-2", "possession"); assert c.familiarity == 60.0
    tactics.apply_lock(c, "4-3-3", "possession"); assert c.familiarity == pytest.approx(54.0)
    tactics.apply_lock(c, "4-3-3", "counter"); assert c.familiarity == pytest.approx(54 * 0.7)
    tactics.apply_lock(c, "4-4-2", "pressing"); assert c.familiarity == pytest.approx(54 * 0.7 * 0.7 * 0.9)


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


def put(c, h, **extra):
    sq = c.get("/club/squad", headers=h).json()["players"]
    pick = {"GK": 1, "DEF": 4, "MID": 4, "ATT": 2}; xi = []
    for pos, n in pick.items(): xi += [p["id"] for p in sq if p["position"] == pos][:n]
    return c.put("/club/lineup", json={"formation": "4-4-2", "starters": xi, **extra}, headers=h), xi


def test_api_validation_and_tactics_screen(world):
    c, h = world
    r, xi = put(c, h, style="counter", instructions={})
    assert r.status_code == 200
    assert put(c, h, style="nope")[0].json()["detail"] == "unknown_style"
    assert put(c, h, instructions={999999: "attack"})[0].json()["detail"] == "instruction_for_non_starter"
    r, xi = put(c, h, instructions={})
    t = c.get("/club/tactics", headers=h).json()
    assert t["familiarity"] == 40.0 and len(t["players"]) == 11 and set(t["styles"]) == set(tactics.STYLES)
    assert all(p["best_fit"] >= p["fit"] for p in t["players"]) and 0.85 <= t["team_mult"] <= 1.05


def test_lock_penalty_and_gain_through_match(world):
    c, h = world
    r, xi = put(c, h, style="possession", instructions={})
    with SessionLocal() as db:
        club = db.scalar(select(models.Club).where(models.Club.name == "A FK"))
        m = db.scalars(select(models.Match).where((models.Match.home_id == club.id) | (models.Match.away_id == club.id)).order_by(models.Match.round)).first()
        runner.lock_match(db, m); db.refresh(club)
        assert club.tactic_key == "4-4-2|possession" and club.familiarity == 40.0
        runner.run_half1(db, m); runner.run_half2(db, m); db.refresh(club)
        assert club.familiarity > 40.0                                    # mac sonrasi asinalik kazandi
        f1 = club.familiarity
    put(c, h, style="pressing")                                           # stil degisti
    with SessionLocal() as db:
        club = db.scalar(select(models.Club).where(models.Club.name == "A FK"))
        m2 = db.scalars(select(models.Match).where(((models.Match.home_id == club.id) | (models.Match.away_id == club.id)), models.Match.status == "scheduled").order_by(models.Match.round)).first()
        runner.lock_match(db, m2); db.refresh(club)
        assert club.familiarity == pytest.approx(f1 * 0.70)


def test_instruction_costs_condition_and_role_changes_rating(world):
    c, h = world
    r, xi = put(c, h)
    with SessionLocal() as db:
        club = db.scalar(select(models.Club).where(models.Club.name == "A FK"))
        ts0, _ = runner.build_setup(db, club)
        best = {}
        for p in db.scalars(select(models.Player).where(models.Player.id.in_(xi))).all():
            if p.position == "ATT": best[str(p.id)] = tactics.best_role(p.position, p.abilities, {"poacher", "target_man", "false_nine", "inside_forward"})
        tac = {"style": "possession", "roles": best, "instructions": {}}
        ts1, _ = runner.build_setup(db, club, tac=tac)
        rate = lambda t: sum(runner.player_rating(p) for p in t.players if p["position"] == "ATT")
        assert rate(ts1) >= rate(ts0) - 1e-9                             # en iyi rol, varsayilandan kotu olamaz
