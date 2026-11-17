"""Lig piramidi, fikstur ve kulup alma (belge bolum 6, 14)."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from . import config, models, economy, clubnames
from .generator import make_squad


def round_robin(n: int) -> list[list[tuple[int, int]]]:
    """Cift devre fikstur (daire yontemi). 18 takim -> 34 hafta, haftada 9 mac."""
    t = list(range(n)); rounds = []
    for r in range(n - 1):
        pr = [(t[i], t[n - 1 - i]) if (i + r) % 2 == 0 else (t[n - 1 - i], t[i]) for i in range(n // 2)]
        rounds.append(pr)
        t = [t[0]] + [t[-1]] + t[1:-1]
    return rounds + [[(b, a) for a, b in pr] for pr in rounds]


def kickoff_times(start: datetime, count: int, tz: str) -> list[datetime]:
    """Sali/Cuma/Pazar 19:00 yerel saat; UTC olarak dondurur. start: ilk gunun tarihi (yerel)."""
    zone = ZoneInfo(tz); out = []
    d = start.date()
    while len(out) < count:
        if d.weekday() in config.MATCH_DAYS:
            local = datetime(d.year, d.month, d.day, config.KICKOFF_HOUR_LOCAL, tzinfo=zone)
            out.append(local.astimezone(timezone.utc).replace(tzinfo=None))
        d += timedelta(days=1)
    return out


def create_fixtures(db: Session, league: models.League, club_ids: list[int], tz: str):
    """Bir sezonluk cift devre fikstur + kickoff saatleri (Sali/Cuma/Pazar 19:00 yerel)."""
    fixtures = round_robin(len(club_ids))
    times = kickoff_times(league.season_start, len(fixtures), tz)
    for rnd, pairs in enumerate(fixtures, start=1):
        for h, a in pairs:
            db.add(models.Match(league_id=league.id, season=league.season, round=rnd, kind="league",
                                home_id=club_ids[h], away_id=club_ids[a], kickoff_utc=times[rnd - 1],
                                seed=league.id * 100000 + league.season * 1000 + rnd * 20 + h))


def area_name(code: str, level: int, number: int) -> str:
    """Kademe/bolge adi; tam piramitte (1,2,4,8) cografi isim, kisaltilmis piramitlerde (testler) genel isim."""
    spec = config.REGIONS[code]; generic = f"{spec['name']} Lig {level}.{number}"
    if list(config.PYRAMID_LEVELS) != [1, 2, 4, 8]: return generic
    names = config.AREAS.get(code, {}).get(level)
    if not names or number > len(names): return generic
    return f"{level}. Lig · {names[number - 1]}" if level > 1 else names[0]


def area_list(code: str) -> list[str]:
    """Baslangicta secilebilecek 4. kademe bolgeleri."""
    if list(config.PYRAMID_LEVELS) != [1, 2, 4, 8]: return []
    return list(config.AREAS.get(code, {}).get(4, []))


def seed_region(db: Session, code: str, season_start: datetime) -> models.Region:
    spec = config.REGIONS[code]
    region = db.scalar(select(models.Region).where(models.Region.code == code))
    if region:
        return region
    region = models.Region(code=code, name=spec["name"], language=spec["language"], timezone=spec["tz"])
    db.add(region); db.flush()
    nclub = 0
    for level, n_leagues in enumerate(config.PYRAMID_LEVELS, start=1):
        for number in range(1, n_leagues + 1):
            league = models.League(region_id=region.id, level=level, number=number, season=1,
                                   name=area_name(code, level, number), season_start=season_start)
            db.add(league); db.flush()
            power = 66.0 - 3.0 * (level - 1)     # ust ligler daha guclu
            clubs = []
            for i in range(config.LEAGUE_SIZE):
                cn = clubnames.club_name(code, nclub); nclub += 1
                c = models.Club(league_id=league.id, name=cn or f"{league.name} Takim {i+1}", base_power=power)
                db.add(c); db.flush(); clubs.append(c)
                seed = region.id * 100000 + league.id * 100 + i
                for p in make_squad(seed, config.SQUAD, power):
                    db.add(models.Player(club_id=c.id, **p))
                db.flush(); economy.init_club_finances(db, c, level)
                db.add(models.Standing(league_id=league.id, season=1, club_id=c.id))
            create_fixtures(db, league, [c.id for c in clubs], spec["tz"])
    db.commit()
    return region


def claim_club(db: Session, user: models.User, region_code: str, club_name: str, area: int | None = None) -> models.Club:
    """Kullaniciya alt ligden bir yapay zeka kulubu verir; kurucu kadro baglari 45'ten baslar."""
    region = db.scalar(select(models.Region).where(models.Region.code == region_code))
    if not region:
        raise ValueError("region_not_found")
    bottom = max(config.PYRAMID_LEVELS and range(1, len(config.PYRAMID_LEVELS) + 1))
    # en az insan sahibi olan alt lig, sonra kucuk numara
    humans = (select(models.Club.league_id, func.count(models.Club.owner_id).label("h"))
              .where(models.Club.owner_id.is_not(None)).group_by(models.Club.league_id).subquery())
    row = db.execute(
        select(models.League.id, func.coalesce(humans.c.h, 0).label("h"))
        .outerjoin(humans, humans.c.league_id == models.League.id)
        .where(models.League.region_id == region.id, models.League.level == bottom)
        .order_by("h", models.League.number)
    ).first()
    league_id = row[0]
    if area:      # secilen bolgenin grubu (1..n); dolu degilse varsayilan secim kalir
        pick = db.scalar(select(models.League.id).where(models.League.region_id == region.id, models.League.level == bottom, models.League.number == area))
        if pick and db.scalar(select(models.Club.id).where(models.Club.league_id == pick, models.Club.owner_id.is_(None))): league_id = pick
    club = db.scalar(select(models.Club).where(models.Club.league_id == league_id,
                                                models.Club.owner_id.is_(None)).order_by(models.Club.id))
    if club is None:
        raise ValueError("no_free_club")
    club.owner_id = user.id; club.name = club_name
    club.founded_new = True; club.relegation_protected = True
    db.flush()
    players = db.scalars(select(models.Player).where(models.Player.club_id == club.id)).all()
    ids = sorted(p.id for p in players)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            db.add(models.PairBond(club_id=club.id, player_a=a, player_b=b, value=config.BOND_START_FOUNDING))
    from . import development
    development.intake(db, club, 0, config.DEV["initial_youth"])
    db.commit()
    return club
