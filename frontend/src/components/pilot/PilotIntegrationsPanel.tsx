import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  fetchTelemetryEvents,
  fetchTelemetryFreshness,
  ingestTelemetryBatch,
  reconcileExternalInventory,
  reconcileExternalOrders,
  type ExternalOrderItemDto,
  type ExternalStockItemDto,
  type MachineEventDto,
  type MachineFreshnessDto,
  type ReconciliationReportDto,
  type TelemetryBatchIngestDto,
  type TelemetryFreshnessStatus,
} from "../../api/pilotClient";
import { formatSiteDateTime } from "../../utils/formatters";

export interface PilotIntegrationsPanelProps {
  siteId: string;
  siteTimezone: string;
  permissions: string[];
  csrfToken: string;
  baseUrl?: string;
}

const TELEMETRY_EVENT_TYPES = [
  "heartbeat",
  "status_change",
  "speed_reading",
  "counter_tick",
  "energy_kwh",
  "downtime_signal",
] as const;

const TELEMETRY_QUALITY_CODES = ["good", "uncertain", "bad", "stale"] as const;

const TELEMETRY_SOURCE_TYPES = [
  "gateway_http",
  "edge_gateway",
  "opc_ua_gateway",
  "mqtt_gateway",
  "mes_feed",
  "scada_readonly",
  "manual",
] as const;

const MQTT_TOPIC_STANDARD = "ot/v1/{site_code}/{machine_code}/{event_type}";

function freshnessBadge(status: TelemetryFreshnessStatus): {
  label: string;
  toneClass: string;
} {
  switch (status) {
    case "fresh":
      return { label: "Güncel (Fresh)", toneClass: "solver-badge-ok" };
    case "stale":
      return { label: "Bayat (Stale)", toneClass: "solver-badge-warn" };
    case "bad_quality":
      return { label: "Kötü Kalite", toneClass: "solver-badge-error" };
    default:
      return { label: "Telemetri Yok", toneClass: "solver-badge-neutral" };
  }
}

