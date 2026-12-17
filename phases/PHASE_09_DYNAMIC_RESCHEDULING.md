# Faz 9 — Dinamik Yeniden Planlama

## Hedef
Üretim koşulları değiştiğinde kalan işleri tekrar optimize etmek ve plan değişikliklerini kontrollü sunmak.

## Olaylar
- Makine arızası.
- Planlı/plansız bakım.
- Acil sipariş.
- Hammadde gecikmesi veya stok düzeltmesi.
- Vardiya/personel değişikliği.
- Gerçek üretim hızının plandan sapması.

## Görevler
- [x] Olay kayıt modelini oluştur.
- [x] Yeniden planlama tetikleyicilerini tanımla.
- [x] Tamamlanmış işleri sabitle.
- [x] Devam eden işlerin kalan süresini hesapla.
- [x] Kalan işleri solver'a gönder.
- [x] Önceki plana göre değişiklik cezası ekle.
- [x] Plan değişikliklerini görsel karşılaştır.
- [x] Gecikme ve maliyet etkisini hesapla.
- [x] Kullanıcı onayı olmadan aktif planı değiştirme.
- [x] Olay ve karar geçmişini audit et.

## Kabul kriterleri
Bir makine arızası senaryosunda tamamlanan işler sabit kalmalı; kalan işler için yeni uygulanabilir plan üretilebilmeli ve değişiklik etkisi kullanıcıya gösterilmelidir.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.

### Doğrulama
- **Kabul kriterleri & test sonuçları**:
  - Canlı PostgreSQL 17 (`postgres:17-alpine`, `TEST_DATABASE_URL` ile tüm paket): `.\.venv\Scripts\python.exe -m pytest backend/tests -q` -> **143 passed, 0 skipped** (`0003_reschedule_events` temiz upgrade/downgrade/upgrade, Faz 6 gerçekleşme entegrasyonu, `breakdown`/`urgent_order`/`material_delay`/`speed_deviation`/`shift_change` tetikleyici algılama, acil sipariş ekleme, olay kapatma/`rescheduled` geçişi, opsiyonel birim oranlarla maliyet etkisi, taslak üretip aktif planı koruma ve karar geçmişi dahil).
  - Sandboxed backend kontrolleri: `.\.venv\Scripts\python.exe -m pytest backend/tests -q` -> **110 passed, 33 skipped**; `.\.venv\Scripts\ruff.exe check backend/src backend/tests` -> `All checks passed!`; `mypy src` -> `0 issues` (84 dosya).
  - Frontend doğrulaması: `npm --prefix frontend run typecheck` -> temiz; `npm --prefix frontend run test` -> **18 passed** (3 dosya, `PilotWorkspace.test.tsx` tetikleyici bannerı, operasyonel olay kaydı, maliyet etkisi, kalan süre, görsel eski/yeni zaman çubukları, taslağı plan panosunda açma ve karar geçmişi dahil); `npm --prefix frontend run build` -> 55 modül temiz.
- **Yetkisiz & çapraz tenant/site erişim**: `test_db_rescheduling_unit.py`, `test_db_rescheduling_pg.py` ve `test_migrations.py` içinde `viewer`/`operator` yazma reddi (`403`), `maintenance` yeniden planlama reddi (`403`), şirket-B / atanmamış tesis erişim reddi (`403`) ve `fk_reschedule_events_company_site` bileşik FK engeli doğrulandı.
- **Hata, tekrar deneme & sınır durumları**: Ters tarih aralığı (`ends_at <= occurred_at` -> `422`), aktif plan yoksa `409 Conflict`, kapalı olayı tekrar dismiss etme `409 Conflict`, boş/eksik veri veya `INFEASIBLE` senaryoda aktif planın bozulmaması, tamamlanmış sipariş satırlarında `assigned_quantity > 0` korunumu ve erken tamamlanan işlerin takvim doğrulaması doğrulandı.
- **Gizlilik / log hijyeni**: `_validate_event_details` `details` JSON yükünde `password`/`token`/`secret`/`api_key`/`authorization`/`cookie`/`credential` anahtarlarını (`422`) ve `> 8192` byte yükleri reddeder; `audit_logs` ham secret/KVK içermez.
- **Performans etkisi**: Tetikleyici taraması aktif plan atamaları, açık siparişler ve `reschedule_events` üzerinde tek geçişli site-kapsamlı sorgularla çalışır (`idx_reschedule_events_site_time`); birim maliyet oranları girilmediğinde sabit varsayım uydurulmaz ve parasal maliyet alanları `None` döndürülür.
- **Açık risk**: Gerçek fabrika üretim verisi ve işletme maliyet oranları S5.1/S5.2 saha keşfi sonrası doğrulanacaktır.
