#!/usr/bin/env bash
# Isolated GitHub runner only. Never run against customer services or publish.
set -euo pipefail
if [[ "${GITHUB_ACTIONS:-}" != "true" || "${RELEASE_STACK_TEST:-}" != "1" ]]; then
  echo "This command requires an isolated CI runner and RELEASE_STACK_TEST=1."
  exit 1
fi
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
umask 077
TMP="$(mktemp -d)"
export COMPOSE_PROJECT_NAME="carpet-release-ci-${GITHUB_RUN_ID:-local}"
ENVFILE="$TMP/compose.env"
if [[ -e deploy/certs || -e deploy/secrets ]]; then
  echo "Existing TLS/secrets paths; refusing to overwrite."
  exit 1
fi
mkdir -p deploy/certs/{db,redis,ca} deploy/secrets
compose() { docker compose --env-file "$ENVFILE" -f deploy/docker-compose.prod.yml "$@"; }
cleanup() {
  compose down --volumes --remove-orphans >/dev/null 2>&1 || true
  sudo rm -rf deploy/certs deploy/secrets "$TMP"
}
trap cleanup EXIT
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=Carpet-CI-CA \
  -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
  -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -addext "subjectKeyIdentifier=hash" \
  -keyout "$TMP/ca.key" -out "$TMP/ca.crt" >/dev/null 2>&1
issue() {
  local name="$1" out="$2" san="$3"
  openssl req -newkey rsa:2048 -nodes -subj "/CN=$name" -keyout "$out/server.key" -out "$TMP/$name.csr" >/dev/null 2>&1
  printf 'subjectAltName=%s\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n' "$san" >"$TMP/$name.ext"
  openssl x509 -req -in "$TMP/$name.csr" -CA "$TMP/ca.crt" -CAkey "$TMP/ca.key" \
    -CAcreateserial -days 1 -extfile "$TMP/$name.ext" -out "$out/server.crt" >/dev/null 2>&1
}
issue db deploy/certs/db DNS:db
issue redis deploy/certs/redis DNS:redis
issue localhost "$TMP" DNS:localhost
openssl verify -x509_strict -purpose sslserver -CAfile "$TMP/ca.crt" deploy/certs/db/server.crt deploy/certs/redis/server.crt "$TMP/server.crt"
cp "$TMP/server.crt" deploy/certs/fullchain.pem
cp "$TMP/server.key" deploy/certs/privkey.pem
cp "$TMP/ca.crt" deploy/certs/ca/ca.crt
cp "$TMP/ca.crt" deploy/certs/redis/ca.crt
chmod 755 deploy/certs deploy/certs/{db,redis,ca} deploy/secrets
chmod 644 deploy/certs/db/server.crt deploy/certs/redis/{server.crt,ca.crt} deploy/certs/ca/ca.crt deploy/certs/fullchain.pem
# Build exact hardened data-service images before discovering certificate owners.
docker build --pull -f deploy/postgres/Dockerfile -t carpet-planner-postgres:17-hardened .
docker build --pull -f deploy/redis/Dockerfile -t carpet-planner-redis:7-hardened .
# Use actual image service UID/GID; private keys readable only by their service user.
pg_uid="$(docker run --rm --entrypoint id carpet-planner-postgres:17-hardened -u postgres)"
pg_gid="$(docker run --rm --entrypoint id carpet-planner-postgres:17-hardened -g postgres)"
redis_uid="$(docker run --rm --entrypoint id carpet-planner-redis:7-hardened -u redis)"
redis_gid="$(docker run --rm --entrypoint id carpet-planner-redis:7-hardened -g redis)"
sudo chown "$pg_uid:$pg_gid" deploy/certs/db/server.key
sudo chown "$redis_uid:$redis_gid" deploy/certs/redis/server.key
chmod 600 deploy/certs/privkey.pem
export DB_MIGRATION_PASSWORD="$(openssl rand -hex 24)"
export DB_API_PASSWORD="$(openssl rand -hex 24)"
export DB_WORKER_PASSWORD="$(openssl rand -hex 24)"
export PILOT_BOOTSTRAP_PASSWORD="Aa1!$(openssl rand -hex 20)"
ADMIN_PASSWORD="$(openssl rand -hex 24)"
REDIS_PASSWORD="$(openssl rand -hex 24)"
CSRF_SECRET="$(openssl rand -hex 32)"
printf 'requirepass %s\n' "$REDIS_PASSWORD" >deploy/secrets/redis.conf
sudo chown "$redis_uid:$redis_gid" deploy/secrets/redis.conf
DB_QUERY='sslmode=verify-full&sslrootcert=/etc/service-ca/ca.crt'
export DB_ADMIN_URL="postgresql://ci_admin:$ADMIN_PASSWORD@db:5432/carpet_ci_release?$DB_QUERY"
MIGRATION_URL="postgresql+psycopg://carpet_migration:$DB_MIGRATION_PASSWORD@db:5432/carpet_ci_release?$DB_QUERY"
cat >"$ENVFILE" <<EOF
POSTGRES_USER=ci_admin
POSTGRES_PASSWORD=$ADMIN_PASSWORD
POSTGRES_DB=carpet_ci_release
DATABASE_URL=postgresql+psycopg://carpet_api:$DB_API_PASSWORD@db:5432/carpet_ci_release?$DB_QUERY
WORKER_DATABASE_URL=postgresql+psycopg://carpet_worker:$DB_WORKER_PASSWORD@db:5432/carpet_ci_release?$DB_QUERY
REDIS_PASSWORD=$REDIS_PASSWORD
REDIS_URL=rediss://:$REDIS_PASSWORD@redis:6379/0?ssl_cert_reqs=required&ssl_check_hostname=true&ssl_ca_certs=/etc/service-ca/ca.crt
SESSION_CSRF_SECRET=$CSRF_SECRET
ALLOWED_ORIGINS=https://localhost:18443
PROXY_BIND_ADDRESS=127.0.0.1
PROXY_HTTP_PORT=18080
PROXY_HTTPS_PORT=18443
EOF
compose config --quiet
compose build api worker proxy
compose up -d --wait --wait-timeout 120 db redis
compose run --rm --no-deps -e DB_ADMIN_URL -e DB_MIGRATION_PASSWORD -e DB_API_PASSWORD -e DB_WORKER_PASSWORD api \
  python scripts/provision_db_roles.py create --dedicated-database
