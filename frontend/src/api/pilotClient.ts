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
  created_by_name?: string | null;
  approved_by: string | null;
  approved_by_name?: string | null;
  approved_at: string | null;
  created_at: string;
}

export interface OrderDto {
  id: string;
  company_id: string;
  site_id: string;
  order_no: string;
  customer_name: string;
  order_date: string;
  requested_due_at: string;
  priority: number;
  status: string;
  row_version: number;
}

export interface EnrichedPlanAssignmentDto {
  id: string;
  plan_id: string;
  order_id: string;
  order_no: string;
  customer_name: string;
  order_priority: number;
  requested_due_at: string;
  order_line_id: string;
  line_no: number;
  product_id: string;
  product_code: string;
  product_name: string;
  product_operation_id: string;
  sequence_no: number;
  operation_code: string;
  operation_name: string;
  machine_id: string;
  machine_code: string;
  machine_name: string;
  machine_type: string;
  machine_group_code: string | null;
  assigned_quantity: string;
  starts_at: string;
  ends_at: string;
  duration_minutes: number;
  setup_minutes: number;
  tardiness_minutes: number;
  is_late: boolean;
  status: string;
  standard_duration_minutes?: number | null;
  predicted_duration_minutes?: number | null;
  uncertainty_half_width_minutes?: number | null;
}

export interface PlanMlPredictionSummaryDto {
  requested_mode: string;
  effective_mode: string;
  model_version_id?: string | null;
  model_version_tag?: string | null;
  baseline_mae_minutes?: number | null;
  ml_mae_minutes?: number | null;
  ml_rmse_minutes?: number | null;
  mae_improvement_ratio?: number | null;
  uncertainty_half_width_minutes?: number | null;
  drift_status?: string | null;
  drift_mae_ratio?: number | null;
  fallback_reason?: string | null;
}

export interface PlanMachineRowDto {
  machine_id: string;
  machine_code: string;
  machine_name: string;
  machine_type: string;
  machine_group_code: string | null;
  assignment_count: number;
  total_processing_minutes: number;
  total_setup_minutes: number;
}

export interface PlanKpiSummaryDto {
  assignment_count: number;
  order_count: number;
  machine_count: number;
  late_orders_count: number;
  total_tardiness_minutes: number;
  total_setup_minutes: number;
  total_processing_minutes: number;
  makespan_minutes: number;
}

export interface PlanScheduleDto {
  plan: PlanDto;
  site_timezone: string;
  kpis: PlanKpiSummaryDto;
  machines: PlanMachineRowDto[];
  assignments: EnrichedPlanAssignmentDto[];
  constraints_applied: string[];
  assumptions_and_warnings: string[];
  ml_prediction_summary?: PlanMlPredictionSummaryDto | null;
}

export interface PlanComparisonKpiDeltaDto {
  late_orders_delta: number;
  total_tardiness_minutes_delta: number;
  total_setup_minutes_delta: number;
  makespan_minutes_delta: number;
  assignment_count_delta: number;
}

export interface PlanComparisonDiffItemDto {
  order_line_id: string;
  product_operation_id: string;
  order_no: string;
  product_code: string;
  sequence_no: number;
  operation_name: string;
  change_type: "added" | "removed" | "machine_changed" | "time_shifted" | "unchanged";
  baseline_machine_code: string | null;
  candidate_machine_code: string | null;
  baseline_starts_at: string | null;
  candidate_starts_at: string | null;
  baseline_ends_at: string | null;
  candidate_ends_at: string | null;
  start_delta_minutes: number | null;
  end_delta_minutes: number | null;
}

