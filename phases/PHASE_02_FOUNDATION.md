# Faz 2 — Proje İskeleti, Veritabanı ve Ana Veri

## Hedef
Güvenli, test edilebilir backend ve frontend iskeletini kurmak; ana veri yönetimini çalıştırmak.

## Backend görevleri
- [ ] Python sanal ortamı ve bağımlılık yönetimi kur.
- [ ] FastAPI uygulama iskeletini oluştur.
- [ ] PostgreSQL bağlantısını kur.
- [ ] SQLAlchemy modellerini oluştur.
- [ ] Alembic migration yapılandır.
- [ ] Şirket ve tesis tablolarını oluştur.
- [ ] Kullanıcı, rol ve oturum sistemini ekle.
- [ ] RBAC ve tesis erişim kontrollerini uygula.
- [ ] Audit log altyapısını oluştur.
- [ ] API hata formatını ve loglamayı standartlaştır.

## Frontend görevleri
- [ ] React + TypeScript projesini kur.
- [ ] Giriş ekranını oluştur.
- [ ] Ana navigasyon ve layout'u oluştur.
- [ ] Kullanıcı rolüne göre menüleri sınırla.
- [ ] Form doğrulama ve API istemcisini kur.

## Ana veri ekranları
- [ ] Ürün ailesi CRUD.
- [ ] Ürün CRUD.
- [ ] Operasyon CRUD.
- [ ] Makine CRUD.
- [ ] Makine-ürün/operasyon yetkinliği ekranı.
- [ ] Vardiya ve takvim ekranı.

## Testler
- [ ] Migration testleri.
- [ ] Yetkisiz erişim testleri.
- [ ] CRUD API testleri.
- [ ] Şirketler arası veri izolasyonu testleri.

## Kabul kriterleri
Kullanıcı giriş yapabilmeli; rolüne göre erişim almalı; ürün, makine, operasyon ve vardiya ana verilerini yönetebilmelidir.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.


### Güvenli temel için ek zorunluluklar
- Authentication, RBAC + tenant/site authorization ve audit log ilk dikey dilimde kurulur.
- Cross-tenant/site negatif testleri CI içinde çalışır.
- TLS, secure cookie, CSRF, CORS, CSP ve secret yönetimi deployment tasarımına eklenir.
- Migration, backup/restore ve structured logging başlangıçtan itibaren ele alınır.
