# Faz 1 — Pilot Kapsamı ve Baz KPI Ölçüm Planı

> [!WARNING]
> Pilot başlamadan önce aşağıdaki tüm baz KPI hücreleri **[GERÇEK ÖLÇÜM BEKLENİYOR]** durumundadır. Sentetik demo değerleri hiçbir zaman baz fabrika performansı olarak raporlanmaz (`phases/PHASE_01_DISCOVERY_DATA.md`, `docs/01_TECHNICAL_REQUIREMENTS.md` §8).

## 1. Pilot Kapsam Seçimi (`S5.2`)
- **Pilot Fabrika / Tesis Adı**: `[FABRİKA TEYİDİ BEKLENİYOR]`
- **Saat Dilimi (`IANA`)**: `Europe/Istanbul` (tesis özelinde teyit edilecek)
- **Pilot Ürün Ailesi / Ürün Sayısı**: `[FABRİKA TEYİDİ BEKLENİYOR]`
- **Pilot Makine Grubu ve Makine Kodları**: `[FABRİKA TEYİDİ BEKLENİYOR]`
- **Pilot Süresi (Öneri Modu)**: `[Örn: 2–4 hafta — anlaşmada belirlenecek]`
- **3–6 Aylık Geçmiş Veri Durumu**: `[ ] Mevcut / [ ] Kısmen Mevcut / [ ] Yok (pilot başından toplanacak)`

## 2. Baz Dönem KPI Ölçüm Yöntemi ve Kayıt Tablosu (`TR §8`)

| KPI (`TR §8`) | Tanım | Ölçüm Kaynağı | Baz Dönem Değeri (`S5.2`) |
|---|---|---|---|
| Zamanında Teslim (`On-Time Delivery`) | Zamanında tamamlanan sipariş / toplam tamamlanan sipariş | ERP / sevkiyat kaydı | `[GERÇEK ÖLÇÜM BEKLENİYOR]` |
| Makine Kullanım Oranı (`Machine Utilization`) | Üretken makine süresi / planlı kullanılabilir vardiya süresi | Makine çalışma/duruş logu | `[GERÇEK ÖLÇÜM BEKLENİYOR]` |
| Toplam Tamamlanma Süresi (`Makespan`) | Sipariş seti ilk başlangıç -> son tamamlanma süresi | Vardiya/üretim kaydı | `[GERÇEK ÖLÇÜM BEKLENİYOR]` |
| Plan Uyumu (`Schedule Adherence`) | Plana uygun gerçekleşen operasyon / gerçekleşen operasyon | Üretim gerçekleşme kaydı | `[GERÇEK ÖLÇÜM BEKLENİYOR]` |
| Hazırlık / Geçiş Süresi (`Total Setup`) | Toplam desen/renk/kalite ayar ve temizlik süresi (dk) | Duruş/setup kodları | `[GERÇEK ÖLÇÜM BEKLENİYOR]` |
| Fire Oranı (`Scrap Rate`) | Fire miktarı / toplam üretilen miktar | Kalite/fire kaydı (ölçülüyorsa) | `[GERÇEK ÖLÇÜM BEKLENİYOR]` |
| Birim Enerji (`Energy per Unit`) | Tüketilen kWh / iyi ürün miktarı (sayaç varsa; yoksa boş bırakılır) | Sayaç / SCADA (opsiyonel) | `[GERÇEK ÖLÇÜM BEKLENİYOR]` |
| OEE | Availability × Performance × Quality (yalnızca 3 veri de ölçülüyorsa) | Gerçekleşme + duruş + fire | `[GERÇEK ÖLÇÜM BEKLENİYOR]` |

## 3. Veri Doğrulama Kapısı Komutu (`verified=true` Zorunlu)
Gerçek fabrika CSV dosyaları hazırlandığında tüm satırlar şu komutla denetlenir:

```powershell
.venv\Scripts\python.exe scripts/audit_factory_data.py --data-dir <gercek_veri_klasoru>
```

Bu komut `passed = true` ve sıfır `UNVERIFIED_DATA` döndürmeden Faz 1 kapatılmaz.