export interface PlanComparisonDto {
  baseline_plan: PlanDto;
  candidate_plan: PlanDto;
  site_timezone: string;
  baseline_kpis: PlanKpiSummaryDto;
  candidate_kpis: PlanKpiSummaryDto;
  kpi_delta: PlanComparisonKpiDeltaDto;
  changed_count: number;
  unchanged_count: number;
  diffs: PlanComparisonDiffItemDto[];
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
  duration_source?: "standard_rates" | "ml_if_available";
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

export interface ListPage<T> {
  items: T[];
  nextOffset: number | null;
}

async function fetchListPage<T>(url: string, offset: number): Promise<ListPage<T>> {
  const separator = url.includes("?") ? "&" : "?";
  const response = await fetch(offset > 0 ? `${url}${separator}offset=${offset}` : url, {
    method: "GET", credentials: "include", headers: { Accept: "application/json" },
  });
  const items = await parsePilotJsonOrThrow<T[]>(response);
  const rawNext = response.headers.get("X-Next-Offset");
  const next = rawNext === null ? null : Number(rawNext);
  if (next !== null && (!Number.isSafeInteger(next) || next <= offset)) {
    throw new Error("Geçersiz sayfalama yanıtı.");
  }
  return { items, nextOffset: next };
}

export async function fetchPlans(siteId: string, baseUrl = "", offset = 0): Promise<ListPage<PlanDto>> {
  return fetchListPage<PlanDto>(`${baseUrl}/api/v1/plans?site_id=${encodeURIComponent(siteId)}`, offset);
}

export async function fetchActivePlan(siteId: string, baseUrl = ""): Promise<PlanDto | null> {
  const response = await fetch(`${baseUrl}/api/v1/plans/active?site_id=${encodeURIComponent(siteId)}`, {
    credentials: "include", headers: { Accept: "application/json" },
  });
  if (response.status === 404) return null;
  return parsePilotJsonOrThrow<PlanDto>(response);
}

export async function fetchPlanAssignments(
  planId: string, baseUrl = "", offset = 0,
): Promise<ListPage<PlanAssignmentDto>> {
  return fetchListPage<PlanAssignmentDto>(`${baseUrl}/api/v1/plans/${encodeURIComponent(planId)}/assignments`, offset);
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
  idempotencyKey?: string,
): Promise<OptimizationRunDto> {
  const response = await fetch(`${baseUrl}/api/v1/optimization-runs`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken,
      ...(idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {}),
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

export interface WorklistItemDto {
  assignment_id: string;
  plan_id: string;
  order_id: string;
  order_no: string;
  order_line_id: string;
  product_code: string;
  operation_code: string;
  operation_name: string;
  sequence_no: number;
  machine_id: string;
  machine_code: string;
  machine_name: string;
  assigned_quantity: string;
  starts_at: string;
  ends_at: string;
  setup_minutes: number;
  status: string;
  requested_due_at: string;
  actual_started_at: string | null;
  actual_ended_at: string | null;
  good_quantity: string;
  scrap_quantity: string;
  downtime_minutes: number;
  energy_kwh: string | null;
}

export interface OperatorWorklistDto {
  site_id: string;
  active_plan_id: string | null;
  active_plan_name: string | null;
  active_plan_version: number | null;
  items: WorklistItemDto[];
}

export interface ExecutionActualDto {
  actual_id: string;
  assignment_id: string;
  plan_id: string;
  assignment_status: string;
  order_line_id: string;
  order_line_completed_quantity: string;
  started_at: string | null;
  ended_at: string | null;
  good_quantity: string;
  scrap_quantity: string;
  downtime_minutes: number;
  downtime_reason: string | null;
  energy_kwh: string | null;
}

export interface RecordActualPayloadDto {
  started_at?: string | null;
  ended_at: string;
  good_quantity: string;
  scrap_quantity: string;
  downtime_minutes: number;
  downtime_reason?: string | null;
  energy_kwh?: string | null;
  mark_completed: boolean;
}

export interface PauseAssignmentPayloadDto {
  paused_at?: string | null;
  good_quantity?: string;
  scrap_quantity?: string;
  downtime_minutes?: number;
  downtime_reason?: string | null;
  energy_kwh?: string | null;
}

export interface MeasuredKpiDto {
  value: number | null;
  numerator: number | null;
  denominator: number | null;
  unit: string;
  basis: string;
  unavailable_reason: string | null;
}

export interface OperationVarianceDto {
  assignment_id: string;
  order_no: string;
  product_code: string;
  operation_code: string;
  sequence_no: number;
  machine_code: string;
  assignment_status: string;
  planned_start_utc: string;
  planned_end_utc: string;
  actual_start_utc: string | null;
  actual_end_utc: string | null;
  start_delay_minutes: number | null;
  end_delay_minutes: number | null;
  planned_duration_minutes: number;
  actual_duration_minutes: number | null;
  planned_quantity: number;
  good_quantity: number;
  scrap_quantity: number;
  downtime_minutes: number;
  energy_kwh: number | null;
  adherent: boolean | null;
  has_actual: boolean;
}

export interface ExecutionDataQualityDto {
  planned_operations_count: number;
  operations_with_actuals_count: number;
  completed_operations_count: number;
  missing_actuals_count: number;
  energy_measured_count: number;
  total_downtime_minutes: number;
  warnings: string[];
}

export interface PlanVsActualReportDto {
  plan_id: string;
  plan_name: string;
  period_start_utc: string | null;
  period_end_utc: string | null;
  adherence_tolerance_minutes: number;
  schedule_adherence: MeasuredKpiDto;
  on_time_delivery: MeasuredKpiDto;
  scrap_rate: MeasuredKpiDto;
  machine_utilization: MeasuredKpiDto;
  energy_per_good_unit: MeasuredKpiDto;
  planned_makespan_minutes: number | null;
  actual_makespan_minutes: number | null;
  total_good_quantity: number;
  total_scrap_quantity: number;
  total_downtime_minutes: number;
  data_quality: ExecutionDataQualityDto;
  operations: OperationVarianceDto[];
}

export async function fetchOperatorWorklist(
  siteId: string,
  baseUrl = "",
): Promise<OperatorWorklistDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/execution/sites/${encodeURIComponent(siteId)}/worklist`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<OperatorWorklistDto>(response);
}

export async function startAssignment(
  assignmentId: string,
  csrfToken: string,
  startedAt?: string,
  baseUrl = "",
): Promise<ExecutionActualDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/execution/assignments/${encodeURIComponent(assignmentId)}/start`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(startedAt ? { started_at: startedAt } : {}),
    },
  );
  return parsePilotJsonOrThrow<ExecutionActualDto>(response);
}

export async function recordAssignmentActual(
  assignmentId: string,
  payload: RecordActualPayloadDto,
  csrfToken: string,
  baseUrl = "",
): Promise<ExecutionActualDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/execution/assignments/${encodeURIComponent(assignmentId)}/record-actual`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  return parsePilotJsonOrThrow<ExecutionActualDto>(response);
}

export async function pauseAssignment(
  assignmentId: string,
  payload: PauseAssignmentPayloadDto,
  csrfToken: string,
  baseUrl = "",
): Promise<ExecutionActualDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/execution/assignments/${encodeURIComponent(assignmentId)}/pause`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  return parsePilotJsonOrThrow<ExecutionActualDto>(response);
}

export async function fetchPlanKpiReport(
  planId: string,
  toleranceMinutes = 15,
  baseUrl = "",
): Promise<PlanVsActualReportDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/execution/plans/${encodeURIComponent(planId)}/kpi-report` +
      `?adherence_tolerance_minutes=${encodeURIComponent(String(toleranceMinutes))}`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<PlanVsActualReportDto>(response);
}

export type InventoryTxType = "receipt" | "issue" | "adjustment" | "reservation" | "release";

export interface InventoryBalanceDto {
  balance_id: string | null;
  site_id: string;
  material_id: string;
  material_code: string;
  material_name: string;
  base_uom: string;
  on_hand: string;
  reserved: string;
  available: string;
  row_version: number;
  updated_at: string | null;
}

export interface InventoryTransactionDto {
  id: string;
  site_id: string;
  material_id: string;
  material_code: string;
  material_name: string;
  base_uom: string;
  transaction_type: string;
  quantity: string;
  source_type: string;
  reference_code: string | null;
  occurred_at: string;
  created_by: string | null;
  on_hand?: string | null;
  reserved?: string | null;
  available?: string | null;
  balance_row_version?: number | null;
}

export interface InventoryTransactionCreateDto {
  material_id: string;
  transaction_type: InventoryTxType;
  quantity: string;
  reference_code?: string | null;
  expected_row_version?: number | null;
}

export interface MaterialRequirementRowDto {
  material_id: string;
  material_code: string;
  material_name: string;
  base_uom: string;
  required_quantity: string;
  on_hand: string;
  reserved: string;
  available: string;
  shortage_quantity: string;
  is_sufficient: boolean;
  contributing_orders: string[];
}

export interface MaterialRequirementsDto {
  site_id: string;
  open_order_count: number;
  total_materials_required: number;
  shortage_material_count: number;
  missing_bom_products: string[];
  rows: MaterialRequirementRowDto[];
}

export async function fetchSiteInventoryBalances(
  siteId: string,
  baseUrl = "",
): Promise<InventoryBalanceDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/inventory/sites/${encodeURIComponent(siteId)}/balances`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<InventoryBalanceDto[]>(response);
}

export async function fetchSiteInventoryTransactions(
  siteId: string,
  baseUrl = "",
): Promise<InventoryTransactionDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/inventory/sites/${encodeURIComponent(siteId)}/transactions`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<InventoryTransactionDto[]>(response);
}

export async function recordInventoryTransaction(
  siteId: string,
  payload: InventoryTransactionCreateDto,
  csrfToken: string,
  baseUrl = "",
): Promise<InventoryTransactionDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/inventory/sites/${encodeURIComponent(siteId)}/transactions`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  return parsePilotJsonOrThrow<InventoryTransactionDto>(response);
}

