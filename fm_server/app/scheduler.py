"""Zamanlayici ve sezon gecisi (belge bolum 2, 6, 14.3). Her cagri idempotenttir: sunucu kapaliysa kacan isler tick ile yetisir."""
from datetime import datetime, timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import config, models, runner, events, economy, market, development, continental, cup, coach, league as lg, clubnames, ops, activity, clock
from .generator import make_squad, make_player
import random


def _purge_player(db, p):
    """Oyuncuyu ve ona bagli ilan/teklif/cift baglarini siler (PostgreSQL yabanci anahtar sirasi)."""
    lids = db.scalars(select(models.Listing.id).where(models.Listing.player_id == p.id)).all()
    if lids:
        for b in db.scalars(select(models.Bid).where(models.Bid.listing_id.in_(lids))).all(): db.delete(b)
        for L in db.scalars(select(models.Listing).where(models.Listing.id.in_(lids))).all(): db.delete(L)
    for b in db.scalars(select(models.PairBond).where((models.PairBond.player_a == p.id) | (models.PairBond.player_b == p.id))).all():
        db.delete(b)
    db.flush()
    from sqlalchemy import delete
    for t in models.Base.metadata.sorted_tables:                      # players'a yabanci anahtarla bagli kalan tum satirlar (disiplin, vb.): PostgreSQL silme sirasi
        if t.name in ("players", "listings", "bids", "pair_bonds"): continue
        for fk in t.foreign_keys:
            if fk.column.table.name == "players" and fk.column.name == "id": db.execute(delete(t).where(fk.parent == p.id))
    db.flush()
    db.delete(p)


def notify(db: Session, club_id: int, kind: str, payload: dict):
    club = db.get(models.Club, club_id)
    if club and club.owner_id:
        db.add(models.Notification(user_id=club.owner_id, kind=kind, payload=payload))


def ranking(db: Session, league: models.League, season: int | None = None) -> list[int]:
    """Lig sirasi: puan, averaj, atilan gol; esitlikte kulup id (deterministik)."""
    season = season or league.season
    rows = db.scalars(select(models.Standing).where(models.Standing.league_id == league.id,
                                                    models.Standing.season == season)).all()
    rows.sort(key=lambda r: (-r.points, -(r.goals_for - r.goals_against), -r.goals_for, r.club_id))
    return [r.club_id for r in rows]


def tick(db: Session, now: datetime) -> dict:
    stats = {"locked": 0, "half1": 0, "half2": 0, "playoffs": 0, "rollovers": 0, "auctions": 0}
    lock_before = timedelta(minutes=config.LOCK_MINUTES_BEFORE)
    # 1) kadro kilidi
    for m in db.scalars(select(models.Match).where(models.Match.status == "scheduled",
                                                   models.Match.kickoff_utc <= now + lock_before)).all():
        runner.lock_match(db, m); stats["locked"] += 1
        for cid in (m.home_id, m.away_id):
            notify(db, cid, "match_soon", {"match_id": m.id, "kickoff_utc": m.kickoff_utc.isoformat() + "Z"})
    # 2) 1. devre
    for m in db.scalars(select(models.Match).where(models.Match.status == "locked", models.Match.kickoff_utc <= now)).all():
        runner.run_half1(db, m); stats["half1"] += 1
        for cid in (m.home_id, m.away_id):
            notify(db, cid, "halftime_window", {"match_id": m.id})
    # 3) 2. devre (devre arasi penceresi bitince)
    for m in db.scalars(select(models.Match).where(models.Match.status == "halftime")).all():
        if m.kickoff_utc + timedelta(seconds=config.HALFTIME_AT_SECONDS) <= now:
            runner.run_half2(db, m); stats["half2"] += 1
            for cid in (m.home_id, m.away_id):
                notify(db, cid, "result", {"match_id": m.id, "score": [m.home_goals, m.away_goals]})
    db.commit()
    # 4) lig bitisi -> play-off, play-off bitisi -> sezon gecisi
    for league in db.scalars(select(models.League).where(models.League.status == "running")).all():
        stats["playoffs"] += _maybe_create_playoffs(db, league)
    for league in db.scalars(select(models.League).where(models.League.status == "playoffs")).all():
        _maybe_mark_ready(db, league)
    db.commit()
    stats["cont_stages"] = continental.advance(db) + cup.advance(db)
    db.commit()
    real = db.scalars(select(models.Region).where(models.Region.code != config.EXT_REGION)).all()
    for region in real:
        _maybe_open_window(db, region, now)
    stats["auctions"] = market.close_due_listings(db, now)
    db.commit()
    for region in real:
        stats["rollovers"] += _maybe_rollover(db, region, now)
    stats["events"] = events.process(db, now)
    activity.release_inactive(db, clock.now())      # gercek saat: test/simulasyon tikleri gelecege atlasa da yoneticiyi pasif saymaz
    db.commit()
    return stats


