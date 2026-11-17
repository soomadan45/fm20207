"""Pasif yonetici takibi (yalniz online mod): son gorulme, durum etiketi, uzun sure gelmeyen kulubun yapay zekaya devri."""
from datetime import timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import models, config, clock

TOUCH_EVERY = timedelta(minutes=10)


def touch(db: Session, user_id: int) -> None:
    if config.OFFLINE: return
    now = clock.now(); a = db.get(models.UserActivity, user_id)
    if a is None: db.add(models.UserActivity(user_id=user_id, last_seen=now)); db.commit()
    elif now - a.last_seen > TOUCH_EVERY: a.last_seen = now; db.commit()


def last_seen(db: Session, user_id: int):
    a = db.get(models.UserActivity, user_id)
    if a: return a.last_seen
    u = db.get(models.User, user_id)
    return u.created_at if u else None


def status(seen, now=None) -> str:
    """online (<10 dk) / active (<3 gun) / idle (<14 gun: 'pasif') / away (daha uzun: 'uzakta')."""
    if seen is None: return "away"
    d = (now or clock.now()) - seen
    return "online" if d < TOUCH_EVERY else "active" if d < timedelta(days=3) else "idle" if d < timedelta(days=14) else "away"


def release_inactive(db: Session, now) -> int:
    """INACTIVE_RELEASE_DAYS gundur gelmeyen yoneticinin kulubu yapay zekaya doner; yonetici donunce yeni kulup kurar."""
    days = config.INACTIVE_RELEASE_DAYS
    if config.OFFLINE or not days: return 0
    n = 0
    for c in db.scalars(select(models.Club).where(models.Club.owner_id.is_not(None))).all():
        seen = last_seen(db, c.owner_id)
        if seen is not None and now - seen > timedelta(days=days):
            db.add(models.Notification(user_id=c.owner_id, kind="club_released", payload={"club": c.name, "days": days}))
            c.owner_id = None; n += 1
    return n


def muted(db: Session, user_id: int) -> bool:
    now = clock.now()
    return db.scalar(select(models.ChatMute.id).where(models.ChatMute.user_id == user_id, models.ChatMute.until > now)) is not None
