"""Kullanici turnuvasi: 4/8/16 takim, tek maclik eleme; maclar hazirlik maci kurallariyla (lige/cezaya yansimaz) oynanir.
Esitlikte penalti (guc farkli hafif etkili). Yalniz online."""
import random
from datetime import timedelta
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from . import models, config, clock, friendly, scheduler, continental

SIZES = (4, 8, 16)
LEAGUE_SIZES = (4, 6, 8)
OPEN_HOURS = 48


class TourneyError(Exception): pass


def entries(db: Session, tid: int):
    return db.scalars(select(models.TournamentEntry).where(models.TournamentEntry.tournament_id == tid).order_by(models.TournamentEntry.id)).all()


def active_for(db: Session, club_id: int):
    """Kulubun acik/suren bir turnuvadaki kaydi."""
    for e in db.scalars(select(models.TournamentEntry).where(models.TournamentEntry.club_id == club_id, models.TournamentEntry.out_round.is_(None))).all():
        t = db.get(models.UserTournament, e.tournament_id)
        if t and t.status in ("open", "running"): return t
    return None


def fmt_of(db: Session, tid: int) -> str:
    f = db.get(models.TournamentFormat, tid)
    return f.fmt if f else "knockout"


def create(db: Session, club, name: str, size: int, fmt: str = "knockout"):
    if config.OFFLINE: raise TourneyError("online_only")
    name = " ".join(name.split()); low = name.lower()
    if not (3 <= len(name) <= 32) or "http" in low or "www." in low: raise TourneyError("bad_name")
    if fmt not in ("knockout", "league"): raise TourneyError("bad_size")
    if size not in (LEAGUE_SIZES if fmt == "league" else SIZES): raise TourneyError("bad_size")
    if active_for(db, club.id): raise TourneyError("already_in")
    t = models.UserTournament(name=name, creator_club_id=club.id, size=size); db.add(t); db.flush()
    if fmt == "league": db.add(models.TournamentFormat(tournament_id=t.id, fmt="league"))
    db.add(models.TournamentEntry(tournament_id=t.id, club_id=club.id)); db.commit(); return t


def join(db: Session, club, tid: int):
    t = db.get(models.UserTournament, tid)
    if not t or t.status != "open": raise TourneyError("not_open")
    if active_for(db, club.id): raise TourneyError("already_in")
    db.add(models.TournamentEntry(tournament_id=t.id, club_id=club.id)); db.flush()
    if len(entries(db, t.id)) >= t.size: _start(db, t)
    db.commit(); return t


def leave(db: Session, club, tid: int):
    t = db.get(models.UserTournament, tid)
    e = db.scalar(select(models.TournamentEntry).where(models.TournamentEntry.tournament_id == tid, models.TournamentEntry.club_id == club.id))
    if not t or not e or t.status != "open": raise TourneyError("not_open")
    db.delete(e); db.flush()
    if not entries(db, t.id): t.status = "cancelled"
    elif t.creator_club_id == club.id: t.creator_club_id = entries(db, t.id)[0].club_id
    db.commit()


def expire_open(db: Session) -> int:
    n = 0
    for t in db.scalars(select(models.UserTournament).where(models.UserTournament.status == "open")).all():
        if clock.now() - t.created_at > timedelta(hours=OPEN_HOURS): t.status = "cancelled"; n += 1
    return n


def _start(db: Session, t):
    ids = [e.club_id for e in entries(db, t.id)]
    random.Random(t.id * 7919).shuffle(ids)
    t.status = "running"; t.round = 1
    for c in ids: scheduler.notify(db, c, "tourney_start", {"name": t.name})
    if fmt_of(db, t.id) == "league": return _make_league(db, t, ids)
    _make_round(db, t, ids, 1)


