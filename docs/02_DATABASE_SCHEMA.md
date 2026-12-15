# 02 — PostgreSQL Veri Tabanı Şeması

## 1. Tasarım ilkeleri

- Ana tablolar `company_id` ve gerektiğinde `site_id` ile kapsamlandırılır.
- Zaman damgaları `TIMESTAMPTZ` olarak saklanır; tesis saat dilimi ayrıca tutulur.
- Ölçü birimleri açıkça tanımlanır. Aynı tabloda farklı birimler karıştırılmaz.
- Sipariş miktarı, üretim miktarı ve stok miktarı için ürünün temel birimi kullanılır.
- Planlama sonucu sürümlenir; eski planlar üzerine yazılmaz.
- Manuel, dosya ve makine kaynaklı kayıtlar `source_type` ile ayırt edilir.
- Bu şema başlangıç iskeletidir; gerçek fabrikanın rota ve stok süreçleri keşfedildikten sonra uyarlanmalıdır.

## 2. Varlık ilişkileri

```mermaid
erDiagram
  companies ||--o{ sites : owns
  companies ||--o{ users : has
  sites ||--o{ machines : contains
  sites ||--o{ orders : receives
  products ||--o{ product_operations : defines
  products ||--o{ product_materials : consumes
  machines ||--o{ machine_capabilities : supports
  operations ||--o{ product_operations : used_in
  orders ||--o{ order_lines : contains
  order_lines }o--|| products : requests
  production_plans ||--o{ plan_assignments : contains
  order_lines ||--o{ plan_assignments : scheduled
  machines ||--o{ plan_assignments : assigned
  machines ||--o{ machine_events : reports
  materials ||--o{ inventory_balances : stocked
  materials ||--o{ inventory_transactions : moves
```

## 3. Başlangıç SQL şeması

Aşağıdaki SQL, temel MVP şemasını oluşturur. Uygulama kullanıcı/rol sistemi için ayrıca Alembic migration ve güvenli kimlik doğrulama eklenmelidir.

