"""Kasa defteri: her bakiye degisimi (yalniz insan kuluplerinde) kategorili bir satir olarak yazilir.
Kategori, cagiran fonksiyonda @cat('...') ile ya da `with tag('...')` ile verilir; verilmezse 'other'."""
import functools
from contextlib import contextmanager
from contextvars import ContextVar
from sqlalchemy import event, select
from sqlalchemy.orm import object_session
from sqlalchemy.orm.attributes import NO_VALUE
from . import models, config, clock

_CAT: ContextVar[str] = ContextVar("fin_cat", default="other")

# kategori -> (Turkce ad, grup)  grup: income | expense | mixed
CATS = {"gate": ("Bilet (maç günü)", "income"), "tv": ("TV geliri", "income"), "sponsor": ("Sponsor", "income"), "prize": ("Ödül ve prim", "income"), "reward": ("Günlük ödül ve başarım", "income"),
        "wages": ("Maaşlar", "expense"), "tax": ("Maaş vergisi", "expense"), "upkeep": ("Tesis bakımı", "expense"), "staff": ("Tesis ve personel", "expense"),
        "academy": ("Akademi gideri", "expense"), "facility": ("Yatırım (tesis, personel)", "expense"), "transfer": ("Transfer", "mixed"),
        "loan": ("Kredi", "mixed"), "scout": ("Scout", "expense"), "event": ("Olaylar", "mixed"), "continental": ("Kıtasal", "income"), "start": ("Başlangıç kasası", "income"), "other": ("Diğer", "mixed")}
LEAGUE_CATS = ("gate", "tv", "sponsor", "wages", "tax", "upkeep", "staff", "academy")


@contextmanager
def tag(cat: str):
    t = _CAT.set(cat)
    try: yield
    finally: _CAT.reset(t)


def cat(name: str):
    def deco(fn):
        @functools.wraps(fn)
        def w(*a, **k):
            with tag(name): return fn(*a, **k)
        return w
    return deco


@event.listens_for(models.Club.balance, "set", active_history=True)
def _on_balance(club, value, old, initiator):
    if club.owner_id is None or old is None or old is NO_VALUE or value is None: return
    d = float(value) - float(old)
    if abs(d) < 1e-9: return
    s = object_session(club)
    if s is None: return
    with s.no_autoflush:
        lg = s.get(models.League, club.league_id) if club.league_id else None
        s.add(models.FinanceEntry(club_id=club.id, season=lg.season if lg else 1, category=_CAT.get(), amount=round(d, 3), balance_after=round(float(value), 2), created_at=clock.now()))


def report(db, club, season: int, played: int) -> dict:
    rows = db.scalars(select(models.FinanceEntry).where(models.FinanceEntry.club_id == club.id, models.FinanceEntry.season == season).order_by(models.FinanceEntry.id)).all()
    by = {}
    for r in rows:
        b = by.setdefault(r.category, {"in": 0.0, "out": 0.0}); b["in" if r.amount > 0 else "out"] += abs(r.amount)
    cats = [{"k": k, "name": CATS.get(k, (k, "mixed"))[0], "in": round(v["in"], 1), "out": round(v["out"], 1)} for k, v in by.items()]
    inc = round(sum(v["in"] for v in by.values()), 1); exp = round(sum(v["out"] for v in by.values()), 1)
    # grafik: bakiye egrisi (gercek satirlar; en fazla 60 nokta)
    pts = [{"t": r.created_at.isoformat(), "b": r.balance_after} for r in rows]
    if len(pts) > 60: pts = pts[::max(1, len(pts) // 60)] + [pts[-1]]
    # tahmin: lig kalemlerinin mac basi ortalama neti x kalan lig maci (transfer/olay/kredi dahil degil)
    total_m = 2 * (config.LEAGUE_SIZE - 1); left = max(0, total_m - played)
    lnet = sum(r.amount for r in rows if r.category in LEAGUE_CATS)
    forecast = None
    if played >= 1: forecast = {"per_match": round(lnet / played, 1), "left": left, "end_balance": round(club.balance + lnet / played * left, 1), "played": played}
    recent = [{"t": r.created_at.isoformat(), "k": r.category, "name": CATS.get(r.category, (r.category,))[0], "a": r.amount} for r in rows[-40:]][::-1]
    return {"season": season, "income": inc, "expense": exp, "net": round(inc - exp, 1), "cats": cats, "series": pts, "forecast": forecast, "recent": recent}
