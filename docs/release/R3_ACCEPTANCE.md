# R3 — performans ve ölçekleme kabulü (30.12.2026)

## Uygulanan değişiklikler

- Sipariş, makine, plan, atama ve ana veri geçmişi listeleri sınırlandırıldı. Sayfalar kararlı tie-breaker, tenant/site filtresi, `X-Next-Offset` ve yeni `0005_paging_indexes` migration'ıyla döner. Ana veri özetinde sipariş başına son 20 geçmiş kaydı alınır.
- UI sayfalama, aktif planın görünürlüğü, tesis değişirken eski istek sonuçlarının engellenmesi ve Gantt'ta 14 gün / 20 makine / 100 tablo satırı pencereleri. Optimizasyon seçimi sayfalar arasında korunur; yeniden denemede aynı payload için aynı idempotency anahtarı.
- Teknik giriş bütçesi (fabrika kapasitesi varsayımı değil): en fazla 90 gün, 500 sipariş / aktif satır, 2.000 operasyon ve routing satırı, 200 aktif makine; en fazla 100.000 operasyon-makine üst sınırı/kapabilite. Limit aşılırsa açıklayıcı 422; eksik veri gizlenmez.
- SLO testi gerçek loopback HTTP + PostgreSQL/Redis ile kimlik doğrulanmış ayrı hesaplar kullanır. API işlem süresi `Server-Timing` ile ölçülür; istemci dahil sonuçlar ayrıca saklanır. Hedefler aynen korundu.

## Ölçümler

Ortam: Python 3.12.16, PostgreSQL 17.12, Redis 6.2.14, 9 görünen CPU, 4 Uvicorn süreçli **geliştirme modu** sentetik lab; süreç başına pool 5, overflow 7. Dört gerçek API worker RSS toplamı ~702 MB (yük sonrası). PostgreSQL ve istemci aynı yalıtılmış hostta; üretim TLS ve tüm endpoint'ler için genelleme değildir. Her okuma 100 satır, ilk/orta/derin offset. 10 senkron okuma ve iki yeni sipariş yazma/kullanıcı; gerçek Redis kabul cevabı, sonra iptal. Arama/çözüm süresi ayrı testlerle sınırlı. Süreler ms.

| Profil | Okuma p50/p95/p99 API | Yazma p50/p95/p99 API | Okuma p95 toplam | Yazma p95 toplam | Submit | Hata | Kabul |
|---|---|---|---:|---:|---:|---:|---|
| 10k, 1 tesis, 10 kullanıcı | 26,35 / 220,46 / 402,37 | 19,64 / 69,36 / 71,70 | 360,11 | 122,94 | 356,43 | 0/120 | GEÇTİ |
| 100k, 5 tesis, 50 kullanıcı | 459,57 / 1398,24 / 1681,26 | 448,94 / 929,35 / 1152,70 | 1730,44 | 1187,52 | 253,47 | 0/600 | **GEÇMEDİ** |

Hedef: okuma p95 500 ms, yazma p95 700 ms, submit 1000 ms. Pilot 73,18 okuma/s ve 14,64 yazma/s; büyüme 47,10 okuma/s ve 9,42 yazma/s (her ikisi karışık trafik). EXPLAIN ANALYZE derin sayfa 3,75 ms / 34,18 ms (10k/100k, yük sonrası tek prob; eşzamanlı sorgu p95 değil). 1 süreç önceki koşuda büyüme toplam p95 2079,21/1647,85 ms, 4 süreç ilk denemede 1190,44/805,54 ms; performans ölçümü ortam yüküne duyarlı. Hedefleri geçmeyen tekrarlar saklandı.

## Kabul kararı

- Pilot sentetik yük kapısı GEÇTİ; büyüme kapısı AÇIK. 50 eşzamanlı kullanıcıda hata yok ancak standart okuma ve yazma gecikmesi kabul edilmez.
- 179 backend testi, 21 frontend testi, migration round-trip, gerçek Redis ve ayrı roller, Ruff/Mypy/TypeScript/build kontrolleri yerelde geçti; son küçük sınır ve timing değişiklikleri 41/41 focused ve son CI 180/180 ile geçti. 100k sonuçları gerçek fabrika verisi değildir.
- Bir sonraki performans işi: ayrılmış yük üreticisi ve izole eşdeğer staging hostu, DB/pool/thread profili ve süreçler arası birleşik metrikler, daha yoğun yazma ve karma endpoint trafiği, keyset sayfalama (derin offset), browser Core Web Vitals, stres kırılma noktası ve pilot aylık erişilebilirlik. Önce ölç, sonra hedefi değiştirmeden tekrar doğrula.
- Gerçek fabrika verisiyle UAT, sahada kabul, container vulnerability scan ve dağıtım için ayrı onay gerekir. Canlıya alınmadı.

