"""Hazirlik maci (meydan okuma): iki insan kulubu arasi, puana/lige/ceza-sakatliga yansimaz. Yalniz online."""
import random
from datetime import timedelta
from sqlalchemy import select, or_
from sqlalchemy.orm import Session
from . import models, config, clock, scheduler

EXPIRE = timedelta(hours=24)
MAX_PER_DAY = 3


class FriendlyError(Exception): pass


def _busy(db: Session, club_id: int, ko) -> bool:
    for m in db.scalars(select(models.Match).where(models.Match.status != "finished", or_(models.Match.home_id == club_id, models.Match.away_id == club_id))).all():
        if abs((m.kickoff_utc - ko).total_seconds()) < 2 * 3600: return True
    return False


def slot(db: Session, a: int, b: int):
    """Her iki kulubun de bos oldugu, en az 20 dk sonraki ilk 15 dk'lik dilim (en cok 3 gun)."""
    t = clock.now() + timedelta(minutes=config.LOCK_MINUTES_BEFORE + 10)
    t = t.replace(second=0, microsecond=0) + timedelta(minutes=(15 - t.minute % 15) % 15)
    for _ in range(3 * 24 * 4):
        if not _busy(db, a, t) and not _busy(db, b, t): return t
        t += timedelta(minutes=15)
    raise FriendlyError("no_slot")


def expire_old(db: Session) -> int:
    n = 0
    for ch in db.scalars(select(models.FriendlyChallenge).where(models.FriendlyChallenge.status == "pending")).all():
        if clock.now() - ch.created_at > EXPIRE: ch.status = "expired"; n += 1
    return n


def challenge(db: Session, me: models.Club, other_id: int) -> models.FriendlyChallenge:
    if config.OFFLINE: raise FriendlyError("online_only")
    o = db.get(models.Club, other_id)
    if not o or o.owner_id is None or o.id == me.id: raise FriendlyError("no_peer")
    day = clock.now() - timedelta(days=1)
    if len(db.scalars(select(models.FriendlyChallenge.id).where(models.FriendlyChallenge.from_club_id == me.id, models.FriendlyChallenge.created_at > day)).all()) >= MAX_PER_DAY:
        raise FriendlyError("daily_limit")
    if db.scalar(select(models.FriendlyChallenge.id).where(models.FriendlyChallenge.status == "pending",
                 or_((models.FriendlyChallenge.from_club_id == me.id) & (models.FriendlyChallenge.to_club_id == o.id),
                     (models.FriendlyChallenge.from_club_id == o.id) & (models.FriendlyChallenge.to_club_id == me.id)))):
        raise FriendlyError("already_pending")
    ch = models.FriendlyChallenge(from_club_id=me.id, to_club_id=o.id); db.add(ch)
    scheduler.notify(db, o.id, "friendly_challenge", {"club": me.name}); db.commit(); return ch


def accept(db: Session, me: models.Club, ch: models.FriendlyChallenge) -> models.Match:
    if ch.to_club_id != me.id or ch.status != "pending": raise FriendlyError("not_open")
    if clock.now() - ch.created_at > EXPIRE: ch.status = "expired"; db.commit(); raise FriendlyError("expired")
    home = db.get(models.Club, ch.from_club_id); lg = db.get(models.League, home.league_id)
    ko = slot(db, ch.from_club_id, ch.to_club_id)
    m = models.Match(league_id=lg.id, season=lg.season, round=0, home_id=ch.from_club_id, away_id=ch.to_club_id, kickoff_utc=ko,
                     kind="friendly", seed=random.randint(1, 2**31 - 1))
    db.add(m); db.flush(); ch.status = "accepted"; ch.match_id = m.id
    scheduler.notify(db, home.id, "friendly_result", {"club": me.name, "ok": True, "kickoff": ko.isoformat() + "Z"}); db.commit(); return m
