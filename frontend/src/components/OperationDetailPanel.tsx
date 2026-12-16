import type { ScheduledOperationDto } from "../api/types";
import { formatDurationMinutes, formatSiteDateTime } from "../utils/formatters";

interface OperationDetailPanelProps {
  operation: ScheduledOperationDto | null;
  algorithm: string;
  siteTimezone: string;
  isDraft: boolean;
}

export function OperationDetailPanel({
  operation,
  algorithm,
  siteTimezone,
  isDraft,
}: OperationDetailPanelProps) {
  if (!operation) {
    return (
      <aside className="detail-panel" aria-label="Operasyon detayı">
        <h3>Operasyon Detayı</h3>
        <p className="muted">
          Detayları incelemek için Gantt çizelgesi üzerinden bir iş bloğu seçin.
        </p>
      </aside>
    );
  }

  return (
    <aside className="detail-panel" aria-label="Operasyon detayı">
      <div className="detail-header">
        <h3>
          {operation.order_no} — {operation.operation_code}
        </h3>
        <div className="detail-badges">
          <span className="badge badge-draft">{isDraft ? "Taslak" : "Aktif"}</span>
          <span className={`badge ${operation.is_late ? "badge-late-text" : "badge-ontime-text"}`}>
            {operation.is_late
              ? `GECİKME (${formatDurationMinutes(operation.lateness_minutes)})`
              : "Zamanında"}
          </span>
        </div>
      </div>

      <dl className="detail-list">
        <div>
          <dt>Plan / Algoritma</dt>
          <dd>{algorithm}</dd>
        </div>
        <div>
          <dt>Ürün &amp; Desen/Renk</dt>
          <dd>
            {operation.product_code} ({operation.pattern_code}-{operation.color_code})
          </dd>
        </div>
        <div>
          <dt>Miktar</dt>
          <dd>
            {operation.quantity.toLocaleString("tr-TR")} {operation.uom}
          </dd>
        </div>
        <div>
          <dt>Öncelik</dt>
          <dd>P{operation.priority} (1 = en acil)</dd>
        </div>
        <div>
          <dt>Makine</dt>
          <dd>
            {operation.machine_code} ({operation.machine_group})
          </dd>
        </div>
        <div>
          <dt>Hazırlık Başlangıcı ({siteTimezone})</dt>
          <dd>{formatSiteDateTime(operation.setup_start_utc, siteTimezone)}</dd>
        </div>
        <div>
          <dt>Üretim Başlangıcı ({siteTimezone})</dt>
          <dd>{formatSiteDateTime(operation.start_utc, siteTimezone)}</dd>
        </div>
        <div>
          <dt>Bitiş ({siteTimezone})</dt>
          <dd>{formatSiteDateTime(operation.end_utc, siteTimezone)}</dd>
        </div>
        <div>
          <dt>Hazırlık Süresi</dt>
          <dd>{formatDurationMinutes(operation.setup_minutes)}</dd>
        </div>
        <div>
          <dt>İşlem Süresi</dt>
          <dd>{formatDurationMinutes(operation.processing_minutes)}</dd>
        </div>
        <div>
          <dt>İstenen Teslim ({siteTimezone})</dt>
          <dd>{formatSiteDateTime(operation.requested_due_at_utc, siteTimezone)}</dd>
        </div>
      </dl>
    </aside>
  );
}
