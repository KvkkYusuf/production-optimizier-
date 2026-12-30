# Pilot / Canlı Ortam Dağıtım Rehberi

Bu klasör `APP_ENV=production` altında TLS/HSTS sonlandırmalı konteyner yığını (`proxy`, `api`, `worker`, `db`, `redis`) şablonlarını içerir.

## 1. Ön Koşullar ve Ortam Değişkenleri

`deploy/.env` dosyasını oluşturun (repoya commit edilmez) ve aşağıdaki zorunlu alanları doldurun:

```env
POSTGRES_USER=app
POSTGRES_PASSWORD=<guclu-veritabani-parolasi>
POSTGRES_DB=carpet
DATABASE_URL=postgresql+psycopg://app:<URL-encoded-parola>@db:5432/carpet?sslmode=verify-full&sslrootcert=/etc/service-ca/ca.crt
REDIS_PASSWORD=<guclu-redis-parolasi>
REDIS_URL=rediss://:<URL-encoded-redis-parolasi>@redis:6379/0?ssl_cert_reqs=required&ssl_check_hostname=true&ssl_ca_certs=/etc/service-ca/ca.crt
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

### İç servis TLS ve kimlik doğrulama (zorunlu)

`certs/db/server.crt`, `certs/db/server.key` (DNS SAN `db`), `certs/redis/server.crt`, `certs/redis/server.key`, `certs/redis/ca.crt` (DNS SAN `redis`) ve `certs/ca/ca.crt` güvenilir özel CA ile hazırlanmalıdır. Private key dosyaları ilgili konteyner servis kullanıcısının okuyabileceği ve başka kullanıcıların erişemeyeceği izinlerde olmalıdır. `secrets/redis.conf` dosyasına `requirepass <güçlü-parola>` yazın; `.env` ve URI'deki değer aynı olmalı. Sertifika, parola ve anahtarlar repoya alınmaz. Proxy yalnızca kendi iki TLS dosyasını mount eder; DB ve Redis private key'leri proxy'ye verilmez. Sadece proxy portları dışa açılır. `db`/`redis` TLS ve sertifika doğrulaması olmadan üretim bağlantıları reddedilir. Canlı kurulum öncesi ayrı migration, API ve worker rollerinin yetkileri saha ortamına göre sınırlandırılmalı, gerçek TLS/backup/restore kabul testleri yapılmalıdır.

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
