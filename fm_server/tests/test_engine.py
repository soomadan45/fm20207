import statistics, json, os, time
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db import Base, engine
from app import config
from app.engine import TeamSetup, play_half
from app.generator import make_squad

ADMIN = {"X-Admin-Key": config.ADMIN_KEY}


def team(seed, name, power=60.0, formation="4-4-2"):
    sq = make_squad(seed, config.SQUAD, power)
    for i, p in enumerate(sq):
        p["id"] = seed * 100 + i; p["condition"] = 100
    pick = [p for p in sq if p["position"] == "GK"][:1] + [p for p in sq if p["position"] == "DEF"][:4] + \
           [p for p in sq if p["position"] == "MID"][:4] + [p for p in sq if p["position"] == "ATT"][:2]
    return TeamSetup(seed, name, formation, pick)


def test_deterministic_same_seed():
    a, b = team(1, "A"), team(2, "B")
    assert play_half(a, b, 1, 42) == play_half(a, b, 1, 42)
    assert play_half(a, b, 1, 42) != play_half(a, b, 1, 43)


def test_event_file_structure_and_bounds():
    a, b = team(1, "A"), team(2, "B")
    h1 = play_half(a, b, 1, 7)
    assert len(h1["phases"]) == 15 and h1["duration_s"] == 360
    goals = sum(1 for p in h1["phases"] if p["outcome"] == "goal")
    assert goals == sum(h1["score_after"])
    last_t = 0
    for ph in h1["phases"]:
        for kf in ph["keyframes"]:
            assert kf["t"] >= last_t; last_t = kf["t"]
            assert 0 <= kf["ball"][0] <= 105 and 0 <= kf["ball"][1] <= 68
            assert len(kf["home"]) == 11 and len(kf["away"]) == 11
            for _, x, y in kf["home"] + kf["away"]:
                assert 0 <= x <= 105 and 0 <= y <= 68
    h2 = play_half(a, b, 2, 7, score=tuple(h1["score_after"]))
    assert h2["score_after"][0] >= h1["score_after"][0] and h2["score_after"][1] >= h1["score_after"][1]


def test_calibration_matches_phase0_targets():
    goals = []; hw = dr = 0; N = 600
    for s in range(N):
        a, b = team(s * 2 + 1, "A"), team(s * 2 + 2, "B")
        h1 = play_half(a, b, 1, s); h2 = play_half(a, b, 2, s, score=tuple(h1["score_after"]))
        sc = h2["score_after"]; goals.append(sum(sc)); hw += sc[0] > sc[1]; dr += sc[0] == sc[1]
    assert 2.4 <= statistics.mean(goals) <= 2.95
    assert 0.38 <= hw / N <= 0.50 and 0.20 <= dr / N <= 0.30


def test_stronger_team_wins_more():
    w = 0; N = 300
    for s in range(N):
        a, b = team(s * 2 + 1, "S", 66.0), team(s * 2 + 2, "W", 54.0)
        h1 = play_half(a, b, 1, s); h2 = play_half(a, b, 2, s, score=tuple(h1["score_after"]))
        w += h2["score_after"][0] > h2["score_after"][1]
    assert w / N > 0.5


def test_bond_multiplier_matters():
    a1, a2, b = team(1, "A"), team(1, "A"), team(2, "B")
    a1.bond_avg, a2.bond_avg = 90.0, 10.0
    g1 = g2 = 0
    for s in range(400):
        r1 = play_half(a1, b, 1, s); r2 = play_half(a2, b, 1, s)
        g1 += r1["score_after"][0] - r1["score_after"][1]; g2 += r2["score_after"][0] - r2["score_after"][1]
    assert g1 > g2


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STORAGE_DIR", str(tmp_path))
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


def setup_user(client):
    t = client.post("/auth/register", json={"email": "a@b.com", "password": "sifre12345"}).json()["token"]
    h = {"Authorization": "Bearer " + t}
    info = client.post("/club", json={"name": "Test FK", "region": "TR"}, headers=h).json()
    return h, info


