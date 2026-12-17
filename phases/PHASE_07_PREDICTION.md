# Faz 7 — Makine Öğrenmesi Tahmin Modelleri

## Hedef
Yeterli ve temiz geçmiş veri oluştuktan sonra optimizasyon motoruna daha isabetli süre ve kaynak tahminleri sağlamak.

## Ön koşul
Yeterli sayıda üretim gerçekleşmesi, ürün/makine özellikleri ve zaman damgası bulunmalı. Veri miktarı ve kalitesi değerlendirilmeden model eğitimi başlatılmamalı.

## Olası modeller
- Üretim süresi: Random Forest, XGBoost/LightGBM.
- Talep tahmini: basit baseline, ardından zaman serisi modelleri.
- Duruş/anomali: Isolation Forest veya kurallı eşik modeli.
- Gecikme riski: sınıflandırma modeli.

## Görevler
- [x] Veri kalite ve eksik değer analizi.
- [x] Eğitim/validasyon/test ayrımını zamana göre yap.
- [x] Baseline model kur.
- [x] Özellikleri belirle: ürün, makine, miktar, desen, en, vardiya vb.
- [x] Veri sızıntısını engelle.
- [x] MAE/RMSE veya uygun metriklerle değerlendir.
- [x] Tahmin belirsizliğini incele.
- [x] Model versiyonlama ve kayıt sistemi ekle.
- [x] Tahminleri optimizasyon motoruna aktar.
- [x] Model drift ve performans takibi ekle.

## Kabul kriterleri
ML modeli basit baseline'dan anlamlı şekilde iyi performans göstermeli; tahmin hatası ve belirsizliği planlama ekranında izlenebilmelidir. Yeterli veri yoksa standart süreler kullanılmaya devam edilmelidir.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.

### Doğrulama
- **Kabul kriterleri & test sonuçları**:
  - Canlı PostgreSQL 17 (`postgres:17-alpine`, `TEST_DATABASE_URL` ile tüm paket): `pytest backend/tests` -> **130 passed, 0 skipped** (`0001` + `0002_ml_model_versions` temiz upgrade/downgrade/upgrade, model kayıt/terfi/arşiv yaşam döngüsü, aktif ML modelinden CP-SAT optimizasyon worker akışı, plan çizelge görünümünde hata/belirsizlik aktarımı ve standart hız fallback yolları dahil).
  - Sandboxed backend statik & birim kontrolleri: `pytest backend/tests` -> **101 passed, 29 skipped**; `ruff check backend/src backend/tests` -> `All checks passed!`; `mypy src` -> `0 issues` (83 dosya).
  - Frontend doğrulaması: `npm --prefix frontend run typecheck` -> temiz; `npm --prefix frontend run test` -> **18 passed** (3 dosya); `npm --prefix frontend run build` -> 55 modül temiz.
- **Yetkisiz & çapraz tenant/site erişim**: `test_ml_duration_pg.py` ve `test_migrations.py` içinde `viewer` rolü (`403`) ile şirket-B / çapraz tesis (`403` + bileşik FK engeli) doğrulandı.
- **Hata, sınır durumları & veri sızıntısı**: Yetersiz/eksik veride eğitim `422` ile engellenir; baz oranları geçmeyen modeller `rejected` olarak kaydedilip terfisi `409` ile reddedilir; test setinde bilinmeyen desen/en/vardiya değerleri eğitim ağırlıklarını etkilemez ve tahmin/optimizasyon akışını bozmaz.
- **Gizlilik / log hijyeni**: `ml_model_versions` yalnızca makine/ürün/operasyon/desen/en/vardiya katsayıları ve toplu metrikleri JSON olarak tutar (pickle kullanılmaz); audit loglarda ham KVK/secret bulunmaz.
- **Performans etkisi**: İnference anlık kayıtlı JSON katsayıları üzerinden çalıştığı için her tahminde yeniden eğitim maliyeti yoktur; `duration_source="standard_rates"` varsayılan akışında ek DB sorgusu oluşmaz.
- **Açık risk**: Gerçek fabrika üretim verisi geldikten sonra (S5.1 / S5.2) sentetik veri yerine fabrika gerçekleşmeleriyle baz oran vs. ML iyileşmesi doğrulanacaktır.
