import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  createPilotFeedback,
  createPilotKpiSnapshot,
  fetchAuditLogs,
  fetchOpsMetrics,
  fetchPilotFeedback,
  fetchPilotGovernance,
  fetchPilotKpiEvaluation,
  reclaimStaleRuns,
  type AuditLogDto,
  type KpiDataSource,
  type KpiPeriodType,
  type LatencySummaryDto,
  type OpsMetricsDto,
  type PilotFeedbackCategory,
  type PilotFeedbackDto,
  type PilotFeedbackOutcome,
  type PilotGovernanceDto,
  type PilotKpiEvaluationDto,
} from "../../api/pilotClient";
import { formatSiteDateTime } from "../../utils/formatters";

export interface PilotOpsPanelProps {
  siteId?: string;
  siteTimezone: string;
  permissions: string[];
  csrfToken?: string;
  baseUrl?: string;
}

function formatUptime(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hrs > 0) {
    return `${hrs} sa ${mins} dk`;
  }
  if (mins > 0) {
    return `${mins} dk ${secs} sn`;
  }
  return `${secs} sn`;
}

function formatMs(val: number | null): string {
  if (val === null || Number.isNaN(val)) {
    return "—";
  }
  return `${val.toFixed(1)} ms`;
}

function formatSec(val: number | null): string {
  if (val === null || Number.isNaN(val)) {
    return "—";
  }
  return `${val.toFixed(2)} sn`;
}

function formatPctRatio(val: string | number | null | undefined): string {
  if (val === null || val === undefined || val === "") {
    return "—";
  }
  const num = Number(val);
  if (Number.isNaN(num)) {
    return "—";
  }
  return `%${(num * 100).toFixed(1)}`;
}

