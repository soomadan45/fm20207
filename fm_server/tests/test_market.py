from datetime import datetime, timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app import config, models, economy, market
from app.main import app
from app.db import Base, engine, SessionLocal


@pytest.fixture()
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(config, "PYRAMID_LEVELS", [1, 2, 4])
    monkeypatch.setattr(config, "LEAGUE_SIZE", 10)
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


def mk(c, email, name):
    t = c.post("/auth/register", json={"email": email, "password": "sifre12345"}).json()["token"]
    h = {"Authorization": "Bearer " + t}
    c.post("/club", json={"name": name, "region": "TR"}, headers=h)
    return h


def set_status(status):
    with SessionLocal() as db:
        for l in db.scalars(select(models.League)).all(): l.status = status
        db.commit()


def test_wage_tax_and_value_curve():
    med = 1000.0
    assert economy.wage_tax(1400, med) == 0
    assert economy.wage_tax(1800, med) == pytest.approx(0.30 * 300)
    assert economy.wage_tax(2500, med) == pytest.approx(0.30 * 500 + 0.50 * 500)
    a = {k: 10 for k in ["pas"]}  # sadece deger egrisi: guc arttikca ustel artar
    import app.generator as g
    ab = lambda v: {k: v for k in g.FOCUS["MID"]}
    v = [economy.market_value("MID", ab(x), 26, 15) for x in (8, 12, 16)]
    assert v[0] < v[1] < v[2] and v[2] / v[1] > v[1] / v[0] * 0.95


def test_new_club_finances_sane(world):
    h = mk(world, "a@x.com", "A FK")
    f = world.get("/club/finance", headers=h).json()
    assert f["balance"] >= 0 and not f["crisis"] and f["wage_tax_season"] == 0
    cs = world.get("/club/contracts", headers=h).json()["players"]
    assert all(p["wage"] > 0 and p["contract_until"] >= 2 for p in cs)


def test_auction_between_human_clubs(world):
    ha, hb = mk(world, "a@x.com", "A FK"), mk(world, "b@x.com", "B FK")
    # window kapaliyken islem yok
    pid = world.get("/club/squad", headers=ha).json()["players"][3]["id"]
    r = world.post("/market/list", json={"player_id": pid, "min_price": 100}, headers=ha)
    assert r.status_code == 409 and r.json()["detail"] == "window_closed"
    set_status("ready")
    lid = world.post("/market/list", json={"player_id": pid, "min_price": 100}, headers=ha).json()["listing_id"]
    with SessionLocal() as db:
        cb = db.scalar(select(models.Club).where(models.Club.name == "B FK")); cb.balance = 5000; ca = db.scalar(select(models.Club).where(models.Club.name == "A FK")); a0 = ca.balance
        db.commit()
    assert world.post(f"/market/listings/{lid}/bid", json={"amount": 50}, headers=hb).json()["detail"] == "bid_too_low"
    assert world.post(f"/market/listings/{lid}/bid", json={"amount": 400, "role": "rotation", "years": 2}, headers=hb).status_code == 200
    assert world.post(f"/market/listings/{lid}/bid", json={"amount": 401}, headers=ha).json()["detail"] == "own_listing"
    with SessionLocal() as db:
        L = db.get(models.Listing, lid); closes = L.closes_at
        assert market.close_due_listings(db, closes + timedelta(minutes=1)) >= 1
        db.commit()
        L = db.get(models.Listing, lid); p = db.get(models.Player, pid)
        assert L.status == "sold" and L.final_price == 400
        cb = db.scalar(select(models.Club).where(models.Club.name == "B FK")); ca = db.scalar(select(models.Club).where(models.Club.name == "A FK"))
        assert p.club_id == cb.id and p.role == "rotation" and cb.balance == 4600 and ca.balance == pytest.approx(a0 + 400)
        bonds = db.scalars(select(models.PairBond).where((models.PairBond.player_a == pid) | (models.PairBond.player_b == pid))).all()
        assert len(bonds) == len(market.squad(db, cb.id)) - 1 and all(b.value == config.BOND_START_NEW for b in bonds)
        old = db.scalars(select(models.PairBond).where(models.PairBond.club_id == ca.id, (models.PairBond.player_a == pid) | (models.PairBond.player_b == pid))).all()
        assert old == []
        kinds = {n.kind for n in db.scalars(select(models.Notification)).all()}
        assert {"auction_won", "player_sold"} <= kinds


def test_rotation_role_cheaper_and_loyalty(world):
    h = mk(world, "a@x.com", "A FK")
    with SessionLocal() as db:
        p = db.scalars(select(models.Player).where(models.Player.club_id.is_not(None))).first()
        assert economy.wage_for(p, "rotation") < economy.wage_for(p, "core")
        assert economy.wage_for(p, "core", tenure=3) < economy.wage_for(p, "core", tenure=0)
    pid = world.get("/club/squad", headers=h).json()["players"][0]["id"]
    r = world.post(f"/club/players/{pid}/renew", json={"years": 3, "role": "rotation"}, headers=h)
    assert r.status_code == 200 and r.json()["wage"] > 0


def test_release_free_agent_and_crisis(world):
    h = mk(world, "a@x.com", "A FK")
    sq = world.get("/club/squad", headers=h).json()["players"]
    pid = sq[-1]["id"]
    with SessionLocal() as db:
        c = db.scalar(select(models.Club).where(models.Club.name == "A FK")); c.balance = 1e6; db.commit()
    fee = world.post(f"/club/players/{pid}/release", headers=h).json()["fee"]
    assert fee > 0
    fa = world.get("/market/free-agents", headers=h).json()["players"]
    assert any(p["id"] == pid for p in fa)
    # kadro gk/min kurali: 16 altina inmez
    assert world.get("/club/squad", headers=h).json()["count"] == len(sq) - 1
    with SessionLocal() as db:
        c = db.scalar(select(models.Club).where(models.Club.name == "A FK")); c.balance = -5; db.commit()
    r = world.post(f"/market/free-agents/{pid}/sign", json={"role": "core", "years": 1}, headers=h)
    assert r.status_code == 409 and r.json()["detail"] == "financial_crisis"
    with SessionLocal() as db:
        c = db.scalar(select(models.Club).where(models.Club.name == "A FK")); assert economy.season_end_crisis(db, c) is not None
