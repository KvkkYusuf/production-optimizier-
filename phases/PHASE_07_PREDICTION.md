# Faz 7 — Makine Öğrenmesi Tahmin Modelleri

## Hedef
Yeterli ve temiz geçmiş veri oluştuktan sonra optimizasyon motoruna daha isabetli süre ve kaynak tahminleri sağlamak.

## Ön koşul
Yeterli sayıda üretim gerçekleşmesi, ürün/makine özellikleri ve zaman damgası bulunmalı. Veri miktarı ve kalitesi değerlendirilmeden model eğitimi başlatılmamalı.

## Olası modeller
- Üretim süresi: Random Forest, XGBoost/LightGBM.
- Talep tahmini: basit baseline, ardından zaman serisi modelleri.
- Duruş/anomali: Isolation Forest veya kurallı eşik modeli.
- Gecikme riski: sınıflandırma modeli.

## Görevler
- [ ] Veri kalite ve eksik değer analizi.
- [ ] Eğitim/validasyon/test ayrımını zamana göre yap.
- [ ] Baseline model kur.
- [ ] Özellikleri belirle: ürün, makine, miktar, desen, en, vardiya vb.
- [ ] Veri sızıntısını engelle.
- [ ] MAE/RMSE veya uygun metriklerle değerlendir.
- [ ] Tahmin belirsizliğini incele.
- [ ] Model versiyonlama ve kayıt sistemi ekle.
- [ ] Tahminleri optimizasyon motoruna aktar.
- [ ] Model drift ve performans takibi ekle.

## Kabul kriterleri
ML modeli basit baseline'dan anlamlı şekilde iyi performans göstermeli; tahmin hatası ve belirsizliği planlama ekranında izlenebilmelidir. Yeterli veri yoksa standart süreler kullanılmaya devam edilmelidir.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.
