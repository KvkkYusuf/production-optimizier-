# Faz 3 — Sipariş, Ürün Rotası ve Stok

## Hedef
Optimizasyon motorunun kullanacağı sipariş, rota ve malzeme verilerini oluşturmak.

## Görevler
- [x] Müşteri ve sipariş yönetimini ekle.
- [x] Sipariş kalemleri ve kalan miktarı yönet.
- [x] Teslim tarihi ve öncelik alanlarını ekle.
- [x] Ürün operasyon rotası sıralamasını oluştur.
- [x] Operasyon süreleri ve hazırlık sürelerini tanımla.
- [x] Makine uyumluluğunu doğrula.
- [x] Malzeme kartlarını oluştur.
- [x] Ürün BOM/reçete ilişkisini ekle.
- [x] Depo ve stok bakiyesi ekranını oluştur.
- [x] Stok giriş/çıkış/düzeltme hareketlerini ekle.
- [x] CSV/XLSX içe aktarma şablonları oluştur.
- [x] İçe aktarma ön izlemesi ve satır hata raporu ekle.
- [x] Sipariş değişiklik geçmişini tut.

## Testler
- [x] Sipariş miktarı sıfır/negatif olamaz.
- [x] Tamamlanan miktar sipariş miktarını aşamaz.
- [x] Uyumsuz ürün-makine eşleşmesi engellenir.
- [x] BOM birimleri doğrulanır.
- [x] Stok hareketleri bakiye ile tutarlı olur.

## Kabul kriterleri
Bir sipariş sisteme alınabilmeli; ürün rotası, gerekli malzeme ve uygun makineler görülebilmelidir.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.

### Doğrulama
- **Kabul kriterleri & test sonuçları**:
  - Canlı PostgreSQL 17 (`postgres:17-alpine`, `TEST_DATABASE_URL`): `.\.venv\Scripts\python.exe -m pytest backend/tests -q` -> **149 passed, 0 skipped** (`test_master_data_pg.py`, `test_inventory_bom_pg.py`, `test_import_api_pg.py`, `test_migrations.py` dahil; sipariş + sipariş kalemi CRUD, kalan miktar, ürün rotası, uyumlu makine eşleşmesi ve uyarıları, BOM gereksinimi, atomik stok defteri ve sipariş değişiklik geçmişi doğrulandı).
  - Sandboxed backend kontrolleri: `pytest backend/tests -q` -> **113 passed, 36 skipped**; `ruff check backend/src backend/tests scripts` -> `All checks passed!`; `mypy --config-file backend/pyproject.toml backend/src` -> `0 issues` (90 dosya).
  - Frontend doğrulaması: `npm --prefix frontend run typecheck` -> temiz; `npm --prefix frontend run test` -> **19 passed** (`PilotMasterDataPanel`, `PilotInventoryPanel`, `ImportWizard` dahil); `npm --prefix frontend run build` -> 56 modül temiz.
- **Yetkisiz & çapraz tenant/site erişim**: `test_master_data_pg.py`, `test_inventory_bom_pg.py` ve `test_import_api_pg.py` içinde `viewer`/`operator` yazma reddi (`403`), şirket-B çapraz erişim reddi (`403`/`404`) doğrulandı.
- **Hata, tekrar deneme & sınır durumları**: `quantity <= 0` (`422`), `completed_quantity > quantity` (`422`), eksik/uyumsuz makine yetkinliği uyarıları, negatif stok reddi, CSV/XLSX formül enjeksiyonu ve makro koruması, `ImportJob` `idempotency_key` doğrulandı.
- **Gizlilik / log hijyeni**: Sipariş ve stok hareket audit kayıtları hassas veri/parola içermez; dışa aktarımlarda formül etkisizleştirme uygulanır.
- **Performans etkisi**: `get_site_orders_overview` ve BOM eksik hesapları site kapsamlı toplu sorgularla çalışır.
- **Açık risk**: Gerçek fabrika ürün rotaları, BOM reçeteleri ve sipariş örnekleri `S5.2` saha doğrulaması ile yüklenecektir.
