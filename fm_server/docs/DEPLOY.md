# Sunucu kurulum rehberi (FM 2027 Online)

## 1. Ne gerekir
- Bir Linux sunucu (VPS): kapalı beta için 2 vCPU / 2–4 GB RAM yeter (ör. Hetzner, DigitalOcean, Contabo). Yaklaşık 5–10 €/ay.
- Bir alan adı (ör. oyun.sizinadiniz.com) ve A kaydı → sunucunun IP'si. Google Play HTTPS ister; Caddy sertifikayı otomatik alır.
- Docker + Docker Compose (`curl -fsSL https://get.docker.com | sh`).

## 2. Kurulum
```bash
unzip fm_server.zip && cd fm_server
cp .env.example .env && nano .env      # DOMAIN, POSTGRES_PASSWORD, FM_SECRET_KEY, FM_ADMIN_KEY, FM_CONTACT_EMAIL doldur
docker compose up -d --build
curl https://ALAN-ADIN/healthz         # {"ok":true,"env":"prod"}
```
- `migrate` servisi her açılışta `alembic upgrade head` çalıştırır (tablolar otomatik oluşur/güncellenir).
- `FM_ENV=prod` iken varsayılan/zayıf anahtar veya SQLite ile sunucu **açılmaz** (bilerek).
- `worker` servisi **tek kopya** çalışmalı (maç motoru/zamanlayıcı).

## 3. Push bildirimi (FCM)
Firebase Console → Proje ayarları → Hizmet hesapları → "Yeni özel anahtar" → JSON'u sunucuda storage hacmine koy
(`docker compose cp fcm.json worker:/srv/storage/fcm-service-account.json`; api'de de aynı hacim), `.env` içinde `FM_FCM_PROJECT_ID` yaz, `docker compose up -d`.

## 4. Yedek ve güncelleme
- Yedek (günlük cron): `docker compose exec -T db pg_dump -U fm fm | gzip > /yedek/fm-$(date +%F).sql.gz` (30 günden eskiyi sil; gizlilik politikasındaki 30 gün sözüyle uyumlu).
- Güncelleme: yeni kodu aç → `docker compose up -d --build` (migrate otomatik).
- Şema değişince geliştirmede: `FM_DATABASE_URL=... alembic revision --autogenerate -m "açıklama"` → `alembic upgrade head`.

## 5. Güvenlik listesi
- Güvenlik duvarı: yalnız 22, 80, 443 açık (Postgres dışarı açılmaz; compose zaten yayınlamaz).
- `.env` dosyasını depoya/zip'e koyma; `chmod 600 .env`.
- Giriş hız sınırı tek süreç içindedir (api tek kopya iken geçerli).
- Admin uçları (`/admin/*`) `X-Admin-Key` ister; anahtarı kimseyle paylaşma.

## 6. Test edilenler (bu ortamda)
- Tüm test paketi gerçek PostgreSQL 16 üzerinde geçti (SQLite'ta görünmeyen 3 hata bu yolla bulunup düzeltildi).
- `alembic upgrade head` hem SQLite hem PostgreSQL'de çalışır, `alembic check` "yeni işlem yok" der.
- Docker imajı bu ortamda **derlenemedi** (Docker servisi yok); ilk `docker compose up` sunucunda ilk gerçek deneme olacak — hata çıkarsa çıktıyı bana yapıştır.
