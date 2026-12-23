# Sentetik 3 Aşamalı Pilot Laboratuvar Veri Seti (`SYN_LAB_01`)

> [!WARNING]
> Bu klasördeki tüm kayıtlar **tamamen sentetiktir** (`data_owner=synthetic`, `verified=false`, `SYN-*` kodları).
> Yazılım, optimizasyon, Excel çalışma kitabı ve Pilot UI içe aktarma testi içindir; **gerçek fabrika ölçümü veya KPI kanıtı değildir**.

## Kapsam Özeti
- **Ürünler (`products.csv`)**: 12 ürün (4 aile × 3 renk, `m2`)
- **Makineler (`machine-capabilities.csv`)**: 10 makine (6 dokuma `WL01`–`WL06`, 2 apre `CT01`–`CT02`, 2 bitirme `FN01`–`FN02` — 102 yetkinlik satırı)
- **Rotalar (`product-routing.csv`)**: 36 satır (3 aşamalı `WEAVE -> COAT (60 dk bekleme) -> FINISH`)
- **Geçiş Matrisi (`setup-transitions.csv`)**: 522 satır (dokuma tezgahları için tam matris)
- **Vardiyalar (`shifts.csv`)**: 156 satır (Pazartesi–Cumartesi)
- **Siparişler (`sample-orders.csv`)**: 30 açık sipariş (`120–480 m²`)
- **Duruşlar (`downtime.csv`)**: 3 sentetik arıza/bakım olayı

## Doğrulama Komutları
```powershell
# 1. Doğrudan CSV setini denetle (sentetik/verified=false olduğu için Faz 1 kapısından dürüstçe KALIR):
.\.venv\Scripts\python.exe scripts/audit_factory_data.py --data-dir data/synthetic_pilot

# 2. Doldurulmuş Excel çalışma kitabını çıkar ve denetle:
.\.venv\Scripts\python.exe scripts/discovery_workbook.py extract-and-audit `
  --workbook data/synthetic_pilot/synthetic-factory-discovery-workbook.xlsx `
  --out-dir data/real/syn_lab_check
```

## Pilot UI İçe Aktarma Sihirbazı (`import_wizard/`)
Pilot web arayüzündeki `Excel / CSV Veri İçe Aktarma Sihirbazı` içinde sırasıyla şu dosyaları yükleyebilirsiniz:
1. `import_wizard/products-import.csv` (`Ürünler`)
2. `import_wizard/machines-import.csv` (`Makineler`)
3. `import_wizard/orders-import.csv` (`Siparişler`)

## PostgreSQL Laboratuvar Tohumlama (`APP_ENV=production` Engelli)
Tüm Pilot UI panellerini (Faz 2–10), stok/BOM analizini ve veritabanı destekli CP-SAT işçisini gerçek fabrika verisi olmadan yerelde denemek için:
```powershell
$env:DATABASE_URL = "<yerel-postgres-url>"
$env:PILOT_BOOTSTRAP_PASSWORD = "<guclu-laboratuvar-parolasi>"
.\.venv\Scripts\python.exe scripts/seed_synthetic_pilot_db.py
```
Bu komut idempotenttir (tekrar çalıştırıldığında mükerrer kayıt oluşturmaz) ve `APP_ENV=production` altında çalışmayı reddeder. Varsayılan hesaplar: `admin@syn-lab.local`, `manager@syn-lab.local`, `planner@syn-lab.local`.
