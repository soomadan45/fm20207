"""Veri modeli (belge bolum 14.2)."""
from datetime import datetime
from sqlalchemy import (ForeignKey, String, Integer, Float, Boolean, DateTime, JSON, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base
from . import clock


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    language: Mapped[str] = mapped_column(String(8), default="tr")
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Istanbul")
    notif_prefs: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class Region(Base):
    __tablename__ = "regions"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(8), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    language: Mapped[str] = mapped_column(String(8))
    timezone: Mapped[str] = mapped_column(String(64))
    window_season: Mapped[int] = mapped_column(Integer, default=0)   # transfer penceresi hangi sezon icin acildi (idempotans)


class League(Base):
    __tablename__ = "leagues"
    id: Mapped[int] = mapped_column(primary_key=True)
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"), index=True)
    level: Mapped[int] = mapped_column(Integer)          # 1 = en ust
    number: Mapped[int] = mapped_column(Integer)          # seviye icinde sira
    season: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(64))
    season_start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="running")   # running | playoffs | ready


class Listing(Base):
    """Transfer ilani (acik artirma). Sadece ara haftada (lig status=ready) acilir/kapanir."""
    __tablename__ = "listings"
    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), index=True)
    seller_club_id: Mapped[int | None] = mapped_column(ForeignKey("clubs.id"), nullable=True)
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"), index=True)
    season: Mapped[int] = mapped_column(Integer)
    min_price: Mapped[float] = mapped_column(Float)
    closes_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(10), default="open")    # open | sold | sold_ai | unsold | cancelled
    final_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    buyer_club_id: Mapped[int | None] = mapped_column(ForeignKey("clubs.id"), nullable=True)


class Bid(Base):
    __tablename__ = "bids"
    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id"), index=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"))
    amount: Mapped[float] = mapped_column(Float)
    role: Mapped[str] = mapped_column(String(10), default="core")       # core | rotation (sozlesmede onerilen rol)
    years: Mapped[int] = mapped_column(Integer, default=2)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)
    __table_args__ = (UniqueConstraint("listing_id", "club_id"),)


class Club(Base):
    __tablename__ = "clubs"
    id: Mapped[int] = mapped_column(primary_key=True)
    league_id: Mapped[int] = mapped_column(ForeignKey("leagues.id"), index=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, unique=True)
    name: Mapped[str] = mapped_column(String(64))
    founded_new: Mapped[bool] = mapped_column(Boolean, default=False)
    relegation_protected: Mapped[bool] = mapped_column(Boolean, default=False)   # ilk sezon korumasi
    formation: Mapped[str] = mapped_column(String(8), default="4-4-2")
    base_power: Mapped[float] = mapped_column(Float, default=60.0)
    balance: Mapped[float] = mapped_column(Float, default=0.0)        # kasa (borc yok; negatifse mali kriz)
    familiarity: Mapped[float] = mapped_column(Float, default=40.0)   # taktik asinaligi 0-100
    tactic_key: Mapped[str | None] = mapped_column(String(24), nullable=True)   # "diziliş|stil"
    country: Mapped[str | None] = mapped_column(String(24), nullable=True)   # dis ulke takimi
    academy_level: Mapped[int] = mapped_column(Integer, default=1)
    training_focus: Mapped[str] = mapped_column(String(10), default="balanced")   # balanced | technical | physical | mental
    players = relationship("Player", back_populates="club", cascade="all, delete-orphan")


