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
