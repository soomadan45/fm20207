import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db import Base, engine


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


def auth(client, email="a@b.com"):
    r = client.post("/auth/register", json={"email": email, "password": "sifre12345"})
    assert r.status_code == 201
    return {"Authorization": "Bearer " + r.json()["token"]}


def club(client, h, name="Test FK", region="TR"):
    r = client.post("/club", json={"name": name, "region": region}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_register_login_and_duplicates(client):
    auth(client)
    assert client.post("/auth/register", json={"email": "a@b.com", "password": "sifre12345"}).status_code == 409
    assert client.post("/auth/login", json={"email": "a@b.com", "password": "yanlis"}).status_code == 401
    r = client.post("/auth/login", json={"email": "a@b.com", "password": "sifre12345"})
    assert r.status_code == 200 and r.json()["token"]
    assert client.post("/auth/register", json={"email": "kotu", "password": "sifre12345"}).status_code == 422
    assert client.post("/auth/register", json={"email": "c@d.com", "password": "kisa"}).status_code == 422


def test_requires_auth(client):
    assert client.get("/me").status_code == 401
    assert client.get("/club/squad", headers={"Authorization": "Bearer xyz"}).status_code == 401


def test_club_creation_squad_and_bonds(client):
    h = auth(client)
    info = club(client, h)
    assert info["relegation_protected"] is True
    assert client.post("/club", json={"name": "Ikinci", "region": "TR"}, headers=h).status_code == 409
    sq = client.get("/club/squad", headers=h).json()
    assert sq["count"] == 22
    pos = [p["position"] for p in sq["players"]]
    assert (pos.count("GK"), pos.count("DEF"), pos.count("MID"), pos.count("ATT")) == (2, 7, 7, 6)
    assert all("potential" not in p for p in sq["players"])          # gizli bilgi sizmaz
    assert all(len(p["abilities"]) == 18 and len(p["personality"]) == 5 for p in sq["players"])
    b = client.get("/club/bonds", headers=h).json()
    assert b["pairs"] == 231 and b["average"] == 45.0


def test_league_structure_fixtures_standings(client):
    h = auth(client)
    info = club(client, h)
    st = client.get(f"/league/{info['league_id']}/standings", headers=h).json()
    assert len(st["table"]) == 18 and all(r["points"] == 0 for r in st["table"])
    fx = client.get(f"/league/{info['league_id']}/fixtures", headers=h).json()
    assert fx["count"] == 306                                        # 34 hafta x 9 mac
    r1 = client.get(f"/league/{info['league_id']}/fixtures?round=1", headers=h).json()
    assert r1["count"] == 9
    teams = {m["home_id"] for m in r1["matches"]} | {m["away_id"] for m in r1["matches"]}
    assert len(teams) == 18                                          # her takim her hafta tam bir mac
    me = info["league_id"]
    # her takim 34 mac: 17 ev, 17 deplasman
    from collections import Counter
    h_cnt = Counter(m["home_id"] for m in fx["matches"]); a_cnt = Counter(m["away_id"] for m in fx["matches"])
    assert set(h_cnt.values()) == {17} and set(a_cnt.values()) == {17}


def test_two_users_go_to_different_leagues_or_free_clubs(client):
    h1, h2 = auth(client, "a@b.com"), auth(client, "c@d.com")
    c1, c2 = club(client, h1, "Bir"), club(client, h2, "Iki")
    assert c1["club_id"] != c2["club_id"]


def test_second_region_english(client):
    h = auth(client)
    info = club(client, h, region="EN")
    assert info["league_id"]
    assert client.post("/club", json={"name": "Xx", "region": "ZZ"}, headers=auth(client, "z@z.com")).status_code == 422


def _valid_lineup(client, h, formation="4-4-2"):
    ps = client.get("/club/squad", headers=h).json()["players"]
    by = {k: [p["id"] for p in ps if p["position"] == k] for k in ("GK", "DEF", "MID", "ATT")}
    d, m, a = {"4-4-2": (4, 4, 2), "4-3-3": (4, 3, 3)}[formation]
    return by["GK"][:1] + by["DEF"][:d] + by["MID"][:m] + by["ATT"][:a], by


def test_lineup_valid_and_invalid(client):
    h = auth(client); club(client, h)
    starters, by = _valid_lineup(client, h)
    ok = client.put("/club/lineup", json={"formation": "4-4-2", "starters": starters, "roles": {starters[10]: "poacher"},
                                          "commands": [{"condition": "conceded", "action": "attack"}]}, headers=h)
    assert ok.status_code == 200, ok.text
    got = client.get("/club/lineup", headers=h).json()
    assert got["starters"] == starters and len(got["commands"]) == 1
    # yanlis formasyon-pozisyon uyumu
    assert client.put("/club/lineup", json={"formation": "4-3-3", "starters": starters}, headers=h).status_code == 422
    # 10 oyuncu
    assert client.put("/club/lineup", json={"formation": "4-4-2", "starters": starters[:10]}, headers=h).status_code == 422
    # tekrar eden oyuncu
    dup = starters[:10] + [starters[0]]
    assert client.put("/club/lineup", json={"formation": "4-4-2", "starters": dup}, headers=h).status_code == 422
    # pozisyona uymayan rol
    assert client.put("/club/lineup", json={"formation": "4-4-2", "starters": starters, "roles": {starters[0]: "poacher"}},
                      headers=h).status_code == 422
    # 6 on komut
    cmds = [{"condition": "conceded", "action": "attack"}] * 6
    assert client.put("/club/lineup", json={"formation": "4-4-2", "starters": starters, "commands": cmds},
                      headers=h).status_code == 422
    # gecersiz komut
    assert client.put("/club/lineup", json={"formation": "4-4-2", "starters": starters,
                                            "commands": [{"condition": "x", "action": "attack"}]}, headers=h).status_code == 422


def test_cannot_use_other_clubs_players(client):
    h1, h2 = auth(client, "a@b.com"), auth(client, "c@d.com")
    club(client, h1, "Bir"); club(client, h2, "Iki")
    s1, _ = _valid_lineup(client, h1)
    assert client.put("/club/lineup", json={"formation": "4-4-2", "starters": s1}, headers=h2).status_code == 422


def test_club_life_chat_and_leaderboard(client):
    h1, h2 = auth(client, "a@b.com"), auth(client, "c@d.com")
    c1, c2 = club(client, h1, "Bir FK"), club(client, h2, "Iki FK")
    v = client.get("/club/life", headers=h1).json()
    assert v["fans"]["satisfaction"] == 50 and v["ticket"] == "normal" and v["captain"] and v["candidates"] and v["online"]
    assert client.put("/club/ticket", json={"ticket": "zzz"}, headers=h1).status_code == 422
    assert client.put("/club/ticket", json={"ticket": "high"}, headers=h1).json()["ticket"] == "high"
    pid = v["candidates"][-1]["id"]
    assert client.put("/club/captain", json={"player_id": pid}, headers=h1).json()["captain"]["id"] == pid
    assert client.put("/club/captain", json={"player_id": 99999999}, headers=h1).status_code == 422
    # sohbet: yalniz kendi liginde
    lid = c1["league_id"] if "league_id" in c1 else client.get("/club", headers=h1).json()["league_id"]
    assert client.post(f"/league/{lid}/chat", json={"text": "Merhaba lig!"}, headers=h1).status_code == 201
    assert client.post(f"/league/{lid}/chat", json={"text": "hemen bir daha"}, headers=h1).status_code == 429
    assert client.post(f"/league/{lid}/chat", json={"text": "bak http://x.com"}, headers=h2).status_code in (422, 403)
    msgs = client.get(f"/league/{lid}/chat", headers=h1).json()["messages"]
    assert msgs and msgs[-1]["text"] == "Merhaba lig!" and msgs[-1]["mine"]
    assert client.get(f"/league/{lid + 999}/chat", headers=h1).status_code == 403
    # liderlik
    r = client.get("/leaderboard?kind=success", headers=h1).json()
    assert r["available"] and {x["club"] for x in r["rows"]} == {"Bir FK", "Iki FK"} and any(x["mine"] for x in r["rows"])
    assert client.get("/leaderboard?kind=zzz", headers=h1).status_code == 422
    for k in ("winrate", "cash", "fans"): assert client.get(f"/leaderboard?kind={k}", headers=h1).status_code == 200


def test_direct_messages(client):
    import time
    h1, h2 = auth(client, "dm1@b.com"), auth(client, "dm2@d.com")
    a_, b_ = club(client, h1, "Bir FK"), club(client, h2, "Iki FK")
    assert client.get("/dm/contacts", headers=h1).json()["contacts"] == [] or a_["league_id"] == b_["league_id"]   # farkli lig: kisi listesi bos
    from app.db import SessionLocal
    from app import models
    with SessionLocal() as db:   # ayni lige tasi
        db.get(models.Club, b_["club_id"]).league_id = a_["league_id"]; db.commit()
    cid2 = client.get("/dm/contacts", headers=h1).json()["contacts"][0]["club_id"]
    cid1 = client.get("/dm/contacts", headers=h2).json()["contacts"][0]["club_id"]
    assert client.post(f"/dm/{cid2}", json={"text": "bak http://x.com"}, headers=h1).status_code == 422
    assert client.post(f"/dm/{cid2}", json={"text": "Merhaba, takas düşünür müsün?"}, headers=h1).status_code == 201
    inbox = client.get("/dm", headers=h2).json()
    assert inbox["unread"] == 1 and inbox["conversations"][0]["club"] == "Bir FK"
    th = client.get(f"/dm/{cid1}", headers=h2).json()
    assert th["messages"][-1]["text"].startswith("Merhaba") and not th["messages"][-1]["mine"]
    assert client.get("/dm", headers=h2).json()["unread"] == 0
    # kendine / var olmayan
    assert client.post("/dm/999999", json={"text": "x"}, headers=h1).status_code == 404
    # sikayet -> gizle + engelle
    mid = th["messages"][-1]["id"]
    assert client.post(f"/dm/message/{mid}/report", headers=h2).status_code == 201
    time.sleep(2.1)
    assert client.post(f"/dm/{cid2}", json={"text": "tekrar"}, headers=h1).status_code == 403
    assert client.get(f"/dm/{cid1}", headers=h2).json()["blocked"] is True
    assert client.post(f"/dm/{cid1}/block", json={"on": False}, headers=h2).json()["blocked"] is False
    time.sleep(2.1)
    assert client.post(f"/dm/{cid2}", json={"text": "tekrar"}, headers=h1).status_code == 201


def test_trade_offers(client):
    from app.db import SessionLocal
    from app import models, market
    h1, h2 = auth(client, "t1@b.com"), auth(client, "t2@d.com")
    a_, b_ = club(client, h1, "Bir FK"), club(client, h2, "Iki FK")
    with SessionLocal() as db:
        db.get(models.Club, b_["club_id"]).league_id = a_["league_id"]
        lg = db.get(models.League, a_["league_id"]); lg.status = "ready"; db.commit()
    c1, c2 = a_["club_id"], b_["club_id"]
    mine = client.get("/club/squad", headers=h1).json()["players"]
    theirs = client.get(f"/trades/club/{c2}/players", headers=h1).json()["players"]
    give = [p for p in mine if p["position"] == "MID"][0]["id"]; want = [p for p in theirs if p["position"] == "MID"][0]["id"]
    assert client.post(f"/trades/club/{c2}", json={"want_id": give}, headers=h1).status_code == 409          # kendi oyuncusu istenemez
    r = client.post(f"/trades/club/{c2}", json={"want_id": want, "give_id": give, "cash": 10}, headers=h1)
    assert r.status_code == 201, r.text
    assert client.post(f"/trades/club/{c2}", json={"want_id": want}, headers=h1).json()["detail"] == "already_offered"
    inc = client.get("/trades", headers=h2).json()["offers"][0]
    assert inc["incoming"] and inc["club"] == "Bir FK" and inc["cash"] == 10 and inc["want"]["id"] == want
    assert client.post(f"/trades/{inc['id']}/accept", headers=h1).status_code in (404, 409)                  # teklif sahibi kabul edemez
    b1 = client.get("/club/finance", headers=h1).json()["balance"]
    assert client.post(f"/trades/{inc['id']}/accept", headers=h2).status_code == 200
    with SessionLocal() as db:
        assert db.get(models.Player, want).club_id == c1 and db.get(models.Player, give).club_id == c2
    assert abs(client.get("/club/finance", headers=h1).json()["balance"] - (b1 - 10)) < 0.01
    assert client.post(f"/trades/{inc['id']}/accept", headers=h2).status_code == 409                          # kapali teklif
    # red + iptal
    mine = client.get("/club/squad", headers=h1).json()["players"]
    r2 = client.post(f"/trades/club/{c2}", json={"want_id": give}, headers=h1)       # give artik onlarin degil: kendi eski oyuncusu -> istenebilir
    assert r2.status_code == 201
    tid = r2.json()["id"]
    assert client.post(f"/trades/{tid}/decline", headers=h2).status_code == 200
    assert client.get("/trades", headers=h1).json()["offers"][0]["status"] == "declined"


def test_dressing_network(client):
    h = auth(client, "dr@b.com"); club(client, h, "Bir FK")
    n = client.get("/club/network", headers=h).json()
    assert len(n["nodes"]) >= 16 and n["tips"] and n["thresholds"]["group"] == 55
    ids = {x["id"] for x in n["nodes"]}
    assert all(e["a"] in ids and e["b"] in ids and e["v"] >= 35 for e in n["edges"])
    assert all(len(g) >= 2 for g in n["groups"])
