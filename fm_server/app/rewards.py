"""Hedefler ve ödüller: günlük giriş serisi, haftalık görevler, başarımlar, izleme listesi.
Ödüller yalnız kasaya küçük nakit (kategori "reward") ekler; oyun içi satın alma yoktur. Her talep sunucuda doğrulanır
ve (kulüp, anahtar, dönem) benzersiz olduğu için iki kez alınamaz. Çevrim içi ve çevrimdışı modda aynı kod çalışır."""
from datetime import timedelta
from sqlalchemy import select, func, or_
from sqlalchemy.orm import Session
from . import models, clock, finance


class RewardError(Exception):
    def __init__(self, code): self.code = code


def unit(db: Session, club: models.Club) -> float:
    """Ödül birimi: sezonluk maaş yükünün %1,5'i (kulüp büyüklüğüne göre ölçeklenir)."""
    w = db.scalar(select(func.coalesce(func.sum(models.Player.wage), 0.0)).where(models.Player.club_id == club.id)) or 0.0
    return max(20.0, round(w * 0.015, 1))


def _season(db, club): return db.get(models.League, club.league_id).season


def _squad(db, club): return db.scalars(select(models.Player).where(models.Player.club_id == club.id)).all()


def _tot(db, club):
    r = db.execute(select(func.coalesce(func.sum(models.Standing.won), 0), func.coalesce(func.sum(models.Standing.goals_for), 0),
                          func.coalesce(func.sum(models.Standing.played), 0)).where(models.Standing.club_id == club.id)).one()
    return {"won": int(r[0]), "gf": int(r[1]), "played": int(r[2])}


def _last(db, club):
    m = db.scalar(select(models.Match).where(models.Match.kind == "league", models.Match.status == "finished",
                                             or_(models.Match.home_id == club.id, models.Match.away_id == club.id))
                  .order_by(models.Match.season.desc(), models.Match.round.desc()).limit(1))
    if not m: return None
    home = m.home_id == club.id
    gf, ga = (m.home_goals, m.away_goals) if home else (m.away_goals, m.home_goals)
    return {"key": f"{m.season}-{m.round}", "gf": gf or 0, "ga": ga or 0}


def _rank(db, club, season):
    rows = db.scalars(select(models.Standing).where(models.Standing.league_id == club.league_id, models.Standing.season == season)
                      .order_by(models.Standing.points.desc(), (models.Standing.goals_for - models.Standing.goals_against).desc(), models.Standing.goals_for.desc())).all()
    for i, s in enumerate(rows):
        if s.club_id == club.id: return i + 1, s.played
    return 0, 0


def watch_ids(db, club): return [w.player_id for w in db.scalars(select(models.Watch).where(models.Watch.club_id == club.id))]


def _ctx(db, club):
    sq = _squad(db, club); season = _season(db, club); last = _last(db, club); t = _tot(db, club); rk, pl = _rank(db, club, season)
    inf = db.get(models.ClubInfra, club.id); tr = db.scalars(select(models.TransferRecord).where(models.TransferRecord.club_id == club.id)).all()
    top = sorted(sq, key=lambda p: -p.condition)[:14]
    pos = {k: sum(1 for p in sq if p.position == k) for k in ("GK", "DEF", "MID", "ATT")}
    return {"sq": sq, "season": season, "last": last, "tot": t, "rank": rk, "played": pl, "infra": [inf.training, inf.medical, inf.stadium] if inf else [1, 1, 1],
            "buys": sum(1 for r in tr if r.kind in ("buy", "free", "trade_in")), "sells": sum(1 for r in tr if r.kind in ("sell", "trade_out")),
            "academy": sum(1 for p in sq if p.origin == "academy"), "watch": len(watch_ids(db, club)),
            "cond": (sum(p.condition for p in top) / len(top)) if top else 0, "pos": pos}


