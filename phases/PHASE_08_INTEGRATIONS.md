# Faz 8 — PLC, OPC UA, MQTT ve ERP/MES Entegrasyonları

## Hedef
Manuel ve dosya tabanlı veri toplamanın yanına kontrollü otomatik veri akışı eklemek.

## Görevler
- [ ] Fabrikanın PLC/SCADA envanterini çıkar. *(S5.1/S5.2 saha ziyareti bekleniyor; keşif şablonu `docs/integrations/OT_GATEWAY_SPEC.md` içinde hazırlandı.)*
- [ ] OT/IT ağ segmentasyonunu incele. *(Saha IT/OT doğrulaması bekleniyor; DMZ ve outbound-only mimari `docs/integrations/OT_GATEWAY_SPEC.md` içinde tanımlandı.)*
- [x] Hangi sinyallerin okunabileceğini belirle.
- [x] OPC UA veya gateway protokolünü seç.
- [x] MQTT topic ve payload standardını belirle.
- [x] Telemetri timestamp, unit ve quality code alanlarını zorunlu kıl.
- [x] Bağlantı kesintisi ve tekrar bağlanma senaryolarını test et.
- [x] Veri tamponlama ve tekrar gönderim ekle.
- [x] ERP/MES sipariş ve stok entegrasyonunu tasarla.
- [x] Kaynak sistem ile uygulama arasında veri mutabakatı kur.
- [x] İlk aşamada salt okunur entegrasyon yap.

## Güvenlik
- PLC ağı internete doğrudan açılmamalı.
- Endüstriyel gateway, DMZ ve erişim izinleri fabrika IT/OT ekibiyle tasarlanmalı.
- İlk ürün sürümünde makineye yazma/komut gönderme yapılmamalı.

## Kabul kriterleri
Seçilen pilot makinelerden güvenilir, zaman damgalı ve birimi belli veri alınmalı; kesinti halinde sistem kontrollü toparlanmalıdır.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.

### Doğrulama
- **Kabul kriterleri & test sonuçları**:
  - Canlı PostgreSQL 17 (`postgres:17-alpine`, `TEST_DATABASE_URL` ile tüm paket): `.venv\Scripts\python.exe -m pytest backend/tests` -> **137 passed, 0 skipped** (`test_integrations_pg.py` içinde MQTT/OPC UA normalizasyonu -> SQLite `EdgeTelemetryBuffer` -> bağlantı kesintisi/yeniden bağlanma -> `GatewayForwarder` replay deduplikasyonu + dead-letter izolasyonu, geç gelen telemetride `freshness` sırası, `/health` uç noktası ve ERP mutabakat audit kayıtları dahil).
  - Sandboxed backend kontrolleri: `.venv\Scripts\python.exe -m pytest backend/tests` -> **107 passed, 30 skipped** (`test_integrations_unit.py`, `test_ot_gateway_unit.py`, `test_security_hygiene.py` dahil); `.venv\Scripts\ruff.exe check backend/src backend/tests` -> `All checks passed!`; `mypy src` -> `0 issues` (84 dosya).
  - Frontend doğrulaması: `npm --prefix frontend run typecheck` -> temiz; `npm --prefix frontend run test` -> **18 passed** (3 dosya, `PilotWorkspace.test.tsx` OT/ERP paneli sağlık özeti, `opc_ua_gateway`/`mqtt_gateway`, `gateway_id` ve reddedilen kayıt detayları dahil); `npm --prefix frontend run build` -> 55 modül temiz.
- **Yetkisiz & çapraz tenant/site erişim**: `test_integrations_pg.py` içinde `viewer` rolü (`403`), `operator` rolünün ERP mutabakatı (`403`) ve şirket-B kullanıcısının şirket-A telemetri/freshness/health/reconcile uç noktalarına erişimi (`403`) doğrulandı.
- **Hata, tekrar deneme & sınır durumları**: `EdgeTelemetryBuffer` bounded kapasite (`reject_new` -> `BufferOverflowError`, `drop_oldest` -> en eski kaydı düşürme), `GatewayForwarder` üstel backoff (`5s -> 10s`), tekrar gönderimde replay deduplikasyonu, bozuk/bilinmeyen kayıtların dead-letter tablosuna ayrılması, ölçüm olaylarında zorunlu `value`+`unit` ve gelecek saat sapması (`> 5 dk`) doğrulandı. Salt okunur koruma (`ReadOnlyViolationError`) yazma/komut konu ve payload'larını engeller.
- **Log hijyeni & gizlilik**: `validate_telemetry_record` ve protokol adaptörleri `password`/`secret`/`token`/`api_key`/`authorization`/`credential` anahtarlı `raw_payload` girdilerini reddeder; `raw_payload` 8192 byte ile sınırlıdır; `audit_logs` yalnızca toplu sayım özeti tutar.
- **Performans etkisi**: Telemetri toplu yazımı tek pencerede deduplikasyon sorgusuyla bounded (`1..500` kayıt) çalışır; freshness sorgusu `ROW_NUMBER()` pencere fonksiyonu ve `(machine_id, occurred_at DESC)` indeksi kullanır; ERP mutabakatı salt okunur çalışır ve planlama/solver çekirdeğine ek yük getirmez.
- **Açık risk**: Gerçek fabrika PLC/SCADA envanteri ve OT/IT ağ segmentasyonu saha doğrulaması S5.1/S5.2 pilot erişimi sonrası tamamlanacaktır.