class Player(Base):
    __tablename__ = "players"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int | None] = mapped_column(ForeignKey("clubs.id"), index=True, nullable=True)   # None = serbest oyuncu
    name: Mapped[str] = mapped_column(String(64))
    age: Mapped[int] = mapped_column(Integer)
    position: Mapped[str] = mapped_column(String(4))     # GK DEF MID ATT
    abilities: Mapped[dict] = mapped_column(JSON)        # 18 yetenek, 1-20
    personality: Mapped[dict] = mapped_column(JSON)      # 5 kisilik, 1-20
    potential: Mapped[int] = mapped_column(Integer)      # gizli tavan (istemciye gonderilmez)
    traits: Mapped[list] = mapped_column(JSON, default=list)
    form: Mapped[float] = mapped_column(Float, default=0.0)
    condition: Mapped[float] = mapped_column(Float, default=100.0)
    injured_matches: Mapped[int] = mapped_column(Integer, default=0)
    wage: Mapped[float] = mapped_column(Float, default=0.0)            # sezonluk maas
    contract_until: Mapped[int] = mapped_column(Integer, default=0)    # bu sezonun sonunda biter (dahil)
    role: Mapped[str] = mapped_column(String(10), default="core")      # core | rotation (sozlesmede kabul edilen rol)
    joined_season: Mapped[int] = mapped_column(Integer, default=1)
    listed: Mapped[bool] = mapped_column(Boolean, default=False)       # satilik (zorunlu satis dahil)
    origin: Mapped[str] = mapped_column(String(10), default="founding")   # founding | academy | bought
    minutes: Mapped[int] = mapped_column(Integer, default=0)           # bu sezon oynanan dakika
    club = relationship("Club", back_populates="players")


class PairBond(Base):
    __tablename__ = "pair_bonds"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    player_a: Mapped[int] = mapped_column(ForeignKey("players.id"))
    player_b: Mapped[int] = mapped_column(ForeignKey("players.id"))
    value: Mapped[float] = mapped_column(Float)
    __table_args__ = (UniqueConstraint("player_a", "player_b"),)


class Lineup(Base):
    __tablename__ = "lineups"
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), primary_key=True)
    formation: Mapped[str] = mapped_column(String(8), default="4-4-2")
    starters: Mapped[list] = mapped_column(JSON, default=list)   # 11 oyuncu id
    roles: Mapped[dict] = mapped_column(JSON, default=dict)      # {oyuncu_id: rol}
    commands: Mapped[list] = mapped_column(JSON, default=list)   # en fazla 5 on komut
    style: Mapped[str] = mapped_column(String(12), default="possession")   # pressing | possession | counter | defensive
    instructions: Mapped[dict] = mapped_column(JSON, default=dict)          # {oyuncu_id: balanced|attack|defend|press}
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class Competition(Base):
    __tablename__ = "competitions"
    id: Mapped[int] = mapped_column(primary_key=True)
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"), index=True)
    season: Mapped[int] = mapped_column(Integer)
    tier: Mapped[str] = mapped_column(String(4))                       # KSL | KL
    stage: Mapped[str] = mapped_column(String(8), default="group")     # group | r16 | qf | sf | final | done
    season_start: Mapped[datetime] = mapped_column(DateTime)
    champion_id: Mapped[int | None] = mapped_column(ForeignKey("clubs.id"), nullable=True)


class CompEntry(Base):
    __tablename__ = "comp_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    comp_id: Mapped[int] = mapped_column(ForeignKey("competitions.id"), index=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    group_no: Mapped[int] = mapped_column(Integer, default=0)
    played: Mapped[int] = mapped_column(Integer, default=0)
    won: Mapped[int] = mapped_column(Integer, default=0)
    drawn: Mapped[int] = mapped_column(Integer, default=0)
    lost: Mapped[int] = mapped_column(Integer, default=0)
    goals_for: Mapped[int] = mapped_column(Integer, default=0)
    goals_against: Mapped[int] = mapped_column(Integer, default=0)
    points: Mapped[int] = mapped_column(Integer, default=0)
    reached: Mapped[str] = mapped_column(String(8), default="group")   # ulasilan en yuksek asama
    out: Mapped[bool] = mapped_column(Boolean, default=False)
    income: Mapped[float] = mapped_column(Float, default=0.0)          # bu turnuvadan kazanilan toplam (tavan icin)
    __table_args__ = (UniqueConstraint("comp_id", "club_id"),)


