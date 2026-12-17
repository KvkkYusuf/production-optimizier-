# Pilot Kullanıcı Eğitimi, Roller ve Kullanıcı Kabul Testi (UAT) Kılavuzu

Bu doküman Faz 10 pilot hazırlığı kapsamında rol sorumluluklarını, veri girişi eğitim başlıklarını, uçtan uca UAT senaryolarını ve üretim müdürü kabul formunu tanımlar.

## 1. Rol ve Sorumluluk Matrisi

| Rol | Sorumluluk Alanı | Sistem Yetkileri |
|---|---|---|
| `admin` | Tesis/kullanıcı kurulumu, gizlilik/retention, takılı worker kurtarma | `sites:manage`, `users:manage`, `audit:read`, `machines:write` |
| `production_manager` | Taslak plan inceleme, onaylama/aktive etme, KPI değerlendirme, UAT onayı | `plans:approve`, `plans:activate`, `audit:read`, `orders:write` |
| `planner` | CSV/XLSX içe aktarma, CP-SAT optimizasyon başlatma, dinamik yeniden planlama | `imports:execute`, `plans:create`, `orders:write`, `inventory:write` |
| `operator` | Aktif vardiya iş listesi görüntüleme, başlangıç/gerçekleşme/duruş/fire girişi | `plans:read`, `actuals:write` |
| `maintenance` | Makine arıza, planlı/plansız bakım penceresi kaydı | `machines:read`, `maintenance:write` |
| `warehouse` | Hammadde stok hareketleri (`receipt`, `issue`, `adjustment`) ve BOM eksiği takibi | `inventory:read`, `inventory:write` |
| `viewer` | Salt okunur plan/stok/rapor izleme | Sadece okuma (`*:read`) |

> [!IMPORTANT]
> Pilotun ilk döneminde sistem **yalnızca öneri modunda** çalıştırılır: CP-SAT ve dinamik yeniden planlama yalnızca `draft` plan üretir; `production_manager` onayı (`approve` + `activate`) olmadan mevcut vardiya planı otomatik değiştirilmez.

## 2. Veri Girişi ve İçe Aktarma Eğitimi Kontrol Listesi
- **Zorunlu Tesis Verileri (`S5.2`)**: Ürün rotaları, makine yetenek/hız birimleri, hazırlık/geçiş matrisleri, vardiya ve tatil takvimi (`verified=true` olmadan gerçek karar alınmaz).
- **CSV / Excel Sihirbazı (`ImportWizard`)**:
  1. Önce **Ön İzleme (Preview)** çalıştırıp satır bazlı hataları düzeltin (formül/makro/dış bağlantı içeren dosyalar reddedilir).
  2. Kimlik/sipariş/rota doğrulamasını kontrol edip aynı `idempotency_key` ile tekrar aktarımda mükerrer kayıt oluşmadığını doğrulayın.
- **Operatör Gerçekleşme Girişi**: Başlangıç/bitiş UTC-site saat dilimi uyumu, sağlam/fire miktarı, duruş dakika ve nedeni, varsa enerji (kWh) ölçümü.

## 3. Uçtan Uca Kullanıcı Kabul Testi (UAT) Senaryoları

| ID | Senaryo | Beklenen Sonuç | Kayıt Yeri |
|---|---|---|---|
| UAT-01 | Kimlik doğrulama ve tesis izolasyonu | Yalnızca yetkili tesis görünür; yetkisiz işlem `403` ile reddedilir | `Sistem & SLO -> Geri Bildirim & UAT` |
| UAT-02 | CSV/XLSX ön izleme ve atomik aktarım | Hatalı satır numarası ve nedeni raporlanır; temiz dosya kaydedilir | `Veri İçe Aktarma` |
| UAT-03 | Asenkron CP-SAT optimizasyon + `Idempotency-Key` | `draft` plan üretilir, Gantt ve KPI özetleri incelenir; aynı key tekrarında yeni iş açılmaz | `Optimizasyon` / `Plan Panosu` |
| UAT-04 | Görev ayrımı ve tek aktif plan | Planı oluşturan kullanıcı kendi taslağını onaylayamaz (`403`); aktivasyon önceki aktif planı `superseded` yapar | `Plan Panosu` |
| UAT-05 | Operatör gerçekleşmesi ve Plan-vs-Actual KPI | Eksik veri durumunda sahte KPI üretilmez; ölçülen gerçekleşmelerle uyum/fire/kullanım hesaplanır | `Saha Gerçekleşme` |
| UAT-06 | Makine arızası / acil sipariş yeniden planlama | Tamamlanan iş sabit kalır, kısmi işin kalanı hesaplanır, aktif plan korunarak yeni `draft` üretilir | `Dinamik Yeniden Planlama` |
| UAT-07 | ML süre modeli ve standart hız fallback | Yetersiz/drift durumunda standart hızlara güvenli geri dönüş yapılır | `ML Süre Tahmini` |
| UAT-08 | Salt okunur OT/ERP ve SLO alarmları | PLC yazma komutu yoktur; alarm/posture/audit kayıtları temiz izlenir | `OT/ERP` / `Sistem & SLO` |

## 4. Pilot Dönem Çıkış ve Kabul İmza Şablonu (Stage C — `S5.3`)
- **Pilot Tesis / Ürün Ailesi / Makineler**: `[Doldurulacak — S5.1/S5.2]`
- **Baz Dönem Ölçüm Aralığı & Yöntemi**: `[Doldurulacak — S5.2]` (`Sistem & SLO -> Pilot KPI Değerlendirmesi` ekranından kaydedilir)
- **Pilot Dönem Ölçüm Aralığı & Yöntemi**: `[Doldurulacak — S5.3]`
- **Üretim Müdürü Onayı**: `[Ad-Soyad / Tarih / İmza veya UAT Kayıt ID]`
