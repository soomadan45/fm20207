"""Tek kisilik / cevrimdisi mod: sanal saat, kullanicinin hizinda ilerleme (belge bolum 24).
Ayni sunucu kodu telefonda yerel calisir (FM_MODE=offline); bekleme yok, sonraki olaya atlanir."""
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import clock, config, models, scheduler, cup, security, league as lg

SP_START = datetime(2027, 7, 25)          # oyun baslangic tarihi (sanal)
MAX_STEPS = 600


def _need_offline():
    if not config.OFFLINE:
        raise HTTPException(404, "not_offline_mode")


def load_clock(db: Session):
    gs = db.get(models.GameState, "clock")
    if gs: clock.set_virtual(datetime.fromisoformat(gs.value["now"]))


def _save_clock(db: Session, now: datetime):
    clock.set_virtual(now)
    gs = db.get(models.GameState, "clock")
    if gs: gs.value = {"now": now.isoformat()}
    else: db.add(models.GameState(key="clock", value={"now": now.isoformat()}))
    db.commit()


def _local_user(db: Session):
    return db.scalar(select(models.User).order_by(models.User.id))


def _real_leagues(db: Session):
    return db.scalars(select(models.League).join(models.Region).where(models.Region.code != config.EXT_REGION)).all()


def _next_event(db: Session, now: datetime):
    """(zaman, tur, mac) - 'now'dan sonraki en yakin olay; yoksa None."""
    cands = []
    lock = timedelta(minutes=config.LOCK_MINUTES_BEFORE)
    for m in db.scalars(select(models.Match).where(models.Match.status != "finished")).all():
        if m.status == "scheduled": cands.append((m.kickoff_utc - lock, "lock", m))
        elif m.status == "locked": cands.append((m.kickoff_utc, "half1", m))
        elif m.status == "halftime": cands.append((m.kickoff_utc + timedelta(seconds=config.HALFTIME_AT_SECONDS), "half2", m))
    for L in db.scalars(select(models.Listing).where(models.Listing.status == "open")).all():
        cands.append((L.closes_at, "auction", None))
    leagues = _real_leagues(db)
    if leagues and all(l.status == "ready" for l in leagues):
        cands.append((max(l.season_start for l in leagues) + timedelta(weeks=config.SEASON_WEEKS), "season_end", None))
    cands = [c for c in cands if c[0] > now]
    return min(cands, key=lambda c: c[0]) if cands else None


def _all_ready(db: Session) -> bool:
    ls = _real_leagues(db)
    return bool(ls) and all(l.status == "ready" for l in ls)


def advance(db: Session, user: models.User) -> dict:
    """Kullanici icin bir sonraki duraga kadar ilerler. Duraklar: pre_match, halftime, finished, window, new_season, idle."""
    club = db.scalar(select(models.Club).where(models.Club.owner_id == user.id))
    now = clock.now()
    my = lambda m: club is not None and club.id in (m.home_id, m.away_id)
    was_ready = _all_ready(db)
    season0 = max((l.season for l in _real_leagues(db)), default=1)
    stats_total: dict = {}
    for _ in range(MAX_STEPS):
        ev = _next_event(db, now)
        if ev is None:
            return {"stopped": "idle", "now": now.isoformat(), "stats": stats_total}
        t, kind, m = ev
        # kullanicinin macinda kilit oncesi dur (kadro/komut duzenleme firsati). Ayni anda kilitlenen yapay zeka
        # maclari olay sirasini bozmasin diye: bu adim kullanicinin macini kilitleyecekse once durulur.
        lock = timedelta(minutes=config.LOCK_MINUTES_BEFORE)
        mine_sched = [x for x in db.scalars(select(models.Match).where(models.Match.status == "scheduled")).all() if my(x)]
        if mine_sched:
            mm = min(mine_sched, key=lambda x: x.kickoff_utc)
            tl = mm.kickoff_utc - lock
            pre = tl - timedelta(minutes=1)
            if t >= tl and now < pre:
                _save_clock(db, pre); scheduler.tick(db, pre); db.commit()
                return {"stopped": "pre_match", "match_id": mm.id, "now": pre.isoformat(), "kickoff": mm.kickoff_utc.isoformat()}
        open_before = {x.id for x in db.scalars(select(models.Match).where(models.Match.status != "finished")).all() if my(x)}
        _save_clock(db, t)
        st = scheduler.tick(db, t); db.commit()
        for k, v in st.items():
            if isinstance(v, int): stats_total[k] = stats_total.get(k, 0) + v
        now = t
        mine = [x for x in db.scalars(select(models.Match).where(models.Match.id.in_(open_before))).all()] if open_before else []
        for x in mine:
            if x.status == "halftime":
                return {"stopped": "halftime", "match_id": x.id, "now": now.isoformat(), "score": [x.home_goals, x.away_goals]}
            if x.status == "finished":
                return {"stopped": "finished", "match_id": x.id, "now": now.isoformat(), "score": [x.home_goals, x.away_goals]}
        season1 = max((l.season for l in _real_leagues(db)), default=1)
        if season1 > season0:
            return {"stopped": "new_season", "season": season1, "now": now.isoformat()}
        ready = _all_ready(db)
        if ready and not was_ready:
            return {"stopped": "window", "now": now.isoformat()}
        was_ready = ready
    return {"stopped": "step_limit", "now": now.isoformat()}


