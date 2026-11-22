import random
from test_offline import sp, new_game   # noqa
from app import events, models, history
from app.db import SessionLocal


def test_history_events(sp):
    h = new_game(sp)
    db = SessionLocal()
    try:
        me = db.query(models.Club).filter(models.Club.name == "Yerel FK").one()
        import datetime
        c = events.Ctx(db, me, datetime.datetime(2027, 1, 1), 1)
        assert events._streak_check(c, random.Random(1)) is None and events._legend_check(c, random.Random(1)) is None   # geçmiş yok: olay çıkmaz
        # eski efsane: başka kulüpte oynayan oyuncuya bu kulüp adına 12 gol yaz
        other = db.query(models.Club).filter(models.Club.id != me.id).first(); pl = db.query(models.Player).filter(models.Player.club_id == other.id).first()
        db.add(models.PlayerSeason(player_id=pl.id, season=1, club_id=me.id, club_name=me.name, apps=20, goals=12, assists=3)); db.commit()
        c = events.Ctx(db, me, datetime.datetime(2027, 1, 1), 1)
        w, pr = events._legend_check(c, random.Random(1)); assert pr["pid"] == pl.id and pr["goals"] == 12
        txt, _ = events._legend_res(c, pr, "watch", random.Random(1)); db.commit()
        assert "izleme" in txt and pl.id in __import__("app.rewards", fromlist=["x"]).watch_ids(db, me)
        for k in ("win_streak", "legend_return"):
            d = events.EVENTS[k]; assert d["default"] in {x["id"] for x in d["choices"]}
        assert history.win_streak(db, me) == 0
    finally: db.close()
