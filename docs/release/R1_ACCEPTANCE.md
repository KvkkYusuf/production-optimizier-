# R1 teknik stabilizasyon kabul kapısı (30.12.2026)

- Solver kaynak doğruluğu: `solution_source` (`cp_sat`, `stage1_hybrid`, `edd_fallback`), `solver_status` (ham arama), seçilen taslağın durumu ve yalnız ilgili çözüme ait objective/gap.
- Varsayılan amaçta EDD'den daha kötü ağırlıklı gecikme veya hazırlık sonucu önerilmez. Geçerli baz ile fallback, gerçek optimizasyon iyileşmesi iddiası değildir.
- Snapshot girdisi değişirse yeni run gereklidir. Eski doğrulanamayan kuyruk kayıtları güvenli biçimde reddedilir.
- Production anonim demo endpoint'leri yoktur; UI çalışma modunu `/health` ile belirler, yanıt yoksa pilot moduna geçer. API yanıtları `no-store`.
- Üretim DB ve Redis bağlantıları sertifika doğrulama/kimlik denetimi gerektirir; sahaya özel sertifikalar, yetkiler ve sırlar kurulmadan dağıtım yapılmaz.
- CI: PostgreSQL 17 ve Redis 7 ile ayrı worker, Node 24 frontend, npm dependency audit.
- Bu geçiş gerçek fabrika veri kabulü, saha yük testi, operatör kabulü veya yayın onayı değildir. `STATE.md` güncel test sayıları ve açık saha maddelerini içerir.

## Yerel RC1 doğrulama kanıtı

Taban: `b7e37382d9a2ce4fc4bbcdee1302e4ced92a7e1f` (main). Aşağıdaki ölçümler yerel ve sentetiktir. RC1 uzak geliştirme dalında `62ea789625f0a2bd2c313b703e53a6991be6cbe8` commitinde ve [CI 52700928666](https://github.com/KvkkYusuf/production-optimizier-/actions/runs/52700928666) backend/frontend/imaj build işlerinin tamamı geçti.

| Kontrol | Sonuç |
| --- | --- |
| Python 3.12.16 / pytest 9.0.3, PostgreSQL 17.12 ve Redis 6.2.14 | 174 geçti, 0 başarısız, 0 atlandı; 164,79 s; 3 deprecation uyarısı |
| Son SLO raporlama düzeltmesi | İlgili 12 test yeniden geçti; Ruff ve Mypy (92 kaynak dosya) temiz |
| Migration | 0001–0004 upgrade → downgrade base → upgrade head geçti |
| Node 24.24.0 / npm ci / TypeScript / Vitest / Vite | 21/21 test, build temiz; JS 330,17 kB / gzip 86,97 kB |
| Paket güvenliği | npm audit 0, pip-audit 51 sabit Python paketi / 0 bilinen açık, pip check temiz |
| Gerçek Redis, bağımsız worker | Kuyruktan doğrulanmış taslak üretimi; ayrıca onay/aktivasyon ve tenant/RBAC DB testleri |
| Yerel gerçek HTTP demo | 4/4; 26 sipariş, 52 operasyon; CP-SAT FEASIBLE, EDD farkı 0 ağırlıklı dakika/0 hazırlık dakikası; arıza sırasında 3 bitmiş operasyon sabit |
| Gerçek Chromium / üretim bundle | Demo ve gerçek API, plan değişimi, arıza, 390px ana kontroller; production modunda pilot giriş ve demo isteği yok |
| PostgreSQL gerçek TLS | verify-full kabul; düz metin, yanlış hostname, yanlış parola red |

Son test turunun ardından yalnızca benchmark'ın ölçülmeyen KPI raporlaması ve ilgili test güncellendi; ölçülen veriler değişmedi, ilgili 12 test tekrar geçti. Paket taramaları güncel bilinen kayıtları kapsar; tüm uygulama veya imaj güvenliğinin garantisi değildir.

### R3 küçük sentetik SLO duman testi

- 100 okuma (10 eşzamanlı; TestClient /health ve demo/dataset): p50 32,010 ms, p95 295,766 ms, p99 358,029 ms, 134,05 istek/s, 0 hata.
- PostgreSQL 30 probu: p95 4,048 ms, 0 hata.
- 30 sentetik sipariş, 60 operasyon, 6 s solver bütçesi: 6,095 s toplam duvar süresi; ham UNKNOWN, seçilen FEASIBLE stage1_hybrid; optimum/gap iddiası yok.
- Standart yazma SLO'su, 10k/100k veri, çok süreçli limit ve Web Vitals ölçülmedi. Bu yüzden tüm SLO'lar geçmiş olarak işaretlenmez. Tracemalloc yalnız Python izlenen belleğini kapsar, toplam RAM/RSS değildir.

### Açık yayın/pilot kapıları

- Docker mevcut değil: backend/frontend imajları, production Compose ve Nginx TLS/hardening konfigürasyonu gerçek yığında yeniden test edilmeli; yerel Redis 6.2.14 derlemesi TLS desteklemedi, Redis 7 TLS/auth ve yeniden başlatma/geri alma senaryosu açık.
- PostgreSQL ayrı migration/API/worker en az ayrıcalıklı rollerinin saha konfigürasyonu ve canlı backup/restore tatbikatı yapılmalı.
- Sınırsız liste uçları/sayfalama, Gantt sanallaştırma, prosesler arası rate limit ve temsili 10k/100k SLO kabulü henüz tamamlanmadı.
- Uçtan uca pilot tarayıcı giriş→ithalat→öneri→onay→aktivasyon→gerçekleşen üretim→yeniden planlama UAT; gerçek fabrika veri doğrulaması ve operatör onayı açık. API/DB testleri bu insan/saha kabulünün yerine geçmez.
- Gerçek fabrika/PLC/OT işlemi veya uzaktan yayın yok. S5.1–S5.3 ve dağıtım için açık yetki gerekir.

**Karar:** R1 kod stabilizasyonu yerel olarak kabul edilebilir; R2'nin broker/worker ve DB yaşam döngüsü alt kapıları geçmiştir. RC1, gerçek üretim/yayın kabulü değildir.
