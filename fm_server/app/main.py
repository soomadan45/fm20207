"""FM 2027 Online sunucusu - Asama 1 / M1 (belge bolum 14)."""
from collections import Counter
from datetime import datetime, timedelta
from fastapi import FastAPI, Depends, HTTPException, Header, Request, Body
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
import os as _os
import json
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session
from . import eventstream, visuals, looks, utourney, community, friendly, activity, ops, club_life, discipline, offline, clock, ratelimit, accounts, config, models, security, league, runner, scheduler, push, market, economy, development, continental, tactics, coach, infra, events, trade, dressing, rewards, history
from . import engine as game_engine
from .db import Base, engine, get_db, SessionLocal
from . import finance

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
    activity.touch(db, user.id)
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
    area: int | None = None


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


@app.get("/regions/areas")
def region_areas():
    """Baslangic ekrani: bolge (ulke) basina 4. kademe alt bolge gruplari."""
    return {code: league.area_list(code) for code in config.REGIONS}


# ---------- kulup ----------
@app.post("/club", status_code=201)
def create_club(body: ClubIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if db.scalar(select(models.Club).where(models.Club.owner_id == user.id)):
        raise HTTPException(409, "already_has_club")
    if body.region not in config.REGIONS:
        raise HTTPException(422, "unknown_region")
    league.seed_region(db, body.region, _next_season_start())
    try:
        club = league.claim_club(db, user, body.region, body.name, body.area)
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


@app.get("/clubs/{club_id}/profile")
def club_profile(club_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    """Herkese acik kulup profili: lig/sira, sezon karnesi, son 5 mac, en iyi oyuncular, kupa dolabi (sampiyonluklar), yonetici durumu."""
    c = db.get(models.Club, club_id)
    if not c: raise HTTPException(404, "club_not_found")
    lg = db.get(models.League, c.league_id)
    rank = scheduler.ranking(db, lg); st = db.scalar(select(models.Standing).where(models.Standing.league_id == lg.id, models.Standing.season == lg.season, models.Standing.club_id == c.id))
    last = db.scalars(select(models.Match).where(models.Match.status == "finished", or_(models.Match.home_id == c.id, models.Match.away_id == c.id)).order_by(models.Match.kickoff_utc.desc()).limit(5)).all()
    form = []
    for m in reversed(last):
        gf, ga = (m.home_goals, m.away_goals) if m.home_id == c.id else (m.away_goals, m.home_goals)
        form.append({"r": "G" if gf > ga else "B" if gf == ga else "M", "score": f"{gf}-{ga}", "kind": m.kind})
    ps = sorted(market.squad(db, c.id), key=lambda p: -economy.ovr(p.position, p.abilities))[:8]
    trophies = []
    for s in db.scalars(select(models.Standing).where(models.Standing.club_id == c.id)).all():
        l2 = db.get(models.League, s.league_id)
        if s.season >= l2.season and l2.status != "finished": continue         # sezon henuz bitmedi
        if scheduler.ranking(db, l2, s.season)[:1] == [c.id] and s.played > 0: trophies.append({"season": s.season, "league": l2.name, "level": l2.level})
    human = c.owner_id is not None
    am = community.membership(db, c.id) if human and not config.OFFLINE else None
    ally = db.get(models.Alliance, am.alliance_id).name if am else None
    seen = activity.last_seen(db, c.owner_id) if human and not config.OFFLINE else None
    return {"id": c.id, "name": c.name, "mine": c.owner_id == user.id, "human": human,
            "alliance": ally, "league": {"id": lg.id, "name": lg.name, "level": lg.level}, "pos": rank.index(c.id) + 1 if c.id in rank else None, "n": len(rank),
            "record": {"played": st.played, "won": st.won, "drawn": st.drawn, "lost": st.lost, "gf": st.goals_for, "ga": st.goals_against, "points": st.points} if st else None,
            "form": form, "players": [{"name": p.name, "pos": p.position, "age": p.age, "ovr": round(economy.ovr(p.position, p.abilities), 1)} for p in ps],
            "trophies": sorted(trophies, key=lambda t: (t["level"], -t["season"])),
            "manager": {"status": activity.status(seen), "last_seen": seen.isoformat() if seen else None} if human and not config.OFFLINE else None}


@app.get("/league/{league_id}/stats")
def league_stats(league_id: int, season: int | None = None, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    """Lig istatistikleri: oyuncu liderleri (gol, asist, kurtaris, gol yemeyen kaleci, kart, puan ortalamasi, macin adami) + ev/deplasman tablolari, rekorlar, fair play, topla oynama, sezon arsivi."""
    lg = db.get(models.League, league_id)
    if not lg: raise HTTPException(404, "league_not_found")
    season = season or lg.season
    rows = db.scalars(select(models.LeagueStat).where(models.LeagueStat.league_id == league_id, models.LeagueStat.season == season)).all()
    def top(key, n=10, pos=None, extra=None):
        rs = [r for r in rows if getattr(r, key) > 0 and (pos is None or r.position == pos)]
        rs.sort(key=lambda r: (-getattr(r, key), r.apps, r.player_name))
        return [{"player_id": r.player_id, "name": r.player_name, "club_id": r.club_id, "club": r.club_name, "pos": r.position, "apps": r.apps, "value": getattr(r, key)} for r in rs[:n]]
    cards = [r for r in rows if r.yellow or r.red]
    cards.sort(key=lambda r: (-(r.red * 3 + r.yellow), r.player_name))
    clubs = {c.id: c.name for c in db.scalars(select(models.Club).where(models.Club.league_id == league_id)).all()}
    ms = db.scalars(select(models.Match).where(models.Match.league_id == league_id, models.Match.season == season, models.Match.kind == "league", models.Match.status == "finished")).all()
    # puan ortalamasi ve macin adami (yalniz puani tutulan maclar: online'da tum maclar; cevrimdisi modda yalniz insan kulubunun maclari)
    mids = [m.id for m in ms]; info = {r.player_id: r for r in rows}
    rat = {}; motm = {}; best = {}
    if mids:
        q = select(models.PlayerMatchRating).where(models.PlayerMatchRating.match_id.in_(mids))
        if config.OFFLINE:       # cevrimdisi: puan yalniz insan kulubunun maclari/oyunculari icin tutulur; rakip AI oyunculari kismi veri olur, dislanir
            q = q.where(models.PlayerMatchRating.club_id.in_(select(models.Club.id).where(models.Club.owner_id.is_not(None))))
        for pr in db.scalars(q).all():
            a = rat.setdefault(pr.player_id, [0.0, 0]); a[0] += pr.rating; a[1] += 1
            if pr.match_id not in best or pr.rating > best[pr.match_id][0]: best[pr.match_id] = (pr.rating, pr.player_id)
        for _, pid in best.values(): motm[pid] = motm.get(pid, 0) + 1
    min_apps = max(2, len(ms) // max(1, len(set(m.home_id for m in ms) | set(m.away_id for m in ms))) // 3) if ms else 2
    def _pl(pid, v, **kw):
        r = info.get(pid)
        return {"player_id": pid, "name": r.player_name if r else "?", "club_id": r.club_id if r else 0, "club": r.club_name if r else "", "pos": r.position if r else "", "apps": rat.get(pid, [0, 0])[1], "value": v, **kw}
    avg_rating = sorted([_pl(pid, round(a[0] / a[1], 2)) for pid, a in rat.items() if a[1] >= min_apps], key=lambda x: (-x["value"], x["name"]))[:10]
    motm_list = sorted([_pl(pid, n) for pid, n in motm.items()], key=lambda x: (-x["value"], x["name"]))[:10]
    poss = {}; shots = {}
    for m in ms:
        s = (m.state or {}).get("ms")
        if not s: continue
        for side, cid in (("home", m.home_id), ("away", m.away_id)):
            o = s["poss"]["home"] + s["poss"]["away"]
            if not o: continue
            a = poss.setdefault(cid, [0.0, 0]); a[0] += 100 * s["poss"][side] / o; a[1] += 1
            b = shots.setdefault(cid, [0, 0, 0]); b[0] += s["shots"][side]; b[1] += s["sot"][side]; b[2] += 1
    def blank(): return {"played": 0, "won": 0, "drawn": 0, "lost": 0, "gf": 0, "ga": 0, "points": 0, "cs": 0}
    home_t, away_t = {c: blank() for c in clubs}, {c: blank() for c in clubs}
    hw = dw = aw = hg = ag = 0; best = worst = None
    for m in ms:
        if m.home_goals is None or m.away_goals is None: continue
        hg += m.home_goals; ag += m.away_goals
        if m.home_goals > m.away_goals: hw += 1
        elif m.home_goals == m.away_goals: dw += 1
        else: aw += 1
        for t, gf, ga in ((home_t.get(m.home_id), m.home_goals, m.away_goals), (away_t.get(m.away_id), m.away_goals, m.home_goals)):
            if t is None: continue
            t["played"] += 1; t["gf"] += gf; t["ga"] += ga; t["cs"] += 1 if ga == 0 else 0
            if gf > ga: t["won"] += 1; t["points"] += 3
            elif gf == ga: t["drawn"] += 1; t["points"] += 1
            else: t["lost"] += 1
        mg = {"match_id": m.id, "round": m.round, "home": clubs.get(m.home_id, "?"), "away": clubs.get(m.away_id, "?"), "score": f"{m.home_goals}-{m.away_goals}"}
        if best is None or abs(m.home_goals - m.away_goals) > best[0]: best = (abs(m.home_goals - m.away_goals), mg)
        if worst is None or m.home_goals + m.away_goals > worst[0]: worst = (m.home_goals + m.away_goals, mg)
    n = hw + dw + aw
    def table(d):
        out = [{"club_id": c, "club": clubs[c], **v} for c, v in d.items() if v["played"]]
        out.sort(key=lambda r: (-r["points"], -(r["gf"] - r["ga"]), -r["gf"], r["club"]))
        return out
    st = db.scalars(select(models.Standing).where(models.Standing.league_id == league_id, models.Standing.season == season, models.Standing.played > 0)).all()
    seasons = sorted({s for (s,) in db.execute(select(models.Standing.season).where(models.Standing.league_id == league_id, models.Standing.played > 0).distinct()).all()})
    history = []
    for sn in seasons:
        if sn >= lg.season: continue       # biten sezonlar: sampiyon + gol krali
        srows = db.execute(select(models.Standing, models.Club.name).join(models.Club, models.Club.id == models.Standing.club_id).where(models.Standing.league_id == league_id, models.Standing.season == sn)).all()
        if not srows: continue
        ch = sorted(srows, key=lambda r: (-r[0].points, -(r[0].goals_for - r[0].goals_against), -r[0].goals_for, r[1]))[0]
        ts = db.scalars(select(models.LeagueStat).where(models.LeagueStat.league_id == league_id, models.LeagueStat.season == sn, models.LeagueStat.goals > 0).order_by(models.LeagueStat.goals.desc(), models.LeagueStat.apps)).first()
        history.append({"season": sn, "champion": ch[1], "points": ch[0].points, "top_scorer": {"name": ts.player_name, "club": ts.club_name, "goals": ts.goals} if ts else None})
    fair = {}
    for r in rows:
        f = fair.setdefault(r.club_id, {"club_id": r.club_id, "club": r.club_name, "yellow": 0, "red": 0}); f["yellow"] += r.yellow; f["red"] += r.red
    fair = sorted(fair.values(), key=lambda f: (f["red"] * 3 + f["yellow"], f["club"]))
    return {"league": lg.name, "season": season, "current_season": lg.season, "seasons": seasons or [lg.season], "history": history, "matches": n,
            "players": {"goals": top("goals"), "assists": top("assists"), "saves": top("saves", pos="GK"), "clean_sheets": top("clean_sheets", pos="GK"), "rating": avg_rating, "motm": motm_list,
                        "cards": [{"player_id": r.player_id, "name": r.player_name, "club": r.club_name, "yellow": r.yellow, "red": r.red} for r in cards[:10]]},
            "teams": {"home": table(home_t), "away": table(away_t),
                      "attack": sorted([{"club": clubs.get(s.club_id, "?"), "value": s.goals_for, "played": s.played} for s in st], key=lambda x: (-x["value"], x["club"]))[:5],
                      "defense": sorted([{"club": clubs.get(s.club_id, "?"), "value": s.goals_against, "played": s.played} for s in st], key=lambda x: (x["value"], x["club"]))[:5],
                      "fair_play": fair[:5],
                      "possession": sorted([{"club": clubs.get(c, "?"), "value": round(a[0] / a[1], 1)} for c, a in poss.items() if a[1]], key=lambda x: (-x["value"], x["club"])),
                      "shots": sorted([{"club": clubs.get(c, "?"), "shots": round(b[0] / b[2], 1), "sot": round(b[1] / b[2], 1)} for c, b in shots.items() if b[2]], key=lambda x: (-x["shots"], x["club"]))},
            "summary": {"home_wins": hw, "draws": dw, "away_wins": aw, "home_goals": hg, "away_goals": ag,
                        "avg_goals": round((hg + ag) / n, 2) if n else 0, "home_win_pct": round(100 * hw / n) if n else 0, "away_win_pct": round(100 * aw / n) if n else 0,
                        "draw_pct": round(100 * dw / n) if n else 0, "biggest_win": best[1] if best else None, "highest_scoring": worst[1] if worst else None}}


@app.get("/league/{league_id}/fixtures")
def fixtures(league_id: int, round: int | None = None, user: models.User = Depends(current_user),
             db: Session = Depends(get_db)):
    lg = db.get(models.League, league_id)
    if not lg:
        raise HTTPException(404, "league_not_found")
    q = select(models.Match).where(models.Match.league_id == league_id, models.Match.season == lg.season, models.Match.kind != "friendly")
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


@app.get("/matches/{match_id}/event-stream")
def match_event_stream(match_id: int, after: int = 0, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    """Ortak olay protokolü: sıralı, tekil seq. Yeniden bağlanan istemci after=<son seq> ile devam eder."""
    import json, os
    m = db.get(models.Match, match_id)
    if not m or after < 0: raise HTTPException(404, "not_found")
    halves = {}
    for h in (1, 2):
        path = runner.event_path(match_id, h)
        if os.path.exists(path):
            with open(path) as f: halves[h] = json.load(f)
    if m.status in ("scheduled", "halftime"): halves.pop(2, None)        # 2. yarı henüz oynanmadı; eski/artık dosya akışı bozmasın
    if 1 not in halves: raise HTTPException(404, "events_not_ready")
    ev = eventstream.build(halves, m.status)
    return {"schema": eventstream.SCHEMA, "match_id": match_id, "status": m.status, "last_seq": ev[-1]["seq"], "events": eventstream.after(ev, after)}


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


class MuteIn(BaseModel):
    club_id: int
    hours: int = Field(default=24, ge=1, le=24 * 365)
    reason: str = Field(default="", max_length=120)


@app.get("/admin/chat/reports", dependencies=[Depends(admin_only)])
def admin_chat_reports(db: Session = Depends(get_db)):
    """Sikayet kuyrugu: en cok sikayet edilen mesajlar (gizlenmis olanlar dahil)."""
    rows = db.execute(select(models.ChatReport.message_id, func.count().label("n")).group_by(models.ChatReport.message_id).order_by(func.count().desc()).limit(50)).all()
    out = []
    for mid, n in rows:
        m = db.get(models.ChatMessage, mid)
        if m:
            c = db.scalar(select(models.Club).where(models.Club.owner_id == m.user_id))
            out.append({"message_id": mid, "reports": n, "text": m.text, "hidden": m.hidden, "user_id": m.user_id, "club_id": c.id if c else None, "club": m.club_name})
    return {"reports": out}


@app.delete("/admin/chat/{mid}", dependencies=[Depends(admin_only)])
def admin_chat_hide(mid: int, db: Session = Depends(get_db)):
    m = db.get(models.ChatMessage, mid)
    if not m: raise HTTPException(404, "no_message")
    m.hidden = True; db.commit(); return {"ok": True}


@app.post("/admin/chat/mute", dependencies=[Depends(admin_only)])
def admin_chat_mute(body: MuteIn, db: Session = Depends(get_db)):
    c = db.get(models.Club, body.club_id)
    if not c or c.owner_id is None: raise HTTPException(404, "no_human_club")
    db.add(models.ChatMute(user_id=c.owner_id, until=clock.now() + timedelta(hours=body.hours), reason=body.reason, created_at=clock.now()))
    db.add(models.Notification(user_id=c.owner_id, kind="muted", payload={"hours": body.hours, "reason": body.reason})); db.commit()
    return {"ok": True, "until": (clock.now() + timedelta(hours=body.hours)).isoformat()}


@app.delete("/admin/chat/mute/{club_id}", dependencies=[Depends(admin_only)])
def admin_chat_unmute(club_id: int, db: Session = Depends(get_db)):
    c = db.get(models.Club, club_id)
    if not c or c.owner_id is None: raise HTTPException(404, "no_human_club")
    db.execute(delete(models.ChatMute).where(models.ChatMute.user_id == c.owner_id)); db.commit(); return {"ok": True}


@app.get("/admin/inactive", dependencies=[Depends(admin_only)])
def admin_inactive(db: Session = Depends(get_db)):
    """Pasif yoneticiler (3+ gundur gelmeyen), en uzun suredir gelmeyen basta."""
    out = []
    for c in db.scalars(select(models.Club).where(models.Club.owner_id.is_not(None))).all():
        seen = activity.last_seen(db, c.owner_id); s = activity.status(seen)
        if s in ("idle", "away"): out.append({"club_id": c.id, "club": c.name, "status": s, "last_seen": seen.isoformat() if seen else None})
    out.sort(key=lambda r: r["last_seen"] or ""); return {"inactive": out, "release_days": config.INACTIVE_RELEASE_DAYS}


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
            "window_open": market.window_open(db, c), "season": lg.season,
            "squad_max": config.MARKET["squad_max"], "min_raise": config.MARKET["min_raise"], "ai_floor": config.MARKET["ai_floor"], "release_cost": config.MARKET["release_cost"],
            "fa_wage_cap": round(config.MARKET["fa_wage_cap"] * med, 1)}


@app.get("/club/finance/report")
def club_finance_report(season: int | None = None, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); lg = db.get(models.League, c.league_id)
    seasons = sorted({s for (s,) in db.execute(select(models.FinanceEntry.season).where(models.FinanceEntry.club_id == c.id).distinct())} | {lg.season}, reverse=True)
    sel = season if season in seasons else lg.season
    st = db.scalar(select(models.Standing).where(models.Standing.league_id == lg.id, models.Standing.season == lg.season, models.Standing.club_id == c.id))
    bill = economy.season_wage_bill(db, c.id); med = economy.league_median_bill(db, c.league_id); lb = ops.loans(db, c)
    r = finance.report(db, c, sel, st.played if st else 0)
    if sel != lg.season: r["forecast"] = None
    return {**r, "balance": round(c.balance, 1), "wage_bill": round(bill, 1), "wage_tax": round(economy.wage_tax(bill, med), 1), "league_median_bill": round(med, 1), "crisis": economy.in_crisis(c),
            "debt": ops.debt(db, c), "loan_limit": ops.loan_limit(db, c), "loan_per_match": round(sum(l.per_match for l in lb), 1), "window_open": market.window_open(db, c),
            "wage_t1": round(config.ECON["tax_t1"] * med, 1), "wage_t2": round(config.ECON["tax_t2"] * med, 1), "currency": "B (oyun parası)", "period": f"{sel}. sezon", "seasons": seasons, "current_season": lg.season}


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
            "top_bid": top.amount if top else None, "my_bid": mine.amount if mine else None, "own": L.seller_club_id == me,
            "seller": (db.get(models.Club, L.seller_club_id).name if L.seller_club_id else "Serbest havuz"),
            "wage_core": economy.wage_for(p, "core"), "wage_rotation": economy.wage_for(p, "rotation"), "ovr": round(economy.ovr(p.position, p.abilities), 1)}


@app.get("/market/listings")
def market_listings(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); lg = db.get(models.League, c.league_id)
    rows = db.scalars(select(models.Listing).where(models.Listing.region_id == lg.region_id, models.Listing.status == "open")
                      .order_by(models.Listing.closes_at, models.Listing.id)).all()
    return {"window_open": market.window_open(db, c), "listings": [_listing_out(db, L, c.id) for L in rows]}


@app.get("/market/history")
def market_history(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    rows = db.scalars(select(models.TransferRecord).where(models.TransferRecord.club_id == c.id).order_by(models.TransferRecord.id.desc()).limit(80)).all()
    return {"records": [{"id": r.id, "season": r.season, "kind": r.kind, "player_id": r.player_id, "name": r.player_name, "position": r.position, "age": r.age,
                         "other": r.other, "fee": r.fee, "wage": r.wage, "at": r.created_at.isoformat() + "Z"} for r in rows]}


@app.get("/market/free-agents")
def free_agents(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db)
    ps = db.scalars(select(models.Player).where(models.Player.club_id.is_(None)).limit(100)).all()
    return {"players": [{"id": p.id, "name": p.name, "age": p.age, "position": p.position, "abilities": p.abilities,
                         "wage_core": economy.wage_for(p, "core"), "wage_rotation": economy.wage_for(p, "rotation"),
                         "ovr": round(economy.ovr(p.position, p.abilities), 1), "value": round(economy.market_value(p.position, p.abilities, p.age, p.potential), 1)} for p in ps]}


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
@finance.cat("facility")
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
    lv = {r: infra.role_level(db, c, r) for r in infra.ROLES}
    return {"balance": round(c.balance, 1), "facilities": fac, "roles": infra.ROLES, "staff": staff, "candidates": infra.candidates(c, season, lv),
            "caps": {r: infra.staff_cap(lv[r]) for r in infra.ROLES}, "role_fac": infra.ROLE_FAC,
            "staff_wages": round(sum(s["wage"] for s in staff.values()), 1)}


@app.get("/club/infra")
def club_infra(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    return _infra_view(db, my_club(user, db))


@app.post("/club/infra/{key}/upgrade")
@finance.cat("facility")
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
    cid = {u: i for u, i in db.execute(select(models.Club.owner_id, models.Club.id).where(models.Club.league_id == league_id, models.Club.owner_id.is_not(None))).all()}
    return {"messages": [{"id": m.id, "club": m.club_name, "club_id": cid.get(m.user_id), "text": m.text, "mine": m.user_id == user.id, "at": m.created_at.isoformat()} for m in reversed(rows)]}


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=200)


@app.post("/league/{league_id}/chat", status_code=201)
def chat_post(league_id: int, body: ChatIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); c = my_club(user, db)
    if c.league_id != league_id: raise HTTPException(403, "not_your_league")
    if activity.muted(db, user.id): raise HTTPException(403, "muted")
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
    if activity.muted(db, user.id): raise HTTPException(403, "muted")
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
    if (clock.now() - user.created_at) < timedelta(hours=config.NEW_ACCOUNT_TRADE_HOURS): raise HTTPException(403, "new_account")
    t = _trade_err(lambda: trade.offer(db, me, peer, body.give_id, body.want_id, body.cash, season)); db.commit(); return {"id": t.id}


@app.post("/trades/{tid}/accept")
def trades_accept(tid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); me = my_club(user, db); season = db.get(models.League, me.league_id).season
    if (clock.now() - user.created_at) < timedelta(hours=config.NEW_ACCOUNT_TRADE_HOURS): raise HTTPException(403, "new_account")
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
def leaderboard(kind: str = "success", scope: str = "all", user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if config.OFFLINE: return {"available": False, "rows": []}
    if kind not in ("success", "winrate", "cash", "fans"): raise HTTPException(422, "bad_kind")
    if scope not in ("all", "league", "region", "friends"): raise HTTPException(422, "bad_scope")
    me = my_club(user, db); mylg = db.get(models.League, me.league_id); rows = []
    fr = {f.club_id for f in db.scalars(select(models.Friendship).where(models.Friendship.user_id == user.id)).all()} | {me.id}
    for c in db.scalars(select(models.Club).where(models.Club.owner_id.is_not(None))).all():
        lg = db.get(models.League, c.league_id)
        if scope == "league" and lg.id != mylg.id: continue
        if scope == "region" and lg.region_id != mylg.region_id: continue
        if scope == "friends" and c.id not in fr: continue
        st = db.scalar(select(models.Standing).where(models.Standing.league_id == lg.id, models.Standing.season == lg.season, models.Standing.club_id == c.id))
        pl = st.played if st else 0
        if kind == "success": v = round(100 * (st.points / (3 * pl)) * (1 + 0.12 * (5 - lg.level)), 1) if pl else 0.0
        elif kind == "winrate": v = round(100 * st.won / pl, 1) if pl else 0.0
        elif kind == "cash": v = round(c.balance, 1)
        else: v = round(club_life.meta(db, c).fan_sat, 1)
        rows.append({"club_id": c.id, "club": c.name, "league": lg.name, "level": lg.level, "value": v})
    rows.sort(key=lambda r: -r["value"]); db.commit()
    out = [{**r, "rank": i + 1, "mine": r["club_id"] == me.id} for i, r in enumerate(rows)]
    top = out[:30]; mine = next((r for r in out if r["mine"]), None)
    return {"available": True, "kind": kind, "scope": scope, "total": len(out), "rows": top, "me": mine if mine and mine["rank"] > 30 else None}


# ---- genel sohbet, duyuru, ittifak ----
def _ce(e):
    code = str(e)
    return HTTPException({"slow_down": 429, "empty": 422, "no_links": 422, "bad_name": 422}.get(code, 403 if code in ("muted", "not_leader") else 409), code)


@app.get("/community/chat")
def community_chat(channel: str = "g", after: int = 0, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); c = my_club(user, db)
    if channel == "a":
        m = community.membership(db, c.id)
        if not m: raise HTTPException(403, "not_member")
        channel = f"a{m.alliance_id}"
    elif channel != "g": raise HTTPException(422, "bad_channel")
    return {"channel": channel, "messages": community.messages(db, channel, user.id, after)}


class ChanIn(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    channel: str = "g"


@app.post("/community/chat", status_code=201)
def community_post(body: ChanIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _chat_guard(); c = my_club(user, db); ch = "g"
    if body.channel == "a":
        m = community.membership(db, c.id)
        if not m: raise HTTPException(403, "not_member")
        ch = f"a{m.alliance_id}"
    elif body.channel != "g": raise HTTPException(422, "bad_channel")
    try: m = community.post(db, user, c, ch, body.text)
    except community.CommunityError as e: raise _ce(e)
    return {"id": m.id}


@app.get("/announcements")
def announcements(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(models.ChannelMessage).where(models.ChannelMessage.channel == "ann", models.ChannelMessage.hidden == False)  # noqa: E712
                      .order_by(models.ChannelMessage.id.desc()).limit(3)).all()
    return {"items": [{"id": r.id, "text": r.text, "at": r.created_at.isoformat() + "Z"} for r in rows if clock.now() - r.created_at < timedelta(days=7)]}


class AnnIn(BaseModel):
    text: str = Field(min_length=1, max_length=200)


@app.post("/admin/announce", dependencies=[Depends(admin_only)], status_code=201)
def admin_announce(body: AnnIn, db: Session = Depends(get_db)):
    db.add(models.ChannelMessage(channel="ann", user_id=0, club_name="Yönetim", text=body.text.strip(), created_at=clock.now())); db.commit(); return {"ok": True}


class AllyIn(BaseModel):
    name: str = Field(min_length=3, max_length=24)


def _ally_view(db, a, mine_id=None):
    ms = db.scalars(select(models.AllianceMember).where(models.AllianceMember.alliance_id == a.id).order_by(models.AllianceMember.id)).all()
    mem = []
    for m in ms:
        c = db.get(models.Club, m.club_id)
        if not c: continue
        lg = db.get(models.League, c.league_id)
        st = db.scalar(select(models.Standing).where(models.Standing.league_id == lg.id, models.Standing.season == lg.season, models.Standing.club_id == c.id))
        mem.append({"club_id": c.id, "club": c.name, "league": lg.name, "level": lg.level, "points": st.points if st else 0, "leader": c.id == a.leader_club_id,
                    "status": activity.status(activity.last_seen(db, c.owner_id)) if c.owner_id else "away"})
    return {"id": a.id, "name": a.name, "members": mem, "n": len(mem), "max": community.MAX_MEMBERS}


@app.get("/alliances")
def alliances(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if config.OFFLINE: return {"available": False}
    me = my_club(user, db); mm = community.membership(db, me.id)
    out = []
    for a in db.scalars(select(models.Alliance)).all():
        v = _ally_view(db, a); v["score"] = sum(max(0, 5 - x["level"]) * 10 + x["points"] for x in v["members"]); out.append(v)
    out.sort(key=lambda v: (-v["score"], v["name"]))
    return {"available": True, "mine": next((v for v in out if mm and v["id"] == mm.alliance_id), None),
            "list": [{"id": v["id"], "name": v["name"], "n": v["n"], "max": v["max"], "score": v["score"]} for v in out[:30]]}


@app.post("/alliances", status_code=201)
def alliance_create(body: AllyIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if config.OFFLINE: raise HTTPException(409, "online_only")
    try: a = community.create(db, my_club(user, db), body.name)
    except community.CommunityError as e: raise _ce(e)
    return {"id": a.id}


@app.post("/alliances/{aid}/join")
def alliance_join(aid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    try: community.join(db, my_club(user, db), aid)
    except community.CommunityError as e: raise _ce(e)
    return {"ok": True}


@app.post("/alliances/leave")
def alliance_leave(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    try: community.leave(db, my_club(user, db))
    except community.CommunityError as e: raise _ce(e)
    return {"ok": True}


@app.post("/alliances/kick/{club_id}")
def alliance_kick(club_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    try: community.kick(db, my_club(user, db), club_id)
    except community.CommunityError as e: raise _ce(e)
    return {"ok": True}


# ---- oyuncu gorunum veritabani ----
@app.get("/looks")
def looks_photos(ids: str = "", user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    try: want = [int(x) for x in ids.split(",") if x][:80]
    except ValueError: raise HTTPException(422, "bad_ids")
    rows = db.execute(select(models.PlayerLook, models.Player.age).join(models.Player, models.Player.id == models.PlayerLook.player_id).where(models.PlayerLook.player_id.in_(want), models.PlayerLook.photo.is_not(None))).all() if want else []
    return {"photos": {r.player_id: r.photo for r, age in rows if age >= MIN_PHOTO_AGE}}      # 18 yas alti: fotograf gosterilmez (vektor portre kalir)


@app.post("/admin/looks/generate", dependencies=[Depends(admin_only)])
def admin_looks_generate(db: Session = Depends(get_db)):
    have = {r.player_id: r for r in db.scalars(select(models.PlayerLook)).all()}
    n = 0
    for p in db.scalars(select(models.Player)).all():
        d = looks.row(p); r = have.get(p.id)
        if r is None: db.add(models.PlayerLook(player_id=p.id, look=d["look"], prompt=d["prompt"])); n += 1
        else: r.look = d["look"]; r.prompt = d["prompt"]
    db.commit(); return {"created": n, "total": len(have) + n}


@app.get("/admin/looks/export", dependencies=[Depends(admin_only)])
def admin_looks_export(db: Session = Depends(get_db)):
    import csv, io
    buf = io.StringIO(); w = csv.writer(buf); w.writerow(["player_id", "name", "position", "age", "prompt", "photo"])      # 18 yas alti satirlar da var; fotograf girilse de atlanir
    for r, p in db.execute(select(models.PlayerLook, models.Player).join(models.Player, models.Player.id == models.PlayerLook.player_id).order_by(models.PlayerLook.player_id)).all():
        w.writerow([p.id, p.name, p.position, p.age, r.prompt, r.photo or ""])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8")


MIN_PHOTO_AGE = 18


class PhotoImportIn(BaseModel):
    csv: str = Field(max_length=2_000_000)        # basliklar: player_id,photo (baska sutun olabilir)


@app.post("/admin/looks/import", dependencies=[Depends(admin_only)])
def admin_looks_import(body: PhotoImportIn, db: Session = Depends(get_db)):
    """Toplu fotograf adresi: export CSV'sinin 'photo' sutunu doldurulup geri yuklenir. 18 yas alti ve gecersiz adresler atlanir."""
    import csv, io
    rd = csv.DictReader(io.StringIO(body.csv)); out = {"updated": 0, "cleared": 0, "skipped_minor": 0, "bad": 0, "missing_player": 0}
    if not rd.fieldnames or "player_id" not in rd.fieldnames or "photo" not in rd.fieldnames: raise HTTPException(422, "bad_csv")
    for row in rd:
        try: pid = int(row["player_id"])
        except (ValueError, TypeError): out["bad"] += 1; continue
        ph = (row.get("photo") or "").strip()
        if ph and (len(ph) > 300 or not ph.startswith(("https://", "/"))): out["bad"] += 1; continue
        p = db.get(models.Player, pid)
        if not p: out["missing_player"] += 1; continue
        if ph and p.age < MIN_PHOTO_AGE: out["skipped_minor"] += 1; continue
        r = db.get(models.PlayerLook, pid)
        if r is None:
            d = looks.row(p); r = models.PlayerLook(player_id=pid, look=d["look"], prompt=d["prompt"]); db.add(r)
        if ph: r.photo = ph; out["updated"] += 1
        elif r.photo: r.photo = None; out["cleared"] += 1
    db.commit(); return out


class PhotoIn(BaseModel):
    photo: str | None = Field(default=None, max_length=300)


@app.put("/admin/looks/{player_id}", dependencies=[Depends(admin_only)])
def admin_looks_photo(player_id: int, body: PhotoIn, db: Session = Depends(get_db)):
    if body.photo and not body.photo.startswith(("https://", "/")): raise HTTPException(422, "bad_photo")
    p = db.get(models.Player, player_id)
    if not p: raise HTTPException(404, "no_player")
    if body.photo and p.age < MIN_PHOTO_AGE: raise HTTPException(422, "minor_no_photo")
    r = db.get(models.PlayerLook, player_id)
    if r is None:
        d = looks.row(p); r = models.PlayerLook(player_id=player_id, look=d["look"], prompt=d["prompt"]); db.add(r)
    r.photo = body.photo or None; db.commit(); return {"ok": True}


# ---- oyuncu gorsel motoru ----
@app.get("/visuals/manifest")
def visuals_manifest(ids: str = "", user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    try: want = [int(x) for x in ids.split(",") if x][:80]
    except ValueError: raise HTTPException(422, "bad_ids")
    rows = db.scalars(select(models.PlayerVisual).where(models.PlayerVisual.player_id.in_(want), models.PlayerVisual.status == "approved")).all() if want else []
    out = visuals.spec(); out["players"] = {r.player_id: {"v": r.visual_version, **r.manifest} for r in rows}
    return out


class VisualIn(BaseModel):
    visual_version: int = Field(default=1, ge=1, le=999)
    status: str = "approved"
    manifest: dict = Field(default_factory=dict)


@app.put("/admin/visuals/{player_id}", dependencies=[Depends(admin_only)])
def admin_visual_put(player_id: int, body: VisualIn, db: Session = Depends(get_db)):
    if body.status not in ("draft", "approved"): raise HTTPException(422, "bad_status")
    for k in ("base", "model3d"):
        v = body.manifest.get(k)
        if v is not None and not (isinstance(v, str) and v.startswith(("https://", "/"))): raise HTTPException(422, "bad_url")
    if not db.get(models.Player, player_id): raise HTTPException(404, "no_player")
    r = db.get(models.PlayerVisual, player_id)
    if r is None: r = models.PlayerVisual(player_id=player_id); db.add(r)
    r.visual_version = body.visual_version; r.status = body.status; r.manifest = body.manifest; db.commit(); return {"ok": True}


@app.delete("/admin/visuals/{player_id}", dependencies=[Depends(admin_only)])
def admin_visual_del(player_id: int, db: Session = Depends(get_db)):
    r = db.get(models.PlayerVisual, player_id)
    if r: db.delete(r); db.commit()
    return {"ok": True}


# ---- kullanici turnuvasi ----
class TourIn(BaseModel):
    name: str = Field(min_length=3, max_length=32)
    size: int = 8
    fmt: str = "knockout"


def _te(e): return HTTPException(409 if str(e) not in ("bad_name", "bad_size") else 422, str(e))


@app.get("/tournaments")
def tournaments(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if config.OFFLINE: return {"available": False}
    me = my_club(user, db); utourney.expire_open(db); db.commit()
    mine = utourney.active_for(db, me.id)
    last = db.scalars(select(models.UserTournament).where(models.UserTournament.status == "done").order_by(models.UserTournament.id.desc()).limit(5)).all()
    opn = db.scalars(select(models.UserTournament).where(models.UserTournament.status == "open").order_by(models.UserTournament.id.desc()).limit(20)).all()
    nm = lambda c: db.get(models.Club, c).name
    return {"available": True, "mine": utourney.view(db, mine, me.id) if mine else None,
            "open": [{"id": t.id, "fmt": utourney.fmt_of(db, t.id), "name": t.name, "size": t.size, "n": len(utourney.entries(db, t.id)), "creator": nm(t.creator_club_id)} for t in opn],
            "done": [{"id": t.id, "name": t.name, "champion": nm(t.champion_club_id)} for t in last]}


@app.get("/tournaments/{tid}")
def tournament_get(tid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    t = db.get(models.UserTournament, tid)
    if not t: raise HTTPException(404, "no_tournament")
    return utourney.view(db, t, my_club(user, db).id)


@app.post("/tournaments", status_code=201)
def tournament_create(body: TourIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    try: t = utourney.create(db, my_club(user, db), body.name, body.size, body.fmt)
    except utourney.TourneyError as e: raise _te(e)
    return {"id": t.id}


@app.post("/tournaments/{tid}/join")
def tournament_join(tid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    try: t = utourney.join(db, my_club(user, db), tid)
    except utourney.TourneyError as e: raise _te(e)
    return {"status": t.status}


@app.post("/tournaments/{tid}/leave")
def tournament_leave(tid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    try: utourney.leave(db, my_club(user, db), tid)
    except utourney.TourneyError as e: raise _te(e)
    return {"ok": True}


# ---- arkadaslar ----
@app.get("/friends")
def friends_list(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if config.OFFLINE: return {"available": False, "friends": []}
    out = []
    for f in db.scalars(select(models.Friendship).where(models.Friendship.user_id == user.id).order_by(models.Friendship.id)).all():
        c = db.get(models.Club, f.club_id)
        if not c or c.owner_id is None: continue
        out.append({"club_id": c.id, "club": c.name, "league": db.get(models.League, c.league_id).name, "status": activity.status(activity.last_seen(db, c.owner_id))})
    return {"available": True, "friends": out}


@app.post("/friends/{club_id}", status_code=201)
def friend_add(club_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if config.OFFLINE: raise HTTPException(409, "online_only")
    me = my_club(user, db); c = db.get(models.Club, club_id)
    if not c or c.owner_id is None or c.id == me.id: raise HTTPException(404, "no_peer")
    if db.scalar(select(models.Friendship.id).where(models.Friendship.user_id == user.id, models.Friendship.club_id == club_id)): return {"ok": True}
    if len(db.scalars(select(models.Friendship.id).where(models.Friendship.user_id == user.id)).all()) >= 50: raise HTTPException(409, "friends_full")
    db.add(models.Friendship(user_id=user.id, club_id=club_id)); db.commit(); return {"ok": True}


@app.delete("/friends/{club_id}")
def friend_del(club_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(delete(models.Friendship).where(models.Friendship.user_id == user.id, models.Friendship.club_id == club_id)); db.commit(); return {"ok": True}


# ---- hazirlik maci ----
def _fr_err(e): return HTTPException(409, str(e))


@app.get("/friendlies")
def friendlies(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if config.OFFLINE: return {"available": False}
    me = my_club(user, db); friendly.expire_old(db); db.commit()
    name = lambda cid: (db.get(models.Club, cid).name if db.get(models.Club, cid) else "?")
    chs = db.scalars(select(models.FriendlyChallenge).where(models.FriendlyChallenge.status == "pending",
                     or_(models.FriendlyChallenge.from_club_id == me.id, models.FriendlyChallenge.to_club_id == me.id)).order_by(models.FriendlyChallenge.id.desc())).all()
    ms = db.scalars(select(models.Match).where(models.Match.kind == "friendly", or_(models.Match.home_id == me.id, models.Match.away_id == me.id))
                    .order_by(models.Match.kickoff_utc.desc()).limit(15)).all()
    return {"available": True,
            "incoming": [{"id": c.id, "club_id": c.from_club_id, "club": name(c.from_club_id)} for c in chs if c.to_club_id == me.id],
            "outgoing": [{"id": c.id, "club_id": c.to_club_id, "club": name(c.to_club_id)} for c in chs if c.from_club_id == me.id],
            "matches": [{"id": m.id, "home": name(m.home_id), "away": name(m.away_id), "home_id": m.home_id, "kickoff_utc": m.kickoff_utc.isoformat() + "Z", "status": m.status,
                         "home_goals": m.home_goals, "away_goals": m.away_goals} for m in ms]}


@app.post("/friendlies/challenge/{club_id}", status_code=201)
def friendly_challenge(club_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    try: ch = friendly.challenge(db, my_club(user, db), club_id)
    except friendly.FriendlyError as e: raise _fr_err(e)
    return {"id": ch.id}


@app.post("/friendlies/{cid}/accept")
def friendly_accept(cid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    ch = db.get(models.FriendlyChallenge, cid)
    if not ch: raise HTTPException(404, "no_challenge")
    try: m = friendly.accept(db, my_club(user, db), ch)
    except friendly.FriendlyError as e: raise _fr_err(e)
    return {"match_id": m.id, "kickoff_utc": m.kickoff_utc.isoformat() + "Z"}


@app.post("/friendlies/{cid}/decline")
def friendly_decline(cid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    ch = db.get(models.FriendlyChallenge, cid); me = my_club(user, db)
    if not ch or ch.status != "pending" or me.id not in (ch.to_club_id, ch.from_club_id): raise HTTPException(404, "no_challenge")
    if ch.to_club_id == me.id:
        ch.status = "declined"; scheduler.notify(db, ch.from_club_id, "friendly_result", {"club": me.name, "ok": False})
    else: ch.status = "cancelled"
    db.commit(); return {"ok": True}


class HireIn(BaseModel):
    role: str
    tier: str


@app.post("/club/staff/hire")
@finance.cat("facility")
def staff_hire(body: HireIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); season = db.get(models.League, c.league_id).season
    if body.role not in infra.ROLES: raise HTTPException(404, "unknown_role")
    lv = {r: infra.role_level(db, c, r) for r in infra.ROLES}
    cand = next((x for x in infra.candidates(c, season, lv)[body.role] if x["tier"] == body.tier), None)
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


def _sponsor_view(db, c):
    lg = db.get(models.League, c.league_id); n = config.LEAGUE_SIZE * 2 - 2; base = config.ECON["sponsor_season"] * economy.level_factor(lg.level if hasattr(lg, "level") else 1) / n
    d = economy.active_deal(db, c)
    est = lambda k: round(n * base * (config.SPON[k]["fixed"] + config.SPON[k]["win"] * config.SPON_EXPECTED_WIN))
    offers = [] if d else [{"kind": k, "name": v["name"], "seasons": v["seasons"], "per_match": round(base * v["fixed"], 1), "per_win": round(base * v["win"], 1), "est_season": est(k), "note": v["note"]} for k, v in config.SPON.items()]
    earned = sum(e.amount for e in db.scalars(select(models.FinanceEntry).where(models.FinanceEntry.club_id == c.id, models.FinanceEntry.season == lg.season, models.FinanceEntry.category == "sponsor")).all())
    cur = None if not d else {"kind": d.kind, "name": config.SPON.get(d.kind, {}).get("name", d.kind), "per_match": round(base * d.fixed, 1), "per_win": round(base * d.win, 1), "left": d.season_from + d.seasons - lg.season, "seasons": d.seasons}
    return {"current": cur, "offers": offers, "earned_season": round(earned, 1), "default_per_match": round(base, 1), "expected_win": config.SPON_EXPECTED_WIN, "season": lg.season}


@app.get("/club/sponsor")
def club_sponsor(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    return _sponsor_view(db, my_club(user, db))


class SponsorIn(BaseModel):
    kind: str = Field(pattern="^(fixed|perf|long)$")


@app.post("/club/sponsor/accept")
def club_sponsor_accept(body: SponsorIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); lg = db.get(models.League, c.league_id)
    if economy.active_deal(db, c): raise HTTPException(409, "sponsor_active")
    v = config.SPON[body.kind]
    db.add(models.SponsorDeal(club_id=c.id, kind=body.kind, season_from=lg.season, seasons=v["seasons"], fixed=v["fixed"], win=v["win"])); db.commit()
    return _sponsor_view(db, c)


class IntensityIn(BaseModel):
    intensity: str = Field(pattern="^(light|normal|heavy)$")


@app.put("/club/training/intensity")
def set_training_intensity(body: IntensityIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); tp = db.get(models.TrainingPlan, c.id)
    if tp is None: tp = models.TrainingPlan(club_id=c.id); db.add(tp)
    tp.intensity = body.intensity; db.commit()
    return {"intensity": tp.intensity}


@app.get("/club/training/report")
def training_report(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    """Antrenman ekrani: program (odak + yuk), kondisyon ozeti ve sezon sonu gelisim gecmisi."""
    c = my_club(user, db)
    ps = db.scalars(select(models.Player).where(models.Player.club_id == c.id)).all()
    cond = [{"id": p.id, "name": p.name, "position": p.position, "age": p.age, "condition": round(p.condition, 1), "injured": p.injured_matches or 0, "minutes": p.minutes,
             "ovr": round(economy.ovr(p.position, p.abilities), 1)} for p in ps]
    names = {p.id: p.name for p in ps}
    logs = db.scalars(select(models.PlayerDevLog).where(models.PlayerDevLog.club_id == c.id).order_by(models.PlayerDevLog.season.desc(), models.PlayerDevLog.id)).all()
    hist = {}
    for l in logs:
        d = l.ovr_after - l.ovr_before
        hist.setdefault(l.season, []).append({"player_id": l.player_id, "name": names.get(l.player_id, "Ayrılan oyuncu"), "age": l.age, "before": l.ovr_before, "after": l.ovr_after, "delta": round(d, 1),
                                              "top": sorted(l.changes.items(), key=lambda kv: -abs(kv[1]))[:3]})
    return {"focus": c.training_focus, "intensity": development.intensity(db, c.id), "effects": config.TRAIN, "squad": cond,
            "avg_condition": round(sum(x["condition"] for x in cond) / max(1, len(cond)), 1),
            "history": [{"season": s, "players": sorted(v, key=lambda x: -x["delta"])} for s, v in hist.items()]}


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
            "matches": [{"id": m.id, "stage": m.stage, "leg": m.leg, "home": names.get(m.home_id), "away": names.get(m.away_id), "home_id": m.home_id, "away_id": m.away_id,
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


# ---- hedefler / odüller / izleme listesi ----
def _rw_err(fn):
    try: return fn()
    except rewards.RewardError as e: raise HTTPException(409, e.code)


@app.get("/club/goals")
def club_goals(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); r = rewards.view(db, c); db.commit(); return r


class ClaimIn(BaseModel):
    key: str = Field(max_length=24)


@app.post("/club/goals/claim")
def club_goals_claim(body: ClaimIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); r = _rw_err(lambda: rewards.claim(db, c, body.key)); db.commit()
    return {**r, "balance": round(c.balance, 1), "goals": rewards.view(db, c)}


@app.get("/club/watchlist")
def club_watchlist(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); out = []
    for pid in rewards.watch_ids(db, c):
        p = db.get(models.Player, pid)
        if not p: continue
        L = db.scalar(select(models.Listing).where(models.Listing.player_id == pid, models.Listing.status == "open"))
        out.append({"id": p.id, "name": p.name, "age": p.age, "position": p.position, "club": (db.get(models.Club, p.club_id).name if p.club_id else "Serbest"),
                    "ovr": round(economy.ovr(p.position, p.abilities), 1), "value": round(economy.market_value(p.position, p.abilities, p.age, p.potential), 1),
                    "listed": bool(L), "free": p.club_id is None, "mine": p.club_id == c.id})
    return {"players": out}


@app.post("/club/watchlist/{pid}")
def club_watch_add(pid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); _rw_err(lambda: rewards.watch_toggle(db, c, pid, True)); db.commit(); return {"ids": rewards.watch_ids(db, c)}


@app.delete("/club/watchlist/{pid}")
def club_watch_del(pid: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); _rw_err(lambda: rewards.watch_toggle(db, c, pid, False)); db.commit(); return {"ids": rewards.watch_ids(db, c)}


# ---- kulüp özel arma / forma ----
class StyleIn(BaseModel):
    hue1: int = Field(ge=0, le=359)
    hue2: int = Field(ge=0, le=359)
    pattern: int = Field(ge=0, le=2)
    crest: int = Field(ge=0, le=3)


@app.get("/clubs/styles")
def clubs_styles(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(models.Club.name, models.ClubStyle).join(models.ClubStyle, models.ClubStyle.club_id == models.Club.id).limit(2000)).all()
    return {"styles": {n: {"h1": st.hue1, "h2": st.hue2, "pat": st.pattern, "crest": st.crest} for n, st in rows}}


@app.put("/club/style")
def club_style(body: StyleIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); st = db.get(models.ClubStyle, c.id)
    if not st: st = models.ClubStyle(club_id=c.id); db.add(st)
    st.hue1, st.hue2, st.pattern, st.crest = body.hue1, body.hue2, body.pattern, body.crest
    db.commit(); return {"style": {"h1": st.hue1, "h2": st.hue2, "pat": st.pattern, "crest": st.crest}}


@app.delete("/club/style")
def club_style_reset(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    c = my_club(user, db); st = db.get(models.ClubStyle, c.id)
    if st: db.delete(st); db.commit()
    return {"style": None}


@app.get("/club/history")
def club_history(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    return history.view(db, my_club(user, db))
