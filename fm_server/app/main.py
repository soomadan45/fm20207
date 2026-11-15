"""FM 2027 Online sunucusu - Asama 1 / M1 (belge bolum 14)."""
from collections import Counter
from datetime import datetime, timedelta
from fastapi import FastAPI, Depends, HTTPException, Header, Request, Body
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import os as _os
import json
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from . import ops, club_life, discipline, offline, clock, ratelimit, accounts, config, models, security, league, runner, scheduler, push, market, economy, development, continental, tactics, coach, infra, events, trade, dressing
from . import engine as game_engine
from .db import Base, engine, get_db, SessionLocal

app = FastAPI(title="FM 2027 Online", version="0.2.0")
_STATIC = _os.path.join(_os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=_STATIC), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(_os.path.join(_STATIC, "index.html"))

FORMATIONS = {"4-4-2": (4, 4, 2), "4-3-3": (4, 3, 3), "3-5-2": (3, 5, 2), "4-5-1": (4, 5, 1)}
ROLES = {
    "GK": {"goalkeeper", "sweeper_keeper"},
    "DEF": {"stopper", "ball_playing_defender", "fullback", "wingback"},
    "MID": {"anchor", "box_to_box", "playmaker", "winger"},
    "ATT": {"poacher", "target_man", "false_nine", "inside_forward"},
}
COMMAND_CONDITIONS = {"conceded", "scored", "losing_after_60", "winning_after_75", "tired_player"}
COMMAND_ACTIONS = {"attack", "defend", "press_high", "sit_deep", "sub_tired"}


@app.on_event("startup")
def startup():
    config.check_production()
    if config.AUTO_CREATE_TABLES or config.OFFLINE:
        Base.metadata.create_all(engine)
    if config.OFFLINE:
        with SessionLocal() as _db:
            offline.load_clock(_db)


if config.CORS_ORIGINS:
    from fastapi.middleware.cors import CORSMiddleware
    app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


@app.get("/healthz", include_in_schema=False)
def healthz(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"ok": True, "env": config.ENV}


# ---------- yardimcilar ----------
def current_user(authorization: str = Header(default=""), db: Session = Depends(get_db)) -> models.User:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "not_authenticated")
    uid = security.read_token(authorization[7:])
    user = db.get(models.User, uid) if uid else None
    if not user:
        raise HTTPException(401, "invalid_token")
    return user


def my_club(user: models.User, db: Session) -> models.Club:
    club = db.scalar(select(models.Club).where(models.Club.owner_id == user.id))
    if not club:
        raise HTTPException(404, "no_club")
    return club


def player_out(p: models.Player) -> dict:
    """Istemciye giden oyuncu bilgisi: gizli potansiyel dahil edilmez (belge bolum 7)."""
    return {"id": p.id, "name": p.name, "age": p.age, "position": p.position,
            "abilities": p.abilities, "personality": p.personality, "traits": p.traits,
            "condition": p.condition, "form": p.form, "injured_matches": p.injured_matches}


# ---------- sema ----------
class RegisterIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)
    language: str = "tr"


class LoginIn(BaseModel):
    email: str
    password: str


