-- 02 şemasının üstüne uygulanır (ilk Alembic migration'a dahil et).
-- Tenant tutarlılığı: sipariş/makine, başka şirketin tesisine bağlanamaz
ALTER TABLE sites ADD UNIQUE (company_id, id);
ALTER TABLE users ADD UNIQUE (company_id, id);
ALTER TABLE orders   ADD FOREIGN KEY (company_id, site_id) REFERENCES sites(company_id, id);
ALTER TABLE machines ADD FOREIGN KEY (company_id, site_id) REFERENCES sites(company_id, id);
-- Tesis bazlı yetki ve oturum
CREATE TABLE user_sites (company_id UUID NOT NULL, user_id UUID NOT NULL, site_id UUID NOT NULL,
  PRIMARY KEY (user_id, site_id),
  FOREIGN KEY (company_id, user_id) REFERENCES users(company_id, id) ON DELETE CASCADE,
  FOREIGN KEY (company_id, site_id) REFERENCES sites(company_id, id) ON DELETE CASCADE);
CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at TIMESTAMPTZ NOT NULL, revoked_at TIMESTAMPTZ);
-- Yetkinlik
ALTER TABLE machine_capabilities ADD CHECK (product_id IS NOT NULL OR operation_id IS NOT NULL);
CREATE UNIQUE INDEX uq_capability ON machine_capabilities (machine_id, product_id, operation_id, valid_from) NULLS NOT DISTINCT;
-- Tesiste tek aktif plan, iyimser kilit
CREATE UNIQUE INDEX uq_active_plan ON production_plans (site_id) WHERE status = 'active';
ALTER TABLE production_plans ADD COLUMN row_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE orders ADD COLUMN row_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE inventory_balances ADD COLUMN row_version INTEGER NOT NULL DEFAULT 1;
-- Makine grubu (FR-04)
CREATE TABLE machine_groups (id UUID PRIMARY KEY DEFAULT gen_random_uuid(), site_id UUID NOT NULL REFERENCES sites(id),
  code VARCHAR(80) NOT NULL, UNIQUE (site_id, code));
ALTER TABLE machines ADD COLUMN group_id UUID REFERENCES machine_groups(id);
ALTER TABLE product_operations ADD COLUMN machine_group_code VARCHAR(80);
-- Sıraya bağlı hazırlık süresi (desen/renk değişimi)
CREATE TABLE setup_transitions (machine_id UUID NOT NULL REFERENCES machines(id) ON DELETE CASCADE,
  from_key VARCHAR(160) NOT NULL, to_key VARCHAR(160) NOT NULL,
  minutes INTEGER NOT NULL CHECK (minutes >= 0), PRIMARY KEY (machine_id, from_key, to_key));
-- Çalışma takvimi
CREATE TABLE machine_shifts (machine_id UUID NOT NULL REFERENCES machines(id) ON DELETE CASCADE,
  shift_id UUID NOT NULL REFERENCES shifts(id), weekday SMALLINT NOT NULL CHECK (weekday BETWEEN 1 AND 7),
  PRIMARY KEY (machine_id, shift_id, weekday));
CREATE TABLE holidays (site_id UUID NOT NULL REFERENCES sites(id), day DATE NOT NULL, PRIMARY KEY (site_id, day));
-- İçe aktarma tekrar koruması
CREATE TABLE import_jobs (id UUID PRIMARY KEY DEFAULT gen_random_uuid(), site_id UUID NOT NULL REFERENCES sites(id),
  idempotency_key VARCHAR(100) NOT NULL, status VARCHAR(20) NOT NULL DEFAULT 'preview'
  CHECK (status IN ('preview','committed','failed')), UNIQUE (site_id, idempotency_key));
-- Solver koşusu izlenebilirliği
ALTER TABLE optimization_runs ADD COLUMN model_version VARCHAR(40), ADD COLUMN random_seed INTEGER,
  ADD CHECK (status IN ('queued','running','optimal','feasible','infeasible','unknown','model_invalid','cancelled','failed'));
