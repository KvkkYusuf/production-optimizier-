# Faz 10 — Fabrika Pilotu, Güvenlik ve Yayına Hazırlık

## Hedef
Sistemi kontrollü pilot ortamında doğrulamak, operasyonel riskleri azaltmak ve ticari ürüne hazırlamak.

## Pilot hazırlığı
- [ ] Pilot ürün ailesi ve makineleri seç.
- [ ] Pilot öncesi KPI baz dönemini ölç.
- [ ] Kullanıcı ve sorumlulukları belirle.
- [ ] Veri giriş eğitimini ver.
- [ ] İlk dönemde öneri modu kullan; mevcut planın yerine otomatik geçme.
- [ ] Üretim müdürü ve operatör geri bildirimini kaydet.

## Teknik sertleştirme
- [ ] Yetki ve tenant izolasyon testleri.
- [ ] Yük ve performans testi.
- [ ] Yedekleme/geri yükleme testi.
- [ ] Log, alarm ve hata takibi.
- [ ] Secrets ve TLS kontrolü.
- [ ] Dosya yükleme güvenliği.
- [ ] Worker retry ve idempotency.
- [ ] Veritabanı migration geri dönüş planı.
- [ ] Kullanıcı kabul testi.
- [ ] Felaket kurtarma ve destek prosedürü.

## Pilot değerlendirmesi
Baz dönem ve pilot dönem için:
- Zamanında teslimat.
- Makine kullanım oranı.
- Makespan.
- Fazla mesai.
- Plan uyumu.
- Fire oranı.
- Enerji/birim (ölçüm varsa).

## Kabul kriterleri
- Kritik güvenlik açığı bulunmamalı.
- Pilot kullanıcılar temel iş akışlarını tamamlayabilmeli.
- Optimizasyon sonuçları üretim ekibi tarafından incelenebilir ve açıklanabilir olmalı.
- KPI sonuçları ölçüm yöntemi ve veri kalitesiyle birlikte raporlanmalı.
- Pilot başarısı yalnızca tahmin veya simülasyonla değil, gerçek üretim verisiyle değerlendirilmelidir.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.


### Pilot çıkış koşulları
- Güvenlik baseline ve release checklist tamamlanır.
- Load test raporu p50/p95/p99, throughput, CPU/RAM, DB ve solver metriklerini içerir.
- Yedekten geri yükleme tatbikatı başarıyla tamamlanır.
- Kritik/yüksek güvenlik bulgusu açık kalmaz veya yazılı risk kabulü alınır.
- OT entegrasyonlarında read-only ve ağ segmentasyonu doğrulanır.
- Üretim müdürü/operatör kabulü ve baz KPI karşılaştırması belgelenir.