class Match(Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    league_id: Mapped[int] = mapped_column(ForeignKey("leagues.id"), index=True)
    season: Mapped[int] = mapped_column(Integer, default=1)
    round: Mapped[int] = mapped_column(Integer)
    home_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"))
    away_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"))
    kickoff_utc: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(12), default="scheduled")   # scheduled|locked|halftime|finished
    kind: Mapped[str] = mapped_column(String(12), default="league")        # league | playoff | cont
    comp_id: Mapped[int | None] = mapped_column(ForeignKey("competitions.id"), nullable=True, index=True)
    stage: Mapped[str | None] = mapped_column(String(8), nullable=True)   # group | r16 | qf | sf | final
    leg: Mapped[int] = mapped_column(Integer, default=1)
    seed: Mapped[int] = mapped_column(Integer, default=0)
    home_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state: Mapped[dict] = mapped_column(JSON, default=dict)       # kadro goruntusu (devre arasi icin)
    halftime: Mapped[dict] = mapped_column(JSON, default=dict)    # {"home": {...}, "away": {...}} devre arasi girdileri


class Standing(Base):
    __tablename__ = "standings"
    id: Mapped[int] = mapped_column(primary_key=True)
    league_id: Mapped[int] = mapped_column(ForeignKey("leagues.id"), index=True)
    season: Mapped[int] = mapped_column(Integer, default=1)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"))
    played: Mapped[int] = mapped_column(Integer, default=0)
    won: Mapped[int] = mapped_column(Integer, default=0)
    drawn: Mapped[int] = mapped_column(Integer, default=0)
    lost: Mapped[int] = mapped_column(Integer, default=0)
    goals_for: Mapped[int] = mapped_column(Integer, default=0)
    goals_against: Mapped[int] = mapped_column(Integer, default=0)
    points: Mapped[int] = mapped_column(Integer, default=0)


class DeviceToken(Base):
    __tablename__ = "device_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token: Mapped[str] = mapped_column(String(512), unique=True)
    platform: Mapped[str] = mapped_column(String(16), default="android")


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)
    sent: Mapped[bool] = mapped_column(Boolean, default=False)   # FCM/APNs gonderimi sonraki is paketinde


class Youth(Base):
    """Akademi genci (ilk kadroda sayilmaz; maas yok). 17-19 yasta terfi ettirilir, 20'de serbest kalir."""
    __tablename__ = "youth"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    name: Mapped[str] = mapped_column(String(64))
    age: Mapped[int] = mapped_column(Integer, default=16)
    position: Mapped[str] = mapped_column(String(4))
    abilities: Mapped[dict] = mapped_column(JSON)
    personality: Mapped[dict] = mapped_column(JSON)
    potential: Mapped[int] = mapped_column(Integer)
    traits: Mapped[list] = mapped_column(JSON, default=list)
    info: Mapped[int] = mapped_column(Integer, default=40)             # bilgi puani 0-100 (potansiyel araligini daraltir)


class Coach(Base):
    """Teknik direktor (kullanici) kariyeri: hesaba bagli, kulup degisse de kalir (belge bolum 13)."""
    __tablename__ = "coaches"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    td_points: Mapped[int] = mapped_column(Integer, default=0)
    license: Mapped[str] = mapped_column(String(4), default="")          # "" | C | B | A | PRO
    license_dates: Mapped[dict] = mapped_column(JSON, default=dict)
    attr_points: Mapped[dict] = mapped_column(JSON, default=dict)        # ozellik -> biriken puan
    philosophy: Mapped[str] = mapped_column(String(12), default="balanced")
    tutorial_done: Mapped[bool] = mapped_column(Boolean, default=False)
    goals_done: Mapped[int] = mapped_column(Integer, default=0)
    seasons_full: Mapped[int] = mapped_column(Integer, default=0)
    board_trust: Mapped[int] = mapped_column(Integer, default=50)
    req_count: Mapped[int] = mapped_column(Integer, default=0)           # bu sezon uretilen talep
    free_declines: Mapped[int] = mapped_column(Integer, default=1)       # bu sezon cezasiz ret hakki
    since_req: Mapped[int] = mapped_column(Integer, default=0)           # son talepten beri oynanan mac


