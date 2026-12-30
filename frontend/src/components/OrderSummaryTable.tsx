import { useState } from "react";
import type { OrderSummaryDto } from "../api/types";
import { formatDurationMinutes, formatSiteDateTime } from "../utils/formatters";

interface OrderSummaryTableProps {
  baselineSummaries: OrderSummaryDto[];
  optimizedSummaries: OrderSummaryDto[] | null;
  solutionLabel?: string;
  siteTimezone: string;
}

const PAGE_SIZE = 10;

export function OrderSummaryTable({
  baselineSummaries,
  optimizedSummaries,
  solutionLabel = "CP-SAT",
  siteTimezone,
}: OrderSummaryTableProps) {
  const [page, setPage] = useState<number>(0);

  const totalPages = Math.max(1, Math.ceil(baselineSummaries.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages - 1);
  const start = safePage * PAGE_SIZE;
  const pageRows = baselineSummaries.slice(start, start + PAGE_SIZE);

  const optByOrder = new Map<string, OrderSummaryDto>();
  if (optimizedSummaries) {
    for (const s of optimizedSummaries) {
      optByOrder.set(s.order_no, s);
    }
  }

  return (
    <section className="orders-section" aria-label="Sipariş Bazlı Teslimat Karşılaştırması">
      <div className="section-header-row">
        <h3>Sipariş Bazlı Karşılaştırma ({baselineSummaries.length} sipariş)</h3>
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
              <th>Sipariş</th>
              <th>Ürün</th>
              <th>Öncelik</th>
              <th>Teslim ({siteTimezone})</th>
              <th>EDD Bitiş</th>
              <th>EDD Gecikme</th>
              <th>{solutionLabel} Bitiş</th>
              <th>{solutionLabel} Gecikme</th>
            </tr>
          </thead>
          <tbody>
            {pageRows.map((base) => {
              const opt = optByOrder.get(base.order_no);
              return (
                <tr key={base.order_no}>
                  <td>
                    <strong>{base.order_no}</strong>
                  </td>
                  <td>{base.product_code}</td>
                  <td>P{base.priority}</td>
                  <td>{formatSiteDateTime(base.requested_due_at_utc, siteTimezone)}</td>
                  <td>{formatSiteDateTime(base.completed_at_utc, siteTimezone)}</td>
                  <td>
                    {base.lateness_minutes > 0
                      ? formatDurationMinutes(base.lateness_minutes)
                      : "Zamanında"}
                  </td>
                  <td>{opt ? formatSiteDateTime(opt.completed_at_utc, siteTimezone) : "—"}</td>
                  <td>
                    {opt
                      ? opt.lateness_minutes > 0
                        ? formatDurationMinutes(opt.lateness_minutes)
                        : "Zamanında"
                      : "—"}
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
