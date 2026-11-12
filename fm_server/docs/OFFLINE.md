# Tek kişilik / çevrimdışı mod

Aynı Python oyun motoru (maç, ekonomi, akademi, kıta turnuvası, taktik, teknik direktör) telefonda **Pyodide** (WebAssembly) ile yerel çalışır; internet ve sunucu gerekmez. Oyun saati sanaldır: **İlerle ▶** düğmesi sıradaki durağa kadar atlar (maç öncesi → devre arası → maç sonu → sezon sonu/transfer dönemi → yeni sezon). Kayıt, tarayıcı/WebView içinde IndexedDB'de saklanır.

## Sunucu tarafı (`FM_MODE=offline`)
- `/sp/status`, `/sp/new`, `/sp/resume`, `/sp/state`, `/sp/advance` uçları; sanal saat `GameState` tablosunda tutulur.
- Çevrimiçi modda bu uçlar 404 döner; ikisi aynı kod tabanıdır (denge ayarı tek yerde).

## Paketi üretme
```bash
# 1) Pyodide dağıtımı (~390 MB, yalnız derleme makinesinde gerekir)
curl -LO https://github.com/pyodide/pyodide/releases/download/0.27.7/pyodide-0.27.7.tar.bz2 && tar xjf pyodide-0.27.7.tar.bz2
# 2) çevrimdışı paket (~25 MB)
python tools/build_offline.py --pyodide pyodide/pyodide --out offline_web
# 3) denemek için
cd offline_web && python -m http.server 8000   # tarayıcıda http://localhost:8000
```
Hazır `offline_web` klasörü ayrıca zip olarak verilmiştir.

## Android'e paketleme (sonraki adım)
`file://` altında WebAssembly/fetch çalışmaz; uygulama içinden yerel `https://localhost` sunan bir kabuk gerekir: **Capacitor** (Android Studio ile) → `npm i @capacitor/core @capacitor/cli @capacitor/android`, `npx cap init`, `webDir: offline_web`, `npx cap add android`, `npx cap sync`, Android Studio'da AAB üret. Flutter istenirse `flutter_inappwebview` + yerel sunucu aynı işi görür; arayüz zaten HTML olduğu için Capacitor daha kısa yoldur.

## Bilinen sınırlar
- İlk açılış ~6 sn, yeni oyun ~3 sn, bir maç adımı ~4–8 sn (tüm liglerin o haftaki maçları oynanır; telefonda daha yavaş olabilir — sonra yalnız kullanıcının ligini oynatma optimizasyonu eklenebilir).
- Bildirim (FCM) çevrimdışı modda yok; yerel bildirim sonraki paket.
- Mevcut arayüz hâlâ "test istemcisi" kalitesinde; ürün arayüzü ayrı iş.
