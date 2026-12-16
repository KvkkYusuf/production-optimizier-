export function formatSiteDateTime(isoUtc: string, timeZone: string): string {
  const date = new Date(isoUtc);
  if (Number.isNaN(date.getTime())) {
    return isoUtc;
  }
  return new Intl.DateTimeFormat("tr-TR", {
    timeZone,
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function formatSiteDayLabel(isoUtc: string, timeZone: string): string {
  const date = new Date(isoUtc);
  if (Number.isNaN(date.getTime())) {
    return isoUtc;
  }
  return new Intl.DateTimeFormat("tr-TR", {
    timeZone,
    weekday: "short",
    day: "2-digit",
    month: "short",
  }).format(date);
}

export function formatDurationMinutes(minutes: number): string {
  const hours = (minutes / 60).toFixed(1);
  return `${minutes.toLocaleString("tr-TR")} dk (${hours} sa)`;
}

export function formatPercent(ratio: number): string {
  return `%${(ratio * 100).toFixed(1)}`;
}

export interface SolverStatusInfo {
  label: string;
  description: string;
  tone: "ok" | "warn" | "error";
}

export function solverStatusInfo(status: string): SolverStatusInfo {
  switch (status.toUpperCase()) {
    case "OPTIMAL":
      return {
        label: "OPTIMAL",
        description: "Kanıtlanmış en iyi çözüm bulundu.",
        tone: "ok",
      };
    case "FEASIBLE":
      return {
        label: "FEASIBLE",
        description: "Uygulanabilir çözüm bulundu (optimum kanıtlanmadı).",
        tone: "warn",
      };
    case "INFEASIBLE":
      return {
        label: "INFEASIBLE",
        description: "Tüm kısıtları sağlayan geçerli bir plan bulunamadı.",
        tone: "error",
      };
    default:
      return {
        label: status.toUpperCase() || "UNKNOWN",
        description: "Süre sınırı içinde kesin çözüme ulaşılamadı.",
        tone: "warn",
      };
  }
}

const UNAVAILABLE_KPI_LABELS: Record<string, string> = {
  schedule_adherence: "Plan Uyumu (Schedule Adherence)",
  scrap_rate: "Fire Oranı (Scrap Rate)",
  energy_per_unit: "Birim Enerji (Energy/Unit)",
  oee: "OEE (Availability × Performance × Quality)",
};

export function unavailableKpiLabel(key: string): string {
  return UNAVAILABLE_KPI_LABELS[key] ?? key;
}
