"""Hakem, disiplin ve cezalar. Hakem maca ozgu tohumdan uretilir (tekrar uretilebilir); kartlar motorda ayri rastgele akisla uretilir.
Kurallar: 3 sari kart = 1 mac ceza; ikinci sari = kirmizi (1 mac); direkt kirmizi = 2 mac. Cezalilar maca cikamaz (insan ve yapay zeka ayni)."""
import random
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import models

FIRST = ["Ahmet", "Mehmet", "Ali", "Hasan", "Murat", "Kemal", "Selim", "Emre", "Burak", "Serkan", "Orhan", "Levent", "Tolga", "Hakan", "Volkan", "Erdem", "Yusuf", "Cem"]
LAST = ["Yıldız", "Demir", "Çelik", "Aksoy", "Kaplan", "Doğan", "Şahin", "Arslan", "Koç", "Aydın", "Özkan", "Polat", "Kurt", "Güneş", "Bozkurt", "Tunç", "Erdoğan", "Sarı"]
STYLES = [("lenient", "Toleranslı", 0.75, 0.25), ("balanced", "Dengeli", 1.0, 0.5), ("strict", "Sert", 1.3, 0.25)]
YELLOW_LIMIT = 3


def referee(seed: int) -> dict:
    r = random.Random(seed * 53 + 7)
    key, label, strict, _ = r.choices(STYLES, weights=[s[3] for s in STYLES])[0]
    return {"name": f"{r.choice(FIRST)} {r.choice(LAST)}", "style": key, "label": label, "strict": strict}


def banned_ids(db: Session, club_id: int) -> dict:
    rows = db.execute(select(models.PlayerDiscipline.player_id, models.PlayerDiscipline.ban).join(models.Player, models.Player.id == models.PlayerDiscipline.player_id)
                      .where(models.Player.club_id == club_id, models.PlayerDiscipline.ban > 0)).all()
    return {pid: b for pid, b in rows}


def yellows_of(db: Session, club_id: int) -> dict:
    rows = db.execute(select(models.PlayerDiscipline.player_id, models.PlayerDiscipline.yellows).join(models.Player, models.Player.id == models.PlayerDiscipline.player_id)
                      .where(models.Player.club_id == club_id, models.PlayerDiscipline.yellows > 0)).all()
    return {pid: y for pid, y in rows}


def _row(db, pid):
    r = db.get(models.PlayerDiscipline, pid)
    if not r:
        r = models.PlayerDiscipline(player_id=pid, yellows=0, ban=0); db.add(r); db.flush()
    return r


def after_match(db: Session, home: models.Club, away: models.Club, ev2: dict) -> list:
    """Mac bitince: onceki cezalari dusur, yeni kartlari isle. Insan kuluplerine bildirim uretir. Donus: [(oyuncu, mac)]."""
    from . import scheduler          # dairesel ice aktarmayi onler
    ids = {home.id, away.id}
    for r in db.scalars(select(models.PlayerDiscipline).join(models.Player, models.Player.id == models.PlayerDiscipline.player_id)
                        .where(models.PlayerDiscipline.ban > 0, models.Player.club_id.in_(ids))).all():
        r.ban -= 1
    d = ev2.get("discipline") or {}
    reds, direct = set(d.get("reds") or []), set(d.get("direct") or [])
    out = []
    for pid, n in (d.get("yellows") or {}).items():
        pid = int(pid)
        if pid in reds and pid not in direct: continue           # ikinci sari: yalniz kirmizi cezasi
        r = _row(db, pid); r.yellows += 1
        if r.yellows >= YELLOW_LIMIT: r.yellows = 0; r.ban = max(r.ban, 1); out.append((pid, 1, "3 sarı kart"))
    for pid in reds:
        r = _row(db, pid); m = 2 if pid in direct else 1; r.ban = max(r.ban, m); out.append((pid, m, "kırmızı kart"))
    for pid, m, why in out:
        p = db.get(models.Player, pid)
        if p and p.club_id:
            c = db.get(models.Club, p.club_id)
            if c and c.owner_id is not None: scheduler.notify(db, c.id, "suspension", {"name": p.name, "matches": m, "why": why})
    return out
