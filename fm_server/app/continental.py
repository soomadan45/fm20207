"""Kita turnuvalari (belge bolum 17): Kitalar Sampiyonlar Ligi (KSL) ve Kita Ligi (KL).
32 takim: 8 grup x 4 (cift mac), ilk 2 -> son 16 (tek mac), ceyrek final (tek mac), yari final (cift mac), final (tek mac)."""
import random
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import config, models, economy
from .generator import make_squad
from . import finance

C = config.CONT
STAGE_ORDER = ["group", "r16", "qf", "sf", "final", "done"]


# ---------- dis ulke havuzu ----------
def ensure_externals(db: Session, countries: int) -> list[models.Club]:
    """Dis ulke takimlari: yalniz yapay zeka, ayri 'EXT' bolgesinde. Havuz gerektigi kadar buyutulur."""
    region = db.scalar(select(models.Region).where(models.Region.code == config.EXT_REGION))
    if not region:
        region = models.Region(code=config.EXT_REGION, name="Dis Ulkeler", language="tr", timezone="Europe/Istanbul")
        db.add(region); db.flush()
    lg = db.scalar(select(models.League).where(models.League.region_id == region.id))
    if not lg:
        lg = models.League(region_id=region.id, level=1, number=1, season=1, name="Dis Ulkeler", status="ready",
                           season_start=datetime(2000, 1, 1))
        db.add(lg); db.flush()
    have = db.scalars(select(models.Club).where(models.Club.league_id == lg.id).order_by(models.Club.id)).all()
    per = C["ext_per_country"]; lo, hi = C["ext_power"]
    for k in range(countries):
        cname = f"Ulke {k + 1}"
        power = lo + (hi - lo) * (k / max(1, countries - 1))
        existing = [c for c in have if c.country == cname]
        for j in range(len(existing), per):
            c = models.Club(league_id=lg.id, name=f"{cname} Takim {j + 1}", country=cname, base_power=power - 0.4 * j)
            db.add(c); db.flush()
            for p in make_squad(c.id * 53 + 11, config.SQUAD, c.base_power):
                db.add(models.Player(club_id=c.id, **p))
            have.append(c)
    db.flush()
    return [c for c in have if c.country and int(c.country.split()[1]) <= countries]


def _pick_externals(db, season: int, n_needed: int, offset_rank: int, places: int, countries_all: list[models.Club]) -> list[models.Club]:
    """Her ulkenin sezon siralamasi guc agirlikli rastgele cekilir; ilgili sira araligindaki takimlar alinir."""
    rng = random.Random(season * 7717 + offset_rank)
    by_country: dict[str, list] = {}
    for c in countries_all: by_country.setdefault(c.country, []).append(c)
    picked = []
    for cname in sorted(by_country):
        cl = by_country[cname]; order = []
        pool = list(cl)
        while pool:
            w = [max(1.0, c.base_power) ** 4 for c in pool]
            x = rng.choices(pool, weights=w)[0]; order.append(x); pool.remove(x)
        picked += order[offset_rank:offset_rank + places]
    rng.shuffle(picked)
    return picked[:n_needed]


def _draw_groups(rng, order: list[int], ctry: list[str]) -> list[list[int]]:
    """4 torba (guce gore), her gruba torbadan bir takim; ayni ulke ayni gruba dusmez. Rastgele denenir, olmazsa sirali dagitim."""
    G_ = C["groups"]
    for _ in range(3000):
        groups = [[] for _ in range(G_)]; used = [set() for _ in range(G_)]; ok = True
        for pot in range(4):
            idx = list(range(pot * G_, (pot + 1) * G_)); rng.shuffle(idx)
            slots = list(range(G_)); rng.shuffle(slots)
            for i in idx:
                g = next((x for x in slots if ctry[i] not in used[x]), None)
                if g is None: ok = False; break
                slots.remove(g); groups[g].append(order[i]); used[g].add(ctry[i])
            if not ok: break
        if ok: return groups
    by_c = sorted(range(len(order)), key=lambda i: (ctry[i], i))          # yedek: ulkeye gore diz, sirayla dagit
    groups = [[] for _ in range(G_)]
    for k, i in enumerate(by_c): groups[k % G_].append(order[i])
    return groups


