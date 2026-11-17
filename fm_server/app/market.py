"""Transfer pazari ve sozlesmeler (belge bolum 7, 9). Tum islemler sunucuda dogrulanir."""
import random
from datetime import datetime, timedelta
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from . import clock, config, models, economy
from . import finance

M = config.MARKET


class MarketError(Exception):
    def __init__(self, code): super().__init__(code); self.code = code


def window_open(db: Session, club: models.Club) -> bool:
    return db.get(models.League, club.league_id).status == "ready"


def record(db, club, kind, p, fee=0.0, other="", season=1, wage=0.0):
    """Insan kulupleri icin transfer gecmisi satiri (yapay zeka kulupleri kaydedilmez)."""
    if club is None or club.owner_id is None: return
    db.add(models.TransferRecord(club_id=club.id, season=season, kind=kind, player_id=p.id, player_name=p.name, position=p.position, age=p.age, other=other[:64], fee=round(fee, 1), wage=round(wage, 1)))


def squad(db, club_id):
    return db.scalars(select(models.Player).where(models.Player.club_id == club_id)).all()


def _notify(db, club_id, kind, payload):
    from .scheduler import notify
    notify(db, club_id, kind, payload)


def remove_from_club(db: Session, p: models.Player):
    """Oyuncu kulupten cikar: baglar silinir, ilk 11'den dusurulur."""
    cid = p.club_id
    if cid is None: return
    for b in db.scalars(select(models.PairBond).where((models.PairBond.player_a == p.id) | (models.PairBond.player_b == p.id))).all():
        db.delete(b)
    lu = db.get(models.Lineup, cid)
    if lu and p.id in lu.starters:
        lu.starters = [x for x in lu.starters if x != p.id]       # eksik 11 -> kilitte auto_lineup devreye girer
        lu.roles = {k: v for k, v in (lu.roles or {}).items() if k != str(p.id)}
    p.club_id = None; p.listed = False


def add_to_club(db: Session, p: models.Player, club: models.Club, season: int, wage: float, years: int, role: str, bond_start: float | None = None):
    """Yeni oyuncu: baglar BOND_START_NEW'den (20) baslar (insan kulupte)."""
    mates = squad(db, club.id)
    p.club_id = club.id; p.wage = wage; p.contract_until = season + years - 1; p.role = role
    p.joined_season = season; p.listed = False; p.condition = max(p.condition, 90.0)
    db.flush()
    if club.owner_id is not None:
        for m in mates:
            if m.id == p.id: continue
            a, b = sorted((m.id, p.id))
            db.add(models.PairBond(club_id=club.id, player_a=a, player_b=b, value=config.BOND_START_NEW if bond_start is None else bond_start))


def _check_squad_after_sale(db, club, p):
    sq = [x for x in squad(db, club.id) if x.id != p.id]
    if len(sq) < M["squad_min"]: raise MarketError("squad_too_small")
    if p.position == "GK" and sum(1 for x in sq if x.position == "GK") < M["gk_min"]: raise MarketError("need_two_goalkeepers")


def list_player(db: Session, club: models.Club, pid: int, min_price: float, now: datetime, season: int, closes_at: datetime):
    p = db.get(models.Player, pid)
    if not p or p.club_id != club.id: raise MarketError("not_your_player")
    if not window_open(db, club): raise MarketError("window_closed")
    if db.scalar(select(models.Listing).where(models.Listing.player_id == pid, models.Listing.status == "open")): raise MarketError("already_listed")
    _check_squad_after_sale(db, club, p)
    lg = db.get(models.League, club.league_id)
    L = models.Listing(player_id=pid, seller_club_id=club.id, region_id=lg.region_id, season=season, min_price=max(1.0, min_price), closes_at=closes_at)
    p.listed = True
    db.add(L); db.flush()
    return L


def cancel_listing(db, club, lid):
    L = db.get(models.Listing, lid)
    if not L or L.seller_club_id != club.id or L.status != "open": raise MarketError("listing_not_found")
    if db.scalar(select(func.count()).select_from(models.Bid).where(models.Bid.listing_id == lid)): raise MarketError("has_bids")
    L.status = "cancelled"; db.get(models.Player, L.player_id).listed = False