export async function fetchSiteMaterialRequirements(
  siteId: string,
  baseUrl = "",
): Promise<MaterialRequirementsDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/inventory/sites/${encodeURIComponent(siteId)}/requirements`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<MaterialRequirementsDto>(response);
}

export interface SiteMachineDto {
  id: string;
  company_id: string;
  site_id: string;
  code: string;
  name: string;
  machine_type: string;
  status: string;
  is_active: boolean;
}

export type CalendarEventType = "breakdown" | "maintenance" | "planned_stop" | "blocked";

export interface MachineCalendarEventDto {
  id: string;
  site_id: string;
  machine_id: string;
  machine_code: string;
  machine_name: string;
  event_type: string;
  starts_at: string;
  ends_at: string;
  reason: string | null;
}

export interface MachineCalendarEventCreateDto {
  machine_id: string;
  event_type: CalendarEventType;
  starts_at: string;
  ends_at: string;
  reason?: string | null;
}

export interface RescheduleKpiSnapshotDto {
  makespan_minutes: number;
  total_setup_minutes: number;
  total_lateness_minutes: number;
  weighted_lateness_minutes: number;
  late_orders: number;
}

export interface RescheduleOperationChangeDto {
  order_no: string;
  sequence_no: number;
  operation_code: string;
  status: string;
  old_machine_code: string;
  new_machine_code: string;
  old_start_utc: string;
  new_start_utc: string;
  old_end_utc: string;
  new_end_utc: string;
  start_shift_minutes: number;
  end_shift_minutes: number;
  remaining_minutes: number;
}

export type OperationalEventType =
  | "breakdown"
  | "maintenance"
  | "planned_stop"
  | "blocked"
  | "urgent_order"
  | "material_delay"
  | "shift_change"
  | "speed_deviation";

export type RescheduleEventSeverity = "low" | "medium" | "high" | "critical";

export interface RescheduleEventDto {
  id: string;
  company_id: string;
  site_id: string;
  machine_id: string | null;
  machine_code: string | null;
  order_id: string | null;
  order_no: string | null;
  base_plan_id: string | null;
  draft_plan_id: string | null;
  event_type: OperationalEventType;
  severity: RescheduleEventSeverity;
  status: "open" | "rescheduled" | "dismissed";
  occurred_at: string;
  ends_at: string | null;
  summary: string;
  details: Record<string, unknown>;
  created_by: string | null;
  created_at: string;
}

export interface RescheduleEventCreateDto {
  event_type: OperationalEventType;
  severity?: RescheduleEventSeverity;
  occurred_at: string;
  ends_at?: string | null;
  machine_id?: string | null;
  order_id?: string | null;
  summary: string;
  details?: Record<string, unknown>;
}

export interface RescheduleTriggerItemDto {
  trigger_type: string;
  severity: RescheduleEventSeverity;
  title: string;
  detail: string;
  recommended_event_time_utc: string;
  entity_id: string | null;
  machine_code: string | null;
  order_no: string | null;
}

export interface RescheduleTriggerReportDto {
  site_id: string;
  active_plan_id: string | null;
  as_of_utc: string;
  reschedule_recommended: boolean;
  highest_severity: RescheduleEventSeverity | null;
  triggers: RescheduleTriggerItemDto[];
}

export interface RescheduleCostImpactDto {
  late_orders_delta: number;
  total_lateness_delta_minutes: number;
  weighted_lateness_delta_minutes: number;
  setup_delta_minutes: number;
  makespan_delta_minutes: number;
  reassigned_operations_count: number;
  shifted_operations_count: number;
  added_operations_count: number;
  currency: string;
  lateness_cost_delta: number | null;
  setup_cost_delta: number | null;
  reassignment_cost: number | null;
  total_estimated_cost_delta: number | null;
  cost_basis_note: string;
}

export interface DynamicRescheduleRequestDto {
  event_time_utc: string;
  max_time_seconds: number;
  deviation_weight: number;
  draft_plan_name?: string | null;
  include_urgent_orders?: boolean;
  urgent_order_ids?: string[] | null;
  trigger_event_ids?: string[] | null;
  lateness_penalty_per_hour?: number | null;
  setup_cost_per_hour?: number | null;
  reassignment_cost_per_op?: number | null;
  currency?: string;
}

export interface RescheduleHistoryItemDto {
  run_id: string;
  created_at: string;
  requested_by: string | null;
  requested_by_name: string | null;
  solver_status: string;
  solve_time_seconds: number | null;
  event_time_utc: string | null;
  base_plan_id: string | null;
  draft_plan_id: string | null;
  draft_plan_name: string | null;
  draft_plan_version: number | null;
  draft_plan_status: string | null;
  draft_approved_by_name: string | null;
  draft_approved_at: string | null;
  include_urgent_orders: boolean;
  trigger_event_ids: string[];
  deviation_weight: number | null;
  makespan_delta: number | null;
  total_lateness_delta: number | null;
  setup_delta: number | null;
  cost_impact_summary: Record<string, unknown> | null;
}

export interface DynamicRescheduleDto {
  run_id: string;
  base_plan_id: string;
  base_plan_name: string;
  base_plan_version: number;
  draft_plan_id: string | null;
  draft_plan_name: string | null;
  draft_plan_version: number | null;
  solver_status: string;
  solve_time_seconds: number;
  event_time_utc: string;
  completed_count: number;
  in_progress_locked_count: number;
  in_progress_paused_count: number;
  reassigned_count: number;
  shifted_count: number;
  unchanged_unstarted_count: number;
  added_count: number;
  weighted_lateness_delta: number | null;
  total_lateness_delta: number | null;
  makespan_delta: number | null;
  setup_delta: number | null;
  before_kpi: RescheduleKpiSnapshotDto;
  after_kpi: RescheduleKpiSnapshotDto | null;
  cost_impact: RescheduleCostImpactDto | null;
  resolved_event_ids: string[];
  changes: RescheduleOperationChangeDto[];
}

export async function fetchSiteMachines(
  siteId: string, baseUrl = "",
): Promise<SiteMachineDto[]> {
  const url = `${baseUrl}/api/v1/machines?site_id=${encodeURIComponent(siteId)}`;
  const result: SiteMachineDto[] = [];
  let offset: number | null = 0;
  // All machines are needed for capability/shift selection. Read bounded server
  // pages; fail explicitly instead of silently losing options on an oversized site.
  for (let page = 0; offset !== null && page < 100; page++) {
    const response: ListPage<SiteMachineDto> = await fetchListPage<SiteMachineDto>(url, offset);
    result.push(...response.items);
    offset = response.nextOffset;
  }
  if (offset !== null) throw new Error("Makine listesi teknik sayfa sınırını aşıyor.");
  return result;
}

export async function fetchSiteCalendarEvents(
  siteId: string,
  baseUrl = "",
): Promise<MachineCalendarEventDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/rescheduling/sites/${encodeURIComponent(siteId)}/events`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<MachineCalendarEventDto[]>(response);
}

