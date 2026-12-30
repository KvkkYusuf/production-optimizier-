export interface ValidationIssueDto {
  severity: "error" | "warning";
  file_name: string;
  row_number: number | null;
  field: string | null;
  code: string;
  message: string;
}

export interface MachineInfoDto {
  machine_code: string;
  machine_group: string;
}

export interface DowntimeDto {
  machine_code: string;
  event_type: string;
  starts_at_utc: string;
  ends_at_utc: string;
  reason: string;
}

export interface MachineKpiDto {
  machine_code: string;
  operation_count: number;
  processing_minutes: number;
  setup_minutes: number;
  available_minutes: number;
  utilization_rate: number;
}

export interface PlanKpiDto {
  algorithm: string;
  status: string;
  is_demo_data: boolean;
  total_orders: number;
  on_time_orders: number;
  late_orders: number;
  on_time_delivery_rate: number;
  total_lateness_minutes: number;
  weighted_lateness_minutes: number;
  total_setup_minutes: number;
  total_processing_minutes: number;
  makespan_minutes: number;
  machine_utilization_rate: number;
  per_machine: MachineKpiDto[];
  unavailable_kpis: string[];
}

export interface MetricDeltaDto {
  baseline: number;
  optimized: number;
  delta: number;
  improvement_pct: number | null;
}

export interface ComparisonDeltasDto {
  weighted_lateness: MetricDeltaDto;
  total_lateness: MetricDeltaDto;
  setup_minutes: MetricDeltaDto;
  makespan_minutes: MetricDeltaDto;
  on_time_delivery_rate: MetricDeltaDto;
  machine_utilization_rate: MetricDeltaDto;
}

export interface ScheduledOperationDto {
  order_no: string;
  product_code: string;
  pattern_code: string;
  color_code: string;
  quantity: number;
  uom: string;
  priority: number;
  sequence_no: number;
  operation_code: string;
  machine_group: string;
  machine_code: string;
  setup_start_minute: number;
  setup_end_minute: number;
  start_minute: number;
  end_minute: number;
  setup_start_utc: string;
  start_utc: string;
  end_utc: string;
  setup_minutes: number;
  processing_minutes: number;
  requested_due_at_utc: string;
  is_late: boolean;
  lateness_minutes: number;
}

export interface OrderSummaryDto {
  order_no: string;
  product_code: string;
  priority: number;
  requested_due_at_utc: string;
  completed_at_utc: string;
  lateness_minutes: number;
  weighted_lateness_minutes: number;
}

export interface SchedulePlanDto {
  algorithm: string;
  status: string;
  is_draft: boolean;
  is_demo_data: boolean;
  plan_start_utc: string;
  site_timezone: string;
  operations: ScheduledOperationDto[];
  order_summaries: OrderSummaryDto[];
}

export interface DemoDatasetSummaryResponse {
  is_demo_data: boolean;
  data_disclaimer: string;
  site_timezone: string;
  plan_start_utc: string;
  product_count: number;
  machine_count: number;
  order_count: number;
  machines: MachineInfoDto[];
  downtimes: DowntimeDto[];
  warnings: ValidationIssueDto[];
}

export interface DemoCompareRequest {
  max_time_seconds: number;
  include_downtime: boolean;
}

export interface DemoCompareResponse {
  is_demo_data: boolean;
  data_disclaimer: string;
  plan_start_utc: string;
  site_timezone: string;
  include_downtime: boolean;
  optimized_status: string;
  solver_status?: string | null;
  solution_source?: string;
  solve_time_seconds: number;
  constraints_applied: string[];
  warnings: ValidationIssueDto[];
  machines: MachineInfoDto[];
  downtimes: DowntimeDto[];
  baseline_kpi: PlanKpiDto;
  optimized_kpi: PlanKpiDto | null;
  deltas: ComparisonDeltasDto | null;
  baseline_plan: SchedulePlanDto;
  optimized_plan: SchedulePlanDto | null;
}

export interface DemoRescheduleRequest {
  max_time_seconds: number;
  deviation_weight: number;
}

export type OperationChangeStatus =
  | "completed"
  | "in_progress_locked"
  | "in_progress_paused"
  | "unchanged"
  | "shifted"
  | "reassigned"
  | "added";

export interface OperationChangeDto {
  order_no: string;
  sequence_no: number;
  operation_code: string;
  status: OperationChangeStatus;
  old_machine_code: string;
  new_machine_code: string;
  old_start_utc: string;
  new_start_utc: string;
  old_end_utc: string;
  new_end_utc: string;
  start_shift_minutes: number;
  end_shift_minutes: number;
}

export interface RescheduleSummaryDto {
  completed_count: number;
  in_progress_locked_count: number;
  in_progress_paused_count: number;
  reassigned_count: number;
  shifted_count: number;
  unchanged_unstarted_count: number;
  weighted_lateness_delta: number | null;
  total_lateness_delta: number | null;
  makespan_delta: number | null;
  setup_delta: number | null;
}

export interface DemoRescheduleResponse {
  is_demo_data: boolean;
  data_disclaimer: string;
  plan_start_utc: string;
  site_timezone: string;
  event_time_utc: string;
  status: string;
  solve_time_seconds: number;
  downtimes_applied: DowntimeDto[];
  machines: MachineInfoDto[];
  warnings: ValidationIssueDto[];
  summary: RescheduleSummaryDto;
  original_kpi: PlanKpiDto;
  rescheduled_kpi: PlanKpiDto | null;
  changes: OperationChangeDto[];
  original_plan: SchedulePlanDto;
  rescheduled_plan: SchedulePlanDto | null;
}
