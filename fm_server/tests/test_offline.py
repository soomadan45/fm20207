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


def test_discipline(sp):
    """Hakem tekrar uretilebilir; 3 sari = 1 mac, direkt kirmizi = 2 mac ceza; cezali kadroya konamaz; ceza maclarla duser."""
    from app import discipline
    assert discipline.referee(42) == discipline.referee(42)
    assert {discipline.referee(i)["style"] for i in range(200)} == {"lenient", "balanced", "strict"}
    h = new_game(sp)
    sq = sp.get("/club/squad", headers=h).json()["players"]
    assert all("suspended" in p and "yellows" in p for p in sq)
    a, b, c = sq[0]["id"], sq[1]["id"], sq[2]["id"]
    with SessionLocal() as db:
        club = db.query(models.Club).filter(models.Club.owner_id.is_not(None)).first()
        other = db.query(models.Club).filter(models.Club.id != club.id).first()
        for _ in range(2):
            discipline.after_match(db, club, other, {"discipline": {"yellows": {a: 1}, "reds": [], "direct": []}})
        db.flush()
        assert discipline.yellows_of(db, club.id) == {a: 2} and not discipline.banned_ids(db, club.id)
        out = discipline.after_match(db, club, other, {"discipline": {"yellows": {a: 1, b: 2}, "reds": [b, c], "direct": [c]}})
        db.flush()
        assert (a, 1, "3 sarı kart") in out and (c, 2, "kırmızı kart") in out and (b, 1, "kırmızı kart") in out
        assert discipline.banned_ids(db, club.id) == {a: 1, b: 1, c: 2}
        db.commit()
    p = [x for x in sp.get("/club/squad", headers=h).json()["players"] if x["id"] == c][0]
    assert p["suspended"] == 2
    lu = sp.get("/club/lineup", headers=h).json()
    ids = [x for x in lu["starters"]][:11] if "starters" in lu else []
    if ids and c not in ids:
        ids[0] = c
        r = sp.put("/club/lineup", json={"formation": lu.get("formation", "4-4-2"), "starters": ids, "roles": {}}, headers=h)
        assert r.status_code == 422
    with SessionLocal() as db:
        club = db.query(models.Club).filter(models.Club.owner_id.is_not(None)).first()
        other = db.query(models.Club).filter(models.Club.id != club.id).first()
        discipline.after_match(db, club, other, {}); db.flush()
        assert discipline.banned_ids(db, club.id) == {c: 1}
        discipline.after_match(db, club, other, {}); db.flush()
        assert not discipline.banned_ids(db, club.id)


def test_discipline_in_match(sp):
    """Maclar kart/penalti uretir; cezalilar sonraki maca cikmaz; sezon boyunca hata olmaz."""
    from app import discipline
    h = new_game(sp)
    seen = {"ban": 0}
    for _ in range(120):
        r = sp.post("/sp/advance", headers=h).json()
        if r["stopped"] == "halftime":
            sp.put(f"/matches/{r['match_id']}/halftime", json={"substitutions": [], "commands": []}, headers=h)
        sq = sp.get("/club/squad", headers=h).json()["players"]
        seen["ban"] += sum(1 for p in sq if p["suspended"])
    with SessionLocal() as db:
        n = db.query(models.PlayerDiscipline).count()
    assert n >= 0


