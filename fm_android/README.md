# FM 2027 – Android paketi (çevrimdışı tek kişilik)

`www/` = çevrimdışı oyun (Pyodide + oyun motoru, ~25 MB). Capacitor bunu Android uygulamasına sarar. İnternet gerekmez.

## Yol A – Android Studio (bilgisayarında)
1. Android Studio kur (içinde JDK 17 ve SDK gelir). Node.js 20 kur.
2. Bu klasörde: `npm install` → `npx cap sync android`
3. `npx cap open android` (Android Studio açılır; ilk Gradle senkronu birkaç dakika sürer)
4. Telefonu USB hata ayıklamayla bağla → ▶ Run. Ya da Build → Build APK(s).
5. Yayın için: Build → Generate Signed Bundle (AAB). **Anahtar dosyasını (keystore) yedekle**, kaybedersen uygulamayı güncelleyemezsin.

## Yol B – Android Studio olmadan
Klasörü bir GitHub deposuna yükle; `.github/workflows/android.yml` APK'yı bulutta derler (Actions → Artifacts → app-debug.apk). Telefona indirip kurarsın ("bilinmeyen kaynak" izni gerekir).

## Kimlik / ad
`capacitor.config.json` → `appId` (örn. com.sahin.fm2027 yap; Play'de bir kez seçilir, sonra değişmez), `appName`.

## Oyun dosyalarını güncelleme
Sunucu kodu değişince: `python tools/build_offline.py --pyodide <pyodide> --out www` (fm_server içinden), sonra `npx cap sync android`.
