# Yedekleme, Geri Dönüş ve Olay Müdahale Runbook'u

Bu runbook PostgreSQL 17 veritabanının yedeklenmesi, geri yükleme tatbikatı (`scripts/backup_restore_drill.py`), gizli anahtar rotasyonu ve güvenlik olayı müdahale adımlarını tanımlar (`docs/04_SECURITY_BASELINE.md` §4 ve §9).

## 1. Yedekleme ve Geri Yükleme Prosedürü (RPO / RTO)
- **Hedefler (Pilot)**:
  - **RPO (Maksimum Veri Kaybı Penceresi)**: Günlük otomatik yedekleme + büyük içe aktarma öncesinde manuel anlık yedek ile en fazla 24 saat (canlı pilotta istenirse saatlik artımlı arşivle düşürülür).
  - **RTO (Geri Dönüş Süresi)**: Küçük/orta pilot veritabanı (< 5 GB) için yeni PostgreSQL 17 örneğine geri yükleme hedefi ≤ 30 dakika.
- **Yedek Alma (`pg_dump` custom format)**:
  - `PGPASSWORD="<secret>" pg_dump --format=custom --no-owner --no-privileges -h <host> -U <user> -d <db> -f backup_YYYYMMDD.dump`
  - Üretilen `.dump` dosyaları disk üzerinde şifreli yedekleme alanında saklanır ve en az 30 gün tutulur; dosya SHA-256 özeti kaydedilir.
- **Otomatik Geri Yükleme Tatbikatı**:
  - Docker konteynerine karşı doğrulama:
    ```powershell
    .venv\Scripts\python.exe scripts/backup_restore_drill.py --container <container_name> --user app --db carpet
    ```
  - Yerel/sunucu PostgreSQL'e karşı doğrulama (`PGPASSWORD` ortam değişkeniyle):
    ```powershell
    .venv\Scripts\python.exe scripts/backup_restore_drill.py --host 127.0.0.1 --port 5432 --user app --db carpet
    ```
  - Script kaynak `alembic_version` ve tüm `public` tablolarının satır sayılarını geçici hedef veritabanıyla (`<db>_restore_drill`) birebir karşılaştırır ve geçici DB/dosyayı `finally` bloğunda temizler.

## 2. Güvenlik ve KVKK Olay Müdahale Akışı (`SEC §9`)
1. **Tespit ve Sınırlama (İlk 1 saat)**:
   - Şüpheli kullanıcı hesabını pasifleştirin (`users.is_active = false`) veya etkilenen tesisin/oturumların erişimini kesin.
   - Etkilenen tüm aktif oturumları iptal edin (`UPDATE sessions SET revoked_at = now() WHERE revoked_at IS NULL ...`).
2. **Kanıt Koruma (Silme Yasağı)**:
   - `audit_logs`, `optimization_runs`, `import_jobs` ve uygulama loglarını **kesinlikle silmeyin veya üzerine yazmayın**; salt okunur arşiv kopyasını alın.
3. **Gizli Anahtar ve Kimlik Rotasyonu**:
   - Yeni `SESSION_CSRF_SECRET` üretip dağıtın (tüm mevcut CSRF imzalarını geçersiz kılar).
   - Veritabanı `POSTGRES_PASSWORD` / `DATABASE_URL` parolasını değiştirip servisleri yeniden başlatın.
   - Etkilenen kullanıcı parolalarını sıfırlayın.
4. **Değerlendirme ve Geri Alma (Rollback)**:
   - Veri bozulması veya yetkisiz değişiklik varsa doğrulanan son temiz `.dump` yedeğinden geri yükleme yapın.
   - Kişisel veri sızıntısı şüphesinde DPA madde 5 uyarınca veri sorumlusuna ve gerektiğinde KVKK Kurumu'na yasal sürede bildirim sürecini başlatın.
5. **Pilot Olay İletişim Tablosu (Pilot Öncesi Doldurulur)**

