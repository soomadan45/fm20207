from datetime import timedelta
from test_api import client, auth, club   # noqa
from app import config, clock, activity, models
from app.db import SessionLocal

ADM = {"X-Admin-Key": config.ADMIN_KEY}


def same_league(client, n=2):
    hs = [auth(client, f"f{i}@b.com") for i in range(n)]
    cs = [club(client, h, f"Faz{i} FK") for i, h in enumerate(hs)]
    with SessionLocal() as db:
        for c in cs[1:]: db.get(models.Club, c["club_id"]).league_id = cs[0]["league_id"]
        db.get(models.League, cs[0]["league_id"]).status = "ready"; db.commit()
    return hs, cs


def test_profile_and_activity(client):
    hs, cs = same_league(client)
    r = client.get(f"/clubs/{cs[1]['club_id']}/profile", headers=hs[0])
    assert r.status_code == 200, r.text
    j = r.json(); assert j["human"] and not j["mine"] and j["manager"]["status"] == "online"
    assert client.get("/clubs/999999/profile", headers=hs[0]).status_code == 404
    from datetime import datetime
    assert activity.status(clock.now() - timedelta(days=5)) == "idle" and activity.status(clock.now() - timedelta(days=20)) == "away"
    assert activity.status(clock.now() - timedelta(days=1)) == "active"


def test_release_inactive(client, monkeypatch):
    hs, cs = same_league(client)
    monkeypatch.setattr(config, "INACTIVE_RELEASE_DAYS", 30)
    with SessionLocal() as db:
        uid = db.get(models.Club, cs[1]["club_id"]).owner_id
        a = db.get(models.UserActivity, uid)
        if a is None: db.add(models.UserActivity(user_id=uid, last_seen=clock.now() - timedelta(days=40)))
        else: a.last_seen = clock.now() - timedelta(days=40)
        db.commit()
        assert activity.release_inactive(db, clock.now()) == 1; db.commit()
        assert db.get(models.Club, cs[1]["club_id"]).owner_id is None
        assert db.get(models.Club, cs[0]["club_id"]).owner_id is not None
        assert db.query(models.Notification).filter_by(user_id=uid, kind="club_released").count() == 1


def test_mute_and_admin(client):
    hs, cs = same_league(client)
    lid = cs[0]["league_id"]
    assert client.post(f"/league/{lid}/chat", json={"text": "selam"}, headers=hs[1]).status_code == 201
    mid = client.get(f"/league/{lid}/chat", headers=hs[0]).json()["messages"][-1]["id"]
    assert client.post("/admin/chat/mute", json={"club_id": cs[1]["club_id"], "hours": 2}).status_code == 403
    assert client.post("/admin/chat/mute", json={"club_id": cs[1]["club_id"], "hours": 2}, headers=ADM).status_code == 200
    assert client.post(f"/league/{lid}/chat", json={"text": "tekrar"}, headers=hs[1]).json()["detail"] == "muted"
    assert client.post(f"/dm/{cs[0]['club_id']}", json={"text": "x"}, headers=hs[1]).json()["detail"] == "muted"
    client.post(f"/league/{lid}/chat/{mid}/report", headers=hs[0])
    assert isinstance(client.get("/admin/chat/reports", headers=ADM).json()["reports"], list)
    assert client.delete(f"/admin/chat/{mid}", headers=ADM).status_code == 200
    assert client.delete(f"/admin/chat/mute/{cs[1]['club_id']}", headers=ADM).status_code == 200
    import time; time.sleep(3.1)
    assert client.post(f"/league/{lid}/chat", json={"text": "yeniden"}, headers=hs[1]).status_code == 201
    assert "inactive" in client.get("/admin/inactive", headers=ADM).json()


def test_new_account_trade_block(client):
    hs, cs = same_league(client)
    assert config.NEW_ACCOUNT_TRADE_HOURS == 12
    theirs = client.get(f"/trades/club/{cs[1]['club_id']}/players", headers=hs[0]).json()["players"]
    r = client.post(f"/trades/club/{cs[1]['club_id']}", json={"want_id": theirs[0]["id"]}, headers=hs[0])
    assert r.status_code == 403 and r.json()["detail"] == "new_account"