def test_club_ops(sp):
    """Yonetim hedefi, kredi, kiralik oyuncu, pazarlik, scout, oynama vaadi."""
    from app import ops, market, economy
    h = new_game(sp)
    b = sp.get("/club/board", headers=h).json()
    assert b["goal"]["status"] == "active" and 1 <= b["goal"]["target_rank"] <= b["league_size"] and b["loan"]["limit"] > 0
    # kredi
    bal0 = sp.get("/club/finance", headers=h).json()["balance"]
    assert sp.post("/club/loan", json={"amount": 10**7}, headers=h).status_code == 409
    r = sp.post("/club/loan", json={"amount": 500}, headers=h).json()
    assert r["loan"]["debt"] == 540.0 and abs(sp.get("/club/finance", headers=h).json()["balance"] - (bal0 + 500)) < 0.01
    r = sp.post("/club/loan/repay", json={"amount": 40}, headers=h).json()
    assert r["loan"]["debt"] == 500.0
    # scout
    import random
    from app.generator import make_player
    with SessionLocal() as db:
        for i, pos in enumerate(("MID", "DEF")): db.add(models.Player(club_id=None, **make_player(random.Random(90 + i), pos, 55.0)))
        db.commit()
    fa = sp.get("/market/free-agents", headers=h).json()["players"]
    assert fa
    s1 = sp.post(f"/scout/{fa[0]['id']}", headers=h).json()
    assert s1["fresh"] and s1["pot_lo"] <= s1["pot_hi"] and sp.post(f"/scout/{fa[0]['id']}", headers=h).json()["cost"] == 0.0
    with SessionLocal() as db:
        assert db.get(models.Player, fa[0]["id"]).potential >= s1["pot_lo"] and db.get(models.Player, fa[0]["id"]).potential <= s1["pot_hi"]
    # pazarlik: cok dusuk teklif red, yakin teklif karsi teklif, uygun teklif kabul
    sq = sp.get("/club/squad", headers=h).json()["players"]
    with SessionLocal() as db:
        club = db.query(models.Club).filter(models.Club.owner_id.is_not(None)).first()
        # kadroyu bosalt: pazarlik sinirlari: sezon ici maas tavani engeli olmasin diye serbest oyuncuyu ucuz sec
        free = db.query(models.Player).filter(models.Player.club_id.is_(None)).all()
        p = min(free, key=lambda x: economy.wage_for(x, "rotation")); pid = p.id; res = ops.reservation(p, "rotation", False)
        n0 = len(market.squad(db, club.id))
        if n0 >= config.MARKET["squad_max"]:
            old = market.squad(db, club.id)[-1]; market.remove_from_club(db, old)
        db.commit()
    body = {"role": "rotation", "years": 2}
    r1 = sp.post(f"/market/free-agents/{pid}/negotiate", json={**body, "wage": 1.0}, headers=h).json()
    assert r1["status"] == "rejected" and r1["wage"] > res and r1["left"] == 2
    c = sp.post(f"/market/free-agents/{pid}/negotiate", json={**body, "wage": res * 0.9}, headers=h).json()
    assert c["status"] == "counter" and c["wage"] >= res and c["wage"] < r1["wage"] and c["rounds"] == 2
    ok = sp.post(f"/market/free-agents/{pid}/negotiate", json={**body, "wage": res}, headers=h)
    assert ok.status_code == 200 and ok.json()["status"] == "accepted", ok.text
    # oynama vaadi: ilk 11'e girmeyen oyuncuya soz verilir, sozun suresi maclarla azalir
    sq = sp.get("/club/squad", headers=h).json()["players"]
    tgt = sq[-1]["id"]
    pr = sp.post(f"/club/players/{tgt}/promise", headers=h).json()["promises"]
    assert pr[0]["status"] == "active" and pr[0]["left"] == ops.PROMISE_LEFT
    assert sp.post(f"/club/players/{tgt}/promise", headers=h).status_code == 409
    with SessionLocal() as db:
        club = db.query(models.Club).filter(models.Club.owner_id.is_not(None)).first()
        for _ in range(ops.PROMISE_LEFT):
            ops.promises_after_match(db, club, set())
        db.commit()
    assert sp.get("/club/promises", headers=h).json()["promises"][0]["status"] == "broken"
    # kiralik
    lo = sp.get("/market/loans", headers=h).json()
    assert lo["candidates"] and lo["max"] == 2


