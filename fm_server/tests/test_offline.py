import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app import clock, config, models
from app.main import app
from app.db import Base, engine, SessionLocal


@pytest.fixture()
def sp(monkeypatch):
    monkeypatch.setattr(config, "OFFLINE", True)
    clock.set_virtual(None)
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c
    clock.set_virtual(None)


def new_game(c):
    r = c.post("/sp/new", json={"club_name": "Yerel FK", "region": "TR"})
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_disabled_online(monkeypatch):
    monkeypatch.setattr(config, "OFFLINE", False)
    with TestClient(app) as c:
        assert c.get("/sp/status").status_code == 404


def test_new_game_resume_and_force(sp):
    assert sp.get("/sp/status").json()["has_save"] is False
    h = new_game(sp)
    assert sp.get("/sp/status").json()["has_save"] is True
    assert sp.post("/sp/new", json={"club_name": "Baska FK"}).status_code == 409
    assert sp.post("/sp/resume").status_code == 200
    st = sp.get("/sp/state", headers=h).json()
    assert st["season"] == 1 and st["next_match"]["status"] == "scheduled"
    r = sp.post("/sp/new", json={"club_name": "Yeni FK", "force": True})
    assert r.status_code == 201


def test_match_flow_stops(sp):
    h = new_game(sp)
    r = sp.post("/sp/advance", headers=h).json()
    assert r["stopped"] == "pre_match"
    mid = r["match_id"]
    r = sp.post("/sp/advance", headers=h).json()
    assert r["stopped"] == "halftime" and r["match_id"] == mid
    assert sp.put(f"/matches/{mid}/halftime", json={"substitutions": [], "commands": []}, headers=h).status_code in (200, 422)
    r = sp.post("/sp/advance", headers=h).json()
    assert r["stopped"] == "finished" and r["match_id"] == mid and r["score"][0] is not None
    r = sp.post("/sp/advance", headers=h).json()
    assert r["stopped"] == "pre_match" and r["match_id"] != mid


def test_full_season_and_second(sp):
    h = new_game(sp)
    seen = []
    for _ in range(400):
        r = sp.post("/sp/advance", headers=h).json()
        seen.append(r["stopped"])
        if r["stopped"] == "new_season": break
    assert seen[-1] == "new_season", seen[-20:]
    assert seen.count("finished") >= 34 and "window" in seen
    st = sp.get("/sp/state", headers=h).json()
    assert st["season"] == 2
    # ikinci sezon da baslar
    assert sp.post("/sp/advance", headers=h).json()["stopped"] == "pre_match"
    with SessionLocal() as db:
        assert db.get(models.GameState, "clock") is not None


def test_transfer_window_flow(sp):
    """Offline: pencere acilinca yapay zeka ilanlarina teklif ver, kendi oyuncunu sat, ilerleyince sonuclar gelir."""
    h = new_game(sp)
    r = None
    for _ in range(400):
        r = sp.post("/sp/advance", headers=h).json()
        if r["stopped"] == "halftime":
            sp.put(f"/matches/{r['match_id']}/halftime", json={"substitutions": [], "commands": []}, headers=h)
        if r["stopped"] == "window":
            break
    assert r["stopped"] == "window"
    ls = sp.get("/market/listings", headers=h).json()["listings"]
    assert ls, "pencerede yapay zeka ilani olmali"
    fin = sp.get("/club/finance", headers=h).json()
    assert fin["window_open"] is True
    cand = sorted((x for x in ls if not x.get("own") and x["min_price"] <= fin["balance"] * 0.5), key=lambda x: x["min_price"])[0]
    r1 = sp.post(f"/market/listings/{cand['id']}/bid", json={"amount": cand["min_price"], "role": "core", "years": 2}, headers=h)
    assert r1.status_code == 200, r1.text
    me = sp.get("/club/contracts", headers=h).json()["players"]
    sell = me[-1]
    r2 = sp.post("/market/list", json={"player_id": sell["id"], "min_price": 50}, headers=h)
    assert r2.status_code in (200, 201), r2.text
    seen = set()
    for _ in range(60):
        r = sp.post("/sp/advance", headers=h).json()
        seen.add(r["stopped"])
        if r["stopped"] in ("pre_match", "new_season"):
            break
    kinds = [n["kind"] for n in sp.get("/notifications", headers=h).json()["notifications"]]
    assert "auction_won" in kinds, (kinds, seen)
    assert "player_sold" in kinds, (kinds, seen)


