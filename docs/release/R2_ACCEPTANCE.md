# R2 — yayın güvenliği ve güvenilirlik (30.12.2026)

Temel: R1 RC1, GitHub geliştirme dalı `feat/r1-release-hardening`, commit `62ea789625f0a2bd2c313b703e53a6991be6cbe8`. RC1 GitHub Actions [52700928666](https://github.com/KvkkYusuf/production-optimizier-/actions/runs/52700928666) backend, frontend, imaj build kontrolleri geçti.

## Kod ve doğrulama

- PostgreSQL optimizasyon denemeleri atomik işçi claim ve deneme numarasıyla fence edilir; eski işçi yeni denemenin sonucunu yazamaz. İptal, yetki kaybı ve değişen snapshot güvenli biçimde ele alınır.
- Broker teslim başarısızlığı kalıcı kayıt + 503; aynı idempotency anahtarıyla yeniden teslim ve tenant/site kontrollü, sınırlı ops reclaim/redrive. Kullanıcı onayı olmaksızın taslak aktif olmaz.
- Production login/import/optimizer kotaları ortak Redis Lua atomik rezervasyonu ile süreçler arasında uygulanır; Redis yoksa 503. Sağlık kontrolü hem TLS'li DB hem Redis'i doğrular.
- Migration, API ve worker için ayrı en az ayrıcalıklı DB hesapları; migration DDL görevi runtime'dan ayrılır. API audit log ekleyebilir ama silemez; worker emirleri değiştiremez. DB yöneticisi yalnız açık provizyon adımında kullanılır. Yeni boş izole DB gereklidir.
- Backup/restore tatbikatı önceden var olan hedef DB'yi reddeder; yalnız bu çalışma tarafından oluşturulan hedef temizlenir. İzole CI Compose testi gerçek TLS, Redis kimlik doğrulama, kuyruk yeniden başlatma, taslak→insan onayı→aktivasyon ve gerçek backup/restore denetimi içerir.
- Proxy varsayılan yalnız loopback; TLS sertifika ve sırlara erişim ayrılmıştır. Canlı dağıtım komutu çalıştırılmadı.

Yerel ayrı rol çalışması (PostgreSQL 17.12): migration rolüyle upgrade, API rolüyle sentetik seed ve HTTP giriş/iş oluşturma, worker rolüyle taslak, manager rolüyle onay/aktivasyon; DDL ve audit silme hakları reddedildi. **Başarılı.**

Yerel full pytest: 179 passed, 0 failed, 0 skipped (3 deprecation uyarısı, 153.13 s); PostgreSQL 17.12 + Redis 6.2.14; migration 0001–0005 upgrade/downgrade/upgrade başarılı. Frontend 21/21 test, typecheck/build başarılı. Son kısıt sorgusu ve test değişiklikleri 41/41 odaklı test ile doğrulandı. Docker bu ortamda mevcut değil; yeni CI Compose sonucu nihai kabulde izlenmelidir.

## Açık kabul kapıları

- Gerçek Docker/Redis 7 TLS + backup restore CI sonucu, image vulnerability scan, sahaya özel yetki-sır ve yedek saklama/geri yükleme politikası.
- Gerçek pilot veri/UAT/operatör onayı ve saha güvenlik testi. CI sentetik verisi gerçek fabrika kanıtı değildir.
- Çok süreçli uygulama SLO metriği henüz süreçler arası birleşik veri kaynağı değildir; sahada çoklu API process açmadan birleşik ölçüm şarttır.
- R3 performans kapısı ayrı, gerçek veriye geçiş ve yayın izni verilmemiştir.

### Uzak CI 52744236843

Backend test/lint/typecheck/migration/demo ve frontend test/audit/build işleri geçti; backend ve frontend container imajları da build edildi. Gerçek Compose readiness (DB+Redis TLS), API/worker rol ve Redis auth kontrolleri geçti. CI host Python 3.14 HTTPS istemcisi CA sertifikasında keyUsage olmadığından devam akışını reddetti. CA ve leaf sertifikalarının X.509 uzantıları düzeltilip `openssl verify -x509_strict -purpose sslserver` doğrulaması zorunlu kılındı; yerel hostname ile katı zincir doğrulaması geçti. Sertifika denetimi gevşetilmedi. Yeni CI koşusu worker restart ve backup/restore kapanışını doğrulamalı.
