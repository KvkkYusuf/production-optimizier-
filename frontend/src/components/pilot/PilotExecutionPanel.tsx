import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  fetchOperatorWorklist,
  fetchPlanKpiReport,
  recordAssignmentActual,
  startAssignment,
  type MeasuredKpiDto,
  type OperatorWorklistDto,
  type PlanDto,
  type PlanVsActualReportDto,
  type WorklistItemDto,
} from "../../api/pilotClient";

export interface PilotExecutionPanelProps {
  siteId: string;
  siteTimezone: string;
  plans: PlanDto[];
  permissions: string[];
  csrfToken: string;
  baseUrl?: string;
}

function formatSiteTimestamp(isoString: string | null, timeZone: string): string {
  if (!isoString) {
    return "-";
  }
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) {
    return isoString;
  }
  return dt.toLocaleString("tr-TR", {
    timeZone,
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatKpiMetric(kpi: MeasuredKpiDto, isPercentRatio = true): string {
  if (kpi.value === null) {
    return "Ölçüm yok";
  }
  if (isPercentRatio && kpi.unit === "ratio") {
    return `%${(kpi.value * 100).toFixed(1)}`;
  }
  return `${kpi.value.toFixed(2)} ${kpi.unit}`;
}

export function PilotExecutionPanel({
  siteId,
  siteTimezone,
  plans,
  permissions,
  csrfToken,
  baseUrl = "",
}: PilotExecutionPanelProps) {
  const canWriteActuals = permissions.includes("actuals:write");
  const activeOrFirstPlan = useMemo(
    () => plans.find((p) => p.status === "active") ?? plans[0] ?? null,
    [plans],
  );

  const [selectedPlanId, setSelectedPlanId] = useState<string>(activeOrFirstPlan?.id ?? "");
  const [worklist, setWorklist] = useState<OperatorWorklistDto | null>(null);
  const [report, setReport] = useState<PlanVsActualReportDto | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [submittingId, setSubmittingId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const [editingItem, setEditingItem] = useState<WorklistItemDto | null>(null);
  const [goodQty, setGoodQty] = useState<string>("");
  const [scrapQty, setScrapQty] = useState<string>("0");
  const [downtimeMin, setDowntimeMin] = useState<string>("0");
  const [downtimeReason, setDowntimeReason] = useState<string>("");
  const [energyKwh, setEnergyKwh] = useState<string>("");
  const [startedAtInput, setStartedAtInput] = useState<string>("");
  const [endedAtInput, setEndedAtInput] = useState<string>("");
  const [markCompleted, setMarkCompleted] = useState<boolean>(true);

  useEffect(() => {
    setSelectedPlanId((current) => {
      if (current && plans.some((p) => p.id === current)) {
        return current;
      }
      return activeOrFirstPlan?.id ?? "";
    });
  }, [activeOrFirstPlan, plans]);

  const loadExecutionData = useCallback(
    async (targetPlanId: string) => {
      setLoading(true);
      setErrorMsg(null);
      try {
        const worklistData = await fetchOperatorWorklist(siteId, baseUrl);
        setWorklist(worklistData);
        const kpiPlanId = targetPlanId || worklistData.active_plan_id || "";
        if (kpiPlanId) {
          const reportData = await fetchPlanKpiReport(kpiPlanId, 15, baseUrl);
          setReport(reportData);
        } else {
          setReport(null);
        }
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "Saha ve KPI verileri alınamadı.");
      } finally {
        setLoading(false);
      }
    },
    [baseUrl, siteId],
  );

  useEffect(() => {
    void loadExecutionData(selectedPlanId);
  }, [loadExecutionData, selectedPlanId]);

  function openRecordForm(item: WorklistItemDto) {
    setEditingItem(item);
    setGoodQty(item.assigned_quantity);
    setScrapQty("0");
    setDowntimeMin("0");
    setDowntimeReason("");
    setEnergyKwh("");
    setStartedAtInput((item.actual_started_at ?? item.starts_at).slice(0, 19));
    setEndedAtInput(item.ends_at.slice(0, 19));
    setMarkCompleted(true);
    setErrorMsg(null);
    setStatusMsg(null);
  }

  async function handleStart(item: WorklistItemDto) {
    setSubmittingId(item.assignment_id);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await startAssignment(item.assignment_id, csrfToken, undefined, baseUrl);
      setStatusMsg(`${item.order_no} (${item.operation_code}) başlatıldı.`);
      await loadExecutionData(selectedPlanId);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Operasyon başlatılamadı.");
    } finally {
      setSubmittingId(null);
    }
  }

  async function handleRecordSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editingItem) {
      return;
    }
    setSubmittingId(editingItem.assignment_id);
    setErrorMsg(null);
    setStatusMsg(null);

    const normalizeIso = (raw: string): string => {
      const trimmed = raw.trim();
      if (trimmed.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(trimmed)) {
        return trimmed;
      }
      return `${trimmed}Z`;
    };

    try {
      const trimmedEnergy = energyKwh.trim();
      await recordAssignmentActual(
        editingItem.assignment_id,
        {
          started_at: startedAtInput.trim() ? normalizeIso(startedAtInput) : null,
          ended_at: normalizeIso(endedAtInput),
          good_quantity: goodQty.trim() || "0",
          scrap_quantity: scrapQty.trim() || "0",
          downtime_minutes: Number.parseInt(downtimeMin.trim() || "0", 10) || 0,
          downtime_reason: downtimeReason.trim() || null,
          energy_kwh: trimmedEnergy.length > 0 ? trimmedEnergy : null,
          mark_completed: markCompleted,
        },
        csrfToken,
        baseUrl,
      );
      setStatusMsg(`${editingItem.order_no} (${editingItem.operation_code}) gerçekleşmesi kaydedildi.`);
      setEditingItem(null);
      await loadExecutionData(selectedPlanId);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Gerçekleşme kaydedilemedi.");
    } finally {
      setSubmittingId(null);
    }
  }

  const kpiCards: Array<{ key: string; label: string; kpi: MeasuredKpiDto }> = report
    ? [
        { key: "adherence", label: "Plan Uyumu", kpi: report.schedule_adherence },
        { key: "otd", label: "Zamanında Teslimat", kpi: report.on_time_delivery },
        { key: "util", label: "Makine Kullanımı", kpi: report.machine_utilization },
        { key: "scrap", label: "Fire Oranı", kpi: report.scrap_rate },
        { key: "energy", label: "Enerji / İyi Birim", kpi: report.energy_per_good_unit },
      ]
    : [];

  return (
    <section className="pilot-card" aria-label="Saha Gerçekleşme ve KPI Paneli">
      <div className="pilot-card-header">
        <div>
          <h3>Operatör İş Listesi ve Plan-Gerçekleşen KPI</h3>
          <p className="muted">
            Ölçülmeyen enerji veya üretim değerleri tahmin edilmez; eksik ölçümler &quot;Ölçüm yok&quot; olarak gösterilir.
          </p>
        </div>
        {plans.length > 0 && (
          <label className="pilot-field-inline">
            <span>KPI Planı:</span>
            <select
              aria-label="KPI Plan Seçimi"
              value={selectedPlanId}
              onChange={(e) => setSelectedPlanId(e.target.value)}
            >
              {plans.map((plan) => (
                <option key={plan.id} value={plan.id}>
                  {plan.plan_name} v{plan.version_no} ({plan.status})
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {errorMsg && (
        <div role="alert" className="import-error-alert">
          {errorMsg}
        </div>
      )}
      {statusMsg && (
        <div role="status" className="pilot-status-banner">
          {statusMsg}
        </div>
      )}

      {loading && <p className="muted">Saha verileri yükleniyor...</p>}

      {worklist && !worklist.active_plan_id && (
        <p className="muted">Bu tesis için aktif plan yok. Operatör iş listesi için önce onaylı bir planı aktifleştirin.</p>
      )}

      {worklist?.active_plan_id && (
        <div className="pilot-subsection">
          <h4>
            Aktif Plan İş Listesi — {worklist.active_plan_name} v{worklist.active_plan_version}
          </h4>
          {worklist.items.length === 0 ? (
            <p className="muted">Aktif planda atanmış operasyon bulunamadı.</p>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Sipariş / Ürün</th>
                  <th>Operasyon / Makine</th>
                  <th>Plan Penceresi</th>
                  <th>Durum</th>
                  <th>İyi / Fire</th>
                  <th>İşlem</th>
                </tr>
              </thead>
              <tbody>
                {worklist.items.map((item) => (
                  <tr key={item.assignment_id}>
                    <td>
                      <strong>{item.order_no}</strong> ({item.product_code})
                    </td>
                    <td>
                      {item.sequence_no}. {item.operation_code} / {item.machine_code}
                    </td>
                    <td>
                      {formatSiteTimestamp(item.starts_at, siteTimezone)} –{" "}
                      {formatSiteTimestamp(item.ends_at, siteTimezone)}
                    </td>
                    <td>{item.status}</td>
                    <td>
                      {item.good_quantity} / {item.scrap_quantity}
                    </td>
                    <td>
                      {canWriteActuals ? (
                        <div className="pilot-action-row">
                          {(item.status === "planned" || item.status === "released") && (
                            <button
                              type="button"
                              className="btn-secondary"
                              disabled={submittingId === item.assignment_id}
                              onClick={() => void handleStart(item)}
                            >
                              Başlat
                            </button>
                          )}
                          {item.status !== "completed" && item.status !== "cancelled" && (
                            <button
                              type="button"
                              className="btn-primary"
                              disabled={submittingId === item.assignment_id}
                              onClick={() => openRecordForm(item)}
                            >
                              Gerçekleşme Kaydet
                            </button>
                          )}
                        </div>
                      ) : (
                        <span className="muted">Salt okunur</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {editingItem && canWriteActuals && (
        <form className="pilot-subform" onSubmit={(e) => void handleRecordSubmit(e)}>
          <h4>
            Gerçekleşme Girişi: {editingItem.order_no} — {editingItem.operation_code} ({editingItem.machine_code})
          </h4>
          <div className="pilot-form-grid">
            <label>
              Başlangıç (UTC ISO)
              <input
                aria-label="Gerçek Başlangıç"
                value={startedAtInput}
                onChange={(e) => setStartedAtInput(e.target.value)}
                required
              />
            </label>
            <label>
              Bitiş (UTC ISO)
              <input
                aria-label="Gerçek Bitiş"
                value={endedAtInput}
                onChange={(e) => setEndedAtInput(e.target.value)}
                required
              />
            </label>
            <label>
              İyi Ürün Miktarı
              <input
                aria-label="İyi Ürün Miktarı"
                type="number"
                step="0.01"
                min="0"
                value={goodQty}
                onChange={(e) => setGoodQty(e.target.value)}
                required
              />
            </label>
            <label>
              Fire Miktarı
              <input
                aria-label="Fire Miktarı"
                type="number"
                step="0.01"
                min="0"
                value={scrapQty}
                onChange={(e) => setScrapQty(e.target.value)}
              />
            </label>
            <label>
              Duruş (dk)
              <input
                aria-label="Duruş (dk)"
                type="number"
                min="0"
                value={downtimeMin}
                onChange={(e) => setDowntimeMin(e.target.value)}
              />
            </label>
            <label>
              Duruş Nedeni
              <input
                aria-label="Duruş Nedeni"
                value={downtimeReason}
                onChange={(e) => setDowntimeReason(e.target.value)}
                placeholder="Örn: İplik kopması"
              />
            </label>
            <label>
              Enerji (kWh - yoksa boş bırakın)
              <input
                aria-label="Enerji (kWh)"
                type="number"
                step="0.01"
                min="0"
                value={energyKwh}
                onChange={(e) => setEnergyKwh(e.target.value)}
                placeholder="Sayaç ölçümü varsa"
              />
            </label>
            <label className="pilot-checkbox-label">
              <input
                type="checkbox"
                checked={markCompleted}
                onChange={(e) => setMarkCompleted(e.target.checked)}
              />
              Operasyonu tamamlandı olarak işaretle
            </label>
          </div>
          <div className="pilot-action-row">
            <button
              type="submit"
              className="btn-primary"
              disabled={submittingId === editingItem.assignment_id}
            >
              Kaydet
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setEditingItem(null)}
            >
              İptal
            </button>
          </div>
        </form>
      )}

      {report && (
        <div className="pilot-subsection">
          <h4>Plan-Gerçekleşen KPI Özeti — {report.plan_name}</h4>
          <div className="kpi-grid">
            {kpiCards.map(({ key, label, kpi }) => (
              <article key={key} className="kpi-card">
                <span className="kpi-label">{label}</span>
                <strong className="kpi-value">{formatKpiMetric(kpi)}</strong>
                <span className="muted">
                  {kpi.unavailable_reason
                    ? kpi.unavailable_reason
                    : `Pay/Payda: ${kpi.numerator ?? "-"} / ${kpi.denominator ?? "-"} (${kpi.basis})`}
                </span>
              </article>
            ))}
          </div>

          {report.data_quality.warnings.length > 0 && (
            <ul className="pilot-warning-list" aria-label="Veri Kalitesi Uyarıları">
              {report.data_quality.warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