| Rol | Ad-Soyad | Telefon / E-posta | Yetki |
|---|---|---|---|
| Sistem Sahibi / Teknik Sorumlu | `[Doldurulacak — S5.1]` | `[Doldurulacak]` | Altyapı izolasyonu, secret rotasyonu, restore |
| Fabrika İrtibat / Üretim Müdürü | `[Doldurulacak — S5.1]` | `[Doldurulacak]` | Fabrika operasyon bildirimi ve onay |
| KVKK / Hukuk Yetkilisi | `[Doldurulacak — S5.1]` | `[Doldurulacak]` | 72 saat resmi bildirim değerlendirmesi |

## 3. Veritabanı Migration Geri Dönüş Planı (Alembic Rollback)
- **Revision Zinciri**: `0001_initial_schema` -> `0002_ml_model_versions` -> `0003_reschedule_events` -> `0004_pilot_feedback_baselines`.
- **Zorunlu Ön Kapı (Restore-First Kuralı)**:
  1. Herhangi bir canlı migration öncesinde `pg_dump --format=custom` ile tam yedek alınır ve SHA-256 özeti kaydedilir.
  2. Uygulama + Dramatiq worker süreçleri geçici olarak durdurulur (`write` trafiği kesilir).
- **Geri Dönüş Komutları**:
  - Tek adım geri dönüş (ör. `0004` -> `0003`):
    ```powershell
    .\.venv\Scripts\alembic.exe -c backend/alembic.ini downgrade -1
    ```
  - Belirli bir revizyona dönüş veya çevrimdışı SQL incelemesi:
    ```powershell
    .\.venv\Scripts\alembic.exe -c backend/alembic.ini downgrade 0003_reschedule_events --sql
    ```
  - Veri kaybı riski taşıyan geri dönüşlerde `alembic downgrade` yerine **ön-migration `.dump` yedeğinden temiz PostgreSQL örneğine `pg_restore`** tercih edilir (`scripts/backup_restore_drill.py` ile doğrulanmış prosedür).
- **Doğrulama**: Geri dönüş sonrası `GET /health/ready` -> `200 ready` ve `alembic current` çıktısı kontrol edilir.

## 4. Felaket Kurtarma (DR) ve Pilot Destek Prosedürü
- **Önem Dereceleri ve Hedef Müdahale Süreleri**:
  - **P1 (Tam Kesinti / Veri Riski)**: API/DB erişilemez veya plan bütünlüğü şüpheli — müdahale ≤ 30 dk, RPO ≤ 24 sa, RTO ≤ 30 dk.
  - **P2 (Worker / Çizelgeleme Gecikmesi)**: Optimizasyon işleri >15 dk `running` durumunda takılı veya OT/ERP akışı kesintili — müdahale ≤ 2 sa.
  - **P3/P4 (UI / İçe Aktarma / Eğitim Sorusu)**: Pilot kullanıcı iş akışı desteği — aynı iş günü içinde yanıt.
- **Tanılama ve Kurtarma Adımları**:
  1. Sağlık ve hazırlık kontrolü: `GET /health/ready` (`database: "ok"`) ve `GET /api/v1/ops/metrics` üzerinden aktif alarmlar (`HTTP_5XX_ERRORS`, `STALE_OPTIMIZATION_RUNS`, `ML_DRIFT_DETECTED`, `OT_TELEMETRY_STALE`) ve `security_posture` incelenir.
  2. İstek takibi: Kullanıcı hatasında tarayıcı/yanıt `X-Request-ID` değeri alınarak `carpet_planner.http` yapılandırılmış JSON loglarında aranır (secret/cookie basılmaz).
  3. Takılı worker kurtarma: `POST /api/v1/ops/reclaim-stale-runs` (`admin`) ile 15 dakikayı aşan `running` işleri güvenli şekilde yeniden kuyruğa alınır (`max_attempts = 3`) veya `failed` olarak kapatılır.
  4. **Öneri Modu Güvenli Geri Düşüş (Manual Fallback)**: Pilot döneminde planlama öneri modunda çalıştığı için sistem/solver kesintisinde mevcut onaylı aktif vardiya planı (`status = 'active'`) kesintisiz uygulanmaya devam eder; otomatik makine/PLC yazımı yoktur.