class CoachGoal(Base):
    __tablename__ = "coach_goals"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    season: Mapped[int] = mapped_column(Integer)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    target: Mapped[int] = mapped_column(Integer)
    points: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(8), default="active")     # active | done | failed
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class BoardRequest(Base):
    __tablename__ = "board_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    season: Mapped[int] = mapped_column(Integer)
    matches_left: Mapped[int] = mapped_column(Integer)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    points: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(8), default="active")     # active | done | failed | declined


class CoachLog(Base):
    __tablename__ = "coach_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    source: Mapped[str] = mapped_column(String(16))                      # tutorial | goal | request | move
    points: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(String(120), default="")
    match_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class GameState(Base):
    """Tek kisilik (cevrimdisi) mod: sanal saat ve oyun bilgileri."""
    __tablename__ = "game_state"
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)


class PlayerSeason(Base):
    """Oyuncunun sezon/kulup bazli istatistigi (yalniz insan kuluplerinin maclarinda tutulur)."""
    __tablename__ = "player_seasons"
    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(Integer, index=True)
    season: Mapped[int] = mapped_column(Integer)
    club_id: Mapped[int] = mapped_column(Integer)
    club_name: Mapped[str] = mapped_column(String(64))
    apps: Mapped[int] = mapped_column(Integer, default=0)
    goals: Mapped[int] = mapped_column(Integer, default=0)
    assists: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (UniqueConstraint("player_id", "season", "club_id"),)


class ClubInfra(Base):
    """Kulup tesisleri (seviye 1-5). Akademi seviyesi Club.academy_level'da kalir."""
    __tablename__ = "club_infra"
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), primary_key=True)
    training: Mapped[int] = mapped_column(Integer, default=1)
    medical: Mapped[int] = mapped_column(Integer, default=1)
    stadium: Mapped[int] = mapped_column(Integer, default=1)


class Staff(Base):
    """Kurmay: kulup basina rol basina bir kisi. kalite 1-20."""
    __tablename__ = "staff"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    role: Mapped[str] = mapped_column(String(12))
    name: Mapped[str] = mapped_column(String(64))
    quality: Mapped[int] = mapped_column(Integer)
    wage: Mapped[float] = mapped_column(Float)
    __table_args__ = (UniqueConstraint("club_id", "role"),)


class ClubEvent(Base):
    """Dinamik olay (karar karti). status: pending | resolved | expired. Gecmis = cozulen/suresi dolan satirlar."""
    __tablename__ = "club_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    key: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(10), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    season: Mapped[int] = mapped_column(Integer, default=1)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    choice: Mapped[str | None] = mapped_column(String(24), nullable=True)
    result: Mapped[str | None] = mapped_column(String(300), nullable=True)


class ClubMeta(Base):
    """Kulube bagli ek degiskenler (belge bolum 11/14): taraftar metrikleri, bilet fiyati, kaptan. Satir yoksa varsayilan 50/50/50."""
    __tablename__ = "club_meta"
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), primary_key=True)
    captain_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ticket: Mapped[str] = mapped_column(String(8), default="normal")      # low | normal | high
    fan_sat: Mapped[float] = mapped_column(Float, default=50.0)           # memnuniyet 0-100 (hizli degisir)
    fan_loyalty: Mapped[float] = mapped_column(Float, default=50.0)       # sadakat 0-100 (yavas degisir)
    fan_interest: Mapped[float] = mapped_column(Float, default=50.0)      # ilgi 0-100