export async function createMachineCalendarEvent(
  siteId: string,
  payload: MachineCalendarEventCreateDto,
  csrfToken: string,
  baseUrl = "",
): Promise<MachineCalendarEventDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/rescheduling/sites/${encodeURIComponent(siteId)}/events`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  return parsePilotJsonOrThrow<MachineCalendarEventDto>(response);
}

export async function fetchRescheduleTriggers(
  siteId: string,
  baseUrl = "",
): Promise<RescheduleTriggerReportDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/rescheduling/sites/${encodeURIComponent(siteId)}/triggers`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<RescheduleTriggerReportDto>(response);
}

export async function fetchOperationalEvents(
  siteId: string,
  baseUrl = "",
): Promise<RescheduleEventDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/rescheduling/sites/${encodeURIComponent(siteId)}/operational-events`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<RescheduleEventDto[]>(response);
}

export async function createOperationalEvent(
  siteId: string,
  payload: RescheduleEventCreateDto,
  csrfToken: string,
  baseUrl = "",
): Promise<RescheduleEventDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/rescheduling/sites/${encodeURIComponent(siteId)}/operational-events`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  return parsePilotJsonOrThrow<RescheduleEventDto>(response);
}

export async function dismissOperationalEvent(
  siteId: string,
  eventId: string,
  csrfToken: string,
  baseUrl = "",
): Promise<RescheduleEventDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/rescheduling/sites/${encodeURIComponent(siteId)}/operational-events/${encodeURIComponent(eventId)}/dismiss`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
    },
  );
  return parsePilotJsonOrThrow<RescheduleEventDto>(response);
}

export async function fetchRescheduleHistory(
  siteId: string,
  baseUrl = "",
): Promise<RescheduleHistoryItemDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/rescheduling/sites/${encodeURIComponent(siteId)}/history`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<RescheduleHistoryItemDto[]>(response);
}

export async function triggerDynamicReschedule(
  siteId: string,
  payload: DynamicRescheduleRequestDto,
  csrfToken: string,
  baseUrl = "",
): Promise<DynamicRescheduleDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/rescheduling/sites/${encodeURIComponent(siteId)}/reschedule`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  return parsePilotJsonOrThrow<DynamicRescheduleDto>(response);
}

export async function fetchOrders(
  siteId: string, baseUrl = "", offset = 0,
): Promise<ListPage<OrderDto>> {
  return fetchListPage<OrderDto>(`${baseUrl}/api/v1/orders?site_id=${encodeURIComponent(siteId)}&schedulable=true`, offset);
}

export async function fetchPlanSchedule(
  planId: string,
  baseUrl = "",
): Promise<PlanScheduleDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/plans/${encodeURIComponent(planId)}/schedule`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<PlanScheduleDto>(response);
}

export async function fetchPlanComparison(
  planId: string,
  baselinePlanId: string | null = null,
  baseUrl = "",
): Promise<PlanComparisonDto> {
  const query = baselinePlanId ? `?baseline_plan_id=${encodeURIComponent(baselinePlanId)}` : "";
  const response = await fetch(
    `${baseUrl}/api/v1/plans/${encodeURIComponent(planId)}/compare${query}`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<PlanComparisonDto>(response);
}

export async function restorePlanAsDraft(
  planId: string,
  csrfToken: string,
  baseUrl = "",
  planName: string | null = null,
): Promise<PlanDto> {
  const body = planName && planName.trim().length > 0 ? { plan_name: planName.trim() } : undefined;
  const response = await fetch(
    `${baseUrl}/api/v1/plans/${encodeURIComponent(planId)}/restore-draft`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(body ?? {}),
    },
  );
  return parsePilotJsonOrThrow<PlanDto>(response);
}

export function getPlanCsvExportUrl(planId: string, baseUrl = ""): string {
  return `${baseUrl}/api/v1/plans/${encodeURIComponent(planId)}/export.csv`;
}

// --- Phase 7: ML Duration Readiness, Drift & Prediction ---

export interface DataReadinessDto {
  ready: boolean;
  total_records: number;
  usable_records: number;
  missing_timestamp_count: number;
  invalid_duration_count: number;
  missing_rate_count: number;
  missing_pattern_count?: number;
  missing_width_count?: number;
  distinct_machines: number;
  distinct_products: number;
  span_days: number;
  blocking_reasons: string[];
}

export interface ErrorMetricsDto {
  sample_count: number;
  mae_minutes: number;
  rmse_minutes: number;
  bias_minutes: number;
}

export interface DriftSummaryDto {
  status: "healthy" | "warning" | "drift_detected" | "insufficient_data";
  recent_sample_count: number;
  validation_mae_minutes: number | null;
  recent_mae_minutes: number | null;
  mae_ratio: number | null;
  mean_bias_minutes: number | null;
  evaluation_window?: "holdout_test" | "post_training" | "insufficient_data";
}

export interface DurationModelEvaluationDto {
  model_version: string;
  ready: boolean;
  model_beats_baseline: boolean;
  recommended_mode: "ml_duration_model" | "standard_rates";
  readiness: DataReadinessDto;
  train_count: number;
  validation_count: number;
  test_count: number;
  baseline_test_metrics: ErrorMetricsDto | null;
  ml_test_metrics: ErrorMetricsDto | null;
  mae_improvement_ratio: number | null;
  uncertainty_half_width_minutes: number | null;
  drift: DriftSummaryDto;
  feature_names?: string[];
  active_model_id?: string | null;
  active_model_version?: string | null;
}

export interface MlModelVersionDto {
  id: string;
  site_id: string;
  model_type: string;
  algorithm: string;
  version_no: number;
  version_tag: string;
  status: "candidate" | "active" | "archived" | "rejected";
  model_beats_baseline: boolean;
  feature_names: string[];
  train_count: number;
  validation_count: number;
  test_count: number;
  baseline_test_metrics: ErrorMetricsDto | null;
  ml_test_metrics: ErrorMetricsDto | null;
  mae_improvement_ratio: number | null;
  uncertainty_half_width_minutes: number | null;
  validation_mae_minutes: number | null;
  drift: DriftSummaryDto;
  trained_by: string | null;
  trained_by_name: string | null;
  trained_at: string;
  promoted_by: string | null;
  promoted_by_name: string | null;
  promoted_at: string | null;
}

