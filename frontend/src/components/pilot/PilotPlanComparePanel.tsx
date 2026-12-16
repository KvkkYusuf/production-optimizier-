import type { PlanComparisonDto } from "../../api/pilotClient";
import { formatDurationMinutes, formatSiteDateTime } from "../../utils/formatters";

export interface PilotPlanComparePanelProps {
  comparison: PlanComparisonDto;
  siteTimezone: string;
  onClose: () => void;
}

const CHANGE_TYPE_LABELS: Record<string, string> = {
  machine_changed: "⇄ Makine Değişti",
  time_shifted: "🕒 Zaman Kaydı",
  added: "+ Eklendi",
  removed: "− Kaldırıldı",
  unchanged: "= Değişmedi",
};

function deltaBadge(delta: number, unit: string, lowerIsBetter = true): { icon: string; text: string; tone: string } {
  if (delta === 0) {
    return { icon: "=", text: `0 ${unit} (Aynı)`, tone: "neutral" };
  }
  const improved = lowerIsBetter ? delta < 0 : delta > 0;
  const sign = delta > 0 ? "+" : "";
  return {
    icon: delta < 0 ? "↓" : "↑",
    text: `${sign}${delta} ${unit} (${improved ? "İyileşme" : "Artış"})`,
    tone: improved ? "better" : "worse",
  };
}

export function PilotPlanComparePanel({
  comparison,
  siteTimezone,
  onClose,
}: PilotPlanComparePanelProps) {
  const lateDelta = deltaBadge(comparison.kpi_delta.late_orders_delta, "sipariş");
  const tardDelta = deltaBadge(comparison.kpi_delta.total_tardiness_minutes_delta, "dk");
  const setupDelta = deltaBadge(comparison.kpi_delta.total_setup_minutes_delta, "dk");
  const makespanDelta = deltaBadge(comparison.kpi_delta.makespan_minutes_delta, "dk");

  const changedDiffs = comparison.diffs.filter((d) => d.change_type !== "unchanged");

  return (
    <section className="pilot-compare-box" aria-label="Plan Karşılaştırması">
      <div className="pilot-runs-header">
        <div>
          <h4>
            Plan Karşılaştırması: {comparison.baseline_plan.plan_name} (v
            {comparison.baseline_plan.version_no} [{comparison.baseline_plan.status}]) ↔{" "}
            {comparison.candidate_plan.plan_name} (v{comparison.candidate_plan.version_no} [
            {comparison.candidate_plan.status}])
          </h4>
          <p className="muted">
            Değişen operasyon: {comparison.changed_count} • Sabit kalan:{" "}
            {comparison.unchanged_count}
          </p>
        </div>
        <button type="button" className="btn-secondary" onClick={onClose}>
          Karşılaştırmayı Kapat
        </button>
      </div>

      <div className="pilot-compare-kpis">
        <div className="pilot-compare-card">
          <span>Geciken Sipariş</span>
          <div>
            Baz: <strong>{comparison.baseline_kpis.late_orders_count}</strong> → Önerilen:{" "}
            <strong>{comparison.candidate_kpis.late_orders_count}</strong>
          </div>
          <span className={`delta-badge delta-badge-${lateDelta.tone}`}>
            {lateDelta.icon} {lateDelta.text}
          </span>
        </div>

        <div className="pilot-compare-card">
          <span>Toplam Gecikme</span>
          <div>
            Baz:{" "}
            <strong>
              {formatDurationMinutes(comparison.baseline_kpis.total_tardiness_minutes)}
            </strong>{" "}
            → Önerilen:{" "}
            <strong>
              {formatDurationMinutes(comparison.candidate_kpis.total_tardiness_minutes)}
            </strong>
          </div>
          <span className={`delta-badge delta-badge-${tardDelta.tone}`}>
            {tardDelta.icon} {tardDelta.text}
          </span>
        </div>

        <div className="pilot-compare-card">
          <span>Toplam Hazırlık</span>
          <div>
            Baz:{" "}
            <strong>{formatDurationMinutes(comparison.baseline_kpis.total_setup_minutes)}</strong>{" "}
            → Önerilen:{" "}
            <strong>
              {formatDurationMinutes(comparison.candidate_kpis.total_setup_minutes)}
            </strong>
          </div>
          <span className={`delta-badge delta-badge-${setupDelta.tone}`}>
            {setupDelta.icon} {setupDelta.text}
          </span>
        </div>

        <div className="pilot-compare-card">
          <span>Makespan</span>
          <div>
            Baz:{" "}
            <strong>{formatDurationMinutes(comparison.baseline_kpis.makespan_minutes)}</strong> →{" "}
            Önerilen:{" "}
            <strong>{formatDurationMinutes(comparison.candidate_kpis.makespan_minutes)}</strong>
          </div>
          <span className={`delta-badge delta-badge-${makespanDelta.tone}`}>
            {makespanDelta.icon} {makespanDelta.text}
          </span>
        </div>
      </div>

      {changedDiffs.length === 0 ? (
        <p className="muted">İki plan arasında operasyon bazında atama farkı yok.</p>
      ) : (
        <div className="table-scroll">
          <table className="pilot-table">
            <thead>
              <tr>
                <th>Sipariş</th>
                <th>Ürün</th>
                <th>Operasyon</th>
                <th>Fark Türü</th>
                <th>Baz Makine → Yeni Makine</th>
                <th>Baz Başlangıç → Yeni Başlangıç ({siteTimezone})</th>
                <th>Başlangıç Farkı</th>
              </tr>
            </thead>
            <tbody>
              {changedDiffs.map((diff) => (
                <tr key={`${diff.order_line_id}-${diff.product_operation_id}`}>
                  <td>{diff.order_no}</td>
                  <td>{diff.product_code}</td>
                  <td>
                    #{diff.sequence_no} {diff.operation_name}
                  </td>
                  <td>{CHANGE_TYPE_LABELS[diff.change_type] ?? diff.change_type}</td>
                  <td>
                    {diff.baseline_machine_code ?? "—"} → {diff.candidate_machine_code ?? "—"}
                  </td>
                  <td>
                    {diff.baseline_starts_at
                      ? formatSiteDateTime(diff.baseline_starts_at, siteTimezone)
                      : "—"}{" "}
                    →{" "}
                    {diff.candidate_starts_at
                      ? formatSiteDateTime(diff.candidate_starts_at, siteTimezone)
                      : "—"}
                  </td>
                  <td>
                    {diff.start_delta_minutes !== null
                      ? `${diff.start_delta_minutes > 0 ? "+" : ""}${diff.start_delta_minutes} dk`
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
