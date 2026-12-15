# 04 — Sistem Mimarisi ve API Taslağı

## 1. Mimari yaklaşım

MVP için modüler monolith önerilir. İlk günden mikroservis karmaşıklığı eklenmez; ancak optimizasyon motoru arka plan worker olarak ayrılır.

```mermaid
flowchart TD
  UI[React Web UI] --> API[FastAPI]
  API --> DB[(PostgreSQL)]
  API --> Q[Job Queue]
  Q --> W[Optimization Worker]
  W --> DB
  W --> SOLVER[OR-Tools CP-SAT]
  ERP[ERP / CSV / XLSX] --> ING[Import Service]
  ING --> API
  PLC[PLC / OPC UA / MQTT] --> GW[Industrial Gateway]
  GW --> ING
```

## 2. Backend modülleri

- `auth`: giriş, token, rol ve yetki.
- `companies_sites`: şirket ve tesis.
- `master_data`: ürün, operasyon, makine ve yetkinlik.
- `orders`: sipariş ve sipariş kalemleri.
- `inventory`: malzeme, BOM, stok ve hareket.
- `calendars`: vardiya, bakım ve çalışma takvimi.
- `planning`: plan, senaryo, onay ve sürüm.
- `optimization`: model oluşturma, solver çalıştırma, sonuç dönüştürme.
- `execution`: gerçekleşen üretim ve duruş.
- `analytics`: KPI ve raporlar.
- `integrations`: CSV/XLSX, ERP, OPC UA, MQTT.
- `audit`: kritik işlem kayıtları.

## 3. Optimizasyon iş akışı

1. Kullanıcı planlama ufku ve sipariş kapsamını seçer.
2. API, verinin eksiksizliğini kontrol eder.
3. Veri snapshot'ı oluşturulur.
4. `optimization_runs` kaydı açılır.
5. Worker CP-SAT modelini kurar ve çalıştırır.
6. Solver sonucu ve tanı bilgileri kaydedilir.
7. Plan atamaları taslak plan olarak saklanır.
8. Kullanıcı Gantt üzerinden inceler.
9. Yetkili kullanıcı onaylar.
10. Onaylı planın sürümü ve onaylayan kişi kaydedilir.

## 4. Önerilen API uçları

### Kimlik ve ana veri
- `POST /api/v1/auth/login`
- `GET /api/v1/me`
- `GET/POST /api/v1/machines`
- `GET/POST /api/v1/products`
- `GET/POST /api/v1/operations`
- `GET/POST /api/v1/shifts`
- `GET/POST /api/v1/materials`

### Sipariş ve stok
- `GET/POST /api/v1/orders`
- `GET/PATCH /api/v1/orders/{order_id}`
- `POST /api/v1/orders/import`
- `GET/POST /api/v1/inventory/transactions`
- `GET /api/v1/inventory/availability`

### Planlama
- `POST /api/v1/optimization-runs`
- `GET /api/v1/optimization-runs/{run_id}`
- `GET /api/v1/plans`
- `GET /api/v1/plans/{plan_id}`
- `POST /api/v1/plans/{plan_id}/approve`
- `POST /api/v1/plans/{plan_id}/activate`
- `POST /api/v1/plans/{plan_id}/reschedule`

### Üretim gerçekleşmesi ve rapor
- `POST /api/v1/production-actuals`
- `POST /api/v1/machine-events`
- `GET /api/v1/analytics/kpis`
- `GET /api/v1/analytics/plan-vs-actual`

## 5. Optimizasyon isteği örneği

```json
{
  "site_id": "UUID",
  "horizon_start": "2026-12-14T00:00:00+03:00",
  "horizon_end": "2026-12-21T00:00:00+03:00",
  "order_ids": ["UUID"],
  "objective": {
    "priority": "balanced",
    "weights": {
      "lateness": 10,
      "cost": 4,
      "energy": 2,
      "setup": 2,
      "plan_change": 3
    }
  },
  "solver": {
    "max_time_seconds": 30
  }
}
```

İstek içindeki UUID ve değerler örnektir. Üretim API'si Pydantic şemalarıyla doğrulamalıdır.

## 6. Güvenlik ve operasyon

- Parola Argon2id veya uygun güvenli password hashing ile saklanmalı.
- JWT/refresh token veya güvenli session yaklaşımı seçilmeli.
- Şirket/tesis erişimi her sorguda kontrol edilmeli.
- Kullanıcı girdileri doğrulanmalı; SQL injection ORM/parametreli sorgularla önlenmeli.
- TLS zorunlu olmalı.
- Secrets kaynak kodda tutulmamalı.
- Audit log kritik işlemlerde zorunlu olmalı.
- Yedekleme ve geri yükleme testi yapılmalı.
- Worker idempotent job ve retry politikasıyla çalışmalı.
- Dosya yüklemelerinde uzantı, MIME, boyut ve içerik doğrulaması yapılmalı.
- Fabrika ağına bağlantı gerekiyorsa OT/IT segmentasyonu korunmalı; dış bulut servisine doğrudan PLC erişimi verilmemeli.

## 7. Gözlemlenebilirlik

- API request logları.
- Optimization run ID ve correlation ID.
- Worker çalışma süresi.
- Solver status, objective, bound ve gap.
- Veri doğrulama hataları.
- Entegrasyon bağlantı durumu.
- Job retry ve failure sayıları.

## 8. LLM / AI Copilot entegrasyonu

İleri fazda doğal dil arayüzü eklenebilir. LLM yalnızca yetkili ve sınırlandırılmış araçlar üzerinden:
- KPI sorgulayabilir.
- Sipariş ve plan özetleyebilir.
- Optimizasyon sonucunu açıklayabilir.
- Kullanıcıdan eksik bilgi isteyebilir.

LLM doğrudan SQL yazıp çalıştırmamalı veya makine kontrolü yapmamalıdır. Plan değişikliği için kullanıcı onayı ve deterministik servis zorunludur.
