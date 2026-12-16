# Pilot Hazırlık ve Yayın Kapısı Kontrol Listesi

Bu liste `.agents/rules/10-release-checklist.md`, `docs/04_SECURITY_BASELINE.md` (§4, §8) ve Stage B (`S4.1`–`S4.5`) doğrulama kanıtlarını izler. Yalnızca gerçekten çalıştırılan testler `[x]` olarak işaretlenir; saha ve canlı dağıtım maddeleri Stage C (`S5.1`–`S5.3`) kapsamındadır.

## Stage B — Teknik Hazırlık (Tamamlanan Kanıtlar)
- [x] **Kritik/yüksek zafiyet veya hijyen ihlali yok**: `backend/tests/test_security_hygiene.py` ile kaynak kodda özel anahtar, sabit DB parolası, `localStorage` token kullanımı ve PLC yazma yolu olmadığı doğrulandı (`ruff`, `mypy --strict`, `pytest`).
- [x] **Çok kiracılı ve tesis izolasyonu testleri geçti**: `backend/tests/test_migrations.py`, `backend/tests/test_auth_and_tenancy.py`, `backend/tests/test_import_api_pg.py`, `backend/tests/test_plan_approval_pg.py` ve `backend/tests/test_privacy_and_backup_pg.py` canlı PostgreSQL 17 üzerinde geçti.
- [x] **Veritabanı migration'ları ve yedek/geri dönüş tatbikatı doğrulandı**: Alembic `upgrade -> downgrade -> upgrade` temiz; `scripts/backup_restore_drill.py` canlı PostgreSQL 17 üzerinde `alembic_version = 0001_initial_schema` ve 31/31 tablo satır sayısı eşitliğiyle (`status: passed`) doğrulandı.
- [x] **Kimlik, RBAC, CSRF, hız sınırı ve güvenli dosya içe aktarma aktif**: Argon2id, `HttpOnly`+`Secure`+`SameSite=lax` sunucu oturumu, HMAC CSRF, login/import rate limit, makro/dış-bağlantı/formül engeli uygulandı.
- [x] **Plan onayı, sürümleme ve görev ayrımı aktif**: `draft -> approved -> active` akışı, self-approval yasağı, `row_version` kontrolü ve tesis başına tek aktif plan kısıtı (`uq_active_plan`) doğrulandı.
- [x] **KVKK minimizasyon, saklama temizliği ve PII anonimleştirme hazır**: `audit/retention.py`, `KVKK_PRIVACY_AND_RETENTION.md` ve redaksiyonlu `audit_logs` doğrulandı.
- [x] **Loglarda ve hata yanıtlarında gizli veri sızıntısı yok**: Hassas anahtarlar `audit_logs` içinde `[REDACTED]` ile maskelenir; API hata mesajları geneldir; OT/PLC kontrol komutu kanalı yoktur.
- [x] **Veritabanı havuzu, zaman aşımları ve hazırlık probu aktif**: `DbPoolConfig` (`DB_POOL_SIZE=5`, `DB_MAX_OVERFLOW=10`, `DB_STATEMENT_TIMEOUT_MS=15000`, `DB_IDLE_TX_TIMEOUT_MS=30000`), `GET /health` (`demo`/`pilot`) ve `GET /health/ready` (`SELECT 1`, hata detayını gizleyen 503 `degraded` yanıtı) canlı PostgreSQL 17 üzerinde doğrulandı.
- [x] **Yapılandırılmış izlenebilirlik, `X-Request-ID` ve şirket kapsamlı `/api/v1/ops/metrics` hazır**: `RuntimeMetricsCollector` p50/p95/p99 API gecikme ve 4xx/5xx sayaçları, `carpet_planner.http` tek satır JSON logları (`cookie`/sorgu dizesi olmadan) ve yalnızca `AUDIT_READ` yetkili (`admin`, `production_manager`) şirket kapsamlı ops metrik uç noktası test edildi.
- [x] **Bağımsız Dramatiq worker giriş noktası, pilot bootstrap CLI ve sentetik SLO kıyaslaması hazır**: `carpet_planner.worker.dramatiq_app`, parola/kimlik gizliliği korumalı idempotent `scripts/bootstrap_pilot_site.py` ve `scripts/benchmark_pilot_slo.py` doğrulandı (`synthetic_benchmark_not_real_factory`: `read_p95=47.129 ms`, `0` hata, 12 sentetik sipariş `OPTIMAL` `1.569 s`, `0.305 MiB` `tracemalloc` — gerçek fabrika KPI'sı değildir).

## Stage C — Pilot ve Canlı Ortam Öncesi Açık Maddeler (`S5.1`–`S5.3`)
- [ ] **İmzalı Pilot Anlaşması ve DPA (`S5.1`)**: `PILOT_DATA_PROCESSING_AGREEMENT_TEMPLATE.md` hukuk incelemesiyle imzalanacak ve olay iletişim tablosu doldurulacak.
- [ ] **Gerçek Fabrika Verisi Doğrulaması (`S5.2`)**: `phases/PHASE_01_DISCOVERY_DATA.md` sahadan alınacak ve `verified=true` onayı kaydedilecek.
- [ ] **Üretim Ortamı Limitleri ve TLS/HSTS Dağıtımı (`S5.1`–`S5.3`)**: Canlı reverse proxy TLS sonlandırma, `APP_ENV=production` ile kalıcı `SESSION_CSRF_SECRET`, worker/DB zaman aşımları yapılandırılacak.
- [ ] **Gözlemlenebilirlik ve Alarmlar (`S5.3`)**: Hata oranı, API gecikmesi, solver süresi ve entegrasyon sağlığı panoları kurulacak.
- [ ] **Yük Testi Raporu (`S5.3`)**: Pilot sipariş hacminde ortam bilgisi, p50/p95/p99 gecikme ve kaynak kullanımı ölçülüp raporlanacak.
- [ ] **Fabrika Üretim Müdürü Kabul Kaydı (`S5.3`)**: Öneri modu KPI kıyası (`TR §8`) sonunda yazılı kabul alınacak.

## Son Canlı PostgreSQL 17 Yedek / Geri Yükleme Tatbikatı Kanıtı
- Tarih: 2026-12-16
- Komut: `.venv\Scripts\python.exe scripts/backup_restore_drill.py --container carpet_s45_test_pg --user app --db carpet_test`
- Sonuç: `status: "passed"` — `alembic_version: "0001_initial_schema"`, `table_count: 31`, `dump_bytes: 77903`, `dump_sha256: b504d3d05ac7b8d5f852cdd344ad05fa8ae301a172fd7c4410eaf5aa84c5de7f`, `elapsed_seconds: 7.438` (`companies=2, sites=2, users=4, user_sites=4, sessions=4, orders=3, audit_logs=2` dahil tüm 31 tabloda birebir satır sayısı eşleşti).
