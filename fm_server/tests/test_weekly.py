from test_offline import sp, new_game   # noqa
from app import rewards


def test_weekly_event(sp, monkeypatch):
    monkeypatch.setattr(rewards, "theme_for", lambda wk: 2)                 # Transfer haftası (izleme listesi görevi)
    h = new_game(sp)
    g = sp.get("/club/goals", headers=h).json()["weekly"]
    assert g["theme"] == "Transfer haftası" and len(g["items"]) == 4 and g["ends_at"].endswith("Z")
    assert sp.post("/club/goals/claim", headers=h, json={"key": "w2_0"}).status_code == 409           # henüz değil
    assert sp.post("/club/goals/claim", headers=h, json={"key": "w2_b"}).status_code == 409           # bonus için hepsi şart
    ids = [p["id"] for p in sp.get("/market/loans", headers=h).json()["candidates"][:2]]
    for i in ids: sp.post(f"/club/watchlist/{i}", headers=h)
    x = {i["key"]: i for i in sp.get("/club/goals", headers=h).json()["weekly"]["items"]}
    assert x["w2_0"]["ready"] is True and x["w2_1"]["ready"] is False
    assert sp.post("/club/goals/claim", headers=h, json={"key": "w2_0"}).status_code == 200
    assert sp.post("/club/goals/claim", headers=h, json={"key": "w2_0"}).status_code == 409           # tekrar alınamaz
    assert sp.post("/club/goals/claim", headers=h, json={"key": "w1_0"}).status_code == 409           # başka temanın görevi alınamaz
