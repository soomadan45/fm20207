"""Kulüp tarihi (tasarım belgesi 9.1: kulüp hafızası): şampiyonluklar, sezon geçmişi, rekorlar, efsaneler.
Yeni tablo yok; mevcut maç, puan durumu, turnuva, transfer ve oyuncu sezon verisinden okuma anında türetilir."""
from sqlalchemy import select, func, or_
from sqlalchemy.orm import Session
from . import models

COMP_TR = {"KUP": "Ulusal Kupa", "KSL": "Kıta Süper Ligi", "KL": "Kıta Ligi"}


def _rank(db, st: models.Standing):
    rows = db.scalars(select(models.Standing).where(models.Standing.league_id == st.league_id, models.Standing.season == st.season)
                      .order_by(models.Standing.points.desc(), (models.Standing.goals_for - models.Standing.goals_against).desc(), models.Standing.goals_for.desc())).all()
    for i, r in enumerate(rows):
        if r.club_id == st.club_id: return i + 1, len(rows)
    return 0, len(rows)


def view(db: Session, club: models.Club) -> dict:
    lg = db.get(models.League, club.league_id); cur = lg.season
    seasons, titles = [], 0
    for st in db.scalars(select(models.Standing).where(models.Standing.club_id == club.id, models.Standing.season < cur).order_by(models.Standing.season.desc())):
        rk, n = _rank(db, st); L = db.get(models.League, st.league_id)
        seasons.append({"season": st.season, "league": L.name if L else "", "level": L.level if L else 0, "rank": rk, "teams": n, "points": st.points, "won": st.won, "drawn": st.drawn,
                        "lost": st.lost, "gf": st.goals_for, "ga": st.goals_against})
        titles += rk == 1
    trophies = [{"kind": "league", "name": "Lig şampiyonluğu", "season": s["season"], "detail": s["league"]} for s in seasons if s["rank"] == 1]
    for c in db.scalars(select(models.Competition).where(models.Competition.champion_id == club.id).order_by(models.Competition.season.desc())):
        trophies.append({"kind": "cup", "name": COMP_TR.get(c.tier, c.tier) + " şampiyonluğu", "season": c.season, "detail": ""})
    trophies.sort(key=lambda t: -t["season"])
    ms = db.scalars(select(models.Match).where(models.Match.status == "finished", or_(models.Match.home_id == club.id, models.Match.away_id == club.id))
                    .order_by(models.Match.season, models.Match.round, models.Match.id)).all()
    big_w = big_l = None; run_u = run_w = best_u = best_w = 0; played = won = drawn = lost = gf = ga = 0
    names = {}
    def nm(i):
        if i not in names: names[i] = db.get(models.Club, i).name
        return names[i]
    for m in ms:
        home = m.home_id == club.id; f, a = (m.home_goals, m.away_goals) if home else (m.away_goals, m.home_goals)
        if f is None or a is None: continue
        opp = nm(m.away_id if home else m.home_id); played += 1; gf += f; ga += a
        rec = {"season": m.season, "round": m.round, "opp": opp, "gf": f, "ga": a, "home": home}
        if f > a:
            won += 1; run_w += 1; run_u += 1
            if not big_w or f - a > big_w["gf"] - big_w["ga"] or (f - a == big_w["gf"] - big_w["ga"] and f > big_w["gf"]): big_w = rec
        elif f == a: drawn += 1; run_w = 0; run_u += 1
        else:
            lost += 1; run_w = 0; run_u = 0
            if not big_l or a - f > big_l["ga"] - big_l["gf"]: big_l = rec
        best_u, best_w = max(best_u, run_u), max(best_w, run_w)
    tr = db.scalars(select(models.TransferRecord).where(models.TransferRecord.club_id == club.id)).all()
    buy = max((r for r in tr if r.kind in ("buy", "trade_in")), key=lambda r: r.fee, default=None)
    sell = max((r for r in tr if r.kind in ("sell", "trade_out")), key=lambda r: r.fee, default=None)
    t = lambda r: {"name": r.player_name, "fee": r.fee, "season": r.season, "other": r.other} if r and r.fee > 0 else None
    sc = db.execute(select(models.PlayerSeason.player_id, func.sum(models.PlayerSeason.goals), func.sum(models.PlayerSeason.apps), func.sum(models.PlayerSeason.assists))
                    .where(models.PlayerSeason.club_id == club.id).group_by(models.PlayerSeason.player_id).order_by(func.sum(models.PlayerSeason.goals).desc()).limit(5)).all()
    legends = []
    for pid, g, ap, asst in sc:
        p = db.get(models.Player, pid)
        if g: legends.append({"name": p.name if p else "?", "goals": int(g), "apps": int(ap or 0), "assists": int(asst or 0), "active": bool(p and p.club_id == club.id)})
    acad = db.scalars(select(models.Player).where(models.Player.club_id == club.id, models.Player.origin == "academy")).all()
    return {"season": cur, "titles": titles, "trophies": trophies, "seasons": seasons,
            "totals": {"played": played, "won": won, "drawn": drawn, "lost": lost, "gf": gf, "ga": ga},
            "records": {"biggest_win": big_w, "biggest_loss": big_l, "unbeaten": best_u, "win_streak": best_w, "top_buy": t(buy), "top_sell": t(sell)},
            "legends": legends, "academy": [{"name": p.name, "age": p.age, "position": p.position} for p in acad]}


def win_streak(db: Session, club: models.Club) -> int:
    """Son bitmiş maçlardan geriye doğru kesintisiz galibiyet sayısı."""
    ms = db.scalars(select(models.Match).where(models.Match.status == "finished", or_(models.Match.home_id == club.id, models.Match.away_id == club.id))
                    .order_by(models.Match.season.desc(), models.Match.round.desc(), models.Match.id.desc()).limit(12)).all()
    n = 0
    for m in ms:
        home = m.home_id == club.id; f, a = (m.home_goals, m.away_goals) if home else (m.away_goals, m.home_goals)
        if f is None or a is None or f <= a: break
        n += 1
    return n


def former_legends(db: Session, club: models.Club, min_goals: int = 8) -> list:
    """Kulüp adına en az `min_goals` gol atıp artık başka kulüpte olan oyuncular: [(Player, gol)]."""
    rows = db.execute(select(models.PlayerSeason.player_id, func.sum(models.PlayerSeason.goals)).where(models.PlayerSeason.club_id == club.id)
                      .group_by(models.PlayerSeason.player_id).having(func.sum(models.PlayerSeason.goals) >= min_goals)).all()
    out = []
    for pid, g in rows:
        p = db.get(models.Player, pid)
        if p and p.club_id and p.club_id != club.id: out.append((p, int(g)))
    return out