def place_bid(db: Session, club: models.Club, lid: int, amount: float, role: str = "core", years: int = 2, now: datetime | None = None):
    L = db.get(models.Listing, lid)
    if not L or L.status != "open" or (now and now >= L.closes_at): raise MarketError("listing_not_open")
    if L.seller_club_id == club.id: raise MarketError("own_listing")
    if not window_open(db, club): raise MarketError("window_closed")
    if club.balance < 0: raise MarketError("financial_crisis")
    if role not in ("core", "rotation") or not (config.ECON["contract_years"][0] <= years <= config.ECON["contract_years"][1]): raise MarketError("bad_contract")
    if amount > club.balance: raise MarketError("insufficient_funds")
    pl = db.get(models.Player, L.player_id)
    if not config.OFFLINE and pl and amount > config.BID_MAX_VALUE_MULT * max(1.0, economy.market_value(pl.position, pl.abilities, pl.age, pl.potential)): raise MarketError("bid_too_high")
    if len(squad(db, club.id)) >= M["squad_max"]: raise MarketError("squad_full")
    top = db.scalars(select(models.Bid).where(models.Bid.listing_id == lid).order_by(models.Bid.amount.desc())).first()
    floor = L.min_price if top is None else top.amount * (1 + M["min_raise"])
    if amount < floor: raise MarketError("bid_too_low")
    b = db.scalar(select(models.Bid).where(models.Bid.listing_id == lid, models.Bid.club_id == club.id))
    if b: b.amount, b.role, b.years, b.created_at = amount, role, years, clock.now()
    else: db.add(models.Bid(listing_id=lid, club_id=club.id, amount=amount, role=role, years=years))
    db.flush()
    return {"min_next": round(amount * (1 + M["min_raise"]), 1)}


def sign_free_agent(db: Session, club: models.Club, pid: int, role: str, years: int, season: int):
    p = db.get(models.Player, pid)
    if not p or p.club_id is not None: raise MarketError("not_free_agent")
    if club.balance < 0: raise MarketError("financial_crisis")
    if role not in ("core", "rotation") or not (config.ECON["contract_years"][0] <= years <= config.ECON["contract_years"][1]): raise MarketError("bad_contract")
    if len(squad(db, club.id)) >= M["squad_max"]: raise MarketError("squad_full")
    wage = economy.wage_for(p, role)
    cap = M["fa_wage_cap"] * economy.league_median_bill(db, club.league_id)
    if economy.season_wage_bill(db, club.id) + wage > cap: raise MarketError("wage_cap")
    add_to_club(db, p, club, season, wage, years, role)
    record(db, club, "free", p, 0, "Serbest", season, wage)
    return wage


def renew_contract(db: Session, club: models.Club, pid: int, years: int, role: str, season: int):
    p = db.get(models.Player, pid)
    if not p or p.club_id != club.id: raise MarketError("not_your_player")
    if club.balance < 0: raise MarketError("financial_crisis")
    if role not in ("core", "rotation") or not (config.ECON["contract_years"][0] <= years <= config.ECON["contract_years"][1]): raise MarketError("bad_contract")
    tenure = max(0, season - p.joined_season)
    p.wage = economy.wage_for(p, role, tenure); p.role = role; p.contract_until = max(p.contract_until, season) + years
    return p.wage


@finance.cat("transfer")
def release_player(db: Session, club: models.Club, pid: int, season: int):
    p = db.get(models.Player, pid)
    if not p or p.club_id != club.id: raise MarketError("not_your_player")
    _check_squad_after_sale(db, club, p)
    fee = p.wage * max(0, p.contract_until - season + 1) * M["release_cost"]
    if fee > club.balance: raise MarketError("insufficient_funds")
    club.balance -= fee; remove_from_club(db, p)
    record(db, club, "release", p, fee, "Serbest", season)
    return fee


