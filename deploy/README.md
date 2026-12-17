# Pilot / Canlı Ortam Dağıtım Rehberi

Bu klasör `APP_ENV=production` altında TLS/HSTS sonlandırmalı konteyner yığını (`proxy`, `api`, `worker`, `db`, `redis`) şablonlarını içerir.

## 1. Ön Koşullar ve Ortam Değişkenleri

`deploy/.env` dosyasını oluşturun (repoya commit edilmez) ve aşağıdaki zorunlu alanları doldurun:

```env
POSTGRES_USER=app
POSTGRES_PASSWORD=<guclu-veritabani-parolasi>
POSTGRES_DB=carpet
DATABASE_URL=postgresql+psycopg://app:<guclu-veritabani-parolasi>@db:5432/carpet
REDIS_URL=redis://redis:6379/0
SESSION_CSRF_SECRET=<en-az-32-byte-rastgele-hex>
ALLOWED_ORIGINS=https://planlama.fabrika.internal
```

Güçlü `SESSION_CSRF_SECRET` üretmek için:
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

## 2. TLS Sertifikaları

`deploy/certs/` klasörüne aşağıdaki iki dosyayı salt okunur olarak yerleştirin (repoya commit etmeyin):
- `deploy/certs/fullchain.pem`
- `deploy/certs/privkey.pem`

`deploy/nginx.conf` yalnızca `TLSv1.2` / `TLSv1.3` kabul eder, HTTP isteklerini HTTPS'e yönlendirir ve `Strict-Transport-Security`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` ve `Content-Security-Policy` başlıklarını ekler. `db` ve `redis` portları dışa açılmaz.

## 3. Yığını Başlatma, Migration ve İlk Pilot Kurulumu

```bash
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env up -d --build
docker compose -f deploy/docker-compose.prod.yml exec api alembic -c backend/alembic.ini upgrade head
docker compose -f deploy/docker-compose.prod.yml exec api python scripts/bootstrap_pilot_site.py \
  --company "<Sirket Adi>" \
  --site "<Tesis Adi>" \
  --timezone "Europe/Istanbul" \
  --admin-email admin@fabrika.example \
  --manager-email manager@fabrika.example \
  --planner-email planner@fabrika.example
```

## 4. Sağlık Kontrolleri ve Yedekleme

- Liveness: `curl -fsS https://<domain>/health` (`mode: "pilot"`)
- Veritabanı hazırlığı: `curl -fsS https://<domain>/health/ready` (`status: "ready"`, `database: "ok"`)
- Yedekleme, geri dönüş tatbikatı ve olay müdahale adımları için [`docs/compliance/BACKUP_RESTORE_AND_INCIDENT_RUNBOOK.md`](../docs/compliance/BACKUP_RESTORE_AND_INCIDENT_RUNBOOK.md) belgesini izleyin.