function formatPctDelta(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) {
    return "—";
  }
  const pct = val * 100;
  const sign = pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(1)} puan`;
}

function formatIntDelta(val: number | null | undefined, unit: string): string {
  if (val === null || val === undefined || Number.isNaN(val)) {
    return "—";
  }
  const sign = val > 0 ? "+" : "";
  return `${sign}${val} ${unit}`;
}

function summarizeValues(values: Record<string, unknown> | null): string {
  if (!values) {
    return "—";
  }
  const raw = JSON.stringify(values);
  return raw.length > 120 ? `${raw.slice(0, 117)}...` : raw;
}

function sloStatusBadge(latency: LatencySummaryDto, targetMs: number): {
  label: string;
  toneClass: string;
} {
  if (latency.p95_ms === null) {
    return { label: "Örnek Yok", toneClass: "solver-badge-neutral" };
  }
  if (latency.p95_ms <= targetMs) {
    return { label: "SLO Uygun", toneClass: "solver-badge-ok" };
  }
  return { label: "SLO Aşıldı", toneClass: "solver-badge-error" };
}

function postureBadge(status: "pass" | "warn" | "fail"): {
  label: string;
  toneClass: string;
} {
  if (status === "pass") {
    return { label: "Uygun", toneClass: "solver-badge-ok" };
  }
  if (status === "warn") {
    return { label: "Uyarı", toneClass: "solver-badge-neutral" };
  }
  return { label: "Risk / Fail", toneClass: "solver-badge-error" };
}

export function PilotOpsPanel({
  siteId,
  siteTimezone,
  permissions,
  csrfToken = "",
  baseUrl = "",
}: PilotOpsPanelProps) {
  const canReadAudit = permissions.includes("audit:read");
  const canManageSites = permissions.includes("sites:manage");

  const [metrics, setMetrics] = useState<OpsMetricsDto | null>(null);
  const [auditLogs, setAuditLogs] = useState<AuditLogDto[]>([]);
  const [governance, setGovernance] = useState<PilotGovernanceDto | null>(null);
  const [kpiEval, setKpiEval] = useState<PilotKpiEvaluationDto | null>(null);
  const [feedbackList, setFeedbackList] = useState<PilotFeedbackDto[]>([]);
  const [loading, setLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  // Pilot KPI form state
  const [kpiLabel, setKpiLabel] = useState<string>("Pilot 2. Hafta Ölçümü");
  const [kpiPeriodType, setKpiPeriodType] = useState<KpiPeriodType>("baseline");
  const [kpiDataSource, setKpiDataSource] = useState<KpiDataSource>("measured_factory");
  const [kpiMethod, setKpiMethod] = useState<string>(
    "Üretim gerçekleşmeleri + vardiya defteri ölçümü",
  );
  const [kpiOtdPct, setKpiOtdPct] = useState<string>("82");
  const [kpiUtilPct, setKpiUtilPct] = useState<string>("74");
  const [kpiMakespanMin, setKpiMakespanMin] = useState<string>("1440");
  const [kpiOvertimeMin, setKpiOvertimeMin] = useState<string>("180");
  const [kpiAdherencePct, setKpiAdherencePct] = useState<string>("78");
  const [kpiScrapPct, setKpiScrapPct] = useState<string>("3.2");
  const [kpiEnergy, setKpiEnergy] = useState<string>("1.45");
  const [savingKpi, setSavingKpi] = useState<boolean>(false);

  // Feedback / UAT form state
  const [fbCategory, setFbCategory] = useState<PilotFeedbackCategory>("uat_check");
  const [fbArea, setFbArea] = useState<string>("Plan Onayı ve Gantt");
  const [fbOutcome, setFbOutcome] = useState<PilotFeedbackOutcome>("approved");
  const [fbRating, setFbRating] = useState<string>("5");
  const [fbSummary, setFbSummary] = useState<string>("");
  const [savingFb, setSavingFb] = useState<boolean>(false);

  const loadOpsData = useCallback(async () => {
    if (!canReadAudit) {
      return;
    }
    setLoading(true);
    setErrorMsg(null);
    try {
      const [metricsData, logsData] = await Promise.all([
        fetchOpsMetrics(baseUrl),
        fetchAuditLogs(50, 0, baseUrl),
      ]);
      setMetrics(metricsData);
      setAuditLogs(logsData);

      if (siteId) {
        const [govData, kpiData, fbData] = await Promise.all([
          fetchPilotGovernance(siteId, baseUrl),
          fetchPilotKpiEvaluation(siteId, baseUrl),
          fetchPilotFeedback(siteId, 25, baseUrl),
        ]);
        setGovernance(govData);
        setKpiEval(kpiData);
        setFeedbackList(fbData);
      } else {
        setGovernance(null);
        setKpiEval(null);
        setFeedbackList([]);
      }
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Sistem SLO metrikleri ve denetim kayıtları alınamadı.",
      );
    } finally {
      setLoading(false);
    }
  }, [baseUrl, canReadAudit, siteId]);

  useEffect(() => {
    if (!canReadAudit) {
      setMetrics(null);
      setAuditLogs([]);
      setGovernance(null);
      setKpiEval(null);
      setFeedbackList([]);
      return;
    }
    void loadOpsData();
  }, [canReadAudit, loadOpsData]);

  if (!canReadAudit) {
    return (
      <section className="pilot-card">
        <p role="alert">
          Sistem SLO metrikleri ve denetim kayıtlarını görüntülemek için denetim yetkisi
          {" (`audit:read`) "}gereklidir.
        </p>
      </section>
    );
  }

  const handleReclaimStale = async () => {
    if (!csrfToken) {
      return;
    }
    setActionMsg(null);
    setErrorMsg(null);
    try {
      const res = await reclaimStaleRuns(csrfToken, 900, baseUrl);
      setActionMsg(`${res.reclaimed_count} adet takılı optimizasyon koşusu güvenli şekilde işlendi.`);
      await loadOpsData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Takılı iş kurtarma başarısız oldu.");
    }
  };

  const handleKpiSubmit = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!siteId || !csrfToken) {
      return;
    }
    setSavingKpi(true);
    setErrorMsg(null);
    setActionMsg(null);
    try {
      const now = new Date();
      const weekAgo = new Date(now.getTime() - 7 * 24 * 3600 * 1000);
      await createPilotKpiSnapshot(
        {
          site_id: siteId,
          label: kpiLabel.trim(),
          period_type: kpiPeriodType,
          data_source: kpiDataSource,
          period_start: weekAgo.toISOString(),
          period_end: now.toISOString(),
          measurement_method: kpiMethod.trim(),
          on_time_delivery_ratio: kpiOtdPct ? Number(kpiOtdPct) / 100 : null,
          machine_utilization_ratio: kpiUtilPct ? Number(kpiUtilPct) / 100 : null,
          makespan_minutes: kpiMakespanMin ? Number(kpiMakespanMin) : null,
          overtime_minutes: kpiOvertimeMin ? Number(kpiOvertimeMin) : null,
          schedule_adherence_ratio: kpiAdherencePct ? Number(kpiAdherencePct) / 100 : null,
          scrap_rate_ratio: kpiScrapPct ? Number(kpiScrapPct) / 100 : null,
          energy_per_unit_kwh: kpiEnergy ? Number(kpiEnergy) : null,
        },
        csrfToken,
        baseUrl,
      );
      setActionMsg("Pilot KPI ölçüm kaydı kaydedildi.");
      await loadOpsData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "KPI kaydı oluşturulamadı.");
    } finally {
      setSavingKpi(false);
    }
  };

  const handleFeedbackSubmit = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!siteId || !csrfToken || !fbSummary.trim()) {
      return;
    }
    setSavingFb(true);
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await createPilotFeedback(
        {
          site_id: siteId,
          category: fbCategory,
          workflow_area: fbArea.trim(),
          outcome: fbOutcome,
          rating: fbRating ? Number(fbRating) : null,
          summary: fbSummary.trim(),
        },
        csrfToken,
        baseUrl,
      );
      setFbSummary("");
      setActionMsg("Pilot geri bildirim / UAT kaydı eklendi.");
      await loadOpsData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Geri bildirim kaydedilemedi.");
    } finally {
      setSavingFb(false);
    }
  };

  const alerts = metrics?.alerts ?? [];
  const recentErrors = metrics?.recent_errors ?? [];
  const posture = metrics?.security_posture;

  return (
    <section className="pilot-card" aria-label="Sistem SLO Metrikleri ve Denetim Kayıtları">
      <div className="pilot-card-header">
        <div>
          <h3>Sistem Sağlığı, Güvenlik Hazırlığı, Pilot KPI ve Denetim Kayıtları</h3>
          <p className="muted">
            Şirket kapsamındaki canlı HTTP gecikmeleri, alarmlar, TLS/secret duruşu, öneri modu
            yönetişimi ve değişmez denetim günlüğü ({siteTimezone}).
          </p>
        </div>
        <button
          type="button"
          className="btn-secondary"
          disabled={loading}
          onClick={() => void loadOpsData()}
        >
          {loading ? "Yükleniyor..." : "Yenile"}
        </button>
      </div>

      {errorMsg && (
        <div role="alert" className="import-error-alert">
          {errorMsg}
        </div>
      )}
      {actionMsg && (
        <div role="status" className="pilot-banner">
          {actionMsg}
        </div>
      )}

      {metrics && (
        <>
          <div className="pilot-kpi-strip" aria-label="Çalışma Zamanı ve HTTP Özeti">
            <div className="pilot-kpi-pill">
              <span className="muted">Çalışma Süresi</span>
              <strong>{formatUptime(metrics.uptime_seconds)}</strong>
            </div>
            <div className="pilot-kpi-pill">
              <span className="muted">Toplam HTTP İsteği</span>
              <strong>{metrics.http_total_requests}</strong>
              <span className="muted">
                4xx: {metrics.http_error_4xx} • 5xx: {metrics.http_error_5xx}
              </span>
            </div>
            <div className="pilot-kpi-pill">
              <span className="muted">Aktif Tesis / Oturum</span>
              <strong>
                {metrics.active_site_count} tesis / {metrics.active_session_count} oturum
              </strong>
            </div>
            <div className="pilot-kpi-pill">
              <span className="muted">Optimizasyon Koşuları</span>
              <strong>{metrics.optimization_runs.total_runs} toplam</strong>
              <span className="muted">
                p50: {formatSec(metrics.optimization_runs.completed_runtime_p50_seconds)} • p95:{" "}
                {formatSec(metrics.optimization_runs.completed_runtime_p95_seconds)}
              </span>
            </div>
          </div>

          <div className="pilot-section-divider">
            <div className="pilot-card-header">
              <h4>Operasyonel Alarmlar ve Hata Takibi</h4>
              {canManageSites && (metrics.stale_running_runs_count ?? 0) > 0 && csrfToken && (
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => void handleReclaimStale()}
                >
                  Takılı İşleri Kurtar ({metrics.stale_running_runs_count})
                </button>
              )}
            </div>
            {alerts.length === 0 ? (
              <p className="muted">Aktif SLO, worker, ML drift veya OT gecikme alarmı yok.</p>
            ) : (
              <ul className="pilot-alert-list" aria-label="Operasyonel Alarmlar">
                {alerts.map((al) => (
                  <li key={al.code} className="pilot-alert-item">
                    <span
                      className={`solver-badge ${al.severity === "critical" ? "solver-badge-error" : "solver-badge-neutral"}`}
                    >
                      {al.severity === "critical" ? "KRİTİK" : "UYARI"}
                    </span>{" "}
                    <strong>{al.title}</strong> — {al.detail}
                  </li>
                ))}
              </ul>
            )}

            {recentErrors.length > 0 && (
              <table className="pilot-table" aria-label="Son 5xx Hataları">
                <thead>
                  <tr>
                    <th>Zaman</th>
                    <th>İstek ID</th>
                    <th>Metot</th>
                    <th>Rota</th>
                    <th>Kod</th>
                  </tr>
                </thead>
                <tbody>
                  {recentErrors.map((err) => (
                    <tr key={`${err.request_id}-${err.timestamp_utc}`}>
                      <td>{formatSiteDateTime(err.timestamp_utc, siteTimezone)}</td>
                      <td>
                        <code>{err.request_id}</code>
                      </td>
                      <td>{err.method}</td>
                      <td>
                        <code>{err.route_template}</code>
                      </td>
                      <td>{err.status_code}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {posture && (
            <div className="pilot-section-divider">
              <h4>Güvenlik ve TLS Hazırlık Duruşu ({posture.app_env})</h4>
              <table className="pilot-table" aria-label="Güvenlik Duruşu Tablosu">
                <thead>
                  <tr>
                    <th>Kontrol</th>
                    <th>Durum</th>
                    <th>Özet</th>
                  </tr>
                </thead>
                <tbody>
                  {posture.checks.map((chk) => {
                    const badge = postureBadge(chk.status);
                    return (
                      <tr key={chk.key}>
                        <td>
                          <code>{chk.key}</code>
                        </td>
                        <td>
                          <span className={`solver-badge ${badge.toneClass}`}>{badge.label}</span>
                        </td>
                        <td>{chk.summary}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          <div className="pilot-section-divider">
            <h4>HTTP Gecikmesi ve SLO Hedefleri</h4>
            <table className="pilot-table" aria-label="SLO Gecikme Tablosu">
              <thead>
                <tr>
                  <th>Kategori</th>
                  <th>Örnek</th>
                  <th>p50</th>
                  <th>p95</th>
                  <th>p99</th>
                  <th>Maks</th>
                  <th>SLO Hedefi (p95)</th>
                  <th>Durum</th>
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    {
                      label: "Okuma (GET)",
                      summary: metrics.read_latency,
                      target: metrics.slo_targets.standard_read_p95_ms,
                    },
                    {
                      label: "Yazma (POST/PATCH)",
                      summary: metrics.write_latency,
                      target: metrics.slo_targets.standard_write_p95_ms,
                    },
                  ] as const
                ).map((row) => {
                  const badge = sloStatusBadge(row.summary, row.target);
                  return (
                    <tr key={row.label}>
                      <td>{row.label}</td>
                      <td>{row.summary.sample_count}</td>
                      <td>{formatMs(row.summary.p50_ms)}</td>
                      <td>{formatMs(row.summary.p95_ms)}</td>
                      <td>{formatMs(row.summary.p99_ms)}</td>
                      <td>{formatMs(row.summary.max_ms)}</td>
                      <td>≤ {row.target.toFixed(0)} ms</td>
                      <td>
                        <span className={`solver-badge ${badge.toneClass}`}>{badge.label}</span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="muted">
              Çözücü kuyruğa alma hedefi: ≤ {metrics.slo_targets.solver_submission_ms.toFixed(0)} ms
              {Object.keys(metrics.optimization_runs.by_status).length > 0 && (
                <>
                  {" "}
                  • Durum dağılımı:{" "}
                  {Object.entries(metrics.optimization_runs.by_status)
                    .map(([st, cnt]) => `${st}: ${cnt}`)
                    .join(", ")}
                </>
              )}
            </p>
          </div>
        </>
      )}

      {governance && (
        <div className="pilot-section-divider" aria-label="Pilot Öneri Modu Yönetişimi">
          <h4>Pilot Öneri Modu ve Çıkış Hazırlığı</h4>
          <p className="muted">
            Öneri modu zorunlu:{" "}
            <strong>{governance.advisory_mode_enforced ? "Evet (otomatik aktivasyon kapalı)" : "Hayır"}</strong>
            {" • "}Taslak: {governance.draft_plans_count} • Onaylı: {governance.approved_plans_count}
            {" • "}Aktif: {governance.active_plans_count} • UAT Onayı: {governance.uat_approved_count}
          </p>
          {governance.exit_blockers.length > 0 && (
            <ul>
              {governance.exit_blockers.map((blocker) => (
                <li key={blocker}>{blocker}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      {kpiEval && (
        <div className="pilot-section-divider" aria-label="Pilot KPI Baz ve Dönem Değerlendirmesi">
          <h4>Pilot KPI Değerlendirmesi (Baz Dönem vs Pilot)</h4>
          {!kpiEval.is_real_factory_evaluated && (
            <p className="muted">
              <strong>Not:</strong> Gerçek fabrika baz + pilot ölçümü tamamlanana kadar karşılaştırma
              nihai pilot başarısı sayılmaz.
            </p>
          )}
          {kpiEval.warnings.map((w) => (
            <p key={w} className="muted">
              • {w}
            </p>
          ))}
          <table className="pilot-table" aria-label="Pilot KPI Karşılaştırma Tablosu">
            <thead>
              <tr>
                <th>KPI</th>
                <th>Baz Dönem</th>
                <th>Pilot Dönem</th>
                <th>Değişim</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>Zamanında Teslimat</td>
                <td>{formatPctRatio(kpiEval.baseline?.on_time_delivery_ratio)}</td>
                <td>{formatPctRatio(kpiEval.pilot?.on_time_delivery_ratio)}</td>
                <td>{formatPctDelta(kpiEval.deltas.on_time_delivery_delta)}</td>
              </tr>
              <tr>
                <td>Makine Kullanım Oranı</td>
                <td>{formatPctRatio(kpiEval.baseline?.machine_utilization_ratio)}</td>
                <td>{formatPctRatio(kpiEval.pilot?.machine_utilization_ratio)}</td>
                <td>{formatPctDelta(kpiEval.deltas.machine_utilization_delta)}</td>
              </tr>
              <tr>
                <td>Makespan</td>
                <td>
                  {kpiEval.baseline?.makespan_minutes !== null &&
                  kpiEval.baseline?.makespan_minutes !== undefined
                    ? `${kpiEval.baseline.makespan_minutes} dk`
                    : "—"}
                </td>
                <td>
                  {kpiEval.pilot?.makespan_minutes !== null &&
                  kpiEval.pilot?.makespan_minutes !== undefined
                    ? `${kpiEval.pilot.makespan_minutes} dk`
                    : "—"}
                </td>
                <td>{formatIntDelta(kpiEval.deltas.makespan_minutes_delta, "dk")}</td>
              </tr>
              <tr>
                <td>Fazla Mesai</td>
                <td>
                  {kpiEval.baseline?.overtime_minutes !== null &&
                  kpiEval.baseline?.overtime_minutes !== undefined
                    ? `${kpiEval.baseline.overtime_minutes} dk`
                    : "—"}
                </td>
                <td>
                  {kpiEval.pilot?.overtime_minutes !== null &&
                  kpiEval.pilot?.overtime_minutes !== undefined
                    ? `${kpiEval.pilot.overtime_minutes} dk`
                    : "—"}
                </td>
                <td>{formatIntDelta(kpiEval.deltas.overtime_minutes_delta, "dk")}</td>
              </tr>
              <tr>
                <td>Plan Uyumu</td>
                <td>{formatPctRatio(kpiEval.baseline?.schedule_adherence_ratio)}</td>
                <td>{formatPctRatio(kpiEval.pilot?.schedule_adherence_ratio)}</td>
                <td>{formatPctDelta(kpiEval.deltas.schedule_adherence_delta)}</td>
              </tr>
              <tr>
                <td>Fire Oranı</td>
                <td>{formatPctRatio(kpiEval.baseline?.scrap_rate_ratio)}</td>
                <td>{formatPctRatio(kpiEval.pilot?.scrap_rate_ratio)}</td>
                <td>{formatPctDelta(kpiEval.deltas.scrap_rate_delta)}</td>
              </tr>
              <tr>
                <td>Enerji / Birim (kWh)</td>
                <td>{kpiEval.baseline?.energy_per_unit_kwh ?? "—"}</td>
                <td>{kpiEval.pilot?.energy_per_unit_kwh ?? "—"}</td>
                <td>
                  {kpiEval.deltas.energy_per_unit_kwh_delta !== null
                    ? `${kpiEval.deltas.energy_per_unit_kwh_delta > 0 ? "+" : ""}${kpiEval.deltas.energy_per_unit_kwh_delta.toFixed(3)} kWh`
                    : "—"}
                </td>
              </tr>
            </tbody>
          </table>

          {siteId && csrfToken && (
            <form onSubmit={(e) => void handleKpiSubmit(e)} className="pilot-inline-form">
              <input
                type="text"
                aria-label="KPI Etiketi"
                value={kpiLabel}
                onChange={(e) => setKpiLabel(e.target.value)}
                placeholder="Ölçüm etiketi"
                required
              />
              <select
                aria-label="KPI Dönem Tipi"
                value={kpiPeriodType}
                onChange={(e) => setKpiPeriodType(e.target.value as KpiPeriodType)}
              >
                <option value="baseline">Baz Dönem</option>
                <option value="pilot">Pilot Dönem</option>
              </select>
              <select
                aria-label="KPI Veri Kaynağı"
                value={kpiDataSource}
                onChange={(e) => setKpiDataSource(e.target.value as KpiDataSource)}
              >
                <option value="measured_factory">Gerçek Fabrika Ölçümü</option>
                <option value="synthetic_demo">Sentetik / Demo</option>
              </select>
              <input
                type="text"
                aria-label="Ölçüm Yöntemi"
                value={kpiMethod}
                onChange={(e) => setKpiMethod(e.target.value)}
                placeholder="Ölçüm yöntemi"
                required
              />
              <input
                type="number"
                step="0.1"
                aria-label="Zamanında Teslimat %"
                value={kpiOtdPct}
                onChange={(e) => setKpiOtdPct(e.target.value)}
                placeholder="OTD %"
              />
              <input
                type="number"
                step="0.1"
                aria-label="Makine Kullanımı %"
                value={kpiUtilPct}
                onChange={(e) => setKpiUtilPct(e.target.value)}
                placeholder="Kullanım %"
              />
              <input
                type="number"
                aria-label="Makespan (dk)"
                value={kpiMakespanMin}
                onChange={(e) => setKpiMakespanMin(e.target.value)}
                placeholder="Makespan dk"
              />
              <input
                type="number"
                aria-label="Fazla Mesai (dk)"
                value={kpiOvertimeMin}
                onChange={(e) => setKpiOvertimeMin(e.target.value)}
                placeholder="Fazla mesai dk"
              />
              <input
                type="number"
                step="0.1"
                aria-label="Plan Uyumu %"
                value={kpiAdherencePct}
                onChange={(e) => setKpiAdherencePct(e.target.value)}
                placeholder="Uyum %"
              />
              <input
                type="number"
                step="0.1"
                aria-label="Fire Oranı %"
                value={kpiScrapPct}
                onChange={(e) => setKpiScrapPct(e.target.value)}
                placeholder="Fire %"
              />
              <input
                type="number"
                step="0.01"
                aria-label="Enerji kWh/birim"
                value={kpiEnergy}
                onChange={(e) => setKpiEnergy(e.target.value)}
                placeholder="kWh/birim"
              />
              <button type="submit" className="btn-secondary" disabled={savingKpi}>
                {savingKpi ? "Kaydediliyor..." : "KPI Ölçümü Kaydet"}
              </button>
            </form>
          )}
        </div>
      )}

      {siteId && (
        <div className="pilot-section-divider" aria-label="Pilot Geri Bildirim ve UAT">
          <h4>Üretim Müdürü / Operatör Geri Bildirimi ve UAT Kayıtları</h4>
          {csrfToken && (
            <form onSubmit={(e) => void handleFeedbackSubmit(e)} className="pilot-inline-form">
              <select
                aria-label="Geri Bildirim Kategorisi"
                value={fbCategory}
                onChange={(e) => setFbCategory(e.target.value as PilotFeedbackCategory)}
              >
                <option value="uat_check">UAT Doğrulama</option>
                <option value="plan_review">Plan İncelemesi</option>
                <option value="operator_feedback">Operatör Geri Bildirimi</option>
                <option value="data_quality">Veri Kalitesi</option>
                <option value="usability">Kullanılabilirlik</option>
                <option value="incident">Olay / Aksaklık</option>
              </select>
              <input
                type="text"
                aria-label="İş Akışı Alanı"
                value={fbArea}
                onChange={(e) => setFbArea(e.target.value)}
                placeholder="İş akışı alanı"
                required
              />
              <select
                aria-label="Geri Bildirim Sonucu"
                value={fbOutcome}
                onChange={(e) => setFbOutcome(e.target.value as PilotFeedbackOutcome)}
              >
                <option value="approved">Onaylandı</option>
                <option value="needs_adjustment">Düzenleme Gerekli</option>
                <option value="blocked">Engellendi</option>
                <option value="note">Bilgi Notu</option>
              </select>
              <select
                aria-label="Puan"
                value={fbRating}
                onChange={(e) => setFbRating(e.target.value)}
              >
                <option value="5">5 / 5</option>
                <option value="4">4 / 5</option>
                <option value="3">3 / 5</option>
                <option value="2">2 / 5</option>
                <option value="1">1 / 5</option>
              </select>
              <input
                type="text"
                aria-label="Geri Bildirim Özeti"
                value={fbSummary}
                onChange={(e) => setFbSummary(e.target.value)}
                placeholder="Gözlem veya UAT sonucu yazın..."
                required
              />
              <button type="submit" className="btn-primary" disabled={savingFb}>
                {savingFb ? "Kaydediliyor..." : "Geri Bildirim Kaydet"}
              </button>
            </form>
          )}

          {feedbackList.length === 0 ? (
            <p className="muted">Henüz pilot geri bildirimi veya UAT kaydı eklenmedi.</p>
          ) : (
            <table className="pilot-table" aria-label="Pilot Geri Bildirim Tablosu">
              <thead>
                <tr>
                  <th>Zaman</th>
                  <th>Yazar</th>
                  <th>Kategori</th>
                  <th>Alan</th>
                  <th>Sonuç</th>
                  <th>Özet</th>
                </tr>
              </thead>
              <tbody>
                {feedbackList.map((fb) => (
                  <tr key={fb.id}>
                    <td>{formatSiteDateTime(fb.created_at, siteTimezone)}</td>
                    <td>
                      {fb.author_name ?? fb.author_role} ({fb.author_role})
                    </td>
                    <td>{fb.category}</td>
                    <td>{fb.workflow_area}</td>
                    <td>{fb.outcome}</td>
                    <td>{fb.summary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      <div className="pilot-section-divider">
        <h4>Son Denetim Kayıtları (Audit Logs)</h4>
        <table className="pilot-table" aria-label="Denetim Kayıtları Tablosu">
          <thead>
            <tr>
              <th>Zaman</th>
              <th>Eylem</th>
              <th>Varlık</th>
              <th>Varlık ID</th>
              <th>Kullanıcı ID</th>
              <th>Değer Özeti</th>
            </tr>
          </thead>
          <tbody>
            {auditLogs.length === 0 ? (
              <tr>
                <td colSpan={6} className="muted">
                  Henüz denetim kaydı bulunmuyor.
                </td>
              </tr>
            ) : (
              auditLogs.map((entry) => (
                <tr key={entry.id}>
                  <td>{formatSiteDateTime(entry.created_at, siteTimezone)}</td>
                  <td>
                    <span className="status-badge status-badge-approved">{entry.action}</span>
                  </td>
                  <td>{entry.entity_type}</td>
                  <td>{entry.entity_id ?? "—"}</td>
                  <td>{entry.user_id ?? "—"}</td>
                  <td>
                    <code>{summarizeValues(entry.new_values)}</code>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
