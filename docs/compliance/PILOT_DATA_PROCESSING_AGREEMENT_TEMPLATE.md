# Pilot Veri İşleme Sözleşmesi (DPA) Taslağı

> [!IMPORTANT]
> Bu belge teknik kapsamı tanımlayan bir sözleşme taslağıdır. Pilot fabrika ile imzalanmadan önce şirket hukuk müşaviri tarafından 6698 sayılı KVKK (ve ilgiliyse GDPR) çerçevesinde gözden geçirilmelidir.

## 1. Taraflar ve Konu
- **Veri Sorumlusu (Müşteri / Pilot Fabrika)**: `[Şirket Unvanı]`, `[Vergi No / Adres]`
- **Veri İşleyen (Hizmet Sağlayıcı)**: `[Sağlayıcı Unvanı]`, `[Adres]`
- **Konu ve Amaç**: Halı üretim planlama, kapasite çizelgeleme, CSV/XLSX veri içe aktarma ve öneri bazlı yeniden planlama pilotunun yürütülmesi.

## 2. İşlenen Veri Kategorileri ve Sınırlar
- **Kullanıcı Kimlik ve Yetki Verileri**: Kurumsal e-posta, ad-soyad, rol, tesis yetkisi.
- **Üretim ve Sipariş Verileri**: Ürün tanımları, makine yetkinlikleri, vardiyalar, duruş kayıtları, müşteri adı (ticari unvan) ve sipariş teslim tarihleri.
- **Kapsam Dışı Tutulan Veriler**: Özel nitelikli kişisel veriler, T.C. kimlik numarası, şahsi iletişim bilgileri ve ödeme/finans verileri sisteme girilmez.
- **OT/IT Sınırı**: Platform pilot aşamasında ve tüm MVP boyunca makine PLC/SCADA hatlarına **yazma/kontrol komutu göndermez**; yalnızca öneri (decision-support) çıktısı üretir.

## 3. Veri Yerleşimi ve Barındırma Modeli
Taraflar pilot başında aşağıdaki modellerden birini yazılı olarak seçer:
- `[ ]` **Tesis İçi (On-Premises Docker)**: Fabrika sunucusu üzerinde yalıtılmış Docker ağı; dış internete veri çıkışı yok.
- `[ ]` **Adanmış Tek Kiracılı / İzole Bulut (`TR / AB Bölgesi`)**: TLS şifreli aktarım, şifreli disk/yedekleme ve şirket/tesis bazlı mantıksal izolasyon.

## 4. Veri İşleyenin Teknik ve İdari Yükümlülükleri
- Parolalar Argon2id, oturum token'ları SHA-256 özet olarak saklanır; `HttpOnly` + `Secure` + `SameSite` çerezler ve CSRF koruması uygulanır.
- Şirket (`company_id`) ve tesis (`site_id`) izolasyonu veritabanı kısıtları ve sunucu taraflı RBAC ile zorlanır.
- CSV/XLSX içe aktarmalarda boyut/satır sınırları, makro/dış bağlantı engeli ve formül enjeksiyonu doğrulaması uygulanır.
- Gizli anahtarlar (secrets) kaynak kodda tutulmaz; log ve `audit_logs` kayıtları parola/token bilgilerini otomatik redakte eder.
- Veri işleyen, verileri üçüncü taraf LLM/reklam servislerine eğitim veya analiz amacıyla aktarmaz; optimizasyon motoru tamamen deterministiktir.

## 5. Alt İşleyiciler ve Güvenlik İhlali Bildirimi
- Barındırma veya yedekleme için alt işleyici kullanılacaksa veri sorumlusuna önceden yazılı bildirim yapılır ve onay alınır.
- Olası bir kişisel veri veya güvenlik ihlali tespit edildiğinde veri işleyen en geç **72 saat** içinde veri sorumlusuna olay kapsamı, etkilenen kayıtlar ve alınan önlemleri yazılı olarak bildirir; denetim kayıtlarını kanıt olarak korur.

## 6. Pilot Sonu Veri İadesi ve İmhası
Pilot süresi sonunda müşteri canlı kullanıma geçmezse, yazılı talepten itibaren en geç **15 iş günü** içinde tüm şirket verileri müşteriye teslim edilir; birincil veritabanı kayıtları anonimleştirilir veya silinir ve yedek saklama döngüsü sonunda kalıcı olarak imha edilir.

## 7. İmza Bloğu
- **Veri Sorumlusu Yetkilisi**: Ad-Soyad: `....................` | Unvan: `....................` | Tarih / İmza: `....................`
- **Veri İşleyen Yetkilisi**: Ad-Soyad: `....................` | Unvan: `....................` | Tarih / İmza: `....................`