compose run --rm --no-deps -e DATABASE_URL="$MIGRATION_URL" api alembic -c backend/alembic.ini upgrade head
compose run --rm --no-deps -e DB_ADMIN_URL api python scripts/provision_db_roles.py grants --dedicated-database
# Fixture-only process (production runtime itself remains production).
compose run --rm --no-deps -e APP_ENV=development -e PILOT_BOOTSTRAP_PASSWORD \
  -v "$ROOT/scripts/seed_synthetic_pilot_db.py:/app/scripts/seed_synthetic_pilot_db.py:ro" \
  -v "$ROOT/data/synthetic_pilot:/synthetic-data:ro" api python scripts/seed_synthetic_pilot_db.py --data-dir /synthetic-data
compose up -d --wait --wait-timeout 180 api worker proxy
curl --cacert "$TMP/ca.crt" -fsS https://localhost:18443/health/ready >"$TMP/ready.json"
python - "$TMP/ready.json" <<'PY'
import json,sys
d=json.load(open(sys.argv[1]))
assert d['status']=='ready' and d['database']=='ok' and d['redis']=='ok'
print('PASS exact Compose production readiness DB + Redis verified TLS')
PY
test "$(curl --cacert "$TMP/ca.crt" -s -o /dev/null -w '%{http_code}' https://localhost:18443/api/v1/demo/dataset)" = 404
test "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:18080/)" = 301
curl --cacert "$TMP/ca.crt" -fsS -D "$TMP/headers" -o /dev/null https://localhost:18443/health
grep -qi '^strict-transport-security:' "$TMP/headers"
grep -qi '^cache-control: no-store' "$TMP/headers"
compose exec -T api python - <<'PY'
from sqlalchemy import text
from carpet_planner.db.base import create_db_engine
from carpet_planner.auth.redis_rate_limiter import RedisRateLimitBackend
import os, redis
from urllib.parse import urlsplit
engine=create_db_engine()
with engine.connect() as conn:
    assert conn.execute(text("SELECT current_user")).scalar()=="carpet_api"
    assert not conn.execute(text("SELECT has_schema_privilege(current_user,'public','CREATE')")).scalar()
    assert not conn.execute(text("SELECT has_table_privilege(current_user,'audit_logs','DELETE')")).scalar()
    assert conn.execute(text("SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()")).scalar() is True
RedisRateLimitBackend(b"ci-health").ping()
url=urlsplit(os.environ["REDIS_URL"])
try:
    redis.Redis(host=url.hostname,port=url.port,ssl=True,ssl_cert_reqs='required',
                ssl_check_hostname=True,ssl_ca_certs='/etc/service-ca/ca.crt',
                socket_connect_timeout=2,socket_timeout=2).ping()
    raise AssertionError("Unauthenticated Redis accepted")
except redis.exceptions.AuthenticationError:
    pass
print("PASS API role DDL/audit restrictions; PostgreSQL verified TLS; Redis verified TLS + auth")
PY
compose exec -T worker python - <<'PY'
from sqlalchemy import text
from carpet_planner.db.base import create_db_engine
with create_db_engine().connect() as conn:
    assert conn.execute(text("SELECT current_user")).scalar()=="carpet_worker"
    assert not conn.execute(text("SELECT has_table_privilege(current_user,'orders','UPDATE')")).scalar()
    assert conn.execute(text("SELECT has_table_privilege(current_user,'optimization_runs','UPDATE')")).scalar()
    assert not conn.execute(text("SELECT has_schema_privilege(current_user,'public','CREATE')")).scalar()
print("PASS worker role least privilege")
PY
# Stop worker before submitting, then restart: durable queue must deliver the draft.
compose stop worker
python scripts/verify_release_http.py --base https://localhost:18443 --ca "$TMP/ca.crt" --phase enqueue --run-file "$TMP/run-id"
compose up -d --wait --wait-timeout 120 worker
python scripts/verify_release_http.py --base https://localhost:18443 --ca "$TMP/ca.crt" --phase validate --run-file "$TMP/run-id"
DB_CONTAINER="$(compose ps -q db)"
python scripts/backup_restore_drill.py --container "$DB_CONTAINER" --user ci_admin --db carpet_ci_release --restore-db carpet_ci_release_restore
echo "PASS isolated Compose TLS/auth, roles, worker restart, draft approval/activation, backup/restore"