class ChatMessage(Base):
    """Lig sohbeti (yalniz cevrim ici mod)."""
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    league_id: Mapped[int] = mapped_column(ForeignKey("leagues.id"), index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    club_name: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(String(200))
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class ChatReport(Base):
    __tablename__ = "chat_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("chat_messages.id"), index=True)
    reporter_id: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)
    __table_args__ = (UniqueConstraint("message_id", "reporter_id"),)


class PlayerDiscipline(Base):
    """Oyuncu disiplin durumu: birikmis sari kart ve kalan ceza maci (yalniz kart gorenler icin satir olusur)."""
    __tablename__ = "player_discipline"
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), primary_key=True)
    yellows: Mapped[int] = mapped_column(Integer, default=0)
    ban: Mapped[int] = mapped_column(Integer, default=0)


class BoardGoal(Base):
    """Yonetim kurulu sezon hedefi: ligi hedef sirada ya da daha iyi bitir. status: active | done | failed."""
    __tablename__ = "board_goals"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    season: Mapped[int] = mapped_column(Integer)
    target_rank: Mapped[int] = mapped_column(Integer)
    reward: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(8), default="active")
    __table_args__ = (UniqueConstraint("club_id", "season"),)


class ClubLoan(Base):
    """Banka/yonetim kredisi. Her lig macinda taksit kasadan dusulur."""
    __tablename__ = "club_loans"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    principal: Mapped[float] = mapped_column(Float)
    remaining: Mapped[float] = mapped_column(Float)          # faiz dahil kalan borc
    per_match: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(8), default="active")   # active | paid
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class PlayerLoan(Base):
    """Kiralik oyuncu (yapay zeka kulubunden): sezon sonunda sahibine doner."""
    __tablename__ = "player_loans"
    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), index=True)
    owner_club_id: Mapped[int] = mapped_column(Integer)
    to_club_id: Mapped[int] = mapped_column(Integer, index=True)
    season: Mapped[int] = mapped_column(Integer)
    fee: Mapped[float] = mapped_column(Float, default=0.0)
    orig_wage: Mapped[float] = mapped_column(Float, default=0.0)
    orig_until: Mapped[int] = mapped_column(Integer, default=0)
    orig_role: Mapped[str] = mapped_column(String(10), default="core")
    status: Mapped[str] = mapped_column(String(8), default="active")    # active | returned


class PlayerPromise(Base):
    """Oyuncuya verilen oynama sozu: sonraki `left` lig macinda en az `target` kez ilk 11'de."""
    __tablename__ = "player_promises"
    id: Mapped[int] = mapped_column(primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), index=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    season: Mapped[int] = mapped_column(Integer)
    target: Mapped[int] = mapped_column(Integer)
    left: Mapped[int] = mapped_column(Integer)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(8), default="active")    # active | kept | broken


class ScoutReport(Base):
    __tablename__ = "scout_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    player_id: Mapped[int] = mapped_column(Integer, index=True)
    season: Mapped[int] = mapped_column(Integer)
    pot_lo: Mapped[int] = mapped_column(Integer)
    pot_hi: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("club_id", "player_id"),)


class Negotiation(Base):
    """Serbest oyuncu pazarligi: sezon basina oyuncu basina tur sayaci."""
    __tablename__ = "negotiations"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    player_id: Mapped[int] = mapped_column(Integer, index=True)
    season: Mapped[int] = mapped_column(Integer)
    rounds: Mapped[int] = mapped_column(Integer, default=0)
    insults: Mapped[int] = mapped_column(Integer, default=0)
    last_ask: Mapped[float] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(8), default="open")     # open | signed | walked
    __table_args__ = (UniqueConstraint("club_id", "player_id", "season"),)


class DirectMessage(Base):
    """Oyuncular arasi ozel mesaj (yalniz cevrim ici, ayni lig)."""
    __tablename__ = "direct_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    from_user: Mapped[int] = mapped_column(Integer, index=True)
    to_user: Mapped[int] = mapped_column(Integer, index=True)
    text: Mapped[str] = mapped_column(String(300))
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class DmBlock(Base):
    __tablename__ = "dm_blocks"
    id: Mapped[int] = mapped_column(primary_key=True)
    blocker: Mapped[int] = mapped_column(Integer, index=True)
    blocked: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("blocker", "blocked"),)


