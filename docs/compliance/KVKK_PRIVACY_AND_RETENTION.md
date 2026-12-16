# KVKK Gizlilik, Veri Minimizasyonu ve Saklama Politikası

Bu belge 6698 sayılı Kişisel Verilerin Korunması Kanunu (KVKK) ilkeleri doğrultusunda halı üretim planlama karar destek platformunun kişisel veri işleme sınırlarını, minimizasyon kurallarını ve saklama/anonimleştirme prosedürlerini tanımlar.

## 1. Rol Ayrımı
- **Veri Sorumlusu**: Pilot anlaşmayı imzalayan halı üretim şirketi (fabrika işletmesi). Kullanıcı hesaplarını, tesis yetkilerini ve müşteri sipariş verilerini iş amacına göre belirler.
- **Veri İşleyen**: Planlama ve optimizasyon yazılımı sağlayıcısı (sistem yalnızca veri sorumlusunun talimatı ve pilot sözleşmesi kapsamında çalışır).

## 2. Veri Minimizasyonu Envanteri

| Tablo / Alan | İçerik | Tutulma Gerekçesi | Saklanmayan / Yasaklı Veriler |
|---|---|---|---|
| `users` (`email`, `full_name`, `role`) | Kurumsal kimlik ve rol | Kimlik doğrulama, RBAC, plan onay izi | TCKN, ev adresi, şahsi telefon, maaş/bordro verisi tutulmaz |
| `users.password_hash` | Argon2id özeti | Parola doğrulama | Açık parola hiçbir tabloda veya logda tutulmaz |
| `sessions` (`token_hash`) | SHA-256 oturum özeti | Sunucu taraflı oturum ve iptal | Ham oturum token'ı ve istemci sırrı saklanmaz |
| `orders.customer_name` | Müşteri adı / ticari unvan | Üretim önceliği ve termin takibi | Son kullanıcı tüketici verisi veya kart bilgisi tutulmaz |
| `audit_logs` (`old_values`, `new_values`) | İşlem özeti | Güvenlik ve FR-14 izlenebilirlik | `password`, `token`, `secret`, `authorization`, `cookie`, `api_key`, `credential` ve ham yükleme dosyası redakte edilir |

## 3. Saklama, Temizleme ve Anonimleştirme Takvimi

| Veri Grubu | Varsayılan Süre | Teknik Mekanizma | Uygulama Notu |
|---|---|---|---|
| Süresi dolmuş / iptal edilmiş oturumlar (`sessions`) | 30 gün | `audit/retention.py -> purge_expired_sessions()` | Yalnız ilgili şirkete ait süresi dolmuş/iptal kayıtlar silinir; aktif oturumlara ve diğer şirketlere dokunulmaz |
| Ayrılan veya silme talep eden kullanıcı (`users`) | Talep anında | `audit/retention.py -> anonymize_user_pii()` | `email` -> `anon-<id>@redacted.invalid`, `full_name` -> `Anonymized User`, `is_active=false`, aktif oturumlar iptal; eski kimlik `audit_logs`'a kopyalanmaz |
| Tamamlanmış/iptal sipariş müşteri adı (`orders.customer_name`) | Pilot sözleşmesi / arşiv süresi sonunda | `audit/retention.py -> anonymize_completed_order_customer()` | Üretim/planlama istatistiği bozulmadan `customer_name` -> `ANON-<id>`; açık/devam eden siparişlerde reddedilir |
| Yüklenen CSV/XLSX dosyaları (`import_jobs`) | İşlem anında bellek içi | `integrations/import_service.py` | Ham dosya diskte veya veritabanında tutulmaz; `audit_logs` yalnızca özet satır sayılarını kaydeder |
| Denetim kayıtları (`audit_logs`) | Sözleşme süresi + yasal iz | Append-only tablo + `audit/service.py` | Uygulama servisleri `audit_logs` üzerinde güncelleme veya silme sunmaz |

## 4. Geliştirme, Test ve Üretim Veri Ayrımı (`SEC §4`)
- Gerçek müşteri/fabrika verisi yalnızca onaylı pilot/üretim ortamında ve **Stage B (`S4.1`–`S4.5`)** tamamlandıktan sonra işlenir.
- Yerel geliştirme, satış demosu ve otomatik testlerde yalnızca `data/demo/` altındaki `verified=false` etiketli sentetik demo verisi kullanılır.
- Test veya hata ayıklama amaçlı üretim veritabanı kopyası alınacaksa kişisel veriler maskelenmeden/anonimleştirilmeden geliştirici bilgisayarına indirilemez.
