# Halı Üretimi Yapay Zekâ Destekli Üretim Planlama ve Optimizasyon

Halı üretim tesisleri için güvenli, denetlenebilir ve tesis kapsamlı üretim planlama karar destek sistemi.

## Temel İlkeler ve Sınırlar
- **Karar destek (taslak)**: Optimizasyon motoru (OR-Tools CP-SAT) yalnızca taslak plan üretir; üretime geçiş için insan onayı zorunludur.
- **PLC / makine yazma yolu yoktur**: Endüstriyel entegrasyonlar salt okunurdur; makinelere doğrudan komut gönderilmez.
- **Sentetik demo vs gerçek fabrika verisi**: `data/demo/` yalnız yerel demo içindir (`ADR-003`). Gerçek fabrika hızları, rotaları ve KPI kıyası yalnızca sahadan doğrulanmış (`verified=true`) verilerle yapılır.

## Başlıca Referanslar
- [`00_README.md`](00_README.md) — Paket yapısı ve teknik özet
- [`AGENTS.md`](AGENTS.md) — Mimari ve güvenlik sözleşmesi
- [`ROADMAP.md`](ROADMAP.md) — Aşama A (Demo), Aşama B (Pilot Hazırlığı), Aşama C (Pilot)
- [`STATE.md`](STATE.md) — Güncel proje durumu ve doğrulama kayıtları

## Hızlı Başlangıç

### 1. Yerel Demo ve Sentetik Laboratuvar Veri Seti (Sentetik Veri)
Geliştirme: Python 3.12 ve Node.js 24.15+ (24.x); frontend `npm ci` ile kilit dosyasından, backend `python -m pip install -c backend/constraints-py312.txt -e "./backend[dev]"` ile doğrulanmış sürümlerden kurulur. Üretim (`APP_ENV=production`) yalnız pilot çalışma alanını açar, anonim demo uç noktalarını kaydetmez.
```powershell
.\scripts\start_demo.ps1
# End-to-end canlı HTTP provası (harici bağlantı gerektirmez):
.\.venv\Scripts\python.exe scripts/rehearse_demo.py
```
- Genişletilmiş 3 aşamalı (`WEAVE -> COAT -> FINISH`) sentetik laboratuvar seti (`12` ürün, `10` makine, `30` sipariş, doldurulmuş `.xlsx` çalışma kitabı ve Pilot UI `ImportWizard` CSV'leri): [`data/synthetic_pilot/`](data/synthetic_pilot/README.md) (`scripts/generate_synthetic_dataset.py` ile yeniden üretilir; `scripts/seed_synthetic_pilot_db.py` ile yalnızca üretim dışı PostgreSQL ortamına idempotent yüklenir; `verified=false`, gerçek fabrika verisi değildir).

### 2. Faz 1 — Fabrika Keşfi ve Veri Toplama (`S5.2`)
Elinde hazır Excel/CSV dosyası yoksa sahaya göndermek için boş çalışma kitabı hazır:
- Excel şablonu: [`data/templates/factory-discovery-workbook.xlsx`](data/templates/factory-discovery-workbook.xlsx)
- CSV şablonları ve doldurma kuralları: [`data/templates/README.md`](data/templates/README.md)
- Keşif görüşmesi ve süreç şablonları: [`docs/discovery/`](docs/discovery/)

Fabrika tarafından doldurulan `.xlsx` dosyasını güvenli biçimde çıkarıp Faz 1 kabul kapısından geçirmek için:
```powershell
.\.venv\Scripts\python.exe scripts/discovery_workbook.py extract-and-audit `
  --workbook <doldurulmus_dosya.xlsx> `
  --out-dir data/real/<tesis> `
  --markdown-out docs/discovery/data-quality-report.md
```

### 3. Pilot ve Canlı Ortam Kurulumu (`PostgreSQL 17` + `Redis 7`)
```powershell
docker compose up -d
# Alembic migration ve ilk pilot şirket/tesis/kullanıcı kurulumu:
.\.venv\Scripts\python.exe scripts/bootstrap_pilot_site.py --company "<Sirket>" --site "<Tesis>" --admin-email admin@example.com
```
- TLS/HSTS reverse proxy, ayrı Dramatiq worker ve üretim konteyner şablonları: [`deploy/README.md`](deploy/README.md) (`deploy/docker-compose.prod.yml`, `deploy/nginx.conf`, `backend/Dockerfile`, `frontend/Dockerfile`)
- Sürekli entegrasyon kapıları (lint, strict mypy, Alembic round-trip, PostgreSQL 17 ve Redis 7 ayrı worker testi, demo provası, backend/frontend bağımlılık taramaları, konteyner derleme): [`.github/workflows/ci.yml`](.github/workflows/ci.yml)
- Güvenlik, KVKK, yedekleme/kurtarma ve UAT dokümanları [`docs/compliance/`](docs/compliance/) altındadır.
