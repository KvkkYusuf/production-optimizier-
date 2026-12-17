# Faz 6 — Gerçekleşen Üretim ve KPI

## Hedef
Planın sahada ne kadar gerçekleştiğini ölçmek ve tahmin/optimizasyon girdilerini iyileştirmek.

## Görevler
- [x] Operatör iş listesi ekranı.
- [x] İş başlat/durdur/tamamla işlemleri.
- [x] Gerçek başlangıç ve bitiş zamanı.
- [x] İyi ürün miktarı ve fire miktarı.
- [x] Duruş süresi ve duruş nedeni.
- [x] Enerji verisi manuel girişi (varsa).
- [x] Plan-gerçekleşen fark raporu.
- [x] Makine kullanım oranı.
- [x] Zamanında teslimat oranı.
- [x] Makespan ve schedule adherence.
- [x] Fire oranı.
- [x] Veri kalite kontrol raporu.

## KPI notları
KPI hesaplarında payda ve zaman aralığı açıkça belirtilmeli. Eksik enerji veya kalite verisi varsa ilgili KPI hesaplanmamalı; tahmini değer gerçek ölçüm gibi gösterilmemelidir.

## Kabul kriterleri
En az bir pilot ürün ailesinde planlanan ve gerçekleşen operasyonlar karşılaştırılabilmelidir.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.

### Doğrulama
- Yazılım/UI/KPI/RBAC kontrolleri sentetik test verileri ve canlı PostgreSQL 17 üzerinde doğrulandı (`pytest` **126 passed, 0 skipped** — `test_execution_feedback_pg.py` `/pause` + RBAC + KPI dahil; `ruff` ve `mypy` 0 hata; frontend `typecheck`, Vitest 17 passed, `build` temiz).
- Gerçek fabrika pilot ürün ailesi Plan-Gerçekleşen karşılaştırması S5.1 / S5.2 fabrika verisi geldikten sonra doğrulanacaktır.