def _maybe_open_window(db, region, now):
    """Tum ligler 'ready' olunca transfer penceresi acilir (ara hafta); ilanlar rollover'dan 6 saat once kapanir."""
    leagues = db.scalars(select(models.League).where(models.League.region_id == region.id)).all()
    if not leagues or any(l.status != "ready" for l in leagues): return
    season = max(l.season for l in leagues)
    end = max(l.season_start for l in leagues) + timedelta(weeks=config.SEASON_WEEKS)
    market.open_window(db, region, season, max(now, end - timedelta(hours=config.MARKET["close_before_rollover_h"])))
    db.commit()


def _league_matches(db, league, kind):
    return db.scalars(select(models.Match).where(models.Match.league_id == league.id,
                                                 models.Match.season == league.season,
                                                 models.Match.kind == kind)).all()


def _maybe_create_playoffs(db, league) -> int:
    ms = _league_matches(db, league, "league")
    if not ms or any(m.status != "finished" for m in ms):
        return 0
    if league.level == 1:                       # en ust ligde yukselme yok
        league.status = "ready"; return 0
    rk = ranking(db, league)
    a, b = config.PLAYOFF_PLACES
    region = db.get(models.Region, league.region_id)
    when = lg.kickoff_times(league.season_start + timedelta(weeks=config.SEASON_WEEKS - 1), 1, region.timezone)[0]
    db.add(models.Match(league_id=league.id, season=league.season, round=99, kind="playoff",
                        home_id=rk[a - 1], away_id=rk[b - 1], kickoff_utc=when, seed=league.id * 977 + league.season))
    league.status = "playoffs"
    return 1


def _maybe_mark_ready(db, league):
    po = _league_matches(db, league, "playoff")
    if po and all(m.status == "finished" for m in po):
        league.status = "ready"


def _maybe_rollover(db: Session, region: models.Region, now: datetime) -> int:
    leagues = db.scalars(select(models.League).where(models.League.region_id == region.id)).all()
    if not leagues or any(l.status != "ready" for l in leagues) or not continental.all_done(db, region.id):
        return 0
    end = max(l.season_start for l in leagues) + timedelta(weeks=config.SEASON_WEEKS)
    if now < end:
        return 0
    if db.scalar(select(models.Listing.id).where(models.Listing.region_id == region.id, models.Listing.status == "open")):
        return 0          # acik ilanlar once kapanir
    apply_rollover(db, region, leagues)
    return 1