export interface DurationPredictionRequestDto {
  machine_id: string;
  product_id: string;
  operation_id: string;
  quantity: string;
  planned_start_utc: string;
  setup_minutes: number;
  min_samples: number;
}

export interface DurationPredictionDto {
  source: "ml_ridge_v1" | "standard_rate_fallback";
  point_minutes: number;
  lower_minutes: number;
  upper_minutes: number;
  standard_baseline_minutes: number;
  fallback_reason: string | null;
  model_version: string;
  recommended_mode: "ml_duration_model" | "standard_rates";
}

export interface MlOptionMachineDto {
  id: string;
  code: string;
  name: string;
}

export interface MlOptionProductDto {
  id: string;
  code: string;
  name: string;
  base_uom: string;
}

export interface MlOptionOperationDto {
  id: string;
  code: string;
  name: string;
}

export interface MlCapabilityOptionDto {
  machine_id: string;
  product_id: string | null;
  operation_id: string;
  rate_per_hour: number;
  setup_time_minutes: number;
}

export interface SiteMlPredictionOptionsDto {
  machines: MlOptionMachineDto[];
  products: MlOptionProductDto[];
  operations: MlOptionOperationDto[];
  capabilities: MlCapabilityOptionDto[];
}

export async function fetchMlDurationReadiness(
  siteId: string,
  minSamples = 30,
  baseUrl = "",
): Promise<DurationModelEvaluationDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/ml/sites/${encodeURIComponent(siteId)}/duration-readiness?min_samples=${encodeURIComponent(String(minSamples))}`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<DurationModelEvaluationDto>(response);
}

export async function fetchMlPredictionOptions(
  siteId: string,
  baseUrl = "",
): Promise<SiteMlPredictionOptionsDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/ml/sites/${encodeURIComponent(siteId)}/prediction-options`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<SiteMlPredictionOptionsDto>(response);
}

export async function predictOperationDuration(
  siteId: string,
  payload: DurationPredictionRequestDto,
  csrfToken: string,
  baseUrl = "",
): Promise<DurationPredictionDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/ml/sites/${encodeURIComponent(siteId)}/predict-duration`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  return parsePilotJsonOrThrow<DurationPredictionDto>(response);
}

export async function fetchMlModels(
  siteId: string,
  baseUrl = "",
): Promise<MlModelVersionDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/ml/sites/${encodeURIComponent(siteId)}/models`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<MlModelVersionDto[]>(response);
}

export async function trainMlModel(
  siteId: string,
  payload: { min_samples?: number; min_improvement_ratio?: number },
  csrfToken: string,
  baseUrl = "",
): Promise<MlModelVersionDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/ml/sites/${encodeURIComponent(siteId)}/models/train`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  return parsePilotJsonOrThrow<MlModelVersionDto>(response);
}

export async function promoteMlModel(
  siteId: string,
  modelId: string,
  csrfToken: string,
  baseUrl = "",
): Promise<MlModelVersionDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/ml/sites/${encodeURIComponent(siteId)}/models/${encodeURIComponent(modelId)}/promote`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
    },
  );
  return parsePilotJsonOrThrow<MlModelVersionDto>(response);
}

export async function archiveMlModel(
  siteId: string,
  modelId: string,
  csrfToken: string,
  baseUrl = "",
): Promise<MlModelVersionDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/ml/sites/${encodeURIComponent(siteId)}/models/${encodeURIComponent(modelId)}/archive`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
    },
  );
  return parsePilotJsonOrThrow<MlModelVersionDto>(response);
}

// --- Phase 8: Read-Only OT Telemetry & ERP/MES Reconciliation ---

export type TelemetryFreshnessStatus = "fresh" | "stale" | "bad_quality" | "no_telemetry";

export interface MachineFreshnessDto {
  machine_id: string;
  machine_code: string;
  machine_name: string;
  freshness_status: TelemetryFreshnessStatus;
  last_seen_at: string | null;
  age_minutes: number | null;
  last_quality_code: string | null;
  last_event_type: string | null;
}

export interface MachineEventDto {
  id: string;
  site_id: string;
  machine_id: string;
  machine_code: string;
  event_type: string;
  event_value: string | null;
  unit: string | null;
  occurred_at: string;
  source_type: string;
  quality_code: string;
}

export interface TelemetryEventInputDto {
  machine_code: string;
  event_type: string;
  occurred_at: string;
  source_type: string;
  quality_code: string;
  event_value?: string | null;
  unit?: string | null;
  raw_payload?: Record<string, unknown> | null;
  gateway_id?: string | null;
  sequence_no?: number | null;
}

export interface SiteIntegrationHealthDto {
  site_id: string;
  protocol_mode: string;
  mqtt_topic_template: string;
  supported_sources: string[];
  stale_after_minutes: number;
  total_machines: number;
  fresh_count: number;
  stale_count: number;
  bad_quality_count: number;
  no_telemetry_count: number;
}

export interface RejectedTelemetryItemDto {
  index: number;
  machine_code: string;
  reasons: string[];
}

export interface TelemetryBatchIngestDto {
  site_id: string;
  received_count: number;
  accepted_count: number;
  duplicate_count: number;
  rejected_count: number;
  rejected: RejectedTelemetryItemDto[];
}

export interface ExternalOrderItemDto {
  order_no: string;
  product_code: string;
  quantity: string | number;
  requested_due_at_utc: string;
  status: string;
}

export interface ExternalStockItemDto {
  material_code: string;
  on_hand: string | number;
}

export interface ReconciliationDiffDto {
  entity_key: string;
  diff_type: string;
  field: string | null;
  external_value: string | null;
  app_value: string | null;
  detail: string;
}

export interface ReconciliationReportDto {
  domain: "orders" | "inventory";
  external_count: number;
  app_count: number;
  matched_count: number;
  mismatch_count: number;
  missing_in_app_count: number;
  missing_in_external_count: number;
  diffs: ReconciliationDiffDto[];
}

export async function fetchTelemetryFreshness(
  siteId: string,
  staleAfterMinutes = 15,
  baseUrl = "",
): Promise<MachineFreshnessDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/integrations/sites/${encodeURIComponent(siteId)}/telemetry/freshness?stale_after_minutes=${encodeURIComponent(String(staleAfterMinutes))}`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<MachineFreshnessDto[]>(response);
}

