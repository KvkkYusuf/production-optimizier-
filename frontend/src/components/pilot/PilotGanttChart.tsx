import { useDeferredValue, useMemo, useState } from "react";
import type { EnrichedPlanAssignmentDto, PlanScheduleDto } from "../../api/pilotClient";
import {
  formatDurationMinutes,
  formatSiteDateTime,
  formatSiteDayLabel,
  solverStatusInfo,
} from "../../utils/formatters";

export interface PilotGanttChartProps {
  schedule: PlanScheduleDto;
  siteTimezone: string;
}

const MINUTES_PER_DAY = 1440;
const WINDOW_MINUTES = 14 * MINUTES_PER_DAY;
const MACHINE_PAGE = 20;
const TABLE_PAGE = 100;

function solverIcon(status: string | null): string {
  const normalized = (status ?? "UNKNOWN").toUpperCase();
  if (normalized === "OPTIMAL") {
    return "✓";
  }
  if (normalized === "INFEASIBLE") {
    return "✕";
  }
  return "⚠";
}

export function PilotGanttChart({ schedule, siteTimezone }: PilotGanttChartProps) {
  const [viewMode, setViewMode] = useState<"gantt" | "table">("gantt");
  const [machineFilter, setMachineFilter] = useState<string>("ALL");
  const [orderQuery, setOrderQuery] = useState<string>("");
  const [zoomPxPerHour, setZoomPxPerHour] = useState<number>(12);
  const [windowPage, setWindowPage] = useState(0);
  const [machinePage, setMachinePage] = useState(0);
  const [tablePage, setTablePage] = useState(0);
  const [selectedAssignmentId, setSelectedAssignmentId] = useState<string | null>(
    schedule.assignments[0]?.id ?? null,
  );

  const horizonStartMs = useMemo(
    () => new Date(schedule.plan.horizon_start).getTime(),
    [schedule.plan.horizon_start],
  );
  const horizonEndMs = useMemo(
    () => new Date(schedule.plan.horizon_end).getTime(),
    [schedule.plan.horizon_end],
  );

  const totalSpanMinutes = useMemo(() => {
    const baseSpan = Math.max(
      MINUTES_PER_DAY,
      Math.ceil((horizonEndMs - horizonStartMs) / 60_000),
    );
    let maxOffset = baseSpan;
    for (const a of schedule.assignments) {
      const endOffset = Math.ceil((new Date(a.ends_at).getTime() - horizonStartMs) / 60_000);
      if (endOffset > maxOffset) {
        maxOffset = endOffset;
      }
    }
    return maxOffset;
  }, [horizonStartMs, horizonEndMs, schedule.assignments]);

  const deferredQuery = useDeferredValue(orderQuery);
  const normalizedQuery = deferredQuery.trim().toUpperCase();

  const filteredAssignments = useMemo(() => {
    return schedule.assignments.filter((a) => {
      if (machineFilter !== "ALL" && a.machine_id !== machineFilter) {
        return false;
      }
      if (normalizedQuery.length > 0) {
        const hit =
          a.order_no.toUpperCase().includes(normalizedQuery) ||
          a.product_code.toUpperCase().includes(normalizedQuery) ||
          a.customer_name.toUpperCase().includes(normalizedQuery);
        if (!hit) {
          return false;
        }
      }
      return true;
    });
  }, [schedule.assignments, machineFilter, normalizedQuery]);

  const visibleMachines = useMemo(() => {
    if (machineFilter === "ALL") {
      return schedule.machines;
    }
    return schedule.machines.filter((m) => m.machine_id === machineFilter);
  }, [schedule.machines, machineFilter]);

  const lastWindow = Math.max(0, Math.ceil(totalSpanMinutes / WINDOW_MINUTES) - 1);
  const windowIndex = Math.min(lastWindow, windowPage);
  const windowStart = windowIndex * WINDOW_MINUTES;
  const windowEnd = Math.min(totalSpanMinutes, windowStart + WINDOW_MINUTES);
  const machineIndex = Math.min(machinePage, Math.max(0, Math.ceil(visibleMachines.length / MACHINE_PAGE) - 1));
  const renderedMachines = visibleMachines.slice(machineIndex * MACHINE_PAGE, (machineIndex + 1) * MACHINE_PAGE);
  const tableIndex = Math.min(tablePage, Math.max(0, Math.ceil(filteredAssignments.length / TABLE_PAGE) - 1));
  const renderedRows = filteredAssignments.slice(tableIndex * TABLE_PAGE, (tableIndex + 1) * TABLE_PAGE);

  const assignmentsByMachine = useMemo(() => {
    const map = new Map<string, EnrichedPlanAssignmentDto[]>();
    const startMs = horizonStartMs + windowStart * 60_000;
    const endMs = horizonStartMs + windowEnd * 60_000;
    for (const a of filteredAssignments) {
      if (new Date(a.ends_at).getTime() <= startMs || new Date(a.starts_at).getTime() >= endMs) continue;
      const list = map.get(a.machine_id) ?? [];
      list.push(a);
      map.set(a.machine_id, list);
    }
    return map;
  }, [filteredAssignments, horizonStartMs, windowStart, windowEnd]);

  const selectedAssignment = useMemo(
    () =>
      filteredAssignments.find((a) => a.id === selectedAssignmentId) ??
      schedule.assignments.find((a) => a.id === selectedAssignmentId) ??
      null,
    [filteredAssignments, schedule.assignments, selectedAssignmentId],
  );

  const dayTicks = useMemo(() => {
    const ticks: Array<{ minute: number; label: string }> = [];
    for (let m = windowStart; m < windowEnd; m += MINUTES_PER_DAY) {
      const tickIso = new Date(horizonStartMs + m * 60_000).toISOString();
      ticks.push({ minute: m - windowStart, label: formatSiteDayLabel(tickIso, siteTimezone) });
    }
    return ticks;
  }, [horizonStartMs, windowStart, windowEnd, siteTimezone]);

  const trackWidthPx = Math.max(480, Math.round(((windowEnd-windowStart) / 60) * zoomPxPerHour));
  const solverInfo = solverStatusInfo(schedule.plan.solver_status ?? "UNKNOWN");
  const mlSummary = schedule.ml_prediction_summary ?? null;

  return (
    <section className="pilot-gantt-box" aria-label="Pilot Plan Gantt ve Detay Görünümü">
      <div className="pilot-gantt-header">
        <div>
          <h4>
            {schedule.plan.plan_name} (v{schedule.plan.version_no})
          </h4>
          <p className="muted">
            Ufuk: {formatSiteDateTime(schedule.plan.horizon_start, siteTimezone)} –{" "}
            {formatSiteDateTime(schedule.plan.horizon_end, siteTimezone)} ({siteTimezone})
          </p>
        </div>

        <div className={`solver-badge solver-badge-${solverInfo.tone}`} title={solverInfo.description}>
          <span>{solverIcon(schedule.plan.solver_status)}</span>
          <strong>{solverInfo.label}</strong>
          <span>— {solverInfo.description}</span>
        </div>
      </div>

      <div className="pilot-kpi-strip">
        <div className="pilot-kpi-pill">
          <span>Atama / Sipariş</span>
          <strong>
            {schedule.kpis.assignment_count} / {schedule.kpis.order_count}
          </strong>
        </div>
        <div className="pilot-kpi-pill">
          <span>Geciken Sipariş</span>
          <strong>
            {schedule.kpis.late_orders_count > 0 ? "⚠ " : "✓ "}
            {schedule.kpis.late_orders_count}
          </strong>
        </div>
        <div className="pilot-kpi-pill">
          <span>Toplam Gecikme</span>
          <strong>{formatDurationMinutes(schedule.kpis.total_tardiness_minutes)}</strong>
        </div>
        <div className="pilot-kpi-pill">
          <span>Toplam Hazırlık</span>
          <strong>{formatDurationMinutes(schedule.kpis.total_setup_minutes)}</strong>
        </div>
        <div className="pilot-kpi-pill">
          <span>Makespan</span>
          <strong>{formatDurationMinutes(schedule.kpis.makespan_minutes)}</strong>
        </div>
      </div>

      {mlSummary && (
        <div
          className="pilot-transparency-box"
          aria-label="Tahmin Doğruluğu ve Belirsizlik Özeti"
        >
          <strong>Tahmin Doğruluğu ve Belirsizlik:</strong>{" "}
          {mlSummary.effective_mode === "ml_duration_model" ? (
            <>
              <span className="solver-badge solver-badge-ok">
                ML Süre Modeli ({mlSummary.model_version_tag ?? "ridge"})
              </span>{" "}
              <span>
                Holdout MAE:{" "}
                <strong>
                  {mlSummary.ml_mae_minutes != null
                    ? `${mlSummary.ml_mae_minutes.toFixed(2)} dk`
                    : "—"}
                </strong>{" "}
                (Baz MAE:{" "}
                {mlSummary.baseline_mae_minutes != null
                  ? `${mlSummary.baseline_mae_minutes.toFixed(2)} dk`
                  : "—"}
                {mlSummary.mae_improvement_ratio != null
                  ? `, %${(mlSummary.mae_improvement_ratio * 100).toFixed(1)} iyileşme`
                  : ""}
                )
              </span>{" "}
              •{" "}
              <span>
                RMSE:{" "}
                <strong>
                  {mlSummary.ml_rmse_minutes != null
                    ? `${mlSummary.ml_rmse_minutes.toFixed(2)} dk`
                    : "—"}
                </strong>
              </span>{" "}
              •{" "}
              <span>
                Konformal Bant:{" "}
                <strong>
                  ±
                  {mlSummary.uncertainty_half_width_minutes != null
                    ? `${mlSummary.uncertainty_half_width_minutes.toFixed(2)} dk`
                    : "—"}{" "}
                  / operasyon
                </strong>
              </span>{" "}
              {mlSummary.drift_status && (
                <span>
                  • Drift: <strong>{mlSummary.drift_status}</strong>
                </span>
              )}
            </>
          ) : (
            <>
              <span className="solver-badge solver-badge-neutral">Standart Makine Hızları</span>
              {mlSummary.fallback_reason && (
                <span className="muted"> — {mlSummary.fallback_reason}</span>
              )}
            </>
          )}
        </div>
      )}

      <div className="pilot-gantt-controls">
        <div className="pilot-gantt-filter-group">
          <label htmlFor="pilot-gantt-machine-filter">Makine:</label>
          <select
            id="pilot-gantt-machine-filter"
            value={machineFilter}
            onChange={(e) => { setMachineFilter(e.target.value); setMachinePage(0); setTablePage(0); }}
          >
            <option value="ALL">Tümü ({schedule.machines.length})</option>
            {schedule.machines.map((m) => (
              <option key={m.machine_id} value={m.machine_id}>
                {m.machine_code} — {m.machine_name}
              </option>
            ))}
          </select>
        </div>

        <div className="pilot-gantt-filter-group">
          <label htmlFor="pilot-gantt-search">Sipariş / Ürün Ara:</label>
          <input
            id="pilot-gantt-search"
            type="text"
            placeholder="SIP-..., HALI-..."
            value={orderQuery}
            onChange={(e) => { setOrderQuery(e.target.value); setTablePage(0); }}
          />
        </div>

        {viewMode === "gantt" && (
          <div className="pilot-gantt-filter-group">
            <label htmlFor="pilot-gantt-zoom">Ölçek:</label>
            <select
              id="pilot-gantt-zoom"
              value={zoomPxPerHour}
              onChange={(e) => setZoomPxPerHour(Number(e.target.value))}
            >
              <option value={8}>Sıkı (8 px/sa)</option>
              <option value={12}>Normal (12 px/sa)</option>
              <option value={20}>Geniş (20 px/sa)</option>
            </select>
          </div>
        )}

        <div className="pilot-view-toggle" role="group" aria-label="Görünüm Seçimi">
          <button
            type="button"
            className={viewMode === "gantt" ? "btn-primary" : "btn-secondary"}
            onClick={() => setViewMode("gantt")}
          >
            Gantt Görünümü
          </button>
          <button
            type="button"
            className={viewMode === "table" ? "btn-primary" : "btn-secondary"}
            onClick={() => setViewMode("table")}
          >
            Tablo Görünümü
          </button>
        </div>
      </div>

      {viewMode === "gantt" ? (
        <div className="pilot-inline-form" aria-label="Gantt zaman ve makine penceresi">
          <button type="button" className="btn-secondary" disabled={windowIndex === 0}
            onClick={() => setWindowPage(windowIndex - 1)}>Önceki 14 gün</button>
          <span>{formatSiteDateTime(new Date(horizonStartMs + windowStart * 60_000).toISOString(), siteTimezone)} – {formatSiteDateTime(new Date(horizonStartMs + windowEnd * 60_000).toISOString(), siteTimezone)}</span>
          <button type="button" className="btn-secondary" disabled={windowIndex >= lastWindow}
            onClick={() => setWindowPage(windowIndex + 1)}>Sonraki 14 gün</button>
          <button type="button" className="btn-secondary" disabled={machineIndex === 0}
            onClick={() => setMachinePage(machineIndex - 1)}>Önceki makineler</button>
          <span>Makine {machineIndex * MACHINE_PAGE + 1}–{Math.min((machineIndex + 1) * MACHINE_PAGE, visibleMachines.length)}</span>
          <button type="button" className="btn-secondary" disabled={(machineIndex + 1) * MACHINE_PAGE >= visibleMachines.length}
            onClick={() => setMachinePage(machineIndex + 1)}>Sonraki makineler</button>
        </div>
      ) : (
        <div className="pilot-inline-form" aria-label="Atama tablo sayfaları">
          <button type="button" className="btn-secondary" disabled={tableIndex === 0}
            onClick={() => setTablePage(tableIndex - 1)}>Önceki atamalar</button>
          <span>{tableIndex * TABLE_PAGE + 1}–{Math.min((tableIndex + 1) * TABLE_PAGE, filteredAssignments.length)} / {filteredAssignments.length}</span>
          <button type="button" className="btn-secondary" disabled={(tableIndex + 1) * TABLE_PAGE >= filteredAssignments.length}
            onClick={() => setTablePage(tableIndex + 1)}>Sonraki atamalar</button>
        </div>
      )}
      {schedule.assignments.length === 0 ? (
        <p className="muted">Bu plan için görüntülenecek operasyon ataması bulunmuyor.</p>
      ) : viewMode === "gantt" ? (
        <div className="pilot-gantt-scroll">
          <div className="pilot-gantt-grid">
            <div className="pilot-gantt-axis-row">
              <div className="pilot-gantt-label-col">Makine</div>
              <div className="pilot-gantt-track-header" style={{ width: `${trackWidthPx}px` }}>
                {dayTicks.map((tick) => (
                  <div
                    key={tick.minute}
                    className="pilot-gantt-day-tick"
                    style={{ left: `${(tick.minute / 60) * zoomPxPerHour}px` }}
                  >
                    {tick.label}
                  </div>
                ))}
              </div>
            </div>

            {renderedMachines.map((machine) => {
              const rowOps = assignmentsByMachine.get(machine.machine_id) ?? [];
              return (
                <div key={machine.machine_id} className="pilot-gantt-row">
                  <div className="pilot-gantt-label-col">
                    <strong>{machine.machine_code}</strong>
                    <div className="muted">{machine.machine_name}</div>
                    <div className="muted">
                      {machine.assignment_count} iş • {machine.total_processing_minutes} dk
                    </div>
                  </div>
                  <div className="pilot-gantt-track" style={{ width: `${trackWidthPx}px` }}>
                    {rowOps.map((op) => {
                      const startMin =
                        (new Date(op.starts_at).getTime() - horizonStartMs) / 60_000;
                      const endMin = (new Date(op.ends_at).getTime() - horizonStartMs) / 60_000;
                      const leftPx = Math.max(0, ((startMin - windowStart) / 60) * zoomPxPerHour);
                      const widthPx = Math.max(6, ((Math.min(endMin, windowEnd) - Math.max(startMin, windowStart)) / 60) * zoomPxPerHour);
                      const isSelected = selectedAssignment?.id === op.id;
                      const toneClass = op.is_late ? "gantt-bar-late" : "gantt-bar-ontime";

                      return (
                        <button
                          key={op.id}
                          type="button"
                          className={`pilot-gantt-bar ${toneClass} ${isSelected ? "is-selected" : ""}`}
                          style={{ left: `${leftPx}px`, width: `${widthPx}px` }}
                          onClick={() => setSelectedAssignmentId(op.id)}
                          title={`${op.order_no} #${op.sequence_no} ${op.operation_name} (${op.duration_minutes} dk)`}
                        >
                          <span className="pilot-gantt-bar-icon">{op.is_late ? "⚠" : "✓"}</span>
                          <span className="pilot-gantt-bar-text">
                            {op.order_no} • #{op.sequence_no} {op.operation_name}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ) : (
        <div className="table-scroll">
          <table className="pilot-table">
            <thead>
              <tr>
                <th>Sipariş</th>
                <th>Müşteri</th>
                <th>Ürün</th>
                <th>Op. Sıra</th>
                <th>Makine</th>
                <th>Miktar</th>
                <th>Başlangıç ({siteTimezone})</th>
                <th>Bitiş ({siteTimezone})</th>
                <th>Süre / Hazırlık</th>
                <th>Termin Durumu</th>
              </tr>
            </thead>
            <tbody>
              {renderedRows.map((op) => (
                <tr
                  key={op.id}
                  className={selectedAssignment?.id === op.id ? "pilot-row-selected" : undefined}
                  onClick={() => setSelectedAssignmentId(op.id)}
                >
                  <td>{op.order_no}</td>
                  <td>{op.customer_name}</td>
                  <td>
                    {op.product_code} ({op.product_name})
                  </td>
                  <td>
                    #{op.sequence_no} {op.operation_name}
                  </td>
                  <td>{op.machine_code}</td>
                  <td>{op.assigned_quantity}</td>
                  <td>{formatSiteDateTime(op.starts_at, siteTimezone)}</td>
                  <td>{formatSiteDateTime(op.ends_at, siteTimezone)}</td>
                  <td>
                    {op.duration_minutes} dk / {op.setup_minutes} dk
                    {op.uncertainty_half_width_minutes != null && (
                      <div className="muted">
                        ML ±{op.uncertainty_half_width_minutes.toFixed(1)} dk
                      </div>
                    )}
                  </td>
                  <td>
                    {op.is_late ? `⚠ Gecikmeli (${op.tardiness_minutes} dk)` : "✓ Zamanında"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selectedAssignment && (
        <aside className="pilot-detail-panel" aria-label="Operasyon Detay Paneli">
          <h5>
            Operasyon Detayı: {selectedAssignment.order_no} — #{selectedAssignment.sequence_no}{" "}
            {selectedAssignment.operation_name}
          </h5>
          <div className="pilot-detail-grid">
            <div>
              <strong>Müşteri / Ürün:</strong> {selectedAssignment.customer_name} /{" "}
              {selectedAssignment.product_code} ({selectedAssignment.product_name})
            </div>
            <div>
              <strong>Makine:</strong> {selectedAssignment.machine_code} (
              {selectedAssignment.machine_name})
            </div>
            <div>
              <strong>Miktar:</strong> {selectedAssignment.assigned_quantity} (Öncelik{" "}
              {selectedAssignment.order_priority})
            </div>
            <div>
              <strong>Başlangıç – Bitiş:</strong>{" "}
              {formatSiteDateTime(selectedAssignment.starts_at, siteTimezone)} –{" "}
              {formatSiteDateTime(selectedAssignment.ends_at, siteTimezone)}
            </div>
            <div>
              <strong>Toplam Süre / Hazırlık:</strong> {selectedAssignment.duration_minutes} dk /{" "}
              {selectedAssignment.setup_minutes} dk
            </div>
            <div>
              <strong>Teslim Tarihi &amp; Durum:</strong>{" "}
              {formatSiteDateTime(selectedAssignment.requested_due_at, siteTimezone)} —{" "}
              {selectedAssignment.is_late
                ? `⚠ Gecikmeli (${selectedAssignment.tardiness_minutes} dk)`
                : "✓ Zamanında"}
            </div>
            {selectedAssignment.uncertainty_half_width_minutes != null &&
              selectedAssignment.predicted_duration_minutes != null && (
                <div>
                  <strong>ML Süre Tahmini &amp; Belirsizlik:</strong>{" "}
                  {selectedAssignment.predicted_duration_minutes} dk [
                  {Math.max(
                    1,
                    Math.round(
                      selectedAssignment.predicted_duration_minutes -
                        selectedAssignment.uncertainty_half_width_minutes,
                    ),
                  )}
                  ,{" "}
                  {Math.round(
                    selectedAssignment.predicted_duration_minutes +
                      selectedAssignment.uncertainty_half_width_minutes,
                  )}
                  ] dk
                  {selectedAssignment.standard_duration_minutes != null
                    ? ` (Standart: ${selectedAssignment.standard_duration_minutes} dk)`
                    : ""}
                </div>
              )}
          </div>
        </aside>
      )}

      <div className="pilot-transparency-grid">
        <div className="pilot-transparency-box">
          <h5>Dikkate Alınan Kısıtlar</h5>
          <ul>
            {schedule.constraints_applied.map((item, idx) => (
              <li key={idx}>✓ {item}</li>
            ))}
          </ul>
        </div>
        <div className="pilot-transparency-box">
          <h5>Varsayımlar ve Uyarılar</h5>
          <ul>
            {schedule.assumptions_and_warnings.map((item, idx) => (
              <li key={idx}>ℹ {item}</li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