# (anahtar, ad, açıklama, ilerleme(ctx)->(şu an, hedef), dönem(ctx), ödül çarpanı)
MISSIONS = [
    ("m_win", "Maçı kazan", "Son lig maçını kazan.", lambda c: (1 if c["last"] and c["last"]["gf"] > c["last"]["ga"] else 0, 1), lambda c: c["last"]["key"] if c["last"] else "-", 3),
    ("m_goals", "Gol yağmuru", "Son lig maçında en az 2 gol at.", lambda c: (min(2, c["last"]["gf"]) if c["last"] else 0, 2), lambda c: c["last"]["key"] if c["last"] else "-", 2),
    ("m_clean", "Kalede sıfır", "Son lig maçında gol yeme.", lambda c: (1 if c["last"] and c["last"]["ga"] == 0 else 0, 1), lambda c: c["last"]["key"] if c["last"] else "-", 2),
    ("m_fit", "Taze kadro", "En kondisyonlu 14 oyuncunun ortalaması %85 üstünde olsun.", lambda c: (min(85, int(c["cond"])), 85), lambda c: str(c["season"]) + "-" + str(c["played"]), 2),
    ("m_balance", "Dengeli kadro", "Kadroda 2 kaleci, 5 defans, 5 orta saha, 3 forvet bulundur.", lambda c: (min(2, c["pos"]["GK"]) + min(5, c["pos"]["DEF"]) + min(5, c["pos"]["MID"]) + min(3, c["pos"]["ATT"]), 15), lambda c: str(c["season"]), 4),
    ("m_watch", "Yetenek avcısı", "İzleme listene 3 oyuncu ekle.", lambda c: (min(3, c["watch"]), 3), lambda c: str(c["season"]), 2),
    ("m_youth", "Altyapıdan çıkış", "Akademiden bir oyuncuyu kadroya kat.", lambda c: (min(1, c["academy"]), 1), lambda c: str(c["season"]), 5),
]
ACHIEVE = [
    ("a_win1", "İlk galibiyet", "Bir lig maçı kazan.", lambda c: (c["tot"]["won"], 1), 5),
    ("a_win10", "10 galibiyet", "Toplam 10 galibiyet.", lambda c: (c["tot"]["won"], 10), 15),
    ("a_win25", "25 galibiyet", "Toplam 25 galibiyet.", lambda c: (c["tot"]["won"], 25), 30),
    ("a_win50", "50 galibiyet", "Toplam 50 galibiyet.", lambda c: (c["tot"]["won"], 50), 60),
    ("a_gol50", "50 gol", "Kulüp toplam 50 gol atsın.", lambda c: (c["tot"]["gf"], 50), 15),
    ("a_gol150", "150 gol", "Kulüp toplam 150 gol atsın.", lambda c: (c["tot"]["gf"], 150), 40),
    ("a_buy1", "İlk transfer", "Bir oyuncu al.", lambda c: (c["buys"], 1), 5),
    ("a_sell1", "İlk satış", "Bir oyuncu sat.", lambda c: (c["sells"], 1), 5),
    ("a_tr10", "Piyasa kurdu", "Toplam 10 transfer işlemi.", lambda c: (c["buys"] + c["sells"], 10), 25),
    ("a_acad1", "Altyapı gururu", "Akademiden bir oyuncu yetiştir.", lambda c: (c["academy"], 1), 15),
    ("a_acad3", "Fabrika", "Kadroda 3 akademi oyuncusu bulundur.", lambda c: (c["academy"], 3), 40),
    ("a_infra3", "Modern tesis", "Bir tesisi 3. seviyeye çıkar.", lambda c: (max(c["infra"]), 3), 20),
    ("a_infra5", "Tam donanım", "Bir tesisi 5. seviyeye çıkar.", lambda c: (max(c["infra"]), 5), 50),
    ("a_leader", "Liderlik", "En az 8 maç sonra lider ol.", lambda c: (1 if c["rank"] == 1 and c["played"] >= 8 else 0, 1), 30),
    ("a_watch5", "Scout ağı", "İzleme listende 5 oyuncu olsun.", lambda c: (c["watch"], 5), 10),
]
DAILY_MAX = 7