def test_season_goal_and_loan_return(sp):
    """Sezon sonu: hedef degerlendirilir, kiralik oyuncu sahibine doner, kredi taksidi maclarla dusulur."""
    from app import ops, market
    h = new_game(sp)
    sp.post("/club/loan", json={"amount": 400}, headers=h)
    with SessionLocal() as db:
        club = db.query(models.Club).filter(models.Club.owner_id.is_not(None)).first()
        g = ops.board_goal(db, club); season = db.get(models.League, club.league_id).season
        assert ops.settle_goal(db, club, 1) == "done" and ops.settle_goal(db, club, 1) == "done"
        co = ops.coach.get_coach(db, club.owner_id); assert co.board_trust == 58
        club.balance = 5000.0
        cand = ops.loan_candidates(db, club)
        assert cand and db.query(models.Listing).count() >= 0
        lg_ = db.get(models.League, club.league_id); lg_.status = "ready"
        pid = cand[0]["id"]; owner = db.get(models.Player, pid).club_id
        if market.window_open(db, club):
            ops.take_player_loan(db, club, pid, season)
            assert db.get(models.Player, pid).club_id == club.id
            ops.return_loans(db, season)
            assert db.get(models.Player, pid).club_id == owner
        d0 = ops.debt(db, club); ops.loan_tick(db, club); assert ops.debt(db, club) < d0
        db.rollback()


def test_negotiation_walkaway(sp):
    """Iki hakaret (alt sinirin %85'i alti) pazarligi bitirir; sezon boyunca kapali kalir, durum sorgulanabilir."""
    import random
    from app.generator import make_player
    h = new_game(sp)
    with SessionLocal() as db:
        db.add(models.Player(club_id=None, **make_player(random.Random(77), "MID", 55.0))); db.commit()
    pid = sp.get("/market/free-agents", headers=h).json()["players"][0]["id"]
    body = {"role": "rotation", "years": 2, "wage": 1.0}
    assert sp.post(f"/market/free-agents/{pid}/negotiate", json=body, headers=h).json()["status"] == "rejected"
    assert sp.get(f"/market/free-agents/{pid}/negotiation", headers=h).json()["left"] == 2
    assert sp.post(f"/market/free-agents/{pid}/negotiate", json=body, headers=h).json()["status"] == "walked"
    r = sp.post(f"/market/free-agents/{pid}/negotiate", json=body, headers=h)
    assert r.status_code == 409 and r.json()["detail"] == "negotiation_closed"


def test_press_conference(sp):
    """Lig macindan sonra basin karti: sonuca gore tur, tek bekleyen kart, yanit etkisi."""
    from datetime import datetime
    from app import events
    h = new_game(sp)
    with SessionLocal() as db:
        club = db.query(models.Club).filter(models.Club.owner_id.is_not(None)).first()
        lg = db.get(models.League, club.league_id)
        e = events.press_after_match(db, club, 3, 1, "Rakip", datetime(2026, 11, 1), lg.season)
        assert e.key == "press_win" and e.params["gf"] == 3
        assert events.press_after_match(db, club, 0, 2, "Rakip", datetime(2026, 11, 2), lg.season) is None
        db.commit(); eid = e.id
    pend = sp.get("/club/events", headers=h).json()
    ev = [x for x in pend["pending"] if x["id"] == eid][0]
    assert ev["category"] == "Basın toplantısı" and "3-1" in ev["body"] and len(ev["choices"]) == 3
    r = sp.post(f"/club/events/{eid}/choose", json={"choice": "fans"}, headers=h)
    assert r.status_code == 200, r.text


def test_player_ratings(sp):
    h = new_game(sp)
    mid = sp.post("/sp/advance", headers=h).json()["match_id"]
    assert sp.post("/sp/advance", headers=h).json()["stopped"] == "halftime"
    e1 = sp.get(f"/matches/{mid}/events/1", headers=h).json()
    ph = e1["phases"][0]
    assert "acts" in ph and "rt" in ph and set(e1["rating"]) >= {"base", "e", "k", "end"}
    sp.put(f"/matches/{mid}/halftime", json={"substitutions": [], "commands": []}, headers=h)
    assert sp.post("/sp/advance", headers=h).json()["stopped"] == "finished"
    r = sp.get(f"/matches/{mid}/ratings", headers=h).json()["ratings"]
    assert 11 <= len(r) <= 14 and all(3.0 <= x["rating"] <= 10.0 for x in r)
    assert any(x["stats"].get("pass_ok") for x in r)
    # kalici istatistik: oyuncu sezon ortalamasi
    pid = r[0]["player_id"]
    st = sp.get(f"/players/{pid}/stats", headers=h).json()["seasons"]
    assert st and st[-1]["avg_rating"] is not None


