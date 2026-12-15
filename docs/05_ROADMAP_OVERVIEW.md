# Antigravity Uyumlu Geliştirme Yol Haritası

## Yol haritası ilkeleri
- Faz sırası korunur; güvenlik, test, gözlemlenebilirlik ve performans her fazda uygulanır. Son faza ertelenmez.
- Önce veri kalitesi ve deterministik çizelgeleme; sonra tahmin ve dinamik optimizasyon.
- Her faz küçük, test edilebilir dikey dilimlere bölünür.
- Gerçek fabrika parametreleri keşif ve onay olmadan kod içine sabitlenmez.
- Bir fazın kabul kriterleri kanıtlanmadan sonraki faz başlamaz.

## Faz planı
| Faz | Sonuç | Tahmini süre* | Ana kapı |
|---|---|---:|---|
| 1 | Fabrika keşfi, veri sözlüğü, süreç haritası | 1–2 hf | Veri güvenilirliği ve sahipleri |
| 2 | Güvenli temel, auth/tenant, DB, CI, audit | 2–3 hf | Yetki ve veri bütünlüğü testleri |
| 3 | Sipariş, BOM, stok, CSV/XLSX import | 2–3 hf | Doğru stok ve import güvenliği |
| 4 | OR-Tools ilk çizelgeleme motoru | 3–4 hf | Hard constraint doğruluğu |
| 5 | Gantt, senaryo karşılaştırma, onay | 2–3 hf | Planın insan tarafından onayı |
| 6 | Gerçekleşen üretim, duruşlar, KPI | 2–3 hf | Plan-gerçekleşen izlenebilirliği |
| 7 | Tahmin modelleri (veri yeterliyse) | 3–5 hf | ML baseline'dan anlamlı iyileşme |
| 8 | ERP/MES/OPC UA/MQTT read-only entegrasyon | 3–6 hf | OT güvenlik ve veri kalitesi |
| 9 | Olay bazlı dinamik yeniden planlama | 2–4 hf | Kontrollü değişiklik ve insan onayı |
| 10 | Pilot, yük testi, güvenlik değerlendirmesi, sertleştirme | 3–5 hf | Pilot KPI ve operasyonel hazır oluş |

*Takvim tahminidir; veri hazırlığı, ekip ve entegrasyon erişimine göre değişir.

## Her fazda zorunlu ortak iş paketleri
1. Gereksinim ve kabul kriteri.
2. Veri modeli/API etkisi ve migration planı.
3. Yetkilendirme/tenant izolasyonu kontrolü.
4. Unit + integration + negatif testler.
5. Log/metric/trace ve hata senaryoları.
6. Performans etkisi ve ölçüm.
7. Doküman, ADR ve faz kanıtı.

## Global geçiş kapıları
- **G0 — Veri:** Kaynak, birim, zaman damgası, doğruluk ve veri sahibi biliniyor.
- **G1 — Güvenli temel:** Auth, RBAC, tenant/site isolation, audit ve migration kontrolleri testli.
- **G2 — Solver doğruluğu:** Makine uyumu, çakışma, öncelik, bakım ve vardiya kısıtları testli.
- **G3 — İnsan onayı:** Taslak/senaryo/onay/aktif sürüm akışı ve audit çalışıyor.
- **G4 — Operasyonel veri:** Gerçekleşen veri kalitesi ve KPI hesapları doğrulanmış.
- **G5 — Pilot:** Güvenlik, performans, yedek/geri yükleme, kullanıcı kabulü ve fayda ölçümü tamam.

## MVP sınırı
Faz 1–6 sonunda tek pilot tesis için sipariş, ana veri, stok görünürlüğü, çizelgeleme, Gantt, insan onayı, gerçekleşen üretim ve temel KPI. Faz 7–9 ileri sürüm; veri/operasyon hazır değilse ertelenir.

## Kritik ürün ilkeleri
- ML olmadan da değer üreten OR-Tools tabanlı sistem.
- Solver sonucu OPTIMAL/FEASIBLE/INFEASIBLE vb. doğru etiketlenir.
- Eksik veri sessizce varsayılmaz; plan güvenilirliği etkisi açıklanır.
- PLC yazma/kontrolü kapsam dışı kalır.
- Çok kiracılık ilk günden tasarımda; pilot tek tenant olsa bile sorgular tenant/site scope uygular.
