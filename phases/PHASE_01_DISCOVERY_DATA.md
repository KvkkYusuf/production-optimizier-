# Faz 1 — Fabrika Keşfi ve Veri Hazırlığı

## Hedef
Halı fabrikasının gerçek üretim akışını belgelemek ve optimizasyon için gerekli veri sözlüğünü doğrulamak.

## Görevler
- [ ] Fabrika yetkilileriyle üretim süreci görüşmesi yap.
- [ ] Üretim akış şemasını çıkar.
- [ ] Ürün ailelerini ve ürün kodlarını listele.
- [ ] Ürün bazında operasyon rotalarını çıkar.
- [ ] Makine envanterini çıkar: tip, model, kapasite, durum.
- [ ] Hangi makinenin hangi ürün/operasyonu yapabildiğini doğrula.
- [ ] Makine hızlarını ve hız birimlerini kaydet.
- [ ] Hazırlık, desen/renk değişimi ve temizlik sürelerini öğren.
- [ ] Vardiya, mola, tatil ve fazla mesai kurallarını öğren.
- [ ] Bakım ve arıza kayıtlarını incele.
- [ ] Sipariş Excel/ERP örneklerini al.
- [ ] Stok ve BOM verilerinin kaynağını belirle.
- [ ] Üretim miktarı ve fire birimlerini standartlaştır.
- [ ] 3–6 aylık geçmiş üretim verisi bulunup bulunmadığını kontrol et.
- [ ] Manuel girilecek ve otomatik alınacak verileri ayır.
- [ ] Veri sahibi ve güncelleme sorumlularını belirle.

## Çıktılar
- `process-map.md`
- `data-dictionary.xlsx` veya `.csv`
- `machine-capabilities.csv`
- `product-routing.csv`
- `sample-orders.csv`
- Veri kalitesi raporu
- Pilot kapsamı ve KPI baz ölçümü

## Kabul kriterleri
- En az bir ürün ailesinin rotası doğrulanmış olmalı.
- Pilot makinelerin kapasite ve uyumluluğu teyit edilmeli.
- Birimlerin anlamı net olmalı.
- Eksik ve güvenilmez veriler açıkça listelenmeli.

## Dikkat
Fabrika verisi yoksa sentetik veriyle yazılım geliştirilebilir; ancak sentetik veriden elde edilen performans gerçek fabrika başarısı olarak sunulmamalıdır.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.

### Hazırlık Durumu (Yazılım & Keşif Seti Hazır — Saha Verisi Bekleniyor)
- Keşif rehberi, veri sözlüğü, süreç haritası ve pilot kapsam şablonları `docs/discovery/` (`factory-interview-guide.md`, `data-dictionary.csv`, `process-map.md`, `pilot-scope-and-baseline.md`) altında hazırlandı.
- 7 dosyalı eksiksiz CSV şablon seti (`products.csv` ve `downtime.csv` dahil), boş makrosuz Excel keşif çalışma kitabı (`data/templates/factory-discovery-workbook.xlsx`), güvenli çıkarıcı/denetleyici CLI (`scripts/discovery_workbook.py`) ve doldurma rehberi `data/templates/README.md` altında oluşturuldu; şablon başlıkları `docs/discovery/data-dictionary.csv` ve yükleyici sözleşmesiyle test edildi.
- Fabrika veri kalitesi denetçisi `scripts/audit_factory_data.py` (`--allow-unverified` dahil dürüst durum mesajlarıyla), birim testleri `backend/tests/test_factory_data_audit.py` + `backend/tests/test_discovery_workbook.py` eklendi ve `data/templates` için dürüst baz rapor `docs/discovery/data-quality-report.md` (`REDDEDİLDİ / EKSİK` — gerçek saha verisi bekleniyor) üretildi.
- Yukarıdaki tüm maddeler gerçek fabrika görüşmesi ve `S5.1`/`S5.2` saha doğrulaması (`verified=true`) tamamlanana kadar bilinçli olarak açık bırakılmıştır.
