# Faz 1 — Fabrika Keşif Görüşmesi Rehberi (`phases/PHASE_01_DISCOVERY_DATA.md` + `TR §10`)

Bu rehber, pilot fabrika yetkilileriyle yapılacak keşif görüşmesinde gerçek üretim parametrelerini kayıt altına almak için kullanılır. Tüm yanıtlar ve veri sahipleri yazılı teyit ile doldurulur.

## 1. Üretim Süreci, Rota ve Makine Soruları (`TR §10`)

| # | Keşif Sorusu | Fabrika Yanıtı (`[CEVAP]`) | Veri Sahibi (`[VERİ SAHİBİ]`) | Teyit (`verified`) |
|---|---|---|---|---|
| 1 | Halı üretiminde gerçek operasyon rotası ve sırası nedir? | `[FABRİKA TEYİDİ BEKLENİYOR]` | `................` | `[ ]` |
| 2 | Dokuma / apre / kesim makine türleri, modelleri ve ürün uyumlulukları nelerdir? | `[FABRİKA TEYİDİ BEKLENİYOR]` | `................` | `[ ]` |
| 3 | Üretim miktarı hangi birimle ölçülüyor (`m²`, `metre`, `adet`, `kg`)? İstasyonlar arası birim dönüşümü var mı? | `[FABRİKA TEYİDİ BEKLENİYOR]` | `................` | `[ ]` |
| 4 | Desen, en, hav yüksekliği, iplik türü ve renk değişimi makine hızını (`rate_per_hour`) nasıl etkiliyor? | `[FABRİKA TEYİDİ BEKLENİYOR]` | `................` | `[ ]` |
| 5 | Ürün/desen/renk değişiminde hazırlık, temizlik veya ayar (`setup`) süresi hangi makinelerde sıraya bağlıdır? | `[FABRİKA TEYİDİ BEKLENİYOR]` | `................` | `[ ]` |
| 6 | Fire ve yeniden işleme (rework) nasıl ölçülüyor ve kaydediliyor? | `[FABRİKA TEYİDİ BEKLENİYOR]` | `................` | `[ ]` |
| 7 | Vardiyalar, mola, resmi tatiller ve fazla mesai kuralları (gece yarısını aşan vardiya dahil) nelerdir? | `[FABRİKA TEYİDİ BEKLENİYOR]` | `................` | `[ ]` |
| 8 | Hangi ERP / MES / Excel dosyaları kullanılıyor ve örnek dışa aktarım formatı nedir? | `[FABRİKA TEYİDİ BEKLENİYOR]` | `................` | `[ ]` |
| 9 | Makine duruşları (arıza, planlı bakım, malzeme bekleme) hangi kodlarla ve nerede tutuluyor? | `[FABRİKA TEYİDİ BEKLENİYOR]` | `................` | `[ ]` |
| 10 | Hangi siparişler veya müşteri grupları kısmi teslim edilebilir? | `[FABRİKA TEYİDİ BEKLENİYOR]` | `................` | `[ ]` |
| 11 | Hammadde / iplik ikamesi mümkün mü ve kim onaylar? | `[FABRİKA TEYİDİ BEKLENİYOR]` | `................` | `[ ]` |
| 12 | Üretim müdürü bir üretim planını hangi önceliklere göre "iyi" kabul eder? | `[FABRİKA TEYİDİ BEKLENİYOR]` | `................` | `[ ]` |

## 2. Veri Kaynakları: Manuel Giriş vs Otomatik Toplama Sınırı

| Veri Seti | Hedef CSV Şablonu | Mevcut Kaynak (Excel / ERP / Sözlü) | Pilot Giriş Yöntemi | Güncelleme Sıklığı & Sorumlu |
|---|---|---|---|---|
| Ürün aileleri ve kodları | `products.csv` | `[TEYİT BEKLENİYOR]` | CSV/XLSX sihirbazı | `[TEYİT BEKLENİYOR]` |
| Ürün operasyon rotaları | `product-routing.csv` | `[TEYİT BEKLENİYOR]` | CSV/XLSX / DB | `[TEYİT BEKLENİYOR]` |
| Makine envanteri ve hızları | `machine-capabilities.csv` | `[TEYİT BEKLENİYOR]` | CSV/XLSX sihirbazı | `[TEYİT BEKLENİYOR]` |
| Desen/renk geçiş matrisi | `setup-transitions.csv` | `[TEYİT BEKLENİYOR]` | CSV/XLSX sihirbazı | `[TEYİT BEKLENİYOR]` |
| Vardiya ve duruş takvimi | `shifts.csv`, `downtime.csv` | `[TEYİT BEKLENİYOR]` | CSV/XLSX / Form | `[TEYİT BEKLENİYOR]` |
| Açık siparişler ve terminler | `sample-orders.csv` | `[TEYİT BEKLENİYOR]` | CSV/XLSX sihirbazı | Günlük — Planlamacı |
| Stok ve BOM bakiyeleri | PostgreSQL `materials`, `inventory_*` | `[TEYİT BEKLENİYOR]` | Faz 3 / ERP salt okunur | `[TEYİT BEKLENİYOR]` |
| 3–6 aylık geçmiş üretim kaydı | Tarihsel CSV | `[ ] Var / [ ] Yok` | Salt okunur dışa aktarım | Tek seferlik keşif |
