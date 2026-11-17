"""Kulup operasyonlari: yonetim kurulu hedefi, kredi, kiralik oyuncu, serbest oyuncu pazarligi, scout raporu, oynama vaadi.
Yalniz INSAN kuluplerinde isler. Cevrim ici ve cevrimdisi modda ayni kod calisir."""
import random
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from . import models, economy, market, coach, config, club_life
from . import finance

LOAN_RATE = 0.08            # tek seferlik faiz
LOAN_MATCHES = 20           # taksit sayisi (lig maci)
LOAN_FEE = 0.15             # kiralama bedeli = deger * oran
LOAN_WAGE = 0.70            # kiralikta maas carpani
LOAN_MAX_IN = 2
SCOUT_COST = 60.0
SCOUT_SEASON_MAX = 12
PROMISE_MAX = 3
PROMISE_LEFT = 8
PROMISE_TARGET = 6
clamp = club_life.clamp


class OpsError(Exception):
    def __init__(self, code): super().__init__(code); self.code = code


def _notify(db, club_id, kind, payload):
    from .scheduler import notify
    notify(db, club_id, kind, payload)


def _trust(db, club) -> models.Coach:
    return coach.get_coach(db, club.owner_id)


def _level(db, club) -> int:
    return db.get(models.League, club.league_id).level


# ---------------- yonetim kurulu hedefi ----------------
def strength_rank(db: Session, club: models.Club) -> tuple[int, int]:
    """Ligdeki kulupler arasinda en iyi 11 oyuncunun ortalama gucune gore siralama (1 = en guclu)."""
    ids = db.scalars(select(models.Club.id).where(models.Club.league_id == club.league_id)).all()
    sc = {}
    for cid in ids:
        v = sorted((economy.ovr(p.position, p.abilities) for p in db.scalars(select(models.Player).where(models.Player.club_id == cid)).all()), reverse=True)[:11]
        sc[cid] = sum(v) / max(1, len(v))
    order = sorted(ids, key=lambda i: (-sc[i], i))
    return order.index(club.id) + 1, len(ids)


def board_goal(db: Session, club: models.Club) -> models.BoardGoal:
    season = db.get(models.League, club.league_id).season
    g = db.scalar(select(models.BoardGoal).where(models.BoardGoal.club_id == club.id, models.BoardGoal.season == season))
    if g: return g
    rank, n = strength_rank(db, club)
    target = max(1, min(n - 3, rank))            # beklenen yer; zayif kulupte dusmemek yeterli
    reward = round(300.0 * economy.level_factor(_level(db, club)) * (1.0 + (n - target) / n), 1)
    g = models.BoardGoal(club_id=club.id, season=season, target_rank=target, reward=reward); db.add(g); db.flush()
    return g


@finance.cat("prize")
def settle_goal(db: Session, club: models.Club, pos: int):
    """Sezon sonu: hedef karsilandiysa odul + guven artisi, degilse guven kaybi ve taraftar tepkisi."""
    if club.owner_id is None: return None
    g = board_goal(db, club)
    if g.status != "active": return g.status
    c = _trust(db, club); m = club_life.meta(db, club)
    if pos <= g.target_rank:
        g.status = "done"; club.balance += g.reward; c.board_trust = min(100, c.board_trust + 8)
        _notify(db, club.id, "board_goal", {"ok": True, "target": g.target_rank, "pos": pos, "reward": g.reward})
    else:
        g.status = "failed"; c.board_trust = max(0, c.board_trust - 8); m.fan_sat = clamp(m.fan_sat - 4)
        _notify(db, club.id, "board_goal", {"ok": False, "target": g.target_rank, "pos": pos, "reward": 0})
    return g.status


# ---------------- kredi ----------------
def loans(db, club) -> list:
    return db.scalars(select(models.ClubLoan).where(models.ClubLoan.club_id == club.id, models.ClubLoan.status == "active")).all()


def debt(db, club) -> float:
    return round(sum(l.remaining for l in loans(db, club)), 1)


def loan_limit(db, club) -> float:
    base = 2000.0 * economy.level_factor(_level(db, club))
    return round(base * (0.5 + _trust(db, club).board_trust / 100), 0)


@finance.cat("loan")
def take_loan(db, club, amount: float):
    c = _trust(db, club)
    if c.board_trust < 25: raise OpsError("board_refuses")
    if not (50 <= amount): raise OpsError("bad_amount")
    room = loan_limit(db, club) - sum(l.principal for l in loans(db, club))
    if amount > room + 1e-6: raise OpsError("over_limit")
    total = round(amount * (1 + LOAN_RATE), 1)
    db.add(models.ClubLoan(club_id=club.id, principal=amount, remaining=total, per_match=round(total / LOAN_MATCHES, 2)))
    club.balance += amount; db.flush()
    return total