## Son odaklı ve tarayıcı doğrulaması

- Yeni sınır/timing/tenant/recovery testleri dahil 41/41 odaklı backend testi; 49,70 s, 1 deprecation uyarısı. Önceki tam 179 testin üstüne ayrı tur; sayılar toplanmaz.
- 4 frontend dosyasında 22/22 test. Yeni Gantt testi 25 makine ve 201 atama ile 20 makine, 14 günlük pencere ve 100 tablo satırı; sonraki pencerelere erişimi doğrular.
- Üretim JS bundle + gerçek Chromium, geliştirme modundaki gerçek API/PG/Redis ve bağımsız worker; sentetik 30 sipariş, login → enqueue → draft → Gantt/table → yönetici onay/aktivasyon, 0 sayfa exception. İlk yerel preview yanlış Origin nedeniyle 403 verdi; doğru açık izinle test tekrarlandı (CSRF Origin koruması korunmuştur).
- Tek desktop laboratuvar gözlemi: LCP 792 ms, CLS 0, optimize tab geçişi 86,74 ms. PerformanceObserver'da en uzun gözlenen event 240 ms; bu, alan INP/p75 ölçümü değildir ve 200 ms hedefini geçtiğine dair kanıt yoktur. Mobil/field ve tekrarlı browser p75 açık.
- Deneysel projection/ORM azaltımı büyüme profilinde 1 okuma hatası ve daha kötü gecikme gösterdi; eşzamanlı frontend testi de ortamı etkileyebileceğinden sebep kesinleştirilmedi. Deney geri alındı, doğrulanmış branch kodu korundu.

### Ek kapasite denemesi (8 süreç, ayrı sentetik lab)

Aynı kaynak kod, 8 API process, süreç başına pool 2/overflow 4, yaklaşık 1381 MB worker RSS toplamı. 10k/10 kullanıcı API read/write p95 **103,99/119,79 ms**, E2E 156,12/167,91 ms, submit 95,53 ms. 100k/50 kullanıcı API read/write p95 **843,82/1106,18 ms**, E2E 1144,26/1395,24 ms, submit 307,48 ms, 0/600 hata, EXPLAIN tek prob 8,97 ms. Büyüme profili yine kabul dışı. Üretim ayarını değiştirmedik; süreç sayısı artırımı tek başına çözüm değil.