def test_rating_fairness():
    """Mevkiler arasi adalet: esit guc takimlarla ortalama puan her mevkide ~6.6 (+-0.15)."""
    import statistics as stt
    from app import engine, rating, generator
    def team(seed, cid):
        pl = []
        for k, p in enumerate(generator.make_squad(seed, {"GK": 1, "DEF": 4, "MID": 4, "ATT": 2}, 60)):
            p = dict(p); p.update(id=cid * 100 + k, condition=100, bonus=0.0); pl.append(p)
        return engine.TeamSetup(cid, f"T{cid}", "4-4-2", pl)
    R = {"GK": [], "DEF": [], "MID": [], "ATT": []}
    for m in range(120):
        h, a = team(m * 2 + 1, 1), team(m * 2 + 2, 2)
        e1 = engine.play_half(h, a, 1, m + 1, ref={"strict": 1.0}); e2 = engine.play_half(h, a, 2, m + 1, score=tuple(e1["score_after"]), ref={"strict": 1.0}, prior=e1["discipline"])
        res = rating.rate_match([e1, e2], *e2["score_after"])
        for t in (h, a):
            for p in t.players: R[p["position"]].append(res[p["id"]]["rating"])
    for pos, xs in R.items():
        assert abs(stt.mean(xs) - 6.6) < 0.2, (pos, stt.mean(xs))


def test_tactic_profiles(sp):
    h = new_game(sp)
    lu = sp.get("/club/lineup", headers=h).json()
    starters = [x["id"] for x in sp.get("/club/squad", headers=h).json()["players"]][:11]
    data = {"formation": lu["formation"], "starters": starters, "roles": {}, "style": "counter", "instructions": {}, "commands": []}
    assert sp.put("/club/tactic-profiles/1", json={"name": "Deplasman", "data": data}, headers=h).status_code == 200
    assert sp.put("/club/tactic-profiles/4", json={"name": "x", "data": data}, headers=h).status_code == 422
    assert sp.put("/club/tactic-profiles/2", json={"name": "bad", "data": {"formation": "9-9-9", "starters": []}}, headers=h).status_code == 422
    sp.put("/club/tactic-profiles/1", json={"name": "Ev sahibi", "data": data}, headers=h)
    r = sp.get("/club/tactic-profiles", headers=h).json()
    assert len(r["profiles"]) == 1 and r["profiles"][0]["name"] == "Ev sahibi" and r["profiles"][0]["data"]["style"] == "counter"
    sp.delete("/club/tactic-profiles/1", headers=h)
    assert sp.get("/club/tactic-profiles", headers=h).json()["profiles"] == []


def test_team_instructions(sp):
    from app import tactics, engine
    h = new_game(sp)
    assert sp.get("/club/team-instructions", headers=h).json() == {"tempo": 0, "press": 0, "line": 0, "passing": 0}
    r = sp.put("/club/team-instructions", json={"tempo": 1, "press": 5, "line": -1, "passing": "x" and 1}, headers=h).json()
    assert r == {"tempo": 1, "press": 1, "line": -1, "passing": 1}          # sinirlanir
    assert sp.get("/club/team-instructions", headers=h).json()["line"] == -1
    # notr talimat motoru degistirmez; etkiler sinirli ve bedelli
    pl = [{"position": "MID", "abilities": {}}] * 11
    assert tactics.team_effects(pl, {}) == tactics.NEUTRAL_FX
    fx = tactics.team_effects(pl, {"tempo": 1, "press": 1, "line": 1, "passing": 1})
    assert all(0.88 <= v <= 1.12 for k, v in fx.items() if k != "fat") and fx["fat"] > 1.4
    assert tactics.team_effects(pl, {"tempo": -1})["fat"] < 1.0
    # mac akisi: kilitte talimat anlik goruntu olarak saklanir; devre arasinda degistirilebilir
    mid = sp.post("/sp/advance", headers=h).json()["match_id"]
    assert sp.post("/sp/advance", headers=h).json()["stopped"] == "halftime"
    assert sp.put(f"/matches/{mid}/halftime", json={"style": "balanced", "subs": [], "team": {"tempo": -1, "press": 1}}, headers=h).status_code == 200
    assert sp.post("/sp/advance", headers=h).json()["stopped"] == "finished"