export function PilotIntegrationsPanel({
  siteId,
  siteTimezone,
  permissions,
  csrfToken,
  baseUrl = "",
}: PilotIntegrationsPanelProps) {
  const canReadMachines = permissions.includes("machines:read");
  const canIngestTelemetry =
    permissions.includes("maintenance:write") || permissions.includes("machines:write");
  const canReconcileOrders = permissions.includes("orders:read");
  const canReconcileInventory = permissions.includes("inventory:read");

  const [staleAfterMinutes, setStaleAfterMinutes] = useState<number>(15);
  const [freshnessRows, setFreshnessRows] = useState<MachineFreshnessDto[]>([]);
  const [events, setEvents] = useState<MachineEventDto[]>([]);
  const [filterMachineId, setFilterMachineId] = useState<string>("");
  const [filterQualityCode, setFilterQualityCode] = useState<string>("");
  const [loadingTelemetry, setLoadingTelemetry] = useState<boolean>(false);
  const [telemetryError, setTelemetryError] = useState<string | null>(null);

  // Read-only telemetry test ingest state
  const [ingestMachineCode, setIngestMachineCode] = useState<string>("");
  const [ingestEventType, setIngestEventType] = useState<string>("heartbeat");
  const [ingestQualityCode, setIngestQualityCode] = useState<string>("good");
  const [ingestSourceType, setIngestSourceType] = useState<string>("gateway_http");
  const [ingestGatewayId, setIngestGatewayId] = useState<string>("");
  const [ingestValue, setIngestValue] = useState<string>("");
  const [ingestUnit, setIngestUnit] = useState<string>("");
  const [ingesting, setIngesting] = useState<boolean>(false);
  const [ingestResult, setIngestResult] = useState<TelemetryBatchIngestDto | null>(null);
  const [ingestError, setIngestError] = useState<string | null>(null);

  // Read-only ERP/MES reconciliation state
  const [reconcileDomain, setReconcileDomain] = useState<"orders" | "inventory">(
    canReconcileOrders ? "orders" : "inventory",
  );
  const [reconcileJson, setReconcileJson] = useState<string>("[]");
  const [dueToleranceMinutes, setDueToleranceMinutes] = useState<number>(60);
  const [inventoryTolerance, setInventoryTolerance] = useState<string>("0.01");
  const [reconciling, setReconciling] = useState<boolean>(false);
  const [reconcileError, setReconcileError] = useState<string | null>(null);
  const [reconcileReport, setReconcileReport] = useState<ReconciliationReportDto | null>(null);

  const loadTelemetry = useCallback(
    async (staleMins: number, machId: string, qCode: string) => {
      if (!canReadMachines) {
        return;
      }
      setLoadingTelemetry(true);
      setTelemetryError(null);
      try {
        const [freshResp, eventsResp] = await Promise.all([
          fetchTelemetryFreshness(siteId, staleMins, baseUrl),
          fetchTelemetryEvents(
            siteId,
            {
              machineId: machId || undefined,
              qualityCode: qCode || undefined,
              limit: 50,
            },
            baseUrl,
          ),
        ]);
        setFreshnessRows(freshResp);
        setEvents(eventsResp);
        setIngestMachineCode((prev) =>
          prev && freshResp.some((m) => m.machine_code === prev)
            ? prev
            : (freshResp[0]?.machine_code ?? ""),
        );
      } catch (err) {
        setTelemetryError(
          err instanceof Error ? err.message : "OT telemetri verileri yüklenemedi.",
        );
      } finally {
        setLoadingTelemetry(false);
      }
    },
    [baseUrl, canReadMachines, siteId],
  );

  useEffect(() => {
    setIngestResult(null);
    setIngestError(null);
    setReconcileReport(null);
    setReconcileError(null);
    void loadTelemetry(staleAfterMinutes, filterMachineId, filterQualityCode);
    // Initial load / siteId change; filter updates use explicit controls.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteId, canReadMachines, baseUrl]);

  async function handleIngestSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!ingestMachineCode.trim()) {
      setIngestError("Makine kodu zorunludur.");
      return;
    }
    setIngesting(true);
    setIngestError(null);
    setIngestResult(null);
    try {
      const result = await ingestTelemetryBatch(
        siteId,
        [
          {
            machine_code: ingestMachineCode.trim(),
            event_type: ingestEventType,
            occurred_at: new Date().toISOString(),
            source_type: ingestSourceType,
            quality_code: ingestQualityCode,
            event_value: ingestValue.trim() || null,
            unit: ingestUnit.trim() || null,
            gateway_id: ingestGatewayId.trim() || null,
          },
        ],
        csrfToken,
        baseUrl,
      );
      setIngestResult(result);
      await loadTelemetry(staleAfterMinutes, filterMachineId, filterQualityCode);
    } catch (err) {
      setIngestError(err instanceof Error ? err.message : "Telemetri kaydı gönderilemedi.");
    } finally {
      setIngesting(false);
    }
  }

  function fillReconcileSample() {
    setReconcileError(null);
    if (reconcileDomain === "orders") {
      setReconcileJson(
        JSON.stringify(
          [
            {
              order_no: "SIP-101",
              product_code: "HALI-01",
              quantity: "120",
              requested_due_at_utc: "2026-12-20T12:00:00Z",
              status: "open",
            },
          ],
          null,
          2,
        ),
      );
    } else {
      setReconcileJson(
        JSON.stringify(
          [
            {
              material_code: "IPLIK-BEJ",
              on_hand: "500.00",
            },
          ],
          null,
          2,
        ),
      );
    }
  }

  async function handleReconcileSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setReconcileError(null);
    setReconcileReport(null);

    let parsed: unknown;
    try {
      parsed = JSON.parse(reconcileJson);
    } catch {
      setReconcileError("Geçerli bir JSON dizisi girin.");
      return;
    }
    if (!Array.isArray(parsed)) {
      setReconcileError("Dış sistem verisi bir JSON dizisi ([...]) olmalıdır.");
      return;
    }

    setReconciling(true);
    try {
      if (reconcileDomain === "orders") {
        for (const item of parsed) {
          if (
            typeof item !== "object" ||
            item === null ||
            typeof (item as Record<string, unknown>).order_no !== "string" ||
            typeof (item as Record<string, unknown>).product_code !== "string" ||
            typeof (item as Record<string, unknown>).requested_due_at_utc !== "string" ||
            typeof (item as Record<string, unknown>).status !== "string"
          ) {
            setReconcileError(
              "Her sipariş öğesinde order_no, product_code, quantity, requested_due_at_utc ve status alanları olmalıdır.",
            );
            setReconciling(false);
            return;
          }
        }
        const report = await reconcileExternalOrders(
          siteId,
          parsed as ExternalOrderItemDto[],
          dueToleranceMinutes,
          csrfToken,
          baseUrl,
        );
        setReconcileReport(report);
      } else {
        for (const item of parsed) {
          if (
            typeof item !== "object" ||
            item === null ||
            typeof (item as Record<string, unknown>).material_code !== "string"
          ) {
            setReconcileError(
              "Her stok öğesinde material_code ve on_hand alanları olmalıdır.",
            );
            setReconciling(false);
            return;
          }
        }
        const report = await reconcileExternalInventory(
          siteId,
          parsed as ExternalStockItemDto[],
          inventoryTolerance.trim() || "0.01",
          csrfToken,
          baseUrl,
        );
        setReconcileReport(report);
      }
    } catch (err) {
      setReconcileError(err instanceof Error ? err.message : "Mutabakat çalıştırılamadı.");
    } finally {
      setReconciling(false);
    }
  }

  const freshCount = freshnessRows.filter((r) => r.freshness_status === "fresh").length;
  const staleCount = freshnessRows.filter((r) => r.freshness_status === "stale").length;
  const badQualityCount = freshnessRows.filter((r) => r.freshness_status === "bad_quality").length;
  const noTelemetryCount = freshnessRows.filter(
    (r) => r.freshness_status === "no_telemetry",
  ).length;

  return (
    <section className="pilot-card" aria-label="Salt Okunur OT Telemetri ve ERP Mutabakatı">
      <div className="pilot-status-banner" role="note">
        <strong>Salt Okunur OT/ERP Entegrasyonu</strong> — Makine/PLC kontrol komutu gönderilmez;
        mutabakat veritabanını değiştirmez. MQTT konu standardı:{" "}
        <code>{MQTT_TOPIC_STANDARD}</code>
      </div>

      <div className="pilot-section-divider">
        <div className="pilot-card-header">
          <div>
            <h3>Makine Telemetri Tazeliği ve Okumalar</h3>
            <p className="muted">
              Zaman damgaları tesis saat diliminde ({siteTimezone}) gösterilir.
            </p>
          </div>
          {canReadMachines && (
            <div className="pilot-inline-controls">
              <label>
                Bayatlama Eşiği (dk)
                <input
                  type="number"
                  aria-label="Bayatlama Eşiği (dk)"
                  min={1}
                  max={1440}
                  value={staleAfterMinutes}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    if (Number.isFinite(v)) {
                      setStaleAfterMinutes(Math.max(1, Math.min(1440, Math.round(v))));
                    }
                  }}
                />
              </label>
              <button
                type="button"
                className="btn-secondary"
                disabled={loadingTelemetry}
                onClick={() =>
                  void loadTelemetry(staleAfterMinutes, filterMachineId, filterQualityCode)
                }
              >
                {loadingTelemetry ? "Yükleniyor..." : "Yenile"}
              </button>
            </div>
          )}
        </div>

        {!canReadMachines ? (
          <p role="alert">Telemetri görüntüleme için `machines:read` yetkisi gereklidir.</p>
        ) : (
          <>
            {telemetryError && (
              <div role="alert" className="import-error-alert">
                {telemetryError}
              </div>
            )}

            <div className="pilot-kpi-strip" aria-label="Telemetri Sağlık Özeti">
              <div className="pilot-kpi-pill">
                <span className="muted">Toplam Makine</span>
                <strong>{freshnessRows.length}</strong>
              </div>
              <div className="pilot-kpi-pill">
                <span className="muted">Güncel</span>
                <strong>{freshCount}</strong>
              </div>
              <div className="pilot-kpi-pill">
                <span className="muted">Bayat</span>
                <strong>{staleCount}</strong>
              </div>
              <div className="pilot-kpi-pill">
                <span className="muted">Kötü Kalite</span>
                <strong>{badQualityCount}</strong>
              </div>
              <div className="pilot-kpi-pill">
                <span className="muted">Telemetri Yok</span>
                <strong>{noTelemetryCount}</strong>
              </div>
            </div>

            <table className="pilot-table" aria-label="Makine Telemetri Tazeliği Tablosu">
              <thead>
                <tr>
                  <th>Makine</th>
                  <th>Tazelik</th>
                  <th>Son Görülme</th>
                  <th>Yaş (dk)</th>
                  <th>Son Olay</th>
                  <th>Kalite Kodu</th>
                </tr>
              </thead>
              <tbody>
                {freshnessRows.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="muted">
                      Bu tesiste aktif makine bulunamadı.
                    </td>
                  </tr>
                ) : (
                  freshnessRows.map((row) => {
                    const badge = freshnessBadge(row.freshness_status);
                    return (
                      <tr key={row.machine_id}>
                        <td>
                          <strong>{row.machine_code}</strong> — {row.machine_name}
                        </td>
                        <td>
                          <span className={`solver-badge ${badge.toneClass}`}>{badge.label}</span>
                        </td>
                        <td>
                          {row.last_seen_at
                            ? formatSiteDateTime(row.last_seen_at, siteTimezone)
                            : "—"}
                        </td>
                        <td>{row.age_minutes !== null ? row.age_minutes.toFixed(1) : "—"}</td>
                        <td>{row.last_event_type ?? "—"}</td>
                        <td>{row.last_quality_code ?? "—"}</td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>

            <div className="pilot-section-divider">
              <div className="pilot-card-header">
                <h4>Son Telemetri Okumaları</h4>
                <div className="pilot-inline-controls">
                  <label>
                    Makine Filtresi
                    <select
                      aria-label="Telemetri Makine Filtresi"
                      value={filterMachineId}
                      onChange={(e) => {
                        const nextMach = e.target.value;
                        setFilterMachineId(nextMach);
                        void loadTelemetry(staleAfterMinutes, nextMach, filterQualityCode);
                      }}
                    >
                      <option value="">Tümü</option>
                      {freshnessRows.map((m) => (
                        <option key={m.machine_id} value={m.machine_id}>
                          {m.machine_code}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Kalite Filtresi
                    <select
                      aria-label="Telemetri Kalite Filtresi"
                      value={filterQualityCode}
                      onChange={(e) => {
                        const nextQ = e.target.value;
                        setFilterQualityCode(nextQ);
                        void loadTelemetry(staleAfterMinutes, filterMachineId, nextQ);
                      }}
                    >
                      <option value="">Tümü</option>
                      {TELEMETRY_QUALITY_CODES.map((q) => (
                        <option key={q} value={q}>
                          {q}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              </div>

              <table className="pilot-table" aria-label="Telemetri Olayları Tablosu">
                <thead>
                  <tr>
                    <th>Zaman</th>
                    <th>Makine</th>
                    <th>Olay Tipi</th>
                    <th>Değer</th>
                    <th>Kaynak</th>
                    <th>Kalite</th>
                  </tr>
                </thead>
                <tbody>
                  {events.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="muted">
                        Filtreye uyan telemetri olayı bulunamadı.
                      </td>
                    </tr>
                  ) : (
                    events.map((ev) => (
                      <tr key={ev.id}>
                        <td>{formatSiteDateTime(ev.occurred_at, siteTimezone)}</td>
                        <td>{ev.machine_code}</td>
                        <td>{ev.event_type}</td>
                        <td>
                          {ev.event_value ?? "—"} {ev.unit ?? ""}
                        </td>
                        <td>{ev.source_type}</td>
                        <td>{ev.quality_code}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>

      {canIngestTelemetry && (
        <div className="pilot-section-divider">
          <form className="pilot-subform" onSubmit={(e) => void handleIngestSubmit(e)}>
            <h4>Salt Okunur Telemetri Test Girişi</h4>
            <div className="pilot-form-grid">
              <label>
                Makine Kodu
                {freshnessRows.length > 0 ? (
                  <select
                    aria-label="Telemetri Giriş Makine Kodu"
                    value={ingestMachineCode}
                    onChange={(e) => setIngestMachineCode(e.target.value)}
                  >
                    {freshnessRows.map((m) => (
                      <option key={m.machine_id} value={m.machine_code}>
                        {m.machine_code} — {m.machine_name}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type="text"
                    aria-label="Telemetri Giriş Makine Kodu"
                    value={ingestMachineCode}
                    onChange={(e) => setIngestMachineCode(e.target.value)}
                    placeholder="Örn: L01"
                  />
                )}
              </label>

              <label>
                Olay Tipi
                <select
                  aria-label="Telemetri Olay Tipi"
                  value={ingestEventType}
                  onChange={(e) => setIngestEventType(e.target.value)}
                >
                  {TELEMETRY_EVENT_TYPES.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </label>

              <label>
                Kalite Kodu
                <select
                  aria-label="Telemetri Kalite Kodu"
                  value={ingestQualityCode}
                  onChange={(e) => setIngestQualityCode(e.target.value)}
                >
                  {TELEMETRY_QUALITY_CODES.map((q) => (
                    <option key={q} value={q}>
                      {q}
                    </option>
                  ))}
                </select>
              </label>

              <label>
                Kaynak
                <select
                  aria-label="Telemetri Kaynağı"
                  value={ingestSourceType}
                  onChange={(e) => setIngestSourceType(e.target.value)}
                >
                  {TELEMETRY_SOURCE_TYPES.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </label>

              <label>
                Ölçüm Değeri (opsiyonel)
                <input
                  type="text"
                  aria-label="Telemetri Değeri"
                  value={ingestValue}
                  onChange={(e) => setIngestValue(e.target.value)}
                  placeholder="Örn: 42.5"
                />
              </label>

              <label>
                Birim (opsiyonel)
                <input
                  type="text"
                  aria-label="Telemetri Birimi"
                  value={ingestUnit}
                  onChange={(e) => setIngestUnit(e.target.value)}
                  placeholder="Örn: m2/h"
                />
              </label>

              <label>
                Gateway Kimliği (opsiyonel)
                <input
                  type="text"
                  aria-label="Telemetri Gateway Kimliği"
                  value={ingestGatewayId}
                  onChange={(e) => setIngestGatewayId(e.target.value)}
                  placeholder="Örn: gw-dokuma-01"
                />
              </label>
            </div>

            {ingestError && (
              <div role="alert" className="import-error-alert">
                {ingestError}
              </div>
            )}
            {ingestResult && (
              <div role="status" className="pilot-status-banner">
                <div>
                  Kabul edilen: {ingestResult.accepted_count} • Tekrar (dedup):{" "}
                  {ingestResult.duplicate_count} • Reddedilen: {ingestResult.rejected_count}
                </div>
                {ingestResult.rejected.length > 0 && (
                  <ul aria-label="Reddedilen Telemetri Detayları">
                    {ingestResult.rejected.map((item) => (
                      <li key={`${item.index}-${item.machine_code}`}>
                        #{item.index} ({item.machine_code}): {item.reasons.join("; ")}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            <button type="submit" className="btn-primary" disabled={ingesting}>
              {ingesting ? "Gönderiliyor..." : "Telemetri Okuması Gönder"}
            </button>
          </form>
        </div>
      )}

      {(canReconcileOrders || canReconcileInventory) && (
        <div className="pilot-section-divider">
          <form className="pilot-subform" onSubmit={(e) => void handleReconcileSubmit(e)}>
            <div className="pilot-card-header">
              <h4>Salt Okunur ERP / MES Mutabakatı</h4>
              <div className="pilot-inline-controls">
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={fillReconcileSample}
                >
                  Örnek Şablon Doldur
                </button>
              </div>
            </div>

            <div className="pilot-form-grid">
              <label>
                Mutabakat Alanı
                <select
                  aria-label="Mutabakat Alanı"
                  value={reconcileDomain}
                  onChange={(e) => {
                    const next = e.target.value as "orders" | "inventory";
                    setReconcileDomain(next);
                    setReconcileReport(null);
                    setReconcileError(null);
                  }}
                >
                  {canReconcileOrders && <option value="orders">Sipariş Mutabakatı</option>}
                  {canReconcileInventory && <option value="inventory">Stok Mutabakatı</option>}
                </select>
              </label>

              {reconcileDomain === "orders" ? (
                <label>
                  Termin Toleransı (dk)
                  <input
                    type="number"
                    aria-label="Termin Toleransı (dk)"
                    min={0}
                    max={10080}
                    value={dueToleranceMinutes}
                    onChange={(e) => {
                      const v = Number(e.target.value);
                      if (Number.isFinite(v)) {
                        setDueToleranceMinutes(Math.max(0, Math.min(10080, Math.round(v))));
                      }
                    }}
                  />
                </label>
              ) : (
                <label>
                  Miktar Toleransı
                  <input
                    type="text"
                    aria-label="Stok Miktar Toleransı"
                    value={inventoryTolerance}
                    onChange={(e) => setInventoryTolerance(e.target.value)}
                  />
                </label>
              )}
            </div>

            <label>
              Dış Sistem JSON Dizisi
              <textarea
                aria-label="Dış Sistem Mutabakat JSON"
                className="pilot-json-textarea"
                rows={6}
                value={reconcileJson}
                onChange={(e) => setReconcileJson(e.target.value)}
              />
            </label>

            {reconcileError && (
              <div role="alert" className="import-error-alert">
                {reconcileError}
              </div>
            )}

            <button type="submit" className="btn-primary" disabled={reconciling}>
              {reconciling ? "Karşılaştırılıyor..." : "Salt Okunur Mutabakatı Çalıştır"}
            </button>
          </form>

          {reconcileReport && (
            <div className="pilot-detail-panel" aria-label="Mutabakat Raporu">
              <div className="pilot-kpi-strip">
                <div className="pilot-kpi-pill">
                  <span className="muted">Dış / Uygulama</span>
                  <strong>
                    {reconcileReport.external_count} / {reconcileReport.app_count}
                  </strong>
                </div>
                <div className="pilot-kpi-pill">
                  <span className="muted">Eşleşen</span>
                  <strong>{reconcileReport.matched_count}</strong>
                </div>
                <div className="pilot-kpi-pill">
                  <span className="muted">Uyumsuz</span>
                  <strong>{reconcileReport.mismatch_count}</strong>
                </div>
                <div className="pilot-kpi-pill">
                  <span className="muted">Uygulamada Eksik / Dışta Eksik</span>
                  <strong>
                    {reconcileReport.missing_in_app_count} /{" "}
                    {reconcileReport.missing_in_external_count}
                  </strong>
                </div>
              </div>

              <table className="pilot-table">
                <thead>
                  <tr>
                    <th>Anahtar</th>
                    <th>Fark Tipi</th>
                    <th>Alan</th>
                    <th>Dış Değer</th>
                    <th>Uygulama Değeri</th>
                    <th>Detay</th>
                  </tr>
                </thead>
                <tbody>
                  {reconcileReport.diffs.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="muted">
                        Fark tespit edilmedi; tüm kayıtlar uyumlu.
                      </td>
                    </tr>
                  ) : (
                    reconcileReport.diffs.map((d, idx) => (
                      <tr key={`${d.entity_key}-${d.diff_type}-${idx}`}>
                        <td>{d.entity_key}</td>
                        <td>{d.diff_type}</td>
                        <td>{d.field ?? "—"}</td>
                        <td>{d.external_value ?? "—"}</td>
                        <td>{d.app_value ?? "—"}</td>
                        <td>{d.detail}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
