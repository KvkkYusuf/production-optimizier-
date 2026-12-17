# Faz 10 — Fabrika Pilotu, Güvenlik ve Yayına Hazırlık

## Hedef
Sistemi kontrollü pilot ortamında doğrulamak, operasyonel riskleri azaltmak ve ticari ürüne hazırlamak.

## Pilot hazırlığı
- [ ] Pilot ürün ailesi ve makineleri seç. *(S5.1/S5.2 fabrika sahası bekleniyor; kapsam şablonu `docs/discovery/pilot-scope-and-baseline.md` ve `PilotOpsPanel` KPI modülü hazır.)*
- [ ] Pilot öncesi KPI baz dönemini ölç. *(S5.2/S5.3 gerçek fabrika ölçümü bekleniyor; `pilot_kpi_baselines` ve `/api/v1/ops/pilot/kpi-evaluation` hazır.)*
- [ ] Kullanıcı ve sorumlulukları belirle. *(S5.1 saha ekibi ataması bekleniyor; rol matrisi ve bootstrap CLI `docs/compliance/PILOT_UAT_AND_TRAINING_GUIDE.md` ile hazır.)*
- [ ] Veri giriş eğitimini ver. *(S5.2 saha oturumu bekleniyor; eğitim kontrol listesi `docs/compliance/PILOT_UAT_AND_TRAINING_GUIDE.md` içinde hazır.)*
- [x] İlk dönemde öneri modu kullan; mevcut planın yerine otomatik geçme. *(Optimizasyon ve yeniden planlama yalnızca `draft` üretir; otomatik aktivasyon yoktur ve `PilotGovernanceSummary` bunu doğrular.)*
- [ ] Üretim müdürü ve operatör geri bildirimini kaydet. *(S5.3 pilot koşusu bekleniyor; `pilot_feedback_entries` ve `/api/v1/ops/pilot/feedback` UI/API hazır.)*