export async function fetchIntegrationHealth(
  siteId: string,
  staleAfterMinutes = 15,
  baseUrl = "",
): Promise<SiteIntegrationHealthDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/integrations/sites/${encodeURIComponent(siteId)}/health?stale_after_minutes=${encodeURIComponent(String(staleAfterMinutes))}`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<SiteIntegrationHealthDto>(response);
}

export async function fetchTelemetryEvents(
  siteId: string,
  options?: { machineId?: string; qualityCode?: string; limit?: number },
  baseUrl = "",
): Promise<MachineEventDto[]> {
  const params = new URLSearchParams();
  if (options?.machineId) {
    params.set("machine_id", options.machineId);
  }
  if (options?.qualityCode) {
    params.set("quality_code", options.qualityCode);
  }
  if (options?.limit !== undefined) {
    params.set("limit", String(options.limit));
  }
  const qs = params.toString();
  const suffix = qs ? `?${qs}` : "";
  const response = await fetch(
    `${baseUrl}/api/v1/integrations/sites/${encodeURIComponent(siteId)}/telemetry/events${suffix}`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<MachineEventDto[]>(response);
}

export async function ingestTelemetryBatch(
  siteId: string,
  events: TelemetryEventInputDto[],
  csrfToken: string,
  baseUrl = "",
): Promise<TelemetryBatchIngestDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/integrations/sites/${encodeURIComponent(siteId)}/telemetry/batch`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify({ events }),
    },
  );
  return parsePilotJsonOrThrow<TelemetryBatchIngestDto>(response);
}

export async function reconcileExternalOrders(
  siteId: string,
  externalOrders: ExternalOrderItemDto[],
  dueToleranceMinutes: number,
  csrfToken: string,
  baseUrl = "",
): Promise<ReconciliationReportDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/integrations/sites/${encodeURIComponent(siteId)}/reconcile/orders`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify({
        external_orders: externalOrders,
        due_tolerance_minutes: dueToleranceMinutes,
      }),
    },
  );
  return parsePilotJsonOrThrow<ReconciliationReportDto>(response);
}

export async function reconcileExternalInventory(
  siteId: string,
  externalStocks: ExternalStockItemDto[],
  tolerance: string,
  csrfToken: string,
  baseUrl = "",
): Promise<ReconciliationReportDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/integrations/sites/${encodeURIComponent(siteId)}/reconcile/inventory`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify({
        external_stocks: externalStocks,
        tolerance,
      }),
    },
  );
  return parsePilotJsonOrThrow<ReconciliationReportDto>(response);
}

// --- Phase 10: Operational SLO Metrics & Audit Logs ---

export interface LatencySummaryDto {
  sample_count: number;
  p50_ms: number | null;
  p95_ms: number | null;
  p99_ms: number | null;
  max_ms: number | null;
}

export interface OptimizationStatsDto {
  total_runs: number;
  by_status: Record<string, number>;
  completed_runtime_p50_seconds: number | null;
  completed_runtime_p95_seconds: number | null;
}

export interface SloTargetsDto {
  standard_read_p95_ms: number;
  standard_write_p95_ms: number;
  solver_submission_ms: number;
}

export interface OperationalAlertDto {
  code: string;
  severity: "warning" | "critical";
  title: string;
  detail: string;
  metric_value?: number | null;
  threshold_value?: number | null;
}

export interface RecentErrorDto {
  timestamp_utc: string;
  request_id: string;
  method: string;
  route_template: string;
  status_code: number;
}

export interface SecurityPostureCheckDto {
  key: string;
  status: "pass" | "warn" | "fail";
  summary: string;
}

export interface SecurityPostureDto {
  app_env: string;
  overall_status: "pass" | "warn" | "fail";
  checks: SecurityPostureCheckDto[];
}

export interface OpsMetricsDto {
  company_id: string;
  uptime_seconds: number;
  http_total_requests: number;
  http_error_4xx: number;
  http_error_5xx: number;
  read_latency: LatencySummaryDto;
  write_latency: LatencySummaryDto;
  active_site_count: number;
  active_session_count: number;
  optimization_runs: OptimizationStatsDto;
  slo_targets: SloTargetsDto;
  stale_running_runs_count?: number;
  alerts?: OperationalAlertDto[];
  recent_errors?: RecentErrorDto[];
  security_posture?: SecurityPostureDto;
}

export interface ReclaimStaleRunsDto {
  reclaimed_count: number;
  runs: Array<{
    run_id: string;
    site_id: string;
    new_status: string;
    attempt_count: number;
    max_attempts: number;
  }>;
}

export type PilotFeedbackCategory =
  | "plan_review"
  | "operator_feedback"
  | "uat_check"
  | "data_quality"
  | "usability"
  | "incident";

export type PilotFeedbackOutcome = "approved" | "needs_adjustment" | "blocked" | "note";

