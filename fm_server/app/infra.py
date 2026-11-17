"""Tesisler ve kurmaylar. Yalniz insan kuluplerinde etkilidir; seviye 1 / kurmaysiz = eski davranis (etki yok)."""
import random
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import config, models
from .generator import FIRST, LAST

FAC = {  # anahtar: (ad, taban maliyet, sezonluk gider/seviye-1)
    "training": ("Antrenman sahası", 1200.0, 60.0),
    "medical": ("Sağlık merkezi", 1000.0, 50.0),
    "stadium": ("Stadyum", 1800.0, 90.0),
}
MAXLV = 10
# Etki egrisi: 1-5. seviyeler eski degerlerle ayni (kayitli oyunlar bozulmaz); 6-10. seviyeler yarim artisla (azalan verim; akademide 0.3).
def eff(lv: int) -> float:
    """Seviye -> etkin 'yukseltme sayisi' (lv-1, 6. seviyeden sonra 0.5'er)."""
    lv = max(1, int(lv)); return (lv - 1) if lv <= 5 else 4 + 0.5 * (lv - 5)


def acad_eff(lv: int) -> float:
    """Akademi seviyesi -> etkin seviye (5'e kadar ayni, sonra 0.3'er)."""
    lv = max(1, int(lv)); return lv if lv <= 5 else 5 + 0.3 * (lv - 5)


# Kurmay rolu -> bagli tesis; kurmay kalite tavani tesis seviyesiyle orantili (1. sv: 9 ... 10. sv: 20).
ROLE_FAC = {"assistant": "training", "fitness": "training", "gk_coach": "training", "physio": "medical", "scout": "academy"}


def staff_cap(level: int) -> int:
    return min(20, 8 + round(1.2 * max(1, int(level))))


def role_level(db, club, role: str) -> int:
    k = ROLE_FAC[role]
    if k == "academy": return club.academy_level
    r = db.get(models.ClubInfra, club.id); return getattr(r, k) if r else 1
ROLES = {"assistant": "Yardımcı antrenör", "fitness": "Kondisyon antrenörü", "gk_coach": "Kaleci antrenörü", "physio": "Fizyoterapist", "scout": "Gözlemci"}
TIERS = {"basic": ("Acemi", (5, 9), 60.0), "pro": ("Deneyimli", (10, 14), 160.0), "elite": ("Usta", (15, 19), 380.0)}


class Info:
    __slots__ = ("training", "medical", "stadium", "q")
    def __init__(self, lv, staff):
        self.training, self.medical, self.stadium = lv; self.q = staff


def get(db: Session, club: models.Club) -> Info:
    r = db.get(models.ClubInfra, club.id)
    st = {s.role: s.quality for s in db.scalars(select(models.Staff).where(models.Staff.club_id == club.id)).all()}
    return Info((r.training, r.medical, r.stadium) if r else (1, 1, 1), st)


def ensure(db: Session, club: models.Club) -> models.ClubInfra:
    r = db.get(models.ClubInfra, club.id)
    if not r:
        r = models.ClubInfra(club_id=club.id, training=1, medical=1, stadium=1); db.add(r); db.flush()
    return r


def dev_boost(i: Info, position: str) -> float:
    b = 1 + 0.04 * eff(i.training) + 0.006 * i.q.get("assistant", 0)
    if position == "GK": b += 0.01 * i.q.get("gk_coach", 0)
    return b


def recovery_bonus(i: Info) -> float:
    return 1.0 * eff(i.medical) + 0.12 * i.q.get("fitness", 0)


def injury_len(i: Info, base: int) -> int:
    q = i.q.get("physio", 0)
    return max(2, base - int(eff(i.medical)) // 2 - (1 if q >= 10 else 0) - (1 if q >= 17 else 0))


def injury_risk_mult(i: Info) -> float:
    return max(0.6, 1 - 0.04 * eff(i.medical) - 0.004 * i.q.get("fitness", 0))


def gate_mult(i: Info) -> float:
    return 1 + 0.12 * eff(i.stadium)


def scout_info(i: Info) -> int:
    return 2 * i.q.get("scout", 0)


def season_cost(i: Info, staff_wages: float) -> float:
    return sum(FAC[k][2] * (getattr(i, k) - 1) for k in FAC) + staff_wages


def candidates(club: models.Club, season: int, levels: dict | None = None) -> dict:
    """Aday kurmaylar; kalite araligi bagli tesis seviyesinin tavanina (staff_cap) gore olceklenir. levels: {rol: tesis seviyesi}."""
    out = {}
    for role in ROLES:
        out[role] = []
        cap = staff_cap((levels or {}).get(role, 1))
        for t, (tn, _old, wage) in TIERS.items():
            lo, hi = {"basic": (0.35, 0.50), "pro": (0.60, 0.75), "elite": (0.85, 1.0)}[t]
            lo, hi = max(1, round(cap * lo)), max(1, round(cap * hi))
            rng = random.Random(club.id * 131 + season * 17 + sum(map(ord, role + t)))
            q = rng.randint(lo, hi)
            out[role].append({"tier": t, "tier_name": tn, "name": f"{rng.choice(FIRST)} {rng.choice(LAST)}", "quality": q,
                              "wage": round(wage * (0.9 + 0.2 * q / 20 * 2), 1)})
    return out