def test_cash_too_high(client):
    hs, cs = same_league(client)
    with SessionLocal() as db:
        db.get(models.Club, cs[0]["club_id"]).balance = 5e7; db.commit()
    theirs = client.get(f"/trades/club/{cs[1]['club_id']}/players", headers=hs[0]).json()["players"]
    r = client.post(f"/trades/club/{cs[1]['club_id']}", json={"want_id": [p for p in theirs if p["position"] == "MID"][0]["id"], "cash": 10**7}, headers=hs[0])
    assert r.status_code in (400, 409, 422) and "cash_too_high" in r.text


def test_faz2_friends_leaderboard_friendly(client):
    hs, cs = same_league(client)
    a, b = cs[0]["club_id"], cs[1]["club_id"]
    assert client.post(f"/friends/{b}", headers=hs[0]).status_code == 201
    assert client.post(f"/friends/{a}", headers=hs[0]).status_code == 404       # kendisi
    fl = client.get("/friends", headers=hs[0]).json()["friends"]
    assert [f["club_id"] for f in fl] == [b] and fl[0]["status"] == "online"
    lb = client.get("/leaderboard?kind=success&scope=friends", headers=hs[0]).json()
    assert lb["total"] == 2 and lb["me"] is None
    assert client.get("/leaderboard?scope=zzz", headers=hs[0]).status_code == 422
    for sc in ("league", "region"): assert client.get(f"/leaderboard?scope={sc}", headers=hs[0]).json()["total"] == 2
    # meydan okuma
    r = client.post(f"/friendlies/challenge/{b}", headers=hs[0]); assert r.status_code == 201, r.text
    assert client.post(f"/friendlies/challenge/{b}", headers=hs[0]).json()["detail"] == "already_pending"
    assert client.post(f"/friendlies/challenge/{a}", headers=hs[0]).status_code == 409
    inc = client.get("/friendlies", headers=hs[1]).json()["incoming"]; assert inc and inc[0]["club"] == "Faz0 FK"
    assert client.post(f"/friendlies/{inc[0]['id']}/accept", headers=hs[0]).status_code == 409    # teklif sahibi kabul edemez
    r = client.post(f"/friendlies/{inc[0]['id']}/accept", headers=hs[1]); assert r.status_code == 200, r.text
    mid = r.json()["match_id"]
    with SessionLocal() as db:
        lid = db.get(models.Club, a).league_id
        mins = {p.id: p.minutes for p in db.query(models.Player).filter(models.Player.club_id.in_([a, b]))}
        pts = [(s.club_id, s.played) for s in db.query(models.Standing).filter_by(league_id=lid)]
    assert client.post(f"/admin/matches/{mid}/half1", headers=ADM).status_code == 200
    assert client.post(f"/admin/matches/{mid}/half2", headers=ADM).status_code == 200
    with SessionLocal() as db:
        m = db.get(models.Match, mid); assert m.status == "finished" and m.kind == "friendly" and m.home_goals is not None
        assert {p.id: p.minutes for p in db.query(models.Player).filter(models.Player.club_id.in_([a, b]))} == mins
        assert [(s.club_id, s.played) for s in db.query(models.Standing).filter_by(league_id=lid)] == pts
        assert db.query(models.PlayerSeason).count() == 0 and db.query(models.PlayerMatchRating).count() == 0
        assert not any(p.injured_matches for p in db.query(models.Player).filter(models.Player.club_id.in_([a, b])))
    assert not [x for x in client.get(f"/league/{lid}/fixtures", headers=hs[0]).json()["matches"] if x["id"] == mid]
    assert client.get("/friendlies", headers=hs[0]).json()["matches"][0]["status"] == "finished"
    # reddet
    client.post(f"/friendlies/challenge/{a}", headers=hs[1])
    cid = client.get("/friendlies", headers=hs[0]).json()["incoming"][0]["id"]
    assert client.post(f"/friendlies/{cid}/decline", headers=hs[0]).status_code == 200
    assert client.delete(f"/friends/{b}", headers=hs[0]).status_code == 200


