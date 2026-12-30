import { type FormEvent, useEffect, useRef, useState } from "react";
import {
  cancelOptimizationRun,
  enqueueOptimizationRun,
  fetchMlModels,
  fetchOrders,
  PilotApiError,
  type MlModelVersionDto,
  type OptimizationRunDto,
  type OrderDto,
} from "../../api/pilotClient";
import { formatSiteDateTime } from "../../utils/formatters";

export interface PilotOptimizationPanelProps {
  siteId: string;
  siteTimezone: string;
  runs: OptimizationRunDto[];
  permissions: string[];
  csrfToken: string;
  onRunsChanged: () => Promise<void>;
  baseUrl?: string;
  onOpenPlan?: (planId: string) => void;
}

type ObjectiveMode = "tardiness_first" | "balanced" | "makespan_first";
type OrderScope = "all" | "selected";
type DurationSource = "standard_rates" | "ml_if_available";

export function PilotOptimizationPanel({
  siteId,
  siteTimezone,
  runs,
  permissions,
  csrfToken,
  onRunsChanged,
  baseUrl = "",
  onOpenPlan,
}: PilotOptimizationPanelProps) {
  const [planName, setPlanName] = useState<string>("Pilot Üretim Planı");
  const [horizonStart, setHorizonStart] = useState<string>("2026-12-14T05:00:00Z");
  const [horizonEnd, setHorizonEnd] = useState<string>("2026-12-21T05:00:00Z");
  const [maxTimeSeconds, setMaxTimeSeconds] = useState<number>(15);
  const [objectiveMode, setObjectiveMode] = useState<ObjectiveMode>("tardiness_first");
  const [orderScope, setOrderScope] = useState<OrderScope>("all");
  const [orders, setOrders] = useState<OrderDto[]>([]);
  const [orderOffset, setOrderOffset] = useState(0);
  const [nextOrderOffset, setNextOrderOffset] = useState<number | null>(null);
  const [loadingOrders, setLoadingOrders] = useState<boolean>(false);
  const [selectedOrderIds, setSelectedOrderIds] = useState<string[]>([]);
  const [includeDowntime, setIncludeDowntime] = useState<boolean>(true);
  const [durationSource, setDurationSource] = useState<DurationSource>("standard_rates");
  const [activeMlModel, setActiveMlModel] = useState<MlModelVersionDto | null>(null);
  const [loadingMlStatus, setLoadingMlStatus] = useState<boolean>(false);
  const [mlProbeDone, setMlProbeDone] = useState<boolean>(false);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [busyRunId, setBusyRunId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [issues, setIssues] = useState<Array<Record<string, unknown>>>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const retryKey = useRef<{ fingerprint: string; key: string } | null>(null);
  const canCreate = permissions.includes("plans:create");

  useEffect(() => {
    setOrders([]);
    setOrderOffset(0);
    setNextOrderOffset(null);
    setSelectedOrderIds([]);
    setOrderScope("all");
    setDurationSource("standard_rates");
    setActiveMlModel(null);
    setMlProbeDone(false);
  }, [siteId]);

  const handleDurationSourceChange = async (nextSource: DurationSource) => {
    setDurationSource(nextSource);
    if (nextSource !== "ml_if_available") {
      return;
    }
    setLoadingMlStatus(true);
    try {
      const models = await fetchMlModels(siteId, baseUrl);
      setActiveMlModel(models.find((m) => m.status === "active") ?? null);
    } catch {
      setActiveMlModel(null);
    } finally {
      setLoadingMlStatus(false);
      setMlProbeDone(true);
    }
  };

  const loadOrderPage = async (offset: number, initialize = false) => {
    setLoadingOrders(true);
    setErrorMsg(null);
    try {
      const loaded = await fetchOrders(siteId, baseUrl, offset);
      const schedulable = loaded.items.filter((o) => o.status === "open" || o.status === "in_progress");
      setOrders(schedulable);
      setOrderOffset(offset);
      setNextOrderOffset(loaded.nextOffset);
      if (initialize) setSelectedOrderIds(schedulable.map((o) => o.id));
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Sipariş listesi alınamadı.");
    } finally {
      setLoadingOrders(false);
    }
  };

  const handleOrderScopeChange = async (nextScope: OrderScope) => {
    setOrderScope(nextScope);
    if (nextScope === "selected" && orders.length === 0) await loadOrderPage(0, true);
  };

  const toggleOrderSelection = (orderId: string) => {
    setSelectedOrderIds((prev) =>
      prev.includes(orderId) ? prev.filter((id) => id !== orderId) : [...prev, orderId],
    );
  };

  const handleEnqueue = async (e: FormEvent) => {
    e.preventDefault();
    if (orderScope === "selected" && selectedOrderIds.length === 0) {
      setErrorMsg("Seçili sipariş kapsamı için en az bir sipariş işaretleyin.");
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    setIssues([]);
    setStatusMsg(null);
    try {
      const payload = {
          site_id: siteId,
          plan_name: planName.trim(),
          horizon_start: horizonStart.trim(),
          horizon_end: horizonEnd.trim(),
          order_ids: orderScope === "selected" ? selectedOrderIds : undefined,
          max_time_seconds: maxTimeSeconds,
          include_downtime: includeDowntime,
          objective_config: { objective_mode: objectiveMode },
          duration_source: durationSource,
      };
      const fingerprint = JSON.stringify(payload);
      if (retryKey.current?.fingerprint !== fingerprint) {
        retryKey.current = { fingerprint, key: globalThis.crypto.randomUUID() };
      }
      const created = await enqueueOptimizationRun(payload, csrfToken, baseUrl, retryKey.current.key);
      retryKey.current = null;
      setStatusMsg(`Optimizasyon işi kuyruğa alındı (${created.id}).`);
      await onRunsChanged();
    } catch (err) {
      if (err instanceof PilotApiError && err.issues) {
        setIssues(err.issues);
      }
      setErrorMsg(err instanceof Error ? err.message : "Optimizasyon işi başlatılamadı.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancel = async (runId: string) => {
    setBusyRunId(runId);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await cancelOptimizationRun(runId, csrfToken, baseUrl);
      setStatusMsg(`Optimizasyon işi iptal edildi (${runId}).`);
      await onRunsChanged();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "İptal işlemi başarısız oldu.");
    } finally {
      setBusyRunId(null);
    }
  };

  return (
    <section className="pilot-card" aria-label="Asenkron CP-SAT Optimizasyon">
      <h3>Asenkron CP-SAT Optimizasyon Çalıştırma</h3>

      {canCreate && (
        <form className="pilot-opt-form" onSubmit={(e) => void handleEnqueue(e)}>
          <div className="pilot-form-grid">
            <div className="pilot-field">
              <label htmlFor="opt-plan-name">Plan Adı</label>
              <input
                id="opt-plan-name"
                type="text"
                value={planName}
                onChange={(e) => setPlanName(e.target.value)}
                disabled={submitting}
                required
              />
            </div>
            <div className="pilot-field">
              <label htmlFor="opt-horizon-start">Ufuk Başlangıcı (UTC ISO)</label>
              <input
                id="opt-horizon-start"
                type="text"
                value={horizonStart}
                onChange={(e) => setHorizonStart(e.target.value)}
                disabled={submitting}
                required
              />
            </div>
            <div className="pilot-field">
              <label htmlFor="opt-horizon-end">Ufuk Bitişi (UTC ISO)</label>
              <input
                id="opt-horizon-end"
                type="text"
                value={horizonEnd}
                onChange={(e) => setHorizonEnd(e.target.value)}
                disabled={submitting}
                required
              />
            </div>
            <div className="pilot-field">
              <label htmlFor="opt-max-time">Maks. Süre (sn)</label>
              <input
                id="opt-max-time"
                type="number"
                min={1}
                max={300}
                value={maxTimeSeconds}
                onChange={(e) => setMaxTimeSeconds(Number(e.target.value))}
                disabled={submitting}
              />
            </div>
            <div className="pilot-field">
              <label htmlFor="opt-objective-mode">Hedef Önceliği</label>
              <select
                id="opt-objective-mode"
                value={objectiveMode}
                onChange={(e) => setObjectiveMode(e.target.value as ObjectiveMode)}
                disabled={submitting}
              >
                <option value="tardiness_first">Önce Teslim Gecikmesi (Varsayılan)</option>
                <option value="balanced">Dengeli (Gecikme + Makespan)</option>
                <option value="makespan_first">Önce Toplam Süre (Makespan)</option>
              </select>
            </div>
            <div className="pilot-field">
              <label htmlFor="opt-order-scope">Sipariş Kapsamı</label>
              <select
                id="opt-order-scope"
                value={orderScope}
                onChange={(e) => void handleOrderScopeChange(e.target.value as OrderScope)}
                disabled={submitting}
              >
                <option value="all">Tüm Açık Siparişler</option>
                <option value="selected">Seçili Siparişler</option>
              </select>
            </div>
            <div className="pilot-field">
              <label htmlFor="opt-duration-source">Süre Tahmin Kaynağı</label>
              <select
                id="opt-duration-source"
                value={durationSource}
                onChange={(e) => void handleDurationSourceChange(e.target.value as DurationSource)}
                disabled={submitting}
              >
                <option value="standard_rates">Standart Makine Hızları (Varsayılan)</option>
                <option value="ml_if_available">
                  Aktif ML Süre Modeli (Yoksa Standart Hıza Düş)
                </option>
              </select>
            </div>
          </div>

          {durationSource === "ml_if_available" && (
            <div className="pilot-transparency-box" role="status">
              {loadingMlStatus ? (
                <span className="muted">Aktif ML model durumu kontrol ediliyor...</span>
              ) : activeMlModel ? (
                <span>
                  Aktif ML Modeli: <strong>{activeMlModel.version_tag}</strong> • ML MAE:{" "}
                  <strong>
                    {activeMlModel.ml_test_metrics?.mae_minutes.toFixed(2) ?? "—"} dk
                  </strong>{" "}
                  • Konformal Belirsizlik:{" "}
                  <strong>
                    ±{activeMlModel.uncertainty_half_width_minutes?.toFixed(2) ?? "—"} dk
                  </strong>{" "}
                  • Drift: <strong>{activeMlModel.drift.status}</strong>
                </span>
              ) : mlProbeDone ? (
                <span>
                  Uyarı: Bu tesis için aktif ML modeli bulunamadı. Çalıştırma otomatik olarak
                  standart makine hızlarına geri dönecektir.
                </span>
              ) : null}
            </div>
          )}

          {orderScope === "selected" && (
            <div className="pilot-order-scope">
              <strong>Sipariş Seçimi ({selectedOrderIds.length} seçili)</strong>
              <p className="muted">Seçimler sayfalar arasında korunur. Tüm siparişler için kapsamı "Tümü" seçin.</p>
              <div className="pilot-inline-form">
                <button type="button" className="btn-secondary" disabled={loadingOrders || orderOffset === 0}
                  onClick={() => void loadOrderPage(Math.max(0, orderOffset - 100))}>Önceki siparişler</button>
                <span>{orderOffset + 1}–{orderOffset + orders.length}</span>
                <button type="button" className="btn-secondary" disabled={loadingOrders || nextOrderOffset === null}
                  onClick={() => nextOrderOffset !== null && void loadOrderPage(nextOrderOffset)}>Sonraki siparişler</button>
              </div>
              {loadingOrders && <p className="muted">Siparişler yükleniyor...</p>}
              {!loadingOrders && orders.length === 0 && (
                <p className="muted">Bu tesiste açık veya işlemde sipariş bulunamadı.</p>
              )}
              {!loadingOrders && orders.length > 0 && (
                <div className="pilot-order-checklist">
                  {orders.map((order) => (
                    <label key={order.id} className="pilot-checkbox">
                      <input
                        type="checkbox"
                        checked={selectedOrderIds.includes(order.id)}
                        onChange={() => toggleOrderSelection(order.id)}
                        disabled={submitting}
                      />
                      <span>
                        {order.order_no} — {order.customer_name} (Öncelik {order.priority})
                      </span>
                    </label>
                  ))}
                </div>
              )}
            </div>
          )}

          <label className="pilot-checkbox">
            <input
              type="checkbox"
              checked={includeDowntime}
              onChange={(e) => setIncludeDowntime(e.target.checked)}
              disabled={submitting}
            />
            Duruş ve Bakım Pencerelerini Dahil Et
          </label>

          <button type="submit" className="btn-primary" disabled={submitting}>
            {submitting ? "Kuyruğa Alınıyor..." : "Optimizasyonu Başlat"}
          </button>
        </form>
      )}

      {errorMsg && (
        <div role="alert" className="import-error-alert">
          <p>{errorMsg}</p>
          {issues.length > 0 && (
            <ul>
              {issues.map((item, idx) => (
                <li key={idx}>
                  <strong>{String(item.code ?? "HATA")}:</strong>{" "}
                  {String(item.message ?? JSON.stringify(item))}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {statusMsg && (
        <div role="status" className="pilot-status-note">
          {statusMsg}
        </div>
      )}

      <div className="pilot-runs-header">
        <h4>Son Optimizasyon Çalıştırmaları</h4>
        <button type="button" className="btn-secondary" onClick={() => void onRunsChanged()}>
          Listeyi Yenile
        </button>
      </div>

      {runs.length === 0 ? (
        <p className="muted">Bu tesis için henüz optimizasyon çalıştırması bulunmuyor.</p>
      ) : (
        <div className="table-scroll">
          <table className="pilot-table">
            <thead>
              <tr>
                <th>İş ID</th>
                <th>Durum</th>
                <th>Plan Adı</th>
                <th>Çözücü</th>
                <th>Amaç / Gap</th>
                <th>Süre (sn)</th>
                <th>Oluşturuldu ({siteTimezone})</th>
                <th>Taslak Plan</th>
                <th>İşlem</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => {
                const canCancel =
                  canCreate && (run.status === "queued" || run.status === "running");
                const reportCode =
                  run.infeasibility_report &&
                  typeof run.infeasibility_report.code === "string"
                    ? run.infeasibility_report.code
                    : null;

                return (
                  <tr key={run.id}>
                    <td>{run.id}</td>
                    <td>
                      <span className={`status-badge status-badge-${run.status}`}>
                        {run.status}
                      </span>
                      {reportCode && <span className="muted"> ({reportCode})</span>}
                    </td>
                    <td>{String(run.parameters.plan_name ?? "—")}</td>
                    <td>{run.solver_name}</td>
                    <td>
                      {run.objective_value ?? "—"}
                      {run.gap_percent ? ` (Gap %${run.gap_percent})` : ""}
                    </td>
                    <td>{run.runtime_seconds ?? "—"}</td>
                    <td>{formatSiteDateTime(run.created_at, siteTimezone)}</td>
                    <td>
                      {run.plan_id ? (
                        onOpenPlan ? (
                          <button
                            type="button"
                            className="btn-secondary"
                            onClick={() => onOpenPlan(run.plan_id!)}
                          >
                            Planı Aç ({run.plan_id})
                          </button>
                        ) : (
                          run.plan_id
                        )
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {canCancel ? (
                        <button
                          type="button"
                          className="btn-warn"
                          disabled={busyRunId === run.id}
                          onClick={() => void handleCancel(run.id)}
                        >
                          İptal Et
                        </button>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
