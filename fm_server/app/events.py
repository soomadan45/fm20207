"""Dinamik olay motoru (tasarim belgesi v0.5 bolum 2-4).
Sunucuda uretilir, sunucuda uygulanir. Istemci yalniz karti gosterir.
Ilke: olaylar kulubun durumuna gore secilir (agirlik), tekrar bekleme suresi vardir, her secenegin bedeli/riski vardir,
olay maci dogrudan degistirmez; yalniz oyuncu morali (Player.form, -5..+5, kosul olarak motora katilir), baglar, kasa,
sozlesme ve taktik asinaligi gibi acik tanimli degerleri etkiler. Sure dolarsa onceden tanimli varsayilan secim uygulanir."""
import random
from datetime import timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import config, models, economy, infra, club_life, history, rewards
from . import finance

EXPIRE_DAYS = 10
MIN_GAP_DAYS = 4
MAX_PENDING = 2


def _form(p, d):
    p.form = max(-5.0, min(5.0, round((p.form or 0.0) + d, 2)))


def _bonds(db, ids, d, only=None):
    ids = set(ids)
    for b in db.scalars(select(models.PairBond).where(models.PairBond.player_a.in_(ids), models.PairBond.player_b.in_(ids))).all():
        if only is None or (b.player_a, b.player_b) in only:
            b.value = max(0.0, min(100.0, b.value + d))


def _val(p):
    return economy.market_value(p.position, p.abilities, p.age, p.potential)


class Ctx:
    def __init__(self, db, club, now, season):
        self.db, self.club, self.now, self.season = db, club, now, season
        self.players = db.scalars(select(models.Player).where(models.Player.club_id == club.id)).all()
        lu = db.get(models.Lineup, club.id)
        self.xi = set(lu.starters) if lu and lu.starters else set()
        self.healthy = [p for p in self.players if p.injured_matches == 0]
        self.injured = [p for p in self.players if p.injured_matches > 0]
        self.youth = db.scalars(select(models.Youth).where(models.Youth.club_id == club.id)).all()
        lg = db.get(models.League, club.league_id)
        st = db.scalars(select(models.Standing).where(models.Standing.league_id == lg.id, models.Standing.season == lg.season)).all() if lg else []
        order = sorted(st, key=lambda s: (-s.points, -(s.goals_for - s.goals_against)))
        self.rank = next((i + 1 for i, s in enumerate(order) if s.club_id == club.id), None)
        self.nteams = len(order) or 1
        self.played = max((s.played for s in st if s.club_id == club.id), default=0)
        self.pid = {p.id: p for p in self.players}
        self.meta = club_life.meta(db, club)


# ---- olay tanimlari: check(ctx, rng) -> (agirlik, params) | None ; resolve(ctx, params, choice, rng) -> (metin, follow|None)
def _star_check(c, rng):
    if not c.xi: return None
    top = sorted(c.healthy, key=_val, reverse=True)[:3]
    out = [p for p in top if p.id not in c.xi]
    if not out: return None
    p = rng.choice(out)
    return 3 + (2 if p.personality.get("selfishness", 10) >= 13 else 0) + (1 if p.personality.get("football_mentality", 10) <= 8 else 0), {"pid": p.id, "name": p.name}


def _star_res(c, pr, ch, rng):
    p = c.pid.get(pr["pid"])
    if not p: return "Oyuncu artık kulüpte değil.", None
    if ch == "guarantee":
        _form(p, 1.5)
        for q in c.players:
            if q.id in c.xi and q.position == p.position and q.id != p.id: _form(q, -0.5)
        return f"{p.name} ilk 11 garantisi aldı ve mutlu. Aynı mevkideki oyuncular bu duruma biraz bozuldu.", None
    if ch == "performance":
        if rng.random() < 0.35 + 0.03 * p.personality.get("football_mentality", 10):
            _form(p, 0.6); return f"{p.name} şartı profesyonelce kabul etti.", None
        _form(p, -1.0); return f"{p.name} şarta sinirlendi; morali düştü.", None
    p.wage = round(p.wage * 1.15, 1); _form(p, 1.0)
    return f"{p.name}'ın maaşı %15 artırıldı; moral yükseldi.", None