class TradeOffer(Base):
    """Iki insan kulup arasi takas teklifi: teklifi veren `give_id` oyuncusunu (opsiyonel) ve `cash` verir, `want_id` oyuncusunu ister."""
    __tablename__ = "trade_offers"
    id: Mapped[int] = mapped_column(primary_key=True)
    from_club: Mapped[int] = mapped_column(Integer, index=True)
    to_club: Mapped[int] = mapped_column(Integer, index=True)
    give_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    want_id: Mapped[int] = mapped_column(Integer)
    cash: Mapped[float] = mapped_column(Float, default=0.0)
    season: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="pending")   # pending | accepted | declined | cancelled | expired
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class PlayerMatchRating(Base):
    """Insan kuluplerinin oyuncularinin mac puani ve hareket istatistikleri (bkz. rating.py)."""
    __tablename__ = "player_match_ratings"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(Integer, index=True)
    player_id: Mapped[int] = mapped_column(Integer, index=True)
    club_id: Mapped[int] = mapped_column(Integer)
    season: Mapped[int] = mapped_column(Integer)
    rating: Mapped[float] = mapped_column(Float)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (UniqueConstraint("match_id", "player_id", name="uq_pmr_match_player"),)


class TacticProfile(Base):
    """Kayitli taktik profilleri (kulup basina 3 yuva): dizilis, ilk 11, roller, stil, talimatlar, on komutlar."""
    __tablename__ = "tactic_profiles"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(Integer, index=True)
    slot: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(24))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (UniqueConstraint("club_id", "slot", name="uq_tactic_profile_slot"),)


class TeamInstruction(Base):
    """Takim talimatlari (-1/0/+1): tempo, pres, savunma hatti, pas yaklasimi (bkz. tactics.team_effects)."""
    __tablename__ = "team_instructions"
    club_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tempo: Mapped[int] = mapped_column(Integer, default=0)
    press: Mapped[int] = mapped_column(Integer, default=0)
    line: Mapped[int] = mapped_column(Integer, default=0)
    passing: Mapped[int] = mapped_column(Integer, default=0)


class TransferRecord(Base):
    """Insan kulupleri icin transfer gecmisi (satin alma, satis, serbest, kiralik, takas, fesih)."""
    __tablename__ = "transfer_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    season: Mapped[int] = mapped_column(Integer, default=1)
    kind: Mapped[str] = mapped_column(String(16))        # buy|sell|free|loan|trade_in|trade_out|release
    player_id: Mapped[int] = mapped_column(Integer, default=0)
    player_name: Mapped[str] = mapped_column(String(64), default="")
    position: Mapped[str] = mapped_column(String(4), default="")
    age: Mapped[int] = mapped_column(Integer, default=0)
    other: Mapped[str] = mapped_column(String(64), default="")
    fee: Mapped[float] = mapped_column(Float, default=0.0)   # +gelir / -gider degil; kind'a gore mutlak tutar
    wage: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class FinanceEntry(Base):
    """Insan kuluplerinin kasa hareketleri defteri (her bakiye degisimi bir satir; kategori finance.tag ile belirlenir)."""
    __tablename__ = "finance_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    season: Mapped[int] = mapped_column(Integer, default=1)
    category: Mapped[str] = mapped_column(String(16), default="other")
    amount: Mapped[float] = mapped_column(Float, default=0.0)          # +gelir / -gider
    balance_after: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class TrainingPlan(Base):
    """Antrenman yuku (kulup basina): light | normal | heavy. Odak Club.training_focus'ta kalir."""
    __tablename__ = "training_plans"
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), primary_key=True)
    intensity: Mapped[str] = mapped_column(String(8), default="normal")