def test_faz3_community_alliance_announce(client):
    import time
    hs, cs = same_league(client, 3)
    a, b, c = (x["club_id"] for x in cs)
    assert client.post("/community/chat", json={"text": "Selam herkese"}, headers=hs[0]).status_code == 201
    assert client.post("/community/chat", json={"text": "hemen"}, headers=hs[0]).status_code == 429
    time.sleep(3.1)
    assert client.post("/community/chat", json={"text": "bak http://x.com"}, headers=hs[0]).status_code == 422
    msgs = client.get("/community/chat", headers=hs[1]).json()["messages"]
    assert msgs[-1]["text"] == "Selam herkese" and not msgs[-1]["mine"] and msgs[-1]["club_id"] == a
    assert client.get("/community/chat?channel=a", headers=hs[0]).status_code == 403          # ittifaksiz
    # duyuru
    assert client.post("/admin/announce", json={"text": "Sezon başlıyor"}).status_code == 403
    assert client.post("/admin/announce", json={"text": "Sezon başlıyor"}, headers=ADM).status_code == 201
    assert client.get("/announcements", headers=hs[2]).json()["items"][0]["text"] == "Sezon başlıyor"
    # ittifak
    r = client.post("/alliances", json={"name": "Kartallar"}, headers=hs[0]); assert r.status_code == 201, r.text
    aid = r.json()["id"]
    assert client.post("/alliances", json={"name": "kartallar"}, headers=hs[1]).json()["detail"] == "name_taken"
    assert client.post("/alliances", json={"name": "Baska"}, headers=hs[0]).json()["detail"] == "already_member"
    assert client.post(f"/alliances/{aid}/join", headers=hs[1]).status_code == 200
    assert client.post(f"/alliances/{aid}/join", headers=hs[2]).status_code == 200
    al = client.get("/alliances", headers=hs[1]).json()
    assert al["mine"]["n"] == 3 and al["list"][0]["name"] == "Kartallar" and any(m["leader"] and m["club_id"] == a for m in al["mine"]["members"])
    time.sleep(3.1)
    assert client.post("/community/chat", json={"text": "ittifak içi", "channel": "a"}, headers=hs[1]).status_code == 201
    assert client.get("/community/chat?channel=a", headers=hs[2]).json()["messages"][-1]["text"] == "ittifak içi"
    assert client.get(f"/clubs/{b}/profile", headers=hs[0]).json()["alliance"] == "Kartallar"
    assert client.post(f"/alliances/kick/{c}", headers=hs[1]).json()["detail"] == "not_leader"
    assert client.post(f"/alliances/kick/{c}", headers=hs[0]).status_code == 200
    assert client.post("/alliances/leave", headers=hs[0]).status_code == 200                  # lider ayrilir -> liderlik devri
    al = client.get("/alliances", headers=hs[1]).json()["mine"]
    assert al["n"] == 1 and al["members"][0]["leader"] and al["members"][0]["club_id"] == b
    assert client.post("/alliances/leave", headers=hs[1]).status_code == 200
    assert client.get("/alliances", headers=hs[1]).json()["list"] == []                        # bos ittifak silinir
    # susturma ittifak/genel sohbeti de kapatir
    client.post("/admin/chat/mute", json={"club_id": a, "hours": 1}, headers=ADM)
    assert client.post("/community/chat", json={"text": "x"}, headers=hs[0]).json()["detail"] == "muted"


