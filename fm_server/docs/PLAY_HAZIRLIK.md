# Google Play hazırlık paketi

## A. Hesap ve kapalı test kuralı (resmi Play yardım sayfalarından doğrulandı)
- 13 Kasım 2023'ten sonra açılan **kişisel** geliştirici hesaplarında üretime çıkmadan önce: kapalı testte **en az 12 test kullanıcısı, 14 gün boyunca kesintisiz kayıtlı** olmalı; sonra Play Console'da "Üretime başvur".
- Kuruluş (organizasyon) hesabı bu şarttan muaf olabilir; kişisel hesapsa planı aşağıdaki gibi yap.

### Kapalı test planı (14 gün)
1. Gün −7…0: 15–20 aday bul (arkadaş, aile, iş yeri, forum). Kapalı test kanalı için e-posta listesi/Google Grubu oluştur; hepsini ekle (12 kişinin çıkmamasi icin fazlasi lazim).
2. Gün 0: AAB'yi kapalı test kanalına yükle, katılım bağlantısını gönder, herkesten bağlantıdan **katılıp indirmesini** iste.
3. Gün 1–14: Testçiler **kayıtlı kalmalı** (çıkarsa sayaç bozulur). Haftada 1 duyuru: "bu hafta şunu dene". Geri bildirim formu (Google Form).
4. Gün 14+: Play Console panosunda "12 test kullanıcısı / 14 gün" tamamlandığını gör → "Üretime başvur" formu (test geri bildirimi, neler değişti sorulur; dürüst yaz).
5. İnceleme birkaç gün sürer.

## B. Mağaza kaydı kontrol listesi
- [ ] Uygulama paketi **AAB** (Flutter: `flutter build appbundle`), Play App Signing açık
- [ ] Uygulama adı, kısa (80) ve uzun (4000) açıklama TR + EN
- [ ] Simge 512×512, öne çıkan görsel 1024×500, en az 2 telefon ekran görüntüsü
- [ ] İçerik derecelendirme anketi (spor simülasyonu; şiddet/kumar yok → düşük yaş sınırı). **Gerçek para / loot box yok** (ilk sürüm ücretsiz).
- [ ] Hedef kitle: 13+ (çocuklara yönelik değil)
- [ ] Gizlilik politikası URL: `https://ALAN-ADIN/privacy`
- [ ] **Hesap silme URL (web)**: `https://ALAN-ADIN/delete-account`; uygulama içinde de "Hesabı sil" düğmesi olmalı (Flutter'da `DELETE /me` ile)
- [ ] Test hesabı: inceleme ekibi için hazır e-posta/şifre (Uygulama erişimi bölümüne yaz)
- [ ] Veri güvenliği formu (aşağıda)
- [ ] Reklam kimliği: kullanılmıyor → "Hayır"
- [ ] İletişim e-postası herkese açık görünür

## C. Veri güvenliği formu — önerilen cevaplar
| Soru | Cevap |
|---|---|
| Veri topluyor musunuz? | Evet |
| Veri paylaşıyor musunuz (3. taraf)? | Hayır (FCM, hizmet sağlayıcı sayılır; sadece bildirim kodu) |
| Aktarım sırasında şifreleme | Evet (HTTPS) |
| Kullanıcı veri silme talep edebilir | Evet — uygulama içi + web bağlantısı |
| Toplanan: E-posta adresi | Hesap yönetimi, uygulama işlevi; zorunlu |
| Toplanan: Kullanıcı kimlikleri (hesap kimliği) | Uygulama işlevi |
| Toplanan: Cihaz/diğer kimlikler (FCM token) | Uygulama işlevi (bildirim) |
| Toplanan: Uygulama etkinliği (oyun verisi: kulüp, maç) | Uygulama işlevi |
| Konum, kişi, dosya, ödeme, sağlık | Toplanmıyor |
| İsteğe bağlı mı? | Hepsi hesap için zorunlu |
Not: Silme sonrası istisna (kulüp/maç kayıtları kimliksiz kalır; yedekler ≤30 gün) gizlilik politikasında yazılı.

## D. Mağaza metni taslağı (TR)
**Kısa:** Kulübünü kur, kadroyu uyumla, lig piramidinde yüksel — yıldızlar değil takım kimyası kazanır.
**Uzun:** Gerçek zamanlı maçlar (Salı/Cuma/Pazar akşamı), ikili uyum sistemi, taktik ve rol seçimi, akademi, transfer müzayedeleri, kıta turnuvaları ve teknik direktör kariyeri. İlk sürüm tamamen ücretsiz.

## E. Yayın öncesi kapalı beta başarı ölçütleri
- Maç sonuçlarının zamanında oynanması (worker günlüğü), bildirim ulaşma oranı, çökme yok, ilk gün sonra geri dönen oyuncu oranı.
