import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  fetchOperatorWorklist,
  fetchPlanKpiReport,
  pauseAssignment,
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

function formatSignedMinutes(minutes: number | null): string {
  if (minutes === null) {
    return "-";
  }
  return minutes > 0 ? `+${minutes} dk` : `${minutes} dk`;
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
  const [toleranceMinutes, setToleranceMinutes] = useState<number>(15);
  const [machineFilter, setMachineFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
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

  const [pausingItem, setPausingItem] = useState<WorklistItemDto | null>(null);
  const [pauseDowntimeMin, setPauseDowntimeMin] = useState<string>("0");
  const [pauseDowntimeReason, setPauseDowntimeReason] = useState<string>("");
  const [pauseGoodQty, setPauseGoodQty] = useState<string>("0");
  const [pauseScrapQty, setPauseScrapQty] = useState<string>("0");
  const [pauseEnergyKwh, setPauseEnergyKwh] = useState<string>("");

  useEffect(() => {
    setSelectedPlanId((current) => {
      if (current && plans.some((p) => p.id === current)) {
        return current;
      }
      return activeOrFirstPlan?.id ?? "";
    });
  }, [activeOrFirstPlan, plans]);

  const loadExecutionData = useCallback(
    async (targetPlanId: string, tolerance: number) => {
      setLoading(true);
      setErrorMsg(null);
      try {
        const worklistData = await fetchOperatorWorklist(siteId, baseUrl);
        setWorklist(worklistData);
        const kpiPlanId = targetPlanId || worklistData.active_plan_id || "";
        if (kpiPlanId) {
          const reportData = await fetchPlanKpiReport(kpiPlanId, tolerance, baseUrl);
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
    void loadExecutionData(selectedPlanId, toleranceMinutes);
  }, [loadExecutionData, selectedPlanId, toleranceMinutes]);

  const machineOptions = useMemo(() => {
    if (!worklist) {
      return [];
    }
    const seen = new Map<string, string>();
    for (const item of worklist.items) {
      if (!seen.has(item.machine_code)) {
        seen.set(item.machine_code, item.machine_name);
      }
    }
    return Array.from(seen.entries()).map(([code, name]) => ({ code, name }));
  }, [worklist]);

  const statusOptions = useMemo(() => {
    if (!worklist) {
      return [];
    }
    return Array.from(new Set(worklist.items.map((item) => item.status)));
  }, [worklist]);

  const filteredWorklistItems = useMemo(() => {
    if (!worklist) {
      return [];
    }
    return worklist.items.filter((item) => {
      if (machineFilter !== "all" && item.machine_code !== machineFilter) {
        return false;
      }
      if (statusFilter !== "all" && item.status !== statusFilter) {
        return false;
      }
      return true;
    });
  }, [machineFilter, statusFilter, worklist]);

  function openRecordForm(item: WorklistItemDto) {
    setPausingItem(null);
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

  function openPauseForm(item: WorklistItemDto) {
    setEditingItem(null);
    setPausingItem(item);
    setPauseDowntimeMin("0");
    setPauseDowntimeReason("");
    setPauseGoodQty("0");
    setPauseScrapQty("0");
    setPauseEnergyKwh("");
    setErrorMsg(null);
    setStatusMsg(null);
  }

  async function handleStart(item: WorklistItemDto) {
    setSubmittingId(item.assignment_id);
    setErrorMsg(null);
    setStatusMsg(null);
    const isResume = item.status === "released" && item.actual_started_at !== null;
    try {
      await startAssignment(item.assignment_id, csrfToken, undefined, baseUrl);
      setStatusMsg(
        isResume
          ? `${item.order_no} (${item.operation_code}) devam ettirildi.`
          : `${item.order_no} (${item.operation_code}) başlatıldı.`,
      );
      await loadExecutionData(selectedPlanId, toleranceMinutes);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Operasyon başlatılamadı.");
    } finally {
      setSubmittingId(null);
    }
  }

  async function handlePauseSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!pausingItem) {
      return;
    }
    setSubmittingId(pausingItem.assignment_id);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const trimmedEnergy = pauseEnergyKwh.trim();
      await pauseAssignment(
        pausingItem.assignment_id,
        {
          good_quantity: pauseGoodQty.trim() || "0",
          scrap_quantity: pauseScrapQty.trim() || "0",
          downtime_minutes: Number.parseInt(pauseDowntimeMin.trim() || "0", 10) || 0,
          downtime_reason: pauseDowntimeReason.trim() || null,
          energy_kwh: trimmedEnergy.length > 0 ? trimmedEnergy : null,
        },
        csrfToken,
        baseUrl,
      );
      setStatusMsg(`${pausingItem.order_no} (${pausingItem.operation_code}) durduruldu.`);
      setPausingItem(null);
      await loadExecutionData(selectedPlanId, toleranceMinutes);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Operasyon durdurulamadı.");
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
      await loadExecutionData(selectedPlanId, toleranceMinutes);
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
          <div className="pilot-inline-controls">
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
            <label className="pilot-field-inline">
              <span>Plan Uyumu Toleransı (dk):</span>
              <input
                aria-label="Plan Uyumu Toleransı (dk)"
                type="number"
                min={0}
                max={240}
                value={toleranceMinutes}
                onChange={(e) => {
                  const parsed = Number.parseInt(e.target.value, 10);
                  if (Number.isNaN(parsed)) {
                    setToleranceMinutes(15);
                  } else {
                    setToleranceMinutes(Math.max(0, Math.min(240, parsed)));
                  }
                }}
              />
            </label>
          </div>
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
          {worklist.items.length > 0 && (
            <div className="pilot-inline-controls" aria-label="İş Listesi Filtreleri">
              <label>
                <span>Makine Filtresi</span>
                <select
                  aria-label="Makine Filtresi"
                  value={machineFilter}
                  onChange={(e) => setMachineFilter(e.target.value)}
                >
                  <option value="all">Tüm Makineler</option>
                  {machineOptions.map((m) => (
                    <option key={m.code} value={m.code}>
                      {m.code} — {m.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <span>Durum Filtresi</span>
                <select
                  aria-label="Durum Filtresi"
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                >
                  <option value="all">Tüm Durumlar</option>
                  {statusOptions.map((st) => (
                    <option key={st} value={st}>
                      {st}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}
          {worklist.items.length === 0 ? (
            <p className="muted">Aktif planda atanmış operasyon bulunamadı.</p>
          ) : filteredWorklistItems.length === 0 ? (
            <p className="muted">Seçilen filtrelere uygun operasyon bulunamadı.</p>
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
                {filteredWorklistItems.map((item) => {
                  const isResume = item.status === "released" && item.actual_started_at !== null;
                  return (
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
                                {isResume ? "Devam Et" : "Başlat"}
                              </button>
                            )}
                            {item.status === "started" && (
                              <button
                                type="button"
                                className="btn-secondary"
                                disabled={submittingId === item.assignment_id}
                                onClick={() => openPauseForm(item)}
                              >
                                Durdur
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
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      )}

      {pausingItem && canWriteActuals && (
        <form className="pilot-subform" onSubmit={(e) => void handlePauseSubmit(e)}>
          <h4>
            Operasyonu Durdur: {pausingItem.order_no} — {pausingItem.operation_code} (
            {pausingItem.machine_code})
          </h4>
          <div className="pilot-form-grid">
            <label>
              Duruş (dk)
              <input
                aria-label="Durdurma Duruş (dk)"
                type="number"
                min="0"
                value={pauseDowntimeMin}
                onChange={(e) => setPauseDowntimeMin(e.target.value)}
              />
            </label>
            <label>
              Duruş Nedeni
              <input
                aria-label="Durdurma Duruş Nedeni"
                value={pauseDowntimeReason}
                onChange={(e) => setPauseDowntimeReason(e.target.value)}
                placeholder="Örn: İplik kopması"
              />
            </label>
            <label>
              Kısmi İyi Ürün
              <input
                aria-label="Kısmi İyi Ürün"
                type="number"
                step="0.01"
                min="0"
                value={pauseGoodQty}
                onChange={(e) => setPauseGoodQty(e.target.value)}
              />
            </label>
            <label>
              Kısmi Fire
              <input
                aria-label="Kısmi Fire"
                type="number"
                step="0.01"
                min="0"
                value={pauseScrapQty}
                onChange={(e) => setPauseScrapQty(e.target.value)}
              />
            </label>
            <label>
              Enerji (kWh - yoksa boş bırakın)
              <input
                aria-label="Durdurma Enerji (kWh)"
                type="number"
                step="0.01"
                min="0"
                value={pauseEnergyKwh}
                onChange={(e) => setPauseEnergyKwh(e.target.value)}
                placeholder="Sayaç ölçümü varsa"
              />
            </label>
          </div>
          <div className="pilot-action-row">
            <button
              type="submit"
              className="btn-primary"
              disabled={submittingId === pausingItem.assignment_id}
            >
              Durdurmayı Kaydet
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setPausingItem(null)}
            >
              İptal
            </button>
          </div>
        </form>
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
          <p className="muted">
            Rapor Zaman Aralığı: {formatSiteTimestamp(report.period_start_utc, siteTimezone)} –{" "}
            {formatSiteTimestamp(report.period_end_utc, siteTimezone)} ({siteTimezone})
          </p>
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
            <article className="kpi-card">
              <span className="kpi-label">Makespan (Plan / Gerçekleşen)</span>
              <strong className="kpi-value">
                {report.planned_makespan_minutes !== null
                  ? `${report.planned_makespan_minutes} dk`
                  : "Ölçüm yok"}{" "}
                /{" "}
                {report.actual_makespan_minutes !== null
                  ? `${report.actual_makespan_minutes} dk`
                  : "Ölçüm yok"}
              </strong>
              <span className="muted">
                İlk başlangıçtan son tamamlanan operasyona toplam süre
              </span>
            </article>
          </div>

          <div className="pilot-transparency-box" aria-label="Veri Kalite Kontrol Raporu">
            <h5>Veri Kalite Kontrol Raporu</h5>
            <p className="muted">
              Planlı Operasyon: {report.data_quality.planned_operations_count} | Gerçekleşme
              Kaydı: {report.data_quality.operations_with_actuals_count} | Tamamlanan:{" "}
              {report.data_quality.completed_operations_count} | Eksik Kayıt:{" "}
              {report.data_quality.missing_actuals_count} | Enerji Ölçülen:{" "}
              {report.data_quality.energy_measured_count} | Toplam Duruş:{" "}
              {report.data_quality.total_downtime_minutes} dk
            </p>
            {report.data_quality.warnings.length > 0 && (
              <ul className="pilot-warning-list" aria-label="Veri Kalitesi Uyarıları">
                {report.data_quality.warnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            )}
          </div>

          <div className="pilot-section-divider">
            <h5>Plan-Gerçekleşen Operasyon Fark Raporu</h5>
            {report.operations.length === 0 ? (
              <p className="muted">Seçilen planda operasyon karşılaştırma satırı yok.</p>
            ) : (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Sipariş / Ürün</th>
                    <th>Operasyon / Makine</th>
                    <th>Plan Penceresi</th>
                    <th>Gerçek Pencere</th>
                    <th>Sapma (Başl. / Bitiş)</th>
                    <th>Süre (Plan / Gerçek)</th>
                    <th>Miktar (Plan / İyi / Fire)</th>
                    <th>Duruş</th>
                    <th>Enerji</th>
                    <th>Plan Uyumu</th>
                  </tr>
                </thead>
                <tbody>
                  {report.operations.map((op) => (
                    <tr key={op.assignment_id}>
                      <td>
                        <strong>{op.order_no}</strong> ({op.product_code})
                      </td>
                      <td>
                        {op.sequence_no}. {op.operation_code} / {op.machine_code}
                      </td>
                      <td>
                        {formatSiteTimestamp(op.planned_start_utc, siteTimezone)} –{" "}
                        {formatSiteTimestamp(op.planned_end_utc, siteTimezone)}
                      </td>
                      <td>
                        {op.actual_start_utc
                          ? `${formatSiteTimestamp(op.actual_start_utc, siteTimezone)} – ${formatSiteTimestamp(op.actual_end_utc, siteTimezone)}`
                          : "Ölçüm yok"}
                      </td>
                      <td>
                        {formatSignedMinutes(op.start_delay_minutes)} /{" "}
                        {formatSignedMinutes(op.end_delay_minutes)}
                      </td>
                      <td>
                        {op.planned_duration_minutes} dk /{" "}
                        {op.actual_duration_minutes !== null
                          ? `${op.actual_duration_minutes} dk`
                          : "-"}
                      </td>
                      <td>
                        {op.planned_quantity} / {op.good_quantity} / {op.scrap_quantity}
                      </td>
                      <td>{op.downtime_minutes} dk</td>
                      <td>
                        {op.energy_kwh !== null ? `${op.energy_kwh.toFixed(2)} kWh` : "Ölçüm yok"}
                      </td>
                      <td>
                        {op.adherent === null ? "Ölçüm yok" : op.adherent ? "Uyumlu" : "Sapma"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
