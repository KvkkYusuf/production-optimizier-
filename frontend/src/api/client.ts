import type {
  DemoCompareRequest,
  DemoCompareResponse,
  DemoDatasetSummaryResponse,
  DemoRescheduleRequest,
  DemoRescheduleResponse,
} from "./types";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function parseJsonOrThrow<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let detail = `Sunucu hatası (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string" && body.detail.trim().length > 0) {
        detail = body.detail;
      }
    } catch {
      // Keep generic safe error message when response body is not JSON.
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

export async function fetchDemoDataset(baseUrl = ""): Promise<DemoDatasetSummaryResponse> {
  const response = await fetch(`${baseUrl}/api/v1/demo/dataset`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  return parseJsonOrThrow<DemoDatasetSummaryResponse>(response);
}

export async function fetchDemoComparison(
  request: DemoCompareRequest,
  baseUrl = "",
): Promise<DemoCompareResponse> {
  const response = await fetch(`${baseUrl}/api/v1/demo/compare`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(request),
  });
  return parseJsonOrThrow<DemoCompareResponse>(response);
}

export async function fetchDemoReschedule(
  request: DemoRescheduleRequest,
  baseUrl = "",
): Promise<DemoRescheduleResponse> {
  const response = await fetch(`${baseUrl}/api/v1/demo/reschedule`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(request),
  });
  return parseJsonOrThrow<DemoRescheduleResponse>(response);
}

export async function fetchRuntimeMode(): Promise<{ demo_enabled: boolean }> {
  const response = await fetch("/health", { headers: { Accept: "application/json" } });
  return parseJsonOrThrow<{ demo_enabled: boolean }>(response);
}
