import importlib
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app import config, models, ratelimit
from app.main import app
from app.db import Base, engine, SessionLocal


@pytest.fixture(autouse=True)
def fresh():
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    ratelimit.clear_all()
    yield


def test_prod_guard(monkeypatch):
    monkeypatch.setattr(config, "ENV", "prod")
    with pytest.raises(RuntimeError):
        config.check_production()
    monkeypatch.setattr(config, "SECRET_KEY", "x" * 40)
    monkeypatch.setattr(config, "ADMIN_KEY", "y" * 20)
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql+psycopg://u:p@h/db")
    config.check_production()


def test_health_and_pages():
    c = TestClient(app)
    assert c.get("/healthz").json()["ok"] is True
    assert "Gizlilik" in c.get("/privacy").text
    assert "Delete" in c.get("/delete-account").text
    assert "contact" in c.get("/privacy-meta").json()


def test_rate_limit():
    ratelimit.clear_all()
    c = TestClient(app)
    c.post("/auth/register", json={"email": "rl@x.com", "password": "Sifre1234", "language": "tr"})
    codes = [c.post("/auth/login", json={"email": "rl@x.com", "password": "yanlis"}).status_code for _ in range(10)]
    assert codes[:8] == [401] * 8 and codes[8] == 429
    ratelimit.clear_all()
    assert c.post("/auth/login", json={"email": "rl@x.com", "password": "Sifre1234"}).status_code == 200


def test_delete_account():
    ratelimit.clear_all()
    c = TestClient(app)
    r = c.post("/auth/register", json={"email": "del@x.com", "password": "Sifre1234", "language": "tr"})
    h = {"Authorization": "Bearer " + r.json()["token"]}
    assert c.post("/club", json={"name": "Silinecek FK", "region": "TR"}, headers=h).status_code == 201
    c.post("/me/device", json={"token": "tok-del-1", "platform": "android"}, headers=h)
    assert c.request("DELETE", "/me", json={"password": "yanlis"}, headers=h).status_code == 403
    assert c.request("DELETE", "/me", json={"password": "Sifre1234"}, headers=h).json()["deleted"] is True
    assert c.get("/me", headers=h).status_code == 401
    with SessionLocal() as db:
        assert db.scalar(select(models.User).where(models.User.email == "del@x.com")) is None
        club = db.scalar(select(models.Club).where(models.Club.name == "Silinecek FK"))
        assert club is not None and club.owner_id is None
        assert db.scalar(select(models.DeviceToken).where(models.DeviceToken.token == "tok-del-1")) is None


def test_standings_zones():
    c = TestClient(app)
    r = c.post("/auth/register", json={"email": "z@x.com", "password": "Sifre1234", "language": "tr"})
    h = {"Authorization": "Bearer " + r.json()["token"]}
    club = c.post("/club", json={"name": "Zon FK", "region": "TR"}, headers=h).json()
    lid = c.get("/club", headers=h).json()["league_id"]
    st = c.get(f"/league/{lid}/standings", headers=h).json()
    z = st["zones"]
    assert st["level"] >= 1 and len(st["table"]) >= 16
    if st["level"] > 1:
        assert z["promote"] == [1] and z["playoff"] == [2, 3]


def test_next_opponent():
    c = TestClient(app)
    r = c.post("/auth/register", json={"email": "no@x.com", "password": "Sifre1234", "language": "tr"})
    h = {"Authorization": "Bearer " + r.json()["token"]}
    c.post("/club", json={"name": "Rakip Arar FK", "region": "TR"}, headers=h)
    j = c.get("/club/next-opponent", headers=h).json()
    assert j["match"]["round"] == 1 and j["opponent"]["name"]
    assert 1 <= j["opponent"]["pos"] <= 18 and j["me"]["power"] > 0 and j["opponent"]["power"] > 0
