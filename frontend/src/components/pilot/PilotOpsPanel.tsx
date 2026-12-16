import { useCallback, useEffect, useState } from "react";
import {
  fetchAuditLogs,
  fetchOpsMetrics,
  type AuditLogDto,
  type LatencySummaryDto,
  type OpsMetricsDto,
} from "../../api/pilotClient";
import { formatSiteDateTime } from "../../utils/formatters";

export interface PilotOpsPanelProps {
  siteTimezone: string;
  permissions: string[];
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

export function PilotOpsPanel({
  siteTimezone,
  permissions,
  baseUrl = "",
}: PilotOpsPanelProps) {
  const canReadAudit = permissions.includes("audit:read");

  const [metrics, setMetrics] = useState<OpsMetricsDto | null>(null);
  const [auditLogs, setAuditLogs] = useState<AuditLogDto[]>([]);
  const [loading, setLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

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
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Sistem SLO metrikleri ve denetim kayıtları alınamadı.",
      );
    } finally {
      setLoading(false);
    }
  }, [baseUrl, canReadAudit]);

  useEffect(() => {
    if (!canReadAudit) {
      setMetrics(null);
      setAuditLogs([]);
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

  return (
    <section className="pilot-card" aria-label="Sistem SLO Metrikleri ve Denetim Kayıtları">
      <div className="pilot-card-header">
        <div>
          <h3>Sistem Sağlığı, SLO Gecikmeleri ve Denetim Kayıtları</h3>
          <p className="muted">
            Şirket kapsamındaki canlı HTTP gecikmeleri, çözücü istatistikleri ve değiştirilemez
            denetim günlüğü ({siteTimezone}).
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
