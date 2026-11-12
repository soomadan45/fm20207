from datetime import timedelta
from collections import Counter
from sqlalchemy import select
from app import config, models, continental, scheduler
from app.db import SessionLocal
from tests.test_scheduler import small, user_club   # noqa: F401 (fixture)


def make(db, human_id):
    region = db.scalar(select(models.Region).where(models.Region.code == "TR"))
    top = [l for l in db.scalars(select(models.League).where(models.League.region_id == region.id)).all() if l.level == 1][0]
    others = [c.id for c in db.scalars(select(models.Club).where(models.Club.league_id == top.id)).all()][:3]
    comp = continental.create_competition(db, region, 1, top.season_start, "KSL", [human_id] + others)
    db.commit()
    return comp


def test_draw_and_schedule(small):
    h, info = user_club(small)
    with SessionLocal() as db:
        comp = make(db, info["club_id"])
        es = db.scalars(select(models.CompEntry).where(models.CompEntry.comp_id == comp.id)).all()
        assert len(es) == 32 and Counter(e.group_no for e in es) == Counter({g: 4 for g in range(8)})
        clubs = {c.id: c for c in db.scalars(select(models.Club)).all()}
        ctry = lambda cid: clubs[cid].country or "TR"
        for g in range(8):
            cs = [ctry(e.club_id) for e in es if e.group_no == g]
            assert len(set(cs)) == 4, cs                         # ayni ulkeden iki takim ayni grupta degil
        ms = db.scalars(select(models.Match).where(models.Match.comp_id == comp.id)).all()
        assert len(ms) == 8 * 12 and all(m.kind == "cont" and m.kickoff_utc.weekday() in (1, 2) for m in ms)   # UTC: carsamba 20:00 TR = 17:00 UTC
        assert sorted({m.round for m in ms}) == [2, 3, 4, 5, 6, 7]
        # katilim payi insan kulubune yazildi
        assert db.get(models.Club, info["club_id"]).balance >= 0
        e = [x for x in es if x.club_id == info["club_id"]][0]
        assert e.income > 0 and e.income <= 0.30 * config.ECON["tv_season"] + 1e-6


def test_full_tournament_runs_to_champion(small):
    h, info = user_club(small)
    with SessionLocal() as db:
        comp = make(db, info["club_id"]); cid = comp.id
        bal0 = db.get(models.Club, info["club_id"]).balance
        t = max(m.kickoff_utc for m in db.scalars(select(models.Match).where(models.Match.comp_id == cid)).all())
        for _ in range(12):
            scheduler.tick(db, t + timedelta(days=60))
            if db.get(models.Competition, cid).stage == "done": break
        comp = db.get(models.Competition, cid)
        assert comp.stage == "done" and comp.champion_id is not None
        ms = db.scalars(select(models.Match).where(models.Match.comp_id == cid)).all()
        stages = Counter(m.stage for m in ms)
        assert stages == Counter({"group": 96, "r16": 8, "qf": 4, "sf": 4, "final": 1})
        assert all(m.status == "finished" for m in ms)
        for m in ms:
            if m.stage in ("r16", "qf", "final"): assert m.state["winner"] in (m.home_id, m.away_id)
        # sampiyon finale kadar gelmis
        es = {e.club_id: e for e in db.scalars(select(models.CompEntry).where(models.CompEntry.comp_id == cid)).all()}
        assert es[comp.champion_id].reached == "done" and not es[comp.champion_id].out
        assert sum(1 for e in es.values() if not e.out) == 1
        # gelir tavani: kulup sezon gelirinin %35'i
        cap = 0.35 * (config.ECON["tv_season"] + config.ECON["gate_season"] + config.ECON["sponsor_season"]) * economy_f(db, info["club_id"])
        assert es[info["club_id"]].income <= cap + 1e-6


def economy_f(db, club_id):
    from app import economy
    return economy.level_factor(db.get(models.League, db.get(models.Club, club_id).league_id).level)


def test_api_for_user(small):
    h, info = user_club(small)
    with SessionLocal() as db:
        make(db, info["club_id"])
    j = small.get("/continental", headers=h).json()
    assert j["my_entry"]["comp_id"] and len(j["competitions"]) == 1 and len(j["competitions"][0]["groups"]) == 8
