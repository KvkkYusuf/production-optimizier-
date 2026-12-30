import type { ComparisonDeltasDto, MetricDeltaDto, PlanKpiDto } from "../api/types";
import { formatDurationMinutes, formatPercent, unavailableKpiLabel } from "../utils/formatters";

interface KpiComparisonCardsProps {
  baselineKpi: PlanKpiDto;
  optimizedKpi: PlanKpiDto | null;
  deltas: ComparisonDeltasDto | null;
  solutionLabel?: string;
}

interface CardSpec {
  id: string;
  title: string;
  baselineText: string;
  optimizedText: string | null;
  delta: MetricDeltaDto | null;
  lowerIsBetter: boolean;
  formatDelta: (delta: number) => string;
}

export function KpiComparisonCards({
  baselineKpi,
  optimizedKpi,
  deltas,
  solutionLabel = "CP-SAT",
}: KpiComparisonCardsProps) {
  const cards: CardSpec[] = [
    {
      id: "weighted-lateness",
      title: "Ağırlıklı Gecikme",
      baselineText: formatDurationMinutes(baselineKpi.weighted_lateness_minutes),
      optimizedText: optimizedKpi
        ? formatDurationMinutes(optimizedKpi.weighted_lateness_minutes)
        : null,
      delta: deltas?.weighted_lateness ?? null,
      lowerIsBetter: true,
      formatDelta: (d) => `${d > 0 ? "+" : ""}${Math.round(d).toLocaleString("tr-TR")} dk`,
    },
    {
      id: "setup-time",
      title: "Toplam Hazırlık / Geçiş",
      baselineText: formatDurationMinutes(baselineKpi.total_setup_minutes),
      optimizedText: optimizedKpi ? formatDurationMinutes(optimizedKpi.total_setup_minutes) : null,
      delta: deltas?.setup_minutes ?? null,
      lowerIsBetter: true,
      formatDelta: (d) => `${d > 0 ? "+" : ""}${Math.round(d).toLocaleString("tr-TR")} dk`,
    },
    {
      id: "on-time-rate",
      title: "Zamanında Teslimat",
      baselineText: `${formatPercent(baselineKpi.on_time_delivery_rate)} (${baselineKpi.on_time_orders}/${baselineKpi.total_orders})`,
      optimizedText: optimizedKpi
        ? `${formatPercent(optimizedKpi.on_time_delivery_rate)} (${optimizedKpi.on_time_orders}/${optimizedKpi.total_orders})`
        : null,
      delta: deltas?.on_time_delivery_rate ?? null,
      lowerIsBetter: false,
      formatDelta: (d) => `${d > 0 ? "+" : ""}${(d * 100).toFixed(1)} puan`,
    },
    {
      id: "makespan",
      title: "Makespan (Toplam Süre)",
      baselineText: formatDurationMinutes(baselineKpi.makespan_minutes),
      optimizedText: optimizedKpi ? formatDurationMinutes(optimizedKpi.makespan_minutes) : null,
      delta: deltas?.makespan_minutes ?? null,
      lowerIsBetter: true,
      formatDelta: (d) => `${d > 0 ? "+" : ""}${Math.round(d).toLocaleString("tr-TR")} dk`,
    },
    {
      id: "utilization",
      title: "Makine Kullanımı",
      baselineText: formatPercent(baselineKpi.machine_utilization_rate),
      optimizedText: optimizedKpi
        ? formatPercent(optimizedKpi.machine_utilization_rate)
        : null,
      delta: deltas?.machine_utilization_rate ?? null,
      lowerIsBetter: false,
      formatDelta: (d) => `${d > 0 ? "+" : ""}${(d * 100).toFixed(1)} puan`,
    },
  ];

  return (
    <section className="kpi-section" aria-label="KPI Karşılaştırması">
      <div className="kpi-grid">
        {cards.map((card) => {
          const isImproved =
            card.delta !== null &&
            (card.lowerIsBetter ? card.delta.delta < 0 : card.delta.delta > 0);
          const isWorse =
            card.delta !== null &&
            (card.lowerIsBetter ? card.delta.delta > 0 : card.delta.delta < 0);
          const trendIcon = isImproved ? "▼ İyileşme" : isWorse ? "▲ Artış/Kayıp" : "● Aynı";

          return (
            <article key={card.id} className="kpi-card">
              <h3 className="kpi-title">{card.title}</h3>
              <div className="kpi-values">
                <div className="kpi-row">
                  <span className="kpi-label">EDD (Baz):</span>
                  <span className="kpi-num">{card.baselineText}</span>
                </div>
                <div className="kpi-row">
                  <span className="kpi-label">{solutionLabel}:</span>
                  <span className="kpi-num kpi-opt">
                    {card.optimizedText ?? "Plan üretilmedi"}
                  </span>
                </div>
              </div>
              {card.delta && (
                <div
                  className={`kpi-delta ${
                    isImproved ? "delta-good" : isWorse ? "delta-warn" : "delta-neutral"
                  }`}
                >
                  <span>
                    {card.lowerIsBetter ? trendIcon : isImproved ? "▲ İyileşme" : trendIcon}
                  </span>
                  <span>
                    {card.formatDelta(card.delta.delta)}
                    {card.delta.improvement_pct !== null
                      ? ` (${card.delta.improvement_pct >= 0 ? "+" : ""}${card.delta.improvement_pct.toFixed(1)}%)`
                      : ""}
                  </span>
                </div>
              )}
            </article>
          );
        })}
      </div>

      <div className="unavailable-kpis" role="note">
        <strong>Hesaplanmayan KPI&apos;lar (gerçekleşen/fire/enerji verisi yok):</strong>{" "}
        {baselineKpi.unavailable_kpis.map(unavailableKpiLabel).join(" • ")}
      </div>
    </section>
  );
}