```sql
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE companies (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(200) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE sites (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id UUID NOT NULL REFERENCES companies(id),
    name VARCHAR(200) NOT NULL,
    timezone VARCHAR(80) NOT NULL DEFAULT 'Europe/Istanbul',
    address TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (company_id, name)
);

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id UUID NOT NULL REFERENCES companies(id),
    email VARCHAR(255) NOT NULL,
    password_hash TEXT NOT NULL,
    full_name VARCHAR(200) NOT NULL,
    role VARCHAR(40) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (company_id, email),
    CHECK (role IN ('admin','production_manager','planner',
                    'warehouse','operator','maintenance','viewer'))
);

CREATE TABLE product_families (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id UUID NOT NULL REFERENCES companies(id),
    name VARCHAR(150) NOT NULL,
    description TEXT,
    UNIQUE (company_id, name)
);

CREATE TABLE products (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id UUID NOT NULL REFERENCES companies(id),
    family_id UUID REFERENCES product_families(id),
    code VARCHAR(80) NOT NULL,
    name VARCHAR(200) NOT NULL,
    base_uom VARCHAR(20) NOT NULL, -- m2, m, adet, kg vb.
    width_mm NUMERIC(12,2),
    length_mm NUMERIC(12,2),
    pattern_code VARCHAR(80),
    color_code VARCHAR(80),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (company_id, code)
);

CREATE TABLE operations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id UUID NOT NULL REFERENCES companies(id),
    code VARCHAR(80) NOT NULL,
    name VARCHAR(150) NOT NULL,
    description TEXT,
    UNIQUE (company_id, code)
);

CREATE TABLE machines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id UUID NOT NULL REFERENCES companies(id),
    site_id UUID NOT NULL REFERENCES sites(id),
    code VARCHAR(80) NOT NULL,
    name VARCHAR(150) NOT NULL,
    machine_type VARCHAR(100) NOT NULL,
    capacity_per_hour NUMERIC(14,4),
    capacity_uom VARCHAR(20),
    status VARCHAR(30) NOT NULL DEFAULT 'available',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (site_id, code),
    CHECK (status IN ('available','running','maintenance','down','inactive'))
);

CREATE TABLE machine_capabilities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    machine_id UUID NOT NULL REFERENCES machines(id) ON DELETE CASCADE,
    product_id UUID REFERENCES products(id),
    operation_id UUID REFERENCES operations(id),
    rate_per_hour NUMERIC(14,4) NOT NULL,
    rate_uom VARCHAR(20) NOT NULL,
    setup_time_minutes INTEGER NOT NULL DEFAULT 0,
    efficiency_factor NUMERIC(6,4) NOT NULL DEFAULT 1.0,
    valid_from DATE,
    valid_to DATE,
    CHECK (rate_per_hour > 0),
    CHECK (setup_time_minutes >= 0),
    CHECK (efficiency_factor > 0 AND efficiency_factor <= 1.5)
);

CREATE TABLE product_operations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id UUID NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    operation_id UUID NOT NULL REFERENCES operations(id),
    sequence_no INTEGER NOT NULL,
    standard_rate_per_hour NUMERIC(14,4),
    rate_uom VARCHAR(20),
    fixed_setup_minutes INTEGER NOT NULL DEFAULT 0,
    min_wait_minutes INTEGER NOT NULL DEFAULT 0,
    UNIQUE (product_id, sequence_no),
    CHECK (sequence_no > 0)
);

CREATE TABLE materials (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id UUID NOT NULL REFERENCES companies(id),
    code VARCHAR(80) NOT NULL,
    name VARCHAR(200) NOT NULL,
    base_uom VARCHAR(20) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (company_id, code)
);

CREATE TABLE product_materials (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id UUID NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    material_id UUID NOT NULL REFERENCES materials(id),
    quantity_per_base_unit NUMERIC(16,6) NOT NULL,
    scrap_factor NUMERIC(8,5) NOT NULL DEFAULT 0,
    CHECK (quantity_per_base_unit >= 0),
    CHECK (scrap_factor >= 0)
);

CREATE TABLE inventory_balances (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id UUID NOT NULL REFERENCES sites(id),
    material_id UUID NOT NULL REFERENCES materials(id),
    on_hand NUMERIC(16,4) NOT NULL DEFAULT 0,
    reserved NUMERIC(16,4) NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (site_id, material_id),
    CHECK (on_hand >= 0),
    CHECK (reserved >= 0 AND reserved <= on_hand)
);

CREATE TABLE inventory_transactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id UUID NOT NULL REFERENCES sites(id),
    material_id UUID NOT NULL REFERENCES materials(id),
    transaction_type VARCHAR(30) NOT NULL,
    quantity NUMERIC(16,4) NOT NULL,
    source_type VARCHAR(30) NOT NULL DEFAULT 'manual',
    reference_code VARCHAR(100),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by UUID REFERENCES users(id),
    CHECK (transaction_type IN ('receipt','issue','adjustment','reservation','release'))
);

CREATE TABLE shifts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id UUID NOT NULL REFERENCES sites(id),
    name VARCHAR(100) NOT NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    crosses_midnight BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (site_id, name)
);

CREATE TABLE machine_calendar_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    machine_id UUID NOT NULL REFERENCES machines(id) ON DELETE CASCADE,
    event_type VARCHAR(30) NOT NULL,
    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ NOT NULL,
    reason TEXT,
    CHECK (ends_at > starts_at),
    CHECK (event_type IN ('maintenance','planned_stop','breakdown','blocked'))
);

CREATE TABLE orders (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id UUID NOT NULL REFERENCES companies(id),
    site_id UUID NOT NULL REFERENCES sites(id),
    order_no VARCHAR(100) NOT NULL,
    customer_name VARCHAR(200) NOT NULL,
    order_date DATE NOT NULL,
    requested_due_at TIMESTAMPTZ NOT NULL,
    priority INTEGER NOT NULL DEFAULT 3,
    status VARCHAR(30) NOT NULL DEFAULT 'open',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (site_id, order_no),
    CHECK (priority BETWEEN 1 AND 5),
    CHECK (status IN ('draft','open','in_progress','completed','cancelled','on_hold'))
);

CREATE TABLE order_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id UUID NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    line_no INTEGER NOT NULL,
    product_id UUID NOT NULL REFERENCES products(id),
    quantity NUMERIC(16,4) NOT NULL,
    completed_quantity NUMERIC(16,4) NOT NULL DEFAULT 0,
    unit_price NUMERIC(16,4),
    special_instructions TEXT,
    UNIQUE (order_id, line_no),
    CHECK (quantity > 0),
    CHECK (completed_quantity >= 0 AND completed_quantity <= quantity)
);

CREATE TABLE production_plans (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id UUID NOT NULL REFERENCES sites(id),
    plan_name VARCHAR(150) NOT NULL,
    version_no INTEGER NOT NULL,
    horizon_start TIMESTAMPTZ NOT NULL,
    horizon_end TIMESTAMPTZ NOT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'draft',
    objective_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    solver_status VARCHAR(30),
    objective_value NUMERIC(18,4),
    created_by UUID REFERENCES users(id),
    approved_by UUID REFERENCES users(id),
    approved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (site_id, plan_name, version_no),
    CHECK (horizon_end > horizon_start),
    CHECK (status IN ('draft','approved','active','superseded','archived'))
);

CREATE TABLE plan_assignments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id UUID NOT NULL REFERENCES production_plans(id) ON DELETE CASCADE,
    order_line_id UUID NOT NULL REFERENCES order_lines(id),
    product_operation_id UUID NOT NULL REFERENCES product_operations(id),
    machine_id UUID NOT NULL REFERENCES machines(id),
    assigned_quantity NUMERIC(16,4) NOT NULL,
    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ NOT NULL,
    setup_minutes INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(30) NOT NULL DEFAULT 'planned',
    CHECK (assigned_quantity > 0),
    CHECK (ends_at > starts_at),
    CHECK (status IN ('planned','released','started','completed','cancelled'))
);

CREATE TABLE production_actuals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_assignment_id UUID REFERENCES plan_assignments(id),
    order_line_id UUID NOT NULL REFERENCES order_lines(id),
    machine_id UUID NOT NULL REFERENCES machines(id),
    operation_id UUID NOT NULL REFERENCES operations(id),
    started_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ,
    good_quantity NUMERIC(16,4) NOT NULL DEFAULT 0,
    scrap_quantity NUMERIC(16,4) NOT NULL DEFAULT 0,
    energy_kwh NUMERIC(16,4),
    downtime_minutes INTEGER NOT NULL DEFAULT 0,
    downtime_reason VARCHAR(150),
    source_type VARCHAR(30) NOT NULL DEFAULT 'manual',
    recorded_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (good_quantity >= 0 AND scrap_quantity >= 0),
    CHECK (downtime_minutes >= 0)
);

CREATE TABLE machine_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    machine_id UUID NOT NULL REFERENCES machines(id),
    event_type VARCHAR(40) NOT NULL,
    event_value NUMERIC(18,6),
    unit VARCHAR(30),
    occurred_at TIMESTAMPTZ NOT NULL,
    source_type VARCHAR(30) NOT NULL,
    quality_code VARCHAR(30) NOT NULL DEFAULT 'good',
    raw_payload JSONB
);

CREATE TABLE optimization_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id UUID REFERENCES production_plans(id),
    site_id UUID NOT NULL REFERENCES sites(id),
    requested_by UUID REFERENCES users(id),
    solver_name VARCHAR(80) NOT NULL,
    solver_version VARCHAR(80),
    input_snapshot JSONB NOT NULL,
    parameters JSONB NOT NULL,
    status VARCHAR(30) NOT NULL,
    runtime_seconds NUMERIC(12,3),
    objective_value NUMERIC(18,4),
    lower_bound NUMERIC(18,4),
    gap_percent NUMERIC(8,4),
    infeasibility_report JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ
);

CREATE TABLE audit_logs (
    id BIGSERIAL PRIMARY KEY,
    company_id UUID NOT NULL REFERENCES companies(id),
    user_id UUID REFERENCES users(id),
    entity_type VARCHAR(80) NOT NULL,
    entity_id UUID,
    action VARCHAR(40) NOT NULL,
    old_values JSONB,
    new_values JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_orders_site_due ON orders(site_id, requested_due_at);
CREATE INDEX idx_order_lines_order ON order_lines(order_id);
CREATE INDEX idx_assignments_plan_time ON plan_assignments(plan_id, starts_at, ends_at);
CREATE INDEX idx_machine_events_machine_time ON machine_events(machine_id, occurred_at DESC);
CREATE INDEX idx_actuals_machine_time ON production_actuals(machine_id, started_at);
CREATE INDEX idx_optimization_runs_site_time ON optimization_runs(site_id, created_at DESC);
```

