import { useMemo, useState } from "react";
import type {
  DowntimeDto,
  MachineInfoDto,
  MachineKpiDto,
  SchedulePlanDto,
  ScheduledOperationDto,
} from "../api/types";
import { formatPercent, formatSiteDateTime, formatSiteDayLabel } from "../utils/formatters";

interface GanttChartProps {
  plan: SchedulePlanDto;
  machines: MachineInfoDto[];
  machineKpis: MachineKpiDto[];
  downtimes: DowntimeDto[];
  includeDowntime: boolean;
  selectedOpKey: string | null;
  onSelectOperation: (op: ScheduledOperationDto) => void;
}

const MINUTES_PER_DAY = 1440;
const WINDOW_DAYS = 4;

export function operationKey(op: ScheduledOperationDto): string {
  return `${op.order_no}#${op.sequence_no}`;
}

export function GanttChart({
  plan,
  machines,
  machineKpis,
  downtimes,
  includeDowntime,
  selectedOpKey,
  onSelectOperation,
}: GanttChartProps) {
  const [groupFilter, setGroupFilter] = useState<string>("ALL");
  const [orderQuery, setOrderQuery] = useState<string>("");
  const [windowMode, setWindowMode] = useState<string>("ALL");
  const [zoomPxPerHour, setZoomPxPerHour] = useState<number>(10);

  const maxEndMinute = useMemo(
    () => plan.operations.reduce((max, op) => Math.max(max, op.end_minute), MINUTES_PER_DAY),
    [plan.operations],
  );
  const totalDays = Math.max(1, Math.ceil(maxEndMinute / MINUTES_PER_DAY));
  const windowCount = Math.max(1, Math.ceil(totalDays / WINDOW_DAYS));

  const [windowStartMin, windowEndMin] = useMemo(() => {
    if (windowMode === "ALL") {
      return [0, totalDays * MINUTES_PER_DAY];
    }
    const pageIdx = Number(windowMode);
    const start = pageIdx * WINDOW_DAYS * MINUTES_PER_DAY;
    const end = Math.min(totalDays * MINUTES_PER_DAY, (pageIdx + 1) * WINDOW_DAYS * MINUTES_PER_DAY);
    return [start, Math.max(start + MINUTES_PER_DAY, end)];
  }, [windowMode, totalDays]);

  const normalizedQuery = orderQuery.trim().toUpperCase();

  const visibleMachines = useMemo(() => {
    return machines.filter((m) => groupFilter === "ALL" || m.machine_group === groupFilter);
  }, [machines, groupFilter]);

  const kpiByMachine = useMemo(() => {
    const map = new Map<string, MachineKpiDto>();
    for (const kpi of machineKpis) {
      map.set(kpi.machine_code, kpi);
    }
    return map;
  }, [machineKpis]);

  const opsByMachine = useMemo(() => {
    const map = new Map<string, ScheduledOperationDto[]>();
    for (const op of plan.operations) {
      if (op.end_minute <= windowStartMin || op.setup_start_minute >= windowEndMin) {
        continue;
      }
      if (
        normalizedQuery.length > 0 &&
        !op.order_no.toUpperCase().includes(normalizedQuery) &&
        !op.product_code.toUpperCase().includes(normalizedQuery)
      ) {
        continue;
      }
      const list = map.get(op.machine_code) ?? [];
      list.push(op);
      map.set(op.machine_code, list);
    }
    return map;
  }, [plan.operations, windowStartMin, windowEndMin, normalizedQuery]);

  const dayTicks = useMemo(() => {
    const ticks: { minute: number; label: string }[] = [];
    const baseMs = new Date(plan.plan_start_utc).getTime();
    for (let m = windowStartMin; m < windowEndMin; m += MINUTES_PER_DAY) {
      const tickIso = new Date(baseMs + m * 60_000).toISOString();
      ticks.push({ minute: m, label: formatSiteDayLabel(tickIso, plan.site_timezone) });
    }
    return ticks;
  }, [plan.plan_start_utc, plan.site_timezone, windowStartMin, windowEndMin]);

  const windowHours = Math.max(1, (windowEndMin - windowStartMin) / 60);
  const trackWidthPx = Math.round(windowHours * zoomPxPerHour);

  const planStartMs = new Date(plan.plan_start_utc).getTime();

  return (
    <section className="gantt-section" aria-label="Üretim Gantt Çizelgesi">
      <div className="gantt-toolbar">
        <div className="toolbar-group">
          <label htmlFor="group-filter">Makine Grubu:</label>
          <select
            id="group-filter"
            value={groupFilter}
            onChange={(e) => setGroupFilter(e.target.value)}
          >
            <option value="ALL">Tümü ({machines.length})</option>
            <option value="DOKUMA">Dokuma (DOKUMA)</option>
            <option value="BITIRME">Bitirme (BITIRME)</option>
          </select>
        </div>

        <div className="toolbar-group">
          <label htmlFor="window-select">Zaman Penceresi:</label>
          <select
            id="window-select"
            value={windowMode}
            onChange={(e) => setWindowMode(e.target.value)}
          >
            <option value="ALL">Tüm Ufuk ({totalDays} gün)</option>
            {Array.from({ length: windowCount }, (_, idx) => {
              const d1 = idx * WINDOW_DAYS + 1;
              const d2 = Math.min(totalDays, (idx + 1) * WINDOW_DAYS);
              return (
                <option key={idx} value={String(idx)}>
                  Gün {d1}–{d2}
                </option>
              );
            })}
          </select>
        </div>

        <div className="toolbar-group">
          <label htmlFor="zoom-select">Yakınlaştırma:</label>
          <select
            id="zoom-select"
            value={String(zoomPxPerHour)}
            onChange={(e) => setZoomPxPerHour(Number(e.target.value))}
          >
            <option value="6">Sıkışık</option>
            <option value="10">Normal</option>
            <option value="16">Detaylı</option>
          </select>
        </div>

        <div className="toolbar-group">
          <label htmlFor="order-search">Sipariş / Ürün Ara:</label>
          <input
            id="order-search"
            type="search"
            placeholder="örn. D-001 veya SHAGGY"
            value={orderQuery}
            onChange={(e) => setOrderQuery(e.target.value)}
          />
        </div>
      </div>

      <div className="gantt-legend" aria-label="Gantt göstergeleri">
        <span className="legend-item">
          <span className="swatch swatch-setup" aria-hidden="true" /> Hazırlık / Geçiş (taralı)
        </span>
        <span className="legend-item">
          <span className="swatch swatch-proc" aria-hidden="true" /> Üretim (on-time)
        </span>
        <span className="legend-item">
          <span className="swatch swatch-late" aria-hidden="true" /> Gecikmeli Sipariş (GECİKME)
        </span>
        {includeDowntime && downtimes.length > 0 && (
          <span className="legend-item">
            <span className="swatch swatch-downtime" aria-hidden="true" /> Arıza / Duruş
          </span>
        )}
      </div>

      <div className="gantt-scroll">
        <div className="gantt-canvas" style={{ minWidth: `${210 + trackWidthPx}px` }}>
          <div className="gantt-header-row">
            <div className="gantt-machine-col">Makine / Kullanım</div>
            <div className="gantt-timeline-header" style={{ width: `${trackWidthPx}px` }}>
              {dayTicks.map((tick) => {
                const leftPx = ((tick.minute - windowStartMin) / 60) * zoomPxPerHour;
                return (
                  <div
                    key={tick.minute}
                    className="gantt-day-tick"
                    style={{ left: `${leftPx}px`, width: `${24 * zoomPxPerHour}px` }}
                  >
                    {tick.label}
                  </div>
                );
              })}
            </div>
          </div>

          {visibleMachines.map((machine) => {
            const machineOps = opsByMachine.get(machine.machine_code) ?? [];
            const kpi = kpiByMachine.get(machine.machine_code);
            const machineDowntimes = includeDowntime
              ? downtimes.filter((d) => d.machine_code === machine.machine_code)
              : [];

            return (
              <div key={machine.machine_code} className="gantt-row">
                <div className="gantt-machine-col">
                  <strong>{machine.machine_code}</strong>
                  <span className="machine-meta">
                    {machine.machine_group} • {kpi ? formatPercent(kpi.utilization_rate) : "—"}
                  </span>
                </div>
                <div className="gantt-track" style={{ width: `${trackWidthPx}px` }}>
                  {machineDowntimes.map((dt, idx) => {
                    const dtStartMin = Math.round(
                      (new Date(dt.starts_at_utc).getTime() - planStartMs) / 60_000,
                    );
                    const dtEndMin = Math.round(
                      (new Date(dt.ends_at_utc).getTime() - planStartMs) / 60_000,
                    );
                    const clampedStart = Math.max(windowStartMin, dtStartMin);
                    const clampedEnd = Math.min(windowEndMin, dtEndMin);
                    if (clampedEnd <= clampedStart) {
                      return null;
                    }
                    const leftPx = ((clampedStart - windowStartMin) / 60) * zoomPxPerHour;
                    const widthPx = Math.max(8, ((clampedEnd - clampedStart) / 60) * zoomPxPerHour);
                    return (
                      <div
                        key={idx}
                        className="gantt-downtime-block"
                        style={{ left: `${leftPx}px`, width: `${widthPx}px` }}
                        title={`Arıza (${dt.machine_code}): ${dt.reason}`}
                      >
                        ARIZA
                      </div>
                    );
                  })}

                  {machineOps.map((op) => {
                    const key = operationKey(op);
                    const clampedStart = Math.max(windowStartMin, op.setup_start_minute);
                    const clampedEnd = Math.min(windowEndMin, op.end_minute);
                    const totalSpanMin = Math.max(1, clampedEnd - clampedStart);
                    const leftPx = ((clampedStart - windowStartMin) / 60) * zoomPxPerHour;
                    const widthPx = Math.max(18, (totalSpanMin / 60) * zoomPxPerHour);

                    const setupOverlap = Math.max(
                      0,
                      Math.min(clampedEnd, op.start_minute) - clampedStart,
                    );
                    const setupPct = Math.min(
                      100,
                      Math.round((setupOverlap / totalSpanMin) * 100),
                    );
                    const isSelected = selectedOpKey === key;

                    const ariaLabel = `${op.order_no} ${op.operation_code} ${op.machine_code}, ${op.quantity} ${op.uom}, ${formatSiteDateTime(
                      op.setup_start_utc,
                      plan.site_timezone,
                    )} - ${formatSiteDateTime(op.end_utc, plan.site_timezone)}${
                      op.is_late ? ", GECİKMELİ" : ""
                    }`;

                    return (
                      <button
                        key={key}
                        type="button"
                        className={`gantt-bar ${op.is_late ? "bar-late" : "bar-ontime"} ${
                          isSelected ? "bar-selected" : ""
                        }`}
                        style={{ left: `${leftPx}px`, width: `${widthPx}px` }}
                        onClick={() => onSelectOperation(op)}
                        aria-label={ariaLabel}
                        aria-pressed={isSelected}
                        title={ariaLabel}
                      >
                        {setupPct > 0 && (
                          <span
                            className="bar-setup-slice"
                            style={{ width: `${setupPct}%` }}
                            aria-hidden="true"
                          />
                        )}
                        <span
                          className="bar-label"
                          style={
                            setupPct > 0 && setupPct < 70
                              ? { marginLeft: `${setupPct}%` }
                              : undefined
                          }
                        >
                          {op.order_no}
                          {op.is_late ? " !" : ""}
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
    </section>
  );
}
