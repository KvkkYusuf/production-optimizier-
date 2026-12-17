# Faz 1 — Fabrika Veri Toplama Şablonları (`S5.2`)

Bu klasör, pilot fabrika saha keşfi (`phases/PHASE_01_DISCOVERY_DATA.md`) sırasında gerçek üretim verilerini toplamak için kullanılan 7 CSV şablonunu içerir. Her dosyanın kolon tanımları ve doğrulama kuralları [`docs/discovery/data-dictionary.csv`](../../docs/discovery/data-dictionary.csv) ile birebir eşleşir.

## Şablon Dosyaları

| Dosya | Açıklama | Zorunluluk |
|---|---|---|
| `products.csv` | Ürün kodları, desen/renk kodları ve standart ölçü birimleri | Zorunlu |
| `machine-capabilities.csv` | Makine envanteri, uyumlu operasyonlar, net saatlik hız ve `data_owner` | Zorunlu |
| `product-routing.csv` | Ürün bazlı operasyon sırası, sabit hazırlık ve minimum bekleme süreleri | Zorunlu |
| `setup-transitions.csv` | Desen/renk değişimlerine göre hazırlık/temizlik geçiş süreleri | Zorunlu |
| `shifts.csv` | Makine bazlı vardiya, hafta günü ve çalışma saatleri | Zorunlu |
| `sample-orders.csv` | Örnek açık siparişler, miktarlar, termin tarihleri ve öncelikler | Zorunlu |
| `downtime.csv` | Planlı bakım ve geçmiş arıza/duruş kayıtları | İsteğe bağlı |

## Doldurma Kuralları

- **Birim tutarlılığı (`uom` / `rate_uom`)**: Yalnızca `m2`, `adet`, `m` veya `kg` kullanın. Aynı ürünün `products.csv`, `machine-capabilities.csv` ve `sample-orders.csv` satırlarındaki birimler birebir aynı olmalıdır.
- **Gerçek veri sahibi (`data_owner`)**: `machine-capabilities.csv` içinde gerçek fabrika sorumlusu adı/ünvanı yazın. `demo`, `synthetic`, `placeholder`, `test`, `unknown`, `tbd` veya boş değer kabul edilmez.
- **Saha onayı (`verified`)**: `machine-capabilities.csv`, `product-routing.csv` ve `setup-transitions.csv` dosyalarında yalnızca fabrika yetkilisi tarafından doğrulanan satırlar için `true` yazın (`true` / `false`).
- **Zaman damgaları**: `requested_due_at`, `starts_at` ve `ends_at` alanlarında ISO-8601 formatı ve açık saat dilimi (`Z` veya `+03:00`) kullanın.

## Excel Keşif Çalışma Kitabı (Önerilen Saha Formatı)

Sahada tek dosya halinde veri toplamak için boş ve makrosuz [`factory-discovery-workbook.xlsx`](factory-discovery-workbook.xlsx) çalışma kitabını kullanın (`00_Kullanim_ve_Kapsam`, `01_Veri_Sozlugu` ve 7 veri sekmesi içerir).

Çalışma kitabını yeniden üretmek için:

```powershell
.venv\Scripts\python.exe scripts/discovery_workbook.py export --out data/templates/factory-discovery-workbook.xlsx
```

Fabrika tarafından doldurulan `.xlsx` dosyasını güvenli biçimde `data/real/<tesis>` (`.gitignore` kapsamındadır) klasörüne çıkarıp Faz 1 kapısından geçirmek için:

```powershell
.venv\Scripts\python.exe scripts/discovery_workbook.py extract-and-audit --workbook <doldurulmus_dosya.xlsx> --out-dir data/real/<tesis> --markdown-out docs/discovery/data-quality-report.md
```

## Doğrudan CSV Doğrulama Komutu

Gerçek fabrika CSV dosyalarını ayrı bir klasöre (`data/real/<tesis>`) doldurduktan sonra repo kökünden şu komutu çalıştırın:

```powershell
.venv\Scripts\python.exe scripts/audit_factory_data.py --data-dir data/real/<tesis> --markdown-out docs/discovery/data-quality-report.md
```

Faz 1 kabulü için tüm kriterlerin `GEÇTİ` dönmesi ve sıfır `verified=false` uyarısı kalması gerekir.
