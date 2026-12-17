import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  createMachineCalendarEvent,
  createOperationalEvent,
  dismissOperationalEvent,
  fetchOperationalEvents,
  fetchRescheduleHistory,
  fetchRescheduleTriggers,
  fetchSiteCalendarEvents,
  fetchSiteMachines,
  triggerDynamicReschedule,
  type CalendarEventType,
  type DynamicRescheduleDto,
  type MachineCalendarEventDto,
  type OperationalEventType,
  type PlanDto,
  type RescheduleEventDto,
  type RescheduleEventSeverity,
  type RescheduleHistoryItemDto,
  type RescheduleOperationChangeDto,
  type RescheduleTriggerReportDto,
  type SiteMachineDto,
} from "../../api/pilotClient";

export interface PilotReschedulePanelProps {
  siteId: string;
  siteTimezone: string;
  plans: PlanDto[];
  permissions: string[];
  csrfToken: string;
  onPlansChanged: () => Promise<void>;
  onOpenPlan?: (planId: string) => void;
  baseUrl?: string;
}

const EVENT_TYPE_LABELS: Record<CalendarEventType, string> = {
  breakdown: "Arıza (Breakdown)",
  maintenance: "Planlı Bakım",
  planned_stop: "Planlı Duruş",
  blocked: "Blokaj",
};

const OPERATIONAL_EVENT_LABELS: Record<OperationalEventType, string> = {
  urgent_order: "Acil Sipariş",
  material_delay: "Hammadde Gecikmesi / Stok",
  shift_change: "Vardiya / Personel Değişikliği",
  speed_deviation: "Üretim Hızı Sapması",
  breakdown: "Makine Arızası",
  maintenance: "Planlı / Plansız Bakım",
  planned_stop: "Planlı Duruş",
  blocked: "Blokaj",
};

const SEVERITY_BADGES: Record<RescheduleEventSeverity, { icon: string; label: string; tone: string }> = {
  critical: { icon: "‼", label: "Kritik", tone: "worse" },
  high: { icon: "▲", label: "Yüksek", tone: "worse" },
  medium: { icon: "●", label: "Orta", tone: "neutral" },
  low: { icon: "○", label: "Düşük", tone: "neutral" },
};

const CHANGE_BADGES: Record<string, { icon: string; label: string; tone: string }> = {
  completed: { icon: "✓", label: "Tamamlandı (Sabit)", tone: "better" },
  in_progress_locked: { icon: "🔒", label: "Devam Ediyor (Sabit)", tone: "better" },
  in_progress_paused: { icon: "⏸", label: "Arızada Durakladı", tone: "worse" },
  reassigned: { icon: "⇄", label: "Makine Değişti", tone: "worse" },
  shifted: { icon: "🕒", label: "Zaman Kaydı", tone: "neutral" },
  unchanged: { icon: "=", label: "Değişmedi", tone: "neutral" },
  added: { icon: "+", label: "Yeni Eklendi", tone: "better" },
};