@finance.cat("transfer")
def close_listing(db: Session, L: models.Listing):
    """Kapanis: en yuksek odenebilir teklif kazanir; yoksa insan satici icin garanti alici (ai_floor)."""
    p = db.get(models.Player, L.player_id)
    seller = db.get(models.Club, L.seller_club_id) if L.seller_club_id else None
    bids = db.scalars(select(models.Bid).where(models.Bid.listing_id == L.id).order_by(models.Bid.amount.desc(), models.Bid.created_at)).all()
    for b in bids:
        buyer = db.get(models.Club, b.club_id)
        if buyer.balance < b.amount or buyer.balance < 0 or len(squad(db, buyer.id)) >= M["squad_max"]:
            _notify(db, buyer.id, "auction_failed", {"listing_id": L.id}); continue
        if seller is not None and p.club_id == seller.id:
            try: _check_squad_after_sale(db, seller, p)
            except MarketError: break
        buyer.balance -= b.amount
        if seller is not None: seller.balance += b.amount
        remove_from_club(db, p)
        add_to_club(db, p, buyer, L.season, economy.wage_for(p, b.role), b.years, b.role)
        record(db, buyer, "buy", p, b.amount, seller.name if seller else "Serbest", L.season, p.wage)
        record(db, seller, "sell", p, b.amount, buyer.name, L.season)
        L.status, L.final_price, L.buyer_club_id = "sold", b.amount, buyer.id
        _notify(db, buyer.id, "auction_won", {"listing_id": L.id, "player_id": p.id, "price": round(b.amount, 1)})
        if seller is not None: _notify(db, seller.id, "player_sold", {"player_id": p.id, "price": round(b.amount, 1)})
        for o in bids:
            if o.club_id != buyer.id: _notify(db, o.club_id, "auction_lost", {"listing_id": L.id})
        return L
    if seller is not None and seller.owner_id is not None and p.club_id == seller.id:
        price = round(economy.market_value(p.position, p.abilities, p.age, p.potential) * M["ai_floor"], 1)
        try: _check_squad_after_sale(db, seller, p)
        except MarketError:
            L.status = "unsold"; p.listed = False; return L
        seller.balance += price; remove_from_club(db, p)
        record(db, seller, "sell", p, price, "Serbest havuz", L.season)
        L.status, L.final_price = "sold_ai", price
        _notify(db, seller.id, "player_sold", {"player_id": p.id, "price": price})
        # oyuncu serbest havuza duser (club_id=None) ve sezon ici serbest oyuncu olarak imzalanabilir
        return L
    L.status = "unsold"; p.listed = False
    return L


def close_due_listings(db: Session, now: datetime) -> int:
    rows = db.scalars(select(models.Listing).where(models.Listing.status == "open", models.Listing.closes_at <= now)).all()
    for L in rows: close_listing(db, L)
    return len(rows)


def open_window(db: Session, region: models.Region, season: int, closes_at: datetime) -> int:
    """Ara hafta basinda yapay zeka kulupleri oyuncu ilanlar (arz)."""
    if region.window_season == season: return 0
    region.window_season = season
    n = 0
    lids = [l.id for l in db.scalars(select(models.League).where(models.League.region_id == region.id)).all()]
    for c in db.scalars(select(models.Club).where(models.Club.league_id.in_(lids), models.Club.owner_id.is_(None))).all():
        rng = random.Random(c.id * 17 + season)
        sq = squad(db, c.id)
        for p in rng.sample(sq, k=min(M["ai_list_per_club"], len(sq))):
            if p.position == "GK": continue
            v = economy.market_value(p.position, p.abilities, p.age, p.potential)
            db.add(models.Listing(player_id=p.id, seller_club_id=c.id, region_id=region.id, season=season,
                                  min_price=round(v * M["ai_list_price"], 1), closes_at=closes_at)); p.listed = True; n += 1
    return n


def expire_contracts(db: Session, region_clubs: list[models.Club], new_season: int) -> dict:
    """Yeni sezon basinda: bitmis sozlesmeler. Yapay zeka kulupleri sessizce yeniler; insan kulubunun oyuncusu serbest kalir."""
    freed = {}
    for c in region_clubs:
        for p in squad(db, c.id):
            if p.contract_until >= new_season: continue
            if c.owner_id is None:
                p.contract_until = new_season + 1; p.wage = economy.wage_for(p, "core", max(0, new_season - p.joined_season))
            else:
                freed.setdefault(c.id, []).append(p.id); remove_from_club(db, p)
    return freed


def promote_youth(db: Session, club: models.Club, yid: int, season: int):
    """17-19 yasindaki genci ilk kadroya alir: 3 sezon sozlesme, akademi yerlisi (+%4, baglar 30'dan)."""
    from . import development
    y = db.get(models.Youth, yid)
    if not y or y.club_id != club.id: raise MarketError("not_your_youth")
    lo, hi = config.DEV["youth_promote_ages"]
    if not lo <= y.age <= hi: raise MarketError("age_not_eligible")
    if club.balance < 0: raise MarketError("financial_crisis")
    if len(squad(db, club.id)) >= M["squad_max"]: raise MarketError("squad_full")
    p = models.Player(club_id=None, name=y.name, age=y.age, position=y.position, abilities=y.abilities, personality=y.personality,
                      potential=y.potential, traits=y.traits, origin="academy", joined_season=season)
    db.add(p); db.flush(); db.delete(y)
    add_to_club(db, p, club, season, economy.wage_for(p, "core"), 3, "rotation", bond_start=config.DEV["bond_start_academy"])
    from . import coach
    coach.on_promote(db, club)
    return p