Nihai CI [52745118906](https://github.com/KvkkYusuf/production-optimizier-/actions/runs/52745118906) 3/3 iş başarılı, 180 backend ve 22 frontend test geçti; gerçek Compose backup/restore ve restart başarılı. CI işlevsel doğrulama büyüme SLO'sunu geçilmiş saymaz. R3 performans kapısı AÇIK.

## R3.1 — performans ve güvenlik iyileştirmeleri (30.12.2026)

- Sipariş sayfalarında önce dar, kararlı indeks sayfası, ardından yalnız sonuç sayfasında açık alan projeksiyonu; mevcut offset ve tenant/site/RBAC semantiği korunur. Token çözümlemesi password hash'i yüklemez.
- Sipariş GET/POST aynı senkron worker içinde auth, iş ve oturum yönetimi; DTO doğrulaması sonrası tek JSON serileştirme; DB checkout yanıt gönderilmeden kapanır. ASGI-native header/metrics middleware; request loglarında ham URL ve parametre yok.
- Üretim girişinde Redis atomik 5 kimlik+IP / 20 IP / 20 hesap rezervasyonu (300 s), başarı ile quota sıfırlanmaz; TLS seçeneklerinin boş/çakışan değerleri reddedilir. Optimizasyon idempotency anahtarı kullanıcı + site kapsamındadır.
- Proxy, dışarıdan gelen X-Forwarded-For zincirini aktarmak yerine gerçek eş IP'yi kullanır. Nginx erişim logu query/path içermez, Uvicorn ham access log kapalı. Nginx 1.30.9 stable Alpine güncellemesi.
- CI dört imajı (backend/worker, frontend proxy, PostgreSQL, Redis) Trivy ile tarar. CRITICAL ve düzeltilebilir HIGH bloke; düzeltmesi olmayan HIGH raporlanır ve yayın öncesi ayrı incelenir; rapor/scan hatası başarısızlıktır. Gerçek taramanın sonucu CI'da teyit edilmeden temiz denmez.

Aynı laboratuvarda yeni ölçüm: eski kod thread istemcisi ile 100k p95 API read/write 1389,45/1165,54 ms, E2E 1804,30/1398,60 ms; ilk optimizasyon 917,39/932,65 ms, E2E 1218,22/1064,70 ms, 0/600 hata; 180,05 → 170,11 ms submit. Hedef 500/700/1000 ms aynen korunuyor; ilk optimizasyon büyüme kapısını geçmedi. Son projeksiyon ve aynı iş yükünde ayrı async istemci karşılaştırması aşağıdadır.

Odaklı 35/35 test, Ruff ve Mypy başarılı. Tam test ve ikinci imaj taraması sonuçları bekleniyor. Main birleştirilmedi, yayınlama yapılmadı.

### Nihai kodun dört süreçli karşılaştırması

| Profil (100k/5 tesis/50 kullanıcı) | API read p95 | API write p95 | E2E read/write p95 | Submit | Hata |
|---|---:|---:|---:|---:|---:|
| Önceki kod, thread istemci | 1389,45 | 1165,54 | 1804,30 / 1398,60 | 180,05 | 0/600 |
| R3.1, thread istemci | 874,29 | 821,50 | 1121,30 / 944,31 | 136,30 | 0/600 |
| Önceki kod, async istemci | 1383,71 | 1591,06 | 1574,16 / 1827,73 | 143,47 | 0/600 |
| R3.1, async istemci | 1207,92 | 895,59 | 1430,70 / 1144,88 | 342,69 | 0/600 |

Aynı thread profili: read p95 %37,1, write %29,5 iyileşti; 39,12 → 68,13 read/s (karma trafik). Async istemci de gerçek 50 ayrı cookie/CSRF oturumu, 10 okuma + 2 yazma/kullanıcı ve aynı offsetleri kullanır, eşikler değişmedi. Her iki istemciyle 100k SLO halen açık. 10k final thread API 264,37/118,28; E2E 403,11/191,21; submit 504,30; tüm hedefler geçti. Pool parametreleri artık ölçülebilir; üretim ayarı değiştirilmedi.

### İmaj güvenliği ilk tarama ve giderme

GitHub Actions [52820760832](https://github.com/KvkkYusuf/production-optimizier-/actions/runs/52820760832): Trivy dört imajda bloklayıcı kayıt saptadı. Backend 1 düzeltilebilir HIGH (setuptools), 53 düzeltmesi listelenmemiş HIGH; proxy 9 HIGH; Redis 13 HIGH; PostgreSQL 33 kayıt (1 CRITICAL, 32 HIGH; Alpine paketleri ve Go binary). Paket-bulgu sayısı benzersiz CVE sayısı değildir. Kapı bunları engelledi.
- Backend setuptools 84.2.1; nginx/Redis/PostgreSQL Alpine güvenlik güncellemeleri build esnasında; PostgreSQL 17 upstream entrypoint'inde eski gosu yerine Alpine imzalı su-exec ile aynı postgres kullanıcıya yetki düşürme, build ve CI doğrulaması. Compose ve imaj tarama matrisi aynı yeni data-service Dockerfile'larını kullanır, major sürümler/volume/TLS ayarları korunur. Nginx erişim logundan IP de çıkarıldı.
- Yeni taramada kalan düzeltilmemiş HIGH'lar ve runtime uyumluluğu gerçek CI ile teyit edilmeli. Açıklar maskelenmedi. Gerçek production volume üzerinde değişiklik yok.

### İkinci tarama ve izlenen backend paket izi

[CI 52821269073](https://github.com/KvkkYusuf/production-optimizier-/actions/runs/52821269073) PostgreSQL, Redis ve proxy yeniden tarama: 0 bloklayıcı, 0 unfixed HIGH. Backend raporunda doğrudan kurulu setuptools 84.2.1 yanında pip'in gömülü SBOM'unda setuptools 70.3.0 (CVE-2025-47273) bulundu; gate bunu doğru şekilde blokladı. Uygulama paket kurulumu ve pip check tamamlandıktan sonra runtime imajından pip kaldırılıyor (build zamanı kurulum korunur, runtime'a paket yüklenmez). Tarama istisnası/ignore eklenmedi. 53 düzeltilmemiş Debian HIGH kaydı ayrıca takip edilir; yayın öncesi risk değerlendirmesi ve aynı taranmış imaj digestlerinin onayı gerekir.

İlk tam yerel testte 187 geçti, 1 başarısız: lab'da DATABASE_URL verilmişken test demo modunu bekliyordu. Demo health testinde dev modu ve DB URL yokluğu açıkça izole edildi; health 3/3 tekrar geçti. Tüm paket uygun ortamla yeniden çalışıyor.

## R3.1 nihai tekrar ve karar (30.12.2026)

Tüm denemelerin iki profilli p50/p95/p99 sonuçları, hata sayıları, throughput, submit ve mevcutsa RSS: [R3_1_BENCHMARK_RESULTS.json](R3_1_BENCHMARK_RESULTS.json). 10 tam koşu (her koşu 10k/10 kullanıcı + 100k/50 kullanıcı); başarısız denemeler dahil.

| 100k/5 tesis/50 kullanıcı; thread istemci | API read p95 | API write p95 | E2E read/write p95 | Submit | Hata |
|---|---:|---:|---:|---:|---:|
| 4 süreç, 3 pool + 0 overflow | 909,29 | 1058,22 | 1039,95 / 1123,75 | 100,29 | 1/600 |
| 6 süreç, 2 pool + 0 overflow | 646,60 | 607,13 | 913,37 / 870,32 | 263,68 | 0/600 |
| 8 süreç, 2 pool + 0 overflow | 501,35 | 319,22 | 748,74 / 410,37 | 528,74 | 0/600 |
| 6 süreç, 2 pool + 0 overflow, deneysel uvloop/httptools | 609,45 | 578,91 | 821,64 / 703,12 | 276,91 | 0/600 |
| 8 süreç, 2 pool + 0 overflow (tekrar) | 614,98 | 526,17 | 765,09 / 599,48 | 86,20 | 0/600 |

En iyi 8 süreç koşusunda önceki 4 süreç/thread tabanına göre p95 read %63,9 ve write %72,6 daha düşük; read 113,74/s (önceki 39,12/s). Bu kapasite + kod karşılaştırmasıdır, yalnız kod kazancı değildir. Aynı 4 süreçte kod kazancı %37,1/%29,5. 8 sürecin API+supervisor RSS toplamı ~1495 MiB (4 süreç son kod ~774 MiB), 16 azami DB bağlantısı. 8 süreçte hedef read 500 ms: ilk deneme 1,35 ms üzeri, tekrar 114,98 ms üzeri. İki deneme de büyüme SLO'yu **GEÇMEDİ**; her ikisinde write 700 ms ve submit 1000 ms geçti; 10k 8 süreç denemeleri tüm API/E2E hedeflerini geçti. Dört süreç dar havuz denemesinde bir hatanın nedeni tekil istek izi olmadığından kesinleştirilemedi; bu ayar seçilmedi. Deneysel native HTTP bağımlılıkları yalnız lab'da kuruldu, kaynak/üretim imajına eklenmedi. Üretim çalışma süreci/pool varsayılanları değiştirilmedi.

### Nihai gerçek CI ve imaj taraması

Runtime commit [57350e6f](https://github.com/KvkkYusuf/production-optimizier-/commit/57350e6f87f483c3abb3e4d7fdc31162e1491d23), [Actions 52821798549](https://github.com/KvkkYusuf/production-optimizier-/actions/runs/52821798549): **7/7 iş başarılı**.
- Yerel full 188 passed/0 failed/0 skipped, 3 deprecation uyarısı; CI 188 passed/3 uyarı, Ruff, Mypy 94 kaynak dosya, migration round-trip, pip-audit (bilinen açık yok) ve demo 4/4. Frontend 22/22, TS/build ve npm audit 0 açık.
- Yeni hardened PostgreSQL/Redis/proxy/backend imajları gerçek Trivy taramasında **0 CRITICAL ve 0 düzeltilebilir HIGH**. PG/Redis/proxy ayrıca 0 unfixed HIGH; backend Debian 13.8 üzerinde 53 unfixed HIGH paket-bulgu kaydı (16 farklı CVE, 21 paket; util-linux, libc, sqlite, ncurses, dpkg, systemd, vb.). Tarama istisnası yok; güncelleme sürümü olmadığı için risk incelemesi ve takip açık. Backend runtime pip kaldırılması sonrası eski vendored setuptools bulgusu yok.
- İzole production-like Compose: sertifika/hostname doğrulamalı PostgreSQL/Redis TLS, auth, en az ayrıcalıklı rollerde DDL ve audit redleri, HTTPS enqueue, worker restart, draft ve insan onay/aktivasyonu, yedekten dönüş 35 tablo / 125029 B / 4,494 s. Gerçek fabrika veya dış erişim yok.
- CI başarısı saha kabulü anlamına gelmez. R3 büyüme read p95 açık, E2E p95 read 500 ms hedefi de açık. Ayrılmış yük üreticisi + staging donanımı, DB wait-event/pool profili, derin liste için keyset, tekrarlı browser INP/field p75 ve birleştirilmiş süreç metrikleri için ayrı kapasite kabulü. Gerçek saha verisi/operasyon UAT ve üstteki unfixed HIGH risk değerlendirmesi gerekir. Main ve canlı ortam değiştirilmedi.
