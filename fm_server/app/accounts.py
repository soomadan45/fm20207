"""Hesap silme: kisisel veri silinir, kulup yapay zekaya birakilir (oyun butunlugu icin)."""
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from . import models


def delete_account(db: Session, user: models.User) -> None:
    uid = user.id
    club = db.scalar(select(models.Club).where(models.Club.owner_id == uid))
    if club:
        club.owner_id = None            # kulup yapay zeka yonetimine doner; sahip kimligi kalmaz
    for m in (models.DeviceToken, models.Notification, models.CoachGoal, models.BoardRequest, models.CoachLog):
        db.execute(delete(m).where(m.user_id == uid))
    db.execute(delete(models.Coach).where(models.Coach.user_id == uid))
    db.delete(user)
    db.commit()
