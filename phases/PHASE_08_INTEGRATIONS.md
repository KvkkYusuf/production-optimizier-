# Faz 8 — PLC, OPC UA, MQTT ve ERP/MES Entegrasyonları

## Hedef
Manuel ve dosya tabanlı veri toplamanın yanına kontrollü otomatik veri akışı eklemek.

## Görevler
- [ ] Fabrikanın PLC/SCADA envanterini çıkar.
- [ ] OT/IT ağ segmentasyonunu incele.
- [ ] Hangi sinyallerin okunabileceğini belirle.
- [ ] OPC UA veya gateway protokolünü seç.
- [ ] MQTT topic ve payload standardını belirle.
- [ ] Telemetri timestamp, unit ve quality code alanlarını zorunlu kıl.
- [ ] Bağlantı kesintisi ve tekrar bağlanma senaryolarını test et.
- [ ] Veri tamponlama ve tekrar gönderim ekle.
- [ ] ERP/MES sipariş ve stok entegrasyonunu tasarla.
- [ ] Kaynak sistem ile uygulama arasında veri mutabakatı kur.
- [ ] İlk aşamada salt okunur entegrasyon yap.

## Güvenlik
- PLC ağı internete doğrudan açılmamalı.
- Endüstriyel gateway, DMZ ve erişim izinleri fabrika IT/OT ekibiyle tasarlanmalı.
- İlk ürün sürümünde makineye yazma/komut gönderme yapılmamalı.

## Kabul kriterleri
Seçilen pilot makinelerden güvenilir, zaman damgalı ve birimi belli veri alınmalı; kesinti halinde sistem kontrollü toparlanmalıdır.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.