def test_national_cup(sp):
    """Ulusal kupa: sezon 1'de kurulur, 6 turda biter, sampiyon belirlenir; kulup en az ilk turu oynar."""
    h = new_game(sp)
    cup0 = sp.get("/cup", headers=h).json()["cup"]
    assert cup0 and cup0["teams"] == 64 and cup0["stage"] == "r64" and cup0["me"]["out"] is False
    played = 0
    for _ in range(600):
        r = sp.post("/sp/advance", headers=h).json()
        if r["stopped"] == "halftime":
            sp.put(f"/matches/{r['match_id']}/halftime", json={"substitutions": [], "commands": []}, headers=h)
        if r["stopped"] == "new_season":
            break
    cup = None
    # sezon degisince /cup yeni sezonun kupasini doner; ilk sezonun sonucu bildirimlerde / veritabaninda
    from app.db import SessionLocal
    with SessionLocal() as db:
        c1 = db.scalar(select(models.Competition).where(models.Competition.tier == "KUP", models.Competition.season == 1))
        assert c1.stage == "done" and c1.champion_id
        ms = db.scalars(select(models.Match).where(models.Match.comp_id == c1.id)).all()
        assert len(ms) == 63 and all(m.status == "finished" for m in ms)
        assert all((m.state or {}).get("winner") for m in ms)
        c2 = db.scalar(select(models.Competition).where(models.Competition.tier == "KUP", models.Competition.season == 2))
        assert c2 is not None and c2.stage == "r64"


def test_infra_and_staff(sp):
    """Tesis yukseltme ve kurmay alimi kasadan duser; etkiler seviyeye baglidir; maclar sorunsuz oynanir."""
    h = new_game(sp)
    v = sp.get("/club/infra", headers=h).json()
    assert {f["key"] for f in v["facilities"]} == {"training", "medical", "stadium", "academy"}
    b0 = v["balance"]
    r = sp.post("/club/infra/training/upgrade", headers=h)
    assert r.status_code == 200 and r.json()["level"] == 2 and r.json()["balance"] < b0
    pro = next(c for c in v["candidates"]["physio"] if c["tier"] == "basic")
    r = sp.post("/club/staff/hire", json={"role": "physio", "tier": "basic"}, headers=h)
    assert r.status_code == 200
    v2 = sp.get("/club/infra", headers=h).json()
    assert v2["staff"]["physio"]["quality"] == pro["quality"] and v2["balance"] < r.json()["balance"] + 1
    assert sp.delete("/club/staff/physio", headers=h).status_code == 200
    assert "physio" not in sp.get("/club/infra", headers=h).json()["staff"]
    assert sp.post("/club/infra/nope/upgrade", headers=h).status_code == 404
    sp.post("/club/infra/medical/upgrade", headers=h); sp.post("/club/infra/stadium/upgrade", headers=h)
    for _ in range(40):
        r = sp.post("/sp/advance", headers=h).json()
        if r["stopped"] == "halftime":
            sp.put(f"/matches/{r['match_id']}/halftime", json={"substitutions": [], "commands": []}, headers=h)
        if r["stopped"] == "finished": break
    assert r["stopped"] == "finished"