# ---------- tarih ----------
def match_time(season_start: datetime, week: int, weekday: int, tz: str) -> datetime:
    base = season_start.date() + timedelta(days=(week - 1) * 7)
    d = base + timedelta(days=(weekday - base.weekday()) % 7)
    local = datetime(d.year, d.month, d.day, C["hour"], tzinfo=ZoneInfo(tz))
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def _add_match(db, comp: models.Competition, home: int, away: int, stage: str, week: int, tz: str, leg: int = 1, n: int = 0):
    h = db.get(models.Club, home)
    db.add(models.Match(league_id=h.league_id, season=comp.season, round=week, kind="cont", comp_id=comp.id, stage=stage, leg=leg,
                        home_id=home, away_id=away, kickoff_utc=match_time(comp.season_start, week, C["weekday"][comp.tier], tz),
                        seed=comp.id * 100000 + week * 100 + n))


# ---------- kurulum ----------
def create_competition(db: Session, region: models.Region, season: int, season_start: datetime, tier: str, club_ids: list[int]) -> models.Competition:
    """club_ids: gercek bolge kulupleri; kalan yerler dis ulkelerden cekilir (toplam C['teams'])."""
    need = C["teams"] - len(club_ids)
    countries = max(1, -(-need // (C["kcl_places"] if tier == "KSL" else C["kl_places"])))
    pool = ensure_externals(db, countries)
    ext = _pick_externals(db, season, need, 0 if tier == "KSL" else C["kcl_places"], C["kcl_places"] if tier == "KSL" else C["kl_places"], pool)
    ids = list(club_ids) + [c.id for c in ext]
    assert len(set(ids)) == C["teams"], "turnuva takim sayisi"
    comp = models.Competition(region_id=region.id, season=season, tier=tier, season_start=season_start)
    db.add(comp); db.flush()
    clubs = {c.id: c for c in db.scalars(select(models.Club).where(models.Club.id.in_(ids))).all()}
    country = lambda c: c.country or f"R{c.league_id and region.code}"
    # torbalar: guce gore 4 torba x 8; ayni ulkeden ikisi ayni gruba dusmez (acgozlu yerlestirme)
    rng = random.Random(comp.id * 31 + season)
    order = sorted(ids, key=lambda i: -clubs[i].base_power)
    groups = _draw_groups(rng, order, [country(clubs[i]) for i in order])
    tz = region.timezone
    for gi, g in enumerate(groups):
        for cid in g: db.add(models.CompEntry(comp_id=comp.id, club_id=cid, group_no=gi))
        a, b, c, d = g
        days = [[(a, b), (c, d)], [(a, c), (b, d)], [(a, d), (b, c)]]
        days += [[(y, x) for x, y in day] for day in days]
        for di, day in enumerate(days):
            for n, (h, w) in enumerate(day):
                _add_match(db, comp, h, w, "group", C["group_weeks"][di], tz, n=gi * 10 + n)
    db.flush()
    for e in db.scalars(select(models.CompEntry).where(models.CompEntry.comp_id == comp.id)).all():
        _pay(db, comp, e, C["pay"][tier]["entry"])
    return comp


# ---------- gelir ----------
def G() -> float: return config.ECON["tv_season"]


@finance.cat("continental")
def _pay(db, comp, entry: models.CompEntry, g: float):
    club = db.get(models.Club, entry.club_id)
    if club.owner_id is None or g <= 0: return 0.0
    E = config.ECON
    lvl = db.get(models.League, club.league_id).level
    cap = C["income_cap"] * (E["tv_season"] + E["gate_season"] + E["sponsor_season"]) * economy.level_factor(lvl)
    amt = max(0.0, min(g * G(), cap - entry.income))
    club.balance += amt; entry.income += amt
    return amt


# ---------- mac sonrasi ----------
@finance.cat("continental")
def on_match_finished(db: Session, m: models.Match):
    comp = db.get(models.Competition, m.comp_id)
    pay = C["pay"][comp.tier]
    hg, ag = m.home_goals, m.away_goals
    eh = db.scalar(select(models.CompEntry).where(models.CompEntry.comp_id == comp.id, models.CompEntry.club_id == m.home_id))
    ea = db.scalar(select(models.CompEntry).where(models.CompEntry.comp_id == comp.id, models.CompEntry.club_id == m.away_id))
    # bilet: ev sahibi insan kulubu, lig ev maci biletinin carpani kadar (kasa)
    home = db.get(models.Club, m.home_id)
    if home.owner_id is not None:
        lvl = db.get(models.League, home.league_id).level
        n = config.LEAGUE_SIZE * 2 - 2
        gate = config.ECON["gate_season"] * economy.level_factor(lvl) * 2 / n * pay["gate"]
        cap = C["income_cap"] * (config.ECON["tv_season"] + config.ECON["gate_season"] + config.ECON["sponsor_season"]) * economy.level_factor(lvl)
        amt = max(0.0, min(gate, cap - eh.income)); home.balance += amt; eh.income += amt
    if m.stage == "group":
        for e, gf, ga in ((eh, hg, ag), (ea, ag, hg)):
            e.played += 1; e.goals_for += gf; e.goals_against += ga
            if gf > ga: e.won += 1; e.points += 3; _pay(db, comp, e, pay["win"])
            elif gf == ga: e.drawn += 1; e.points += 1; _pay(db, comp, e, pay["draw"])
            else: e.lost += 1
    else:
        _settle_knockout_tie(db, comp, m)


def _penalties(db, m, a: int, b: int) -> int:
    rng = random.Random(m.seed + 99)
    pa, pb = db.get(models.Club, a).base_power, db.get(models.Club, b).base_power
    return a if rng.random() < 0.5 + 0.002 * (pa - pb) else b


def tie_matches(db, comp, stage, tie_key):
    return db.scalars(select(models.Match).where(models.Match.comp_id == comp.id, models.Match.stage == stage,
                                                 models.Match.seed % 100 == tie_key).order_by(models.Match.leg)).all()


def _settle_knockout_tie(db, comp, m):
    """Cift maclarda ikinci mac bitince toplam skor; esitlikte penalti. Kazanan state'e yazilir."""
    legs = 2 if m.stage == "sf" else 1
    # sira garantisi yok (PostgreSQL): iki ayak ayni tick'te bitebilir; hangisi sonra islenirse berabere hesaplanir
    ms = db.scalars(select(models.Match).where(models.Match.comp_id == comp.id, models.Match.stage == m.stage,
                                               ((models.Match.home_id == m.home_id) & (models.Match.away_id == m.away_id)) |
                                               ((models.Match.home_id == m.away_id) & (models.Match.away_id == m.home_id)))).all()
    a, b = m.home_id, m.away_id
    ga = gb = 0
    for x in ms:
        if x.home_goals is None: return
        if x.home_id == a: ga += x.home_goals; gb += x.away_goals
        else: gb += x.home_goals; ga += x.away_goals
    winner = a if ga > gb else b if gb > ga else _penalties(db, m, a, b)
    final_leg = next((x for x in ms if x.leg == 2), m) if legs == 2 else m      # kazanan ikinci ayak satirina yazilir
    final_leg.state = {**(final_leg.state or {}), "winner": winner, "agg": [ga, gb], "pens": ga == gb}


# ---------- asama ilerletme ----------
def _group_table(db, comp, g):
    es = db.scalars(select(models.CompEntry).where(models.CompEntry.comp_id == comp.id, models.CompEntry.group_no == g)).all()
    return sorted(es, key=lambda e: (-e.points, -(e.goals_for - e.goals_against), -e.goals_for, e.club_id))


def advance(db: Session) -> int:
    n = 0
    for comp in db.scalars(select(models.Competition).where(models.Competition.stage != "done", models.Competition.tier != "KUP")).all():
        ms = db.scalars(select(models.Match).where(models.Match.comp_id == comp.id, models.Match.stage == comp.stage)).all()
        if not ms or any(x.status != "finished" for x in ms): continue
        region = db.get(models.Region, comp.region_id); tz = region.timezone; pay = C["pay"][comp.tier]
        entries = {e.club_id: e for e in db.scalars(select(models.CompEntry).where(models.CompEntry.comp_id == comp.id)).all()}
        def reach(cid, stage, key):
            e = entries[cid]; e.reached = stage; _pay(db, comp, e, pay[key])
        if comp.stage == "group":
            tables = [_group_table(db, comp, g) for g in range(C["groups"])]
            for t in tables:
                for e in t[2:]: e.out = True
            pairs = []
            for g in range(0, C["groups"], 2):                       # grup g 1.'si vs grup g+1 2.'si ve tersi
                pairs += [(tables[g][0].club_id, tables[g + 1][1].club_id), (tables[g + 1][0].club_id, tables[g][1].club_id)]
            for k, (h, a) in enumerate(pairs):
                reach(h, "r16", "r16"); reach(a, "r16", "r16")
                _add_match(db, comp, h, a, "r16", C["r16_week"], tz, n=k)
            comp.stage = "r16"
        elif comp.stage in ("r16", "qf"):
            winners = [x.state["winner"] for x in sorted(ms, key=lambda x: x.seed % 100)]
            for x in ms:
                for cid in (x.home_id, x.away_id):
                    if cid != x.state["winner"]: entries[cid].out = True
            nxt = "qf" if comp.stage == "r16" else "sf"
            week = C["qf_week"] if nxt == "qf" else C["sf_weeks"][0]
            for k in range(0, len(winners), 2):
                h, a = winners[k], winners[k + 1]
                reach(h, nxt, nxt); reach(a, nxt, nxt)
                _add_match(db, comp, h, a, nxt, week, tz, leg=1, n=k // 2)
                if nxt == "sf": _add_match(db, comp, a, h, "sf", C["sf_weeks"][1], tz, leg=2, n=k // 2)
            comp.stage = nxt
        elif comp.stage == "sf":
            winners = []
            for x in ms:
                if x.leg == 2: winners.append((x.seed % 100, x.state["winner"]))
                for cid in (x.home_id, x.away_id):
                    if x.leg == 2 and cid != x.state["winner"]: entries[cid].out = True
            winners = [w for _, w in sorted(winners)]
            reach(winners[0], "final", "final"); reach(winners[1], "final", "final")
            _add_match(db, comp, winners[0], winners[1], "final", C["final_week"], tz)
            comp.stage = "final"
        elif comp.stage == "final":
            x = ms[0]; w = x.state["winner"]; comp.champion_id = w
            for cid in (x.home_id, x.away_id):
                if cid != w: entries[cid].out = True
            reach(w, "done", "champion"); comp.stage = "done"
        n += 1
    return n


def all_done(db: Session, region_id: int) -> bool:
    return not db.scalars(select(models.Competition.id).where(models.Competition.region_id == region_id, models.Competition.stage != "done")).first()


def qualify_next_season(db: Session, region: models.Region, top_ranking: list[int], season: int, season_start: datetime):
    """Sezon gecisinde: ust lig siralamasindan (onceki sezon) yeni sezonun turnuvalarini kurar."""
    k = C["kcl_places"]
    create_competition(db, region, season, season_start, "KSL", top_ranking[:k])
    create_competition(db, region, season, season_start, "KL", top_ranking[k:k + C["kl_places"]])