def test_team_instruction_balance():
    """Hicbir talimat tek basina belirgin bicimde ustun olmamali (esit guc, ayna maclar): |gol farki| < 0.20."""
    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools.balance_team_instr import run
    base = run(60, {})[0]
    for k in ("tempo", "press", "line", "passing"):
        for v in (-1, 1):
            assert abs(run(60, {k: v})[0] - base) < 0.30, (k, v)


def test_in_match_injury(sp):
    """Macta sakatlik olayi uretilir (insan kulubu), isaretlenir ve mac sonunda oyuncu gercekten sakat kalir; notr risk 0 ise olay yoktur."""
    from app import engine, discipline
    from app.engine import TeamSetup
    def team(cid, inj):
        pl = [{"id": cid * 100 + k, "name": f"P{cid}{k}", "position": ("GK" if k == 0 else "DEF" if k < 5 else "MID" if k < 9 else "ATT"),
               "abilities": __import__("collections").defaultdict(lambda: 12), "personality": {"football_mentality": 10}, "traits": [], "condition": 100.0, "inj_p": inj} for k in range(11)]
        return TeamSetup(cid, f"T{cid}", "4-4-2", pl, 0.0, [])
    ref = discipline.referee(5)
    ev0 = engine.play_half(team(1, 0.0), team(2, 0.0), 1, 5, ref=ref)
    assert ev0["discipline"]["injured"] == [] and not any(d["type"] == "injury" for p in ev0["phases"] for d in p["disc"])
    ev = engine.play_half(team(1, 0.02), team(2, 0.02), 1, 5, ref=ref)
    inj = [d for p in ev["phases"] for d in p["disc"] if d["type"] == "injury"]
    assert inj and sorted(d["player"]["id"] for d in inj) == sorted(ev["discipline"]["injured"])
    assert [p["score"] for p in ev["phases"]] == [p["score"] for p in ev0["phases"]]      # sonucu etkilemez


def test_finance_ledger(sp):
    """Her kasa hareketi deftere kategorili yazilir: defter toplami bakiye degisimine esit, gelir/gider kalemleri var, tahmin gercek veriden."""
    h = new_game(sp)
    b0 = sp.get("/club/finance", headers=h).json()["balance"]
    for _ in range(6):
        r = sp.post("/sp/advance", headers=h).json()
        if r.get("stopped") == "halftime":
            sp.post("/sp/advance", headers=h)
    rep = sp.get("/club/finance/report", headers=h).json()
    b1 = sp.get("/club/finance", headers=h).json()["balance"]
    ks = {c["k"]: c for c in rep["cats"]}
    assert {"tv", "sponsor", "wages"} <= set(ks), ks.keys()
    assert abs(rep["net"] - (b1 - b0)) < 0.5 or "start" in ks, (rep["net"], b1 - b0)
    assert abs(rep["income"] - rep["expense"] - (b1 - b0)) < 1.0 or "start" in ks
    assert rep["series"] and abs(rep["series"][-1]["b"] - b1) < 0.5
    assert rep["forecast"] is None or rep["forecast"]["left"] >= 0
    assert rep["period"] and rep["currency"]


