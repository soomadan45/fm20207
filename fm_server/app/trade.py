"""Insan kulupler arasi takas: oyuncu (+ nakit) karsiligi oyuncu. Yalniz cevrim ici, ayni lig, transfer penceresi acikken.
Kabulde iki takas da tek islemde yapilir; sozlesme kosullari (maas, kalan sure, rol) oyuncuyla birlikte gecer."""
from datetime import timedelta
from sqlalchemy import select, func
from . import models, market, config, clock
from . import finance

MAX_OUT = 3
EXPIRE_DAYS = 3
M = config.MARKET


class TradeError(Exception):
    def __init__(self, code): super().__init__(code); self.code = code


def _loaned(db, pid):
    return db.scalar(select(models.PlayerLoan.id).where(models.PlayerLoan.player_id == pid, models.PlayerLoan.status == "active")) is not None


def _squad_ok(db, club, out_p, in_p):
    sq = [x for x in market.squad(db, club.id) if not out_p or x.id != out_p.id]
    if in_p: sq.append(in_p)
    if len(sq) < M["squad_min"]: raise TradeError("squad_too_small")
    if len(sq) > M["squad_max"]: raise TradeError("squad_full")
    if sum(1 for x in sq if x.position == "GK") < M["gk_min"]: raise TradeError("need_two_goalkeepers")


def _validate(db, a, b, give_id, want_id, cash):
    """a: teklif veren, b: alan kulup."""
    if a.id == b.id or b.owner_id is None or a.owner_id is None or a.league_id != b.league_id: raise TradeError("no_peer")
    if not market.window_open(db, a): raise TradeError("window_closed")
    if cash < 0 or cash > a.balance: raise TradeError("insufficient_funds")
    want = db.get(models.Player, want_id)
    if not want or want.club_id != b.id: raise TradeError("not_their_player")
    give = db.get(models.Player, give_id) if give_id else None
    if give_id and (not give or give.club_id != a.id): raise TradeError("not_your_player")
    if _loaned(db, want_id) or (give_id and _loaned(db, give_id)): raise TradeError("loaned_player")
    _squad_ok(db, a, give, want); _squad_ok(db, b, want, give)
    from . import economy
    v = lambda p: economy.market_value(p.position, p.abilities, p.age, p.potential)
    if cash > config.TRADE_MAX_CASH_MULT * max(v(want), v(give) if give else 0): raise TradeError("cash_too_high")     # hesap carpitma/deger aktarimi korumasi
    return give, want


def _expire(db, now):
    for t in db.scalars(select(models.TradeOffer).where(models.TradeOffer.status == "pending", models.TradeOffer.created_at < now - timedelta(days=EXPIRE_DAYS))).all():
        t.status = "expired"


def offer(db, a, b, give_id, want_id, cash, season):
    now = clock.now(); _expire(db, now)
    _validate(db, a, b, give_id, want_id, cash)
    n = db.scalar(select(func.count()).select_from(models.TradeOffer).where(models.TradeOffer.from_club == a.id, models.TradeOffer.status == "pending")) or 0
    if n >= MAX_OUT: raise TradeError("offer_limit")
    if db.scalar(select(models.TradeOffer.id).where(models.TradeOffer.from_club == a.id, models.TradeOffer.want_id == want_id, models.TradeOffer.status == "pending")): raise TradeError("already_offered")
    t = models.TradeOffer(from_club=a.id, to_club=b.id, give_id=give_id or None, want_id=want_id, cash=round(cash, 1), season=season, created_at=now)
    db.add(t); db.flush()
    from .scheduler import notify
    notify(db, b.id, "trade_offer", {"club": a.name, "offer_id": t.id})
    return t


def _mine(db, club, tid, side):
    t = db.get(models.TradeOffer, tid)
    if not t or getattr(t, side) != club.id: raise TradeError("no_offer")
    _expire(db, clock.now())
    if t.status != "pending": raise TradeError("offer_closed")
    return t


@finance.cat("transfer")
def respond(db, b, tid, accept: bool, season):
    t = _mine(db, b, tid, "to_club"); a = db.get(models.Club, t.from_club)
    from .scheduler import notify
    if not accept:
        t.status = "declined"; notify(db, a.id, "trade_result", {"club": b.name, "ok": False}); return t
    give, want = _validate(db, a, b, t.give_id, t.want_id, t.cash)
    moves = [(want, a), (give, b)] if give else [(want, a)]
    terms = [(p, p.wage, max(1, p.contract_until - season + 1), p.role) for p, _ in moves]
    for p, _ in moves: market.remove_from_club(db, p)
    for (p, dest), (_, wage, years, role) in zip(moves, terms): market.add_to_club(db, p, dest, season, wage, years, role)
    a.balance -= t.cash; b.balance += t.cash
    for cid, pid in ((b.id, want.id), (a.id, give.id if give else None)):
        meta = db.get(models.ClubMeta, cid)
        if meta and pid and meta.captain_id == pid: meta.captain_id = None
    t.status = "accepted"
    market.record(db, a, "trade_in", want, t.cash, b.name, season, want.wage); market.record(db, b, "trade_out", want, t.cash, a.name, season)
    if give: market.record(db, b, "trade_in", give, 0, a.name, season, give.wage); market.record(db, a, "trade_out", give, 0, b.name, season)
    for o in db.scalars(select(models.TradeOffer).where(models.TradeOffer.status == "pending", models.TradeOffer.id != t.id,
                        (models.TradeOffer.want_id.in_([want.id] + ([give.id] if give else []))) | (models.TradeOffer.give_id.in_([want.id] + ([give.id] if give else []))))).all():
        o.status = "cancelled"
    notify(db, a.id, "trade_result", {"club": b.name, "ok": True})
    return t


def cancel(db, a, tid):
    t = _mine(db, a, tid, "from_club"); t.status = "cancelled"; return t


def view(db, club):
    _expire(db, clock.now())
    rows = db.scalars(select(models.TradeOffer).where((models.TradeOffer.from_club == club.id) | (models.TradeOffer.to_club == club.id)).order_by(models.TradeOffer.id.desc()).limit(30)).all()
    out = []
    for t in rows:
        o = db.get(models.Club, t.to_club if t.from_club == club.id else t.from_club)
        want, give = db.get(models.Player, t.want_id), (db.get(models.Player, t.give_id) if t.give_id else None)
        pv = lambda p: {"id": p.id, "name": p.name, "position": p.position, "age": p.age} if p else None
        out.append({"id": t.id, "incoming": t.to_club == club.id, "club": o.name if o else "?", "club_id": o.id if o else None, "give": pv(give), "want": pv(want), "cash": t.cash, "status": t.status})
    return out
