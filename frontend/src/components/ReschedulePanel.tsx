import { useState } from "react";
import type { DemoRescheduleResponse, OperationChangeStatus } from "../api/types";
import { formatDurationMinutes, formatSiteDateTime, solverStatusInfo } from "../utils/formatters";

interface ReschedulePanelProps {
  reschedule: DemoRescheduleResponse;
}

const PAGE_SIZE = 10;

const STATUS_LABELS: Record<OperationChangeStatus, { text: string; className: string }> = {
  completed: { text: "TAMAMLANDI — SABİT", className: "badge-ok" },
  in_progress_locked: { text: "DEVAM EDİYOR — SABİT", className: "badge-ok" },
  in_progress_paused: { text: "ARIZADA DURAKLADI", className: "badge-warn" },
  reassigned: { text: "MAKİNE DEĞİŞTİ", className: "badge-warn" },
  shifted: { text: "SAAT KAYDI", className: "badge-draft" },
  unchanged: { text: "DEĞİŞMEDİ", className: "badge-draft" },
  added: { text: "YENİ EKLENDİ", className: "badge-warn" },
};

export function ReschedulePanel({ reschedule }: ReschedulePanelProps) {
  const [page, setPage] = useState<number>(0);

  const statusInfo = solverStatusInfo(reschedule.status);
  const totalPages = Math.max(1, Math.ceil(reschedule.changes.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages - 1);
  const rows = reschedule.changes.slice(safePage * PAGE_SIZE, (safePage + 1) * PAGE_SIZE);
  const { summary } = reschedule;

  return (
    <section className="reschedule-panel" aria-label="Arıza Sonrası Yeniden Planlama Etkisi">
      <div className="section-header-row">
        <div>
          <h3>Arıza Senaryosu ve Plan Değişiklikleri</h3>
          <p className="muted">
            Olay zamanı ({reschedule.site_timezone}):{" "}
            <strong>{formatSiteDateTime(reschedule.event_time_utc, reschedule.site_timezone)}</strong>{" "}
            • Durum: <strong>{statusInfo.label}</strong> ({reschedule.solve_time_seconds.toFixed(2)}{" "}
            sn) • <span className="badge badge-draft">Taslak — Onay Bekliyor</span>
          </p>
        </div>
      </div>

      <div className="downtime-list">
        {reschedule.downtimes_applied.map((dt, idx) => (
          <div key={idx} className="downtime-chip">
            <strong>{dt.machine_code} ARIZA:</strong>{" "}
            {formatSiteDateTime(dt.starts_at_utc, reschedule.site_timezone)} –{" "}
            {formatSiteDateTime(dt.ends_at_utc, reschedule.site_timezone)} ({dt.reason})
          </div>
        ))}
      </div>

      <div className="reschedule-counters">
        <span className="counter-pill">Tamamlanan (Sabit): {summary.completed_count}</span>
        <span className="counter-pill">
          Devam Eden (Sabit): {summary.in_progress_locked_count}
        </span>
        <span className="counter-pill">
          Arızada Duraklayan: {summary.in_progress_paused_count}
        </span>
        <span className="counter-pill">Makine Değişen: {summary.reassigned_count}</span>
        <span className="counter-pill">Saat Kayan: {summary.shifted_count}</span>
        <span className="counter-pill">Değişmeyen Kalan: {summary.unchanged_unstarted_count}</span>
      </div>

      {summary.weighted_lateness_delta !== null && summary.makespan_delta !== null && (
        <p className="reschedule-kpi-impact">
          <strong>KPI Etkisi (Arıza Öncesi → Sonrası):</strong> Ağırlıklı gecikme farkı{" "}
          {summary.weighted_lateness_delta >= 0 ? "+" : ""}
          {formatDurationMinutes(summary.weighted_lateness_delta)} • Makespan farkı{" "}
          {summary.makespan_delta >= 0 ? "+" : ""}
          {formatDurationMinutes(summary.makespan_delta)}
        </p>
      )}

      <div className="section-header-row">
        <h4>Operasyon Bazlı Değişim ({reschedule.changes.length} operasyon)</h4>
        <div className="pagination-controls">
          <button
            type="button"
            onClick={() => setPage((p) => Math.max(0, p - 1))}
            disabled={safePage === 0}
          >
            Önceki
          </button>
          <span>
            Sayfa {safePage + 1} / {totalPages}
          </span>
          <button
            type="button"
            onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
            disabled={safePage >= totalPages - 1}
          >
            Sonraki
          </button>
        </div>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Sipariş / Adım</th>
              <th>Durum</th>
              <th>Eski Makine → Yeni</th>
              <th>Eski Başlangıç → Yeni ({reschedule.site_timezone})</th>
              <th>Bitiş Kayması</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((ch) => {
              const badge = STATUS_LABELS[ch.status];
              return (
                <tr key={`${ch.order_no}#${ch.sequence_no}`}>
                  <td>
                    <strong>
                      {ch.order_no} #{ch.sequence_no}
                    </strong>{" "}
                    ({ch.operation_code})
                  </td>
                  <td>
                    <span className={`badge ${badge.className}`}>{badge.text}</span>
                  </td>
                  <td>
                    {ch.old_machine_code === ch.new_machine_code
                      ? ch.new_machine_code
                      : `${ch.old_machine_code} → ${ch.new_machine_code}`}
                  </td>
                  <td>
                    {formatSiteDateTime(ch.old_start_utc, reschedule.site_timezone)} →{" "}
                    {formatSiteDateTime(ch.new_start_utc, reschedule.site_timezone)}
                  </td>
                  <td>
                    {ch.end_shift_minutes === 0
                      ? "0 dk"
                      : `${ch.end_shift_minutes > 0 ? "+" : ""}${ch.end_shift_minutes} dk`}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
