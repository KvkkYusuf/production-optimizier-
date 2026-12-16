# ADR-003: Demo modu — Durum: Kabul edildi (2026-12-16)
- Karar: A aşaması (S1-S3) yalnız yerel makinede, yalnız kurgusal veriyle, login ve veritabanı olmadan çalışır. Faz sırası ROADMAP.md'ye göre değişir.
- Sınır: İnternete açılmaz, gerçek müşteri verisi yüklenmez. Bu aşamada AGENTS.md'deki tenant/yetki/audit şartları ertelenir.
- Alternatif: Önce güvenli temel (satılabilir demo gecikir).
- Güvenlik: S4.1-S4.5 bitmeden gerçek veri yok.
- Performans: Demo ölçümleri gerçek fabrika başarımı sayılmaz.
- Geri dönüş: Solver, veri kaynağından bağımsız bir arayüzle yazılır.