class PlayerDevLog(Base):
    """Sezon sonu gelisim gecmisi (insan kulupleri): oyuncu basina once/sonra genel guc ve degisen yetenekler."""
    __tablename__ = "player_dev_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    player_id: Mapped[int] = mapped_column(Integer, index=True)
    season: Mapped[int] = mapped_column(Integer, default=1)
    age: Mapped[int] = mapped_column(Integer, default=0)
    ovr_before: Mapped[float] = mapped_column(Float, default=0.0)
    ovr_after: Mapped[float] = mapped_column(Float, default=0.0)
    changes: Mapped[dict] = mapped_column(JSON, default=dict)


class SponsorDeal(Base):
    """Secilen sponsor anlasmasi (insan kulubu). Yoksa varsayilan puan-bazli sponsor formulu gecerli."""
    __tablename__ = "sponsor_deals"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(8), default="fixed")
    season_from: Mapped[int] = mapped_column(Integer, default=1)
    seasons: Mapped[int] = mapped_column(Integer, default=1)
    fixed: Mapped[float] = mapped_column(Float, default=1.0)       # mac basi carpan (taban sponsor payina gore)
    win: Mapped[float] = mapped_column(Float, default=0.0)         # galibiyet basi prim carpani


class LeagueStat(Base):
    """Lig ici oyuncu istatistigi: TUM lig maclari (yapay zeka kuluplerinin maclari dahil). Anahtar: lig + sezon + oyuncu."""
    __tablename__ = "league_stats"
    id: Mapped[int] = mapped_column(primary_key=True)
    league_id: Mapped[int] = mapped_column(Integer, index=True)
    season: Mapped[int] = mapped_column(Integer)
    player_id: Mapped[int] = mapped_column(Integer)
    player_name: Mapped[str] = mapped_column(String(64))
    position: Mapped[str] = mapped_column(String(3), default="MID")
    club_id: Mapped[int] = mapped_column(Integer)
    club_name: Mapped[str] = mapped_column(String(64))
    apps: Mapped[int] = mapped_column(Integer, default=0)
    goals: Mapped[int] = mapped_column(Integer, default=0)
    assists: Mapped[int] = mapped_column(Integer, default=0)
    saves: Mapped[int] = mapped_column(Integer, default=0)
    clean_sheets: Mapped[int] = mapped_column(Integer, default=0)
    yellow: Mapped[int] = mapped_column(Integer, default=0)
    red: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (UniqueConstraint("league_id", "season", "player_id", name="uq_league_stat"),)


class UserActivity(Base):
    """Son gorulme (online mod): pasif yonetici takibi. Mevcut tablolara sutun eklenmez; yeni tablo."""
    __tablename__ = "user_activity"
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class ChatMute(Base):
    """Yonetici susturmasi: sohbet ve ozel mesaj yazma yasagi."""
    __tablename__ = "chat_mutes"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    until: Mapped[datetime] = mapped_column(DateTime)
    reason: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class Friendship(Base):
    """Arkadas listesi (tek yonlu takip): kullanici -> kulup."""
    __tablename__ = "friendships"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    club_id: Mapped[int] = mapped_column(Integer, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class FriendlyChallenge(Base):
    """Hazirlik maci meydan okumasi: pending -> accepted (mac olusur) | declined | cancelled | expired."""
    __tablename__ = "friendly_challenges"
    id: Mapped[int] = mapped_column(primary_key=True)
    from_club_id: Mapped[int] = mapped_column(Integer, index=True)
    to_club_id: Mapped[int] = mapped_column(Integer, index=True)
    status: Mapped[str] = mapped_column(String(10), default="pending")
    match_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class ChannelMessage(Base):
    """Genel sohbet ('g'), ittifak sohbeti ('a<id>') ve yonetici duyurulari ('ann')."""
    __tablename__ = "channel_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(12), index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    club_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    club_name: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(String(200))
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class Alliance(Base):
    __tablename__ = "alliances"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(24), unique=True)
    leader_club_id: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class AllianceMember(Base):
    __tablename__ = "alliance_members"
    id: Mapped[int] = mapped_column(primary_key=True)
    alliance_id: Mapped[int] = mapped_column(Integer, index=True)
    club_id: Mapped[int] = mapped_column(Integer, unique=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class UserTournament(Base):
    """Kullanici turnuvasi: tek maclik eleme (4/8/16 takim), hazirlik maci kurallariyla oynanir."""
    __tablename__ = "user_tournaments"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(32))
    creator_club_id: Mapped[int] = mapped_column(Integer, index=True)
    size: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="open")   # open|running|done|cancelled
    round: Mapped[int] = mapped_column(Integer, default=0)
    champion_club_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class TournamentEntry(Base):
    __tablename__ = "tournament_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(Integer, index=True)
    club_id: Mapped[int] = mapped_column(Integer, index=True)
    out_round: Mapped[int | None] = mapped_column(Integer, nullable=True)   # elendigi tur


