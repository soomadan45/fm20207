"""Mac gunu akisi (belge bolum 14.3): kadro -> 1. devre -> devre arasi -> 2. devre -> sonuc."""
import json, os, random
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import development, config, models, economy, continental, cup, tactics, coach, infra, club_life, discipline, ops, events, clock
from .engine import TeamSetup, play_half, player_rating

FORM_COUNTS = {"4-4-2": (4, 4, 2), "4-3-3": (4, 3, 3), "3-5-2": (3, 5, 2), "4-5-1": (4, 5, 1)}


def _pdict(p: models.Player) -> dict:
    return {"id": p.id, "name": p.name, "position": p.position, "abilities": p.abilities,
            "personality": p.personality, "traits": p.traits,
            "condition": max(0.0, min(100.0, p.condition + 2.0 * p.form)) if p.form else p.condition,   # moral: -5..+5 -> +-10 kosul
            "bonus": config.DEV["bonus_academy"] if p.origin == "academy" else 0.0,
            "_cond0": p.condition}


def auto_lineup(players: list[models.Player], formation="4-4-2", banned=()) -> list[int]:
    ok = [p for p in players if p.injured_matches == 0 and p.id not in banned] or [p for p in players if p.id not in banned] or players
    d, m, a = FORM_COUNTS[formation]
    pick = []
    for pos, n in (("GK", 1), ("DEF", d), ("MID", m), ("ATT", a)):
        pool = sorted([p for p in ok if p.position == pos], key=lambda p: -player_rating(_pdict(p)))
        pick += [p.id for p in pool[:n]]
    return pick


def _tactic_snapshot(lu, ti=None) -> dict:
    return {"style": lu.style if lu else "possession", "roles": dict(lu.roles) if lu else {}, "instructions": dict(lu.instructions or {}) if lu else {},
            "team": tactics.clean_team({k: getattr(ti, k) for k in tactics.TEAM_KEYS} if ti else {})}


def build_setup(db: Session, club: models.Club, starters: list[int] | None = None, formation: str | None = None,
                commands: list | None = None, tac: dict | None = None) -> tuple[TeamSetup, list[int]]:
    players = db.scalars(select(models.Player).where(models.Player.club_id == club.id)).all()
    by_id = {p.id: p for p in players}
    lu = db.get(models.Lineup, club.id)
    banned = discipline.banned_ids(db, club.id)
    if starters is None:
        if lu and len(lu.starters) == 11 and all(i in by_id and by_id[i].injured_matches == 0 and i not in banned for i in lu.starters):
            starters, formation, commands = lu.starters, lu.formation, lu.commands
        elif lu and len(lu.starters) == 11 and all(i in by_id and by_id[i].injured_matches == 0 for i in lu.starters):
            # yalniz cezalilar var: cezalinin yerine ayni mevkideki en iyi uygun yedek girer, diger secimler korunur
            starters, formation, commands = list(lu.starters), lu.formation, lu.commands
            for k, i in enumerate(starters):
                if i in banned:
                    pool = sorted([p for p in players if p.position == by_id[i].position and p.id not in starters and p.injured_matches == 0 and p.id not in banned], key=lambda p: -player_rating(_pdict(p)))
                    if pool: starters[k] = pool[0].id
            if any(i in banned for i in starters):
                formation = formation or "4-4-2"; starters, commands = auto_lineup(players, formation, banned), []
        else:
            formation = formation or "4-4-2"
            starters, commands = auto_lineup(players, formation, banned), []
    xi = [_pdict(by_id[i]) for i in starters]
    bond_avg = config.ENGINE["ai_bond"]
    if club.owner_id is not None:
        rows = db.scalars(select(models.PairBond).where(models.PairBond.club_id == club.id)).all()
        s = set(starters)
        vals = [r.value for r in rows if r.player_a in s and r.player_b in s]
        if vals:
            bond_avg = sum(vals) / len(vals)
    ts = TeamSetup(club.id, club.name, formation or "4-4-2", xi, bond_avg, commands or [])
    if club.owner_id is not None:                      # taktik katmani yalniz insan kulupleri icin (yapay zeka notr 1.0)
        tac = tac or _tactic_snapshot(lu, db.get(models.TeamInstruction, club.id))
        for d in xi:
            role = tac["roles"].get(str(d["id"])) or tactics.DEFAULT_ROLE[d["position"]]
            d["role_mult"] = tactics.role_mult(tactics.role_fit(d["abilities"], role))
            d["instr_mult"] = tactics.instr_mult(tac["instructions"].get(str(d["id"]), "balanced"), d["position"])
        inf0 = infra.get(db, club); F0 = config.FITNESS            # mac ici sakatlik olasiligi (mac basina risk / 30 evre)
        for d in xi:
            d["inj_p"] = (F0["inj_base"] + F0["inj_fat"] * (100 - max(F0["floor"], d["_cond0"] + F0["play"])) / 60) * infra.injury_risk_mult(inf0) * config.TRAIN[development.intensity(db, club.id)]["inj"] / (2 * config.ENGINE["phases_per_half"])
        ts.ti = tactics.clean_team(tac.get("team")); ts.fx = tactics.team_effects(xi, ts.ti)
        ts.tact = tactics.team_mult(tactics.style_fit(xi, tac["style"]), club.familiarity)
        ments = [d["personality"]["football_mentality"] for d in xi]
        ts.tact = min(config.TACT["total_max"], ts.tact * coach.coach_mult(coach.get_coach(db, club.owner_id), sum(ments) / len(ments)))   # taktik + teknik direktor birlesik tavan
    return ts, list(starters)