def _make_league(db: Session, t, ids):
    """Cember yontemi: n takim icin n-1 tur; tek sayida takimda bay gecen tur olur (bu surumde yalniz cift boyut)."""
    arr = list(ids); n = len(arr)
    for r in range(1, n):
        for k in range(n // 2):
            a, b = arr[k], arr[n - 1 - k]
            if r % 2 == 0: a, b = b, a
            home = db.get(models.Club, a); lg = db.get(models.League, home.league_id)
            ko = friendly.slot(db, a, b)
            m = models.Match(league_id=lg.id, season=lg.season, round=0, home_id=a, away_id=b, kickoff_utc=ko, kind="friendly", seed=random.randint(1, 2**31 - 1))
            db.add(m); db.flush(); db.add(models.TournamentMatch(tournament_id=t.id, match_id=m.id, round=r))
        arr = [arr[0]] + [arr[-1]] + arr[1:-1]
    t.round = n - 1


def table(db: Session, t):
    rows = {e.club_id: {"club_id": e.club_id, "club": db.get(models.Club, e.club_id).name, "p": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "pts": 0} for e in entries(db, t.id)}
    for x in db.scalars(select(models.TournamentMatch).where(models.TournamentMatch.tournament_id == t.id)).all():
        m = db.get(models.Match, x.match_id)
        if m.status != "finished" or x.winner_club_id is None: continue
        for c, gf, ga in ((m.home_id, m.home_goals, m.away_goals), (m.away_id, m.away_goals, m.home_goals)):
            r = rows.get(c)
            if not r: continue
            r["p"] += 1; r["gf"] += gf; r["ga"] += ga
            if gf > ga: r["w"] += 1; r["pts"] += 3
            elif gf == ga: r["d"] += 1; r["pts"] += 1
            else: r["l"] += 1
    return sorted(rows.values(), key=lambda r: (-r["pts"], -(r["gf"] - r["ga"]), -r["gf"], r["club_id"]))


def _make_round(db: Session, t, ids, rnd: int):
    for k in range(0, len(ids), 2):
        a, b = ids[k], ids[k + 1]
        home = db.get(models.Club, a); lg = db.get(models.League, home.league_id)
        ko = friendly.slot(db, a, b)
        m = models.Match(league_id=lg.id, season=lg.season, round=0, home_id=a, away_id=b, kickoff_utc=ko, kind="friendly", seed=random.randint(1, 2**31 - 1))
        db.add(m); db.flush(); db.add(models.TournamentMatch(tournament_id=t.id, match_id=m.id, round=rnd))
        for c, o in ((a, b), (b, a)):
            scheduler.notify(db, c, "tourney_next", {"name": t.name, "round": rnd, "opp": db.get(models.Club, o).name, "kickoff": ko.isoformat() + "Z"})


def on_match_finished(db: Session, match):
    tm = db.scalar(select(models.TournamentMatch).where(models.TournamentMatch.match_id == match.id))
    if not tm: return
    t = db.get(models.UserTournament, tm.tournament_id)
    hg, ag = match.home_goals, match.away_goals
    if fmt_of(db, t.id) == "league":
        tm.winner_club_id = match.home_id if hg > ag else match.away_id if ag > hg else 0      # 0 = beraberlik (oynandi)
        db.flush()
        if all(x.winner_club_id is not None for x in db.scalars(select(models.TournamentMatch).where(models.TournamentMatch.tournament_id == t.id)).all()):
            tb = table(db, t); t.status = "done"; t.champion_club_id = tb[0]["club_id"]
            for e in entries(db, t.id): scheduler.notify(db, e.club_id, "tourney_end", {"name": t.name, "champion": tb[0]["club"], "mine": e.club_id == tb[0]["club_id"]})
        return
    w = match.home_id if hg > ag else match.away_id if ag > hg else continental._penalties(db, match, match.home_id, match.away_id)
    tm.winner_club_id = w
    loser = match.away_id if w == match.home_id else match.home_id
    le = db.scalar(select(models.TournamentEntry).where(models.TournamentEntry.tournament_id == t.id, models.TournamentEntry.club_id == loser))
    if le: le.out_round = tm.round
    db.flush()
    rm = db.scalars(select(models.TournamentMatch).where(models.TournamentMatch.tournament_id == t.id, models.TournamentMatch.round == tm.round).order_by(models.TournamentMatch.id)).all()
    if any(x.winner_club_id is None for x in rm): return
    winners = [x.winner_club_id for x in rm]
    if len(winners) == 1:
        t.status = "done"; t.champion_club_id = winners[0]
        for e in entries(db, t.id): scheduler.notify(db, e.club_id, "tourney_end", {"name": t.name, "champion": db.get(models.Club, winners[0]).name, "mine": e.club_id == winners[0]})
        return
    t.round += 1; _make_round(db, t, winners, t.round)


def view(db: Session, t, me_id: int):
    name = lambda c: db.get(models.Club, c).name if db.get(models.Club, c) else "?"
    es = entries(db, t.id)
    ms = db.scalars(select(models.TournamentMatch).where(models.TournamentMatch.tournament_id == t.id).order_by(models.TournamentMatch.round, models.TournamentMatch.id)).all()
    rounds = {}
    for x in ms:
        m = db.get(models.Match, x.match_id)
        rounds.setdefault(x.round, []).append({"match_id": m.id, "home": name(m.home_id), "away": name(m.away_id), "home_id": m.home_id, "away_id": m.away_id, "status": m.status,
                                               "hg": m.home_goals, "ag": m.away_goals, "winner": name(x.winner_club_id) if x.winner_club_id else None, "draw": x.winner_club_id == 0,
                                               "kickoff_utc": m.kickoff_utc.isoformat() + "Z"})
    lg = fmt_of(db, t.id) == "league"
    return {"fmt": "league" if lg else "knockout", "table": table(db, t) if lg and t.status != "open" else None, "id": t.id, "name": t.name, "size": t.size, "status": t.status, "round": t.round, "n": len(es), "creator": name(t.creator_club_id),
            "champion": name(t.champion_club_id) if t.champion_club_id else None, "joined": any(e.club_id == me_id for e in es),
            "teams": [{"club_id": e.club_id, "club": name(e.club_id), "out": e.out_round} for e in es],
            "rounds": [{"round": r, "matches": v} for r, v in sorted(rounds.items())]}
