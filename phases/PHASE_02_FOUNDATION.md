# Faz 2 — Proje İskeleti, Veritabanı ve Ana Veri

## Hedef
Güvenli, test edilebilir backend ve frontend iskeletini kurmak; ana veri yönetimini çalıştırmak.

## Backend görevleri
- [x] Python sanal ortamı ve bağımlılık yönetimi kur.
- [x] FastAPI uygulama iskeletini oluştur.
- [x] PostgreSQL bağlantısını kur.
- [x] SQLAlchemy modellerini oluştur.
- [x] Alembic migration yapılandır.
- [x] Şirket ve tesis tablolarını oluştur.
- [x] Kullanıcı, rol ve oturum sistemini ekle.
- [x] RBAC ve tesis erişim kontrollerini uygula.
- [x] Audit log altyapısını oluştur.
- [x] API hata formatını ve loglamayı standartlaştır.

## Frontend görevleri
- [x] React + TypeScript projesini kur.
- [x] Giriş ekranını oluştur.
- [x] Ana navigasyon ve layout'u oluştur.
- [x] Kullanıcı rolüne göre menüleri sınırla.
- [x] Form doğrulama ve API istemcisini kur.

## Ana veri ekranları
- [x] Ürün ailesi CRUD.
- [x] Ürün CRUD.
- [x] Operasyon CRUD.
- [x] Makine CRUD.
- [x] Makine-ürün/operasyon yetkinliği ekranı.
- [x] Vardiya ve takvim ekranı.

## Testler
- [x] Migration testleri.
- [x] Yetkisiz erişim testleri.
- [x] CRUD API testleri.
- [x] Şirketler arası veri izolasyonu testleri.

## Kabul kriterleri
Kullanıcı giriş yapabilmeli; rolüne göre erişim almalı; ürün, makine, operasyon ve vardiya ana verilerini yönetebilmelidir.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.


### Güvenli temel için ek zorunluluklar
- Authentication, RBAC + tenant/site authorization ve audit log ilk dikey dilimde kurulur.
- Cross-tenant/site negatif testleri CI içinde çalışır.
- TLS, secure cookie, CSRF, CORS, CSP ve secret yönetimi deployment tasarımına eklenir.
- Migration, backup/restore ve structured logging başlangıçtan itibaren ele alınır.

### Doğrulama
- **Kabul kriterleri & test sonuçları**:
  - Canlı PostgreSQL 17 (`postgres:17-alpine`, `TEST_DATABASE_URL`): `.\.venv\Scripts\python.exe -m pytest backend/tests -q` -> **149 passed, 0 skipped** (`test_migrations.py`, `test_auth_and_tenancy.py`, `test_master_data_pg.py` dahil; ürün ailesi, ürün, operasyon, makine, yetkinlik, vardiya, makine-vardiya ve tatil CRUD + Alembic `0001..0004` upgrade/downgrade/upgrade).
  - Sandboxed backend kontrolleri: `pytest backend/tests -q` -> **113 passed, 36 skipped**; `ruff check backend/src backend/tests scripts` -> `All checks passed!`; `mypy --config-file backend/pyproject.toml backend/src` -> `0 issues` (90 dosya).
  - Frontend doğrulaması: `npm --prefix frontend run typecheck` -> temiz; `npm --prefix frontend run test` -> **19 passed** (3 dosya, `PilotWorkspace.test.tsx` içinde `Ana Veri & Siparişler` CRUD ve `viewer` salt okunur kısıtı dahil); `npm --prefix frontend run build` -> 56 modül temiz.
- **Yetkisiz & çapraz tenant/site erişim**: `test_auth_and_tenancy.py` ve `test_master_data_pg.py` içinde `viewer`/`operator` yazma reddi (`403`), şirket-B erişim reddi (`403`/`404`) ve `user_sites` bileşik FK engeli doğrulandı.
- **Hata, tekrar deneme & sınır durumları**: Tekrarlanan ürün/aile/operasyon/vardiya kodları `409 Conflict`, geçersiz vardiya saat aralığı veya `rate_per_hour <= 0` `422 Unprocessable Content` ile reddedilir.
- **Gizlilik / log hijyeni**: Argon2id parolaları, `HttpOnly`/`Secure`/`SameSite=lax` çerez oturumu, HMAC CSRF ve `[REDACTED]` `audit_logs` doğrulanmıştır.
- **Performans etkisi**: Şirket/tesis indeksli sorgular (`uq_products_company_code`, `uq_machines_site_code`, `idx_audit_logs_company_time`) kullanır.
- **Açık risk**: Gerçek fabrika kullanıcı hesapları ve ana veri kayıtları `S5.1`/`S5.2` saha kurulumuyla yüklenecektir.
