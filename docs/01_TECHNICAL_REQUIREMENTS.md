# 01 — Teknik Gereksinim Dokümanı

## 1. Amaç

Halı fabrikasının siparişlerini üretim rotaları, makine uygunluğu, kapasite, vardiya, bakım, personel ve malzeme kısıtları altında planlayan; planın uygulanmasını izleyen ve değişikliklerde yeniden planlama öneren bir karar destek sistemi geliştirmek.

## 2. Kapsam

### MVP kapsamı
- Tek şirket / tek fabrika ile başlama; veri modeli çoklu şirket ve tesis desteğine hazır olmalı.
- Kullanıcı ve rol yönetimi.
- Ürün, ürün ailesi, üretim rotası ve operasyon tanımları.
- Makine, makine grubu, kapasite ve ürün-makine uyumluluğu.
- Vardiya ve çalışma takvimi.
- Sipariş, sipariş kalemi ve teslim tarihi yönetimi.
- Malzeme/BOM ve stok görünürlüğü.
- Manuel giriş ve CSV/XLSX içe aktarma.
- Üretim planı oluşturma, senaryo karşılaştırma ve onaylama.
- Gantt çizelgesi.
- Planlanan ve gerçekleşen üretim verilerinin kaydı.
- Temel KPI raporları.

### MVP dışı
- Makine PLC'lerine doğrudan kontrol komutu gönderme.
- Tam otomatik satın alma veya tedarikçi siparişi.
- Otonom robot/AGV kontrolü.
- İlk sürümde Reinforcement Learning.
- İlk sürümde LLM'in üretim planı kararı vermesi.
- Fabrika genelinde dijital ikiz.

## 3. Kullanıcı rolleri

| Rol | Yetkiler |
|---|---|
| Sistem yöneticisi | Şirket/tesis ayarları, kullanıcılar, entegrasyonlar |
| Üretim müdürü | Siparişleri, kaynakları ve planları yönetir; planı onaylar |
| Planlamacı | Sipariş ve kısıtları girer; optimizasyon çalıştırır; taslak plan oluşturur |
| Depo/stok sorumlusu | Malzeme, stok hareketi ve rezervasyon bilgilerini günceller |
| Makine operatörü | Kendisine atanmış işleri görür; başlatır, durdurur, tamamlar ve miktar girer |
| Bakım sorumlusu | Bakım penceresi, arıza ve makine uygunluk durumunu girer |
| Yönetici/izleyici | KPI ve raporları salt okunur görüntüler |

Yetkilendirme hem rol hem de tesis kapsamına göre uygulanmalıdır.

## 4. İşlevsel gereksinimler

### FR-01 — Ana veri
Sistem ürünleri, ürün ailelerini, ölçü/birimleri, üretim rotalarını, operasyonları, makineleri ve makine gruplarını tanımlayabilmelidir.

### FR-02 — Makine yetkinliği
Her makine için kapasite, çalışma takvimi, hız, kullanılabilirlik ve hangi ürün/operasyonları yapabildiği tutulmalıdır. Uyumluluk açıkça tanımlanmadıysa makine uygun kabul edilmemelidir.

### FR-03 — Sipariş yönetimi
Sipariş numarası, müşteri, sipariş kalemleri, miktar, ürün özellikleri, öncelik, sipariş tarihi ve teslim tarihi tutulmalıdır. Sipariş değişiklikleri geçmişiyle izlenmelidir.

### FR-04 — Üretim rotası
Ürün/ürün ailesi için operasyon sırası, operasyonun gerekli makine grubu, standart çevrim süresi, hazırlık süresi ve varsa bekleme/kuruma süresi tanımlanmalıdır.

### FR-05 — Malzeme ve stok
Ürün başına malzeme gereksinimi (BOM), stok miktarı, rezerve miktar, depo/konum ve stok hareketleri tutulmalıdır. İlk MVP'de malzeme kısıtları plan başlangıcında yeterli stok kontrolü şeklinde uygulanabilir; zaman içinde malzeme ihtiyaç planlaması geliştirilebilir.

### FR-06 — Vardiya ve takvim
Vardiyalar, tatiller, makine çalışma pencereleri, bakım ve planlı duruşlar tanımlanmalıdır. Gece yarısını aşan vardiyalar doğru modellenmelidir.

### FR-07 — Optimizasyon
Kullanıcı seçilen siparişler ve zaman ufku için optimizasyon çalıştırabilmelidir. Motor; makine uyumluluğu, kapasite, operasyon önceliği, bakım ve vardiya kısıtlarına uymalıdır.

### FR-08 — Senaryo yönetimi
En az iki plan senaryosu karşılaştırılabilmelidir. Senaryolar birbirinin verisini değiştirmemeli; taslak olarak saklanmalıdır.

### FR-09 — Plan onayı
Optimizasyon sonucu taslak plan olarak kaydedilmelidir. Yetkili kullanıcı onaylamadan aktif plana dönüşmemelidir. Onay, kullanıcı ve zaman bilgisiyle kaydedilmelidir.

### FR-10 — Üretim gerçekleşmesi
Operatör veya entegrasyon; iş başlangıcı, duruş, devam, tamamlanma, üretilen miktar, fire miktarı ve duruş nedeni girebilmelidir.

### FR-11 — Yeniden planlama
Arıza, acil sipariş, malzeme eksikliği veya vardiya değişikliği olduğunda sistem kalan işleri yeniden planlayabilmelidir. Başlamış/bitmiş operasyonlar varsayılan olarak sabitlenmelidir.

### FR-12 — Raporlama
Plan-gerçekleşen farkı, gecikme riski, makine kullanım oranı, makespan, üretim miktarı, fire ve enerji verileri raporlanmalıdır.