class TournamentFormat(Base):
    """Kullanici turnuvasi bicimi: yoksa 'knockout'; 'league' = herkes herkesle tek devre (ozel lig)."""
    __tablename__ = "tournament_formats"
    tournament_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fmt: Mapped[str] = mapped_column(String(10))


class TournamentMatch(Base):
    __tablename__ = "tournament_matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    tournament_id: Mapped[int] = mapped_column(Integer, index=True)
    match_id: Mapped[int] = mapped_column(Integer, unique=True)
    round: Mapped[int] = mapped_column(Integer)
    winner_club_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PlayerLook(Base):
    """Oyuncu görünüm kaydı (türetilmiş özellikler + istem + isteğe bağlı fotoğraf adresi)."""
    __tablename__ = "player_looks"
    player_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    look: Mapped[dict] = mapped_column(JSON)
    prompt: Mapped[str] = mapped_column(String(600), default="")
    photo: Mapped[str | None] = mapped_column(String(300), nullable=True)


class PlayerVisual(Base):
    """Oyuncu görsel varlık kaydı: sprite atlas / 3B model manifesti (üretim hattı dolduruldukça). Boşsa istemci yerleşik çizim kullanır."""
    __tablename__ = "player_visuals"
    player_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    visual_version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft | approved
    manifest: Mapped[dict] = mapped_column(JSON, default=dict)  # {"base": url, "kits": {...}, "anims": {...}, "model3d": url}


class RewardClaim(Base):
    """Alinan odul kaydi (gunluk giris, gorev, basarim). (kulup, anahtar, donem) benzersiz: iki kez alinamaz."""
    __tablename__ = "reward_claims"
    id: Mapped[int] = mapped_column(primary_key=True)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), index=True)
    key: Mapped[str] = mapped_column(String(24))
    period: Mapped[str] = mapped_column(String(24))
    amount: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)
    __table_args__ = (UniqueConstraint("club_id", "key", "period"),)


class Watch(Base):
    """Izleme listesi: kulubun takip ettigi (baska kulupteki/serbest) oyuncular."""
    __tablename__ = "watchlist"
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), primary_key=True)
    player_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=clock.now)


class ClubStyle(Base):
    """Kulup ozel arma/forma gorunumu (ucretsiz kisisellestirme). Yoksa kulup adindan turetilen varsayilan gecerli."""
    __tablename__ = "club_styles"
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id"), primary_key=True)
    hue1: Mapped[int] = mapped_column(Integer, default=0)       # birincil renk tonu 0-359
    hue2: Mapped[int] = mapped_column(Integer, default=0)       # ikincil renk tonu 0-359
    pattern: Mapped[int] = mapped_column(Integer, default=0)    # forma deseni 0-2
    crest: Mapped[int] = mapped_column(Integer, default=0)      # arma bicimi 0-3