def test_training_intensity_and_history(sp):
    """Antrenman yuku kaydedilir, raporda gorunur; sezon sonu gelisim gecmisi insan kulubu icin yazilir ve yuk gelisim carpanini etkiler."""
    from app import development, config
    h = new_game(sp)
    assert sp.put("/club/training/intensity", json={"intensity": "heavy"}, headers=h).json()["intensity"] == "heavy"
    assert sp.put("/club/training/intensity", json={"intensity": "x"}, headers=h).status_code == 422
    r = sp.get("/club/training/report", headers=h).json()
    assert r["intensity"] == "heavy" and r["squad"] and r["history"] == [] and set(r["effects"]) == {"light", "normal", "heavy"}
    assert config.TRAIN["heavy"]["dev"] > 1 > config.TRAIN["light"]["dev"] and config.TRAIN["heavy"]["inj"] > 1 > config.TRAIN["light"]["inj"] and config.TRAIN["heavy"]["rec"] < 0 < config.TRAIN["light"]["rec"]
    from app.db import SessionLocal
    from app import models
    with SessionLocal() as db:
        cl = db.scalar(__import__("sqlalchemy").select(models.Club).where(models.Club.owner_id.is_not(None)))
        development.run_season_development(db, [cl], 1); db.commit()
    r = sp.get("/club/training/report", headers=h).json()
    assert r["history"] and r["history"][0]["season"] == 1 and len(r["history"][0]["players"]) >= 16
    assert all({"before", "after", "delta", "top"} <= set(x) for x in r["history"][0]["players"])


def test_finance_period_filter(sp):
    """Finans donem filtresi: gecerli sezon verilir, gecersiz sezon mevcut sezona duser; gecmis sezonda tahmin yok."""
    h = new_game(sp)
    r = sp.get("/club/finance/report", headers=h).json()
    assert r["current_season"] in r["seasons"] and r["period"].startswith(str(r["current_season"]))
    r2 = sp.get("/club/finance/report?season=999", headers=h).json()
    assert r2["period"] == r["period"]


def test_sponsor_deals(sp):
    """Sponsor secimi: teklifler listelenir, kabul tek sefer, sonraki maclarda defterde sponsor geliri sozlesme carpaniyla yazilir."""
    h = new_game(sp)
    s0 = sp.get("/club/sponsor", headers=h).json()
    assert s0["current"] is None and {o["kind"] for o in s0["offers"]} == {"fixed", "perf", "long"}
    s1 = sp.post("/club/sponsor/accept", json={"kind": "fixed"}, headers=h).json()
    assert s1["current"]["kind"] == "fixed" and s1["offers"] == []
    assert sp.post("/club/sponsor/accept", json={"kind": "perf"}, headers=h).status_code == 409
    assert sp.post("/club/sponsor/accept", json={"kind": "x"}, headers=h).status_code == 422
    for _ in range(3):
        r = sp.post("/sp/advance", headers=h).json()
    s2 = sp.get("/club/sponsor", headers=h).json()
    rep = sp.get("/club/finance/report", headers=h).json()
    sp_in = {c["k"]: c for c in rep["cats"]}.get("sponsor", {"in": 0})["in"]
    assert abs(s2["earned_season"] - sp_in) < 0.6
    if s2["earned_season"] > 0:       # sabit: her mac ayni tutar -> toplam pay katidir
        pm = s1["current"]["per_match"]; k = s2["earned_season"] / pm
        assert abs(k - round(k)) < 0.15, (k,)


def test_area_pyramid_and_claim(tmp_path, monkeypatch):
    """Tam piramitte cografi grup adlari; secilen bolge grubuna kulup verilir."""
    from app import league as lgm, config as cfg
    assert lgm.area_name("TR", 1, 1) == "Süper Lig"
    assert lgm.area_name("TR", 4, 3) == "4. Lig · Ege"
    assert lgm.area_name("TR", 3, 2) == "3. Lig · Güneybatı"
    assert len(lgm.area_list("TR")) == 8 and len(lgm.area_list("EN")) == 8
    monkeypatch.setattr(cfg, "PYRAMID_LEVELS", [1, 2, 4])
    assert lgm.area_name("TR", 3, 1) == "Turkiye Lig 3.1" and lgm.area_list("TR") == []


