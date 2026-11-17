"""Oyuncu gelisimi, antrenman odagi ve akademi (belge bolum 3, 7, 19). Her sezon gecisinde bir kez calisir."""
import random
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import config, models, infra, economy
from .generator import TECH, MENTAL, PHYS, GK_ATTRS, FIRST, LAST, TRAITS, PERSONALITY, FOCUS

GROUPS = {"PHYS": PHYS, "TECH": TECH, "MENTAL": MENTAL}
FOCUS_GROUP = {"technical": "TECH", "physical": "PHYS", "mental": "MENTAL"}
D = config.DEV


def _stoch(rng: random.Random, x: float) -> int:
    """Beklenen degeri korur: 0.4 -> %40 ihtimalle +1."""
    n = int(x // 1); frac = x - n
    return n + (1 if rng.random() < frac else 0)


def ability_delta(group: str, age: int, val: int, pot: int, mult: float, is_gk_attr: bool = False) -> float:
    grow_end, peak_end, loss = D["phases"][group]
    if is_gk_attr:
        grow_end, peak_end = 25, D["gk_decline_age"]
    if age <= grow_end:
        headroom = max(0.0, min(1.0, (pot - val) / 3.0))
        return D["grow"] * mult * headroom
    if age <= peak_end:
        return 0.1 * max(0.0, min(1.0, (pot - val) / 3.0))
    return -loss * (1 + D["decline_accel"] * (age - peak_end - 1))


def develop_ability_map(rng, abilities: dict, personality: dict, age: int, potential: int, minutes: float,
                        focus: str = "balanced", academy_level: int = 1, position: str = "MID", boost: float = 1.0) -> dict:
    """Bir sezonluk gelisim; yeni yetenek sozlugu doner. minutes: oynanan dakika (24 yas alti icin onemli)."""
    out = dict(abilities)
    mult = 1.0
    if age <= 24:
        mult = D["minutes_min_mult"] + (1 - D["minutes_min_mult"]) * min(1.0, minutes / D["minutes_full"])
    mult *= 0.85 + 0.30 * personality.get("football_mentality", 10) / 20
    mult *= boost
    fg = FOCUS_GROUP.get(focus)
    for name, v in abilities.items():
        if name in GK_ATTRS and position != "GK":
            continue
        group = "TECH" if name in TECH else "MENTAL" if name in MENTAL else "PHYS" if name in PHYS else "TECH"
        m = mult * (D["focus_up"] if fg == group else D["focus_down"] if fg else 1.0)
        d = ability_delta(group, age, v, potential, m, is_gk_attr=name in GK_ATTRS)
        out[name] = int(max(1, min(20, v + _stoch(rng, d) if d >= 0 else v - _stoch(rng, -d))))
    return out


def develop_mentality(rng, personality: dict, age: int, academy_level: int) -> dict:
    out = dict(personality)
    if age <= D["ment_youth_max_age"] and rng.random() < D["ment_base"] + D["ment_per_level"] * infra.acad_eff(academy_level):
        out["football_mentality"] = min(20, out["football_mentality"] + 1)
    return out


def intensity(db: Session, club_id: int) -> str:
    tp = db.get(models.TrainingPlan, club_id)
    return tp.intensity if tp and tp.intensity in config.TRAIN else "normal"


def run_season_development(db: Session, clubs: list[models.Club], season: int):
    """Sezon sonu: yas + gelisim. Yapay zeka kulupleri tam sure oynamis sayilir."""
    for c in clubs:
        rng = random.Random(c.id * 977 + season)
        human = c.owner_id is not None
        inf = infra.get(db, c) if human else None
        ints = intensity(db, c.id) if human else "normal"
        for p in db.scalars(select(models.Player).where(models.Player.club_id == c.id)).all():
            mins = p.minutes if human else D["minutes_full"]
            old = dict(p.abilities)
            p.abilities = develop_ability_map(rng, p.abilities, p.personality, p.age, p.potential, mins,
                                              c.training_focus if human else "balanced", c.academy_level, p.position,
                                              (infra.dev_boost(inf, p.position) * config.TRAIN[ints]["dev"]) if human else 1.0)
            if human:
                ch = {k: p.abilities[k] - v for k, v in old.items() if p.abilities.get(k, v) != v}
                db.add(models.PlayerDevLog(club_id=c.id, player_id=p.id, season=season, age=p.age, ovr_before=round(economy.ovr(p.position, old), 1),
                                           ovr_after=round(economy.ovr(p.position, p.abilities), 1), changes=ch))
            p.personality = develop_mentality(rng, p.personality, p.age, c.academy_level if human else 1)
            p.minutes = 0
        if human:
            _develop_youth(db, c, rng)


def _develop_youth(db: Session, c: models.Club, rng: random.Random):
    for y in db.scalars(select(models.Youth).where(models.Youth.club_id == c.id)).all():
        y.abilities = develop_ability_map(rng, y.abilities, y.personality, y.age, y.potential, D["minutes_full"],
                                          c.training_focus, c.academy_level, y.position)
        y.personality = develop_mentality(rng, y.personality, y.age, c.academy_level)
        y.age += 1; y.info = min(100, y.info + D["info_per_season"])


def youth_count(db: Session, club_id: int) -> int:
    return len(db.scalars(select(models.Youth.id).where(models.Youth.club_id == club_id)).all())


def make_youth(rng: random.Random, level: int) -> dict:
    pot = int(max(4, min(19, round(rng.gauss(D["intake_pot_base"] + D["intake_pot_per_level"] * infra.acad_eff(level), D["intake_pot_sd"])))))
    pos = rng.choices(["GK", "DEF", "MID", "ATT"], weights=[1, 3, 3, 2])[0]
    cur = max(1.0, pot * 0.5)
    ab = {}
    for n in TECH + MENTAL + PHYS:
        ab[n] = int(max(1, min(20, round(cur + rng.gauss(0, 1.3) + (1.5 if n in FOCUS[pos] else -0.5)))))
    for n in GK_ATTRS:
        ab[n] = int(max(1, min(20, round(cur + 1.5 + rng.gauss(0, 1.3)))) if pos == "GK" else max(1, min(3, round(rng.gauss(2, 1)))))
    pers = {k: int(max(1, min(20, round(rng.gauss(10, 4))))) for k in PERSONALITY}
    pers["football_mentality"] = int(max(1, min(20, round(rng.gauss(7, 3)))))
    return {"name": f"{rng.choice(FIRST)} {rng.choice(LAST)}", "age": 16, "position": pos, "abilities": ab,
            "personality": pers, "potential": pot, "traits": rng.sample(TRAITS, k=rng.choice([0, 0, 1]))}


def intake(db: Session, club: models.Club, season: int, n: int | None = None) -> int:
    """Akademi seviyesine gore yeni 16 yas adaylar. Kontenjan dolarsa en dusuk potansiyelli genc elenir."""
    rng = random.Random(club.id * 313 + season)
    n = n if n is not None else D["intake_base"] + int(infra.acad_eff(club.academy_level))
    for _ in range(n):
        db.add(models.Youth(club_id=club.id, info=min(100, D["info_start"] + infra.scout_info(infra.get(db, club))), **make_youth(rng, club.academy_level)))
    db.flush()
    ys = db.scalars(select(models.Youth).where(models.Youth.club_id == club.id).order_by(models.Youth.potential.desc(), models.Youth.id)).all()
    for y in ys[D["youth_max"]:]:
        db.delete(y)
    return n


def potential_hint(y: models.Youth) -> list[int]:
    """Bilgi puani arttikca daralan aralik; merkezden sapma oyuncuya ozgudur (sabit)."""
    hw = round(6 * (1 - y.info / 100))
    shift = ((y.id * 7) % (hw + 1)) - hw // 2 if hw else 0
    lo, hi = y.potential - hw + shift, y.potential + hw + shift
    lo, hi = max(1, min(lo, y.potential)), min(20, max(hi, y.potential))
    return [lo, hi]


def youth_out(y: models.Youth) -> dict:
    return {"id": y.id, "name": y.name, "age": y.age, "position": y.position, "abilities": y.abilities,
            "personality": y.personality if y.info >= 50 else None, "traits": y.traits if y.info >= 25 else None,
            "potential_hint": potential_hint(y), "can_promote": D["youth_promote_ages"][0] <= y.age <= D["youth_promote_ages"][1]}


def process_age_outs(db: Session, club: models.Club) -> int:
    """20 yasa gelen terfi etmemis gencler serbest oyuncu havuzuna duser."""
    n = 0
    for y in db.scalars(select(models.Youth).where(models.Youth.club_id == club.id, models.Youth.age >= D["youth_release_age"])).all():
        db.add(models.Player(club_id=None, name=y.name, age=y.age, position=y.position, abilities=y.abilities,
                             personality=y.personality, potential=y.potential, traits=y.traits, origin="academy"))
        db.delete(y); n += 1
    return n