def test_faz4_user_tournament(client):
    hs, cs = same_league(client, 4)
    ids = [x["club_id"] for x in cs]
    assert client.post("/tournaments", json={"name": "ab", "size": 4}, headers=hs[0]).status_code == 422
    assert client.post("/tournaments", json={"name": "Kupa Deneme", "size": 6}, headers=hs[0]).status_code == 422
    r = client.post("/tournaments", json={"name": "Kupa Deneme", "size": 4}, headers=hs[0]); assert r.status_code == 201, r.text
    tid = r.json()["id"]
    assert client.post("/tournaments", json={"name": "Baska Turnuva", "size": 4}, headers=hs[0]).json()["detail"] == "already_in"
    assert client.post(f"/tournaments/{tid}/join", headers=hs[0]).json()["detail"] == "already_in"
    assert client.post(f"/tournaments/{tid}/join", headers=hs[1]).status_code == 200
    assert client.post(f"/tournaments/{tid}/leave", headers=hs[1]).status_code == 200
    for i in (1, 2, 3): assert client.post(f"/tournaments/{tid}/join", headers=hs[i]).status_code == 200
    v = client.get(f"/tournaments/{tid}", headers=hs[0]).json()
    assert v["status"] == "running" and v["round"] == 1 and len(v["rounds"][0]["matches"]) == 2 and v["joined"]
    assert client.get("/tournaments", headers=hs[2]).json()["mine"]["id"] == tid
    assert client.post(f"/tournaments/{tid}/join", headers=hs[0]).status_code == 409

    def play_round(rn):
        v = client.get(f"/tournaments/{tid}", headers=hs[0]).json()
        for m in v["rounds"][rn - 1]["matches"]:
            assert client.post(f"/admin/matches/{m['match_id']}/half1", headers=ADM).status_code == 200
            assert client.post(f"/admin/matches/{m['match_id']}/half2", headers=ADM).status_code == 200
    play_round(1)
    v = client.get(f"/tournaments/{tid}", headers=hs[0]).json()
    assert v["round"] == 2 and len(v["rounds"]) == 2 and len(v["rounds"][1]["matches"]) == 1
    assert all(m["winner"] for m in v["rounds"][0]["matches"]) and sum(1 for t in v["teams"] if t["out"] == 1) == 2
    play_round(2)
    v = client.get(f"/tournaments/{tid}", headers=hs[0]).json()
    assert v["status"] == "done" and v["champion"] == v["rounds"][1]["matches"][0]["winner"]
    assert client.get("/tournaments", headers=hs[0]).json()["done"][0]["champion"] == v["champion"]
    assert client.get("/tournaments", headers=hs[0]).json()["mine"] is None
    with SessionLocal() as db:        # lige/istatistige yansimadi
        assert db.query(models.PlayerSeason).count() == 0
        assert db.query(models.Notification).filter_by(kind="tourney_end").count() == 4


JS_VECTORS = [[1, "Leo Novak1", 24, 1, 3, 4, 0, 0, 3, 2, 1, 0, 0, 1, 0], [2, "Oscar Özturk2", 31, 3, 1, 7, 4, 3, 0, 0, 2, 2, 0, 0, 1], [3, "Jack Çelik3", 38, 2, 0, 11, 0, 3, 0, 0, 1, 1, 0.75, 0, 1], [4, "Ali Meyer4", 20, 0, 1, 11, 0, 3, 0, 0, 2, 0, 0, 0, 1], [5, "Eren Costa5", 27, 3, 1, 0, 0, 0, 3, 1, 1, 2, 0, 1, 0], [77, "Oscar Özturk77", 31, 3, 2, 0, 1, 0, 3, 2, 0, 0, 0, 1, 0], [150, "Eren Costa150", 17, 7, 1, 4, 3, 0, 3, 0, 1, 0, 0, 1, 0], [299, "Ali Meyer299", 35, 7, 4, 4, 0, 0, 3, 1, 2, 0, 0.375, 1, 0]]   # istemcideki lookOf() çıktısı: id, ad, yaş, skin, hairC, hs, eye, face, brow, nose, mouth, beard, gray, ear, neck


