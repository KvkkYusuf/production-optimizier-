import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  createMachineCalendarEvent,
  fetchSiteCalendarEvents,
  fetchSiteMachines,
  triggerDynamicReschedule,
  type CalendarEventType,
  type DynamicRescheduleDto,
  type MachineCalendarEventDto,
  type PlanDto,
  type SiteMachineDto,
} from "../../api/pilotClient";

export interface PilotReschedulePanelProps {
  siteId: string;
  siteTimezone: string;
  plans: PlanDto[];
  permissions: string[];
  csrfToken: string;
  onPlansChanged: () => Promise<void>;
  baseUrl?: string;
}

const EVENT_TYPE_LABELS: Record<CalendarEventType, string> = {
  breakdown: "Arıza (Breakdown)",
  maintenance: "Planlı Bakım",
  planned_stop: "Planlı Duruş",
  blocked: "Blokaj",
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

export function PilotReschedulePanel({
  siteId,
  siteTimezone,
  plans,
  permissions,
  csrfToken,
  onPlansChanged,
  baseUrl = "",
}: PilotReschedulePanelProps) {
  const canWriteEvents =
    permissions.includes("maintenance:write") || permissions.includes("machines:write");
  const canReschedule = permissions.includes("plans:create");
  const activePlan = useMemo(
    () => plans.find((p) => p.status === "active") ?? null,
    [plans],
  );

  const [machines, setMachines] = useState<SiteMachineDto[]>([]);
  const [events, setEvents] = useState<MachineCalendarEventDto[]>([]);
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

  const [eventTimeUtc, setEventTimeUtc] = useState<string>("2026-12-15T08:00:00Z");
  const [deviationWeight, setDeviationWeight] = useState<string>("10");
  const [maxTimeSeconds, setMaxTimeSeconds] = useState<string>("6");

  const loadPanelData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [machineList, eventList] = await Promise.all([
        fetchSiteMachines(siteId, baseUrl),
        fetchSiteCalendarEvents(siteId, baseUrl),
      ]);
      setMachines(machineList);
      setEvents(eventList);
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

  async function handleReschedule(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const result = await triggerDynamicReschedule(
        siteId,
        {
          event_time_utc: normalizeUtcIso(eventTimeUtc),
          max_time_seconds: Number.parseFloat(maxTimeSeconds) || 6,
          deviation_weight: Number.parseInt(deviationWeight, 10) || 10,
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
      await onPlansChanged();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Dinamik yeniden planlama başarısız oldu.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="pilot-card" aria-label="Arıza ve Dinamik Yeniden Planlama Paneli">
      <div className="pilot-card-header">
        <div>
          <h3>Makine Arıza / Bakım Olayları ve Dinamik Yeniden Planlama</h3>
          <p className="muted">
            Tamamlanan işler sabitlenir; kalan işler yeni bir taslak plan olarak üretilir. Üretim Müdürü onayı olmadan aktif plan değişmez.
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
          </div>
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

      {outcome && (
        <div className="pilot-subsection">
          <h4>
            Yeniden Planlama Özeti — Durum: {outcome.solver_status} (Sabitlenen Biten:{" "}
            {outcome.completed_count}, Makine Değişen: {outcome.reassigned_count}, Kaydırılan:{" "}
            {outcome.shifted_count})
          </h4>
          <div className="kpi-grid">
            <article className="kpi-card">
              <span className="kpi-label">Makespan Farkı</span>
              <strong className="kpi-value">{outcome.makespan_delta ?? "-"} dk</strong>
            </article>
            <article className="kpi-card">
              <span className="kpi-label">Hazırlık (Setup) Farkı</span>
              <strong className="kpi-value">{outcome.setup_delta ?? "-"} dk</strong>
            </article>
            <article className="kpi-card">
              <span className="kpi-label">Toplam Gecikme Farkı</span>
              <strong className="kpi-value">{outcome.total_lateness_delta ?? "-"} dk</strong>
            </article>
          </div>

          {outcome.changes.length > 0 && (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Sipariş / Op</th>
                  <th>Etki</th>
                  <th>Eski -&gt; Yeni Makine</th>
                  <th>Başlangıç Kayması</th>
                </tr>
              </thead>
              <tbody>
                {outcome.changes.map((ch) => (
                  <tr key={`${ch.order_no}-${ch.sequence_no}`}>
                    <td>
                      <strong>{ch.order_no}</strong> #{ch.sequence_no} {ch.operation_code}
                    </td>
                    <td>{ch.status}</td>
                    <td>
                      {ch.old_machine_code} -&gt; {ch.new_machine_code}
                    </td>
                    <td>{ch.start_shift_minutes} dk</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </section>
  );
}