### FR-13 — Veri içe aktarma
CSV/XLSX şablonları, satır bazlı doğrulama hataları ve içe aktarma özeti sunulmalıdır. Yinelenen kayıtlar güvenli şekilde ele alınmalıdır.

### FR-14 — Audit
Sipariş, makine, stok, plan, plan onayı ve üretim gerçekleşmesi gibi kritik değişiklikler kullanıcı, zaman, eski değer ve yeni değer ile kaydedilmelidir.

## 5. Karma veri toplama gereksinimleri

### Manuel giriş
- Web formları üzerinden sipariş, vardiya, bakım, stok ve gerçekleşen üretim girişi.
- Zorunlu alan, birim ve aralık doğrulamaları.
- Değişiklik kaynağı ve giren kullanıcı kaydı.

### Dosya içe aktarma
- CSV/XLSX şablonları.
- Ön izleme ve doğrulama.
- Hatalı satırların raporlanması.
- Başarılı kayıtların transaction içinde yazılması.

### Otomatik veri (sonraki faz)
- OPC UA: PLC/SCADA'dan makine durumu ve sayaçlar.
- MQTT: IoT gateway üzerinden telemetri.
- ERP/MES: sipariş, stok, üretim emri ve gerçekleşen üretim.
- Her veri noktasında kaynak, zaman damgası, kalite durumu ve birim tutulmalıdır.

Otomatik veri ilk aşamada salt okunur olmalıdır. PLC kontrolü bu ürünün MVP kapsamı değildir.

## 6. Optimizasyon girdileri

Asgari:
- Açık siparişler ve kalan miktarlar.
- Ürünlerin operasyon rotaları.
- Operasyon-makine uyumluluğu.
- Makine kapasite/hız bilgisi.
- Makine çalışma takvimi ve bakım pencereleri.
- Vardiyalar.
- Hazırlık ve geçiş süreleri.
- Malzeme kullanılabilirliği.
- Sipariş teslim tarihleri ve öncelikleri.
- Planlama zaman ufku ve sabitlenecek işler.

Eksik veri varsa motor sessizce varsayım yapmamalı; eksik alanı ve planın güvenilirliğine etkisini göstermelidir.

## 7. Kalite gereksinimleri (NFR)

- Güvenlik: TLS, parola hash'i, RBAC, güvenli oturum, secrets yönetimi.
- İzlenebilirlik: yapılandırılmış log, correlation ID, audit trail.
- Veri bütünlüğü: transaction, foreign key, unique constraint ve migration.
- Performans: normal CRUD işlemleri hızlı olmalı; optimizasyon asenkron job olarak çalışmalı.
- Dayanıklılık: optimizasyon zaman aşımı, iptal ve tekrar deneme yönetimi.
- Açıklanabilirlik: amaç fonksiyonu bileşenleri, kısıt ihlalleri ve çözüm durumu kullanıcıya gösterilmeli.
- Yedekleme: düzenli PostgreSQL yedeği ve geri yükleme testi.
- Çok kiracılık: şirket verileri birbirinden ayrılmalı.
- Kullanılabilirlik: masaüstü öncelikli, tablet uyumlu operatör ekranları.
- Yerelleştirme: Türkçe arayüz; saat dilimi ve ölçü birimleri tesis bazında ayarlanabilir.

## 8. KPI tanımları

- On-time delivery = zamanında tamamlanan sipariş / tamamlanan sipariş.
- Machine utilization = üretken makine süresi / planlı kullanılabilir süre.
- Makespan = plan ufkundaki son tamamlanma zamanı - ilk başlangıç zamanı.
- Schedule adherence = plana uygun gerçekleşen operasyon / gerçekleşen operasyon.
- Scrap rate = fire miktarı / toplam üretilen miktar.
- Energy per unit = tüketilen enerji / iyi ürün miktarı.
- OEE = Availability × Performance × Quality; veri yeterli değilse hesaplanmamalı, tahmini değer gibi sunulmamalıdır.

## 9. Kabul kriterleri

MVP kabul edilebilir sayılabilmesi için:
1. Kullanıcı sipariş, makine, rota, vardiya ve stok tanımlayabilmeli.
2. Sistem uyumsuz makineye operasyon atamamalı.
3. Makine aynı zaman aralığında iki işe atanamamalı.
4. Bakım/kapalı zaman penceresinde iş planlanmamalı.
5. Operasyon öncelik ilişkileri korunmalı.
6. Plan Gantt üzerinde gösterilmeli.
7. Taslak plan onaylanıp sürümlenebilmeli.
8. Plan-gerçekleşen kayıtları tutulmalı.
9. Optimizasyon sonucu ve girdi seti tekrar incelenebilmeli.
10. Hatalı/eksik veri kullanıcıya açıkça bildirilmelidir.

## 10. Fabrika keşfinde cevaplanması gereken sorular

- Halı üretiminde gerçek operasyon rotası nedir?
- Dokuma makinesi türleri ve ürün uyumlulukları nelerdir?
- Üretim miktarı hangi birimle ölçülüyor: m², metre, adet, kg?
- Desen, en, hav yüksekliği, iplik türü ve renk değişimi makine hızını etkiliyor mu?
- Ürün değişiminde hazırlık/temizlik/ayar süresi var mı?
- Fire ve yeniden işleme nasıl kaydediliyor?
- Vardiyalar ve fazla mesai kuralları nelerdir?
- Hangi ERP/MES/Excel dosyaları kullanılıyor?
- Makine duruşları hangi kodlarla tutuluyor?
- Hangi siparişler kısmi teslim edilebilir?
- Hammadde ikamesi mümkün mü, kim onaylar?
- Üretim müdürü planı hangi kriterlere göre değerlendiriyor?