def test_looks_parity_and_database(client):
    from app import looks
    for r in JS_VECTORS:
        L = looks.look_of(r[0], r[1], r[2])
        assert [L["skin"], L["hairC"], L["hs"], L["eye"], L["face"], L["brow"], L["nose"], L["mouth"], L["beard"], L["gray"], L["ear"], L["neck"]] == r[3:], r
    hs, cs = same_league(client)
    assert client.post("/admin/looks/generate").status_code == 403
    r = client.post("/admin/looks/generate", headers=ADM).json(); assert r["created"] > 20 and r["total"] == r["created"]
    assert client.post("/admin/looks/generate", headers=ADM).json()["created"] == 0              # tekrar çalıştırma yenisini eklemez
    csv_ = client.get("/admin/looks/export", headers=ADM).text.splitlines()
    assert csv_[0] == "player_id,name,position,age,prompt,photo" and "Photorealistic head-and-shoulders portrait" in csv_[1] and len(csv_) > 20
    pid = int(csv_[1].split(",")[0])
    assert client.put(f"/admin/looks/{pid}", json={"photo": "http://x/y.jpg"}, headers=ADM).status_code == 422
    assert client.put(f"/admin/looks/{pid}", json={"photo": "https://cdn.example/p.jpg"}, headers=ADM).status_code == 200
    assert client.get(f"/looks?ids={pid},999999", headers=hs[0]).json()["photos"] == {str(pid): "https://cdn.example/p.jpg"}
    assert client.get("/looks?ids=abc", headers=hs[0]).status_code == 422


BODY_VECTORS = [[1, "GK", "tall"], [1, "DEF", "strong"], [1, "MID", "lean"], [1, "ATT", "lean"], [2, "GK", "tall"], [2, "DEF", "strong"], [2, "MID", "lean"], [2, "ATT", "lean"], [3, "GK", "tall"], [3, "DEF", "strong"], [3, "MID", "normal"], [3, "ATT", "lean"], [7, "GK", "tall"], [7, "DEF", "tall"], [7, "MID", "normal"], [7, "ATT", "normal"], [50, "GK", "tall"], [50, "DEF", "tall"], [50, "MID", "normal"], [50, "ATT", "normal"], [123, "GK", "tall"], [123, "DEF", "strong"], [123, "MID", "lean"], [123, "ATT", "lean"], [299, "GK", "tall"], [299, "DEF", "strong"], [299, "MID", "lean"], [299, "ATT", "lean"]]


def test_visual_engine_contract(client):
    from app import visuals
    for pid, pos, want in BODY_VECTORS: assert visuals.body_of(pid, pos) == want          # JS bodyOf ile birebir
    hs, cs = same_league(client)
    m = client.get("/visuals/manifest?ids=1,2", headers=hs[0]).json()
    assert m["players"] == {} and m["cell"] == [384, 512] and len(m["dirs"]) == 8 and m["anims"]["save"]["pri"] < m["anims"]["idle"]["pri"]
    assert {"idle", "walk", "run", "sprint", "dribble", "pass", "shoot", "tackle", "header", "celebrate", "save"} <= set(m["anims"])
    with SessionLocal() as db: pid = db.query(models.Player).first().id
    assert client.put(f"/admin/visuals/{pid}", json={"manifest": {"base": "http://x/"}}).status_code == 403
    assert client.put(f"/admin/visuals/{pid}", json={"manifest": {"base": "http://x/"}}, headers=ADM).status_code == 422
    assert client.put(f"/admin/visuals/{pid}", json={"status": "x"}, headers=ADM).status_code == 422
    assert client.put(f"/admin/visuals/999999", json={}, headers=ADM).status_code == 404
    assert client.put(f"/admin/visuals/{pid}", json={"status": "draft", "manifest": {"base": "https://cdn.example/p/"}}, headers=ADM).status_code == 200
    assert client.get(f"/visuals/manifest?ids={pid}", headers=hs[0]).json()["players"] == {}        # onaysiz varlik istemciye gitmez
    assert client.put(f"/admin/visuals/{pid}", json={"visual_version": 2, "manifest": {"base": "https://cdn.example/p/", "kits": {"gk": "https://cdn.example/g/"}}}, headers=ADM).status_code == 200
    assert client.get(f"/visuals/manifest?ids={pid}", headers=hs[0]).json()["players"] == {str(pid): {"v": 2, "base": "https://cdn.example/p/", "kits": {"gk": "https://cdn.example/g/"}}}
    assert client.get("/visuals/manifest?ids=abc", headers=hs[0]).status_code == 422
    assert client.delete(f"/admin/visuals/{pid}", headers=ADM).status_code == 200
    assert client.get(f"/visuals/manifest?ids={pid}", headers=hs[0]).json()["players"] == {}


