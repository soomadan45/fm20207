import time
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app import config, models, scheduler
from app.main import app
from app.db import Base, engine, SessionLocal

ADMIN = {"X-Admin-Key": config.ADMIN_KEY}


@pytest.fixture()
def small(tmp_path, monkeypatch):
    """Kucuk piramit: 3 seviye (1+2+4 lig), 10 takimli ligler -> testler hizli."""
    monkeypatch.setattr(config, "STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(config, "PYRAMID_LEVELS", [1, 2, 4])
    monkeypatch.setattr(config, "LEAGUE_SIZE", 10)
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


def user_club(client, email="a@b.com", name="Test FK"):
    t = client.post("/auth/register", json={"email": email, "password": "sifre12345"}).json()["token"]
    h = {"Authorization": "Bearer " + t}
    info = client.post("/club", json={"name": name, "region": "TR"}, headers=h).json()
    return h, info


def test_lock_half1_half2_timing(small):
    h, info = user_club(small)
    with SessionLocal() as db:
        m = db.scalars(select(models.Match).where(models.Match.league_id == info["league_id"], models.Match.round == 1)).first()
        k = m.kickoff_utc
        st0 = scheduler.tick(db, k - timedelta(minutes=30)); st0.pop("events")   # olay uretimi tarihe bagli rastgeledir
        assert st0 == {"locked": 0, "half1": 0, "half2": 0, "playoffs": 0, "rollovers": 0, "auctions": 0, "cont_stages": 0}
        s = scheduler.tick(db, k - timedelta(minutes=14))
        assert s["locked"] > 0 and s["half1"] == 0
        assert db.get(models.Match, m.id).status == "locked"
        s = scheduler.tick(db, k + timedelta(seconds=1))
        assert s["half1"] > 0 and db.get(models.Match, m.id).status == "halftime"
        assert scheduler.tick(db, k + timedelta(minutes=5))["half2"] == 0           # devre arasi suruyor
        s = scheduler.tick(db, k + timedelta(minutes=10))
        assert s["half2"] > 0 and db.get(models.Match, m.id).status == "finished"
        assert scheduler.tick(db, k + timedelta(minutes=11))["half1"] == 0          # idempotent
    kinds = {n["kind"] for n in small.get("/notifications", headers=h).json()["notifications"]} if True else set()
    assert {"match_soon", "halftime_window", "result"} <= kinds


def test_catch_up_after_downtime(small):
    h, info = user_club(small)
    with SessionLocal() as db:
        m = db.scalars(select(models.Match).where(models.Match.league_id == info["league_id"], models.Match.round == 3)).first()
        s = scheduler.tick(db, m.kickoff_utc + timedelta(days=2))     # sunucu gunlerce kapaliydi
        assert s["half2"] > 0
        rounds_done = {x.round for x in db.scalars(select(models.Match).where(models.Match.league_id == info["league_id"],
                                                                            models.Match.status == "finished")).all()}
        assert {1, 2, 3} <= rounds_done


def test_full_season_rollover(small):
    h, info = user_club(small)
    my_club = info["club_id"]
    with SessionLocal() as db:
        regions = db.scalars(select(models.Region)).all()
        leagues = db.scalars(select(models.League)).all()
        assert len(leagues) == 7
        last = max(m.kickoff_utc for m in db.scalars(select(models.Match)).all())
        t0 = time.time()
        stats = scheduler.tick(db, last + timedelta(hours=1))
        stats2 = scheduler.tick(db, last + timedelta(hours=2))      # play-off'lar
        assert stats["playoffs"] == 6                                # seviye 1 haric 6 lig
        po = db.scalars(select(models.Match).where(models.Match.kind == "playoff")).all()
        assert len(po) == 6
        champs = {l.id: (l.level, scheduler.ranking(db, l)[0]) for l in leagues if l.level > 1}
        top = [l for l in leagues if l.level == 1][0]
        bottom4 = scheduler.ranking(db, top)[-4:]
        end = max(l.season_start for l in leagues) + timedelta(weeks=config.SEASON_WEEKS)
        # play-off'lar henuz oynanmadiysa gecis olmaz
        scheduler.tick(db, max(m.kickoff_utc for m in po) + timedelta(hours=1))
        scheduler.tick(db, end + timedelta(days=1))
        for l in db.scalars(select(models.League).where(models.League.name != "Dis Ulkeler")).all():
            assert l.season == 2, (l.name, l.season, l.status)
            n = len(db.scalars(select(models.Club).where(models.Club.league_id == l.id)).all())
            assert n == 10
        # sampiyonlar bir ust seviyeye yukseldi, ust ligin son 4'u (korumasizlar) bir alt seviyeye dustu
        for lid, (lvl, cid) in champs.items():
            assert db.get(models.League, db.get(models.Club, cid).league_id).level == lvl - 1
        for cid in bottom4:
            c = db.get(models.Club, cid)
            assert db.get(models.League, c.league_id).level == 2
        # fikstur ve puan durumu yenilendi
        for l in db.scalars(select(models.League).where(models.League.name != "Dis Ulkeler")).all():
            assert len(db.scalars(select(models.Match).where(models.Match.league_id == l.id, models.Match.season == 2, models.Match.kind == "league")).all()) == 90
            st = db.scalars(select(models.Standing).where(models.Standing.league_id == l.id, models.Standing.season == 2)).all()
            assert len(st) == 10 and all(s.points == 0 for s in st)
        # ilk sezon koruma: kullanici kulubu dusmedi, koruma kalkti
        club = db.get(models.Club, my_club)
        assert club.relegation_protected is False
        lg = db.get(models.League, club.league_id)
        assert lg.level in (2, 3)                                     # alt seviyede kaldi veya yukseldi (dusmez)
        assert db.get(models.User, club.owner_id) is not None
        ages = [p.age for p in db.scalars(select(models.Player).where(models.Player.club_id == my_club)).all()]
        assert min(ages) >= 18                                         # yas atladi
        n_end = [n for n in small.get("/notifications", headers=h).json()["notifications"] if n["kind"] == "season_end"]
        assert len(n_end) == 1
        pl = n_end[0]["payload"]
        assert pl["pos"] >= 1 and pl["n"] == 10 and pl["champion"] and pl["won"] + pl["drawn"] + pl["lost"] > 0
        print("sezon suresi (sim):", round(time.time() - t0, 1), "sn")


def test_unauthorised_tick(small):
    assert small.post("/admin/tick").status_code == 403
    assert small.post("/admin/tick", headers=ADMIN).status_code == 200
