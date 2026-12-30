import { useCallback, useEffect, useMemo, useState } from "react";
import {
  activatePlan,
  approvePlan,
  archivePlan,
  fetchPlanComparison,
  fetchPlanSchedule,
  getPlanCsvExportUrl,
  restorePlanAsDraft,
  type PlanComparisonDto,
  type PlanDto,
  type PlanScheduleDto,
} from "../../api/pilotClient";
import { formatSiteDateTime } from "../../utils/formatters";
import { PilotGanttChart } from "./PilotGanttChart";
import { PilotPlanComparePanel } from "./PilotPlanComparePanel";

export interface PilotPlanBoardProps {
  siteTimezone: string;
  plans: PlanDto[];
  permissions: string[];
  csrfToken: string;
  onPlansChanged: () => Promise<void>;
  baseUrl?: string;
  selectedPlanIdOverride?: string | null;
  onClearPlanSelectionOverride?: () => void;
}

const PLAN_STATUS_LABELS: Record<PlanDto["status"], string> = {
  draft: "Taslak",
  approved: "Onaylı",
  active: "Aktif",
  superseded: "Eski Sürüm",
  archived: "Arşiv",
};

function formatSolverBadge(status: string | null): { icon: string; label: string; tone: string } {
  const normalized = (status ?? "").toUpperCase();
  if (normalized === "OPTIMAL") {
    return { icon: "✓", label: "OPTIMAL", tone: "ok" };
  }
  if (normalized === "FEASIBLE") {
    return { icon: "⚠", label: "FEASIBLE", tone: "warn" };
  }
  if (normalized === "INFEASIBLE") {
    return { icon: "✕", label: "INFEASIBLE", tone: "error" };
  }
  if (normalized.length > 0) {
    return { icon: "⚠", label: normalized, tone: "warn" };
  }
  return { icon: "—", label: "—", tone: "neutral" };
}

