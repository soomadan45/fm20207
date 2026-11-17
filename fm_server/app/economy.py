"""Ekonomi cekirdegi (belge bolum 9): deger, maas, mac basina gelir/gider, maas vergisi, mali kriz."""
import math, statistics
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from . import config, models, infra, club_life, finance
from .generator import FOCUS, GK_ATTRS


def ovr(position: str, abilities: dict) -> float:
    keys = GK_ATTRS if position == "GK" else FOCUS[position]
    return sum(abilities[k] for k in keys) / len(keys)


def market_value(position: str, abilities: dict, age: int, potential: int) -> float:
    """Piyasa degeri herkese acik bilgiyi yansitir; potansiyel burada GORUNEN (kaba) degil gercek ceiling kullanilirsa
    bilgi avantaji olusmaz, bu yuzden sadece yas+guc kullanilir; potansiyel primi 'known_potential' ile ayri hesaplanir."""
    E = config.ECON
    return E["value_base"] * math.exp(E["value_k"] * (ovr(position, abilities) - E["ovr_anchor"])) * _age_f(age)


def _age_f(age: int) -> float:
    E = config.ECON
    f = 1.0
    if age <= E["youth_age"]: f *= 1 + 0.5 * E["youth_pot_k"] * (E["youth_age"] - age + 1) / 2   # genc primi (yaygin bilgi)
    if age > E["old_age"]: f *= E["old_decay"] ** (age - E["old_age"])
    return f


def true_value(p: models.Player) -> float:
    """Potansiyeli bilen icin deger: genc oyuncuda ceiling-ovr farki prim olarak eklenir."""
    base = market_value(p.position, p.abilities, p.age, p.potential)
    if p.age <= config.ECON["youth_age"]:
        base *= 1 + config.ECON["youth_pot_k"] * max(0.0, p.potential - ovr(p.position, p.abilities)) * 0.5
    return base


def wage_for(p: models.Player, role: str = "core", tenure: int = 0) -> float:
    E = config.ECON
    w = max(E["wage_min"], market_value(p.position, p.abilities, p.age, p.potential) * E["wage_ratio"])
    if role == "rotation": w *= 1 - E["rotation_wage_discount"]
    w *= 1 - min(E["loyalty_discount_max"], E["loyalty_discount_per_season"] * tenure)
    return round(w, 1)


def level_factor(level: int) -> float:
    return config.ECON["level_rev"] ** (level - 1)


def season_wage_bill(db: Session, club_id: int) -> float:
    return float(db.scalar(select(func.coalesce(func.sum(models.Player.wage), 0.0)).where(models.Player.club_id == club_id)))


def league_median_bill(db: Session, league_id: int) -> float:
    rows = db.execute(select(func.sum(models.Player.wage)).join(models.Club, models.Club.id == models.Player.club_id)
                      .where(models.Club.league_id == league_id).group_by(models.Club.id)).scalars().all()
    return float(statistics.median(rows)) if rows else 0.0


def wage_tax(bill: float, median: float) -> float:
    """Medyanin 1.5x ustu icin %30, 2x ustu icin %50 (belge). Sezonluk tutar."""
    E = config.ECON
    t1, t2 = E["tax_t1"] * median, E["tax_t2"] * median
    return max(0.0, min(bill, t2) - t1) * E["tax_r1"] + max(0.0, bill - t2) * E["tax_r2"]


def init_club_finances(db: Session, club: models.Club, level: int, season: int = 1):
    """Kurulus: oyunculara maas/sozlesme atanir; baslangic kasasi bir sezonluk tipik fazla kadar."""
    E = config.ECON
    for p in club.players:
        p.wage = wage_for(p); p.contract_until = season + 1; p.joined_season = season
    f = level_factor(level)
    typical_surplus = (E["tv_season"] + E["gate_season"] + E["sponsor_season"]) * f - E["upkeep_season"] * f - sum(p.wage for p in club.players)
    with finance.tag("start"): club.balance = max(0.0, typical_surplus) * E["start_balance_seasons"]


def active_deal(db: Session, club: models.Club):
    lg = db.get(models.League, club.league_id)
    for d in db.scalars(select(models.SponsorDeal).where(models.SponsorDeal.club_id == club.id).order_by(models.SponsorDeal.id.desc())).all():
        if lg and d.season_from <= lg.season < d.season_from + d.seasons:
            return d
    return None


def settle_match(db: Session, match: models.Match, club: models.Club, is_home: bool, level: int, points: int, played: int):
    """Bir lig maci sonrasi kulubun kasasina islenir: TV/sponsor/tesis hissesi + (evdeyse) bilet - maas payi - vergi payi.
    Her sey 34'e bolunur; boylece sezon toplamlari config'teki yillik rakamlardir."""
    if club.owner_id is None:
        return
    E = config.ECON; n = config.LEAGUE_SIZE * 2 - 2; f = level_factor(level)
    inf = infra.get(db, club)
    sf = 0.85 + 0.30 * (points / max(1, 3 * played)); pf = 0.8 + 0.4 * (points / max(1, 3 * played))
    tv = E["tv_season"] * f / n; spons = E["sponsor_season"] * sf * f / n
    deal = active_deal(db, club)
    if deal:
        base = E["sponsor_season"] * f / n; won = (match.home_goals > match.away_goals) if is_home else (match.away_goals > match.home_goals)
        spons = base * deal.fixed + (base * deal.win if won else 0.0)
    gate = E["gate_season"] * f * 2 / n * pf * infra.gate_mult(inf) * club_life.gate_factor(club_life.meta(db, club)) if is_home else 0.0   # sezonda ~17 ic saha: ic sahada 2/n
    income = tv + spons + gate
    bill = season_wage_bill(db, club.id)
    tax = wage_tax(bill, league_median_bill(db, club.league_id))
    staff_w = sum(s.wage for s in db.scalars(select(models.Staff).where(models.Staff.club_id == club.id)).all())
    parts = {"wages": bill / n, "tax": tax / n, "upkeep": E["upkeep_season"] * f / n, "academy": config.DEV["academy_upkeep"] * club.academy_level / n, "staff": infra.season_cost(inf, staff_w) / n}
    expense = sum(parts.values())
    for k, v in (("tv", tv), ("sponsor", spons), ("gate", gate)):
        with finance.tag(k): club.balance += v
    for k, v in parts.items():
        with finance.tag(k): club.balance -= v
    return {"income": income, "expense": expense, "tax": tax / n}


def in_crisis(club: models.Club) -> bool:
    return club.balance < 0


def season_end_crisis(db: Session, club: models.Club) -> int | None:
    """Sezon sonunda bakiye hala negatifse en yuksek maasli oyuncu zorunlu satiliga cikar. Dondurur: oyuncu id."""
    if club.balance >= 0:
        return None
    top = db.scalars(select(models.Player).where(models.Player.club_id == club.id).order_by(models.Player.wage.desc())).first()
    if top: top.listed = True
    return top.id if top else None
