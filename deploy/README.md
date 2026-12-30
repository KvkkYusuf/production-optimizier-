# Pilot / Canlı Ortam Dağıtım Rehberi

Bu klasör `APP_ENV=production` altında TLS/HSTS sonlandırmalı konteyner yığını (`proxy`, `api`, `worker`, `db`, `redis`) şablonlarını içerir.

## 1. Ön Koşullar ve Ortam Değişkenleri

`deploy/.env` dosyasını oluşturun (repoya commit edilmez) ve aşağıdaki zorunlu alanları doldurun:

```env
POSTGRES_USER=carpet_db_admin
POSTGRES_PASSWORD=<guclu-veritabani-parolasi>
POSTGRES_DB=carpet
DATABASE_URL=postgresql+psycopg://carpet_api:<URL-encoded-api-parola>@db:5432/carpet?sslmode=verify-full&sslrootcert=/etc/service-ca/ca.crt
WORKER_DATABASE_URL=postgresql+psycopg://carpet_worker:<URL-encoded-worker-parola>@db:5432/carpet?sslmode=verify-full&sslrootcert=/etc/service-ca/ca.crt
REDIS_PASSWORD=<guclu-redis-parolasi>
REDIS_URL=rediss://:<URL-encoded-redis-parolasi>@redis:6379/0?ssl_cert_reqs=required&ssl_check_hostname=true&ssl_ca_certs=/etc/service-ca/ca.crt
SESSION_CSRF_SECRET=<en-az-32-byte-rastgele-hex>
ALLOWED_ORIGINS=https://planlama.fabrika.internal
PROXY_BIND_ADDRESS=127.0.0.1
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

`certs/db/server.crt`, `certs/db/server.key` (DNS SAN `db`), `certs/redis/server.crt`, `certs/redis/server.key`, `certs/redis/ca.crt` (DNS SAN `redis`) ve `certs/ca/ca.crt` güvenilir özel CA ile hazırlanmalıdır. Private key dosyaları ilgili konteyner servis kullanıcısının okuyabileceği ve başka kullanıcıların erişemeyeceği izinlerde olmalıdır. `secrets/redis.conf` dosyasına `requirepass <güçlü-parola>` yazın; `.env` ve URI'deki değer aynı olmalı. Sertifika, parola ve anahtarlar repoya alınmaz. Proxy yalnızca kendi iki TLS dosyasını mount eder; DB ve Redis private key'leri proxy'ye verilmez. Sadece proxy portları dışa açılır. `db`/`redis` TLS ve sertifika doğrulaması olmadan üretim bağlantıları reddedilir. API ve worker ayrı hesaplarla bağlanır. Proxy varsayılan olarak yalnız loopback adresine bağlanır; dış erişim için ayrıca yetki ve ağ değişikliği gerekir.

## 3. Yığını Başlatma, Migration ve İlk Pilot Kurulumu

Yalnız ayrı yetkili boş pilot DB/izole kabul ortamında. Üretim DB üzerinde mevcut rolleri otomatik değiştirmeyin. Yönetici ve üç farklı rol parolasını secret manager ile geçici olarak ortama yükleyin: `DB_ADMIN_URL` (psycopg URI, verify-full + CA), `DB_MIGRATION_PASSWORD`, `DB_API_PASSWORD`, `DB_WORKER_PASSWORD`, `MIGRATION_DATABASE_URL` (SQLAlchemy URI). Bunları runtime API/worker konteynerlerinde saklamayın. Her migration sonrasında grants fazını tekrar inceleyip çalıştırın. Mevcut rol varsa create fazı değişiklik yapmadan durur.

```bash
compose() { docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env "$@"; }
compose build --pull db redis api worker proxy
compose up -d --wait db redis
compose run --rm --no-deps -e DB_ADMIN_URL -e DB_MIGRATION_PASSWORD -e DB_API_PASSWORD -e DB_WORKER_PASSWORD api python scripts/provision_db_roles.py create --dedicated-database
compose run --rm --no-deps -e DATABASE_URL="$MIGRATION_DATABASE_URL" api alembic -c backend/alembic.ini upgrade head
compose run --rm --no-deps -e DB_ADMIN_URL api python scripts/provision_db_roles.py grants --dedicated-database
compose up -d --wait api worker proxy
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
- Veritabanı hazırlığı: `curl -fsS https://<domain>/health/ready` (`status: "ready"`, `database: "ok"`, `redis: "ok"`)
- Yedekleme, geri dönüş tatbikatı ve olay müdahale adımları için [`docs/compliance/BACKUP_RESTORE_AND_INCIDENT_RUNBOOK.md`](../docs/compliance/BACKUP_RESTORE_AND_INCIDENT_RUNBOOK.md) belgesini izleyin.

**Kabul:** CI yalnız geçici yalıtılmış yığında `scripts/verify_release_stack.sh` çalıştırır, yayın yapmaz. Geri yükleme tatbikatında yeni, atılabilir bir DB adı kullanın; var olan hedef DB reddedilir. Şifre/yedekleri repoya kaydetmeyin.
