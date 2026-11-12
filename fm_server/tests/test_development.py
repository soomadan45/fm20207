import random
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app import config, models, development as d, scheduler
from app.generator import TECH, MENTAL, PHYS
from app.main import app
from app.db import Base, engine, SessionLocal


def avg(ab, names): return sum(ab[n] for n in names) / len(names)


def life(pot, start, minutes, focus="balanced", seed=0, until=36):
    rng = random.Random(seed); ab = {n: start for n in TECH + MENTAL + PHYS}
    ab.update({"reflexes": 2, "aerial": 2, "distribution": 2}); res = {}
    for age in range(16, until):
        res[age] = ab
        ab = d.develop_ability_map(rng, ab, {"football_mentality": 10}, age, pot, minutes, focus, 1, "MID")
    return res


def test_age_curve_and_potential_cap():
    r = life(15, 7, 1500)
    assert avg(r[25], TECH) > avg(r[19], TECH) + 3                      # genc gelisir
    assert all(v <= 15 + 1 for v in r[28].values() if True) or max(r[28].values()) <= 16
    assert avg(r[33], PHYS) < avg(r[26], PHYS) - 2                     # fizik erken duser
    assert avg(r[33], MENTAL) > avg(r[33], PHYS)                       # zihin gec duser


def test_playing_time_and_focus_matter():
    played, bench = life(15, 7, 1500), life(15, 7, 300)
    assert avg(played[22], TECH) > avg(bench[22], TECH) + 1.5          # yedekte oturan genc yavas
    tech, bal = life(15, 7, 1500, "technical"), life(15, 7, 1500)
    assert avg(tech[22], TECH) > avg(bal[22], TECH) + 0.5
    assert avg(tech[22], PHYS) <= avg(bal[22], PHYS)                  # odak olmayan grup geride kalir


def test_youth_potential_hint_narrows():
    y = models.Youth(id=5, club_id=1, name="x", age=16, position="MID", abilities={}, personality={}, potential=14, info=40)
    lo, hi = d.potential_hint(y); assert lo <= 14 <= hi
    w0 = hi - lo; y.info = 100; lo, hi = d.potential_hint(y)
    assert lo == hi == 14 and w0 > 0


@pytest.fixture()
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(config, "PYRAMID_LEVELS", [1, 2, 4])
    monkeypatch.setattr(config, "LEAGUE_SIZE", 10)
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


def mk(c):
    t = c.post("/auth/register", json={"email": "a@x.com", "password": "sifre12345"}).json()["token"]
    h = {"Authorization": "Bearer " + t}
    c.post("/club", json={"name": "A FK", "region": "TR"}, headers=h)
    return h


def test_academy_flow(world):
    h = mk(world)
    a = world.get("/club/academy", headers=h).json()
    assert a["level"] == 1 and len(a["youth"]) == config.DEV["initial_youth"] and all(y["age"] == 16 for y in a["youth"])
    assert "potential" not in a["youth"][0]
    # terfi: 16 yasinda olmaz
    assert world.post(f"/club/academy/{a['youth'][0]['id']}/promote", headers=h).json()["detail"] == "age_not_eligible"
    # yukseltme parasi
    with SessionLocal() as db:
        c = db.scalar(select(models.Club).where(models.Club.name == "A FK")); c.balance = 100; db.commit()
    assert world.post("/club/academy/upgrade", headers=h).json()["detail"] == "insufficient_funds"
    with SessionLocal() as db:
        c = db.scalar(select(models.Club).where(models.Club.name == "A FK")); c.balance = 10000; db.commit()
    assert world.post("/club/academy/upgrade", headers=h).json()["level"] == 2
    assert world.put("/club/training", json={"focus": "technical"}, headers=h).json()["focus"] == "technical"
    assert world.put("/club/training", json={"focus": "magic"}, headers=h).status_code == 422
    # sezon sonu: gelisim + yas + yeni aday; 17 yasa gelenler terfi edebilir
    with SessionLocal() as db:
        cl = db.scalar(select(models.Club).where(models.Club.name == "A FK"))
        d.run_season_development(db, [cl], 1); d._develop_youth  # gelisim calisir
        db.commit()
    a2 = world.get("/club/academy", headers=h).json()
    assert all(y["age"] == 17 for y in a2["youth"]) and all(y["can_promote"] for y in a2["youth"])
    yid = a2["youth"][0]["id"]
    sq0 = world.get("/club/squad", headers=h).json()["count"]
    assert world.post(f"/club/academy/{yid}/promote", headers=h).status_code == 200
    assert world.get("/club/squad", headers=h).json()["count"] == sq0 + 1
    with SessionLocal() as db:
        p = db.scalars(select(models.Player).where(models.Player.origin == "academy")).first()
        bonds = db.scalars(select(models.PairBond).where((models.PairBond.player_a == p.id) | (models.PairBond.player_b == p.id))).all()
        assert bonds and all(b.value == config.DEV["bond_start_academy"] for b in bonds)


def test_age_out_to_free_agents_and_homegrown_bonus(world):
    h = mk(world)
    with SessionLocal() as db:
        cl = db.scalar(select(models.Club).where(models.Club.name == "A FK"))
        for y in db.scalars(select(models.Youth).where(models.Youth.club_id == cl.id)).all(): y.age = 20
        db.commit()
        assert d.process_age_outs(db, cl) == config.DEV["initial_youth"]
        db.commit()
        assert len(db.scalars(select(models.Player).where(models.Player.club_id.is_(None), models.Player.origin == "academy")).all()) == config.DEV["initial_youth"]
        from app.runner import _pdict
        from app.engine import player_rating
        p = db.scalars(select(models.Player).where(models.Player.club_id == cl.id)).first()
        base = player_rating(_pdict(p)); p.origin = "academy"
        assert player_rating(_pdict(p)) == pytest.approx(base * 1.04)