def _store(match_id: int, half: int, data: dict) -> str:
    d = os.path.join(config.STORAGE_DIR, "matches"); os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{match_id}_h{half}.json")
    with open(path, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    return path


def event_path(match_id: int, half: int) -> str:
    return os.path.join(config.STORAGE_DIR, "matches", f"{match_id}_h{half}.json")


def lock_match(db: Session, match: models.Match):
    """Kadro kilidi (maca 15 dk kala): son kayitli dizilim ya da otomatik dizilim goruntusu alinir."""
    assert match.status == "scheduled", "match_not_scheduled"
    home, away = db.get(models.Club, match.home_id), db.get(models.Club, match.away_id)
    snaps = {}
    for side, club in (("home", home), ("away", away)):
        lu = db.get(models.Lineup, club.id)
        snaps[side] = _tactic_snapshot(lu, db.get(models.TeamInstruction, club.id) if club.owner_id is not None else None)
        if club.owner_id is not None:                   # taktik degistiyse asinalik duser (stil x0.70, diziliş x0.90)
            _ts, _ = build_setup(db, club, tac=snaps[side])
            tactics.apply_lock(club, _ts.formation, snaps[side]["style"])
    hs, hx = build_setup(db, home, tac=snaps["home"]); as_, ax = build_setup(db, away, tac=snaps["away"])
    match.state = {"lock": {"home": {"starters": hx, "formation": hs.formation, "commands": hs.commands, "tac": snaps["home"]},
                            "away": {"starters": ax, "formation": as_.formation, "commands": as_.commands, "tac": snaps["away"]}}}
    match.status = "locked"
    db.commit()


def _light(home, away) -> bool:
    """Cevrimdisi modda hicbir insan kulubunun oynamadigi maclar izlenmez: 2D kare ve olay dosyasi uretilmez (hiz)."""
    return config.OFFLINE and home.owner_id is None and away.owner_id is None


def run_half1(db: Session, match: models.Match) -> dict:
    if match.status == "scheduled":
        lock_match(db, match)
    assert match.status == "locked", "match_not_lockable"
    home, away = db.get(models.Club, match.home_id), db.get(models.Club, match.away_id)
    lk = match.state["lock"]
    hs, hx = build_setup(db, home, lk["home"]["starters"], lk["home"]["formation"], lk["home"]["commands"], lk["home"]["tac"])
    as_, ax = build_setup(db, away, lk["away"]["starters"], lk["away"]["formation"], lk["away"]["commands"], lk["away"]["tac"])
    light = _light(home, away)
    ref = discipline.referee(match.seed)
    ev = play_half(hs, as_, 1, match.seed, light=light, ref=ref)
    if not light: _store(match.id, 1, ev)
    match.state = {"g1": _goal_list(ev), "home": {"starters": hx, "formation": hs.formation, "commands": hs.commands, "tac": lk["home"]["tac"]},
                   "away": {"starters": ax, "formation": as_.formation, "commands": as_.commands, "tac": lk["away"]["tac"]},
                   "h1": ev["score_after"], "ref": ref, "d1": ev["discipline"], "s1": _half_summary(ev)}
    match.status = "halftime"
    db.commit()
    return ev


def _apply_halftime(db, club: models.Club, snap: dict, ht: dict):
    starters = list(snap["starters"])
    formation = ht.get("formation") or snap["formation"]
    by_id = {p.id: p for p in db.scalars(select(models.Player).where(models.Player.club_id == club.id)).all()}
    gone = set(snap.get("reds") or []); bans = discipline.banned_ids(db, club.id)
    for sub in (ht.get("subs") or [])[:3]:
        o, i = sub["out"], sub["in"]
        if o in starters and o not in gone and i in by_id and i not in starters and by_id[i].injured_matches == 0 and i not in bans:
            starters[starters.index(o)] = i
    tac = snap.get("tac")
    if tac is not None and ht.get("team") is not None: tac = {**tac, "team": tactics.clean_team(ht["team"])}      # devre arasi talimat degisikligi
    return build_setup(db, club, starters, formation, snap["commands"], tac)


def run_half2(db: Session, match: models.Match) -> dict:
    assert match.status == "halftime", "match_not_at_halftime"
    home, away = db.get(models.Club, match.home_id), db.get(models.Club, match.away_id)
    ht = match.halftime or {}
    reds1 = (match.state.get("d1") or {}).get("reds") or []
    hs, hx = _apply_halftime(db, home, {**match.state["home"], "reds": reds1}, ht.get("home", {}))
    as_, ax = _apply_halftime(db, away, {**match.state["away"], "reds": reds1}, ht.get("away", {}))
    style = {"home": (ht.get("home") or {}).get("style", "balanced"), "away": (ht.get("away") or {}).get("style", "balanced")}
    light = _light(home, away)
    ref = match.state.get("ref") or discipline.referee(match.seed)
    ev = play_half(hs, as_, 2, match.seed, score=tuple(match.state["h1"]), style=style, light=light, ref=ref, prior=match.state.get("d1"))
    if not light: _store(match.id, 2, ev)
    match.home_goals, match.away_goals = ev["score_after"]
    match.state = {**match.state, "final_starters": {"home": hx, "away": ax}, "injured": (ev.get("discipline") or {}).get("injured", [])}
    if match.kind != "friendly":
        _record_stats(db, match, home, away, hx, ax, match.state.get("g1", []) + _goal_list(ev))
        _record_ratings(db, match, home, away, ev)
    if match.kind == "league":
        s2 = _half_summary(ev); s1 = match.state.get("s1") or {}
        _record_league_stats(db, match, home, away, hx, ax, match.state.get("g1", []) + _goal_list(ev), s1, s2)
        add = lambda k: {s: (s1.get(k) or {}).get(s, 0) + s2[k][s] for s in ("home", "away")}
        match.state = {**match.state, "ms": {"poss": add("poss"), "shots": add("shots"), "sot": add("sot")}}
    match.status = "finished"
    if match.kind != "friendly": discipline.after_match(db, home, away, ev)
    _after_match(db, match, home, away, hx, ax)
    db.commit()
    return ev


def _record_ratings(db, match, home, away, ev2):
    """Insan kuluplerinin oyunculari icin mac puani + hareket istatistikleri (AI-AI maclarinda tutulmaz)."""
    from . import rating
    if _light(home, away) or (home.owner_id is None and away.owner_id is None and match.kind != "league"): return
    ev1 = None
    try:
        with open(event_path(match.id, 1)) as f: ev1 = json.load(f)
    except Exception: pass
    res = rating.rate_match([ev1, ev2], match.home_goals, match.away_goals)
    # online: lig maclarinda AI kuluplerinin oyunculari da puanlanir (lig istatistikleri: puan ortalamasi, macin adami); cevrimdisi: yalniz insan kulubu
    owners = {"home": home if (home.owner_id is not None or not config.OFFLINE) else None, "away": away if (away.owner_id is not None or not config.OFFLINE) else None}
    for pid, o in res.items():
        club = owners.get(o["side"])
        if club is None: continue
        db.add(models.PlayerMatchRating(match_id=match.id, player_id=pid, club_id=club.id, season=match.season, rating=o["rating"], stats=o["stats"]))


def _half_summary(ev: dict) -> dict:
    """Yari ozeti (lig istatistigi icin): kurtaris sayisi (savunan tarafa gore) ve kart alan oyuncular."""
    saves = {"home": 0, "away": 0}; yel, red = [], []
    poss = {"home": 0, "away": 0}; shots = {"home": 0, "away": 0}; sot = {"home": 0, "away": 0}
    for p in ev["phases"]:
        poss[p["possession"]] += 1
        if p["outcome"] != "none": shots[p["possession"]] += 1
        if p["outcome"] in ("goal", "save"): sot[p["possession"]] += 1
        if p["outcome"] == "save": saves["away" if p["possession"] == "home" else "home"] += 1
        for d in p.get("disc") or []:
            if d["type"] == "yellow": yel.append(d["player"]["id"])
            elif d["type"] == "second_yellow": yel.append(d["player"]["id"]); red.append(d["player"]["id"])
            elif d["type"] == "red": red.append(d["player"]["id"])
    return {"saves": saves, "yel": yel, "red": red, "poss": poss, "shots": shots, "sot": sot}


def _record_league_stats(db, match, home, away, hx, ax, goals, s1, s2):
    """TUM lig maclari icin oyuncu istatistigi (gol, asist, kurtaris, gol yememe, kart). AI-AI maclari dahil."""
    s1 = s1 or {"saves": {"home": 0, "away": 0}, "yel": [], "red": []}
    first = {"home": set(match.state["home"]["starters"]), "away": set(match.state["away"]["starters"])}
    ids = set(hx) | set(ax) | first["home"] | first["away"] | {g[0] for g in goals} | {g[1] for g in goals if g[1]} | set(s1["yel"]) | set(s2["yel"]) | set(s1["red"]) | set(s2["red"])
    pl = {p.id: p for p in db.scalars(select(models.Player).where(models.Player.id.in_(ids))).all()}
    side_of = {}
    for side, xi, club in (("home", set(hx) | first["home"], home), ("away", set(ax) | first["away"], away)):
        for pid in xi: side_of[pid] = (side, club)
    for pid, p in pl.items():
        if pid not in side_of and p.club_id in (home.id, away.id): side_of[pid] = ("home" if p.club_id == home.id else "away", home if p.club_id == home.id else away)
    have = {r.player_id: r for r in db.scalars(select(models.LeagueStat).where(models.LeagueStat.league_id == match.league_id, models.LeagueStat.season == match.season, models.LeagueStat.player_id.in_(ids))).all()}
    rows = {}
    def row(pid):
        if pid not in rows and pid in pl and pid in side_of:
            club = side_of[pid][1]
            r = have.get(pid)
            if not r:
                r = models.LeagueStat(league_id=match.league_id, season=match.season, player_id=pid, player_name=pl[pid].name, position=pl[pid].position,
                                      club_id=club.id, club_name=club.name, apps=0, goals=0, assists=0, saves=0, clean_sheets=0, yellow=0, red=0); db.add(r)
            else: r.club_id = club.id; r.club_name = club.name; r.position = pl[pid].position
            rows[pid] = r
        return rows.get(pid)
    for side, xi, conceded in (("home", hx, match.away_goals), ("away", ax, match.home_goals)):
        gks = [pid for pid in xi if pid in pl and pl[pid].position == "GK"]
        for pid in set(xi) | first[side]:
            r = row(pid)
            if r: r.apps += 1
        if gks:
            r = row(gks[0])
            if r:
                r.saves += s1["saves"][side] + s2["saves"][side]
                if conceded == 0: r.clean_sheets += 1
    for sc, asst in goals:
        r = row(sc)
        if r: r.goals += 1
        r = row(asst) if asst else None
        if r: r.assists += 1
    for pid in s1["yel"] + s2["yel"]:
        r = row(pid)
        if r: r.yellow += 1
    for pid in s1["red"] + s2["red"]:
        r = row(pid)
        if r: r.red += 1


def _goal_list(ev: dict) -> list:
    return [[p["player"]["id"], (p.get("assist") or {}).get("id")] for p in ev["phases"] if p["outcome"] == "goal" and p["player"]]


def _record_stats(db, match, home, away, hx, ax, goals):
    """Insan kuluplerinin oyuncularina mac/gol/asist yazar (AI-AI maclarinda tutulmaz)."""
    first = {"home": set(match.state["home"]["starters"]), "away": set(match.state["away"]["starters"])}
    owner = {}
    for club, xi, f in ((home, hx, first["home"]), (away, ax, first["away"])):
        if club.owner_id is not None:
            for pid in set(xi) | f: owner[pid] = club
    if not owner: return
    rows = {}
    def row(pid):
        club = owner[pid]; k = (pid, club.id)
        if k not in rows:
            r = db.scalar(select(models.PlayerSeason).where(models.PlayerSeason.player_id == pid, models.PlayerSeason.season == match.season, models.PlayerSeason.club_id == club.id))
            if not r:
                r = models.PlayerSeason(player_id=pid, season=match.season, club_id=club.id, club_name=club.name, apps=0, goals=0, assists=0); db.add(r)
            rows[k] = r
        return rows[k]
    for pid in owner: row(pid).apps += 1
    for sc, asst in goals:
        if sc in owner: row(sc).goals += 1
        if asst in owner: row(asst).assists += 1


def _after_match(db, match, home, away, hx, ax):
    F, B = config.FITNESS, config.BOND
    is_league = match.kind == "league"
    is_cont = match.kind == "cont"
    is_fr = match.kind == "friendly"
    rng = random.Random(match.seed + 7)
    st = {s.club_id: s for s in db.scalars(select(models.Standing).where(
        models.Standing.league_id == match.league_id, models.Standing.season == match.season,
        models.Standing.club_id.in_([home.id, away.id]))).all()}
    hg, ag = match.home_goals, match.away_goals
    for cid, gf, ga in (((home.id, hg, ag), (away.id, ag, hg)) if is_league else ()):
        s = st[cid]; s.played += 1; s.goals_for += gf; s.goals_against += ga
        if gf > ga: s.won += 1; s.points += 3
        elif gf == ga: s.drawn += 1; s.points += 1
        else: s.lost += 1
    for club, xi in ((home, hx), (away, ax)):
        inf = infra.get(db, club) if club.owner_id is not None else None
        tr = config.TRAIN[development.intensity(db, club.id)] if club.owner_id is not None else config.TRAIN["normal"]
        players = db.scalars(select(models.Player).where(models.Player.club_id == club.id)).all()
        played = set(xi)
        for p in players:
            was_injured = p.injured_matches > 0
            if p.injured_matches > 0 and not is_fr:
                p.injured_matches -= 1
            delta = F["play"] * (0.5 if is_fr else 1.0) if p.id in played else 0.0
            if p.id in played and club.owner_id is not None:      # tempo/pres yorgunlugu
                tm = ((match.state.get("home" if club.id == match.home_id else "away", {}).get("tac") or {}).get("team")) or {}
                fat = tactics.team_effects([{"position": "MID", "abilities": {}}], tm)["fat"]
                delta *= fat
            if p.id in played and club.owner_id is not None:
                ins = (match.state.get("home" if club.id == match.home_id else "away", {}).get("tac") or {}).get("instructions", {}).get(str(p.id))
                if ins in ("attack", "press"): delta -= config.TACT["instr_cond_cost"]
            if p.form and club.owner_id is not None:   # moral zamanla sifira doner
                p.form = 0.0 if abs(p.form) < 0.2 else round(p.form * 0.8, 2)
            p.condition = max(F["floor"], min(100.0, p.condition + delta + (config.CONT["rec"] if is_cont else F["rec"]) + (infra.recovery_bonus(inf) if inf else 0.0) + tr["rec"]))
            if p.id in played and not was_injured and not is_fr:
                p.minutes += 90
                risk = (F["inj_base"] + F["inj_fat"] * (100 - p.condition) / 60) * (infra.injury_risk_mult(inf) if inf else 1.0) * tr["inj"]
                hit = rng.random() < risk
                if club.owner_id is None and hit:           # yapay zeka: eskisi gibi zar
                    p.injured_matches = F["inj_len"]
            if club.owner_id is not None and not was_injured and not is_fr and p.id in (match.state.get("injured") or []):    # insan kulubu: macta gorulen sakatlik
                p.injured_matches = infra.injury_len(inf, F["inj_len"]) if inf else F["inj_len"]
        if club.owner_id is not None:
            tactics.gain_familiarity(club)
            if not is_fr: _update_bonds(db, club, players, played, is_cont)
            if is_league:
                lvl = db.get(models.League, match.league_id).level
                pts = st[club.id].points if club.id in st else 0
                economy.settle_match(db, match, club, club.id == match.home_id, lvl, pts, st[club.id].played if club.id in st else 1)
                mine_h = club.id == match.home_id
                ops.loan_tick(db, club); ops.promises_after_match(db, club, played)
                _opp = away if mine_h else home
                events.press_after_match(db, club, match.home_goals if mine_h else match.away_goals, match.away_goals if mine_h else match.home_goals, _opp.name, clock.now(), match.season)
                club_life.after_match(db, club, match.home_goals if mine_h else match.away_goals, match.away_goals if mine_h else match.home_goals, mine_h, match.away_id if mine_h else match.home_id)
    for side, club, xi_ in (("home", home, hx), ("away", away, ax)):
        if club.owner_id is not None:
            mg, og = (match.home_goals, match.away_goals) if side == "home" else (match.away_goals, match.home_goals)
            coach.on_match_finished(db, match, club, side, mg, og, xi_)
    if match.kind == "friendly":
        from . import utourney
        utourney.on_match_finished(db, match)
    if is_cont:
        if db.get(models.Competition, match.comp_id).tier == "KUP": cup.on_match_finished(db, match)
        else: continental.on_match_finished(db, match)


def _update_bonds(db, club, players, played, cont=False):
    by_id = {p.id: p for p in players}
    for r in db.scalars(select(models.PairBond).where(models.PairBond.club_id == club.id)).all():
        if r.player_a in played and r.player_b in played:
            km = (by_id[r.player_a].personality["football_mentality"] + by_id[r.player_b].personality["football_mentality"]) / 20
            r.value = min(100.0, r.value + config.BOND["rate"] * config.BOND["matches_ratio"] * (config.CONT["bond_factor"] if cont else 1.0) * km * (1 - r.value / 100))
        elif not cont:
            r.value = max(0.0, r.value - config.BOND["decay"])
