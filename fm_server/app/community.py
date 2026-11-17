"""Topluluk: genel sohbet, ittifak sohbeti, duyurular, ittifaklar (yalniz online)."""
from datetime import timedelta
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from . import models, clock, activity

MAX_MEMBERS = 20


class CommunityError(Exception): pass


def clean(text: str) -> str:
    t = " ".join((text or "").split())
    if not t: raise CommunityError("empty")
    low = t.lower()
    if "http" in low or "www." in low or ".com" in low: raise CommunityError("no_links")
    return t


def post(db: Session, user, club, channel: str, text: str):
    if activity.muted(db, user.id): raise CommunityError("muted")
    t = clean(text)
    last = db.scalar(select(func.max(models.ChannelMessage.created_at)).where(models.ChannelMessage.user_id == user.id))
    if last and (clock.now() - last).total_seconds() < 3: raise CommunityError("slow_down")
    m = models.ChannelMessage(channel=channel, user_id=user.id, club_id=club.id, club_name=club.name, text=t, created_at=clock.now())
    db.add(m); db.commit(); return m


def messages(db: Session, channel: str, user_id: int, after: int = 0):
    rows = db.scalars(select(models.ChannelMessage).where(models.ChannelMessage.channel == channel, models.ChannelMessage.hidden == False, models.ChannelMessage.id > after)  # noqa: E712
                      .order_by(models.ChannelMessage.id.desc()).limit(50)).all()
    return [{"id": m.id, "club": m.club_name, "club_id": m.club_id, "text": m.text, "mine": m.user_id == user_id, "at": m.created_at.isoformat()} for m in reversed(rows)]


def membership(db: Session, club_id: int):
    return db.scalar(select(models.AllianceMember).where(models.AllianceMember.club_id == club_id))


def create(db: Session, club, name: str) -> models.Alliance:
    name = " ".join(name.split())
    if not (3 <= len(name) <= 24): raise CommunityError("bad_name")
    low = name.lower()
    if "http" in low or "www." in low or ".com" in low: raise CommunityError("bad_name")
    if membership(db, club.id): raise CommunityError("already_member")
    if db.scalar(select(models.Alliance.id).where(func.lower(models.Alliance.name) == low)): raise CommunityError("name_taken")
    a = models.Alliance(name=name, leader_club_id=club.id); db.add(a); db.flush()
    db.add(models.AllianceMember(alliance_id=a.id, club_id=club.id)); db.commit(); return a


def join(db: Session, club, aid: int):
    a = db.get(models.Alliance, aid)
    if not a: raise CommunityError("no_alliance")
    if membership(db, club.id): raise CommunityError("already_member")
    if db.scalar(select(func.count()).select_from(models.AllianceMember).where(models.AllianceMember.alliance_id == aid)) >= MAX_MEMBERS: raise CommunityError("alliance_full")
    db.add(models.AllianceMember(alliance_id=aid, club_id=club.id)); db.commit()


def leave(db: Session, club):
    m = membership(db, club.id)
    if not m: raise CommunityError("not_member")
    a = db.get(models.Alliance, m.alliance_id); db.delete(m); db.flush()
    rest = db.scalars(select(models.AllianceMember).where(models.AllianceMember.alliance_id == a.id).order_by(models.AllianceMember.id)).all()
    if not rest: db.delete(a)
    elif a.leader_club_id == club.id: a.leader_club_id = rest[0].club_id
    db.commit()


def kick(db: Session, leader, club_id: int):
    m = membership(db, leader.id)
    if not m: raise CommunityError("not_member")
    a = db.get(models.Alliance, m.alliance_id)
    if a.leader_club_id != leader.id: raise CommunityError("not_leader")
    t = membership(db, club_id)
    if not t or t.alliance_id != a.id or club_id == leader.id: raise CommunityError("no_member")
    db.delete(t); db.commit()
