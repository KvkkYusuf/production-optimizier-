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
