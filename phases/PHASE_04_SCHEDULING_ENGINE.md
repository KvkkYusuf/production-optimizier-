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
- [ ] Planlama ufku ve zaman birimini belirle (öneri: dakika).
- [ ] Veritabanından solver input snapshot oluştur.
- [ ] Eksik/veri tutarsızlığı doğrulamalarını yaz.
- [ ] OR-Tools CP-SAT entegrasyonu kur.
- [ ] Operasyon ve alternatif makine interval'larını oluştur.
- [ ] Her makine için NoOverlap kısıtı ekle.
- [ ] Operasyon öncelik kısıtlarını ekle.
- [ ] Bakım ve çalışma takvimini modelle.
- [ ] Teslim gecikmesi değişkenlerini ekle.
- [ ] İlk amaç fonksiyonunu yalnızca gecikme + makespan ile başlat.
- [ ] Solver timeout ve status yönetimini ekle.
- [ ] Sonuçları plan atamalarına dönüştür.
- [ ] Infeasible durum için tanı raporu üret.
- [ ] Küçük doğrulama veri setleri oluştur.

## Test senaryoları
- [ ] Tek makine tek iş.
- [ ] Tek makinede iki iş.
- [ ] Alternatif makineler.
- [ ] Bakım penceresi.
- [ ] Öncelikli operasyon.
- [ ] Teslim tarihi ihlali.
- [ ] Çözüm bulunamaması.
- [ ] Solver timeout.

## Kabul kriterleri
Solver, test veri setlerinde beklenen uygulanabilir planları üretmeli; makine çakışması ve rota ihlali olmamalıdır.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.
