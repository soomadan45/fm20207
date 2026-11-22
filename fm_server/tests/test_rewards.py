from test_offline import sp, new_game   # noqa


def test_goals_daily_claim_once(sp):
    h = new_game(sp)
    g = sp.get("/club/goals", headers=h).json()
    assert g["daily"]["claimed"] is False and g["daily"]["reward"] > 0 and g["ready"] >= 1
    b0 = sp.get("/club/finance", headers=h).json()["balance"]
    r = sp.post("/club/goals/claim", headers=h, json={"key": "daily"}); assert r.status_code == 200
    amt = r.json()["amount"]; assert amt == g["daily"]["reward"]
    assert abs(sp.get("/club/finance", headers=h).json()["balance"] - (b0 + amt)) < 0.5
    assert sp.post("/club/goals/claim", headers=h, json={"key": "daily"}).status_code == 409      # ikinci kez alınamaz
    g2 = sp.get("/club/goals", headers=h).json(); assert g2["daily"]["claimed"] and g2["daily"]["streak"] == 1
    assert sp.post("/club/goals/claim", headers=h, json={"key": "yok"}).status_code == 409
    assert sp.post("/club/goals/claim", headers=h, json={"key": "a_win50"}).status_code == 409    # koşul sağlanmadan alınamaz
    assert sp.post("/club/goals/claim", headers=h, json={"key": "m_win"}).status_code == 409


def test_watchlist_and_missions(sp):
    h = new_game(sp)
    fa = sp.get("/market/loans", headers=h).json()["candidates"]
    ids = [p["id"] for p in fa[:3]]
    for i in ids: assert sp.post(f"/club/watchlist/{i}", headers=h).status_code == 200
    assert sp.post(f"/club/watchlist/{ids[0]}", headers=h).status_code == 200                     # tekrar eklemek zararsız
    w = sp.get("/club/watchlist", headers=h).json()["players"]; assert {p["id"] for p in w} == set(ids) and all("potential" not in p for p in w)
    own = sp.get("/club/squad", headers=h).json()
    own_id = (own["players"] if isinstance(own, dict) else own)[0]["id"]
    assert sp.post(f"/club/watchlist/{own_id}", headers=h).status_code == 409                     # kendi oyuncusu eklenemez
    g = sp.get("/club/goals", headers=h).json(); m = {x["key"]: x for x in g["missions"]}
    assert m["m_watch"]["ready"] is True
    assert sp.post("/club/goals/claim", headers=h, json={"key": "m_watch"}).status_code == 200
    assert sp.post("/club/goals/claim", headers=h, json={"key": "m_watch"}).status_code == 409
    assert sp.delete(f"/club/watchlist/{ids[0]}", headers=h).status_code == 200
    assert len(sp.get("/club/watchlist", headers=h).json()["players"]) == 2
