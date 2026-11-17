"""Hesap silme: kisisel veri silinir, kulup yapay zekaya birakilir (oyun butunlugu icin)."""
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from . import models


def delete_account(db: Session, user: models.User) -> None:
    uid = user.id
    club = db.scalar(select(models.Club).where(models.Club.owner_id == uid))
    if club:
        from . import community, utourney
        if community.membership(db, club.id): community.leave(db, club)
        t = utourney.active_for(db, club.id)
        if t and t.status == "open":
            utourney.leave(db, club, t.id)
        db.execute(delete(models.Friendship).where(models.Friendship.club_id == club.id))
        for ch in db.scalars(select(models.FriendlyChallenge).where(models.FriendlyChallenge.status == "pending", (models.FriendlyChallenge.from_club_id == club.id) | (models.FriendlyChallenge.to_club_id == club.id))).all():
            ch.status = "cancelled"
        club.owner_id = None            # kulup yapay zeka yonetimine doner; sahip kimligi kalmaz
    for m in (models.Friendship, models.UserActivity, models.ChatMute, models.ChannelMessage):
        db.execute(delete(m).where(m.user_id == uid))
    for m in (models.DeviceToken, models.Notification, models.CoachGoal, models.BoardRequest, models.CoachLog):
        db.execute(delete(m).where(m.user_id == uid))
    db.execute(delete(models.Coach).where(models.Coach.user_id == uid))
    db.delete(user)
    db.commit()
