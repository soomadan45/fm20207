"""Tum ayarlar tek yerde. Ortam degiskeniyle ezilebilir."""
import os

ENV = os.environ.get("FM_ENV", "dev")          # dev | prod
DATABASE_URL = os.environ.get("FM_DATABASE_URL", "sqlite:///./fm.db")  # uretimde postgresql+psycopg://...
SECRET_KEY = os.environ.get("FM_SECRET_KEY", "degistir-beni-uretimde")
TOKEN_DAYS = 30

# Oyun parametreleri (belge bolum 4, 6, 14)
LEAGUE_SIZE = 18
PYRAMID_LEVELS = [1, 2, 4, 8]          # seviye basina lig sayisi -> 15 lig, 270 takim
SQUAD = {"GK": 2, "DEF": 7, "MID": 7, "ATT": 6}   # 22 oyuncu
BOND_START_FOUNDING = 45.0   # yeni kulup kurucu kadrosu (belge bolum 11)
BOND_START_NEW = 20.0        # sonradan gelen oyuncu cifti
MAX_PRE_COMMANDS = 5
MATCH_DAYS = [1, 4, 6]       # Sali, Cuma, Pazar (Monday=0)
KICKOFF_HOUR_LOCAL = 19

# Alt kademe bolge gruplari: 4. kademe 8 grup; komsu ciftler ayni 3. kademe grubuna yukselir (lig agaci: ust = (n+1)//2).
AREAS = {
    "TR": {4: ["Trakya", "Marmara", "Ege", "Akdeniz", "İç Anadolu", "Karadeniz", "Doğu Anadolu", "Güneydoğu"],
           3: ["Kuzeybatı", "Güneybatı", "Orta-Kuzey", "Doğu"], 2: ["Batı", "Doğu"], 1: ["Süper Lig"]},
    "EN": {4: ["North East", "North West", "Yorkshire", "Midlands", "South West", "South East", "London", "East Anglia"],
           3: ["Northern", "Central", "Southern", "Eastern"], 2: ["North", "South"], 1: ["Premier League"]},
}

# Pasiflik: bu kadar gun gelmeyen yoneticinin kulubu yapay zekaya devredilir (0 = kapali). Yeni hesap bekleme suresi: takas icin saat.
INACTIVE_RELEASE_DAYS = int(os.environ.get("FM_INACTIVE_RELEASE_DAYS", "30"))
NEW_ACCOUNT_TRADE_HOURS = int(os.environ.get("FM_NEW_ACCOUNT_TRADE_HOURS", "12"))
BID_MAX_VALUE_MULT = 3.0        # teklif, oyuncu degerinin en fazla 3 kati
TRADE_MAX_CASH_MULT = 1.5       # takasta nakit, iki oyuncudan degerli olanin en fazla 1.5 kati

REGIONS = {
    "TR": {"name": "Turkiye", "language": "tr", "tz": "Europe/Istanbul"},
    "EN": {"name": "English", "language": "en", "tz": "Europe/London"},
}

# Mac motoru parametreleri (Asama 0'da kalibre edildi; fm_sim.py ile ayni)
ENGINE = dict(phases_per_half=15, half_seconds=360, c0=0.50, k=2.0, conv=0.18, gk_exp=0.6, home_adv=1.03,
              unit_lo=0.75, unit_span=0.50, spirit_lo=0.95, spirit_span=0.10, conf_lo=0.92, conf_span=0.16,
              ai_bond=50.0, style_att=0.04, style_def=0.03)
FITNESS = dict(play=-9.0, rec=7.0, floor=40.0, fatigue_eff=0.20, inj_base=0.004, inj_fat=0.02, inj_len=5)
TRAIN = {"light": dict(dev=0.94, rec=2.0, inj=0.80), "normal": dict(dev=1.0, rec=0.0, inj=1.0), "heavy": dict(dev=1.08, rec=-2.0, inj=1.25)}   # antrenman yuku: gelisim / mac basi kondisyon toparlanmasi / sakatlik riski
SPON = {"fixed": dict(name="Sabit gelir", seasons=1, fixed=1.08, win=0.0, note="Her maç aynı tutar. Sonuçtan bağımsız, öngörülebilir."),
        "perf": dict(name="Başarı primli", seasons=1, fixed=0.70, win=0.85, note="Düşük sabit pay, her galibiyette prim. Güçlü takım kazanır, zayıf takım kaybeder."),
        "long": dict(name="Uzun vadeli", seasons=2, fixed=1.02, win=0.0, note="İki sezon boyunca sabit gelir. Esneklik yok.")}
SPON_EXPECTED_WIN = 0.40     # ekranda tahmini sezon geliri icin varsayilan galibiyet orani
BOND = dict(rate=0.8, matches_ratio=42 / 34, decay=0.3)
STORAGE_DIR = __import__("os").environ.get("FM_STORAGE_DIR", "./storage")
ADMIN_KEY = __import__("os").environ.get("FM_ADMIN_KEY", "dev-admin")

