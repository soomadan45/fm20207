"""Kulup yasami (belge bolum 10-14): taraftar, bilet fiyati, kaptan, rekabet, haber akisi.
Yalniz INSAN kuluplerinde isler; varsayilan degerlerde (50/50/50, normal bilet) eski ekonomiyle birebir ayni sonuc verir.
Cevrim ici ve cevrimdisi modda ayni kod calisir."""
from sqlalchemy import select, func, or_, and_
from sqlalchemy.orm import Session
from . import models

TICKET = {"low": 0.8, "normal": 1.0, "high": 1.25}
TICKET_TR = {"low": "Düşük", "normal": "Normal", "high": "Yüksek"}
CAT = [(80, "Ezeli rakip"), (60, "Büyük rekabet"), (40, "Güçlü rekabet"), (20, "Gelişen rekabet"), (0, "Normal")]
clamp = lambda x, a=0.0, b=100.0: max(a, min(b, x))


def meta(db: Session, club: models.Club) -> models.ClubMeta:
    m = db.get(models.ClubMeta, club.id)
    if not m:
        m = models.ClubMeta(club_id=club.id, ticket="normal", fan_sat=50.0, fan_loyalty=50.0, fan_interest=50.0)
        db.add(m); db.flush()
    return m


# ---- taraftar ----
def attendance(m: models.ClubMeta) -> float:
    """Doluluk carpani: talep (memnuniyet %50, ilgi %30, sadakat %20) x fiyat esnekligi. Varsayilanda 1.0."""
    idx = (0.5 * m.fan_sat + 0.3 * m.fan_interest + 0.2 * m.fan_loyalty) / 100
    return max(0.3, min(1.25, (0.5 + idx) * TICKET[m.ticket] ** -1.2))


def gate_factor(m: models.ClubMeta) -> float:
    return attendance(m) * TICKET[m.ticket]


def after_match(db: Session, club: models.Club, gf: int, ga: int, is_home: bool, opp_id: int):
    m = meta(db, club); res = (gf > ga) - (gf < ga)
    d = {1: 1.6, 0: -0.2, -1: -1.8}[res] + max(-1.0, min(1.0, (gf - ga) * 0.3))
    if is_home: d += {"low": 0.5, "normal": 0.0, "high": -0.6}[m.ticket]
    m.fan_sat = clamp(m.fan_sat + d)
    m.fan_loyalty = clamp(m.fan_loyalty + (m.fan_sat - m.fan_loyalty) * 0.03)
    riv = rivalry(db, club.id, opp_id)["score"]
    m.fan_interest = clamp(m.fan_interest + (0.6 if res > 0 else -0.3 if res < 0 else 0.0) + (1.5 if riv >= 40 else 0.0))
    m.fan_interest = clamp(m.fan_interest + (50 - m.fan_interest) * 0.03)


# ---- kaptan ----
def captain_score(p: models.Player) -> float:
    """Liderlik %30, profesyonellik %20, takim saygisi %20, kulup baglari %15, soguk kanlilik %15 (1-20 -> 0-100)."""
    ps = p.personality or {}
    s = (0.30 * ps.get("leadership", 10) + 0.20 * ps.get("football_mentality", 10) + 0.20 * ps.get("agreeableness", 10)
         + 0.15 * ps.get("loyalty", 10) + 0.15 * (p.abilities or {}).get("composure", 10))
    return round(s * 5, 1)


def squad(db: Session, club: models.Club):
    return db.scalars(select(models.Player).where(models.Player.club_id == club.id)).all()


def captain(db: Session, club: models.Club, players=None):
    ps = players if players is not None else squad(db, club)
    if not ps: return None
    m = meta(db, club); cur = next((p for p in ps if p.id == m.captain_id), None)
    if cur: return cur
    best = max(ps, key=captain_score); m.captain_id = best.id; return best


def set_captain(db: Session, club: models.Club, pid: int) -> models.Player:
    ps = squad(db, club); new = next((p for p in ps if p.id == pid), None)
    if not new: raise ValueError("not_in_squad")
    old = captain(db, club, ps)
    if old and old.id != new.id:
        old.form = max(-5.0, (old.form or 0.0) - 0.5); new.form = min(5.0, (new.form or 0.0) + 0.5)
    meta(db, club).captain_id = new.id
    return new


# ---- rekabet ----
def _meetings(db: Session, a: int, b: int):
    return db.scalars(select(models.Match).where(models.Match.status == "finished",
                      or_(and_(models.Match.home_id == a, models.Match.away_id == b), and_(models.Match.home_id == b, models.Match.away_id == a)))).all()


def _ranks(db: Session, league_id: int):
    lg = db.get(models.League, league_id)
    rows = db.scalars(select(models.Standing).where(models.Standing.league_id == lg.id, models.Standing.season == lg.season)).all()
    order = sorted(rows, key=lambda r: (-r.points, -(r.goals_for - r.goals_against), -r.goals_for))
    return {r.club_id: i + 1 for i, r in enumerate(order)}, len(order)