# ---- haftalık canlı etkinlik: ISO haftasına göre dönen tema, süreli 3 görev + tamamlama bonusu ----
THEMES = [
    ("Hücum haftası", "Bu hafta hücum et: gol ve galibiyet peşinde ol.", [
        ("Bu hafta 3 gol at", lambda w: (min(3, w["gf"]), 3), 4),
        ("Bu hafta bir maç kazan", lambda w: (min(1, w["won"]), 1), 4),
        ("Bu hafta 2 maç oyna", lambda w: (min(2, w["played"]), 2), 3)]),
    ("Savunma haftası", "Kaleni kapat: az gol ye, galibiyeti koru.", [
        ("Bir maçta kalede sıfır", lambda w: (min(1, w["clean"]), 1), 5),
        ("Bu hafta bir maç kazan", lambda w: (min(1, w["won"]), 1), 4),
        ("Bu hafta en fazla 1 gol ye (en az 1 maç)", lambda w: ((1 if w["played"] and w["ga"] <= 1 else 0), 1), 4)]),
    ("Transfer haftası", "Piyasayı takip et: oyuncu izle, al-sat yap.", [
        ("İzleme listene 2 yeni oyuncu ekle", lambda w: (min(2, w["watched"]), 2), 3),
        ("Bu hafta bir oyuncu al", lambda w: (min(1, w["bought"]), 1), 5),
        ("Bu hafta bir oyuncu sat", lambda w: (min(1, w["sold"]), 1), 5)]),
]


def theme_for(week: int) -> int: return week % len(THEMES)


def _week(now):
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=now.weekday())
    iso = now.isocalendar(); return start, start + timedelta(days=7), f"{iso[0]}-W{iso[1]:02d}", iso[1]


def _wstats(db, club, a, b):
    ms = db.scalars(select(models.Match).where(models.Match.status == "finished", models.Match.kickoff_utc >= a, models.Match.kickoff_utc < b,
                                               or_(models.Match.home_id == club.id, models.Match.away_id == club.id))).all()
    w = {"played": 0, "won": 0, "gf": 0, "ga": 0, "clean": 0}
    for m in ms:
        home = m.home_id == club.id; f, g = (m.home_goals, m.away_goals) if home else (m.away_goals, m.home_goals)
        if f is None or g is None: continue
        w["played"] += 1; w["gf"] += f; w["ga"] += g; w["won"] += f > g; w["clean"] += g == 0
    tr = db.scalars(select(models.TransferRecord).where(models.TransferRecord.club_id == club.id, models.TransferRecord.created_at >= a, models.TransferRecord.created_at < b)).all()
    w["bought"] = sum(1 for r in tr if r.kind in ("buy", "free", "trade_in")); w["sold"] = sum(1 for r in tr if r.kind in ("sell", "trade_out"))
    w["watched"] = db.scalar(select(func.count()).select_from(models.Watch).where(models.Watch.club_id == club.id, models.Watch.created_at >= a, models.Watch.created_at < b)) or 0
    return w


def weekly(db, club, u):
    a, b, per, wk = _week(clock.now()); ti = theme_for(wk); name, desc, tasks = THEMES[ti]; w = _wstats(db, club, a, b); items = []
    for i, (n, prog, m) in enumerate(tasks):
        cur, tgt = prog(w); k = f"w{ti}_{i}"; done = bool(_claimed(db, club, k, per))
        items.append({"key": k, "name": n, "desc": "", "cur": cur, "target": tgt, "reward": round(u * m, 1), "claimed": done, "ready": cur >= tgt and not done})
    bk = f"w{ti}_b"; allc = all(x["claimed"] for x in items); bdone = bool(_claimed(db, club, bk, per))
    items.append({"key": bk, "name": "Hafta bonusu", "desc": "Üç görevi de tamamla.", "cur": sum(x["claimed"] for x in items), "target": len(tasks), "reward": round(u * 10, 1), "claimed": bdone, "ready": allc and not bdone})
    return {"theme": name, "desc": desc, "period": per, "ends_at": b.isoformat() + "Z", "items": items}, ti, per


def _claimed(db, club, key, period): return db.scalar(select(models.RewardClaim).where(models.RewardClaim.club_id == club.id, models.RewardClaim.key == key, models.RewardClaim.period == period))


