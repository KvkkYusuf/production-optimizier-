import { useState } from "react";
import {
  activatePlan,
  approvePlan,
  archivePlan,
  fetchPlanAssignments,
  type PlanAssignmentDto,
  type PlanDto,
} from "../../api/pilotClient";
import { formatSiteDateTime } from "../../utils/formatters";

export interface PilotPlanBoardProps {
  siteTimezone: string;
  plans: PlanDto[];
  permissions: string[];
  csrfToken: string;
  onPlansChanged: () => Promise<void>;
  baseUrl?: string;
}

const PLAN_STATUS_LABELS: Record<PlanDto["status"], string> = {
  draft: "Taslak",
  approved: "Onaylı",
  active: "Aktif",
  superseded: "Eski Sürüm",
  archived: "Arşiv",
};

export function PilotPlanBoard({
  siteTimezone,
  plans,
  permissions,
  csrfToken,
  onPlansChanged,
  baseUrl = "",
}: PilotPlanBoardProps) {
  const [busyPlanId, setBusyPlanId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(null);
  const [assignments, setAssignments] = useState<PlanAssignmentDto[] | null>(null);
  const [loadingAssignments, setLoadingAssignments] = useState<boolean>(false);

  const canApprove = permissions.includes("plans:approve");
  const canActivate = permissions.includes("plans:activate");
  const canCreate = permissions.includes("plans:create");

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

  const handleLoadAssignments = async (planId: string) => {
    setSelectedPlanId(planId);
    setLoadingAssignments(true);
    setErrorMsg(null);
    try {
      const rows = await fetchPlanAssignments(planId, baseUrl);
      setAssignments(rows);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Plan atamaları yüklenemedi.");
      setAssignments(null);
    } finally {
      setLoadingAssignments(false);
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

                return (
                  <tr key={plan.id}>
                    <td>{plan.plan_name}</td>
                    <td>v{plan.version_no}</td>
                    <td>
                      <span className={`status-badge status-badge-${plan.status}`}>
                        {PLAN_STATUS_LABELS[plan.status]}
                      </span>
                    </td>
                    <td>{plan.solver_status ?? "—"}</td>
                    <td>{plan.objective_value ?? "—"}</td>
                    <td>r{plan.row_version}</td>
                    <td className="pilot-actions-cell">
                      <button
                        type="button"
                        className="btn-secondary"
                        onClick={() => void handleLoadAssignments(plan.id)}
                        disabled={loadingAssignments && selectedPlanId === plan.id}
                      >
                        Atamaları Gör
                      </button>
                      {showApprove && (
                        <button
                          type="button"
                          className="btn-primary"
                          disabled={isBusy}
                          onClick={() =>
                            void runAction(plan.id, `${plan.plan_name} (v${plan.version_no}) onaylandı.`, async () => {
                              await approvePlan(plan.id, plan.row_version, csrfToken, baseUrl);
                            })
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
                      {showArchive && (
                        <button
                          type="button"
                          className="btn-secondary"
                          disabled={isBusy}
                          onClick={() =>
                            void runAction(plan.id, `${plan.plan_name} (v${plan.version_no}) arşivlendi.`, async () => {
                              await archivePlan(plan.id, plan.row_version, csrfToken, baseUrl);
                            })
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

      {selectedPlanId && (
        <div className="pilot-assignments-box">
          <h4>Plan Atamaları ({selectedPlanId})</h4>
          {loadingAssignments && <p>Atamalar yükleniyor...</p>}
          {!loadingAssignments && assignments && assignments.length === 0 && (
            <p className="muted">Bu plan için atama satırı bulunmuyor.</p>
          )}
          {!loadingAssignments && assignments && assignments.length > 0 && (
            <div className="table-scroll">
              <table className="pilot-table">
                <thead>
                  <tr>
                    <th>Makine ID</th>
                    <th>Sipariş Kalemi ID</th>
                    <th>Operasyon ID</th>
                    <th>Miktar</th>
                    <th>Başlangıç ({siteTimezone})</th>
                    <th>Bitiş ({siteTimezone})</th>
                    <th>Hazırlık (dk)</th>
                    <th>Durum</th>
                  </tr>
                </thead>
                <tbody>
                  {assignments.map((row) => (
                    <tr key={row.id}>
                      <td>{row.machine_id}</td>
                      <td>{row.order_line_id}</td>
                      <td>{row.product_operation_id}</td>
                      <td>{row.assigned_quantity}</td>
                      <td>{formatSiteDateTime(row.starts_at, siteTimezone)}</td>
                      <td>{formatSiteDateTime(row.ends_at, siteTimezone)}</td>
                      <td>{row.setup_minutes}</td>
                      <td>{row.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
