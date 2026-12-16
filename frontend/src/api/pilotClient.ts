import { ApiError } from "./client";

export class PilotApiError extends ApiError {
  readonly issues?: Array<Record<string, unknown>>;

  constructor(
    status: number,
    message: string,
    issues?: Array<Record<string, unknown>>,
  ) {
    super(status, message);
    this.name = "PilotApiError";
    this.issues = issues;
  }
}

export interface UserSummaryDto {
  user_id: string;
  company_id: string;
  email: string;
  full_name: string;
  role: string;
  site_ids: string[];
  permissions: string[];
}

export interface LoginResponseDto {
  user: UserSummaryDto;
  csrf_token: string;
  expires_at: string;
}

export interface MeResponseDto {
  user: UserSummaryDto;
  csrf_token: string;
}

export interface SiteDto {
  id: string;
  company_id: string;
  name: string;
  timezone: string;
}

export interface PlanDto {
  id: string;
  site_id: string;
  plan_name: string;
  version_no: number;
  horizon_start: string;
  horizon_end: string;
  status: "draft" | "approved" | "active" | "superseded" | "archived";
  row_version: number;
  objective_config: Record<string, unknown>;
  solver_status: string | null;
  objective_value: string | null;
  created_by: string | null;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string;
}

export interface PlanActivationResponseDto {
  plan: PlanDto;
  superseded_plan_id: string | null;
}

export interface PlanAssignmentDto {
  id: string;
  plan_id: string;
  order_line_id: string;
  product_operation_id: string;
  machine_id: string;
  assigned_quantity: string;
  starts_at: string;
  ends_at: string;
  setup_minutes: number;
  status: string;
}

export interface OptimizationRunDto {
  id: string;
  plan_id: string | null;
  site_id: string;
  requested_by: string | null;
  solver_name: string;
  solver_version: string | null;
  model_version: string | null;
  random_seed: number | null;
  input_snapshot: Record<string, unknown>;
  parameters: Record<string, unknown>;
  status: string;
  runtime_seconds: string | null;
  objective_value: string | null;
  lower_bound: string | null;
  gap_percent: string | null;
  infeasibility_report: Record<string, unknown> | null;
  created_at: string;
  completed_at: string | null;
}

export interface OptimizationRunCreateDto {
  site_id: string;
  plan_name: string;
  horizon_start: string;
  horizon_end: string;
  order_ids?: string[] | null;
  max_time_seconds: number;
  include_downtime: boolean;
  objective_config?: Record<string, unknown>;
}

async function parsePilotJsonOrThrow<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let detail = `Sunucu hatası (${response.status})`;
    let issues: Array<Record<string, unknown>> | undefined;
    try {
      const body = (await response.json()) as {
        detail?: unknown;
        issues?: unknown;
      };
      if (typeof body.detail === "string" && body.detail.trim().length > 0) {
        detail = body.detail;
      }
      if (Array.isArray(body.issues)) {
        issues = body.issues.filter(
          (item): item is Record<string, unknown> =>
            typeof item === "object" && item !== null,
        );
      }
    } catch {
      // Keep generic safe error message when response body is not JSON.
    }
    throw new PilotApiError(response.status, detail, issues);
  }
  return (await response.json()) as T;
}

export async function fetchCurrentSession(baseUrl = ""): Promise<MeResponseDto | null> {
  const response = await fetch(`${baseUrl}/api/v1/me`, {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  if (response.status === 401) {
    return null;
  }
  return parsePilotJsonOrThrow<MeResponseDto>(response);
}

export async function loginUser(
  email: string,
  password: string,
  baseUrl = "",
): Promise<LoginResponseDto> {
  const response = await fetch(`${baseUrl}/api/v1/auth/login`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({ email, password }),
  });
  return parsePilotJsonOrThrow<LoginResponseDto>(response);
}

export async function logoutUser(csrfToken: string, baseUrl = ""): Promise<void> {
  const response = await fetch(`${baseUrl}/api/v1/auth/logout`, {
    method: "POST",
    credentials: "include",
    headers: {
      "X-CSRF-Token": csrfToken,
      Accept: "application/json",
    },
  });
  await parsePilotJsonOrThrow<{ status: string }>(response);
}

export async function fetchSites(baseUrl = ""): Promise<SiteDto[]> {
  const response = await fetch(`${baseUrl}/api/v1/sites`, {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  return parsePilotJsonOrThrow<SiteDto[]>(response);
}

export async function fetchPlans(siteId: string, baseUrl = ""): Promise<PlanDto[]> {
  const query = encodeURIComponent(siteId);
  const response = await fetch(`${baseUrl}/api/v1/plans?site_id=${query}`, {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  return parsePilotJsonOrThrow<PlanDto[]>(response);
}

export async function fetchPlanAssignments(
  planId: string,
  baseUrl = "",
): Promise<PlanAssignmentDto[]> {
  const response = await fetch(`${baseUrl}/api/v1/plans/${encodeURIComponent(planId)}/assignments`, {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  return parsePilotJsonOrThrow<PlanAssignmentDto[]>(response);
}

export async function approvePlan(
  planId: string,
  expectedRowVersion: number,
  csrfToken: string,
  baseUrl = "",
): Promise<PlanDto> {
  const response = await fetch(`${baseUrl}/api/v1/plans/${encodeURIComponent(planId)}/approve`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken,
      Accept: "application/json",
    },
    body: JSON.stringify({ expected_row_version: expectedRowVersion }),
  });
  return parsePilotJsonOrThrow<PlanDto>(response);
}

export async function activatePlan(
  planId: string,
  expectedRowVersion: number,
  csrfToken: string,
  baseUrl = "",
): Promise<PlanActivationResponseDto> {
  const response = await fetch(`${baseUrl}/api/v1/plans/${encodeURIComponent(planId)}/activate`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken,
      Accept: "application/json",
    },
    body: JSON.stringify({ expected_row_version: expectedRowVersion }),
  });
  return parsePilotJsonOrThrow<PlanActivationResponseDto>(response);
}

export async function archivePlan(
  planId: string,
  expectedRowVersion: number,
  csrfToken: string,
  baseUrl = "",
): Promise<PlanDto> {
  const response = await fetch(`${baseUrl}/api/v1/plans/${encodeURIComponent(planId)}/archive`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken,
      Accept: "application/json",
    },
    body: JSON.stringify({ expected_row_version: expectedRowVersion }),
  });
  return parsePilotJsonOrThrow<PlanDto>(response);
}

export async function fetchOptimizationRuns(
  siteId: string,
  baseUrl = "",
): Promise<OptimizationRunDto[]> {
  const query = encodeURIComponent(siteId);
  const response = await fetch(`${baseUrl}/api/v1/optimization-runs?site_id=${query}`, {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  return parsePilotJsonOrThrow<OptimizationRunDto[]>(response);
}

export async function enqueueOptimizationRun(
  payload: OptimizationRunCreateDto,
  csrfToken: string,
  baseUrl = "",
): Promise<OptimizationRunDto> {
  const response = await fetch(`${baseUrl}/api/v1/optimization-runs`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken,
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
  });
  return parsePilotJsonOrThrow<OptimizationRunDto>(response);
}

export async function cancelOptimizationRun(
  runId: string,
  csrfToken: string,
  baseUrl = "",
): Promise<OptimizationRunDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/optimization-runs/${encodeURIComponent(runId)}/cancel`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
    },
  );
  return parsePilotJsonOrThrow<OptimizationRunDto>(response);
}