def test_full_round_updates_standings_bonds_and_files(client):
    h, info = setup_user(client)
    lid = info["league_id"]
    t0 = time.time()
    r = client.post(f"/admin/leagues/{lid}/rounds/1/run", headers=ADMIN)
    assert r.status_code == 200 and len(r.json()["matches"]) == 9
    assert time.time() - t0 < 30
    st = client.get(f"/league/{lid}/standings", headers=h).json()["table"]
    assert all(row["played"] == 1 for row in st)
    assert sum(row["gf"] for row in st) == sum(row["ga"] for row in st)
    assert sum(row["won"] for row in st) == sum(row["lost"] for row in st)
    fx = client.get(f"/league/{lid}/fixtures?round=1", headers=h).json()["matches"]
    assert all(m["status"] == "finished" and m["home_goals"] is not None for m in fx)
    mid = next(m["id"] for m in fx if info["club_id"] in (m["home_id"], m["away_id"]))
    e1 = client.get(f"/matches/{mid}/events/1", headers=h)
    e2 = client.get(f"/matches/{mid}/events/2", headers=h)
    assert e1.status_code == 200 and e2.status_code == 200 and len(e1.json()["phases"]) == 15
    # baglar degisti: oynayan ciftler artti, oynamayanlar azaldi
    b = client.get("/club/bonds", headers=h).json()
    vals = {round(x["value"], 1) for x in b["bonds"]}
    assert max(vals) > 45.0 and min(vals) < 45.0
    # kondisyon dustu mu
    sq = client.get("/club/squad", headers=h).json()["players"]
    assert min(p["condition"] for p in sq) == 98.0   # 100 - 9 + 7


def test_halftime_changes_applied_and_status_flow(client):
    h, info = setup_user(client)
    lid = info["league_id"]
    fx = client.get(f"/league/{lid}/fixtures?round=1", headers=h).json()["matches"]
    m = next(m for m in fx if info["club_id"] in (m["home_id"], m["away_id"]))
    mid = m["id"]
    assert client.put(f"/matches/{mid}/halftime", json={"style": "attack"}, headers=h).status_code == 409   # henuz devre arasi degil
    assert client.post(f"/admin/matches/{mid}/half2", headers=ADMIN).status_code == 409
    assert client.post(f"/admin/matches/{mid}/half1", headers=ADMIN).status_code == 200
    assert client.get(f"/matches/{mid}/events/2", headers=h).status_code == 404
    sq = client.get("/club/squad", headers=h).json()["players"]
    bench = [p["id"] for p in sq if p["position"] == "ATT"][-1]
    out = [p["id"] for p in sq if p["position"] == "ATT"][0]
    ok = client.put(f"/matches/{mid}/halftime", json={"style": "attack", "subs": [{"out": out, "in": bench}]}, headers=h)
    assert ok.status_code == 200
    assert client.put(f"/matches/{mid}/halftime", json={"style": "x"}, headers=h).status_code == 422
    assert client.put(f"/matches/{mid}/halftime", json={"style": "attack", "subs": [{}] * 4}, headers=h).status_code == 422
    assert client.post(f"/admin/matches/{mid}/half2", headers=ADMIN).status_code == 200
    assert client.post(f"/admin/matches/{mid}/half2", headers=ADMIN).status_code == 409
    assert client.post(f"/admin/matches/{mid}/half1", headers=ADMIN).status_code == 409


def test_admin_requires_key(client):
    setup_user(client)
    assert client.post("/admin/matches/1/half1").status_code == 403


def test_135_matches_speed(client):
    """Hedef (bolum 14.7): 135 mac 2 dakikadan kisa. Burada 1 lig x 1 hafta = 9 mac, 15 lig = 135."""
    h, info = setup_user(client)
    t0 = time.time()
    n = 0
    for lg in range(1, 16):
        for m in client.get(f"/league/{lg}/fixtures?round=2", headers=h).json()["matches"]:
            pass
        r = client.post(f"/admin/leagues/{lg}/rounds/2/run", headers=ADMIN)
        assert r.status_code == 200
        n += len(r.json()["matches"])
    assert n == 135
    elapsed = time.time() - t0
    print("135 mac suresi:", round(elapsed, 1), "sn")
    assert elapsed < 120
