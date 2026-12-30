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

Yerel full pytest: 179 passed, 0 failed, 0 skipped (3 deprecation uyarısı, 153.13 s); PostgreSQL 17.12 + Redis 6.2.14; migration 0001–0005 upgrade/downgrade/upgrade başarılı. Frontend 21/21 test, typecheck/build başarılı. Son kısıt sorgusu ve test değişiklikleri 41/41 odaklı test ile doğrulandı. Docker yerel ortamda mevcut değil; aşağıdaki uzak CI Compose kanıtı ile doğrulandı.

## Açık kabul kapıları

- Image vulnerability scan, sahaya özel yetki-sır ve yedek saklama/geri yükleme politikası.
- Gerçek pilot veri/UAT/operatör onayı ve saha güvenlik testi. CI sentetik verisi gerçek fabrika kanıtı değildir.
- Çok süreçli uygulama SLO metriği henüz süreçler arası birleşik veri kaynağı değildir; sahada çoklu API process açmadan birleşik ölçüm şarttır.
- R3 performans kapısı ayrı, gerçek veriye geçiş ve yayın izni verilmemiştir.

### Uzak CI 52744236843

Backend test/lint/typecheck/migration/demo ve frontend test/audit/build işleri geçti; backend ve frontend container imajları da build edildi. Gerçek Compose readiness (DB+Redis TLS), API/worker rol ve Redis auth kontrolleri geçti. CI host Python 3.14 HTTPS istemcisi CA sertifikasında keyUsage olmadığından devam akışını reddetti. CA ve leaf sertifikalarının X.509 uzantıları düzeltilip `openssl verify -x509_strict -purpose sslserver` doğrulaması zorunlu kılındı; yerel hostname ile katı zincir doğrulaması geçti. Sertifika denetimi gevşetilmedi. Yeni CI koşusuyla kapanış doğrulandı (aşağıda).


### Nihai teknik CI kabulü — 52745118906 (50ecf67)

[GitHub Actions kanıtı](https://github.com/KvkkYusuf/production-optimizier-/actions/runs/52745118906): **3/3 iş başarılı**. Backend 180/180, üç deprecation uyarısı, Ruff ve Mypy (93 kaynak dosyası), Alembic round-trip, dört adımlı demo provası; frontend 22/22, typecheck/build. Her iki bağımlılık denetimi bilinen açık bulmadı. İmaj vulnerability scan ile eşdeğer değildir.

Gerçek izole CI Compose: üç katı X.509 sertifika doğrulaması; production readiness DB/Redis TLS; role provisioning ve migration; API DDL/audit yetki kısıtları, Redis TLS/auth, worker en az ayrıcalık; worker kapalı iken HTTPS enqueue, restart sonrasında taslak, yetkili insan onay/aktivasyon. pg_dump/pg_restore: 35 tablo ve tüm satır sayıları eşleşti, `0005_paging_indexes`, 125001 bayt dump, 5,228 s. Tam tatbikat başarılı. Veri sentetik, gerçek fabrika veya dış erişim yok.

**Karar:** R2 teknik CI/yerel kabul kapıları geçti; saha güvenliği, imaj taraması, gerçek veri/operatör kabulü ve R3 büyüme SLO ayrı açık kapılardır. Canlıya alınmadı.
