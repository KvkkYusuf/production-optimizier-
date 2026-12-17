# Faz 1 Veri Kalitesi ve Doğrulama Raporu

- **Veri Klasörü**: `data/templates`
- **Genel Sonuç**: **REDDEDİLDİ / EKSİK**
- **Geçersiz / Demo Veri Sahibi Satırı**: 0

## Faz 1 Kabul Kriterleri

| Kriter | Durum | Açıklama |
|---|---|---|
| `VERIFIED_PRODUCT_ROUTE` (En az bir ürün ailesinin rotası doğrulanmış) | **KALDI** | Doğrulanmış ürün rotası bulunamadı veya doğrulama hataları mevcut. |
| `VERIFIED_MACHINE_CAPABILITIES` (Makine kapasite, uyumluluk ve vardiya verileri teyitli) | **KALDI** | Makine yetkinlik verisi eksik veya hatalı. |
| `CONSISTENT_UNITS` (Birimler (m2 / adet / m / kg) tutarlı) | **KALDI** | Ürün, makine hızı veya sipariş satırı boş olduğu için birim tutarlılığı doğrulanamadı. |
| `NO_VALIDATION_ERRORS_AND_VERIFIED` (Eksik/hatalı ve onaysız (verified=false) veri yok) | **KALDI** | Sipariş veya vardiya verisi boş. |

## Dosya Satır Sayıları ve Onaysız (`verified=false`) Kayıtlar

| Dosya | Veri Satırı | `verified=false` Satırı |
|---|---|---|
| `products.csv` | 0 | — |
| `machine-capabilities.csv` | 0 | 0 |
| `product-routing.csv` | 0 | 0 |
| `setup-transitions.csv` | 0 | 0 |
| `shifts.csv` | 0 | — |
| `sample-orders.csv` | 0 | — |
| `downtime.csv` | 0 | — |
