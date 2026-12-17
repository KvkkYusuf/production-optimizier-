# Faz 4 — İlk Optimizasyon Motoru

## Hedef
Kısıtları ihlal etmeyen uygulanabilir üretim çizelgesi oluşturmak.

## İlk kapsam
- Tek tesis.
- Sınırlı ürün ailesi.
- Sabit üretim süreleri.
- Operasyonlar kesintisiz interval.
- Makine uyumluluğu.
- Makine çakışmama.
- Operasyon önceliği.
- Bakım/kapalı zaman penceresi.
- Vardiya takvimi.
- Teslim tarihi gecikmesi.

## Görevler
- [x] Planlama ufku ve zaman birimini belirle (öneri: dakika).
- [x] Veritabanından solver input snapshot oluştur.
- [x] Eksik/veri tutarsızlığı doğrulamalarını yaz.
- [x] OR-Tools CP-SAT entegrasyonu kur.
- [x] Operasyon ve alternatif makine interval'larını oluştur.
- [x] Her makine için NoOverlap kısıtı ekle.
- [x] Operasyon öncelik kısıtlarını ekle.
- [x] Bakım ve çalışma takvimini modelle.
- [x] Teslim gecikmesi değişkenlerini ekle.
- [x] İlk amaç fonksiyonunu yalnızca gecikme + makespan ile başlat.
- [x] Solver timeout ve status yönetimini ekle.
- [x] Sonuçları plan atamalarına dönüştür.
- [x] Infeasible durum için tanı raporu üret.
- [x] Küçük doğrulama veri setleri oluştur.

## Test senaryoları
- [x] Tek makine tek iş.
- [x] Tek makinede iki iş.
- [x] Alternatif makineler.
- [x] Bakım penceresi.
- [x] Öncelikli operasyon.
- [x] Teslim tarihi ihlali.
- [x] Çözüm bulunamaması.
- [x] Solver timeout.

## Kabul kriterleri
Solver, test veri setlerinde beklenen uygulanabilir planları üretmeli; makine çakışması ve rota ihlali olmamalıdır.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.

### Doğrulama
- **Kabul kriterleri & test sonuçları**:
  - Canlı PostgreSQL 17 (`postgres:17-alpine`, `TEST_DATABASE_URL`): `.\.venv\Scripts\python.exe -m pytest backend/tests -q` -> **149 passed, 0 skipped** (`test_cpsat_scheduler.py`, `test_optimization_runs_pg.py`, `test_optimization_worker_unit.py`, `test_calendar_spike.py`, `test_comparison.py` dahil).
  - Sandboxed backend kontrolleri: `pytest backend/tests -q` -> **113 passed, 36 skipped**; `ruff check backend/src backend/tests scripts` -> `All checks passed!`; `mypy --config-file backend/pyproject.toml backend/src` -> `0 issues` (90 dosya).
- **Yetkisiz & çapraz tenant/site erişim**: `test_optimization_runs_pg.py` içinde `viewer` çalıştırma reddi (`403`), worker içinde kullanıcı pasifleşince `AUTHORIZATION_REVOKED` reddi ve şirket-B `run_id` izolasyonu (`404`) doğrulandı.
- **Hata, tekrar deneme & sınır durumları**: Eksik veri `INCOMPLETE_DATA` (`422` / `failed`), `INFEASIBLE` tanı raporu, kooperatif iptal (`cancelled`), bounded `max_time_seconds` (`1..300 s`), `Idempotency-Key` tekrar koruması ve geçici worker hatası yeniden denemesi doğrulandı.
- **Gizlilik / log hijyeni**: Dramatiq kuyruğuna yalnızca `run_id` gönderilir (`test_optimization_worker_unit.py`); snapshot ve audit kayıtlarında ham secret/KVK yoktur.
- **Performans etkisi**: Sentetik 12 sipariş / 24 operasyon benchmark'ında CP-SAT `OPTIMAL` `1.133 s` (`0.285 MiB` `tracemalloc`) ölçüldü.
- **Açık risk**: Gerçek fabrika makine hızları, geçiş matrisleri ve vardiya kuralları `S5.2` saha onayı sonrası modele aktarılacaktır.