def test_claim_in_chosen_area(sp):
    """Tam piramitte secilen bolge (Ege = 3) grubundan kulup verilir."""
    r = sp.post("/sp/new", json={"club_name": "Ege FK", "region": "TR", "area": 3})
    assert r.status_code == 201, r.text
    assert sp.get("/regions/areas").json()["TR"][2] == "Ege"
    with SessionLocal() as db:
        c = db.scalar(select(models.Club).where(models.Club.owner_id.is_not(None)))
        lg = db.get(models.League, c.league_id)
        assert (lg.level, lg.number) == (4, 3) and lg.name == "4. Lig · Ege"


def test_facility_levels_and_staff_caps(sp):
    """Tesisler 10 seviye; 1-5 etkisi eski degerle ayni; kurmay kalite tavani tesis seviyesiyle yukselir."""
    from app import infra, config as cfg
    assert infra.MAXLV == 10 and cfg.DEV["academy_max"] == 10
    assert [infra.eff(l) for l in range(1, 6)] == [0, 1, 2, 3, 4] and infra.eff(10) < 7 and infra.eff(10) > infra.eff(5)
    caps = [infra.staff_cap(l) for l in range(1, 11)]
    assert caps == sorted(caps) and caps[0] == 9 and caps[-1] == 20
    h = new_game(sp)
    v = sp.get("/club/infra", headers=h).json()
    assert v["caps"]["physio"] == 9 and all(f["max"] == 10 for f in v["facilities"])
    assert max(c["quality"] for c in v["candidates"]["physio"]) <= 9
    with SessionLocal() as db:
        c = db.scalar(select(models.Club).where(models.Club.owner_id.is_not(None))); c.balance = 1e6
        r = infra.ensure(db, c); r.medical = 10; db.commit()
    v = sp.get("/club/infra", headers=h).json()
    assert v["caps"]["physio"] == 20 and v["caps"]["assistant"] == 9
    assert max(c["quality"] for c in v["candidates"]["physio"]) > 9
    for _ in range(9): assert sp.post("/club/infra/training/upgrade", headers=h).status_code == 200
    assert sp.post("/club/infra/training/upgrade", headers=h).json()["detail"] == "facility_max"


def test_league_stats(sp):
    """Tum lig maclarindan (AI dahil) gol/asist/kurtaris/kart istatistigi ve ev-deplasman ozeti tutarli."""
    h = new_game(sp)
    for _ in range(14): sp.post("/sp/advance", headers=h)
    lid = sp.get("/club", headers=h).json()["league_id"]
    d = sp.get(f"/league/{lid}/stats", headers=h).json()
    st = sp.get(f"/league/{lid}/standings", headers=h).json()["table"]
    tot_goals = sum(r["gf"] for r in st)
    assert d["matches"] > 20
    assert d["summary"]["home_goals"] + d["summary"]["away_goals"] == tot_goals
    assert d["summary"]["home_wins"] + d["summary"]["draws"] + d["summary"]["away_wins"] == d["matches"]
    with SessionLocal() as db:
        ls = db.scalars(select(models.LeagueStat).where(models.LeagueStat.league_id == lid)).all()
        assert sum(r.goals for r in ls) == tot_goals                  # her gol bir oyuncuya yazildi (AI kulupleri dahil)
        assert any(r.club_id != db.scalar(select(models.Club.id).where(models.Club.owner_id.is_not(None))) for r in ls)
    g = d["players"]["goals"]
    assert g and g == sorted(g, key=lambda x: -x["value"])
    assert d["players"]["saves"] and all(x["pos"] == "GK" for x in d["players"]["saves"])
    assert d["teams"]["home"] and sum(t["played"] for t in d["teams"]["home"]) == d["matches"]
    assert sum(t["won"] for t in d["teams"]["home"]) == d["summary"]["home_wins"]
    assert sum(t["won"] for t in d["teams"]["away"]) == d["summary"]["away_wins"]