def apply_rollover(db: Session, region: models.Region, leagues: list[models.League]):
    by_pos = {(l.level, l.number): l for l in leagues}
    bottom = max(l.level for l in leagues)
    moves: dict[int, int] = {}                  # club_id -> yeni lig id
    replaced: list[int] = []                    # alt seviyede yeni yapay zeka ile degisecek kulupler
    report: dict[int, str] = {}
    clubs = {c.id: c for c in db.scalars(select(models.Club).where(models.Club.league_id.in_([l.id for l in leagues]))).all()}
    top_rank = ranking(db, by_pos[(1, 1)])          # kita turnuvasi kontenjani: bitmis sezonun ust lig siralamasi
    info: dict[int, dict] = {}                  # insan kulupleri icin sezon ozeti (bildirim yukune girer)
    for l in leagues:
        rk = ranking(db, l)
        st_rows = {r.club_id: r for r in db.scalars(select(models.Standing).where(models.Standing.league_id == l.id, models.Standing.season == l.season)).all()}
        for i, cid in enumerate(rk):
            if clubs[cid].owner_id:
                r = st_rows[cid]
                info[cid] = {"season": l.season, "league": l.name, "level": l.level, "pos": i + 1, "n": len(rk), "points": r.points,
                             "won": r.won, "drawn": r.drawn, "lost": r.lost, "gf": r.goals_for, "ga": r.goals_against,
                             "champion": clubs[rk[0]].name, "champion_is_me": rk[0] == cid}
                if l.level == 1:
                    info[cid]["cont"] = "ksl" if i < 4 else "kl" if i < 8 else None
        # yukselenler
        if l.level > 1:
            po = _league_matches(db, l, "playoff")[0]
            winner = po.home_id if po.home_goals >= po.away_goals else po.away_id
            parent = by_pos[(l.level - 1, (l.number + 1) // 2)]
            for cid in (rk[0], winner):
                moves[cid] = parent.id; report[cid] = "promoted"
        # dusenler: sondan 4 kulup (ilk sezon korumali kulup dusmez, siradaki dusurulur)
        candidates = [c for c in reversed(rk) if c not in moves and not clubs[c].relegation_protected]
        down = candidates[:config.RELEGATED]
        if l.level == bottom:
            for cid in down:
                if clubs[cid].owner_id is None:
                    replaced.append(cid)
        else:
            kids = [by_pos[(l.level + 1, 2 * l.number - 1)], by_pos[(l.level + 1, 2 * l.number)]]
            for i, cid in enumerate(down):
                moves[cid] = kids[i % 2].id; report[cid] = "relegated"
    for cid, inf_ in info.items():
        ops.settle_goal(db, clubs[cid], inf_["pos"])
    ops.return_loans(db, leagues[0].season)
    for cid, new_league in moves.items():
        clubs[cid].league_id = new_league
    # alt seviyede: dusen yapay zeka kulupleri yeni yapay zeka kulupleriyle degisir
    for n, cid in enumerate(replaced):
        c = clubs[cid]
        for p in db.scalars(select(models.Player).where(models.Player.club_id == cid)).all():
            _purge_player(db, p)
        c.name = clubnames.club_name(region.code, 270 + cid % 100) or f"{region.name} Yeni Takim {region.code}{cid}"
        for p in make_squad(cid * 31 + leagues[0].season, config.SQUAD, 55.0):
            db.add(models.Player(club_id=cid, **p))
        db.flush(); db.refresh(c); economy.init_club_finances(db, c, bottom, leagues[0].season + 1)
    db.flush()
    # yeni sezon
    for l in leagues:
        l.season += 1
        l.season_start = l.season_start + timedelta(weeks=config.SEASON_WEEKS)
        l.status = "running"
    db.flush()
    for l in leagues:
        ids = [c.id for c in db.scalars(select(models.Club).where(models.Club.league_id == l.id).order_by(models.Club.id)).all()]
        assert len(ids) == config.LEAGUE_SIZE, f"lig boyutu bozuldu: {l.name} {len(ids)}"
        random.Random(l.id * 7919 + l.season).shuffle(ids)
        for cid in ids:
            db.add(models.Standing(league_id=l.id, season=l.season, club_id=cid))
        lg.create_fixtures(db, l, ids, region.timezone)
    coach.season_end(db, [c.owner_id for c in clubs.values() if c.owner_id])
    continental.qualify_next_season(db, region, top_rank, leagues[0].season, leagues[0].season_start)
    cup.ensure_cup(db, region, leagues[0].season, leagues[0].season_start)
    # gelisim (eski yasa gore), sonra yas atlama, koruma bitisi, ihtiyar yapay zeka oyuncularini yenileme
    all_clubs = db.scalars(select(models.Club).where(models.Club.league_id.in_([l.id for l in leagues]))).all()
    development.run_season_development(db, all_clubs, leagues[0].season)
    for c in all_clubs:
        if c.owner_id:
            aged = development.process_age_outs(db, c); development.intake(db, c, leagues[0].season)
            if aged: notify(db, c.id, "youth_released", {"count": aged})
    for c in all_clubs:
        c.relegation_protected = False
        rng = random.Random(c.id * 131 + leagues[0].season)
        for p in db.scalars(select(models.Player).where(models.Player.club_id == c.id)).all():
            p.age += 1
            if c.owner_id is None and p.age > 36:
                new = make_player(rng, p.position, c.base_power)
                p.name, p.age, p.abilities, p.personality = new["name"], 17, new["abilities"], new["personality"]
                p.potential, p.traits, p.condition, p.injured_matches = new["potential"], new["traits"], 100.0, 0
    # sozlesme bitisi ve mali kriz
    freed = market.expire_contracts(db, all_clubs, leagues[0].season)
    for c in all_clubs:
        if c.owner_id and c.balance < 0 and economy.season_end_crisis(db, c):
            notify(db, c.id, "forced_sale", {})
    for cid, ids in freed.items():
        notify(db, cid, "contracts_expired", {"count": len(ids)})
    for cid in {c.id for c in all_clubs if c.owner_id}:
        res = report.get(cid, "stayed")
        extra = info.get(cid, {})
        if res == "stayed" and extra.get("level", 1) > 1 and extra.get("pos") in config.PLAYOFF_PLACES:
            extra["playoff_lost"] = True
        notify(db, cid, "season_end", {"result": res, **extra})
    db.commit()
