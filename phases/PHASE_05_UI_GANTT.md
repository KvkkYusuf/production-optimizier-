# Faz 5 — Planlama Arayüzü ve Gantt

## Hedef
Planlamacının optimizasyon sonucunu anlayabilmesi, karşılaştırabilmesi ve onaylayabilmesi.

## Görevler
- [x] Planlama ufku seçimi ekranı.
- [x] Sipariş kapsamı seçimi.
- [x] Optimizasyon hedefi/öncelik ayarı.
- [x] Optimizasyon job başlatma.
- [x] Job durumu ve ilerleme görünümü.
- [x] Gantt çizelgesi.
- [x] Makine satırları ve zaman ekseni.
- [x] Sipariş/operasyon detay paneli.
- [x] Taslak plan ve sürüm numarası.
- [x] Mevcut plan ile önerilen plan karşılaştırması.
- [x] Plan onaylama akışı.
- [x] Onaylayan kullanıcı ve zaman kaydı.
- [x] PDF/Excel plan çıktısı (gerekiyorsa).

## Kullanıcı deneyimi kuralları
- Solver sonucu `OPTIMAL`, `FEASIBLE`, `INFEASIBLE`, `UNKNOWN` olarak açık gösterilmeli.
- Planın hangi kısıtları dikkate aldığı açıklanmalı.
- Eksik veri ve varsayımlar gösterilmeli.
- Kullanıcı planı onaylamadan aktif plana geçmemeli.
- Renk tek başına anlam taşımamalı; etiket ve ikon da kullanılmalı.

## Kabul kriterleri
Üretim müdürü planı inceleyebilmeli, taslak planı onaylayabilmeli ve geçmiş sürümlere dönebilmelidir.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.

### Doğrulama
- **Kabul kriterleri & test sonuçları**:
  - Canlı PostgreSQL 17 (`postgres:17-alpine`, `TEST_DATABASE_URL`): `.\.venv\Scripts\python.exe -m pytest backend/tests -q` -> **149 passed, 0 skipped** (`test_phase5_plan_view_pg.py`, `test_plan_approval_pg.py`, `test_plan_lifecycle_unit.py`, `test_phase5_plan_view_unit.py` dahil; Gantt schedule görünümü, KPI karşılaştırma, `restore-draft`, formül korumalı UTF-8 BOM CSV çıktısı, self-approval engeli ve tek aktif plan geçişi doğrulandı).
  - Sandboxed backend kontrolleri: `pytest backend/tests -q` -> **113 passed, 36 skipped**; `ruff check backend/src backend/tests scripts` -> `All checks passed!`; `mypy --config-file backend/pyproject.toml backend/src` -> `0 issues` (90 dosya).
  - Frontend doğrulaması: `npm --prefix frontend run typecheck` -> temiz; `npm --prefix frontend run test` -> **19 passed** (`PilotWorkspace.test.tsx` içinde `PilotOptimizationPanel`, `PilotPlanBoard`, `PilotGanttChart`, `PilotPlanComparePanel`, CSV dışa aktarma ve onay/aktivasyon akışları dahil); `npm --prefix frontend run build` -> 56 modül temiz.
- **Yetkisiz & çapraz tenant/site erişim**: `test_phase5_plan_view_pg.py` ve `test_plan_approval_pg.py` içinde `planner`'ın kendi taslağını onaylayamaması (`403`), `viewer` reddi (`403`) ve şirket-B erişim reddi (`404`/`403`) doğrulandı.
- **Hata, tekrar deneme & sınır durumları**: Eski `row_version` ile onay/aktivasyon `409 Conflict` döndürür; `uq_active_plan` tesis başına tek aktif planı zorunlu kılar; CSV çıktısında `=`, `+`, `-`, `@` önekli hücreler nötralize edilir.
- **Gizlilik / log hijyeni**: Onay/aktivasyon/geri yükleme işlemleri `audit_logs` içinde kullanıcı ve sürüm bilgisiyle kaydedilir; gizli veri içermez.
- **Performans etkisi**: `/plans/{id}/schedule` ve `/plans/{id}/compare` site kapsamlı tek geçişli join sorguları kullanır.
- **Açık risk**: Gerçek fabrika üretim müdürü kullanıcı kabulü `S5.3` pilot çalışmasında doğrulanacaktır.