def test_private_league_round_robin(client):
    hs, cs = same_league(client, 4)
    assert client.post("/tournaments", json={"name": "Ozel Lig", "size": 8, "fmt": "x"}, headers=hs[0]).status_code == 422
    assert client.post("/tournaments", json={"name": "Ozel Lig", "size": 16, "fmt": "league"}, headers=hs[0]).status_code == 422
    r = client.post("/tournaments", json={"name": "Ozel Lig", "size": 4, "fmt": "league"}, headers=hs[0]); assert r.status_code == 201, r.text
    tid = r.json()["id"]
    for i in (1, 2, 3): assert client.post(f"/tournaments/{tid}/join", headers=hs[i]).status_code == 200
    v = client.get(f"/tournaments/{tid}", headers=hs[0]).json()
    assert v["fmt"] == "league" and v["status"] == "running" and [len(r["matches"]) for r in v["rounds"]] == [2, 2, 2]
    pairs = {frozenset((m["home_id"], m["away_id"])) for r in v["rounds"] for m in r["matches"]}
    assert len(pairs) == 6                                                                 # herkes herkesle bir kez
    for r in v["rounds"]:
        for m in r["matches"]:
            assert client.post(f"/admin/matches/{m['match_id']}/half1", headers=ADM).status_code == 200
            assert client.post(f"/admin/matches/{m['match_id']}/half2", headers=ADM).status_code == 200
    v = client.get(f"/tournaments/{tid}", headers=hs[0]).json()
    assert v["status"] == "done" and v["table"][0]["club"] == v["champion"] and all(t["p"] == 3 for t in v["table"])
    assert sum(t["pts"] for t in v["table"]) >= 12 and client.get("/tournaments", headers=hs[0]).json()["mine"] is None


def test_looks_bulk_import_and_minor_rule(client):
    import csv, io
    hs, cs = same_league(client)
    client.post("/admin/looks/generate", headers=ADM)
    rows = list(csv.DictReader(io.StringIO(client.get("/admin/looks/export", headers=ADM).text)))
    adults = [r for r in rows if int(r["age"]) >= 18][:3]; minors = [r for r in rows if int(r["age"]) < 18][:1]
    assert adults
    if minors:
        assert client.put(f"/admin/looks/{minors[0]['player_id']}", json={"photo": "https://cdn.example/m.jpg"}, headers=ADM).json()["detail"] == "minor_no_photo"
    lines = ["player_id,photo"] + [f"{r['player_id']},https://cdn.example/{r['player_id']}.jpg" for r in adults] + [f"{minors[0]['player_id']},https://cdn.example/m.jpg"] * bool(minors) + ["x,https://a/b.jpg", f"{adults[0]['player_id']},http://bad"]
    assert client.post("/admin/looks/import", json={"csv": "\n".join(lines)}).status_code == 403
    res = client.post("/admin/looks/import", json={"csv": "\n".join(lines)}, headers=ADM).json()
    assert res["updated"] == len(adults) and res["skipped_minor"] == len(minors) and res["bad"] == 2
    assert client.post("/admin/looks/import", json={"csv": "a,b\n1,2"}, headers=ADM).status_code == 422
    ids = ",".join(r["player_id"] for r in adults + minors)
    got = client.get(f"/looks?ids={ids}", headers=hs[0]).json()["photos"]
    assert set(got) == {r["player_id"] for r in adults}
    res = client.post("/admin/looks/import", json={"csv": f"player_id,photo\n{adults[0]['player_id']},"}, headers=ADM).json()
    assert res["cleared"] == 1
