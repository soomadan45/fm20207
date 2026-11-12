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
MAXLV = 5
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
    b = 1 + 0.04 * (i.training - 1) + 0.006 * i.q.get("assistant", 0)
    if position == "GK": b += 0.01 * i.q.get("gk_coach", 0)
    return b


def recovery_bonus(i: Info) -> float:
    return 1.0 * (i.medical - 1) + 0.12 * i.q.get("fitness", 0)


def injury_len(i: Info, base: int) -> int:
    q = i.q.get("physio", 0)
    return max(2, base - (i.medical - 1) // 2 - (1 if q >= 10 else 0) - (1 if q >= 17 else 0))


def injury_risk_mult(i: Info) -> float:
    return max(0.6, 1 - 0.04 * (i.medical - 1) - 0.004 * i.q.get("fitness", 0))


def gate_mult(i: Info) -> float:
    return 1 + 0.12 * (i.stadium - 1)


def scout_info(i: Info) -> int:
    return 2 * i.q.get("scout", 0)


def season_cost(i: Info, staff_wages: float) -> float:
    return sum(FAC[k][2] * (getattr(i, k) - 1) for k in FAC) + staff_wages


def candidates(club: models.Club, season: int) -> dict:
    out = {}
    for role in ROLES:
        out[role] = []
        for t, (tn, (lo, hi), wage) in TIERS.items():
            rng = random.Random(club.id * 131 + season * 17 + sum(map(ord, role + t)))
            q = rng.randint(lo, hi)
            out[role].append({"tier": t, "tier_name": tn, "name": f"{rng.choice(FIRST)} {rng.choice(LAST)}", "quality": q,
                              "wage": round(wage * (0.9 + 0.2 * q / 20 * 2), 1)})
    return out