## 4. Şemaya ilişkin uygulama notları

1. `machine_capabilities` içinde hem ürün hem operasyon alanları kullanılır. Üretim kuralı netleştikten sonra bu tabloya `UNIQUE`/partial index veya ayrı capability modeli eklenmelidir.
2. Bir üretim operasyonu birden fazla makineye bölünebiliyorsa `plan_assignments` birden çok atamaya izin verir; toplam atanan miktar siparişin kalan miktarını aşmamalıdır. Bu kontrol servis katmanında transaction ile yapılmalıdır.
3. `production_actuals` kaydı birden fazla duruşu ve kısmi üretimi desteklemek üzere zaman içinde ayrı `production_runs` ve `downtime_events` tablolarına ayrılabilir.
4. Malzeme stok bakiyesi hareketlerden türetilebilir veya performans için materialized/current balance olarak tutulabilir. İki kaynağın mutabakatı gerekir.
5. Gerçek zamanlı makine telemetrisi büyürse `machine_events` TimescaleDB hypertable yapılabilir.
6. Sipariş/ürün verisi ile farklı müşterilerin verileri `company_id` ve site erişim politikalarıyla ayrılmalıdır. PostgreSQL Row Level Security eklenmesi önerilir.
7. Üretim miktarları farklı birimlerdeyse birim dönüşüm tablosu eklenmelidir.
8. Bu DDL üretim ortamına doğrudan uygulanmadan önce gerçek iş akışına göre migration ve testlerden geçirilmelidir.