def test_events(sp):
    """Olaylar zaman ilerledikce uretilir; secim uygulanir; her olay sablonu hatasiz cozulur; sure dolunca varsayilan uygulanir."""
    from app import events, models, clock
    from app.db import SessionLocal
    h = new_game(sp)
    got = None
    for _ in range(60):
        r = sp.post("/sp/advance", headers=h).json()
        if r["stopped"] == "halftime":
            sp.put(f"/matches/{r['match_id']}/halftime", json={"substitutions": [], "commands": []}, headers=h)
        v = sp.get("/club/events", headers=h).json()
        if v["pending"]: got = v; break
    assert got, "60 adimda hic olay uretilmedi"
    e = got["pending"][0]
    assert e["choices"] and e["title"] and e["default"] in {c["id"] for c in e["choices"]}
    assert sp.post(f"/club/events/{e['id']}/choose", json={"choice": "zzz"}, headers=h).status_code == 422
    r = sp.post(f"/club/events/{e['id']}/choose", json={"choice": e["choices"][0]["id"]}, headers=h)
    assert r.status_code == 200 and r.json()["result"]
    assert sp.post(f"/club/events/{e['id']}/choose", json={"choice": e["choices"][0]["id"]}, headers=h).status_code == 409
    v = sp.get("/club/events", headers=h).json()
    assert any(x["id"] == e["id"] and x["status"] == "resolved" for x in v["history"])
    # tum sablonlar her secenekle calisir
    import random
    with SessionLocal() as db:
        club = db.query(models.Club).filter(models.Club.owner_id.is_not(None)).first()
        now = clock.now(); season = db.get(models.League, club.league_id).season
        c = events.Ctx(db, club, now, season); rng = random.Random(1)
        for key, d in events.EVENTS.items():
            pr = None
            if d["check"]:
                for s in range(30):
                    r2 = d["check"](c, random.Random(s))
                    if r2: pr = r2[1]; break
            elif key == "investor_demand": pr = {}
            elif key == "late_cost": pr = {"amount": 100, "why": "Test"}
            if pr is None: continue
            for ch in d["choices"]:
                text, _ = d["res"](events.Ctx(db, club, now, season), pr, ch["id"], rng)
                assert isinstance(text, str) and text
        # sure dolumu: varsayilan secim
        ev = models.ClubEvent(club_id=club.id, key="camp_offer", status="pending", created_at=now, expires_at=now, season=season, params={"_n": 1})
        db.add(ev); db.flush(); events.process(db, now); db.flush()
        assert ev.status == "expired" and ev.choice == "stay"
        db.rollback()


def test_club_life_offline(sp):
    """Taraftar, bilet, kaptan, rekabet, haber; sohbet/siralama cevrimdisinda kapali; taraftar olaylari calisir."""
    import random
    from app import events, models, clock
    from app.db import SessionLocal
    h = new_game(sp)
    v = sp.get("/club/life", headers=h).json()
    assert not v["online"] and v["captain"] and v["fans"]["attendance"] > 0 and isinstance(v["news"], list)
    assert sp.put("/club/ticket", json={"ticket": "low"}, headers=h).json()["ticket"] == "low"
    assert sp.get("/leaderboard", headers=h).json()["available"] is False
    lid = sp.get("/club", headers=h).json()["league_id"]
    assert sp.get(f"/league/{lid}/chat", headers=h).status_code == 404
    for _ in range(12):
        r = sp.post("/sp/advance", headers=h).json()
        if r["stopped"] == "halftime": sp.put(f"/matches/{r['match_id']}/halftime", json={"substitutions": [], "commands": []}, headers=h)
    v2 = sp.get("/club/life", headers=h).json()
    assert v2["news"] and v2["fans"]["satisfaction"] != 50 or v2["fans"]["interest"] != 50
    with SessionLocal() as db:
        club = db.query(models.Club).filter(models.Club.owner_id.is_not(None)).first()
        c = events.Ctx(db, club, clock.now(), db.get(models.League, club.league_id).season); rng = random.Random(3)
        forced = {"fan_protest": {"sat": 30}, "derby_buzz": {"name": "X", "cat": "Büyük rekabet"}, "anniversary": {}, "ticket_reaction": {}}
        for key, pr in forced.items():
            for ch in events.EVENTS[key]["choices"]:
                text, _ = events.EVENTS[key]["res"](events.Ctx(db, club, clock.now(), c.season), pr, ch["id"], rng)
                assert text
        db.rollback()