@finance.cat("loan")
def repay_loan(db, club, amount: float):
    if amount <= 0 or amount > club.balance: raise OpsError("insufficient_funds")
    left = amount
    for l in sorted(loans(db, club), key=lambda x: x.id):
        pay = min(left, l.remaining); l.remaining = round(l.remaining - pay, 2); left -= pay
        if l.remaining <= 0.01: l.status = "paid"
        if left <= 0: break
    club.balance -= (amount - left)
    return round(amount - left, 1)


@finance.cat("loan")
def loan_tick(db, club):
    """Her lig macinda taksit dusulur (kasa yetmese bile; mali krize yol acabilir)."""
    for l in loans(db, club):
        pay = min(l.per_match, l.remaining); club.balance -= pay; l.remaining = round(l.remaining - pay, 2)
        if l.remaining <= 0.01: l.status = "paid"


# ---------------- scout ----------------
@finance.cat("scout")
def scout(db, club, pid: int, season: int) -> dict:
    p = db.get(models.Player, pid)
    if not p: raise OpsError("no_player")
    r = db.scalar(select(models.ScoutReport).where(models.ScoutReport.club_id == club.id, models.ScoutReport.player_id == pid))
    fresh = False
    if not r:
        n = db.scalar(select(func.count()).select_from(models.ScoutReport).where(models.ScoutReport.club_id == club.id, models.ScoutReport.season == season))
        if n >= SCOUT_SEASON_MAX: raise OpsError("scout_limit")
        if club.balance < SCOUT_COST: raise OpsError("insufficient_funds")
        q = {s.role: s.quality for s in db.scalars(select(models.Staff).where(models.Staff.club_id == club.id)).all()}.get("scout", 0)
        w = max(1, 6 - q // 4)                                  # kalite 0 -> +-6 ... kalite 20 -> +-1
        off = random.Random(pid * 13 + club.id).randint(-w // 2, w // 2)
        lo, hi = max(1, p.potential + off - w), min(20, p.potential + off + w)
        if p.potential < lo: lo = p.potential
        if p.potential > hi: hi = p.potential
        club.balance -= SCOUT_COST
        r = models.ScoutReport(club_id=club.id, player_id=pid, season=season, pot_lo=lo, pot_hi=hi); db.add(r); db.flush(); fresh = True
    ps = p.personality or {}
    return {"player_id": pid, "name": p.name, "age": p.age, "position": p.position, "ovr": round(economy.ovr(p.position, p.abilities), 1), "pot_lo": r.pot_lo, "pot_hi": r.pot_hi,
            "traits": p.traits or [], "leadership": ps.get("leadership"), "loyalty": ps.get("loyalty"), "value": round(economy.market_value(p.position, p.abilities, p.age, p.potential), 1),
            "fresh": fresh, "cost": SCOUT_COST if fresh else 0.0}


def scouted(db, club) -> dict:
    return {r.player_id: (r.pot_lo, r.pot_hi) for r in db.scalars(select(models.ScoutReport).where(models.ScoutReport.club_id == club.id)).all()}


# ---------------- kiralik ----------------
def _top11(db, cid) -> set:
    ps = sorted(db.scalars(select(models.Player).where(models.Player.club_id == cid)).all(), key=lambda p: -economy.ovr(p.position, p.abilities))[:11]
    return {p.id for p in ps}


def market_club_name(db, cid):
    c = db.get(models.Club, cid); return c.name if c else '?'


def loan_candidates(db, club, limit=30) -> list:
    out = []
    for cid in db.scalars(select(models.Club.id).where(models.Club.league_id == club.league_id, models.Club.owner_id.is_(None))).all():
        if len(market.squad(db, cid)) <= config.MARKET["squad_min"]: continue
        top = _top11(db, cid)
        for p in market.squad(db, cid):
            if p.id in top: continue
            v = economy.market_value(p.position, p.abilities, p.age, p.potential)
            out.append({"id": p.id, "name": p.name, "age": p.age, "position": p.position, "abilities": p.abilities, "ovr": round(economy.ovr(p.position, p.abilities), 1), "value": round(v, 1), "club": market_club_name(db, cid),
                        "fee": round(v * LOAN_FEE, 1), "wage": round(p.wage * LOAN_WAGE, 1)})
    out.sort(key=lambda x: -x["ovr"])
    return out[:limit]


def active_loans_in(db, club) -> list:
    return db.scalars(select(models.PlayerLoan).where(models.PlayerLoan.to_club_id == club.id, models.PlayerLoan.status == "active")).all()


@finance.cat("transfer")
def take_player_loan(db, club, pid: int, season: int):
    p = db.get(models.Player, pid)
    if not p or p.club_id is None: raise OpsError("not_loanable")
    owner = db.get(models.Club, p.club_id)
    if owner.owner_id is not None or owner.league_id != club.league_id: raise OpsError("not_loanable")
    if not market.window_open(db, club): raise OpsError("window_closed")
    if club.balance < 0: raise OpsError("financial_crisis")
    if len(active_loans_in(db, club)) >= LOAN_MAX_IN: raise OpsError("loan_limit")
    if len(market.squad(db, club.id)) >= config.MARKET["squad_max"]: raise OpsError("squad_full")
    if len(market.squad(db, owner.id)) <= config.MARKET["squad_min"] or pid in _top11(db, owner.id): raise OpsError("not_loanable")
    fee = round(economy.market_value(p.position, p.abilities, p.age, p.potential) * LOAN_FEE, 1)
    if fee > club.balance: raise OpsError("insufficient_funds")
    rec = models.PlayerLoan(player_id=pid, owner_club_id=owner.id, to_club_id=club.id, season=season, fee=fee, orig_wage=p.wage, orig_until=p.contract_until, orig_role=p.role)
    market.remove_from_club(db, p)
    market.add_to_club(db, p, club, season, round(rec.orig_wage * LOAN_WAGE, 1), 1, "core")
    club.balance -= fee; db.add(rec); db.flush()
    market.record(db, club, "loan", p, fee, owner.name, season, p.wage)
    return fee


def return_loans(db, season: int):
    """Sezon gecisinde kiralik oyuncular sahibine doner (eski maas/sozlesme geri yuklenir)."""
    for rec in db.scalars(select(models.PlayerLoan).where(models.PlayerLoan.status == "active")).all():
        p = db.get(models.Player, rec.player_id); rec.status = "returned"
        if not p or p.club_id != rec.to_club_id: continue
        for pr in db.scalars(select(models.PlayerPromise).where(models.PlayerPromise.player_id == p.id, models.PlayerPromise.status == "active")).all(): pr.status = "broken"
        market.remove_from_club(db, p); p.club_id = rec.owner_club_id; p.wage = rec.orig_wage; p.contract_until = rec.orig_until; p.role = rec.orig_role
        _notify(db, rec.to_club_id, "loan_return", {"name": p.name})


# ---------------- pazarlik ----------------
def reservation(p: models.Player, role: str, promise: bool) -> float:
    """Oyuncunun kabul edecegi en dusuk maas: uyumluluk yuksekse indirim yapar; oynama sozu %8 indirim saglar."""
    agree = (p.personality or {}).get("agreeableness", 10)
    f = 0.80 + 0.02 * (20 - agree)
    if promise and role == "core": f -= 0.08
    return round(economy.wage_for(p, role) * f, 1)


NEGO_ROUNDS = 3
NEGO_INSULTS = 2


def _nego(db, club, pid: int, season: int) -> models.Negotiation:
    n = db.scalar(select(models.Negotiation).where(models.Negotiation.club_id == club.id, models.Negotiation.player_id == pid, models.Negotiation.season == season))
    if not n:
        n = models.Negotiation(club_id=club.id, player_id=pid, season=season); db.add(n); db.flush()
    return n


def nego_state(db, club, pid: int, season: int) -> dict:
    n = db.scalar(select(models.Negotiation).where(models.Negotiation.club_id == club.id, models.Negotiation.player_id == pid, models.Negotiation.season == season))
    if not n: return {"rounds": 0, "left": NEGO_ROUNDS, "status": "open", "ask": None}
    return {"rounds": n.rounds, "left": NEGO_ROUNDS - n.rounds, "status": n.status, "ask": n.last_ask}


def negotiate(db, club, pid: int, role: str, years: int, offer: float, promise: bool, season: int) -> dict:
    """Cok turlu pazarlik: en fazla 3 tur. Gizli alt sinirin (reservation) altindaki teklif tur harcar;
    %85'in altindaki teklif hakaret sayilir, 2 hakaret ya da 3. turdaki ret oyuncuyu bu sezon pazarliktan cekilir.
    Kabul edilmeyen turlarda oyuncu kendi istegini (ask) soyler, tur arttikca asagi iner."""
    p = db.get(models.Player, pid)
    if not p or p.club_id is not None: raise OpsError("not_free_agent")
    if role not in ("core", "rotation") or not (1 <= years <= 3): raise OpsError("bad_contract")
    n = _nego(db, club, pid, season)
    if n.status == "walked": raise OpsError("negotiation_closed")
    res = reservation(p, role, promise)
    n.rounds += 1
    if offer >= res:
        if promise and role == "core": _check_promise_room(db, club)
        wage = round(offer, 1)
        _sign(db, club, p, role, years, wage, season)
        if promise and role == "core": add_promise(db, club, p)
        n.status = "signed"; n.last_ask = wage
        return {"status": "accepted", "wage": wage, "rounds": n.rounds, "left": 0}
    insult = offer < res * 0.85
    if insult: n.insults += 1
    ask = round(res * (1 + 0.25 * 0.5 ** n.rounds), 1)
    n.last_ask = ask
    if n.insults >= NEGO_INSULTS or n.rounds >= NEGO_ROUNDS:
        n.status = "walked"
        return {"status": "walked", "wage": None, "rounds": n.rounds, "left": 0}
    return {"status": "rejected" if insult else "counter", "wage": ask, "rounds": n.rounds, "left": NEGO_ROUNDS - n.rounds}


def _sign(db, club, p, role, years, wage, season):
    if club.balance < 0: raise OpsError("financial_crisis")
    if len(market.squad(db, club.id)) >= config.MARKET["squad_max"]: raise OpsError("squad_full")
    cap = config.MARKET["fa_wage_cap"] * economy.league_median_bill(db, club.league_id)
    if economy.season_wage_bill(db, club.id) + wage > cap: raise OpsError("wage_cap")
    market.add_to_club(db, p, club, season, wage, years, role)


# ---------------- oynama vaadi ----------------
def _check_promise_room(db, club):
    n = db.scalar(select(func.count()).select_from(models.PlayerPromise).where(models.PlayerPromise.club_id == club.id, models.PlayerPromise.status == "active"))
    if n >= PROMISE_MAX: raise OpsError("promise_limit")


def add_promise(db, club, p: models.Player) -> models.PlayerPromise:
    if p.club_id != club.id: raise OpsError("not_your_player")
    if db.scalar(select(models.PlayerPromise).where(models.PlayerPromise.player_id == p.id, models.PlayerPromise.status == "active")): raise OpsError("already_promised")
    _check_promise_room(db, club)
    season = db.get(models.League, club.league_id).season
    pr = models.PlayerPromise(player_id=p.id, club_id=club.id, season=season, target=PROMISE_TARGET, left=PROMISE_LEFT); db.add(pr); db.flush()
    return pr


def give_promise(db, club, pid: int):
    p = db.get(models.Player, pid)
    if not p or p.club_id != club.id: raise OpsError("not_your_player")
    pr = add_promise(db, club, p); p.form = min(5.0, (p.form or 0.0) + 1.0)
    return pr


def promises_after_match(db, club, played: set):
    """Lig macindan sonra: soz verilen oyuncu ilk 11'deyse ilerler; tutuldu ya da bozuldu bildirimi uretilir."""
    for pr in db.scalars(select(models.PlayerPromise).where(models.PlayerPromise.club_id == club.id, models.PlayerPromise.status == "active")).all():
        p = db.get(models.Player, pr.player_id)
        if not p or p.club_id != club.id: pr.status = "broken"; continue
        pr.left -= 1
        if pr.player_id in played: pr.progress += 1
        if pr.progress >= pr.target:
            pr.status = "kept"; p.form = min(5.0, (p.form or 0.0) + 1.0); _notify(db, club.id, "promise", {"ok": True, "name": p.name})
        elif pr.progress + pr.left < pr.target:
            pr.status = "broken"; p.form = max(-5.0, (p.form or 0.0) - 2.0); _notify(db, club.id, "promise", {"ok": False, "name": p.name})
            m = club_life.meta(db, club); m.fan_sat = clamp(m.fan_sat - 1)


def promises(db, club) -> list:
    rows = db.scalars(select(models.PlayerPromise).where(models.PlayerPromise.club_id == club.id).order_by(models.PlayerPromise.id.desc()).limit(12)).all()
    out = []
    for r in rows:
        p = db.get(models.Player, r.player_id)
        out.append({"id": r.id, "player_id": r.player_id, "name": p.name if p else "?", "target": r.target, "progress": r.progress, "left": r.left, "status": r.status})
    return out
