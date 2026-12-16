# 5 Dakikalık Satış Demo Senaryosu (Aşama A)

> **Sınır (`docs/adr/ADR-003-demo-mode.md`):** Bu demo yalnız yerel makinede (`127.0.0.1`), tamamen kurgusal `data/demo/` verisiyle çalışır. Gerçek fabrika başarımı olarak sunulmaz; gerçek müşteri verisi yüklenmeden önce `ROADMAP.md` B aşaması (`S4.1–S4.5`) tamamlanmalıdır.

## Ön Kontrol (Demo Öncesi)
1. Otomatik canlı HTTP provasını çalıştır:
   ```powershell
   .venv\Scripts\python.exe scripts/rehearse_demo.py
   ```
2. Yerel demo sunucularını başlat (PowerShell):
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/start_demo.ps1
   ```
   Veya iki ayrı terminalde:
   - Terminal 1 (Backend): `.venv\Scripts\python.exe -m uvicorn carpet_planner.api.main:app --host 127.0.0.1 --port 8000` (çalışma dizini: `backend/src` veya kurulu editable paketle repo kökü)
   - Terminal 2 (Frontend): `cd frontend; npm run dev -- --host 127.0.0.1 --port 5173`
3. Tarayıcıda `http://127.0.0.1:5173` adresini aç.

---

## Dakika Dakika Sunum Akışı (Toplam 5 Dakika)

### 0:00 – 0:45 | Kapsam, Güvenlik Sınırları ve Şeffaf Veri Etiketleri
- Ekranın en üstündeki **`Demo verisi`** ve **`Taslak — Onay Bekliyor`** rozetlerini göster.
- Şu net mesajı ver:
  - *“Sistem halı üretimi için karar destek aracıdır; makinelere/PLC'ye doğrudan komut yazmaz, insan onayı olmadan planı aktif etmez.”*
  - *“Gördüğünüz veriler 4 dokuma (`L01–L04`) ve 2 bitirme (`F01–F02`) makinesinden oluşan kurgusal demo senaryosudur; alt kısımda doğrulanmamış veri uyarıları açıkça listelenir.”*
  - *“Gerçekleşen üretim/fire/enerji verisi girilmediğinde sistem `OEE`, `Fire Oranı` ve `Birim Enerji` gibi metrikleri uydurmaz; hesaplanmayan KPI'lar bölümünde dürüstçe ayrı tutar.”*

### 0:45 – 2:00 | EDD (Mevcut Teslim Sırası) vs OR-Tools CP-SAT Karşılaştırması
- KPI karşılaştırma kartlarını göster:
  - **Ağırlıklı Gecikme** (`priority 1 = en acil`) ve **Toplam Hazırlık / Geçiş Süresi** metriklerindeki farkı vurgula (desen değişimi 180 dk, renk değişimi 60 dk kuralları aynı veri üzerinde yarıştırılır).
  - **Zamanında Teslimat** ve **Makespan** kartlarını göster.
  - Çözücü rozetindeki `FEASIBLE` / `OPTIMAL` ayrımına dikkat çek: *“Süre sınırı içinde bulunan çözüm `FEASIBLE` ise optimum kanıtlanmadı bilgisini kullanıcıdan gizlemeyiz.”*

### 2:00 – 3:15 | Gantt Çizelgesi ve Kısıtların İncelenmesi
- **Gantt görünümünü** `CP-SAT (Önerilen Taslak)` ile `EDD (Baz Plan)` arasında değiştirerek geçiş yoğunluğu farkını göster.
- Taralı hazırlık/geçiş blokları (`HAZIRLIK`) ile üretim bloklarını, `L03–L04` satırlarında yalnızca orada dokunabilen `SHAGGY` işlerini ve **Saat Dilimi: `Europe/Istanbul`** eksenini göster.
- Bir iş bloğuna tıkla; sağdaki **Operasyon Detayı** panelinde miktarı birimiyle (`m2`), önceliği (`P1–P5`), hazırlık/üretim saatlerini ve gecikme rozetini göster.
- Alt tablodan sipariş bazlı teslimat karşılaştırmasını (`Sayfa 1 / 3`) ve **Dikkate Alınan Kısıtlar** listesini (`WEAVE -> FINISH`, 120 dk bekleme, Pazar duraklama) özetle.

### 3:15 – 4:20 | Canlı Arıza Senaryosu (`L03` Arızası)
- Üst çubuktaki **`Arıza Senaryosu (L03)`** butonuna tıkla (`data/demo/downtime.csv`: `15 Ara 10:00 – 16 Ara 10:00`).
- **Arıza Sonrası Yeniden Planlama** panelini ve Gantt üzerindeki `ARIZA` bloğunu göster:
  - Olay anına kadar bitmiş işlerin **`TAMAMLANDI — SABİT`** etiketiyle yerinden oynamadığını göster.
  - Etkilenmeyen aktif işlerin **`DEVAM EDİYOR — SABİT`** kaldığını, kalan işlerin ise minimum plan sapması cezasıyla (`MAKİNE DEĞİŞTİ` / `SAAT KAYDI`) yeniden dağıtıldığını göster.
  - Üretilen sonucun yine **`Taslak — Onay Bekliyor`** statüsünde kaldığını vurgula.

### 4:20 – 5:00 | Pilot Teklifi ve Sonraki Adım (`S5.1` → `S5.2`)
- Pilot önerisini netleştir:
  1. `data/templates/` şablonlarıyla fabrikanın gerçek makine envanteri, ürün rotası, hız ve vardiya verisi alınır ve üretim ekibiyle doğrulanır (`S5.2`).
  2. Güvenli pilot ortamı (`S4.1–S4.5`: PostgreSQL, login/RBAC, şirket/tesis izolasyonu, audit, KVKK) kurulduktan sonra 2–4 hafta **öneri modunda** baz KPI'a karşı ölçüm yapılır (`S5.3`).
- Kapanış sorusu: *“Pilot için ilk ürün ailenizi ve 4–6 makinenizi belirleyip şablon doldurma tarihini planlayalım mı?”*
