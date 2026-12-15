# Halı Üretimi Yapay Zekâ Destekli Üretim Planlama ve Optimizasyon

Bu paket Antigravity IDE ile kontrollü, token-dostu ve güvenlik/performance kapıları olan geliştirme için düzenlenmiştir.

## Başlangıç
1. Bu klasörü Antigravity'de proje kökü olarak aç.
2. `AGENTS.md` ve `.agents/` klasörünü kökte tut; alt klasöre taşıma.
3. `docs/06_ANTIGRAVITY_USAGE.md` içindeki başlangıç promptunu kullan.
4. `ROADMAP.md` içindeki ilk açık görev kartından başla.
5. Fabrika verisi beklenirken etiketli sentetik veriyle kod yazılabilir; gerçek pilot ve performans iddiası için doğrulanmış veri şarttır.

## İnceleme
Bulgular: `docs/07_REVIEW_REPORT.md` (ajan görevlerinde yüklemeye gerek yok).

## Antigravity yapısı
- `AGENTS.md`: kısa, sürekli aktif proje sözleşmesi.
- `.agents/rules/`: mimari, güvenlik, performans, backend, DB, frontend, optimizasyon, test ve OT kuralları.
- `.agents/skills/`: tekrar kullanılabilir faz yürütme ve güvenli özellik geliştirme prosedürleri.
- `docs/`: ayrıntılı gereksinim ve teknik standartlar.
- `phases/`: sıralı geliştirme görevleri ve faz kabul kriterleri.

## Teknik kararlar
React + TypeScript, FastAPI, PostgreSQL, Redis tabanlı job queue, OR-Tools CP-SAT. MVP modüler monolith; optimizasyon ayrı worker süreci. İlk sürüm plan önerir, insan onayı olmadan aktif etmez. PLC kontrolü yoktur.

## Kritik yeni dokümanlar
- `docs/04_SECURITY_BASELINE.md`: tehdit modeli ve güvenlik kontrolleri.
- `docs/04_PERFORMANCE_SLOS.md`: performans hedefleri ve ölçüm profilleri.
- `docs/05_TEST_STRATEGY.md`: test piramidi ve CI kapıları.
- `docs/06_ANTIGRAVITY_USAGE.md`: IDE kural yapısı ve prompt şablonları.
- `docs/00_PROJECT_CONTROL.md`: projenin tekil kontrol/karar kaynağı.

Önce `docs/00_PROJECT_CONTROL.md` dosyasını oku. Eski `docs/05_ROADMAP_OVERVIEW.md` yol haritası korunmuş ve aşağıdaki Antigravity sürümünde genişletilmiştir.
