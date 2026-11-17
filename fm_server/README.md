# FM 2027 Online - sunucu (Asama 1 / M1)

Hizli baslangic: Windows'ta `baslat.bat`, Mac/Linux'ta `./baslat.sh` (kurulum + sunucu + zamanlayici + tarayici). Tarayicida http://127.0.0.1:8000

Elle kurulum (Python 3.11+):

    python -m venv .venv
    .venv\Scripts\activate        (Windows)   |   source .venv/bin/activate (Mac/Linux)
    pip install -r requirements.txt
    set FM_SECRET_KEY=en-az-32-karakterlik-gizli-bir-deger     (Mac/Linux: export ...)
    uvicorn app.main:app --reload

Tarayicida http://127.0.0.1:8000/docs -> tum uc noktalari deneyebilirsin.
Testler: python -m pytest -q   (21 test)

Akis: POST /auth/register -> POST /club (bolge TR veya EN) -> GET /club/squad, /club/bonds,
GET/PUT /club/lineup, GET /league/{id}/standings, /league/{id}/fixtures.
Veritabani: varsayilan SQLite (fm.db). Uretimde FM_DATABASE_URL ile PostgreSQL.

## M2: mac motoru
Mac uretimi (gelistirme icin, X-Admin-Key basligi gerekir; varsayilan "dev-admin", FM_ADMIN_KEY ile degisir):
  POST /admin/matches/{id}/half1      1. devreyi uretir (durum: halftime)
  PUT  /matches/{id}/halftime         oyuncu devre arasi: stil (attack/balanced/defend), formasyon, en fazla 3 degisiklik
  POST /admin/matches/{id}/half2      2. devreyi uretir, puan durumu/kondisyon/sakatlik/bag guncellenir
  POST /admin/leagues/{lid}/rounds/{r}/run   bir haftanin tum maclarini ard arda oynatir (test icin)
  GET  /matches/{id}/events/{1|2}     devre olay dosyasi (2D oynatici icin: 15 faz, 3 anahtar kare, 22 oyuncu konumu)
Olay dosyalari FM_STORAGE_DIR (varsayilan ./storage) altina yazilir.
Not: roller, ruh/ozguven ve on komutlarin tamami henuz motorda kismi; bkz. belge bolum 14.

## M4: zamanlayici ve sezon gecisi
Surekli calisan surec (30 sn'de bir): python -m app.worker
- Maca 15 dk kala kadro kilitlenir (son kayitli dizilim, yoksa otomatik), "match_soon" bildirimi yazilir.
- Mac saatinde 1. devre uretilir; devre arasi 3 dk sonra 2. devre (sunucu kapali kaldiysa kacan isler yetisir).
- Lig bitince 2. ve 3. play-off maci, hepsi bitince sezon gecisi: sampiyon + play-off kazanani yukselir,
  son 4 duser (ilk sezon korumali kulup dusmez), en alt seviyede dusen yapay zeka takimlari yenisiyle degisir,
  yas atlar, yeni fikstur ve puan durumu. Bildirimler GET /notifications (FCM gonderimi sonraki is paketinde).
Test icin: POST /admin/tick?now=2026-12-01T20:00:00 (X-Admin-Key gerekir).

## Push bildirimleri (FCM)
- Istemci giriş sonrası `POST /me/device {"token": "...", "platform": "android|ios"}`; çıkışta `DELETE /me/device?token=...`.
- Worker her 30 sn'de bekleyen bildirimleri gönderir (`app/push.py`). Elle: `POST /admin/push`.
- Gerçek gönderim için Firebase konsolundan servis hesabı JSON'u indirip: `FM_FCM_SERVICE_ACCOUNT=/yol/sa.json` (proje kimliği JSON'dan okunur).
  Ayar yoksa "kuru çalışma": bildirimler gönderilmiş sayılır, gerçek push gitmez.
- Android'de `match` adlı bildirim kanalı oluşturulmalı. Veri alanı: `kind`, `match_id` (ekran yönlendirme için).

## Ekonomi ve transfer (M5)
- `GET /club/finance`, `GET /club/contracts`, `POST /club/players/{id}/renew|release`
- `GET /market/listings`, `GET /market/free-agents`, `POST /market/list`, `DELETE /market/listings/{id}`, `POST /market/listings/{id}/bid`, `POST /market/free-agents/{id}/sign`
- Pencere yalnızca ligler "ready" iken açık; ilanlar worker tick'inde kapanır. Ayarlar: `config.ECON`, `config.MARKET`.

## Gelişim ve akademi (M6)
- `GET /club/academy`, `POST /club/academy/upgrade`, `POST /club/academy/{id}/promote`, `PUT /club/training {"focus": "balanced|technical|physical|mental"}`
- Gelişim sezon geçişinde çalışır (`app/development.py`, ayarlar `config.DEV`). Not: şema değişti, geliştirme veritabanını (fm.db) silip yeniden oluştur.

## Kıta turnuvaları (M7)
- `GET /continental` (kendi bölgenin KŞL/KL tabloları, maçlar, kulübün durumu). Mantık: `app/continental.py`, ayarlar `config.CONT`.
- Sezon geçişinde üst lig sıralamasından otomatik kurulur; dış ülke takımları gizli `EXT` bölgesinde. Şema değişti: `fm.db` silinip yeniden oluşturulmalı.

## Taktik ve teknik direktör (M8)
- `PUT /club/lineup` artık `style` (pressing|possession|counter|defensive) ve `instructions` ({oyuncu_id: balanced|attack|defend|press}) alır; `GET /club/tactics` rol/stil uyumu ve asinalık verir.
- `GET /coach`, `POST /coach/goals`, `GET /coach/goals/catalogue`, `POST /coach/tutorial/complete`, `PUT /coach/philosophy`, `POST /coach/requests/{id}/decline`.
- Mantık: `app/tactics.py`, `app/coach.py`; ayarlar `config.TACT`, `config.COACH`, `config.GOALS`. Şema değişti: `fm.db` silinip yeniden oluşturulmalı.

## Test istemcisi (tarayıcı)
`/` adresi: ana, kadro, dizilim (stil ve oyuncu talimatları dahil), lig, maç, **Daha** (pazar, akademi, taktik, teknik direktör, kıta turnuvaları), test paneli.


## Üretim / yayın hazırlığı
- Ayarlar: `.env.example`; `FM_ENV=prod` iken zayıf anahtar/SQLite reddedilir. `/healthz`, `/privacy`, `/delete-account`, `DELETE /me` (şifreyle hesap silme; kulüp yapay zekâya devredilir).
- Şema: Alembic (`alembic upgrade head`); dev'de `FM_AUTO_CREATE=1` (varsayılan) tabloları kendisi açar.
- Dağıtım: `docker compose up -d --build` -> `docs/DEPLOY.md`. Google Play: `docs/PLAY_HAZIRLIK.md`.
- Testler hem SQLite hem PostgreSQL'de koşar (`FM_DATABASE_URL=postgresql+psycopg://...`).

## Tek kişilik / çevrimdışı mod
`FM_MODE=offline` ile `/sp/*` uçları açılır; telefonda Pyodide ile yerel çalışır (`docs/OFFLINE.md`, `tools/build_offline.py`, `offline/`).