export interface PilotFeedbackDto {
  id: string;
  site_id: string;
  plan_id: string | null;
  author_user_id: string;
  author_name: string | null;
  author_role: string;
  category: PilotFeedbackCategory;
  workflow_area: string;
  outcome: PilotFeedbackOutcome;
  rating: number | null;
  summary: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface PilotFeedbackCreateDto {
  site_id: string;
  plan_id?: string | null;
  category: PilotFeedbackCategory;
  workflow_area: string;
  outcome: PilotFeedbackOutcome;
  rating?: number | null;
  summary: string;
  details?: Record<string, unknown>;
}

export type KpiPeriodType = "baseline" | "pilot";
export type KpiDataSource = "measured_factory" | "synthetic_demo";

export interface PilotKpiSnapshotDto {
  id: string;
  site_id: string;
  label: string;
  period_type: KpiPeriodType;
  data_source: KpiDataSource;
  period_start: string;
  period_end: string;
  measurement_method: string;
  on_time_delivery_ratio: string | null;
  machine_utilization_ratio: string | null;
  makespan_minutes: number | null;
  overtime_minutes: number | null;
  schedule_adherence_ratio: string | null;
  scrap_rate_ratio: string | null;
  energy_per_unit_kwh: string | null;
  data_quality_notes: string | null;
  recorded_by: string;
  created_at: string;
}

export interface PilotKpiSnapshotCreateDto {
  site_id: string;
  label: string;
  period_type: KpiPeriodType;
  data_source: KpiDataSource;
  period_start: string;
  period_end: string;
  measurement_method: string;
  on_time_delivery_ratio?: number | null;
  machine_utilization_ratio?: number | null;
  makespan_minutes?: number | null;
  overtime_minutes?: number | null;
  schedule_adherence_ratio?: number | null;
  scrap_rate_ratio?: number | null;
  energy_per_unit_kwh?: number | null;
  data_quality_notes?: string | null;
}

export interface PilotKpiEvaluationDto {
  site_id: string;
  baseline: PilotKpiSnapshotDto | null;
  pilot: PilotKpiSnapshotDto | null;
  snapshots: PilotKpiSnapshotDto[];
  deltas: {
    on_time_delivery_delta: number | null;
    machine_utilization_delta: number | null;
    makespan_minutes_delta: number | null;
    overtime_minutes_delta: number | null;
    schedule_adherence_delta: number | null;
    scrap_rate_delta: number | null;
    energy_per_unit_kwh_delta: number | null;
  };
  is_real_factory_evaluated: boolean;
  warnings: string[];
}

export interface PilotGovernanceDto {
  site_id: string;
  advisory_mode_enforced: boolean;
  auto_activation_disabled: boolean;
  self_approval_forbidden: boolean;
  draft_plans_count: number;
  approved_plans_count: number;
  active_plans_count: number;
  feedback_count: number;
  uat_approved_count: number;
  uat_blocked_count: number;
  has_measured_baseline: boolean;
  has_measured_pilot: boolean;
  exit_blockers: string[];
}

export interface AuditLogDto {
  id: number;
  company_id: string;
  user_id: string | null;
  entity_type: string;
  entity_id: string | null;
  action: string;
  old_values: Record<string, unknown> | null;
  new_values: Record<string, unknown> | null;
  created_at: string;
}

export async function fetchOpsMetrics(baseUrl = ""): Promise<OpsMetricsDto> {
  const response = await fetch(`${baseUrl}/api/v1/ops/metrics`, {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  return parsePilotJsonOrThrow<OpsMetricsDto>(response);
}

export async function reclaimStaleRuns(
  csrfToken: string,
  staleAfterSeconds = 900,
  baseUrl = "",
): Promise<ReclaimStaleRunsDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/ops/reclaim-stale-runs?stale_after_seconds=${encodeURIComponent(String(staleAfterSeconds))}`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
    },
  );
  return parsePilotJsonOrThrow<ReclaimStaleRunsDto>(response);
}

export async function fetchPilotGovernance(
  siteId: string,
  baseUrl = "",
): Promise<PilotGovernanceDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/ops/pilot/governance?site_id=${encodeURIComponent(siteId)}`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<PilotGovernanceDto>(response);
}

export async function fetchPilotFeedback(
  siteId: string,
  limit = 50,
  baseUrl = "",
): Promise<PilotFeedbackDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/ops/pilot/feedback?site_id=${encodeURIComponent(siteId)}&limit=${encodeURIComponent(String(limit))}`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<PilotFeedbackDto[]>(response);
}

export async function createPilotFeedback(
  payload: PilotFeedbackCreateDto,
  csrfToken: string,
  baseUrl = "",
): Promise<PilotFeedbackDto> {
  const response = await fetch(`${baseUrl}/api/v1/ops/pilot/feedback`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken,
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
  });
  return parsePilotJsonOrThrow<PilotFeedbackDto>(response);
}

export async function fetchPilotKpiEvaluation(
  siteId: string,
  baseUrl = "",
): Promise<PilotKpiEvaluationDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/ops/pilot/kpi-evaluation?site_id=${encodeURIComponent(siteId)}`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<PilotKpiEvaluationDto>(response);
}

export async function createPilotKpiSnapshot(
  payload: PilotKpiSnapshotCreateDto,
  csrfToken: string,
  baseUrl = "",
): Promise<PilotKpiSnapshotDto> {
  const response = await fetch(`${baseUrl}/api/v1/ops/pilot/kpi-snapshots`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken,
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
  });
  return parsePilotJsonOrThrow<PilotKpiSnapshotDto>(response);
}

export async function fetchAuditLogs(
  limit = 50,
  offset = 0,
  baseUrl = "",
): Promise<AuditLogDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/audit-logs?limit=${encodeURIComponent(String(limit))}&offset=${encodeURIComponent(String(offset))}`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<AuditLogDto[]>(response);
}

// --- Phases 2 & 3: Master Data, Shifts, Routing & Orders Overview ---

export interface ProductFamilyDto {
  id: string;
  company_id: string;
  name: string;
  description: string | null;
}

export interface ProductDto {
  id: string;
  company_id: string;
  family_id: string | null;
  code: string;
  name: string;
  base_uom: string;
  width_mm: string | null;
  length_mm: string | null;
  pattern_code: string | null;
  color_code: string | null;
  is_active: boolean;
}

export interface OperationDto {
  id: string;
  company_id: string;
  code: string;
  name: string;
  description: string | null;
}

export interface MachineCapabilityDto {
  id: string;
  machine_id: string;
  machine_code: string;
  machine_name: string;
  product_id: string | null;
  product_code: string | null;
  product_name: string | null;
  operation_id: string | null;
  operation_code: string | null;
  operation_name: string | null;
  rate_per_hour: string;
  rate_uom: string;
  setup_time_minutes: number;
  efficiency_factor: string;
  valid_from: string | null;
  valid_to: string | null;
}

export interface ShiftDto {
  id: string;
  site_id: string;
  name: string;
  start_time: string;
  end_time: string;
  crosses_midnight: boolean;
}

export interface MachineShiftDto {
  machine_id: string;
  machine_code: string;
  shift_id: string;
  shift_name: string;
  weekday: number;
  start_time: string;
  end_time: string;
  crosses_midnight: boolean;
}

export interface HolidayDto {
  site_id: string;
  day: string;
}

export interface ProductOperationDto {
  id: string;
  product_id: string;
  operation_id: string;
  operation_code: string;
  operation_name: string;
  sequence_no: number;
  machine_group_code: string | null;
  standard_rate_per_hour: string | null;
  rate_uom: string | null;
  fixed_setup_minutes: number;
  min_wait_minutes: number;
}

export interface OrderLineOverviewDto {
  id: string;
  line_no: number;
  product_id: string;
  product_code: string;
  product_name: string;
  base_uom: string;
  quantity: string;
  completed_quantity: string;
  remaining_quantity: string;
  special_instructions: string | null;
  routing_steps: Array<{
    sequence_no: number;
    operation_code: string;
    operation_name: string;
    machine_group_code: string | null;
    fixed_setup_minutes: number;
    min_wait_minutes: number;
    compatible_machine_codes: string[];
  }>;
  compatible_machines: string[];
  bom_materials: Array<{
    material_code: string;
    material_name: string;
    base_uom: string;
    quantity_per_base_unit: string;
    scrap_factor: string;
  }>;
  compatibility_warnings: string[];
}

export interface OrderOverviewDto {
  id: string;
  site_id: string;
  order_no: string;
  customer_name: string;
  order_date: string;
  requested_due_at: string;
  priority: number;
  status: string;
  row_version: number;
  lines: OrderLineOverviewDto[];
  change_history: Array<{
    id: number;
    action: string;
    user_id: string | null;
    old_values: Record<string, unknown> | null;
    new_values: Record<string, unknown> | null;
    created_at: string;
  }>;
}

export async function fetchProductFamilies(baseUrl = ""): Promise<ProductFamilyDto[]> {
  const response = await fetch(`${baseUrl}/api/v1/master-data/product-families`, {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  return parsePilotJsonOrThrow<ProductFamilyDto[]>(response);
}

export async function createProductFamily(
  payload: { name: string; description?: string | null },
  csrfToken: string,
  baseUrl = "",
): Promise<ProductFamilyDto> {
  const response = await fetch(`${baseUrl}/api/v1/master-data/product-families`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken,
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
  });
  return parsePilotJsonOrThrow<ProductFamilyDto>(response);
}

export async function fetchProducts(baseUrl = ""): Promise<ProductDto[]> {
  const response = await fetch(`${baseUrl}/api/v1/master-data/products`, {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  return parsePilotJsonOrThrow<ProductDto[]>(response);
}

export async function createProduct(
  payload: {
    code: string;
    name: string;
    base_uom: string;
    family_id?: string | null;
    pattern_code?: string | null;
    color_code?: string | null;
  },
  csrfToken: string,
  baseUrl = "",
): Promise<ProductDto> {
  const response = await fetch(`${baseUrl}/api/v1/master-data/products`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken,
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
  });
  return parsePilotJsonOrThrow<ProductDto>(response);
}

export async function fetchOperations(baseUrl = ""): Promise<OperationDto[]> {
  const response = await fetch(`${baseUrl}/api/v1/master-data/operations`, {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  return parsePilotJsonOrThrow<OperationDto[]>(response);
}

export async function createOperation(
  payload: { code: string; name: string; description?: string | null },
  csrfToken: string,
  baseUrl = "",
): Promise<OperationDto> {
  const response = await fetch(`${baseUrl}/api/v1/master-data/operations`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken,
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
  });
  return parsePilotJsonOrThrow<OperationDto>(response);
}

export async function createMachine(
  payload: {
    site_id: string;
    code: string;
    name: string;
    machine_type: string;
    capacity_per_hour?: number | null;
    capacity_uom?: string | null;
  },
  csrfToken: string,
  baseUrl = "",
): Promise<SiteMachineDto> {
  const response = await fetch(`${baseUrl}/api/v1/machines`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken,
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
  });
  return parsePilotJsonOrThrow<SiteMachineDto>(response);
}

export async function fetchSiteCapabilities(
  siteId: string,
  baseUrl = "",
): Promise<MachineCapabilityDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/master-data/sites/${encodeURIComponent(siteId)}/capabilities`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<MachineCapabilityDto[]>(response);
}

