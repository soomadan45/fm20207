"""Ulusal kupa: bolgedeki kuluplerden tek maclik eleme turnuvasi (cumartesi, 17:00 yerel).
Competition(tier="KUP") + Match(kind="cont"); kita turnuvasi altyapisi (CompEntry, tur ilerletme) yeniden kullanilir."""
import random
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import config, models
from . import continental

TIER = "KUP"
WEEKDAY, HOUR = 5, 17                      # cumartesi 17:00 (lig gunleri sali/cuma/pazar, kita carsamba/persembe ile cakismaz)
MAX_TEAMS = 64
ROUND_WEEKS = [2, 4, 6, 9, 11, 13]         # sezon haftalari; son tur son hafta
# tura ulasana verilen prim (sezon TV gelirinin orani)
PRIZE = {"r64": 0.005, "r32": 0.010, "r16": 0.020, "qf": 0.040, "sf": 0.070, "final": 0.120, "champion": 0.250}
NAMES = {64: "Son 64", 32: "Son 32", 16: "Son 16", 8: "Çeyrek final", 4: "Yarı final", 2: "Final"}


def stage_of(n_teams: int) -> str:
    return {64: "r64", 32: "r32", 16: "r16", 8: "qf", 4: "sf", 2: "final"}[n_teams]


def _time(season_start: datetime, week: int, tz: str) -> datetime:
    base = season_start.date() + timedelta(days=(week - 1) * 7)
    d = base + timedelta(days=(WEEKDAY - base.weekday()) % 7)
    local = datetime(d.year, d.month, d.day, HOUR, tzinfo=ZoneInfo(tz))
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def _week_for(stage: str, size: int) -> int:
    rounds = size.bit_length() - 1                        # 64 -> 6 tur
    idx = {"r64": 0, "r32": 1, "r16": 2, "qf": 3, "sf": 4, "final": 5}[stage] - (6 - rounds)
    return ROUND_WEEKS[len(ROUND_WEEKS) - rounds + idx]


def _add(db, comp, region, home, away, stage, size, n):
    h = db.get(models.Club, home)
    week = _week_for(stage, size)
    db.add(models.Match(league_id=h.league_id, season=comp.season, round=week, kind="cont", comp_id=comp.id, stage=stage, leg=1,
                        home_id=home, away_id=away, kickoff_utc=_time(comp.season_start, week, region.timezone),
                        seed=comp.id * 100000 + week * 100 + n))


def ensure_cup(db: Session, region: models.Region, season: int, season_start: datetime):
    """Bu sezonun kupasini kurar (varsa dokunmaz). Katilimci: insan kulupleri + rastgele ornek, 2'nin kuvveti."""
    if db.scalar(select(models.Competition).where(models.Competition.region_id == region.id,
                                                  models.Competition.season == season, models.Competition.tier == TIER)):
        return None
    lids = [l.id for l in db.scalars(select(models.League).where(models.League.region_id == region.id)).all()]
    clubs = db.scalars(select(models.Club).where(models.Club.league_id.in_(lids))).all()
    size = 2
    while size * 2 <= min(MAX_TEAMS, len(clubs)): size *= 2
    if len(clubs) < 4: return None
    humans = [c.id for c in clubs if c.owner_id is not None][:size]
    rng = random.Random(region.id * 7919 + season)
    others = sorted(c.id for c in clubs if c.id not in set(humans))
    rng.shuffle(others)
    ids = humans + others[:size - len(humans)]
    comp = models.Competition(region_id=region.id, season=season, tier=TIER, stage=stage_of(size), season_start=season_start)
    db.add(comp); db.flush()
    for cid in ids: db.add(models.CompEntry(comp_id=comp.id, club_id=cid, reached=stage_of(size)))
    rng.shuffle(ids)
    for k in range(0, size, 2): _add(db, comp, region, ids[k], ids[k + 1], stage_of(size), size, k // 2)
    db.flush()
    return comp


def on_match_finished(db: Session, m: models.Match):
    """Tek mac: kazanan yazilir; esitlikte penalti."""
    hg, ag = m.home_goals, m.away_goals
    w = m.home_id if hg > ag else m.away_id if ag > hg else continental._penalties(db, m, m.home_id, m.away_id)
    m.state = {**(m.state or {}), "winner": w, "pens": hg == ag}


def advance(db: Session) -> int:
    n = 0
    for comp in db.scalars(select(models.Competition).where(models.Competition.tier == TIER, models.Competition.stage != "done")).all():
        ms = db.scalars(select(models.Match).where(models.Match.comp_id == comp.id, models.Match.stage == comp.stage)).all()
        if not ms or any(x.status != "finished" for x in ms): continue
        region = db.get(models.Region, comp.region_id)
        entries = {e.club_id: e for e in db.scalars(select(models.CompEntry).where(models.CompEntry.comp_id == comp.id)).all()}
        winners = [x.state["winner"] for x in sorted(ms, key=lambda x: x.seed)]
        for x in ms:
            for cid in (x.home_id, x.away_id):
                if cid != x.state["winner"]:
                    entries[cid].out = True
                    oc = db.get(models.Club, cid)
                    if oc.owner_id is not None: db.add(models.Notification(user_id=oc.owner_id, kind="cup_out", payload={"season": comp.season}))
        size0 = len(entries)
        if comp.stage == "final":
            w = winners[0]; comp.champion_id = w; entries[w].reached = "done"
            continental._pay(db, comp, entries[w], PRIZE["champion"]); comp.stage = "done"
            for cid, e in entries.items():
                if cid == w and db.get(models.Club, cid).owner_id is not None:
                    db.add(models.Notification(user_id=db.get(models.Club, cid).owner_id, kind="cup_won", payload={"season": comp.season}))
        else:
            nxt = stage_of(len(winners))
            for k in range(0, len(winners), 2):
                for cid in (winners[k], winners[k + 1]):
                    entries[cid].reached = nxt; continental._pay(db, comp, entries[cid], PRIZE[nxt])
                _add(db, comp, region, winners[k], winners[k + 1], nxt, size0, k // 2)
            comp.stage = nxt
        n += 1
    return n