export function PilotPlanBoard({
  siteTimezone,
  plans,
  permissions,
  csrfToken,
  onPlansChanged,
  baseUrl = "",
  selectedPlanIdOverride = null,
  onClearPlanSelectionOverride,
}: PilotPlanBoardProps) {
  const [busyPlanId, setBusyPlanId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(null);
  const [scheduleView, setScheduleView] = useState<PlanScheduleDto | null>(null);
  const [loadingSchedule, setLoadingSchedule] = useState<boolean>(false);
  const [comparisonView, setComparisonView] = useState<PlanComparisonDto | null>(null);
  const [loadingComparison, setLoadingComparison] = useState<boolean>(false);

  const canApprove = permissions.includes("plans:approve");
  const canActivate = permissions.includes("plans:activate");
  const canCreate = permissions.includes("plans:create");

  const activePlan = useMemo(
    () => plans.find((p) => p.status === "active") ?? null,
    [plans],
  );

  const runAction = async (planId: string, actionLabel: string, fn: () => Promise<void>) => {
    setBusyPlanId(planId);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await fn();
      await onPlansChanged();
      setStatusMsg(actionLabel);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Plan işlemi başarısız oldu.");
    } finally {
      setBusyPlanId(null);
    }
  };

  const handleLoadSchedule = useCallback(
    async (planId: string) => {
      setSelectedPlanId(planId);
      setLoadingSchedule(true);
      setErrorMsg(null);
      try {
        const view = await fetchPlanSchedule(planId, baseUrl);
        setScheduleView(view);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "Plan çizelgesi yüklenemedi.");
        setScheduleView(null);
      } finally {
        setLoadingSchedule(false);
      }
    },
    [baseUrl],
  );

  useEffect(() => {
    if (!selectedPlanIdOverride) {
      return;
    }
    void handleLoadSchedule(selectedPlanIdOverride);
    onClearPlanSelectionOverride?.();
  }, [selectedPlanIdOverride, handleLoadSchedule, onClearPlanSelectionOverride]);

  const handleCompareWithActive = async (planId: string) => {
    if (!activePlan || activePlan.id === planId) {
      return;
    }
    setLoadingComparison(true);
    setErrorMsg(null);
    try {
      const result = await fetchPlanComparison(planId, activePlan.id, baseUrl);
      setComparisonView(result);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Plan karşılaştırması yüklenemedi.");
      setComparisonView(null);
    } finally {
      setLoadingComparison(false);
    }
  };

  return (
    <section className="pilot-card" aria-label="Üretim Planları ve Onay">
      <h3>Üretim Planları ve Sürüm Yönetimi</h3>
      {errorMsg && (
        <div role="alert" className="import-error-alert">
          {errorMsg}
        </div>
      )}
      {statusMsg && (
        <div role="status" className="pilot-status-note">
          {statusMsg}
        </div>
      )}

      {plans.length === 0 ? (
        <p className="muted">Bu tesis için henüz kaydedilmiş üretim planı bulunmuyor.</p>
      ) : (
        <div className="table-scroll">
          <table className="pilot-table">
            <thead>
              <tr>
                <th>Plan Adı</th>
                <th>Sürüm</th>
                <th>Durum</th>
                <th>Çözücü</th>
                <th>Amaç Değeri</th>
                <th>Onaylayan / Zaman</th>
                <th>Satır Sürümü</th>
                <th>İşlemler</th>
              </tr>
            </thead>
            <tbody>
              {plans.map((plan) => {
                const isBusy = busyPlanId === plan.id;
                const showApprove = plan.status === "draft" && canApprove;
                const showActivate = plan.status === "approved" && canActivate;
                const showArchive =
                  (plan.status === "draft" ||
                    plan.status === "approved" ||
                    plan.status === "superseded") &&
                  (canApprove || (plan.status === "draft" && canCreate));
                const showRestore =
                  canCreate && (plan.status === "superseded" || plan.status === "archived");
                const showCompare = Boolean(
                  activePlan && activePlan.id !== plan.id && plan.status !== "active",
                );
                const solverBadge = formatSolverBadge(plan.solver_status);

                return (
                  <tr key={plan.id}>
                    <td>{plan.plan_name}{(plan.objective_config.solution as { source?: string } | undefined)?.source === "edd_fallback" && <div className="muted">EDD güvenli alternatif</div>}</td>
                    <td>v{plan.version_no}</td>
                    <td>
                      <span className={`status-badge status-badge-${plan.status}`}>
                        {PLAN_STATUS_LABELS[plan.status]}
                      </span>
                    </td>
                    <td>
                      {plan.solver_status ? (
                        <span className={`solver-badge solver-badge-${solverBadge.tone}`}>
                          {solverBadge.icon} {solverBadge.label}
                        </span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>{plan.objective_value ?? "—"}</td>
                    <td>
                      {plan.approved_at ? (
                        <div>
                          <div>{plan.approved_by_name ?? plan.approved_by ?? "Onaylandı"}</div>
                          <div className="muted">
                            {formatSiteDateTime(plan.approved_at, siteTimezone)}
                          </div>
                        </div>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>r{plan.row_version}</td>
                    <td className="pilot-actions-cell">
                      <button
                        type="button"
                        className="btn-secondary"
                        onClick={() => void handleLoadSchedule(plan.id)}
                        disabled={loadingSchedule && selectedPlanId === plan.id}
                      >
                        Gantt &amp; Detay
                      </button>
                      {showCompare && (
                        <button
                          type="button"
                          className="btn-secondary"
                          disabled={loadingComparison}
                          onClick={() => void handleCompareWithActive(plan.id)}
                        >
                          Aktif Planla Karşılaştır
                        </button>
                      )}
                      <a
                        className="btn-secondary btn-link"
                        href={getPlanCsvExportUrl(plan.id, baseUrl)}
                        download
                      >
                        CSV İndir
                      </a>
                      {showApprove && (
                        <button
                          type="button"
                          className="btn-primary"
                          disabled={isBusy}
                          onClick={() =>
                            void runAction(
                              plan.id,
                              `${plan.plan_name} (v${plan.version_no}) onaylandı.`,
                              async () => {
                                await approvePlan(plan.id, plan.row_version, csrfToken, baseUrl);
                              },
                            )
                          }
                        >
                          Onayla
                        </button>
                      )}
                      {showActivate && (
                        <button
                          type="button"
                          className="btn-warn"
                          disabled={isBusy}
                          onClick={() =>
                            void runAction(
                              plan.id,
                              `${plan.plan_name} (v${plan.version_no}) tesisin tek aktif planı yapıldı.`,
                              async () => {
                                await activatePlan(plan.id, plan.row_version, csrfToken, baseUrl);
                              },
                            )
                          }
                        >
                          Aktif Plan Yap
                        </button>
                      )}
                      {showRestore && (
                        <button
                          type="button"
                          className="btn-secondary"
                          disabled={isBusy}
                          onClick={() =>
                            void runAction(
                              plan.id,
                              `${plan.plan_name} (v${plan.version_no}) yeni taslak olarak geri yüklendi.`,
                              async () => {
                                await restorePlanAsDraft(plan.id, csrfToken, baseUrl);
                              },
                            )
                          }
                        >
                          Taslak Olarak Geri Yükle
                        </button>
                      )}
                      {showArchive && (
                        <button
                          type="button"
                          className="btn-secondary"
                          disabled={isBusy}
                          onClick={() =>
                            void runAction(
                              plan.id,
                              `${plan.plan_name} (v${plan.version_no}) arşivlendi.`,
                              async () => {
                                await archivePlan(plan.id, plan.row_version, csrfToken, baseUrl);
                              },
                            )
                          }
                        >
                          Arşivle
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {loadingComparison && <p className="muted">Plan karşılaştırması yükleniyor...</p>}
      {!loadingComparison && comparisonView && (
        <PilotPlanComparePanel
          comparison={comparisonView}
          siteTimezone={siteTimezone}
          onClose={() => setComparisonView(null)}
        />
      )}

      {selectedPlanId && (
        <div className="pilot-assignments-box">
          {loadingSchedule && <p>Gantt çizelgesi ve atamalar yükleniyor...</p>}
          {!loadingSchedule && scheduleView && scheduleView.plan.id === selectedPlanId && (
            <PilotGanttChart schedule={scheduleView} siteTimezone={siteTimezone} />
          )}
        </div>
      )}
    </section>
  );
}