SEASON_WEEKS = 15            # 14 oyun haftasi + 1 ara hafta (belge bolum 2)
PROMOTE_DIRECT = 1           # sampiyon dogrudan
PLAYOFF_PLACES = (2, 3)      # 2. ve 3. tek mac play-off; kazanan yukselir
RELEGATED = 4
LOCK_MINUTES_BEFORE = 15
HALFTIME_AT_SECONDS = 360 + 180   # 1. devre yayini + 3 dk devre arasi

# Push bildirimleri (FCM HTTP v1). Bos birakilirsa "kuru calisma": gonderilmis sayilir, sadece log'lanir.
FCM_SERVICE_ACCOUNT_FILE = os.environ.get("FM_FCM_SERVICE_ACCOUNT", "")   # Firebase servis hesabi JSON yolu
FCM_PROJECT_ID = os.environ.get("FM_FCM_PROJECT_ID", "")                  # bossa JSON'dan okunur

# Ekonomi (belge bolum 9). Para birimi "birim" (B). Tum degerler simulasyonla ayarlanir.
ECON = dict(
    ovr_anchor=12.0, value_k=0.55, value_base=1000.0,      # deger = base * exp(k*(ovr-anchor))
    youth_age=23, youth_pot_k=0.12, old_age=29, old_decay=0.88,
    wage_ratio=0.06,                                       # sezonluk maas = deger * oran (en az wage_min)
    wage_min=20.0,
    level_rev=0.78,                                        # gelir carpani: 0.78 ** (seviye-1)
    tv_season=3000.0, gate_season=1500.0, sponsor_season=1200.0, upkeep_season=400.0,
    tax_t1=1.5, tax_r1=0.30, tax_t2=2.0, tax_r2=0.50,      # maas vergisi esikleri (lig medyani carpani) ve oranlari
    start_balance_seasons=2.5,                             # baslangic kasasi = 1 sezonluk tahmini fazla
    contract_years=(1, 3), rotation_wage_discount=0.10, loyalty_discount_per_season=0.03, loyalty_discount_max=0.15,
)

# Transfer pazari (belge bolum 7, 9)
MARKET = dict(
    squad_min=16, squad_max=28, gk_min=2,
    min_raise=0.02,                  # yeni teklif en az %2 yuksek
    ai_list_per_club=2, ai_list_price=0.85,     # yapay zeka kulupleri pencerede 2 oyuncu ilanlar, taban = deger * 0.85
    ai_floor=0.50,                   # satilamayan oyuncu icin "garanti alici" tabani (deger * 0.50)
    close_before_rollover_h=6,
    fa_wage_cap=1.5,                 # sezon ici serbest oyuncu: kadro maas toplami <= lig medyani * 1.5
    release_cost=0.5,                # fesih: kalan sozlesme maaslarinin %50'si
)

# Gelisim ve akademi (belge bolum 3, 7, 19). Yaslar baslangic degeridir, simulasyonla ayarlanir.
DEV = dict(
    grow=0.9,                                   # buyume doneminde yetenek basina sezonluk beklenen artis
    phases={"PHYS": (21, 27, 0.70), "TECH": (24, 30, 0.40), "MENTAL": (27, 32, 0.20)},   # (buyume bitisi, zirve bitisi, dususte sezonluk kayip)
    gk_decline_age=32, decline_accel=0.08,
    minutes_full=1500, minutes_min_mult=0.5,    # 24 yas alti: az oynayan genc yari hizla gelisir
    focus_up=1.30, focus_down=0.90,
    ment_youth_max_age=22, ment_base=0.30, ment_per_level=0.10,
    youth_max=12, youth_promote_ages=(17, 19), youth_release_age=20,
    intake_base=2, intake_pot_base=8.0, intake_pot_per_level=1.3, intake_pot_sd=2.0, initial_youth=4,
    academy_max=10, academy_upgrade_cost=1000.0, academy_upkeep=80.0,   # kademe basina sezonluk gider
    bonus_academy=0.04, bond_start_academy=30.0,
    info_start=40, info_per_season=15,
)

# Kita turnuvalari (belge bolum 17). G = ust ligde orta sira takimin sezonluk TV payi (= ECON["tv_season"]).
EXT_REGION = "EXT"
CONT = dict(
    teams=32, groups=8, ext_per_country=8, ext_power=(62.0, 70.0),
    kcl_places=4, kl_places=4,                       # gercek bolge ust ligi: 1-4 -> KSL, 5-8 -> KL (ulusal kupa yok; sonraki surum)
    weekday={"KSL": 2, "KL": 3}, hour=20,            # carsamba / persembe 20:00 yerel
    group_weeks=[2, 3, 4, 5, 6, 7], r16_week=9, qf_week=10, sf_weeks=[12, 13], final_week=14,
    pay={"KSL": dict(entry=0.30, win=0.04, draw=0.015, r16=0.10, qf=0.15, sf=0.20, final=0.30, champion=0.40, gate=1.3),
         "KL": dict(entry=0.12, win=0.015, draw=0.006, r16=0.04, qf=0.06, sf=0.08, final=0.12, champion=0.16, gate=1.1)},
    income_cap=0.35,                                 # sezon gelirinin en cok %35'i
    rec=5.0, bond_factor=0.25,                       # ek mac gununde kondisyon toparlanmasi ve bag kazanci carpani (bolum 17.4)
)