class ClubIn(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    region: str = "TR"


class CommandIn(BaseModel):
    condition: str
    action: str

    @field_validator("condition")
    @classmethod
    def _c(cls, v):
        if v not in COMMAND_CONDITIONS:
            raise ValueError("bad_condition")
        return v

    @field_validator("action")
    @classmethod
    def _a(cls, v):
        if v not in COMMAND_ACTIONS:
            raise ValueError("bad_action")
        return v


class LineupIn(BaseModel):
    formation: str
    starters: list[int]
    roles: dict[int, str] = {}
    commands: list[CommandIn] = []
    style: str = "possession"
    instructions: dict[int, str] = {}


# ---------- kimlik ----------
@app.post("/auth/register", status_code=201)
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    ratelimit.check(request, "reg")
    if db.scalar(select(models.User).where(models.User.email == body.email.lower())):
        raise HTTPException(409, "email_taken")
    user = models.User(email=body.email.lower(), password_hash=security.hash_password(body.password),
                       language=body.language)
    db.add(user); db.commit()
    return {"token": security.make_token(user.id), "user_id": user.id}


@app.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    key = ratelimit.check(request, "login:" + body.email.lower())
    user = db.scalar(select(models.User).where(models.User.email == body.email.lower()))
    if not user or not security.verify_password(body.password, user.password_hash):
        ratelimit.fail(key)
        raise HTTPException(401, "bad_credentials")
    ratelimit.reset(key)
    return {"token": security.make_token(user.id), "user_id": user.id}


@app.get("/me")
def me(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    club = db.scalar(select(models.Club).where(models.Club.owner_id == user.id))
    return {"id": user.id, "email": user.email, "language": user.language,
            "club_id": club.id if club else None}


class DeleteIn(BaseModel):
    password: str


@app.delete("/me")
def delete_me(body: DeleteIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    """Hesap silme (Google Play zorunlulugu): sifre dogrulanir, kisisel veri silinir, kulup yapay zekaya devredilir."""
    if not security.verify_password(body.password, user.password_hash):
        raise HTTPException(403, "bad_password")
    accounts.delete_account(db, user)
    return {"deleted": True}


@app.get("/privacy", include_in_schema=False)
def privacy_page():
    return FileResponse(_os.path.join(_STATIC, "privacy.html"))


@app.get("/privacy-meta", include_in_schema=False)
def privacy_meta():
    return {"contact": config.CONTACT_EMAIL}


@app.get("/delete-account", include_in_schema=False)
def delete_page():
    return FileResponse(_os.path.join(_STATIC, "delete-account.html"))


# ---------- kulup ----------
@app.post("/club", status_code=201)
def create_club(body: ClubIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if db.scalar(select(models.Club).where(models.Club.owner_id == user.id)):
        raise HTTPException(409, "already_has_club")
    if body.region not in config.REGIONS:
        raise HTTPException(422, "unknown_region")
    league.seed_region(db, body.region, _next_season_start())
    try:
        club = league.claim_club(db, user, body.region, body.name)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"club_id": club.id, "league_id": club.league_id, "name": club.name,
            "relegation_protected": club.relegation_protected}


def _next_season_start() -> datetime:
    from datetime import timedelta
    now = clock.now()
    return datetime(now.year, now.month, now.day) + timedelta(days=3)


@app.get("/club")
def get_club(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    return {"id": c.id, "name": c.name, "league_id": c.league_id, "formation": c.formation,
            "relegation_protected": c.relegation_protected}


@app.get("/club/squad")
def squad(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    ps = db.scalars(select(models.Player).where(models.Player.club_id == c.id).order_by(models.Player.id)).all()
    bans, yl = discipline.banned_ids(db, c.id), discipline.yellows_of(db, c.id)
    return {"count": len(ps), "players": [{**player_out(p), "suspended": bans.get(p.id, 0), "yellows": yl.get(p.id, 0)} for p in ps]}


def _club_strength(db: Session, club_id: int) -> dict:
    """En iyi 11 (1 kaleci + 10 saha oyuncusu) ortalama guc ve ortalama ikili bag."""
    ps = db.scalars(select(models.Player).where(models.Player.club_id == club_id)).all()
    rated = sorted(((game_engine.player_rating({"abilities": p.abilities, "position": p.position}), p) for p in ps), key=lambda x: -x[0])
    gk = [x for x in rated if x[1].position == "GK"][:1]
    field = [x for x in rated if x[1].position != "GK"][:10]
    xi = gk + field
    ids = {p.id for _, p in xi}
    bs = [b.value for b in db.scalars(select(models.PairBond).where(models.PairBond.player_a.in_(ids), models.PairBond.player_b.in_(ids))).all()]
    return {"power": round(sum(r for r, _ in xi) / max(1, len(xi)), 1), "bond": round(sum(bs) / len(bs), 1) if bs else float(config.ENGINE["ai_bond"])}


def _club_form(db: Session, club_id: int, n: int = 5) -> list[str]:
    ms = db.scalars(select(models.Match).where(models.Match.status == "finished", models.Match.kind == "league",
                    (models.Match.home_id == club_id) | (models.Match.away_id == club_id)).order_by(models.Match.kickoff_utc.desc()).limit(n)).all()
    out = []
    for m in reversed(ms):
        a, b = (m.home_goals, m.away_goals) if m.home_id == club_id else (m.away_goals, m.home_goals)
        out.append("G" if a > b else "B" if a == b else "M")
    return out


@app.get("/club/next-opponent")
def next_opponent(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    m = db.scalar(select(models.Match).where(models.Match.status != "finished", (models.Match.home_id == c.id) | (models.Match.away_id == c.id))
                  .order_by(models.Match.kickoff_utc))
    if not m:
        return {"match": None}
    oid = m.away_id if m.home_id == c.id else m.home_id
    opp = db.get(models.Club, oid)
    pos = None
    if opp.league_id == c.league_id:
        lg = db.get(models.League, c.league_id)
        rows = db.execute(select(models.Standing).where(models.Standing.league_id == lg.id, models.Standing.season == lg.season)).scalars().all()
        order = sorted(rows, key=lambda r: (-r.points, -(r.goals_for - r.goals_against), -r.goals_for))
        for i, r in enumerate(order):
            if r.club_id == oid: pos = {"pos": i + 1, "points": r.points}
    comp = db.get(models.Competition, m.comp_id) if m.comp_id else None
    return {"match": {"id": m.id, "kind": m.kind, "round": m.round, "home": m.home_id == c.id, "kickoff_utc": m.kickoff_utc.isoformat() + "Z",
                      "comp": None if not comp else {"tier": comp.tier, "stage": m.stage}},
            "opponent": {"id": oid, "name": opp.name, **(pos or {}), "form": _club_form(db, oid), **_club_strength(db, oid)},
            "me": {"form": _club_form(db, c.id), **_club_strength(db, c.id)}}


@app.get("/club/bonds")
def bonds(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    rows = db.scalars(select(models.PairBond).where(models.PairBond.club_id == c.id)).all()
    vals = [r.value for r in rows]
    return {"pairs": len(rows), "average": sum(vals) / len(vals) if vals else None,
            "bonds": [{"a": r.player_a, "b": r.player_b, "value": r.value} for r in rows]}


# ---------- dizilim ----------
@app.get("/club/lineup")
def get_lineup(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    lu = db.get(models.Lineup, c.id)
    if not lu:
        return {"formation": c.formation, "starters": [], "roles": {}, "commands": [], "style": "possession", "instructions": {}}
    return {"formation": lu.formation, "starters": lu.starters, "roles": lu.roles, "commands": lu.commands,
            "style": lu.style, "instructions": lu.instructions}


@app.get("/club/team-instructions")
def get_team_instructions(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); r = db.get(models.TeamInstruction, c.id)
    return tactics.clean_team({k: getattr(r, k) for k in tactics.TEAM_KEYS} if r else {})


@app.put("/club/team-instructions")
def put_team_instructions(body: dict, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); ti = tactics.clean_team(body)
    r = db.get(models.TeamInstruction, c.id)
    if r:
        for k, v in ti.items(): setattr(r, k, v)
    else: db.add(models.TeamInstruction(club_id=c.id, **ti))
    db.commit()
    return ti


PROFILE_SLOTS = 3


class ProfileIn(BaseModel):
    name: str
    data: dict


@app.get("/club/tactic-profiles")
def tactic_profiles(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    rows = db.scalars(select(models.TacticProfile).where(models.TacticProfile.club_id == c.id).order_by(models.TacticProfile.slot)).all()
    return {"slots": PROFILE_SLOTS, "profiles": [{"slot": r.slot, "name": r.name, "data": r.data} for r in rows]}


@app.put("/club/tactic-profiles/{slot}")
def save_tactic_profile(slot: int, body: ProfileIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    if not 1 <= slot <= PROFILE_SLOTS: raise HTTPException(422, "bad_slot")
    name = body.name.strip()[:24]
    if not name: raise HTTPException(422, "name_required")
    d = body.data
    if d.get("formation") not in FORMATIONS or len(d.get("starters", [])) != 11 or len(json.dumps(d)) > 6000: raise HTTPException(422, "bad_profile")
    r = db.scalar(select(models.TacticProfile).where(models.TacticProfile.club_id == c.id, models.TacticProfile.slot == slot))
    if r: r.name, r.data = name, d
    else: db.add(models.TacticProfile(club_id=c.id, slot=slot, name=name, data=d))
    db.commit()
    return {"ok": True}


@app.delete("/club/tactic-profiles/{slot}")
def delete_tactic_profile(slot: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    r = db.scalar(select(models.TacticProfile).where(models.TacticProfile.club_id == c.id, models.TacticProfile.slot == slot))
    if r: db.delete(r); db.commit()
    return {"ok": True}


@app.put("/club/lineup")
def put_lineup(body: LineupIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    if body.formation not in FORMATIONS:
        raise HTTPException(422, "unknown_formation")
    if len(body.starters) != 11 or len(set(body.starters)) != 11:
        raise HTTPException(422, "need_11_distinct_players")
    if len(body.commands) > config.MAX_PRE_COMMANDS:
        raise HTTPException(422, "too_many_commands")
    by_id = {p.id: p for p in db.scalars(select(models.Player).where(models.Player.club_id == c.id)).all()}
    chosen = []
    for pid in body.starters:
        if pid not in by_id:
            raise HTTPException(422, "player_not_in_club")
        if by_id[pid].injured_matches > 0:
            raise HTTPException(422, "player_injured")
        if pid in discipline.banned_ids(db, c.id):
            raise HTTPException(422, "player_suspended")
        chosen.append(by_id[pid])
    cnt = Counter(p.position for p in chosen)
    d, m, a = FORMATIONS[body.formation]
    if (cnt["GK"], cnt["DEF"], cnt["MID"], cnt["ATT"]) != (1, d, m, a):
        raise HTTPException(422, "formation_position_mismatch")
    for pid, role in body.roles.items():
        if pid not in body.starters:
            raise HTTPException(422, "role_for_non_starter")
        if role not in ROLES[by_id[pid].position]:
            raise HTTPException(422, "role_not_valid_for_position")
    if body.style not in tactics.STYLES:
        raise HTTPException(422, "unknown_style")
    for pid, ins in body.instructions.items():
        if pid not in body.starters: raise HTTPException(422, "instruction_for_non_starter")
        if ins not in tactics.INSTRUCTIONS: raise HTTPException(422, "unknown_instruction")
    lu = db.get(models.Lineup, c.id) or models.Lineup(club_id=c.id)
    lu.style = body.style; lu.instructions = {str(k): v for k, v in body.instructions.items()}
    lu.formation = body.formation; lu.starters = body.starters
    lu.roles = {str(k): v for k, v in body.roles.items()}
    lu.commands = [x.model_dump() for x in body.commands]
    lu.updated_at = clock.now()
    c.formation = body.formation
    db.add(lu); db.commit()
    return {"ok": True}


# ---------- lig ----------
@app.get("/league/{league_id}/standings")
def standings(league_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    lg = db.get(models.League, league_id)
    if not lg:
        raise HTTPException(404, "league_not_found")
    rows = db.execute(select(models.Standing, models.Club.name).join(models.Club, models.Club.id == models.Standing.club_id)
                      .where(models.Standing.league_id == league_id, models.Standing.season == lg.season)).all()
    table = sorted(rows, key=lambda r: (-r[0].points, -(r[0].goals_for - r[0].goals_against), -r[0].goals_for, r[1]))
    bottom = db.scalar(select(func.max(models.League.level)).where(models.League.region_id == lg.region_id)) or lg.level
    n = len(table)
    zones = {"promote": [1] if lg.level > 1 else [],
             "playoff": list(config.PLAYOFF_PLACES) if lg.level > 1 else [],
             "relegate": list(range(n - config.RELEGATED + 1, n + 1)) if lg.level < bottom else [],
             "ksl": [1, 2, 3, 4] if lg.level == 1 else [], "kl": [5, 6, 7, 8] if lg.level == 1 else []}
    return {"league": lg.name, "season": lg.season, "level": lg.level, "zones": zones, "table": [
        {"pos": i + 1, "club_id": s.club_id, "club": name, "played": s.played, "won": s.won, "drawn": s.drawn,
         "lost": s.lost, "gf": s.goals_for, "ga": s.goals_against, "points": s.points}
        for i, (s, name) in enumerate(table)]}


@app.get("/league/{league_id}/fixtures")
def fixtures(league_id: int, round: int | None = None, user: models.User = Depends(current_user),
             db: Session = Depends(get_db)):
    lg = db.get(models.League, league_id)
    if not lg:
        raise HTTPException(404, "league_not_found")
    q = select(models.Match).where(models.Match.league_id == league_id, models.Match.season == lg.season)
    if round:
        q = q.where(models.Match.round == round)
    ms = db.scalars(q.order_by(models.Match.round, models.Match.id)).all()
    return {"count": len(ms), "matches": [
        {"id": m.id, "round": m.round, "home_id": m.home_id, "away_id": m.away_id,
         "kickoff_utc": m.kickoff_utc.isoformat() + "Z", "status": m.status,
         "home_goals": m.home_goals, "away_goals": m.away_goals} for m in ms]}


# ---------- mac (belge bolum 14.3) ----------
class HalftimeIn(BaseModel):
    style: str = "balanced"
    formation: str | None = None
    subs: list[dict] = []
    team: dict | None = None


def admin_only(x_admin_key: str = Header(default="")):
    if x_admin_key != config.ADMIN_KEY:
        raise HTTPException(403, "admin_only")


@app.put("/matches/{match_id}/halftime")
def put_halftime(match_id: int, body: HalftimeIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    m = db.get(models.Match, match_id)
    c = my_club(user, db)
    if not m or c.id not in (m.home_id, m.away_id):
        raise HTTPException(404, "match_not_found")
    if m.status != "halftime":
        raise HTTPException(409, "not_halftime")
    if body.style not in ("attack", "balanced", "defend"):
        raise HTTPException(422, "bad_style")
    if body.formation is not None and body.formation not in FORMATIONS:
        raise HTTPException(422, "unknown_formation")
    if len(body.subs) > 3:
        raise HTTPException(422, "max_3_subs")
    side = "home" if c.id == m.home_id else "away"
    ht = dict(m.halftime or {})
    ht[side] = {"style": body.style, "formation": body.formation, "subs": body.subs, **({"team": tactics.clean_team(body.team)} if body.team is not None else {})}
    m.halftime = ht
    db.commit()
    return {"ok": True}


@app.get("/matches/{match_id}/events/{half}")
def match_events(match_id: int, half: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    import json, os
    m = db.get(models.Match, match_id)
    if not m or half not in (1, 2):
        raise HTTPException(404, "not_found")
    path = runner.event_path(match_id, half)
    if not os.path.exists(path):
        raise HTTPException(404, "events_not_ready")
    with open(path) as f:
        return json.load(f)


@app.post("/admin/matches/{match_id}/half1", dependencies=[Depends(admin_only)])
def admin_half1(match_id: int, db: Session = Depends(get_db)):
    m = db.get(models.Match, match_id)
    if not m: raise HTTPException(404, "not_found")
    if m.status != "scheduled": raise HTTPException(409, "match_not_scheduled")
    return {"score": runner.run_half1(db, m)["score_after"]}


@app.post("/admin/matches/{match_id}/half2", dependencies=[Depends(admin_only)])
def admin_half2(match_id: int, db: Session = Depends(get_db)):
    m = db.get(models.Match, match_id)
    if not m: raise HTTPException(404, "not_found")
    if m.status != "halftime": raise HTTPException(409, "match_not_at_halftime")
    return {"score": runner.run_half2(db, m)["score_after"]}


@app.post("/admin/leagues/{league_id}/rounds/{rnd}/run", dependencies=[Depends(admin_only)])
def admin_run_round(league_id: int, rnd: int, db: Session = Depends(get_db)):
    ms = db.scalars(select(models.Match).where(models.Match.league_id == league_id, models.Match.round == rnd)).all()
    out = []
    for m in ms:
        if m.status == "scheduled":
            runner.run_half1(db, m)
        if m.status == "halftime":
            runner.run_half2(db, m)
        out.append({"id": m.id, "score": [m.home_goals, m.away_goals]})
    return {"matches": out}


@app.post("/admin/tick", dependencies=[Depends(admin_only)])
def admin_tick(now: datetime | None = None, db: Session = Depends(get_db)):
    return scheduler.tick(db, now or clock.now())


@app.get("/notifications")
def notifications(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(models.Notification).where(models.Notification.user_id == user.id)
                      .order_by(models.Notification.id.desc()).limit(50)).all()
    return {"notifications": [{"id": n.id, "kind": n.kind, "payload": n.payload,
                               "created_at": n.created_at.isoformat() + "Z"} for n in rows]}


@app.delete("/notifications/{nid}")
def del_notification(nid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    n = db.get(models.Notification, nid)
    if n and n.user_id == user.id:
        db.delete(n); db.commit()
    return {"ok": True}


@app.delete("/notifications")
def clear_notifications(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    for n in db.scalars(select(models.Notification).where(models.Notification.user_id == user.id)).all(): db.delete(n)
    db.commit()
    return {"ok": True}


@app.get("/players/{pid}/stats")
def player_stats(pid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(models.PlayerSeason).where(models.PlayerSeason.player_id == pid).order_by(models.PlayerSeason.season, models.PlayerSeason.id)).all()
    rt = {}
    for sea, v in db.execute(select(models.PlayerMatchRating.season, models.PlayerMatchRating.rating).where(models.PlayerMatchRating.player_id == pid)).all():
        rt.setdefault(sea, []).append(v)
    return {"seasons": [{"season": r.season, "club": r.club_name, "apps": r.apps, "goals": r.goals, "assists": r.assists,
                         "avg_rating": round(sum(rt[r.season]) / len(rt[r.season]), 2) if rt.get(r.season) else None} for r in rows]}


@app.get("/matches/{match_id}/ratings")
def match_ratings(match_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    """Bitmis macin kalici oyuncu puanlari (insan kuluplerinin oyunculari)."""
    m = db.get(models.Match, match_id)
    if not m or m.status != "finished": raise HTTPException(404, "not_found")
    rows = db.execute(select(models.PlayerMatchRating, models.Player.name, models.Player.position).join(models.Player, models.Player.id == models.PlayerMatchRating.player_id).where(models.PlayerMatchRating.match_id == match_id)).all()
    return {"ratings": sorted([{"player_id": r.player_id, "club_id": r.club_id, "name": n, "pos": pos, "rating": r.rating, "stats": r.stats} for r, n, pos in rows], key=lambda x: -x["rating"])}


@app.get("/club/matches")
def club_matches(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    home = models.Club.__table__.alias("h"); away = models.Club.__table__.alias("a")
    rows = db.execute(
        select(models.Match, home.c.name, away.c.name)
        .join(home, home.c.id == models.Match.home_id).join(away, away.c.id == models.Match.away_id)
        .where((models.Match.home_id == c.id) | (models.Match.away_id == c.id))
        .order_by(models.Match.kickoff_utc)).all()
    return {"club_id": c.id, "matches": [
        {"id": m.id, "round": m.round, "kind": m.kind, "home_id": m.home_id, "away_id": m.away_id,
         "home": hn, "away": an, "kickoff_utc": m.kickoff_utc.isoformat() + "Z", "status": m.status,
         "home_goals": m.home_goals, "away_goals": m.away_goals} for m, hn, an in rows]}


class DeviceIn(BaseModel):
    token: str = Field(min_length=10, max_length=512)
    platform: str = Field(default="android", pattern="^(android|ios)$")


@app.post("/me/device")
def register_device(body: DeviceIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    """Istemci FCM jetonunu kaydeder; ayni jeton baska kullaniciya aitse devralinir (cihaz el degistirmis)."""
    d = db.scalars(select(models.DeviceToken).where(models.DeviceToken.token == body.token)).first()
    if d: d.user_id, d.platform = user.id, body.platform
    else: db.add(models.DeviceToken(user_id=user.id, token=body.token, platform=body.platform))
    db.commit()
    return {"ok": True}


@app.delete("/me/device")
def unregister_device(token: str, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    d = db.scalars(select(models.DeviceToken).where(models.DeviceToken.token == token, models.DeviceToken.user_id == user.id)).first()
    if d: db.delete(d); db.commit()
    return {"ok": True}


@app.post("/admin/push", dependencies=[Depends(admin_only)])
def admin_push(db: Session = Depends(get_db)):
    return push.send_pending(db)


# ---------- ekonomi ve transfer ----------
def _market_err(fn):
    try: return fn()
    except market.MarketError as e: raise HTTPException(409, e.code)


def _contract(p: models.Player, season: int) -> dict:
    return {**player_out(p), "wage": p.wage, "contract_until": p.contract_until, "role": p.role,
            "seasons_here": max(0, season - p.joined_season), "origin": p.origin, "minutes": p.minutes, "value": round(economy.market_value(p.position, p.abilities, p.age, p.potential), 1)}


def _window_close(lg: models.League) -> datetime:
    return lg.season_start + timedelta(weeks=config.SEASON_WEEKS) - timedelta(hours=config.MARKET["close_before_rollover_h"])


@app.get("/club/finance")
def club_finance(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); lg = db.get(models.League, c.league_id)
    bill = economy.season_wage_bill(db, c.id); med = economy.league_median_bill(db, c.league_id)
    return {"balance": round(c.balance, 1), "wage_bill": round(bill, 1), "league_median_bill": round(med, 1),
            "wage_tax_season": round(economy.wage_tax(bill, med), 1), "crisis": economy.in_crisis(c),
            "window_open": market.window_open(db, c), "season": lg.season}


@app.get("/club/contracts")
def club_contracts(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); season = db.get(models.League, c.league_id).season
    return {"players": [_contract(p, season) for p in market.squad(db, c.id)]}


class RenewIn(BaseModel):
    years: int = Field(ge=1, le=3)
    role: str = "core"


@app.post("/club/players/{pid}/renew")
def renew(pid: int, body: RenewIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); season = db.get(models.League, c.league_id).season
    wage = _market_err(lambda: market.renew_contract(db, c, pid, body.years, body.role, season)); db.commit()
    return {"wage": wage}


@app.post("/club/players/{pid}/release")
def release(pid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); season = db.get(models.League, c.league_id).season
    fee = _market_err(lambda: market.release_player(db, c, pid, season)); db.commit()
    return {"fee": round(fee, 1)}


def _listing_out(db, L: models.Listing, me: int) -> dict:
    p = db.get(models.Player, L.player_id)
    top = db.scalars(select(models.Bid).where(models.Bid.listing_id == L.id).order_by(models.Bid.amount.desc())).first()
    mine = db.scalar(select(models.Bid).where(models.Bid.listing_id == L.id, models.Bid.club_id == me))
    return {"id": L.id, "player": {"id": p.id, "name": p.name, "age": p.age, "position": p.position, "abilities": p.abilities,
                                   "value": round(economy.market_value(p.position, p.abilities, p.age, p.potential), 1)},
            "seller_club_id": L.seller_club_id, "min_price": L.min_price, "closes_at": L.closes_at.isoformat() + "Z",
            "top_bid": top.amount if top else None, "my_bid": mine.amount if mine else None, "own": L.seller_club_id == me}


@app.get("/market/listings")
def market_listings(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); lg = db.get(models.League, c.league_id)
    rows = db.scalars(select(models.Listing).where(models.Listing.region_id == lg.region_id, models.Listing.status == "open")
                      .order_by(models.Listing.closes_at, models.Listing.id)).all()
    return {"window_open": market.window_open(db, c), "listings": [_listing_out(db, L, c.id) for L in rows]}


@app.get("/market/free-agents")
def free_agents(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    ps = db.scalars(select(models.Player).where(models.Player.club_id.is_(None)).limit(100)).all()
    return {"players": [{"id": p.id, "name": p.name, "age": p.age, "position": p.position, "abilities": p.abilities,
                         "wage_core": economy.wage_for(p, "core"), "wage_rotation": economy.wage_for(p, "rotation")} for p in ps]}


class SellIn(BaseModel):
    player_id: int
    min_price: float = Field(gt=0)


@app.post("/market/list", status_code=201)
def market_list(body: SellIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); lg = db.get(models.League, c.league_id)
    L = _market_err(lambda: market.list_player(db, c, body.player_id, body.min_price, clock.now(), lg.season, _window_close(lg)))
    db.commit(); return {"listing_id": L.id}


@app.delete("/market/listings/{lid}")
def market_cancel(lid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); _market_err(lambda: market.cancel_listing(db, c, lid)); db.commit(); return {"ok": True}


class BidIn(BaseModel):
    amount: float = Field(gt=0)
    role: str = "core"
    years: int = Field(default=2, ge=1, le=3)


@app.post("/market/listings/{lid}/bid")
def market_bid(lid: int, body: BidIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    r = _market_err(lambda: market.place_bid(db, c, lid, body.amount, body.role, body.years, clock.now())); db.commit(); return r


class SignIn(BaseModel):
    role: str = "core"
    years: int = Field(default=2, ge=1, le=3)


@app.post("/market/free-agents/{pid}/sign")
def sign_fa(pid: int, body: SignIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); season = db.get(models.League, c.league_id).season
    wage = _market_err(lambda: market.sign_free_agent(db, c, pid, body.role, body.years, season)); db.commit()
    return {"wage": wage}


# ---------- akademi ve antrenman ----------
@app.get("/club/academy")
def academy(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    ys = db.scalars(select(models.Youth).where(models.Youth.club_id == c.id).order_by(models.Youth.age.desc(), models.Youth.id)).all()
    nxt = c.academy_level + 1
    return {"level": c.academy_level, "max": config.DEV["academy_max"],
            "upgrade_cost": config.DEV["academy_upgrade_cost"] * nxt if nxt <= config.DEV["academy_max"] else None,
            "training_focus": c.training_focus, "youth": [development.youth_out(y) for y in ys]}


@app.post("/club/academy/upgrade")
def academy_upgrade(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    nxt = c.academy_level + 1
    if nxt > config.DEV["academy_max"]: raise HTTPException(409, "academy_max")
    cost = config.DEV["academy_upgrade_cost"] * nxt
    if c.balance < cost: raise HTTPException(409, "insufficient_funds")
    c.balance -= cost; c.academy_level = nxt; db.commit()
    return {"level": nxt, "balance": round(c.balance, 1)}


# ---------- tesisler ve kurmaylar ----------
def _infra_view(db, c):
    i = infra.get(db, c); season = db.get(models.League, c.league_id).season
    fac = []
    for k, (nm, base, up) in infra.FAC.items():
        lv = getattr(i, k)
        fac.append({"key": k, "name": nm, "level": lv, "max": infra.MAXLV, "cost": base * (lv + 1) if lv < infra.MAXLV else None, "upkeep": up * (lv - 1)})
    nxt = c.academy_level + 1
    fac.append({"key": "academy", "name": "Akademi", "level": c.academy_level, "max": config.DEV["academy_max"],
                "cost": config.DEV["academy_upgrade_cost"] * nxt if nxt <= config.DEV["academy_max"] else None, "upkeep": config.DEV["academy_upkeep"] * c.academy_level})
    staff = {s.role: {"role": s.role, "name": s.name, "quality": s.quality, "wage": s.wage} for s in db.scalars(select(models.Staff).where(models.Staff.club_id == c.id)).all()}
    return {"balance": round(c.balance, 1), "facilities": fac, "roles": infra.ROLES, "staff": staff, "candidates": infra.candidates(c, season),
            "staff_wages": round(sum(s["wage"] for s in staff.values()), 1)}


@app.get("/club/infra")
def club_infra(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    return _infra_view(db, my_club(user, db))


@app.post("/club/infra/{key}/upgrade")
def infra_upgrade(key: str, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    if key == "academy": return academy_upgrade(user, db)
    if key not in infra.FAC: raise HTTPException(404, "unknown_facility")
    r = infra.ensure(db, c); lv = getattr(r, key)
    if lv >= infra.MAXLV: raise HTTPException(409, "facility_max")
    cost = infra.FAC[key][1] * (lv + 1)
    if c.balance < cost: raise HTTPException(409, "insufficient_funds")
    c.balance -= cost; setattr(r, key, lv + 1); db.commit()
    return {"level": lv + 1, "balance": round(c.balance, 1)}


@app.get("/club/events")
def club_events(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); now = clock.now()
    evs = db.scalars(select(models.ClubEvent).where(models.ClubEvent.club_id == c.id).order_by(models.ClubEvent.id.desc())).all()
    evs = [e for e in evs if e.key in events.EVENTS and e.created_at <= now]
    return {"pending": [events.view(e) for e in evs if e.status == "pending"][::-1],
            "history": [events.view(e) for e in evs if e.status != "pending"][:15]}


class ChooseIn(BaseModel):
    choice: str


@app.post("/club/events/{eid}/choose")
def club_event_choose(eid: int, body: ChooseIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); e = db.get(models.ClubEvent, eid)
    if not e or e.club_id != c.id or e.key not in events.EVENTS: raise HTTPException(404, "no_event")
    if e.status != "pending" or e.created_at > clock.now(): raise HTTPException(409, "event_closed")
    try: events.resolve(db, c, e, body.choice, clock.now(), db.get(models.League, c.league_id).season)
    except ValueError: raise HTTPException(422, "bad_choice")
    db.commit()
    return {"result": e.result, "balance": round(c.balance, 1)}


# ---------- kulup yasami: taraftar, bilet, kaptan, rekabet, haber, sohbet, siralama ----------
def _life_view(db, c):
    m = club_life.meta(db, c); ps = club_life.squad(db, c); cap = club_life.captain(db, c, ps)
    cand = sorted(ps, key=club_life.captain_score, reverse=True)[:6]
    return {"fans": {"satisfaction": round(m.fan_sat), "loyalty": round(m.fan_loyalty), "interest": round(m.fan_interest), "attendance": round(club_life.attendance(m) * 100)},
            "ticket": m.ticket, "ticket_options": [{"key": k, "label": club_life.TICKET_TR[k], "mult": v} for k, v in club_life.TICKET.items()],
            "captain": {"id": cap.id, "name": cap.name, "score": club_life.captain_score(cap)} if cap else None,
            "candidates": [{"id": p.id, "name": p.name, "position": p.position, "score": club_life.captain_score(p)} for p in cand],
            "rivals": club_life.rivals(db, c), "news": club_life.news(db, c, 12), "online": not config.OFFLINE}


@app.get("/club/life")
def club_life_view(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); out = _life_view(db, c); db.commit(); return out


class TicketIn(BaseModel):
    ticket: str


@app.put("/club/ticket")
def club_ticket(body: TicketIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    if body.ticket not in club_life.TICKET: raise HTTPException(422, "bad_ticket")
    club_life.meta(db, c).ticket = body.ticket; db.commit(); return _life_view(db, c)


class CaptainIn(BaseModel):
    player_id: int


@app.put("/club/captain")
def club_captain(body: CaptainIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    try: club_life.set_captain(db, c, body.player_id)
    except ValueError: raise HTTPException(422, "not_in_squad")
    db.commit(); return _life_view(db, c)


# ---- lig sohbeti (yalniz cevrim ici) ----
def _chat_guard():
    if config.OFFLINE: raise HTTPException(404, "chat_offline")


@app.get("/league/{league_id}/chat")
def chat_list(league_id: int, after: int = 0, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); c = my_club(user, db)
    if c.league_id != league_id: raise HTTPException(403, "not_your_league")
    rows = db.scalars(select(models.ChatMessage).where(models.ChatMessage.league_id == league_id, models.ChatMessage.hidden == False, models.ChatMessage.id > after)  # noqa: E712
                      .order_by(models.ChatMessage.id.desc()).limit(50)).all()
    return {"messages": [{"id": m.id, "club": m.club_name, "text": m.text, "mine": m.user_id == user.id, "at": m.created_at.isoformat()} for m in reversed(rows)]}


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=200)


@app.post("/league/{league_id}/chat", status_code=201)
def chat_post(league_id: int, body: ChatIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); c = my_club(user, db)
    if c.league_id != league_id: raise HTTPException(403, "not_your_league")
    text = " ".join(body.text.split())
    if not text: raise HTTPException(422, "empty")
    low = text.lower()
    if "http" in low or "www." in low or ".com" in low: raise HTTPException(422, "no_links")
    last = db.scalar(select(func.max(models.ChatMessage.created_at)).where(models.ChatMessage.user_id == user.id))
    if last and (clock.now() - last).total_seconds() < 3: raise HTTPException(429, "slow_down")
    m = models.ChatMessage(league_id=league_id, user_id=user.id, club_name=c.name, text=text, created_at=clock.now())
    db.add(m); db.commit(); return {"id": m.id}


@app.post("/chat/{mid}/report", status_code=201)
def chat_report(mid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); m = db.get(models.ChatMessage, mid)
    if not m or m.user_id == user.id: raise HTTPException(404, "no_message")
    if not db.scalar(select(models.ChatReport).where(models.ChatReport.message_id == mid, models.ChatReport.reporter_id == user.id)):
        db.add(models.ChatReport(message_id=mid, reporter_id=user.id, created_at=clock.now())); db.flush()
        if (db.scalar(select(func.count()).select_from(models.ChatReport).where(models.ChatReport.message_id == mid)) or 0) >= 3: m.hidden = True
    db.commit(); return {"ok": True}


@app.get("/club/network")
def club_network(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    return dressing.network(db, my_club(user, db))


# ---- ozel mesaj (yalniz cevrim ici, ayni lig) ----
def _dm_peer(db, me, club_id):
    c = db.get(models.Club, club_id)
    if not c or c.owner_id is None or c.owner_id == me.owner_id or c.league_id != me.league_id: raise HTTPException(404, "no_peer")
    return c


def _dm_blocked(db, a, b):   # a, b: user id
    return db.scalar(select(models.DmBlock.id).where(((models.DmBlock.blocker == a) & (models.DmBlock.blocked == b)) | ((models.DmBlock.blocker == b) & (models.DmBlock.blocked == a)))) is not None


@app.get("/dm/contacts")
def dm_contacts(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); me = my_club(user, db)
    cs = db.scalars(select(models.Club).where(models.Club.league_id == me.league_id, models.Club.owner_id.is_not(None), models.Club.owner_id != user.id)).all()
    return {"contacts": [{"club_id": c.id, "club": c.name} for c in cs]}


@app.get("/dm")
def dm_inbox(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); me = my_club(user, db)
    rows = db.scalars(select(models.DirectMessage).where(models.DirectMessage.hidden == False, (models.DirectMessage.from_user == user.id) | (models.DirectMessage.to_user == user.id))  # noqa: E712
                      .order_by(models.DirectMessage.id.desc()).limit(300)).all()
    conv = {}
    for m in rows:
        other = m.to_user if m.from_user == user.id else m.from_user
        e = conv.setdefault(other, {"last": m, "unread": 0})
        if m.to_user == user.id and not m.read: e["unread"] += 1
    out = []
    for uid, e in conv.items():
        c = db.scalar(select(models.Club).where(models.Club.owner_id == uid))
        if not c: continue
        out.append({"club_id": c.id, "club": c.name, "text": e["last"].text, "mine": e["last"].from_user == user.id, "at": e["last"].created_at.isoformat(), "unread": e["unread"]})
    return {"conversations": out, "unread": sum(x["unread"] for x in out)}


@app.get("/dm/{club_id}")
def dm_thread(club_id: int, after: int = 0, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); me = my_club(user, db); peer = _dm_peer(db, me, club_id)
    rows = db.scalars(select(models.DirectMessage).where(models.DirectMessage.hidden == False, models.DirectMessage.id > after,  # noqa: E712
                      ((models.DirectMessage.from_user == user.id) & (models.DirectMessage.to_user == peer.owner_id)) | ((models.DirectMessage.from_user == peer.owner_id) & (models.DirectMessage.to_user == user.id)))
                      .order_by(models.DirectMessage.id.desc()).limit(60)).all()
    for m in rows:
        if m.to_user == user.id: m.read = True
    db.commit()
    return {"club": peer.name, "blocked": _dm_blocked(db, user.id, peer.owner_id), "messages": [{"id": m.id, "text": m.text, "mine": m.from_user == user.id, "at": m.created_at.isoformat()} for m in reversed(rows)]}


class DmIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)


@app.post("/dm/{club_id}", status_code=201)
def dm_send(club_id: int, body: DmIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); me = my_club(user, db); peer = _dm_peer(db, me, club_id)
    text = " ".join(body.text.split())
    if not text: raise HTTPException(422, "empty")
    low = text.lower()
    if "http" in low or "www." in low or ".com" in low: raise HTTPException(422, "no_links")
    if _dm_blocked(db, user.id, peer.owner_id): raise HTTPException(403, "blocked")
    last = db.scalar(select(func.max(models.DirectMessage.created_at)).where(models.DirectMessage.from_user == user.id))
    if last and (clock.now() - last).total_seconds() < 2: raise HTTPException(429, "slow_down")
    m = models.DirectMessage(from_user=user.id, to_user=peer.owner_id, text=text, created_at=clock.now()); db.add(m); db.flush()
    from . import scheduler
    scheduler.notify(db, peer.id, "dm", {"club": me.name, "club_id": me.id})
    db.commit(); return {"id": m.id}


class BlockIn(BaseModel):
    on: bool = True


@app.post("/dm/{club_id}/block")
def dm_block(club_id: int, body: BlockIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); me = my_club(user, db); peer = _dm_peer(db, me, club_id)
    row = db.scalar(select(models.DmBlock).where(models.DmBlock.blocker == user.id, models.DmBlock.blocked == peer.owner_id))
    if body.on and not row: db.add(models.DmBlock(blocker=user.id, blocked=peer.owner_id))
    if not body.on and row: db.delete(row)
    db.commit(); return {"blocked": body.on}


@app.post("/dm/message/{mid}/report", status_code=201)
def dm_report(mid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); m = db.get(models.DirectMessage, mid)
    if not m or m.to_user != user.id: raise HTTPException(404, "no_message")
    m.hidden = True
    if not db.scalar(select(models.DmBlock.id).where(models.DmBlock.blocker == user.id, models.DmBlock.blocked == m.from_user)): db.add(models.DmBlock(blocker=user.id, blocked=m.from_user))
    db.commit(); return {"ok": True}


# ---- takas teklifi (yalniz cevrim ici, ayni lig) ----
def _trade_err(fn):
    try: return fn()
    except trade.TradeError as e: raise HTTPException(409, e.code)


class TradeIn(BaseModel):
    want_id: int
    give_id: int | None = None
    cash: float = Field(default=0, ge=0, le=10**7)


@app.get("/trades")
def trades_list(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); c = my_club(user, db); v = trade.view(db, c); db.commit(); return {"offers": v, "window_open": market.window_open(db, c)}


@app.get("/trades/club/{club_id}/players")
def trades_peer_players(club_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); me = my_club(user, db); peer = _dm_peer(db, me, club_id)
    return {"club": peer.name, "players": [{"id": p.id, "name": p.name, "position": p.position, "age": p.age, "value": round(economy.market_value(p.position, p.abilities, p.age, p.potential), 0)} for p in market.squad(db, peer.id)]}


@app.post("/trades/club/{club_id}", status_code=201)
def trades_offer(club_id: int, body: TradeIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); me = my_club(user, db); peer = _dm_peer(db, me, club_id); season = db.get(models.League, me.league_id).season
    t = _trade_err(lambda: trade.offer(db, me, peer, body.give_id, body.want_id, body.cash, season)); db.commit(); return {"id": t.id}


@app.post("/trades/{tid}/accept")
def trades_accept(tid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); me = my_club(user, db); season = db.get(models.League, me.league_id).season
    _trade_err(lambda: trade.respond(db, me, tid, True, season)); db.commit(); return {"ok": True}


@app.post("/trades/{tid}/decline")
def trades_decline(tid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); me = my_club(user, db); season = db.get(models.League, me.league_id).season
    _trade_err(lambda: trade.respond(db, me, tid, False, season)); db.commit(); return {"ok": True}


@app.post("/trades/{tid}/cancel")
def trades_cancel(tid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); me = my_club(user, db); _trade_err(lambda: trade.cancel(db, me, tid)); db.commit(); return {"ok": True}


# ---- liderlik tablosu (yalniz cevrim ici; lig seviyesi normalize edilir) ----
@app.get("/leaderboard")
def leaderboard(kind: str = "success", user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if config.OFFLINE: return {"available": False, "rows": []}
    if kind not in ("success", "winrate", "cash", "fans"): raise HTTPException(422, "bad_kind")
    me = my_club(user, db); rows = []
    for c in db.scalars(select(models.Club).where(models.Club.owner_id.is_not(None))).all():
        lg = db.get(models.League, c.league_id)
        st = db.scalar(select(models.Standing).where(models.Standing.league_id == lg.id, models.Standing.season == lg.season, models.Standing.club_id == c.id))
        pl = st.played if st else 0
        if kind == "success": v = round(100 * (st.points / (3 * pl)) * (1 + 0.12 * (5 - lg.level)), 1) if pl else 0.0
        elif kind == "winrate": v = round(100 * st.won / pl, 1) if pl else 0.0
        elif kind == "cash": v = round(c.balance, 1)
        else: v = round(club_life.meta(db, c).fan_sat, 1)
        rows.append({"club_id": c.id, "club": c.name, "league": lg.name, "level": lg.level, "value": v})
    rows.sort(key=lambda r: -r["value"]); db.commit()
    return {"available": True, "kind": kind, "rows": [{**r, "rank": i + 1, "mine": r["club_id"] == me.id} for i, r in enumerate(rows[:30])]}


class HireIn(BaseModel):
    role: str
    tier: str


@app.post("/club/staff/hire")
def staff_hire(body: HireIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); season = db.get(models.League, c.league_id).season
    if body.role not in infra.ROLES: raise HTTPException(404, "unknown_role")
    cand = next((x for x in infra.candidates(c, season)[body.role] if x["tier"] == body.tier), None)
    if not cand: raise HTTPException(404, "unknown_tier")
    fee = cand["wage"] * 0.5
    if c.balance < fee: raise HTTPException(409, "insufficient_funds")
    old = db.scalar(select(models.Staff).where(models.Staff.club_id == c.id, models.Staff.role == body.role))
    if old: db.delete(old); db.flush()
    db.add(models.Staff(club_id=c.id, role=body.role, name=cand["name"], quality=cand["quality"], wage=cand["wage"]))
    c.balance -= fee; db.commit()
    return {"balance": round(c.balance, 1)}


@app.delete("/club/staff/{role}")
def staff_fire(role: str, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    old = db.scalar(select(models.Staff).where(models.Staff.club_id == c.id, models.Staff.role == role))
    if old: db.delete(old); db.commit()
    return {"ok": True}


@app.post("/club/academy/{yid}/promote")
def academy_promote(yid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); season = db.get(models.League, c.league_id).season
    p = _market_err(lambda: market.promote_youth(db, c, yid, season)); db.commit()
    return {"player_id": p.id}


class TrainingIn(BaseModel):
    focus: str = Field(pattern="^(balanced|technical|physical|mental)$")


@app.put("/club/training")
def set_training(body: TrainingIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); c.training_focus = body.focus; db.commit()
    return {"focus": c.training_focus}


# ---------- kita turnuvalari ----------
def _comp_out(db, comp: models.Competition, me: int | None) -> dict:
    names = {c.id: c.name for c in db.scalars(select(models.Club).where(models.Club.id.in_(
        select(models.CompEntry.club_id).where(models.CompEntry.comp_id == comp.id)))).all()}
    groups = []
    for g in range(config.CONT["groups"]):
        groups.append([{"club_id": e.club_id, "name": names[e.club_id], "played": e.played, "won": e.won, "drawn": e.drawn, "lost": e.lost,
                        "gf": e.goals_for, "ga": e.goals_against, "points": e.points, "reached": e.reached, "out": e.out}
                       for e in continental._group_table(db, comp, g)])
    ms = db.scalars(select(models.Match).where(models.Match.comp_id == comp.id).order_by(models.Match.kickoff_utc, models.Match.id)).all()
    return {"id": comp.id, "tier": comp.tier, "season": comp.season, "stage": comp.stage, "champion_id": comp.champion_id, "groups": groups,
            "matches": [{"id": m.id, "stage": m.stage, "leg": m.leg, "home": names.get(m.home_id), "away": names.get(m.away_id),
                         "kickoff_utc": m.kickoff_utc.isoformat() + "Z", "status": m.status, "score": [m.home_goals, m.away_goals],
                         "winner": (m.state or {}).get("winner")} for m in ms]}


@app.get("/continental")
def continental_for_my_region(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); lg = db.get(models.League, c.league_id)
    comps = db.scalars(select(models.Competition).where(models.Competition.region_id == lg.region_id, models.Competition.tier != "KUP")
                       .order_by(models.Competition.season.desc(), models.Competition.tier)).all()
    cur = [x for x in comps if x.season == (comps[0].season if comps else 0)]
    mine = db.scalars(select(models.CompEntry).join(models.Competition, models.Competition.id == models.CompEntry.comp_id).where(models.CompEntry.club_id == c.id, models.Competition.tier != "KUP").order_by(models.CompEntry.id.desc())).first()
    return {"competitions": [_comp_out(db, x, c.id) for x in cur],
            "my_entry": None if not mine else {"comp_id": mine.comp_id, "reached": mine.reached, "out": mine.out, "income": round(mine.income, 1)}}


@app.get("/cup")
def national_cup(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); lg = db.get(models.League, c.league_id)
    comp = db.scalars(select(models.Competition).where(models.Competition.region_id == lg.region_id, models.Competition.tier == "KUP")
                      .order_by(models.Competition.season.desc())).first()
    if not comp: return {"cup": None}
    names = {x.id: x.name for x in db.scalars(select(models.Club).where(models.Club.id.in_(
        select(models.CompEntry.club_id).where(models.CompEntry.comp_id == comp.id)))).all()}
    mine = db.scalar(select(models.CompEntry).where(models.CompEntry.comp_id == comp.id, models.CompEntry.club_id == c.id))
    ms = db.scalars(select(models.Match).where(models.Match.comp_id == comp.id).order_by(models.Match.kickoff_utc, models.Match.seed)).all()
    return {"cup": {"season": comp.season, "stage": comp.stage, "teams": len(names), "champion": names.get(comp.champion_id),
                    "me": None if not mine else {"reached": mine.reached, "out": mine.out, "income": round(mine.income, 1)},
                    "matches": [{"id": m.id, "stage": m.stage, "home": names.get(m.home_id), "away": names.get(m.away_id), "home_id": m.home_id, "away_id": m.away_id,
                                 "kickoff_utc": m.kickoff_utc.isoformat() + "Z", "status": m.status, "score": [m.home_goals, m.away_goals],
                                 "winner": (m.state or {}).get("winner"), "pens": (m.state or {}).get("pens", False)} for m in ms]}}


@app.get("/club/tactics")
def club_tactics(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    """Taktik ekrani: stil uyumu, asinalik, bilesik carpan ve her ilk 11 oyuncusu icin rol uyumu + onerilen rol."""
    c = my_club(user, db); lu = db.get(models.Lineup, c.id)
    if not lu or len(lu.starters) != 11:
        raise HTTPException(409, "no_lineup")
    ps = {p.id: p for p in db.scalars(select(models.Player).where(models.Player.club_id == c.id)).all()}
    xi = [{"position": ps[i].position, "abilities": ps[i].abilities, "id": i} for i in lu.starters]
    S = tactics.style_fit(xi, lu.style)
    players = []
    for d in xi:
        role = lu.roles.get(str(d["id"])) or tactics.DEFAULT_ROLE[d["position"]]
        best = tactics.best_role(d["position"], d["abilities"], ROLES[d["position"]])
        R = tactics.role_fit(d["abilities"], role)
        players.append({"player_id": d["id"], "role": role, "fit": round(R, 1), "mult": round(tactics.role_mult(R), 3),
                        "best_role": best, "best_fit": round(tactics.role_fit(d["abilities"], best), 1)})
    return {"style": lu.style, "style_fit": round(S, 1), "familiarity": round(c.familiarity, 1),
            "team_mult": round(tactics.team_mult(S, c.familiarity), 4), "players": players,
            "styles": {k: round(tactics.style_fit(xi, k), 1) for k in tactics.STYLES}}


# ---------- teknik direktor kariyeri ----------
def _coach_view(db, user):
    c = coach.get_coach(db, user.id)
    lv = coach.attr_levels(c)
    goals = db.scalars(select(models.CoachGoal).where(models.CoachGoal.user_id == user.id, models.CoachGoal.status == "active")).all()
    req = db.scalar(select(models.BoardRequest).where(models.BoardRequest.user_id == user.id, models.BoardRequest.status == "active"))
    log = db.scalars(select(models.CoachLog).where(models.CoachLog.user_id == user.id).order_by(models.CoachLog.id.desc()).limit(15)).all()
    return {"points": c.td_points, "license": c.license, "license_dates": c.license_dates, "next_license": coach.next_license(c),
            "tutorial_done": c.tutorial_done, "goals_done": c.goals_done, "seasons_full": c.seasons_full, "board_trust": c.board_trust,
            "philosophy": c.philosophy, "attributes": lv, "attribute_cap": coach.attr_cap(c),
            "goals": [{"id": g.id, "kind": g.kind, "title": config.GOALS[g.kind][0], "progress": g.progress, "target": g.target, "points": g.points} for g in goals],
            "request": None if not req else {"id": req.id, "kind": req.kind, "matches_left": req.matches_left, "points": req.points},
            "log": [{"source": x.source, "points": x.points, "note": x.note, "at": x.created_at.isoformat() + "Z"} for x in log]}


@app.get("/coach")
def coach_get(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    v = _coach_view(db, user); db.commit(); return v


@app.get("/coach/goals/catalogue")
def coach_catalogue(user: models.User = Depends(current_user)):
    return {"goals": [{"kind": k, "title": t, "target": n, "points": p} for k, (t, n, p) in config.GOALS.items()]}


class GoalIn(BaseModel):
    kind: str


@app.post("/coach/goals", status_code=201)
def coach_add_goal(body: GoalIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); season = db.get(models.League, c.league_id).season
    try:
        g = coach.add_goal(db, coach.get_coach(db, user.id), body.kind, season)
    except ValueError as e:
        raise HTTPException(409, str(e))
    db.commit(); return {"goal_id": g.id}


@app.post("/coach/tutorial/complete")
def coach_tutorial(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    ok = coach.complete_tutorial(db, coach.get_coach(db, user.id)); db.commit(); return {"awarded": ok}


class PhilIn(BaseModel):
    philosophy: str = Field(pattern="^(balanced|youth|discipline|attack|defense)$")


@app.put("/coach/philosophy")
def coach_philosophy(body: PhilIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    coach.get_coach(db, user.id).philosophy = body.philosophy; db.commit(); return {"philosophy": body.philosophy}


@app.post("/coach/requests/{rid}/decline")
def coach_decline(rid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    req = db.get(models.BoardRequest, rid)
    if not req or req.user_id != user.id or req.status != "active": raise HTTPException(404, "request_not_found")
    free = coach.decline_request(db, coach.get_coach(db, user.id), req); db.commit(); return {"free": free}


offline.mount(app, current_user, get_db, my_club)


# ---------- kulup operasyonlari: yonetim hedefi, kredi, kiralik, pazarlik, scout, vaat ----------
def _ops_err(fn):
    try: return fn()
    except ops.OpsError as e: raise HTTPException(409, e.code)


def _board_view(db, c):
    g = ops.board_goal(db, c); co = coach.get_coach(db, c.owner_id); rank, n = ops.strength_rank(db, c)
    return {"goal": {"target_rank": g.target_rank, "status": g.status, "reward": g.reward, "season": g.season}, "strength_rank": rank, "league_size": n, "trust": co.board_trust,
            "loan": {"debt": ops.debt(db, c), "limit": ops.loan_limit(db, c), "taken": round(sum(l.principal for l in ops.loans(db, c)), 1), "per_match": round(sum(l.per_match for l in ops.loans(db, c)), 1),
                     "rate": ops.LOAN_RATE, "matches": ops.LOAN_MATCHES}, "balance": round(c.balance, 1)}


@app.get("/club/board")
def club_board(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); out = _board_view(db, c); db.commit(); return out


class AmountIn(BaseModel):
    amount: float = Field(gt=0)


@app.post("/club/loan")
def club_loan(body: AmountIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); _ops_err(lambda: ops.take_loan(db, c, body.amount)); db.commit(); return _board_view(db, c)


@app.post("/club/loan/repay")
def club_loan_repay(body: AmountIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); _ops_err(lambda: ops.repay_loan(db, c, body.amount)); db.commit(); return _board_view(db, c)


@app.get("/market/loans")
def market_loans(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); sc = ops.scouted(db, c)
    cand = ops.loan_candidates(db, c)
    for x in cand: x["scout"] = sc.get(x["id"])
    mine = [{"id": r.player_id, "name": db.get(models.Player, r.player_id).name, "fee": r.fee} for r in ops.active_loans_in(db, c)]
    return {"window_open": market.window_open(db, c), "candidates": cand, "mine": mine, "max": ops.LOAN_MAX_IN}


@app.post("/market/loans/{pid}/take")
def market_loan_take(pid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); season = db.get(models.League, c.league_id).season
    fee = _ops_err(lambda: ops.take_player_loan(db, c, pid, season)); db.commit(); return {"fee": fee}


class NegoIn(BaseModel):
    role: str = "core"
    years: int = Field(default=2, ge=1, le=3)
    wage: float = Field(gt=0)
    promise: bool = False


@app.post("/market/free-agents/{pid}/negotiate")
def fa_negotiate(pid: int, body: NegoIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); season = db.get(models.League, c.league_id).season
    r = _ops_err(lambda: ops.negotiate(db, c, pid, body.role, body.years, body.wage, body.promise, season)); db.commit(); return r


@app.get("/market/free-agents/{pid}/negotiation")
def fa_negotiation(pid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); season = db.get(models.League, c.league_id).season
    return {**ops.nego_state(db, c, pid, season), "max": ops.NEGO_ROUNDS}


@app.post("/scout/{pid}")
def scout_player(pid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); season = db.get(models.League, c.league_id).season
    r = _ops_err(lambda: ops.scout(db, c, pid, season)); db.commit(); return r


@app.get("/club/promises")
def club_promises(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); return {"promises": ops.promises(db, c), "max": ops.PROMISE_MAX, "target": ops.PROMISE_TARGET, "span": ops.PROMISE_LEFT}


@app.post("/club/players/{pid}/promise")
def club_promise(pid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); _ops_err(lambda: ops.give_promise(db, c, pid)); db.commit()
    return {"promises": ops.promises(db, c)}