def _clique_check(c, rng):
    ids = [p.id for p in c.players if p.id in c.xi]
    if len(ids) < 8: return None
    low = [(b.player_a, b.player_b) for b in c.db.scalars(select(models.PairBond).where(models.PairBond.player_a.in_(ids), models.PairBond.player_b.in_(ids), models.PairBond.value < 28)).all()]
    if len(low) < 4: return None
    return 2 + min(4, len(low) // 4), {"pairs": [list(x) for x in low[:6]]}


def _clique_res(c, pr, ch, rng):
    pairs = {tuple(x) for x in pr["pairs"]}; ids = {i for x in pairs for i in x}
    if ch == "captain":
        cap = club_life.captain(c.db, c.club, c.players)
        if (cap and club_life.captain_score(cap) >= 62) or rng.random() < 0.4:
            _bonds(c.db, ids, 9, pairs); return "Kaptan arabuluculuk yaptı; gruplar arasındaki gerginlik azaldı.", None
        _bonds(c.db, ids, -2, pairs); return "Kaptanın otoritesi yetmedi; gerginlik sürüyor.", None
    if ch == "talk":
        _bonds(c.db, ids, 5, pairs); return "Oyuncularla tek tek görüştün; sorunun kaynağını öğrendin ve bağlar biraz düzeldi.", None
    _bonds(c.db, ids, -5, pairs); return "Konuyu görmezden geldin; gruplaşma derinleşti.", None


def _youth_check(c, rng):
    ys = [y for y in c.youth if y.potential >= 12]
    if not ys: return None
    y = max(ys, key=lambda y: y.potential)
    return 2.5, {"yid": y.id, "name": y.name, "age": y.age}


def _youth_res(c, pr, ch, rng):
    y = c.db.get(models.Youth, pr["yid"])
    if not y: return "Genç artık akademide değil.", None
    if ch == "promote":
        from . import market
        try:
            market.promote_youth(c.db, c.club, y.id, c.season); return f"{pr['name']} A takıma alındı.", None
        except market.MarketError as e:
            y.info = min(100, y.info + 15); return f"{pr['name']} şimdilik A takıma alınamadı ({e}); akademide izlenmeye devam ediyor.", None
    y.info = min(100, y.info + 25); return f"{pr['name']} akademide tutuldu; potansiyeli hakkında daha çok bilgi edindin.", None


def _disc_check(c, rng):
    cand = [p for p in c.healthy if p.personality.get("football_mentality", 10) <= 9]
    if not cand: return None
    p = rng.choice(cand); return 2 + (1 if p.id in c.xi else 0), {"pid": p.id, "name": p.name}


@finance.cat("event")
def _disc_res(c, pr, ch, rng):
    p = c.pid.get(pr["pid"])
    if not p: return "Oyuncu artık kulüpte değil.", None
    if ch == "fine":
        c.club.balance += 60; _form(p, -0.5); return f"{p.name}'a para cezası verildi (+60 kasa); morali biraz düştü.", None
    if ch == "talk":
        if rng.random() < 0.4 + 0.04 * p.personality.get("football_mentality", 10):
            _form(p, 0.5); return f"Bireysel görüşme işe yaradı; {p.name} toparlandı.", None
        _form(p, -0.3); return f"{p.name} görüşmeyi ciddiye almadı.", None
    p.condition = min(100.0, p.condition + 10); _form(p, -1.0)
    return f"{p.name} bir süre kadro dışı bırakıldı; dinlendi ama morali bozuldu.", None


def _sponsor_check(c, rng):
    return 1.5 + (2.5 if c.club.balance < 1500 else 0), {}


@finance.cat("sponsor")
def _sponsor_res(c, pr, ch, rng):
    if ch == "search":
        c.club.balance -= 80
        if rng.random() < 0.6: c.club.balance += 450; return "Yeni sponsor bulundu: +450 (arama gideri 80 düşüldü).", None
        c.club.balance += 150; return "Daha küçük bir sponsor bulundu: +150 (arama gideri 80 düşüldü).", None
    c.club.balance -= 200; return "Sponsor gelir kaybını kabul ettin: -200.", None


def _invest_check(c, rng):
    return 1 + (3 if c.club.balance < 1200 else 0), {}


@finance.cat("event")
def _invest_res(c, pr, ch, rng):
    if ch == "accept":
        c.club.balance += 900; return "Yatırımcıdan 900 aldın. Karşılığında yakında yönetim bir talepte bulunacak.", ("investor_demand", 14, {})
    return "Teklifi reddettin; bağımsızlığını korudun.", None


@finance.cat("event")
def _demand_res(c, pr, ch, rng):
    if ch == "pay":
        c.club.balance -= 400; return "Yatırımcının beklentisini karşıladın: -400.", None
    if rng.random() < 0.5: c.club.balance -= 200; return "Pazarlık tuttu: yalnız -200 ödedin.", None
    c.club.balance -= 600; return "Pazarlık tutmadı: -600 ödedin.", None


def _exp_check(c, rng):
    return 2, {}


@finance.cat("event")
def _exp_res(c, pr, ch, rng):
    if ch == "reserve": c.club.balance -= 250; return "Gider nakit rezervinden karşılandı: -250.", None
    c.club.balance -= 80; return "Ödeme ertelendi (-80 şimdi); gecikme faizi ile birkaç hafta sonra daha büyük bir ödeme gelecek.", ("late_cost", 21, {"amount": 450, "why": "Ertelenen işletme gideri"})


def _stad_check(c, rng):
    return 1 + 0.4 * infra.get(c.db, c.club).stadium, {}


@finance.cat("event")
def _stad_res(c, pr, ch, rng):
    if ch == "repair": c.club.balance -= 300; return "Acil tamir yapıldı: -300.", None
    if rng.random() < 0.6: return "Sorun kendiliğinden büyümedi; şimdilik masraf yok.", None
    return "Erteleme risk getirdi: tribün sorunu büyüdü.", ("late_cost", 14, {"amount": 700, "why": "Büyüyen stadyum arızası"})


@finance.cat("event")
def _late_res(c, pr, ch, rng):
    c.club.balance -= pr["amount"]; return f"{pr['why']} ödendi: -{pr['amount']}.", None


def _wave_check(c, rng):
    return (2 + len(c.injured)) if len(c.injured) >= 3 else None, {"n": len(c.injured)}


@finance.cat("event")
def _wave_res(c, pr, ch, rng):
    if ch == "camp":
        c.club.balance -= 100
        for p in c.players: p.condition = min(100.0, p.condition + 12)
        return "Dinlendirme kampı yapıldı (-100): herkesin kondisyonu +12.", None
    if ch == "rotate":
        for p in c.players:
            if p.id in c.xi: p.condition = min(100.0, p.condition + 5)
        return "Rotasyonla ilk 11 biraz dinlendi: kondisyon +5.", None
    return "Aynen devam ettin; yorgunluk birikmeye devam ediyor.", None


def _nat_check(c, rng):
    cand = [p for p in sorted(c.healthy, key=_val, reverse=True)[:5] if 20 <= p.age <= 31]
    if not cand: return None
    p = rng.choice(cand); return 2, {"pid": p.id, "name": p.name}


@finance.cat("event")
def _nat_res(c, pr, ch, rng):
    p = c.pid.get(pr["pid"])
    if not p: return "Oyuncu artık kulüpte değil.", None
    if ch == "allow":
        _form(p, 1.0); p.condition = max(0.0, p.condition - 8); c.club.balance += 150
        return f"{p.name} milli takıma gitti: moral +1, kondisyon -8, federasyondan +150.", None
    _form(p, -0.8); return f"{p.name} milli takım çağrısına gidemediği için üzgün.", None


def _offer_check(c, rng):
    ys = [p for p in c.players if p.age <= 21 and p.injured_matches == 0]
    if not ys: return None
    p = max(ys, key=_val)
    if _val(p) < 50: return None
    return 2, {"pid": p.id, "name": p.name, "offer": round(_val(p) * 1.25, 1)}


@finance.cat("event")
def _offer_res(c, pr, ch, rng):
    p = c.pid.get(pr["pid"])
    if not p: return "Oyuncu artık kulüpte değil.", None
    if ch == "sell":
        if len(c.players) <= 16: return "Kadro 16 oyuncunun altına düşemeyeceği için teklif reddedildi.", None
        c.club.balance += pr["offer"]
        from . import scheduler
        scheduler._purge_player(c.db, p); return f"{p.name} satıldı: +{pr['offer']}.", None
    if ch == "contract":
        p.wage = round(p.wage * 1.2, 1); p.contract_until = max(p.contract_until, c.season + 2); _form(p, 1.2)
        return f"{p.name} yeni sözleşme imzaladı (maaş +%20, sözleşme uzadı); morali yüksek.", None
    _form(p, 0.8); return f"{p.name} teklifi reddettiğin için sana güveniyor; moral +1.", None


def _camp_check(c, rng):
    return 1.2, {}


@finance.cat("event")
def _camp_res(c, pr, ch, rng):
    if ch == "go":
        c.club.balance -= 200; c.club.familiarity = min(100.0, c.club.familiarity + 8)
        for p in c.players: p.condition = min(100.0, p.condition + 5)
        return "Hazırlık kampı yapıldı (-200): taktik aşinalığı +8, kondisyon +5.", None
    return "Kampa gitmedin; para harcamadın.", None


def _press_check(c, rng):
    if c.rank and c.played >= 3 and c.rank > c.nteams / 2: return 2.5, {}
    return None


def _press_res(c, pr, ch, rng):
    if ch == "praise":
        for p in c.players: _form(p, 0.4)
        return "Takımı yücelttin; moral +0.4.", None
    if ch == "challenge":
        mt = sum(p.personality.get("football_mentality", 10) for p in c.players) / max(1, len(c.players))
        d = 0.6 if mt >= 11 else -0.6
        for p in c.players: _form(p, d)
        return ("Sert açıklama motive etti: moral +0.6." if d > 0 else "Sert açıklama ters tepti: moral -0.6."), None
    return "Basına kısa kesip geçtin; bir şey değişmedi.", None


def _contract_check(c, rng):
    cand = [p for p in c.healthy if p.contract_until <= c.season and _val(p) >= 20]
    if not cand: return None
    p = max(cand, key=_val); return 3, {"pid": p.id, "name": p.name}


def _contract_res(c, pr, ch, rng):
    p = c.pid.get(pr["pid"])
    if not p: return "Oyuncu artık kulüpte değil.", None
    if ch == "extend":
        p.wage = round(p.wage * 1.2, 1); p.contract_until = c.season + 2; _form(p, 0.8); return f"{p.name} 2 sezon uzattı (maaş +%20).", None
    if ch == "negotiate":
        if rng.random() < 0.5:
            p.wage = round(p.wage * 1.1, 1); p.contract_until = c.season + 1; _form(p, 0.3); return f"Pazarlık tuttu: {p.name} 1 sezon uzattı (maaş +%10).", None
        _form(p, -0.5); return f"{p.name} pazarlıktan memnun kalmadı.", None
    _form(p, -0.8); return f"{p.name} teklifi reddedildiği için üzgün; sözleşmesi sezon sonunda bitiyor.", None


def _protest_check(c, rng):
    if c.meta.fan_sat <= 35 and c.played >= 3: return 3 + (35 - c.meta.fan_sat) / 8, {"sat": round(c.meta.fan_sat)}
    return None


@finance.cat("event")
def _protest_res(c, pr, ch, rng):
    m = c.meta
    if ch == "meet":
        c.club.balance -= 100; m.fan_sat = club_life.clamp(m.fan_sat + 8); m.fan_loyalty = club_life.clamp(m.fan_loyalty + 1)
        return "Taraftar temsilcileriyle görüştün (-100): memnuniyet +8.", None
    if ch == "cut_price":
        if m.ticket == "low": m.fan_sat = club_life.clamp(m.fan_sat + 3); return "Bilet zaten düşük; jestin memnuniyeti +3 artırdı.", None
        m.ticket = "low"; m.fan_sat = club_life.clamp(m.fan_sat + 5); return "Bilet fiyatı Düşük yapıldı: memnuniyet +5 (bilet başı gelir düşer, doluluk artar).", None
    m.fan_sat = club_life.clamp(m.fan_sat - 5); m.fan_interest = club_life.clamp(m.fan_interest - 3)
    for p in c.players: _form(p, -0.3)
    return "Protestoyu görmezden geldin; tribün küstü, oyuncuların morali biraz düştü.", None


def _derby_check(c, rng):
    r = club_life.rivals(c.db, c.club, 1)
    if r and r[0]["score"] >= 60: return 2.5, {"name": r[0]["name"], "cat": r[0]["cat"]}
    return None


@finance.cat("event")
def _derby_res(c, pr, ch, rng):
    m = c.meta
    if ch == "motivate":
        for p in c.players: _form(p, 0.4)
        m.fan_interest = club_life.clamp(m.fan_interest + 3); return "Takım derbi için motive edildi: moral +0.4, ilgi +3.", None
    if ch == "promo":
        c.club.balance -= 80; m.fan_interest = club_life.clamp(m.fan_interest + 8); m.fan_sat = club_life.clamp(m.fan_sat + 2)
        return "Derbi kampanyası yapıldı (-80): ilgi +8, memnuniyet +2.", None
    return "Sakin kaldın; derbi heyecanı kendi hâlinde sürüyor.", None


def _anniv_check(c, rng): return 1.0, {}


@finance.cat("event")
def _anniv_res(c, pr, ch, rng):
    if ch == "celebrate":
        c.club.balance -= 150; c.meta.fan_sat = club_life.clamp(c.meta.fan_sat + 6); c.meta.fan_loyalty = club_life.clamp(c.meta.fan_loyalty + 2)
        return "Kuruluş yıldönümü kutlandı (-150): memnuniyet +6, sadakat +2.", None
    return "Kutlama yapılmadı; tribünde küçük bir burukluk var.", None


def _ticket_check(c, rng):
    if c.meta.ticket == "high" and c.meta.fan_sat < 55: return 3, {}
    return None


def _ticket_res(c, pr, ch, rng):
    m = c.meta
    if ch == "lower":
        m.ticket = "normal"; m.fan_sat = club_life.clamp(m.fan_sat + 3); return "Bilet fiyatı Normal'e çekildi: memnuniyet +3.", None
    m.fan_sat = club_life.clamp(m.fan_sat - 2); return "Fiyat yüksek tutuldu; tepki sürüyor (memnuniyet -2).", None


def _trust(c, d):
    co = c.db.get(models.Coach, c.club.owner_id)
    if co: co.board_trust = max(0, min(100, co.board_trust + d))


def _press_win_res(c, pr, ch, rng):
    m = c.meta
    if ch == "praise":
        for p in c.players: _form(p, 0.3)
        m.fan_sat = club_life.clamp(m.fan_sat + 1)
        return "Takımı öne çıkardın: moral +0.3, taraftar memnuniyeti +1.", None
    if ch == "fans":
        m.fan_sat = club_life.clamp(m.fan_sat + 3); m.fan_loyalty = club_life.clamp(m.fan_loyalty + 1)
        return "Zaferi tribüne armağan ettin: memnuniyet +3, bağlılık +1.", None
    mt = sum(p.personality.get("football_mentality", 10) for p in c.players) / max(1, len(c.players))
    _trust(c, 1)
    if mt >= 11:
        for p in c.players: _form(p, 0.2)
    return "Mütevazı kaldın: yönetim güveni +1" + (", oyuncular yere basıyor (moral +0.2)." if mt >= 11 else "."), None


def _press_loss_res(c, pr, ch, rng):
    m = c.meta
    if ch == "own":
        _trust(c, 1); m.fan_sat = club_life.clamp(m.fan_sat + 1)
        return "Sorumluluğu üstlendin: yönetim güveni +1, taraftar memnuniyeti +1.", None
    if ch == "ref":
        for p in c.players: _form(p, 0.3)
        _trust(c, -2); m.fan_sat = club_life.clamp(m.fan_sat - 1)
        return "Hakemi suçladın: oyuncular arkanda (moral +0.3) ama yönetim güveni -2, taraftar -1.", None
    for p in c.players: _form(p, -0.5)
    m.fan_sat = club_life.clamp(m.fan_sat + 1)
    return "Oyuncuları eleştirdin: moral -0.5, taraftar +1.", None


def _press_draw_res(c, pr, ch, rng):
    if ch == "positive":
        for p in c.players: _form(p, 0.1)
        return "Olumlu konuştun: moral +0.1.", None
    mt = sum(p.personality.get("football_mentality", 10) for p in c.players) / max(1, len(c.players))
    d = 0.4 if mt >= 11 else -0.4
    for p in c.players: _form(p, d)
    return ("Daha fazlasını istedin, takım motive oldu: moral +0.4." if d > 0 else "Daha fazlasını istemen baskı yarattı: moral -0.4."), None


def _streak_check(c, rng):
    n = history.win_streak(c.db, c.club)
    return (3 + min(n, 8) - 5, {"n": n}) if n >= 5 else None


def _streak_res(c, pr, ch, rng):
    m = c.meta
    if ch == "bonus":
        c.club.balance -= 120
        for p in c.players: _form(p, 0.6)
        return "Galibiyet primi dağıtıldı (-120): moral +0.6.", None
    if ch == "fans":
        c.club.balance -= 100; m.fan_sat = club_life.clamp(m.fan_sat + 5); m.fan_loyalty = club_life.clamp(m.fan_loyalty + 1)
        return "Seri taraftarla kutlandı (-100): memnuniyet +5, sadakat +1.", None
    mt = sum(p.personality.get("football_mentality", 10) for p in c.players) / max(1, len(c.players))
    d = 0.4 if mt >= 11 else 0.1
    for p in c.players: _form(p, d)
    return f"Odağı korudun: moral +{d}.", None


def _legend_check(c, rng):
    ls = history.former_legends(c.db, c.club)
    if not ls: return None
    p, g = max(ls, key=lambda x: x[1])
    return 2, {"pid": p.id, "name": p.name, "goals": g}


def _legend_res(c, pr, ch, rng):
    m = c.meta
    if ch == "invite":
        c.club.balance -= 60; m.fan_loyalty = club_life.clamp(m.fan_loyalty + 3); m.fan_sat = club_life.clamp(m.fan_sat + 3)
        return f"{pr['name']} maça konuk edildi (-60): sadakat +3, memnuniyet +3.", None
    if ch == "watch":
        try: rewards.watch_toggle(c.db, c.club, pr["pid"], True)
        except rewards.RewardError: return f"{pr['name']} izleme listene eklenemedi.", None
        return f"{pr['name']} izleme listene eklendi; piyasada fırsat çıkarsa görürsün.", None
    m.fan_sat = club_life.clamp(m.fan_sat + 1)
    return f"{pr['name']}'a teşekkür mesajı gönderdin: taraftar memnuniyeti +1.", None


def C(i, label, hint): return {"id": i, "label": label, "hint": hint}


EVENTS = {
    "press_win": dict(cat="Basın toplantısı", cd=0, check=None, res=_press_win_res, default="humble", title="Basın toplantısı: galibiyet",
        body="{opp} karşısında {gf}-{ga} kazandın. Gazeteciler yorum bekliyor.", choices=[C("praise", "Takımı öv", "Moral artar, taraftar biraz memnun olur"),
        C("fans", "Taraftara teşekkür et", "Memnuniyet ve bağlılık artar"), C("humble", "Mütevazı kal", "Yönetim güveni artar; mentalite yüksekse moral de")]),
    "press_loss": dict(cat="Basın toplantısı", cd=0, check=None, res=_press_loss_res, default="own", title="Basın toplantısı: mağlubiyet",
        body="{opp} karşısında {gf}-{ga} kaybettin. Gazeteciler sert sorular soruyor.", choices=[C("own", "Sorumluluğu üstlen", "Yönetim güveni ve taraftar artar"),
        C("ref", "Hakemi suçla", "Oyuncular memnun olur; yönetim ve taraftar tepki gösterir"), C("players", "Oyuncuları eleştir", "Moral düşer, taraftar bunu sever")]),
    "press_draw": dict(cat="Basın toplantısı", cd=0, check=None, res=_press_draw_res, default="positive", title="Basın toplantısı: beraberlik",
        body="{opp} ile {gf}-{ga} berabere kaldın. Gazeteciler beklentini soruyor.", choices=[C("positive", "Olumlu yaklaş", "Küçük moral artışı"),
        C("demand", "Daha fazlasını iste", "Mentalitesi yüksek takım motive olur, düşük takım baskı hisseder")]),
    "star_unhappy": dict(cat="Soyunma odası", cd=40, check=_star_check, res=_star_res, default="performance", title="Yıldız oyuncu mutsuz",
        body="{name} ilk 11 dışında kaldı; menajeri açıklama istiyor.", choices=[C("guarantee", "İlk 11 garantisi ver", "Oyuncu çok mutlu olur; aynı mevkideki oyuncuların morali düşer"),
        C("performance", "Performans şartı koy", "Profesyonel oyuncu kabul eder; aksi hâlde morali düşer"), C("raise", "Maaş zammı öner", "Kasaya maliyeti artar (+%15 maaş); moral yükselir")]),
    "cliques": dict(cat="Soyunma odası", cd=50, check=_clique_check, res=_clique_res, default="talk", title="Soyunma odasında gruplaşma",
        body="İlk 11'deki bazı oyuncular arasında bağlar zayıfladı; iki grup birbirini dışlıyor.", choices=[C("captain", "Kaptanı arabulucu yap", "Liderlik yüksekse çatışma azalır"),
        C("talk", "Tek tek görüş", "Garanti küçük düzelme"), C("ignore", "Görmezden gel", "Gerginlik artabilir")]),
    "youth_breakthrough": dict(cat="Akademi", cd=35, check=_youth_check, res=_youth_res, default="keep", title="Genç oyuncunun çıkışı",
        body="{name} ({age}) antrenmanlarda dikkat çekiyor.", choices=[C("promote", "A takıma al", "Kadro doluysa ya da yaş uygun değilse alınamaz; maaş yükü başlar"),
        C("keep", "Akademide tut", "Potansiyeli hakkında daha çok bilgi edinirsin")]),
    "discipline": dict(cat="Soyunma odası", cd=30, check=_disc_check, res=_disc_res, default="talk", title="Disiplin sorunu",
        body="{name} antrenmana geç geliyor.", choices=[C("fine", "Para cezası", "Kasaya +60; moral biraz düşer"), C("talk", "Bireysel görüşme", "Futbol mentalitesi düşükse işe yaramayabilir"),
        C("bench", "Kadro dışı bırak", "Dinlenir ama morali ciddi düşer")]),
    "sponsor_leaves": dict(cat="Ekonomi", cd=60, check=_sponsor_check, res=_sponsor_res, default="accept", title="Ana sponsor çekiliyor",
        body="Ana sponsor sözleşmesini yenilemeyeceğini bildirdi.", choices=[C("search", "Yeni sponsor ara", "80 harcarsın; %60 ihtimalle büyük, aksi hâlde küçük bir anlaşma"), C("accept", "Kaybı kabul et", "Kesin -200")]),
    "investor_offer": dict(cat="Ekonomi", cd=80, check=_invest_check, res=_invest_res, default="reject", title="Yerel iş insanı yatırım teklif ediyor",
        body="Bir iş insanı kulübe 900 yatırmak istiyor. Bedelsiz değil: yönetimde söz hakkı ve beklenti getirecek.", choices=[C("accept", "Yatırımı al", "+900 hemen; sonra yönetim talebi (ödeme) gelir"), C("reject", "Reddet", "Bağımsız kalırsın")]),
    "investor_demand": dict(cat="Ekonomi", cd=0, check=None, res=_demand_res, default="pay", title="Yatırımcı beklentisini hatırlatıyor",
        body="Yatırımcı karşılık bekliyor.", choices=[C("pay", "Beklentiyi karşıla", "Kesin -400"), C("haggle", "Pazarlık et", "%50: -200, %50: -600")]),
    "expense": dict(cat="Ekonomi", cd=45, check=_exp_check, res=_exp_res, default="reserve", title="Beklenmedik işletme gideri",
        body="Vergi ve işletme kaynaklı beklenmedik bir gider çıktı.", choices=[C("reserve", "Rezervden öde", "-250 hemen"), C("defer", "Ertele", "-80 şimdi; daha sonra daha büyük ödeme gelir")]),
    "stadium_issue": dict(cat="Ekonomi", cd=50, check=_stad_check, res=_stad_res, default="repair", title="Stadyum bakım sorunu",
        body="Tribünlerde bakım sorunu ortaya çıktı.", choices=[C("repair", "Acil tamir", "Kesin -300"), C("postpone", "Sezon sonuna ertele", "%60 sorun büyümez; %40 daha pahalı bir arıza")]),
    "late_cost": dict(cat="Ekonomi", cd=0, check=None, res=_late_res, default="pay", title="Geciken ödeme",
        body="{why} için ödeme zamanı geldi ({amount}).", choices=[C("pay", "Öde", "Kasadan düşer")]),
    "injury_wave": dict(cat="Maç", cd=25, check=_wave_check, res=_wave_res, default="rotate", title="Sakatlık dalgası",
        body="Kadroda {n} sakat var; yorgunluk artıyor.", choices=[C("camp", "Dinlendirme kampı", "-100; herkesin kondisyonu +12"), C("rotate", "Rotasyon yap", "İlk 11 kondisyonu +5"), C("ignore", "Aynen devam", "Risk sürer")]),
    "national_call": dict(cat="Maç", cd=40, check=_nat_check, res=_nat_res, default="allow", title="Oyuncu milli takıma çağrıldı",
        body="{name} milli takım kampına çağrıldı.", choices=[C("allow", "İzin ver", "Moral +1, federasyondan +150; kondisyon -8"), C("refuse", "Gönderme", "Oyuncunun morali düşer")]),
    "offer_young": dict(cat="Transfer", cd=45, check=_offer_check, res=_offer_res, default="reject", title="Genç oyuncuya büyük kulüpten teklif",
        body="{name} için {offer} teklif geldi.", choices=[C("sell", "Sat", "Kasa +teklif; kadro 16'nın altına düşemez"), C("reject", "Reddet", "Oyuncu sana güvenir (+moral)"), C("contract", "Yeni sözleşme ver", "Maaş +%20; sözleşme uzar; moral yüksek")]),
    "camp_offer": dict(cat="Kulüp", cd=40, check=_camp_check, res=_camp_res, default="stay", title="Hazırlık kampı fırsatı",
        body="Güzel bir tesiste kısa bir hazırlık kampı önerildi.", choices=[C("go", "Kampa git", "-200; taktik aşinalığı +8, kondisyon +5"), C("stay", "Evde çalış", "Maliyet yok")]),
    "press": dict(cat="Kulüp", cd=30, check=_press_check, res=_press_res, default="silent", title="Basın toplantısı",
        body="Kötü gidiş basının gündeminde; açıklama bekleniyor.", choices=[C("praise", "Takımı savun", "Moral +0.4"), C("challenge", "Sert çıkış yap", "Takımın mentalitesi yüksekse +, değilse -"), C("silent", "Kısa kes", "Değişiklik olmaz")]),
    "fan_protest": dict(cat="Taraftar", cd=40, check=_protest_check, res=_protest_res, default="ignore", title="Taraftar protestosu",
        body="Memnuniyet %{sat}'e düştü; tribünde protesto var.", choices=[C("meet", "Taraftarla buluş", "-100; memnuniyet +8"), C("cut_price", "Bileti ucuzlat", "Bilet Düşük olur: memnuniyet +5, bilet başı gelir azalır"),
        C("ignore", "Görmezden gel", "Memnuniyet ve moral düşer")]),
    "derby_buzz": dict(cat="Taraftar", cd=45, check=_derby_check, res=_derby_res, default="calm", title="Derbi heyecanı",
        body="{name} ile aranızdaki rekabet '{cat}' seviyesinde; şehir derbiyi konuşuyor.", choices=[C("motivate", "Takımı motive et", "Moral +0.4, ilgi +3"), C("promo", "Derbi kampanyası", "-80; ilgi +8, memnuniyet +2"), C("calm", "Sakin kal", "Değişiklik olmaz")]),
    "anniversary": dict(cat="Taraftar", cd=90, check=_anniv_check, res=_anniv_res, default="skip", title="Kuruluş yıldönümü",
        body="Kulübün kuruluş yıldönümü geliyor; taraftar bir kutlama bekliyor.", choices=[C("celebrate", "Kutla", "-150; memnuniyet +6, sadakat +2"), C("skip", "Geç", "Maliyet yok")]),
    "ticket_reaction": dict(cat="Taraftar", cd=35, check=_ticket_check, res=_ticket_res, default="keep", title="Bilet fiyatı tepkisi",
        body="Yüksek bilet fiyatı taraftarı rahatsız ediyor.", choices=[C("lower", "Normal'e çek", "Memnuniyet +3, bilet başı gelir düşer"), C("keep", "Yüksek tut", "Memnuniyet -2")]),
    "win_streak": dict(cat="Taraftar", cd=40, check=_streak_check, res=_streak_res, default="focus", title="Galibiyet serisi",
        body="Üst üste {n} maç kazandın; şehir seni konuşuyor.", choices=[C("bonus", "Galibiyet primi ver", "-120; moral +0.6"), C("fans", "Taraftarla kutla", "-100; memnuniyet +5, sadakat +1"),
        C("focus", "Odağı koru", "Maliyet yok; mentalite yüksekse moral +0.4")]),
    "legend_return": dict(cat="Kulüp", cd=60, check=_legend_check, res=_legend_res, default="thanks", title="Eski efsane anılıyor",
        body="Kulüp adına {goals} gol atan {name} şimdi başka bir kulüpte; taraftar onu özlemle anıyor.", choices=[C("invite", "Maça konuk et", "-60; sadakat +3, memnuniyet +3"),
        C("watch", "İzleme listesine ekle", "Geri getirme fırsatını takip et"), C("thanks", "Teşekkür mesajı", "Memnuniyet +1")]),
    "contract_demand": dict(cat="Soyunma odası", cd=60, check=_contract_check, res=_contract_res, default="refuse", title="Sözleşme talebi",
        body="{name}'ın sözleşmesi sezon sonunda bitiyor; uzatma istiyor.", choices=[C("extend", "2 sezon uzat", "Maaş +%20; moral artar"), C("negotiate", "Pazarlık et", "%50: 1 sezon +%10 maaş; aksi hâlde moral düşer"), C("refuse", "Reddet", "Moral düşer; sezon sonunda ayrılabilir")]),
}


def view(e: models.ClubEvent) -> dict:
    d = EVENTS[e.key]; pr = e.params or {}
    try: body = d["body"].format(**pr)
    except Exception: body = d["body"]
    return {"id": e.id, "key": e.key, "category": d["cat"], "title": d["title"], "body": body, "status": e.status,
            "choices": d["choices"] if e.status == "pending" else [], "created_at": e.created_at.isoformat(), "expires_at": e.expires_at.isoformat(),
            "choice": e.choice, "result": e.result, "default": d["default"]}


def resolve(db: Session, club: models.Club, e: models.ClubEvent, choice: str, now, season: int, expired=False):
    d = EVENTS[e.key]
    if choice not in {c["id"] for c in d["choices"]}: raise ValueError("bad_choice")
    rng = random.Random(e.id * 7919 + sum(map(ord, choice)))
    c = Ctx(db, club, now, season)
    text, follow = d["res"](c, e.params or {}, choice, rng)
    e.choice, e.result, e.status = choice, text, "expired" if expired else "resolved"
    if follow:
        k, days, pr = follow
        db.add(models.ClubEvent(club_id=club.id, key=k, status="pending", created_at=now + timedelta(days=days), expires_at=now + timedelta(days=days + EXPIRE_DAYS), season=season, params=pr))
    db.flush()


def process(db: Session, now) -> int:
    """Her tick'te: suresi dolanlari varsayilanla coz, yeni olay uret. Yalniz insan kulupleri."""
    created = 0
    for club in db.scalars(select(models.Club).where(models.Club.owner_id.is_not(None))).all():
        lg = db.get(models.League, club.league_id)
        if not lg: continue
        season = lg.season
        evs = db.scalars(select(models.ClubEvent).where(models.ClubEvent.club_id == club.id).order_by(models.ClubEvent.id)).all()
        for e in evs:
            if e.status == "pending" and e.expires_at <= now and e.key in EVENTS:
                resolve(db, club, e, EVENTS[e.key]["default"], now, season, expired=True)
        evs = db.scalars(select(models.ClubEvent).where(models.ClubEvent.club_id == club.id).order_by(models.ClubEvent.id)).all()
        for e in evs:   # zamani gelen takip olaylari bildirim uretir
            if e.status == "pending" and e.created_at <= now and not (e.params or {}).get("_n"):
                e.params = {**(e.params or {}), "_n": 1}
                from . import scheduler
                scheduler.notify(db, club.id, "event", {"event_id": e.id, "title": EVENTS[e.key]["title"]})
        visible = [e for e in evs if e.status == "pending" and e.created_at <= now]
        if len(visible) >= MAX_PENDING: continue
        last = max((e.created_at for e in evs if e.created_at <= now and not e.params.get("_f")), default=None)
        gap = (now - last).days if last else 30
        if gap < MIN_GAP_DAYS: continue
        rng = random.Random(club.id * 100003 + now.toordinal())
        if rng.random() > min(0.5, 0.015 * gap): continue
        c = Ctx(db, club, now, season); pool = []
        for key, d in EVENTS.items():
            if not d["check"]: continue
            if any(e.key == key and (now - e.created_at).days < d["cd"] for e in evs): continue
            r = d["check"](c, rng)
            if r and r[0]: pool.append((key, r[0], r[1]))
        if not pool: continue
        key, _, pr = rng.choices(pool, weights=[w for _, w, _ in pool])[0]
        ev = models.ClubEvent(club_id=club.id, key=key, status="pending", created_at=now, expires_at=now + timedelta(days=EXPIRE_DAYS), season=season, params={**pr, "_n": 1})
        db.add(ev); db.flush(); created += 1
        from . import scheduler
        scheduler.notify(db, club.id, "event", {"event_id": ev.id, "title": EVENTS[key]["title"]})
    return created


def press_after_match(db: Session, club: models.Club, gf: int, ga: int, opp_name: str, now, season: int):
    """Lig macindan sonra basin toplantisi karti: sonuca gore, bekleyen basin karti yoksa. Normal olay sinirlarina takilmaz; 3 gun icinde yanitlanmazsa varsayilan secilir."""
    pend = db.scalars(select(models.ClubEvent).where(models.ClubEvent.club_id == club.id, models.ClubEvent.status == "pending", models.ClubEvent.key.like("press_%"))).first()
    if pend: return None
    key = "press_win" if gf > ga else "press_loss" if gf < ga else "press_draw"
    ev = models.ClubEvent(club_id=club.id, key=key, status="pending", created_at=now, expires_at=now + timedelta(days=3), season=season, params={"gf": gf, "ga": ga, "opp": opp_name, "_n": 1, "_f": 1})
    db.add(ev); db.flush()
    from . import scheduler
    scheduler.notify(db, club.id, "event", {"event_id": ev.id, "title": EVENTS[key]["title"]})
    return ev