def rivalry(db: Session, a: int, b: int, ranks=None) -> dict:
    """Rakiplik 0-100: yakin donem karsilasmalari 25, lig sirasi yakinligi 20, sampiyonluk/dusme yarisi 20, tarihsel 15, kupa/play-off 10, taraftar ilgisi 10."""
    ms = _meetings(db, a, b); ca, cb = db.get(models.Club, a), db.get(models.Club, b)
    recent = min(1.0, len([x for x in ms if x.season >= max(1, max((y.season for y in ms), default=1) - 1)]) / 4) * 25
    hist = min(1.0, len(ms) / 12) * 15; cup = min(1.0, len([x for x in ms if x.kind != "league"]) / 2) * 10
    close = race = 0.0
    if ca and cb and ca.league_id == cb.league_id:
        rk, n = ranks if ranks else _ranks(db, ca.league_id)
        if a in rk and b in rk and n > 1:
            close = (1 - abs(rk[a] - rk[b]) / (n - 1)) * 20
            race = 20.0 if (rk[a] <= 3 and rk[b] <= 3) or (rk[a] > n - 3 and rk[b] > n - 3) else 0.0
    ma = db.get(models.ClubMeta, a); fan = ((ma.fan_interest if ma else 50.0) / 100) * 10
    score = round(recent + close + race + hist + cup + fan, 1)
    return {"score": score, "cat": next(n for t, n in CAT if score >= t)}


def rivals(db: Session, club: models.Club, limit=3) -> list:
    rk = _ranks(db, club.league_id); out = []
    for o in db.scalars(select(models.Club).where(models.Club.league_id == club.league_id, models.Club.id != club.id)).all():
        r = rivalry(db, club.id, o.id, rk); out.append({"club_id": o.id, "name": o.name, **r})
    return sorted(out, key=lambda x: -x["score"])[:limit]


# ---- haber akisi: yalniz gercek oyun verisinden turetilir (belge bolum 12: sahte haber yok) ----
def news(db: Session, club: models.Club, limit=20) -> list:
    out = []; lg = db.get(models.League, club.league_id)
    names = {c.id: c.name for c in db.scalars(select(models.Club).where(models.Club.league_id == club.league_id)).all()}
    mine = db.scalars(select(models.Match).where(models.Match.status == "finished", or_(models.Match.home_id == club.id, models.Match.away_id == club.id))
                      .order_by(models.Match.kickoff_utc.desc()).limit(5)).all()
    for m in mine:
        me, op = (m.home_goals, m.away_goals) if m.home_id == club.id else (m.away_goals, m.home_goals)
        oid = m.away_id if m.home_id == club.id else m.home_id
        nm = names.get(oid) or (db.get(models.Club, oid).name if db.get(models.Club, oid) else "?")
        out.append({"ts": m.kickoff_utc.isoformat(), "icon": "⚽" if me > op else "🤝" if me == op else "😞", "tag": "Maç",
                    "text": f"{club.name} {m.home_goals}-{m.away_goals} {nm}" if m.home_id == club.id else f"{nm} {m.home_goals}-{m.away_goals} {club.name}"})
    last = db.scalar(select(func.max(models.Match.round)).where(models.Match.league_id == club.league_id, models.Match.status == "finished", models.Match.season == lg.season, models.Match.kind == "league"))
    if last:
        rm = db.scalars(select(models.Match).where(models.Match.league_id == club.league_id, models.Match.round == last, models.Match.season == lg.season, models.Match.status == "finished")).all()
        if rm:
            big = max(rm, key=lambda x: abs((x.home_goals or 0) - (x.away_goals or 0)) + 0.1 * ((x.home_goals or 0) + (x.away_goals or 0)))
            out.append({"ts": big.kickoff_utc.isoformat(), "icon": "🔥", "tag": "Lig", "text": f"{last}. haftanın öne çıkan skoru: {names.get(big.home_id, '?')} {big.home_goals}-{big.away_goals} {names.get(big.away_id, '?')}"})
            goals = sum((x.home_goals or 0) + (x.away_goals or 0) for x in rm)
            out.append({"ts": big.kickoff_utc.isoformat(), "icon": "📊", "tag": "Lig", "text": f"{last}. haftada {len(rm)} maçta toplam {goals} gol atıldı."})
    rk, n = _ranks(db, club.league_id)
    if rk and any(r > 1 for r in rk.values()):
        top = next((c for c, r in rk.items() if r == 1), None); pts = db.scalar(select(models.Standing.points).where(models.Standing.league_id == lg.id, models.Standing.season == lg.season, models.Standing.club_id == top))
        if top and pts: out.append({"ts": "9", "icon": "👑", "tag": "Lig", "text": f"Lider: {names.get(top, '?')} ({pts} puan). {club.name} şu an {rk.get(club.id, '?')}. sırada."})
    m = meta(db, club)
    if m.fan_sat >= 70: out.append({"ts": "8", "icon": "🎉", "tag": "Taraftar", "text": f"Taraftarlar mutlu: memnuniyet %{round(m.fan_sat)}. Tribünler dolu."})
    elif m.fan_sat <= 35: out.append({"ts": "8", "icon": "📣", "tag": "Taraftar", "text": f"Taraftarda huzursuzluk: memnuniyet %{round(m.fan_sat)}."})
    for e in db.scalars(select(models.ClubEvent).where(models.ClubEvent.club_id == club.id, models.ClubEvent.status != "pending").order_by(models.ClubEvent.id.desc()).limit(3)).all():
        out.append({"ts": e.created_at.isoformat(), "icon": "📋", "tag": "Kulüp", "text": f"{e.result or ''}"})
    out.sort(key=lambda x: x["ts"], reverse=True)
    return out[:limit]