# Taktik (belge bolum 5.4): rol uyumu, takim stili, taktik asinaligi
TACT = dict(
    fam_start=40.0, fam_rate=0.0254,                 # 34 macta ~75'e (40 -> 75)
    fam_style_change=0.70, fam_formation_change=0.90,
    role_lo=25.0, role_hi=75.0, role_min=0.85, role_max=1.05,
    style_lo=0.96, style_span=0.08, fam_lo=0.97, fam_span=0.05,
    total_min=0.85, total_max=1.05,                  # tum taktik carpanlari birlesik sinir
    instr_up=0.03, instr_down=0.02, instr_cond_cost=3.0,
)

# Takim talimatlari (tempo, pres, savunma hatti, pas yaklasimi): her ayarin artisi ve bedeli vardir; etki oyuncularin uygun ozelliklerine gore olceklenir
TEAMI = dict(tempo_att=0.060, tempo_def=0.040, tempo_fat=0.20, press_poss=0.070, press_def=0.030, press_fat=0.25,
             line_opp=0.040, line_conv=0.100, line_poss=0.040, short_poss=0.060, short_att=0.050, direct_poss=0.070, direct_att=0.050, clamp=0.12)

# Teknik direktor sistemi (belge bolum 13)
COACH = dict(
    attrs=["tactics", "management", "development", "motivation", "fitness", "discipline"],
    attr_start=5, attr_per=25,                                   # ozellik puani 25'te bir seviye
    caps={"": 10, "C": 12, "B": 15, "A": 18, "PRO": 20},
    licenses=[("C", 50, 0, 0, 0), ("B", 300, 5, 0, 0), ("A", 1000, 15, 1, 0), ("PRO", 3000, 40, 4, 0)],   # (ad, puan, hedef, sezon, _)
    m_td_max=0.03, mentality_expect={"balanced": 11, "youth": 8, "discipline": 14, "attack": 10, "defense": 13},
    max_goals=3, goal_kind_per_season=2, max_requests=4, request_gap=5,
    move_match_cap=10, move_week_cap=25, tutorial_points=50,
    attr_for={"unbeaten": "motivation", "goals": "tactics", "clean": "tactics", "same_xi": "management", "bond": "management", "promote": "development"},
)
GOALS = {   # tur -> (baslik, hedef, puan)
    "unbeaten": ("10 maç yenilmeden git", 10, 60),
    "goals": ("Sezonda 60 gol at", 60, 40),
    "clean": ("12 maçta gol yeme", 12, 40),
    "same_xi": ("Aynı 11'le 20 maç oyna", 20, 40),
    "bond": ("Ortalama bağı 60'ın üzerine çıkar", 1, 30),
    "promote": ("2 akademi oyuncusunu ilk kadroya al", 2, 50),
}
REQUESTS = {   # tur -> (hedef mac, puan, ozellik)
    "win_next": (1, 15, "tactics"),
    "unbeaten_3": (3, 20, "motivation"),
    "academy_xi": (3, 10, "development"),
}

# ---- Uretim ayarlari ----
AUTO_CREATE_TABLES = os.environ.get("FM_AUTO_CREATE", "1" if ENV != "prod" else "0") == "1"   # prod'da Alembic kullanilir
CORS_ORIGINS = [o.strip() for o in os.environ.get("FM_CORS_ORIGINS", "").split(",") if o.strip()]
AUTH_RATE = dict(max_fail=int(os.environ.get("FM_AUTH_MAX_FAIL", "8")), window_s=900)   # 15 dk'da 8 basarisiz giris
PUBLIC_URL = os.environ.get("FM_PUBLIC_URL", "")
CONTACT_EMAIL = os.environ.get("FM_CONTACT_EMAIL", "destek@example.com")


def check_production():
    """FM_ENV=prod iken varsayilan/zayif gizli anahtarlarla acilmayi reddeder."""
    if ENV != "prod":
        return
    errs = []
    if SECRET_KEY == "degistir-beni-uretimde" or len(SECRET_KEY) < 32:
        errs.append("FM_SECRET_KEY en az 32 karakter ve varsayilan disinda olmali")
    if ADMIN_KEY == "dev-admin" or len(ADMIN_KEY) < 16:
        errs.append("FM_ADMIN_KEY en az 16 karakter ve varsayilan disinda olmali")
    if DATABASE_URL.startswith("sqlite"):
        errs.append("FM_DATABASE_URL uretimde PostgreSQL olmali")
    if errs:
        raise RuntimeError("Uretim yapilandirma hatasi: " + "; ".join(errs))

# ---- Tek kisilik / cevrimdisi mod ----
MODE = os.environ.get("FM_MODE", "online")          # online | offline (sunucu telefonda yerel calisir)
OFFLINE = MODE == "offline"