export async function createSiteCapability(
  siteId: string,
  payload: {
    machine_id: string;
    product_id?: string | null;
    operation_id?: string | null;
    rate_per_hour: number;
    rate_uom: string;
    setup_time_minutes?: number;
  },
  csrfToken: string,
  baseUrl = "",
): Promise<MachineCapabilityDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/master-data/sites/${encodeURIComponent(siteId)}/capabilities`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  return parsePilotJsonOrThrow<MachineCapabilityDto>(response);
}

export async function fetchSiteShifts(siteId: string, baseUrl = ""): Promise<ShiftDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/master-data/sites/${encodeURIComponent(siteId)}/shifts`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<ShiftDto[]>(response);
}

export async function createSiteShift(
  siteId: string,
  payload: { name: string; start_time: string; end_time: string; crosses_midnight: boolean },
  csrfToken: string,
  baseUrl = "",
): Promise<ShiftDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/master-data/sites/${encodeURIComponent(siteId)}/shifts`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  return parsePilotJsonOrThrow<ShiftDto>(response);
}

export async function fetchSiteMachineShifts(
  siteId: string,
  baseUrl = "",
): Promise<MachineShiftDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/master-data/sites/${encodeURIComponent(siteId)}/machine-shifts`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<MachineShiftDto[]>(response);
}

export async function assignMachineShift(
  siteId: string,
  payload: { machine_id: string; shift_id: string; weekday: number },
  csrfToken: string,
  baseUrl = "",
): Promise<MachineShiftDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/master-data/sites/${encodeURIComponent(siteId)}/machine-shifts`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  return parsePilotJsonOrThrow<MachineShiftDto>(response);
}

export async function fetchSiteHolidays(siteId: string, baseUrl = ""): Promise<HolidayDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/master-data/sites/${encodeURIComponent(siteId)}/holidays`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<HolidayDto[]>(response);
}

export async function createSiteHoliday(
  siteId: string,
  day: string,
  csrfToken: string,
  baseUrl = "",
): Promise<HolidayDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/master-data/sites/${encodeURIComponent(siteId)}/holidays`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify({ day }),
    },
  );
  return parsePilotJsonOrThrow<HolidayDto>(response);
}

export async function fetchProductOperations(
  productId: string,
  baseUrl = "",
): Promise<ProductOperationDto[]> {
  const response = await fetch(
    `${baseUrl}/api/v1/master-data/products/${encodeURIComponent(productId)}/operations`,
    {
      method: "GET",
      credentials: "include",
      headers: { Accept: "application/json" },
    },
  );
  return parsePilotJsonOrThrow<ProductOperationDto[]>(response);
}

export async function createProductOperation(
  productId: string,
  payload: {
    operation_id: string;
    sequence_no: number;
    machine_group_code?: string | null;
    fixed_setup_minutes?: number;
    min_wait_minutes?: number;
  },
  csrfToken: string,
  baseUrl = "",
): Promise<ProductOperationDto> {
  const response = await fetch(
    `${baseUrl}/api/v1/master-data/products/${encodeURIComponent(productId)}/operations`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  return parsePilotJsonOrThrow<ProductOperationDto>(response);
}

export async function createOrder(
  payload: {
    site_id: string;
    order_no: string;
    customer_name: string;
    order_date: string;
    requested_due_at: string;
    priority: number;
  },
  csrfToken: string,
  baseUrl = "",
): Promise<OrderDto> {
  const response = await fetch(`${baseUrl}/api/v1/orders`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken,
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
  });
  return parsePilotJsonOrThrow<OrderDto>(response);
}

export async function createOrderLine(
  orderId: string,
  payload: {
    line_no: number;
    product_id: string;
    quantity: number;
    completed_quantity?: number;
    special_instructions?: string | null;
  },
  csrfToken: string,
  baseUrl = "",
): Promise<void> {
  const response = await fetch(
    `${baseUrl}/api/v1/master-data/orders/${encodeURIComponent(orderId)}/lines`,
    {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrfToken,
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    },
  );
  await parsePilotJsonOrThrow<unknown>(response);
}

export async function fetchSiteOrdersOverview(
  siteId: string, baseUrl = "", offset = 0,
): Promise<ListPage<OrderOverviewDto>> {
  return fetchListPage<OrderOverviewDto>(
    `${baseUrl}/api/v1/master-data/sites/${encodeURIComponent(siteId)}/orders-overview`, offset,
  );
}