function formatSiteTimestamp(isoString: string, timeZone: string): string {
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

function normalizeUtcIso(raw: string): string {
  const trimmed = raw.trim();
  if (trimmed.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(trimmed)) {
    return trimmed;
  }
  return `${trimmed}Z`;
}

function formatKpiDeltaBadge(
  delta: number | null,
  unit: string,
): { icon: string; text: string; tone: string } {
  if (delta === null) {
    return { icon: "—", text: "-", tone: "neutral" };
  }
  if (delta === 0) {
    return { icon: "=", text: `0 ${unit} (Aynı)`, tone: "neutral" };
  }
  const sign = delta > 0 ? "+" : "";
  return {
    icon: delta < 0 ? "↓" : "↑",
    text: `${sign}${delta} ${unit} (${delta < 0 ? "İyileşme" : "Artış"})`,
    tone: delta < 0 ? "better" : "worse",
  };
}

function computeBarPercent(
  startIso: string,
  endIso: string,
  minMs: number,
  spanMs: number,
): { leftPct: number; widthPct: number } {
  const startMs = new Date(startIso).getTime();
  const endMs = new Date(endIso).getTime();
  if (Number.isNaN(startMs) || Number.isNaN(endMs) || spanMs <= 0) {
    return { leftPct: 0, widthPct: 12 };
  }
  const left = Math.max(0, Math.min(96, ((startMs - minMs) / spanMs) * 100));
  const width = Math.max(4, Math.min(100 - left, ((endMs - startMs) / spanMs) * 100));
  return { leftPct: left, widthPct: width };
}

export function PilotReschedulePanel({
  siteId,
  siteTimezone,
  plans,
  permissions,
  csrfToken,
  onPlansChanged,
  onOpenPlan,
  baseUrl = "",
}: PilotReschedulePanelProps) {
  const canWriteEvents =
    permissions.includes("maintenance:write") || permissions.includes("machines:write");
  const canWriteOperationalEvents = canWriteEvents || permissions.includes("plans:create");
  const canReschedule = permissions.includes("plans:create");
  const activePlan = useMemo(
    () => plans.find((p) => p.status === "active") ?? null,
    [plans],
  );

  const [machines, setMachines] = useState<SiteMachineDto[]>([]);
  const [events, setEvents] = useState<MachineCalendarEventDto[]>([]);
  const [triggerReport, setTriggerReport] = useState<RescheduleTriggerReportDto | null>(null);
  const [operationalEvents, setOperationalEvents] = useState<RescheduleEventDto[]>([]);
  const [history, setHistory] = useState<RescheduleHistoryItemDto[]>([]);
  const [outcome, setOutcome] = useState<DynamicRescheduleDto | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const [machineId, setMachineId] = useState<string>("");
  const [eventType, setEventType] = useState<CalendarEventType>("breakdown");
  const [startsAt, setStartsAt] = useState<string>("2026-12-15T08:00:00Z");
  const [endsAt, setEndsAt] = useState<string>("2026-12-15T12:00:00Z");
  const [reason, setReason] = useState<string>("");

  const [opEventType, setOpEventType] = useState<OperationalEventType>("shift_change");
  const [opSeverity, setOpSeverity] = useState<RescheduleEventSeverity>("medium");
  const [opOccurredAt, setOpOccurredAt] = useState<string>("2026-12-15T08:00:00Z");
  const [opSummary, setOpSummary] = useState<string>("");

  const [eventTimeUtc, setEventTimeUtc] = useState<string>("2026-12-15T08:00:00Z");
  const [deviationWeight, setDeviationWeight] = useState<string>("10");
  const [maxTimeSeconds, setMaxTimeSeconds] = useState<string>("6");
  const [includeUrgentOrders, setIncludeUrgentOrders] = useState<boolean>(false);
  const [latenessCostRate, setLatenessCostRate] = useState<string>("");
  const [setupCostRate, setSetupCostRate] = useState<string>("");
  const [reassignmentCostRate, setReassignmentCostRate] = useState<string>("");

  const loadPanelData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [machineList, eventList, trigReport, opEventList, historyList] = await Promise.all([
        fetchSiteMachines(siteId, baseUrl),
        fetchSiteCalendarEvents(siteId, baseUrl),
        fetchRescheduleTriggers(siteId, baseUrl),
        fetchOperationalEvents(siteId, baseUrl),
        fetchRescheduleHistory(siteId, baseUrl),
      ]);
      setMachines(machineList);
      setEvents(eventList);
      setTriggerReport(trigReport);
      setOperationalEvents(opEventList);
      setHistory(historyList);
      setMachineId((current) => {
        if (current && machineList.some((m) => m.id === current)) {
          return current;
        }
        return machineList[0]?.id ?? "";
      });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Makine olayları yüklenemedi.");
    } finally {
      setLoading(false);
    }
  }, [baseUrl, siteId]);

  useEffect(() => {
    void loadPanelData();
  }, [loadPanelData]);

  useEffect(() => {
    if (activePlan?.horizon_start) {
      setEventTimeUtc(activePlan.horizon_start);
      setStartsAt(activePlan.horizon_start);
      setOpOccurredAt(activePlan.horizon_start);
    }
  }, [activePlan]);

  async function handleCreateEvent(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!machineId) {
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const created = await createMachineCalendarEvent(
        siteId,
        {
          machine_id: machineId,
          event_type: eventType,
          starts_at: normalizeUtcIso(startsAt),
          ends_at: normalizeUtcIso(endsAt),
          reason: reason.trim() || null,
        },
        csrfToken,
        baseUrl,
      );
      setStatusMsg(`${created.machine_code} için ${created.event_type} olayı kaydedildi.`);
      setReason("");
      await loadPanelData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Makine olayı kaydedilemedi.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCreateOperationalEvent(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!opSummary.trim()) {
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const created = await createOperationalEvent(
        siteId,
        {
          event_type: opEventType,
          severity: opSeverity,
          occurred_at: normalizeUtcIso(opOccurredAt),
          summary: opSummary.trim(),
        },
        csrfToken,
        baseUrl,
      );
      setStatusMsg(`Operasyonel olay kaydedildi: ${created.summary}`);
      setOpSummary("");
      await loadPanelData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Operasyonel olay kaydedilemedi.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDismissOperationalEvent(eventId: string) {
    setSubmitting(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await dismissOperationalEvent(siteId, eventId, csrfToken, baseUrl);
      setStatusMsg("Operasyonel olay kapatıldı.");
      await loadPanelData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Operasyonel olay kapatılamadı.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleReschedule(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const openEventIds = operationalEvents
        .filter((ev) => ev.status === "open")
        .map((ev) => ev.id);
      const parsedLatenessRate = Number.parseFloat(latenessCostRate);
      const parsedSetupRate = Number.parseFloat(setupCostRate);
      const parsedReassignRate = Number.parseFloat(reassignmentCostRate);

      const result = await triggerDynamicReschedule(
        siteId,
        {
          event_time_utc: normalizeUtcIso(eventTimeUtc),
          max_time_seconds: Number.parseFloat(maxTimeSeconds) || 6,
          deviation_weight: Number.parseInt(deviationWeight, 10) || 10,
          include_urgent_orders: includeUrgentOrders,
          trigger_event_ids: openEventIds.length > 0 ? openEventIds : null,
          lateness_penalty_per_hour:
            Number.isFinite(parsedLatenessRate) && parsedLatenessRate >= 0
              ? parsedLatenessRate
              : null,
          setup_cost_per_hour:
            Number.isFinite(parsedSetupRate) && parsedSetupRate >= 0 ? parsedSetupRate : null,
          reassignment_cost_per_op:
            Number.isFinite(parsedReassignRate) && parsedReassignRate >= 0
              ? parsedReassignRate
              : null,
          currency: "TRY",
        },
        csrfToken,
        baseUrl,
      );
      setOutcome(result);
      setStatusMsg(
        result.draft_plan_id
          ? `Yeni taslak (${result.draft_plan_name} v${result.draft_plan_version}) üretildi. Aktif plan değişmedi.`
          : `Yeniden planlama tamamlandı (durum: ${result.solver_status}).`,
      );
      await Promise.all([onPlansChanged(), loadPanelData()]);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Dinamik yeniden planlama başarısız oldu.");
    } finally {
      setSubmitting(false);
    }
  }

  const timelineBounds = useMemo(() => {
    if (!outcome || outcome.changes.length === 0) {
      return { minMs: 0, spanMs: 1 };
    }
    const timestamps: number[] = [];
    outcome.changes.forEach((ch: RescheduleOperationChangeDto) => {
      for (const iso of [ch.old_start_utc, ch.old_end_utc, ch.new_start_utc, ch.new_end_utc]) {
        const ms = new Date(iso).getTime();
        if (!Number.isNaN(ms)) {
          timestamps.push(ms);
        }
      }
    });
    if (timestamps.length === 0) {
      return { minMs: 0, spanMs: 1 };
    }
    const minMs = Math.min(...timestamps);
    const maxMs = Math.max(...timestamps);
    return { minMs, spanMs: Math.max(60_000, maxMs - minMs) };
  }, [outcome]);

  const makespanBadge = formatKpiDeltaBadge(outcome?.makespan_delta ?? null, "dk");
  const setupBadge = formatKpiDeltaBadge(outcome?.setup_delta ?? null, "dk");
  const latenessBadge = formatKpiDeltaBadge(outcome?.total_lateness_delta ?? null, "dk");
  const lateOrdersBadge = formatKpiDeltaBadge(
    outcome?.cost_impact?.late_orders_delta ?? null,
    "sipariş",
  );

  return (
    <section className="pilot-card" aria-label="Arıza ve Dinamik Yeniden Planlama Paneli">
      <div className="pilot-card-header">
        <div>
          <h3>Makine Arıza / Bakım Olayları ve Dinamik Yeniden Planlama</h3>
          <p className="muted">
            Tamamlanan işler sabitlenir; devam eden işlerin kalan süresi hesaplanır; kalan işler yeni
            bir taslak plan olarak üretilir. Üretim Müdürü onayı olmadan aktif plan değişmez.
          </p>
        </div>
        {activePlan ? (
          <span className="pilot-status-banner">
            Aktif Plan: {activePlan.plan_name} v{activePlan.version_no}
          </span>
        ) : (
          <span className="muted">Bu tesis için aktif plan yok</span>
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

      {loading && <p className="muted">Makine olayları yükleniyor...</p>}

      {triggerReport && (
        <div className="pilot-subsection" aria-label="Yeniden Planlama Tetikleyicileri">
          <div className="pilot-runs-header">
            <h4>Yeniden Planlama Tetikleyicileri ({triggerReport.triggers.length})</h4>
            <span
              className={`delta-badge delta-badge-${
                triggerReport.reschedule_recommended ? "worse" : "better"
              }`}
            >
              {triggerReport.reschedule_recommended
                ? "⚠ Yeniden Planlama Öneriliyor"
                : "✓ Aktif Plan Güncel"}
            </span>
          </div>
          {triggerReport.triggers.length === 0 ? (
            <p className="muted">
              Aktif planı etkileyen arıza, plan dışı sipariş, hammadde eksiği veya hız sapması yok.
            </p>
          ) : (
            <div className="reschedule-trigger-list">
              {triggerReport.triggers.map((trig, idx) => {
                const sev = SEVERITY_BADGES[trig.severity] ?? SEVERITY_BADGES.medium;
                return (
                  <article
                    key={`${trig.trigger_type}-${trig.entity_id ?? idx}`}
                    className="reschedule-trigger-card"
                  >
                    <div className="pilot-badge-row">
                      <span className={`delta-badge delta-badge-${sev.tone}`}>
                        {sev.icon} {sev.label}
                      </span>
                      <strong>{trig.title}</strong>
                    </div>
                    <p className="muted">{trig.detail}</p>
                    <div className="pilot-action-row">
                      <span className="muted">
                        Önerilen Olay Zamanı:{" "}
                        {formatSiteTimestamp(trig.recommended_event_time_utc, siteTimezone)}
                      </span>
                      <button
                        type="button"
                        className="btn-secondary"
                        onClick={() => {
                          setEventTimeUtc(trig.recommended_event_time_utc);
                          if (trig.trigger_type === "urgent_order") {
                            setIncludeUrgentOrders(true);
                          }
                        }}
                      >
                        Olay Zamanını Uygula
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </div>
      )}

      {canWriteEvents && machines.length > 0 && (
        <form className="pilot-subform" onSubmit={(e) => void handleCreateEvent(e)}>
          <h4>Yeni Makine Duruş / Arıza Olayı</h4>
          <div className="pilot-form-grid">
            <label>
              Makine
              <select
                aria-label="Olay Makinesi"
                value={machineId}
                onChange={(e) => setMachineId(e.target.value)}
              >
                {machines.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.code} — {m.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Olay Tipi
              <select
                aria-label="Olay Tipi"
                value={eventType}
                onChange={(e) => setEventType(e.target.value as CalendarEventType)}
              >
                {(Object.keys(EVENT_TYPE_LABELS) as CalendarEventType[]).map((key) => (
                  <option key={key} value={key}>
                    {EVENT_TYPE_LABELS[key]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Başlangıç (UTC ISO)
              <input
                aria-label="Olay Başlangıcı"
                value={startsAt}
                onChange={(e) => setStartsAt(e.target.value)}
                required
              />
            </label>
            <label>
              Bitiş (UTC ISO)
              <input
                aria-label="Olay Bitişi"
                value={endsAt}
                onChange={(e) => setEndsAt(e.target.value)}
                required
              />
            </label>
            <label>
              Açıklama / Neden
              <input
                aria-label="Olay Nedeni"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Örn: Ana mil arızası"
              />
            </label>
          </div>
          <div className="pilot-action-row">
            <button type="submit" className="btn-secondary" disabled={submitting}>
              Duruş / Arıza Kaydet
            </button>
          </div>
        </form>
      )}

      {canWriteOperationalEvents && (
        <form className="pilot-subform" onSubmit={(e) => void handleCreateOperationalEvent(e)}>
          <h4>Yeni Operasyonel Olay Kaydı (Acil Sipariş / Hammadde / Vardiya / Hız)</h4>
          <div className="pilot-form-grid">
            <label>
              Operasyonel Olay Tipi
              <select
                aria-label="Operasyonel Olay Tipi"
                value={opEventType}
                onChange={(e) => setOpEventType(e.target.value as OperationalEventType)}
              >
                {(Object.keys(OPERATIONAL_EVENT_LABELS) as OperationalEventType[]).map((key) => (
                  <option key={key} value={key}>
                    {OPERATIONAL_EVENT_LABELS[key]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Önem Derecesi
              <select
                aria-label="Olay Önem Derecesi"
                value={opSeverity}
                onChange={(e) => setOpSeverity(e.target.value as RescheduleEventSeverity)}
              >
                <option value="low">Düşük</option>
                <option value="medium">Orta</option>
                <option value="high">Yüksek</option>
                <option value="critical">Kritik</option>
              </select>
            </label>
            <label>
              Olay Zamanı (UTC ISO)
              <input
                aria-label="Operasyonel Olay Zamanı"
                value={opOccurredAt}
                onChange={(e) => setOpOccurredAt(e.target.value)}
                required
              />
            </label>
            <label>
              Olay Özeti
              <input
                aria-label="Operasyonel Olay Özeti"
                value={opSummary}
                onChange={(e) => setOpSummary(e.target.value)}
                placeholder="Örn: Gece vardiyası tek operatörle çalışacak"
                required
              />
            </label>
          </div>
          <div className="pilot-action-row">
            <button type="submit" className="btn-secondary" disabled={submitting}>
              Operasyonel Olay Kaydet
            </button>
          </div>
        </form>
      )}

      {canReschedule && activePlan && (
        <form className="pilot-subform" onSubmit={(e) => void handleReschedule(e)}>
          <h4>Aktif Planı Olay Zamanından İtibaren Yeniden Planla</h4>
          <div className="pilot-form-grid">
            <label>
              Olay Zamanı (UTC ISO)
              <input
                aria-label="Yeniden Planlama Olay Zamanı"
                value={eventTimeUtc}
                onChange={(e) => setEventTimeUtc(e.target.value)}
                required
              />
            </label>
            <label>
              Değişiklik Cezası Ağırlığı
              <input
                aria-label="Değişiklik Cezası"
                type="number"
                min="0"
                max="1000"
                value={deviationWeight}
                onChange={(e) => setDeviationWeight(e.target.value)}
              />
            </label>
            <label>
              Solver Süre Sınırı (sn)
              <input
                aria-label="Yeniden Planlama Süre Sınırı"
                type="number"
                step="0.5"
                min="0.5"
                max="60"
                value={maxTimeSeconds}
                onChange={(e) => setMaxTimeSeconds(e.target.value)}
              />
            </label>
            <label>
              Gecikme Cezası / Saat (TRY)
              <input
                aria-label="Gecikme Maliyeti"
                type="number"
                min="0"
                step="0.01"
                placeholder="Opsiyonel"
                value={latenessCostRate}
                onChange={(e) => setLatenessCostRate(e.target.value)}
              />
            </label>
            <label>
              Hazırlık Maliyeti / Saat (TRY)
              <input
                aria-label="Hazırlık Maliyeti"
                type="number"
                min="0"
                step="0.01"
                placeholder="Opsiyonel"
                value={setupCostRate}
                onChange={(e) => setSetupCostRate(e.target.value)}
              />
            </label>
            <label>
              Makine Değişim Maliyeti (TRY)
              <input
                aria-label="Makine Değişim Maliyeti"
                type="number"
                min="0"
                step="0.01"
                placeholder="Opsiyonel"
                value={reassignmentCostRate}
                onChange={(e) => setReassignmentCostRate(e.target.value)}
              />
            </label>
          </div>
          <label className="pilot-checkbox-label">
            <input
              type="checkbox"
              aria-label="Acil Siparişleri Dahil Et"
              checked={includeUrgentOrders}
              onChange={(e) => setIncludeUrgentOrders(e.target.checked)}
            />{" "}
            Acil / Plan Dışı Siparişleri Dahil Et
          </label>
          <p className="muted">
            Birim oranlar boş bırakılırsa tahmini maliyet uydurulmaz; yalnızca süre/gecikme farkları
            gösterilir.
          </p>
          <div className="pilot-action-row">
            <button type="submit" className="btn-primary" disabled={submitting}>
              Kalan İşleri Yeniden Planla
            </button>
          </div>
        </form>
      )}

      <div className="pilot-subsection">
        <h4>Kayıtlı Makine Olayları ({events.length})</h4>
        {events.length === 0 ? (
          <p className="muted">Bu tesis için kayıtlı arıza/bakım olayı yok.</p>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>Makine</th>
                <th>Tip</th>
                <th>Başlangıç – Bitiş</th>
                <th>Neden</th>
              </tr>
            </thead>
            <tbody>
              {events.map((ev) => (
                <tr key={ev.id}>
                  <td>
                    <strong>{ev.machine_code}</strong>
                  </td>
                  <td>{ev.event_type}</td>
                  <td>
                    {formatSiteTimestamp(ev.starts_at, siteTimezone)} –{" "}
                    {formatSiteTimestamp(ev.ends_at, siteTimezone)}
                  </td>
                  <td>{ev.reason ?? "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="pilot-subsection">
        <h4>Operasyonel Olay Günlüğü ({operationalEvents.length})</h4>
        {operationalEvents.length === 0 ? (
          <p className="muted">Bu tesis için kayıtlı operasyonel olay yok.</p>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>Önem</th>
                <th>Tip</th>
                <th>Özet</th>
                <th>Durum</th>
                <th>İşlem</th>
              </tr>
            </thead>
            <tbody>
              {operationalEvents.map((ev) => {
                const sev = SEVERITY_BADGES[ev.severity] ?? SEVERITY_BADGES.medium;
                return (
                  <tr key={ev.id}>
                    <td>
                      <span className={`delta-badge delta-badge-${sev.tone}`}>
                        {sev.icon} {sev.label}
                      </span>
                    </td>
                    <td>{OPERATIONAL_EVENT_LABELS[ev.event_type] ?? ev.event_type}</td>
                    <td>{ev.summary}</td>
                    <td>{ev.status}</td>
                    <td>
                      {ev.status === "open" && canWriteOperationalEvents ? (
                        <button
                          type="button"
                          className="btn-secondary"
                          disabled={submitting}
                          onClick={() => void handleDismissOperationalEvent(ev.id)}
                        >
                          Yoksay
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
        )}
      </div>

      {outcome && (
        <div className="pilot-subsection" aria-label="Yeniden Planlama Etki Özeti">
          <div className="pilot-runs-header">
            <h4>
              Yeniden Planlama Özeti — Durum: {outcome.solver_status} (Sabitlenen Biten:{" "}
              {outcome.completed_count}, Makine Değişen: {outcome.reassigned_count}, Kaydırılan:{" "}
              {outcome.shifted_count}, Yeni Eklenen: {outcome.added_count})
            </h4>
            {outcome.draft_plan_id && onOpenPlan && (
              <button
                type="button"
                className="btn-primary"
                onClick={() => onOpenPlan(outcome.draft_plan_id as string)}
              >
                Taslağı Plan Panosunda Karşılaştır &amp; Onayla
              </button>
            )}
          </div>

          <div className="pilot-compare-kpis">
            <article className="pilot-compare-card">
              <span>Makespan Farkı</span>
              <strong>
                {outcome.before_kpi.makespan_minutes} dk →{" "}
                {outcome.after_kpi?.makespan_minutes ?? "-"} dk
              </strong>
              <span className={`delta-badge delta-badge-${makespanBadge.tone}`}>
                {makespanBadge.icon} {makespanBadge.text}
              </span>
            </article>
            <article className="pilot-compare-card">
              <span>Hazırlık (Setup) Farkı</span>
              <strong>
                {outcome.before_kpi.total_setup_minutes} dk →{" "}
                {outcome.after_kpi?.total_setup_minutes ?? "-"} dk
              </strong>
              <span className={`delta-badge delta-badge-${setupBadge.tone}`}>
                {setupBadge.icon} {setupBadge.text}
              </span>
            </article>
            <article className="pilot-compare-card">
              <span>Toplam Gecikme Farkı</span>
              <strong>
                {outcome.before_kpi.total_lateness_minutes} dk →{" "}
                {outcome.after_kpi?.total_lateness_minutes ?? "-"} dk
              </strong>
              <span className={`delta-badge delta-badge-${latenessBadge.tone}`}>
                {latenessBadge.icon} {latenessBadge.text}
              </span>
            </article>
            <article className="pilot-compare-card">
              <span>Geciken Sipariş Farkı</span>
              <strong>
                {outcome.before_kpi.late_orders} → {outcome.after_kpi?.late_orders ?? "-"}
              </strong>
              <span className={`delta-badge delta-badge-${lateOrdersBadge.tone}`}>
                {lateOrdersBadge.icon} {lateOrdersBadge.text}
              </span>
            </article>
          </div>

          {outcome.cost_impact && (
            <div className="pilot-transparency-box" aria-label="Maliyet Etkisi">
              <strong>Maliyet Etkisi:</strong>{" "}
              {outcome.cost_impact.total_estimated_cost_delta !== null ? (
                <span>
                  {outcome.cost_impact.total_estimated_cost_delta >= 0 ? "+" : ""}
                  {outcome.cost_impact.total_estimated_cost_delta.toFixed(2)}{" "}
                  {outcome.cost_impact.currency}
                </span>
              ) : (
                <span>Birim oran girilmedi</span>
              )}
              <p className="muted">{outcome.cost_impact.cost_basis_note}</p>
            </div>
          )}

          {outcome.changes.length > 0 && (
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Sipariş / Op</th>
                    <th>Etki</th>
                    <th>Eski -&gt; Yeni Makine</th>
                    <th>Kalan Süre</th>
                    <th>Görsel Zaman Karşılaştırması ({siteTimezone})</th>
                    <th>Başlangıç Kayması</th>
                  </tr>
                </thead>
                <tbody>
                  {outcome.changes.map((ch) => {
                    const chBadge = CHANGE_BADGES[ch.status] ?? {
                      icon: "•",
                      label: ch.status,
                      tone: "neutral",
                    };
                    const oldBar = computeBarPercent(
                      ch.old_start_utc,
                      ch.old_end_utc,
                      timelineBounds.minMs,
                      timelineBounds.spanMs,
                    );
                    const newBar = computeBarPercent(
                      ch.new_start_utc,
                      ch.new_end_utc,
                      timelineBounds.minMs,
                      timelineBounds.spanMs,
                    );
                    return (
                      <tr key={`${ch.order_no}-${ch.sequence_no}`}>
                        <td>
                          <strong>{ch.order_no}</strong> #{ch.sequence_no} {ch.operation_code}
                        </td>
                        <td>
                          <span className={`delta-badge delta-badge-${chBadge.tone}`}>
                            {chBadge.icon} {chBadge.label}
                          </span>
                        </td>
                        <td>
                          {ch.old_machine_code || "—"} -&gt; {ch.new_machine_code}
                        </td>
                        <td>{ch.remaining_minutes} dk</td>
                        <td>
                          <div className="reschedule-diff-bars">
                            <div className="reschedule-bar-row">
                              <span className="reschedule-bar-label">Eski</span>
                              <div className="reschedule-bar-track">
                                <div
                                  className="reschedule-bar-old"
                                  style={{
                                    left: `${oldBar.leftPct}%`,
                                    width: `${oldBar.widthPct}%`,
                                  }}
                                  title={`${formatSiteTimestamp(ch.old_start_utc, siteTimezone)} – ${formatSiteTimestamp(ch.old_end_utc, siteTimezone)}`}
                                />
                              </div>
                            </div>
                            <div className="reschedule-bar-row">
                              <span className="reschedule-bar-label">Yeni</span>
                              <div className="reschedule-bar-track">
                                <div
                                  className="reschedule-bar-new"
                                  style={{
                                    left: `${newBar.leftPct}%`,
                                    width: `${newBar.widthPct}%`,
                                  }}
                                  title={`${formatSiteTimestamp(ch.new_start_utc, siteTimezone)} – ${formatSiteTimestamp(ch.new_end_utc, siteTimezone)}`}
                                />
                              </div>
                            </div>
                          </div>
                        </td>
                        <td>{ch.start_shift_minutes} dk</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <div className="pilot-subsection" aria-label="Olay ve Karar Geçmişi">
        <h4>Olay &amp; Karar Geçmişi ({history.length})</h4>
        {history.length === 0 ? (
          <p className="muted">Henüz kaydedilmiş dinamik yeniden planlama kararı yok.</p>
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Çalıştırma Zamanı</th>
                  <th>Başlatan</th>
                  <th>Solver</th>
                  <th>Taslak Plan &amp; Onay</th>
                  <th>Makespan / Gecikme Farkı</th>
                </tr>
              </thead>
              <tbody>
                {history.map((item) => (
                  <tr key={item.run_id}>
                    <td>{formatSiteTimestamp(item.created_at, siteTimezone)}</td>
                    <td>{item.requested_by_name ?? "—"}</td>
                    <td>{item.solver_status}</td>
                    <td>
                      {item.draft_plan_name
                        ? `${item.draft_plan_name} v${item.draft_plan_version ?? "?"} [${item.draft_plan_status ?? "-"}]`
                        : "—"}
                      {item.draft_approved_by_name
                        ? ` (Onay: ${item.draft_approved_by_name})`
                        : ""}
                    </td>
                    <td>
                      {item.makespan_delta ?? "—"} dk / {item.total_lateness_delta ?? "—"} dk
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}