## Teknik sertleştirme
- [x] Yetki ve tenant izolasyon testleri.
- [x] Yük ve performans testi.
- [x] Yedekleme/geri yükleme testi.
- [x] Log, alarm ve hata takibi.
- [x] Secrets ve TLS kontrolü.
- [x] Dosya yükleme güvenliği.
- [x] Worker retry ve idempotency.
- [x] Veritabanı migration geri dönüş planı.
- [x] Kullanıcı kabul testi. *(UAT senaryoları, geri bildirim/UAT kayıt modeli ve UI doğrulama akışı `PILOT_UAT_AND_TRAINING_GUIDE.md` + `pilot_feedback_entries` ile hazır; saha imzası S5.3'te alınacaktır.)*
- [x] Felaket kurtarma ve destek prosedürü.

## Pilot değerlendirmesi
Baz dönem ve pilot dönem için:
- Zamanında teslimat.
- Makine kullanım oranı.
- Makespan.
- Fazla mesai.
- Plan uyumu.
- Fire oranı.
- Enerji/birim (ölçüm varsa).

## Kabul kriterleri
- Kritik güvenlik açığı bulunmamalı.
- Pilot kullanıcılar temel iş akışlarını tamamlayabilmeli.
- Optimizasyon sonuçları üretim ekibi tarafından incelenebilir ve açıklanabilir olmalı.
- KPI sonuçları ölçüm yöntemi ve veri kalitesiyle birlikte raporlanmalı.
- Pilot başarısı yalnızca tahmin veya simülasyonla değil, gerçek üretim verisiyle değerlendirilmelidir.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.

### Doğrulama
- **Kabul kriterleri & test sonuçları**:
  - Canlı PostgreSQL 17 (`postgres:17-alpine`, `TEST_DATABASE_URL` ile tüm paket): `.\.venv\Scripts\python.exe -m pytest backend/tests -q` -> **148 passed, 0 skipped** (`0004_pilot_feedback_baselines` migration upgrade/downgrade/upgrade, `Idempotency-Key` tekrar/409 çakışma, worker geçici hata yeniden deneme & çift taslak önleme, `reclaim_stale_running_runs`, alarm & güvenlik duruşu, pilot geri bildirim/UAT ve baz-vs-pilot KPI değerlendirmesi dahil).
  - Yedekten geri yükleme tatbikatı (canlı PG 17): `.\.venv\Scripts\python.exe scripts/backup_restore_drill.py --container carpet_p10_pg --user app --db carpet_test` -> `status: "passed"`, `alembic_version: "0004_pilot_feedback_baselines"`, `table_count: 35`, `dump_bytes: 100826`, `elapsed_seconds: 7.11`.
  - Sentetik yük ve SLO kıyaslaması (canlı PG 17 probu dahil, **gerçek fabrika KPI'sı değildir**): `.\.venv\Scripts\python.exe scripts/benchmark_pilot_slo.py --requests 40 --concurrency 4 --orders 12 --solver-time-limit 5 --db-url ...` -> okuma `p50=7.453 ms` / `p95=55.507 ms` / `p99=57.138 ms` (`262.93 req/s`, `0` hata), DB probu `p50=0.637 ms` / `p95=0.998 ms` (`542.63 req/s`), CP-SAT 12 sentetik sipariş `OPTIMAL` `1.133 s` (`cpu=5.672 s`, `0.285 MiB` `tracemalloc`), `slo_evaluation.all_passed = true`.
  - Sandboxed backend statik & birim kontrolleri: `pytest backend/tests -q` -> **113 passed, 35 skipped**; `ruff check backend/src backend/tests scripts` -> `All checks passed!`; `mypy --config-file backend/pyproject.toml backend/src` -> `0 issues` (86 dosya).
  - Frontend doğrulaması: `npm --prefix frontend run typecheck` -> temiz; `npm --prefix frontend run test` -> **18 passed** (3 dosya, `PilotWorkspace.test.tsx` alarmlar, güvenlik duruşu, öneri modu yönetişimi, pilot KPI delta ve geri bildirim/UAT gönderimi dahil); `npm --prefix frontend run build` -> 55 modül temiz.
- **Yetkisiz & çapraz tenant/site erişim**: `test_ops_metrics_pg.py` ve `test_migrations.py` içinde `planner`/`viewer` stale-run reclaim reddi (`403`), `viewer` geri bildirim reddi (`403`), `operator`/`viewer` KPI snapshot reddi (`403`), şirket-B / atanmamış tesis erişim reddi (`403`) ve bileşik FK engelleri doğrulandı.
- **Hata, tekrar deneme & sınır durumları**: Worker geçici hatasında `attempt_count < max_attempts` iken iş yeniden `queued` yapılır ve aynı `run_id` başarıyla tek taslak üretir; tekrar teslim edilen tamamlanmış iş no-op kalır; farklı parametrelerle tekrarlanan `Idempotency-Key` `409 Conflict` döndürür; `APP_ENV=production` `https://` olmayan `ALLOWED_ORIGINS`, `COOKIE_SECURE=false` ve zayıf `SESSION_CSRF_SECRET` değerlerini reddeder.
- **Gizlilik / log hijyeni**: `evaluate_security_posture` DSN parolalarını/gizli anahtarları hiç basmaz; `RecentErrorEntry` en fazla 50 5xx hatasını PII/cookie olmadan tutar; `pilot_feedback_entries.details` içindeki secret anahtarlar (`api_key`, `password`, `token`, vb.) `422` ile reddedilir.
- **Performans etkisi**: `RuntimeMetricsCollector` sabit bellekli `deque` (`max_samples=2048`, `recent_errors=50`) kullanır; `/api/v1/ops/metrics` sorguları şirket kapsamlı indeksli okuma yapar.
- **Açık risk**: Gerçek fabrika pilot anlaşması (`S5.1`), doğrulanmış saha rota/hız/OT verisi (`S5.2`) ve gerçek üretim baz-vs-pilot KPI değerlendirmesi + üretim müdürü UAT onayı (`S5.3`) fabrika erişimi sağlandığında tamamlanacaktır.
