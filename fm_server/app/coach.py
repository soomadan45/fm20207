"""Teknik direktor kariyeri: TD puani, lisans, hedefler, yonetim talepleri, ozellikler, mac ici hamleler (belge bolum 13)."""
import json, os
from datetime import datetime, timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import clock, config, models

K = config.COACH


def get_coach(db: Session, user_id: int) -> models.Coach:
    c = db.get(models.Coach, user_id)
    if not c:
        c = models.Coach(user_id=user_id, attr_points={a: 0 for a in K["attrs"]}); db.add(c); db.flush()
    return c


def attr_cap(c: models.Coach) -> int: return K["caps"][c.license]


def attr_levels(c: models.Coach) -> dict:
    cap = attr_cap(c)
    return {a: min(cap, K["attr_start"] + (c.attr_points or {}).get(a, 0) // K["attr_per"]) for a in K["attrs"]}


def add_points(db: Session, c: models.Coach, source: str, pts: int, note: str = "", attr: str | None = None, match_id: int | None = None):
    c.td_points = max(0, c.td_points + pts)
    if attr and pts > 0:
        ap = dict(c.attr_points or {}); ap[attr] = ap.get(attr, 0) + pts; c.attr_points = ap
    db.add(models.CoachLog(user_id=c.user_id, source=source, points=pts, note=note, match_id=match_id))
    _check_license(db, c)


def _check_license(db: Session, c: models.Coach):
    best = ""
    for name, pts, goals, seasons, _ in K["licenses"]:
        if c.td_points >= pts and c.goals_done >= goals and c.seasons_full >= seasons and (name != "C" or c.tutorial_done):
            best = name
    order = [""] + [x[0] for x in K["licenses"]]
    if order.index(best) > order.index(c.license):
        c.license = best
        d = dict(c.license_dates or {}); d[best] = clock.now().date().isoformat(); c.license_dates = d
        db.add(models.Notification(user_id=c.user_id, kind="coach_license", payload={"license": best}))


def next_license(c: models.Coach):
    order = [""] + [x[0] for x in K["licenses"]]
    i = order.index(c.license)
    if i + 1 >= len(order): return None
    name, pts, goals, seasons, _ = K["licenses"][i]
    return {"license": name, "points": pts, "goals": goals, "seasons": seasons, "tutorial": name == "C"}


def complete_tutorial(db, c):
    if c.tutorial_done: return False
    c.tutorial_done = True; add_points(db, c, "tutorial", K["tutorial_points"], "7 günlük öğretici", "management"); return True


def coach_mult(c: models.Coach, avg_mentality: float) -> float:
    """m_td = 1 + 0.03 * A * (0.3 + 0.7 * fit); fit = 1 - |takim mentalitesi - felsefe beklentisi| / 10 (belge 13.4)."""
    lv = attr_levels(c)
    A = sum(lv.values()) / len(lv) / 20.0
    fit = max(0.0, min(1.0, 1 - abs(avg_mentality - K["mentality_expect"][c.philosophy]) / 10))
    return 1 + K["m_td_max"] * A * (0.3 + 0.7 * fit)


# ---------- hedefler ----------
def add_goal(db, c: models.Coach, kind: str, season: int) -> models.CoachGoal:
    if kind not in config.GOALS: raise ValueError("unknown_goal")
    act = db.scalars(select(models.CoachGoal).where(models.CoachGoal.user_id == c.user_id, models.CoachGoal.status == "active")).all()
    if len(act) >= K["max_goals"]: raise ValueError("too_many_goals")
    same = db.scalars(select(models.CoachGoal).where(models.CoachGoal.user_id == c.user_id, models.CoachGoal.kind == kind, models.CoachGoal.season == season)).all()
    if len(same) >= K["goal_kind_per_season"]: raise ValueError("goal_kind_limit")
    if any(g.kind == kind for g in act): raise ValueError("goal_already_active")
    title, target, pts = config.GOALS[kind]
    g = models.CoachGoal(user_id=c.user_id, kind=kind, season=season, target=target, points=pts); db.add(g); db.flush()
    return g


def _finish_goal(db, c, g):
    g.status = "done"; c.goals_done += 1
    add_points(db, c, "goal", g.points, config.GOALS[g.kind][0], K["attr_for"][g.kind])
    db.add(models.Notification(user_id=c.user_id, kind="coach_goal", payload={"goal": g.kind, "points": g.points}))


def on_promote(db, club: models.Club):
    if club.owner_id is None: return
    c = get_coach(db, club.owner_id)
    for g in db.scalars(select(models.CoachGoal).where(models.CoachGoal.user_id == c.user_id, models.CoachGoal.status == "active", models.CoachGoal.kind == "promote")).all():
        g.progress += 1
        if g.progress >= g.target: _finish_goal(db, c, g)


# ---------- mac sonu ----------
def _chances(match_id: int, half: int, side: str) -> int | None:
    from . import runner
    path = runner.event_path(match_id, half)
    if not os.path.exists(path): return None
    with open(path) as f: ev = json.load(f)
    mine = sum(1 for p in ev["phases"] if p["possession"] == side and p["outcome"] != "none")
    opp = sum(1 for p in ev["phases"] if p["possession"] != side and p["outcome"] != "none")
    return mine - opp


def _moves(db, c, match, side: str):
    """Devre arasi mudahale puani: ikinci yarida net pozisyon farki ilk yariya gore en az 2 artarsa +3; giren oyuncu varsa ve fark artarsa +2 (maçta en çok 10, haftada 25)."""
    ht = (match.halftime or {}).get(side) or {}
    if not ht: return []
    changed = bool(ht.get("formation")) or ht.get("style", "balanced") != "balanced"
    subs = bool(ht.get("subs"))
    if not (changed or subs): return []
    d1, d2 = _chances(match.id, 1, side), _chances(match.id, 2, side)
    if d1 is None or d2 is None: return []
    pts = []
    if changed and d2 - d1 >= 2: pts.append((3, "Devre arası taktik değişikliği işe yaradı"))
    if subs and d2 > d1: pts.append((2, "Oyuncu değişikliği baskıyı artırdı"))
    week = db.scalars(select(models.CoachLog).where(models.CoachLog.user_id == c.user_id, models.CoachLog.source == "move",
                                                    models.CoachLog.created_at >= clock.now() - timedelta(days=7))).all()
    room_w = K["move_week_cap"] - sum(x.points for x in week)
    out = []; total = 0
    for p, note in pts:
        p = min(p, K["move_match_cap"] - total, room_w - total)
        if p > 0: total += p; out.append((p, note))
    return out


def on_match_finished(db: Session, match: models.Match, club: models.Club, side: str, my_goals: int, opp_goals: int, final_xi: list[int]):
    if club.owner_id is None or match.kind == "friendly": return
    c = get_coach(db, club.owner_id)
    season = match.season
    # mac ici hamleler
    report = []
    for p, note in _moves(db, c, match, side):
        add_points(db, c, "move", p, note, "tactics", match.id); report.append({"points": p, "note": note})
    if report:
        st = dict(match.state or {}); cr = dict(st.get("coach_report", {})); cr[side] = report; st["coach_report"] = cr; match.state = st
    # hedefler
    xi = sorted(final_xi)
    for g in db.scalars(select(models.CoachGoal).where(models.CoachGoal.user_id == c.user_id, models.CoachGoal.status == "active")).all():
        if g.kind == "unbeaten": g.progress = g.progress + 1 if my_goals >= opp_goals else 0
        elif g.kind == "goals": g.progress += my_goals
        elif g.kind == "clean": g.progress += 1 if opp_goals == 0 else 0
        elif g.kind == "same_xi":
            if g.data.get("xi") == xi: g.progress += 1
            else: g.progress = 1; g.data = {"xi": xi}
        elif g.kind == "bond":
            rows = db.scalars(select(models.PairBond).where(models.PairBond.club_id == club.id)).all(); s = set(xi)
            v = [r.value for r in rows if r.player_a in s and r.player_b in s]
            if v and sum(v) / len(v) >= 60: g.progress = 1
        else: continue
        if g.progress >= g.target: _finish_goal(db, c, g)
    _requests(db, c, club, match, my_goals, opp_goals, final_xi)


# ---------- yonetim talepleri ----------
def _requests(db, c, club, match, my, opp, xi):
    from .scheduler import notify
    req = db.scalar(select(models.BoardRequest).where(models.BoardRequest.user_id == c.user_id, models.BoardRequest.status == "active"))
    if req:
        req.matches_left -= 1
        won, nolose = my > opp, my >= opp
        if req.kind == "win_next": ok = won
        elif req.kind == "unbeaten_3":
            req.progress = req.progress + 1 if nolose else -99; ok = req.progress >= 3
        else:   # academy_xi
            ok = bool(db.scalars(select(models.Player.id).where(models.Player.id.in_(xi), models.Player.origin == "academy")).first())
        if ok:
            req.status = "done"; c.board_trust = min(100, c.board_trust + 5)
            add_points(db, c, "request", req.points, f"Yönetim talebi: {req.kind}", config.REQUESTS[req.kind][2]); notify(db, club.id, "board_done", {"kind": req.kind})
        elif req.matches_left <= 0 or req.progress < 0:
            req.status = "failed"; c.board_trust = max(0, c.board_trust - 5)
            add_points(db, c, "request", -10, f"Yönetim talebi başarısız: {req.kind}"); notify(db, club.id, "board_failed", {"kind": req.kind})
        return
    c.since_req += 1
    if c.since_req >= K["request_gap"] and c.req_count < K["max_requests"]:
        kinds = list(config.REQUESTS)
        if c.philosophy == "youth": kinds = ["academy_xi"] + kinds     # felsefeyle celismeyen / uyumlu talep sirasi
        kind = kinds[c.req_count % len(kinds)]
        n, pts, _ = config.REQUESTS[kind]
        db.add(models.BoardRequest(user_id=c.user_id, kind=kind, season=match.season, matches_left=n, points=pts))
        c.req_count += 1; c.since_req = 0
        notify(db, club.id, "board_request", {"kind": kind})


def decline_request(db, c, req) -> bool:
    """True: cezasiz ret. Ikinci ret yonetim guvenini 5 dusurur (TD puani etkilenmez)."""
    req.status = "declined"
    if c.free_declines > 0: c.free_declines -= 1; return True
    c.board_trust = max(0, c.board_trust - 5); return False


def season_end(db: Session, user_ids: list[int]):
    """Sezon gecisi: eski hedefler basarisiz (ceza yok), talep sayaclari sifirlanir, sezon sayisi artar."""
    for c in db.scalars(select(models.Coach).where(models.Coach.user_id.in_(user_ids))).all():
        for g in db.scalars(select(models.CoachGoal).where(models.CoachGoal.user_id == c.user_id, models.CoachGoal.status == "active", models.CoachGoal.kind.in_(["goals", "clean", "unbeaten"]))).all():
            g.status = "failed"
        c.req_count = 0; c.free_declines = 1; c.since_req = 0; c.seasons_full += 1
        _check_license(db, c)
