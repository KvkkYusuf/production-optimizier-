import { solverStatusInfo } from "../utils/formatters";

interface DemoBannerProps {
  isDemoData: boolean;
  dataDisclaimer: string;
  optimizedStatus: string;
  solverStatus?: string | null;
  solutionSource?: string;
  solveTimeSeconds: number;
  siteTimezone: string;
}

export function DemoBanner({
  isDemoData,
  dataDisclaimer,
  optimizedStatus,
  solverStatus,
  solutionSource,
  solveTimeSeconds,
  siteTimezone,
}: DemoBannerProps) {
  const statusInfo = solverStatusInfo(solverStatus ?? optimizedStatus);
  const selectedLabel = solutionSource === "edd_fallback" ? "EDD güvenli alternatif" :
    solutionSource === "stage1_hybrid" ? "CP-SAT + EDD hibrit taslak" : null;

  return (
    <section className="demo-banner" aria-label="Veri ve plan durumu">
      <div className="banner-badges">
        {isDemoData && (
          <span className="badge badge-demo" role="status">
            Demo verisi
          </span>
        )}
        <span className="badge badge-draft">Taslak — Onay Bekliyor</span>
        <span
          className={`badge badge-solver badge-${statusInfo.tone}`}
          title={statusInfo.description}
        >
          Çözücü: {statusInfo.label} ({solveTimeSeconds.toFixed(2)} sn)
        </span>
      </div>
      {selectedLabel && <p role="status" className="banner-text">{selectedLabel}: tam CP-SAT optimum sonucu değildir.</p>}
      <p className="banner-text">
        <strong>{dataDisclaimer}.</strong>{" "}
        <span>{statusInfo.description}</span>{" "}
        <span className="muted">Saat dilimi: {siteTimezone}.</span>
      </p>
    </section>
  );
}