class NewGameIn(BaseModel):
    club_name: str = Field(min_length=2, max_length=40)
    region: str = "TR"
    area: int | None = None
    force: bool = False


def mount(app, current_user, get_db, my_club):
    r = APIRouter(prefix="/sp", tags=["tek-kisilik"])

    @r.get("/status")
    def status(db: Session = Depends(get_db)):
        _need_offline()
        u = _local_user(db)
        return {"offline": True, "has_save": bool(u and db.scalar(select(models.Club).where(models.Club.owner_id == u.id))),
                "now": clock.now().isoformat()}

    @r.post("/new", status_code=201)
    def new_game(body: NewGameIn, db: Session = Depends(get_db)):
        _need_offline()
        if body.region not in config.REGIONS: raise HTTPException(422, "unknown_region")
        if _local_user(db):
            if not body.force: raise HTTPException(409, "save_exists")
            from .db import Base, engine
            db.close(); Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
            db = next(get_db())
        _save_clock(db, SP_START)
        user = models.User(email="oyuncu@yerel", password_hash=security.hash_password("yerel-" + str(id(db))), language=config.REGIONS[body.region]["language"])
        db.add(user); db.commit()
        lg.seed_region(db, body.region, SP_START + timedelta(days=3))
        club = lg.claim_club(db, user, body.region, body.club_name, body.area)
        reg = db.scalar(select(models.Region).where(models.Region.code == body.region))
        cup.ensure_cup(db, reg, 1, SP_START + timedelta(days=3))
        db.commit()
        return {"token": security.make_token(user.id), "user_id": user.id, "club_id": club.id, "now": clock.now().isoformat()}

    @r.post("/resume")
    def resume(db: Session = Depends(get_db)):
        _need_offline()
        u = _local_user(db)
        if not u: raise HTTPException(404, "no_save")
        return {"token": security.make_token(u.id), "user_id": u.id, "now": clock.now().isoformat()}

    @r.get("/state")
    def state(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
        _need_offline()
        club = db.scalar(select(models.Club).where(models.Club.owner_id == user.id))
        nxt = db.scalars(select(models.Match).where(models.Match.status != "finished",
                         (models.Match.home_id == club.id) | (models.Match.away_id == club.id)).order_by(models.Match.kickoff_utc)).first()
        leagues = _real_leagues(db)
        lgm = db.get(models.League, club.league_id)
        return {"now": clock.now().isoformat(), "season": lgm.season, "league": lgm.name, "level": lgm.level,
                "window_open": _all_ready(db),
                "next_match": None if not nxt else {"id": nxt.id, "status": nxt.status, "kickoff": nxt.kickoff_utc.isoformat(),
                                                    "home_id": nxt.home_id, "away_id": nxt.away_id, "kind": nxt.kind}}

    @r.post("/advance")
    def adv(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
        _need_offline()
        return advance(db, user)

    app.include_router(r)