def _grant(db, club, key, period, amount):
    if _claimed(db, club, key, period): raise RewardError("already_claimed")
    db.add(models.RewardClaim(club_id=club.id, key=key, period=period, amount=amount, created_at=clock.now()))
    with finance.tag("reward"): club.balance += amount
    db.flush(); return amount


def _streak(db, club, today):
    days = {r.period for r in db.scalars(select(models.RewardClaim).where(models.RewardClaim.club_id == club.id, models.RewardClaim.key == "daily"))}
    d = today if today.isoformat() in days else today - timedelta(days=1); n = 0
    while d.isoformat() in days: n += 1; d -= timedelta(days=1)
    return n


def daily_amount(u: float, streak_after: int) -> float: return round(u * (1 + 0.5 * (min(streak_after, DAILY_MAX) - 1)), 1)


def view(db: Session, club: models.Club) -> dict:
    c = _ctx(db, club); u = unit(db, club); today = clock.now().date(); st = _streak(db, club, today); got = bool(_claimed(db, club, "daily", today.isoformat()))
    nxt = st if got else st + 1
    ms, ach = [], []
    for k, n, d, prog, per, m in MISSIONS:
        cur, tgt = prog(c); p = per(c); done = bool(_claimed(db, club, k, p))
        ms.append({"key": k, "name": n, "desc": d, "cur": cur, "target": tgt, "reward": round(u * m, 1), "claimed": done, "ready": cur >= tgt and not done and p != "-"})
    for k, n, d, prog, m in ACHIEVE:
        cur, tgt = prog(c); done = bool(_claimed(db, club, k, "once"))
        ach.append({"key": k, "name": n, "desc": d, "cur": min(cur, tgt), "target": tgt, "reward": round(u * m, 1), "claimed": done, "ready": cur >= tgt and not done})
    wk, _, _ = weekly(db, club, u)
    return {"weekly": wk, "daily": {"streak": st, "claimed": got, "reward": daily_amount(u, nxt if got else st + 1), "max_days": DAILY_MAX, "next_reward": daily_amount(u, (st + 1) if got else st + 2)},
            "missions": ms, "achievements": ach, "ready": sum(1 for x in ms + ach + wk["items"] if x["ready"]) + (0 if got else 1)}


def claim(db: Session, club: models.Club, key: str) -> dict:
    c = _ctx(db, club); u = unit(db, club)
    if key == "daily":
        today = clock.now().date(); st = _streak(db, club, today)
        if _claimed(db, club, "daily", today.isoformat()): raise RewardError("already_claimed")
        amt = _grant(db, club, "daily", today.isoformat(), daily_amount(u, st + 1)); return {"amount": amt}
    if key.startswith("w") and key[1:2].isdigit():
        wk, ti, per = weekly(db, club, u)
        for x in wk["items"]:
            if x["key"] == key:
                if not x["ready"]: raise RewardError("already_claimed" if x["claimed"] else "not_ready")
                return {"amount": _grant(db, club, key, per, x["reward"])}
        raise RewardError("unknown_key")
    for k, n, d, prog, per, m in MISSIONS:
        if k == key:
            cur, tgt = prog(c); p = per(c)
            if p == "-" or cur < tgt: raise RewardError("not_ready")
            return {"amount": _grant(db, club, k, p, round(u * m, 1))}
    for k, n, d, prog, m in ACHIEVE:
        if k == key:
            cur, tgt = prog(c)
            if cur < tgt: raise RewardError("not_ready")
            return {"amount": _grant(db, club, k, "once", round(u * m, 1))}
    raise RewardError("unknown_key")


# ---- izleme listesi ----
def watch_toggle(db: Session, club: models.Club, pid: int, on: bool):
    w = db.scalar(select(models.Watch).where(models.Watch.club_id == club.id, models.Watch.player_id == pid))
    if on and not w:
        p = db.get(models.Player, pid)
        if not p or p.club_id == club.id: raise RewardError("bad_player")
        if db.scalar(select(func.count()).select_from(models.Watch).where(models.Watch.club_id == club.id)) >= 30: raise RewardError("watch_limit")
        db.add(models.Watch(club_id=club.id, player_id=pid, created_at=clock.now()))
    elif not on and w: db.delete(w)
    db.flush()
