import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type {
  AuditLogDto,
  DurationModelEvaluationDto,
  DurationPredictionDto,
  LoginResponseDto,
  MachineEventDto,
  MachineFreshnessDto,
  MlModelVersionDto,
  OpsMetricsDto,
  OptimizationRunDto,
  OrderDto,
  PlanComparisonDto,
  PlanDto,
  PlanScheduleDto,
  ReconciliationReportDto,
  SiteDto,
  SiteMlPredictionOptionsDto,
  TelemetryBatchIngestDto,
} from "../../api/pilotClient";
import { PilotWorkspace } from "./PilotWorkspace";

const SITE_A1: SiteDto = {
  id: "11111111-1111-1111-1111-111111111111",
  company_id: "comp-a",
  name: "Gaziantep Tesis 1",
  timezone: "Europe/Istanbul",
};

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("PilotWorkspace", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("prompts login when unauthenticated, then loads sites and plans", async () => {
    const loginPayload: LoginResponseDto = {
      user: {
        user_id: "u-planner",
        company_id: "comp-a",
        email: "planner@a.example",
        full_name: "Ahmet Planlamacı",
        role: "planner",
        site_ids: [SITE_A1.id],
        permissions: ["sites:read", "plans:read", "plans:create", "imports:execute"],
      },
      csrf_token: "csrf-planner-tok",
      expires_at: "2026-12-17T08:00:00Z",
    };

    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async (input, init) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.endsWith("/api/v1/me")) {
          return makeJsonResponse({ detail: "Authentication required" }, 401);
        }
        if (url.endsWith("/api/v1/auth/login") && init?.method === "POST") {
          return makeJsonResponse(loginPayload, 200);
        }
        if (url.endsWith("/api/v1/sites")) {
          return makeJsonResponse([SITE_A1], 200);
        }
        if (url.includes("/api/v1/plans")) {
          return makeJsonResponse([], 200);
        }
        if (url.includes("/api/v1/optimization-runs")) {
          return makeJsonResponse([], 200);
        }
        return makeJsonResponse({ detail: "Unexpected" }, 500);
      });

    render(<PilotWorkspace />);

    await waitFor(() => {
      expect(screen.getByText("Pilot Hesabı ile Giriş Yap")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("E-posta"), {
      target: { value: "planner@a.example" },
    });
    fireEvent.change(screen.getByLabelText("Parola"), {
      target: { value: "Secret!2026" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Giriş Yap" }));

    await waitFor(() => {
      expect(screen.getByText(/Ahmet Planlamacı/)).toBeInTheDocument();
      expect(screen.getByLabelText(/Tesis Seçimi/)).toHaveValue(SITE_A1.id);
    });
    expect(fetchMock).toHaveBeenCalled();
  });

  it("allows production_manager to approve draft and activate approved plan with CSRF", async () => {
    let plans: PlanDto[] = [
      {
        id: "plan-1",
        site_id: SITE_A1.id,
        plan_name: "Haftalik Plan",
        version_no: 1,
        horizon_start: "2026-12-14T05:00:00Z",
        horizon_end: "2026-12-21T05:00:00Z",
        status: "draft",
        row_version: 1,
        objective_config: {},
        solver_status: "FEASIBLE",
        objective_value: "950.0",
        created_by: "u-planner",
        approved_by: null,
        approved_at: null,
        created_at: "2026-12-14T04:00:00Z",
      },
    ];

    const calls: Array<{ url: string; csrf?: string }> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = (init?.headers as Record<string, string> | undefined) ?? {};
      calls.push({ url, csrf: headers["X-CSRF-Token"] });

      if (url.endsWith("/api/v1/me")) {
        return makeJsonResponse({
          user: {
            user_id: "u-pm",
            company_id: "comp-a",
            email: "pm@a.example",
            full_name: "Mehmet Müdür",
            role: "production_manager",
            site_ids: [SITE_A1.id],
            permissions: [
              "sites:read",
              "plans:read",
              "plans:approve",
              "plans:activate",
            ],
          },
          csrf_token: "csrf-pm-tok",
        });
      }
      if (url.endsWith("/api/v1/sites")) {
        return makeJsonResponse([SITE_A1]);
      }
      if (url.endsWith(`/api/v1/plans?site_id=${encodeURIComponent(SITE_A1.id)}`)) {
        return makeJsonResponse(plans);
      }
      if (url.endsWith("/api/v1/plans/plan-1/approve")) {
        plans = [{ ...plans[0], status: "approved", row_version: 2 }];
        return makeJsonResponse(plans[0]);
      }
      if (url.endsWith("/api/v1/plans/plan-1/activate")) {
        plans = [{ ...plans[0], status: "active", row_version: 3 }];
        return makeJsonResponse({ plan: plans[0], superseded_plan_id: null });
      }
      if (url.includes("/api/v1/optimization-runs")) {
        return makeJsonResponse([]);
      }
      return makeJsonResponse({ detail: "Unexpected" }, 500);
    });

    render(<PilotWorkspace />);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Onayla" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Onayla" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Aktif Plan Yap" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Aktif Plan Yap" }));
    await waitFor(() => {
      expect(screen.getByText("Aktif")).toBeInTheDocument();
    });

    // PM cannot create drafts / enqueue runs when switching to Optimize tab
    fireEvent.click(screen.getByRole("tab", { name: "Optimizasyon Çalıştır" }));
    expect(screen.queryByRole("button", { name: "Optimizasyonu Başlat" })).not.toBeInTheDocument();

    expect(calls.some((c) => c.url.endsWith("/approve") && c.csrf === "csrf-pm-tok")).toBe(true);
    expect(calls.some((c) => c.url.endsWith("/activate") && c.csrf === "csrf-pm-tok")).toBe(true);
  });

  it("handles planner optimization 422 diagnostics, enqueue, cancel, import tab, and logout", async () => {
    let runs: OptimizationRunDto[] = [];
    let attempt = 0;
    const idempotencyKeys: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/me")) {
        return makeJsonResponse({
          user: {
            user_id: "u-planner",
            company_id: "comp-a",
            email: "planner@a.example",
            full_name: "Planner User",
            role: "planner",
            site_ids: [SITE_A1.id],
            permissions: ["sites:read", "plans:read", "plans:create", "imports:execute"],
          },
          csrf_token: "csrf-plan-99",
        });
      }
      if (url.endsWith("/api/v1/sites")) {
        return makeJsonResponse([SITE_A1]);
      }
      if (url.includes("/api/v1/plans")) {
        return makeJsonResponse([
          {
            id: "plan-draft",
            site_id: SITE_A1.id,
            plan_name: "Draft 1",
            version_no: 1,
            horizon_start: "2026-12-14T05:00:00Z",
            horizon_end: "2026-12-21T05:00:00Z",
            status: "draft",
            row_version: 1,
            objective_config: {},
            solver_status: "FEASIBLE",
            objective_value: "100",
            created_by: "u-planner",
            approved_by: null,
            approved_at: null,
            created_at: "2026-12-14T04:00:00Z",
          },
        ]);
      }
      if (url.endsWith(`/api/v1/optimization-runs?site_id=${encodeURIComponent(SITE_A1.id)}`)) {
        return makeJsonResponse(runs);
      }
      if (url.endsWith("/api/v1/optimization-runs") && init?.method === "POST") {
        attempt += 1;
        idempotencyKeys.push(new Headers(init.headers).get("Idempotency-Key") ?? "");
        if (attempt === 1) {
          return makeJsonResponse(
            {
              detail: "Incomplete optimization input data",
              issues: [{ code: "MISSING_PRODUCT_ROUTING", message: "Rota tanımı eksik." }],
            },
            422,
          );
        }
        const created: OptimizationRunDto = {
          id: "run-123",
          plan_id: null,
          site_id: SITE_A1.id,
          requested_by: "u-planner",
          solver_name: "ortools-cpsat",
          solver_version: "9.11",
          model_version: "v1",
          random_seed: null,
          input_snapshot: {},
          parameters: { plan_name: "Pilot Üretim Planı" },
          status: "queued",
          runtime_seconds: null,
          objective_value: null,
          lower_bound: null,
          gap_percent: null,
          infeasibility_report: null,
          created_at: "2026-12-16T10:00:00Z",
          completed_at: null,
        };
        runs = [created];
        return makeJsonResponse(created, 202);
      }
      if (url.endsWith("/api/v1/optimization-runs/run-123/cancel") && init?.method === "POST") {
        runs = [{ ...runs[0], status: "cancelled" }];
        return makeJsonResponse(runs[0], 200);
      }
      if (url.endsWith("/api/v1/auth/logout") && init?.method === "POST") {
        const hdrs = init.headers as Record<string, string>;
        expect(hdrs["X-CSRF-Token"]).toBe("csrf-plan-99");
        return makeJsonResponse({ status: "logged_out" }, 200);
      }
      return makeJsonResponse({ detail: "Unexpected" }, 500);
    });

    render(<PilotWorkspace />);

    await waitFor(() => {
      expect(screen.getByText("Taslak")).toBeInTheDocument();
    });
    // Planner must not see Approve/Activate buttons
    expect(screen.queryByRole("button", { name: "Onayla" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Aktif Plan Yap" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Optimizasyon Çalıştır" }));
    fireEvent.click(screen.getByRole("button", { name: "Optimizasyonu Başlat" }));
    await waitFor(() => {
      expect(screen.getByText(/MISSING_PRODUCT_ROUTING/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Optimizasyonu Başlat" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "İptal Et" })).toBeInTheDocument();
    });

    expect(idempotencyKeys[0]).toMatch(/^[0-9a-f-]{36}$/i);
    expect(idempotencyKeys[1]).toBe(idempotencyKeys[0]);
    fireEvent.click(screen.getByRole("button", { name: "İptal Et" }));
    await waitFor(() => {
      expect(screen.getByText("cancelled")).toBeInTheDocument();
    });

    // Switch to Import tab
    fireEvent.click(screen.getByRole("tab", { name: "Excel / CSV İçe Aktarma" }));
    expect(screen.getByText("Excel / CSV Veri İçe Aktarma Sihirbazı")).toBeInTheDocument();

    // Logout returns to login screen
    fireEvent.click(screen.getByRole("button", { name: "Çıkış Yap" }));
    await waitFor(() => {
      expect(screen.getByText("Pilot Hesabı ile Giriş Yap")).toBeInTheDocument();
    });
  });

  it("renders shop-floor worklist, start/pause/resume/complete flow, and honest Plan-vs-Actual KPI report on execution tab", async () => {
    const activePlan: PlanDto = {
      id: "plan-active-9",
      site_id: SITE_A1.id,
      plan_name: "Aktif Pilot Plan",
      version_no: 2,
      horizon_start: "2026-12-15T05:00:00Z",
      horizon_end: "2026-12-18T05:00:00Z",
      status: "active",
      row_version: 2,
      objective_config: {},
      solver_status: "OPTIMAL",
      objective_value: "120.0",
      created_by: "u-planner",
      approved_by: "u-pm",
      approved_at: "2026-12-14T16:00:00Z",
      created_at: "2026-12-14T15:00:00Z",
    };

    let worklistItem = {
      assignment_id: "asgn-1",
      plan_id: activePlan.id,
      order_id: "ord-1",
      order_no: "ORD-PILOT-1",
      order_line_id: "line-1",
      product_code: "CARP-01",
      operation_code: "WEAVE",
      operation_name: "Dokuma",
      sequence_no: 1,
      machine_id: "m-1",
      machine_code: "L01",
      machine_name: "Tezgah 1",
      assigned_quantity: "100.0000",
      starts_at: "2026-12-15T06:00:00Z",
      ends_at: "2026-12-15T08:00:00Z",
      setup_minutes: 10,
      status: "planned",
      requested_due_at: "2026-12-15T14:00:00Z",
      actual_started_at: null as string | null,
      actual_ended_at: null as string | null,
      good_quantity: "0",
      scrap_quantity: "0",
      downtime_minutes: 0,
      energy_kwh: null as string | null,
    };

    const actionCalls: Array<{ url: string; csrf?: string; body?: Record<string, unknown> }> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = (init?.headers as Record<string, string> | undefined) ?? {};
      const parsedBody =
        typeof init?.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : undefined;

      if (url.endsWith("/api/v1/me")) {
        return makeJsonResponse({
          user: {
            user_id: "u-op",
            company_id: "comp-a",
            email: "operator@a.example",
            full_name: "Ali Operatör",
            role: "operator",
            site_ids: [SITE_A1.id],
            permissions: ["sites:read", "plans:read", "actuals:write"],
          },
          csrf_token: "csrf-op-1",
        });
      }
      if (url.endsWith("/api/v1/sites")) {
        return makeJsonResponse([SITE_A1]);
      }
      if (url.includes("/api/v1/plans") && !url.includes("kpi-report")) {
        return makeJsonResponse([activePlan]);
      }
      if (url.includes("/api/v1/optimization-runs")) {
        return makeJsonResponse([]);
      }
      if (url.includes("/api/v1/execution/sites/") && url.endsWith("/worklist")) {
        return makeJsonResponse({
          site_id: SITE_A1.id,
          active_plan_id: activePlan.id,
          active_plan_name: activePlan.plan_name,
          active_plan_version: 2,
          items: [worklistItem],
        });
      }
      if (url.endsWith("/api/v1/execution/assignments/asgn-1/start") && init?.method === "POST") {
        actionCalls.push({ url, csrf: headers["X-CSRF-Token"], body: parsedBody });
        worklistItem = {
          ...worklistItem,
          status: "started",
          actual_started_at: worklistItem.actual_started_at ?? "2026-12-15T06:05:00Z",
        };
        return makeJsonResponse({
          actual_id: "act-1",
          assignment_id: "asgn-1",
          plan_id: activePlan.id,
          assignment_status: "started",
          order_line_id: "line-1",
          order_line_completed_quantity: "0",
          started_at: worklistItem.actual_started_at,
          ended_at: null,
          good_quantity: "0",
          scrap_quantity: "0",
          downtime_minutes: 0,
          downtime_reason: null,
          energy_kwh: null,
        });
      }
      if (url.endsWith("/api/v1/execution/assignments/asgn-1/pause") && init?.method === "POST") {
        actionCalls.push({ url, csrf: headers["X-CSRF-Token"], body: parsedBody });
        worklistItem = {
          ...worklistItem,
          status: "released",
          downtime_minutes: Number(parsedBody?.downtime_minutes ?? 0),
        };
        return makeJsonResponse({
          actual_id: "act-1",
          assignment_id: "asgn-1",
          plan_id: activePlan.id,
          assignment_status: "released",
          order_line_id: "line-1",
          order_line_completed_quantity: "0",
          started_at: worklistItem.actual_started_at,
          ended_at: "2026-12-15T06:45:00Z",
          good_quantity: "0",
          scrap_quantity: "0",
          downtime_minutes: Number(parsedBody?.downtime_minutes ?? 0),
          downtime_reason: (parsedBody?.downtime_reason as string | null) ?? null,
          energy_kwh: null,
        });
      }
      if (
        url.endsWith("/api/v1/execution/assignments/asgn-1/record-actual") &&
        init?.method === "POST"
      ) {
        actionCalls.push({ url, csrf: headers["X-CSRF-Token"], body: parsedBody });
        worklistItem = {
          ...worklistItem,
          status: "completed",
          actual_ended_at: "2026-12-15T08:10:00Z",
          good_quantity: "95",
          scrap_quantity: "5",
        };
        return makeJsonResponse({
          actual_id: "act-2",
          assignment_id: "asgn-1",
          plan_id: activePlan.id,
          assignment_status: "completed",
          order_line_id: "line-1",
          order_line_completed_quantity: "95",
          started_at: worklistItem.actual_started_at,
          ended_at: worklistItem.actual_ended_at,
          good_quantity: "95",
          scrap_quantity: "5",
          downtime_minutes: 0,
          downtime_reason: null,
          energy_kwh: null,
        });
      }
      if (url.includes(`/api/v1/execution/plans/${activePlan.id}/kpi-report`)) {
        return makeJsonResponse({
          plan_id: activePlan.id,
          plan_name: "Aktif Pilot Plan v2",
          period_start_utc: "2026-12-15T06:00:00Z",
          period_end_utc: "2026-12-15T08:00:00Z",
          adherence_tolerance_minutes: 15,
          schedule_adherence: {
            value: 0.75,
            numerator: 3,
            denominator: 4,
            unit: "ratio",
            basis: "ops within +15 min",
            unavailable_reason: null,
          },
          on_time_delivery: {
            value: null,
            numerator: null,
            denominator: 0,
            unit: "ratio",
            basis: "completed orders",
            unavailable_reason: "No planned orders are fully completed with actual end timestamps.",
          },
          scrap_rate: {
            value: 0.05,
            numerator: 5,
            denominator: 100,
            unit: "ratio",
            basis: "scrap / total",
            unavailable_reason: null,
          },
          machine_utilization: {
            value: 0.9,
            numerator: 90,
            denominator: 100,
            unit: "ratio",
            basis: "productive / elapsed",
            unavailable_reason: null,
          },
          energy_per_good_unit: {
            value: null,
            numerator: null,
            denominator: 95,
            unit: "kWh/unit",
            basis: "energy / good",
            unavailable_reason: "Energy meter readings missing for one or more actual records.",
          },
          planned_makespan_minutes: 120,
          actual_makespan_minutes: 130,
          total_good_quantity: 95,
          total_scrap_quantity: 5,
          total_downtime_minutes: 10,
          data_quality: {
            planned_operations_count: 1,
            operations_with_actuals_count: 1,
            completed_operations_count: 0,
            missing_actuals_count: 0,
            energy_measured_count: 0,
            total_downtime_minutes: 10,
            warnings: ["Energy telemetry missing."],
          },
          operations: [
            {
              assignment_id: "asgn-1",
              order_no: "ORD-PILOT-1",
              product_code: "CARP-01",
              operation_code: "WEAVE",
              sequence_no: 1,
              machine_code: "L01",
              assignment_status: "completed",
              planned_start_utc: "2026-12-15T06:00:00Z",
              planned_end_utc: "2026-12-15T08:00:00Z",
              actual_start_utc: "2026-12-15T06:05:00Z",
              actual_end_utc: "2026-12-15T08:10:00Z",
              start_delay_minutes: 5,
              end_delay_minutes: 10,
              planned_duration_minutes: 120,
              actual_duration_minutes: 125,
              planned_quantity: 100,
              good_quantity: 95,
              scrap_quantity: 5,
              downtime_minutes: 10,
              energy_kwh: null,
              adherent: true,
              has_actual: true,
            },
          ],
        });
      }
      return makeJsonResponse({ detail: "Unexpected" }, 500);
    });

    render(<PilotWorkspace />);

    await waitFor(() => {
      expect(screen.getByText(/Ali Operatör/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("tab", { name: "Saha & Gerçekleşen KPI" }));

    await waitFor(() => {
      expect(screen.getAllByText("ORD-PILOT-1").length).toBeGreaterThanOrEqual(2);
      expect(screen.getByText("%75.0")).toBeInTheDocument();
      expect(screen.getByText("%5.0")).toBeInTheDocument();
      expect(screen.getByText("120 dk / 130 dk")).toBeInTheDocument();
      expect(screen.getByText(/Rapor Zaman Aralığı:/)).toBeInTheDocument();
      expect(screen.getByLabelText("Veri Kalite Kontrol Raporu")).toBeInTheDocument();
      expect(screen.getByText("+5 dk / +10 dk")).toBeInTheDocument();
      expect(screen.getByText("Uyumlu")).toBeInTheDocument();
      expect(screen.getAllByText("Ölçüm yok").length).toBeGreaterThanOrEqual(1);
    });

    // 1. Start operation
    fireEvent.click(screen.getByRole("button", { name: "Başlat" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Durdur" })).toBeInTheDocument();
    });

    // 2. Pause operation with downtime + reason
    fireEvent.click(screen.getByRole("button", { name: "Durdur" }));
    fireEvent.change(screen.getByLabelText("Durdurma Duruş (dk)"), { target: { value: "10" } });
    fireEvent.change(screen.getByLabelText("Durdurma Duruş Nedeni"), {
      target: { value: "İplik kopması" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Durdurmayı Kaydet" }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Devam Et" })).toBeInTheDocument();
    });

    // 3. Resume and record completion actual
    fireEvent.click(screen.getByRole("button", { name: "Devam Et" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Durdur" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Gerçekleşme Kaydet" }));
    fireEvent.click(screen.getByRole("button", { name: "Kaydet" }));

    await waitFor(() => {
      expect(
        screen.getByText(/ORD-PILOT-1 \(WEAVE\) gerçekleşmesi kaydedildi\./),
      ).toBeInTheDocument();
    });

    expect(
      actionCalls.some(
        (c) =>
          c.url.endsWith("/pause") &&
          c.csrf === "csrf-op-1" &&
          c.body?.downtime_minutes === 10 &&
          c.body?.downtime_reason === "İplik kopması",
      ),
    ).toBe(true);
    expect(
      actionCalls.some((c) => c.url.endsWith("/record-actual") && c.csrf === "csrf-op-1"),
    ).toBe(true);
  });

  it("displays site inventory balances, shortages, and posts receipt on Stok & BOM tab", async () => {
    let receiptPosted = false;
    let postedCsrf: string | undefined;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = (init?.headers as Record<string, string> | undefined) ?? {};

      if (url.endsWith("/api/v1/me")) {
        return makeJsonResponse({
          user: {
            user_id: "u-wh",
            company_id: "comp-a",
            email: "warehouse@a.example",
            full_name: "Veli Depocu",
            role: "warehouse",
            site_ids: [SITE_A1.id],
            permissions: ["sites:read", "plans:read", "inventory:read", "inventory:write"],
          },
          csrf_token: "csrf-wh-7",
        });
      }
      if (url.endsWith("/api/v1/sites")) {
        return makeJsonResponse([SITE_A1]);
      }
      if (url.includes("/api/v1/plans")) {
        return makeJsonResponse([]);
      }
      if (url.includes("/api/v1/optimization-runs")) {
        return makeJsonResponse([]);
      }
      if (url.includes("/api/v1/inventory/sites/") && url.endsWith("/balances")) {
        return makeJsonResponse([
          {
            balance_id: "bal-1",
            site_id: SITE_A1.id,
            material_id: "mat-1",
            material_code: "YARN-PP-1",
            material_name: "Polipropilen İplik",
            base_uom: "kg",
            on_hand: receiptPosted ? "250.0000" : "150.0000",
            reserved: "20.0000",
            available: receiptPosted ? "230.0000" : "130.0000",
            row_version: receiptPosted ? 2 : 1,
            updated_at: "2026-12-16T10:00:00Z",
          },
        ]);
      }
      if (url.includes("/api/v1/inventory/sites/") && url.endsWith("/transactions") && init?.method === "POST") {
        receiptPosted = true;
        postedCsrf = headers["X-CSRF-Token"];
        return makeJsonResponse(
          {
            id: "tx-9",
            site_id: SITE_A1.id,
            material_id: "mat-1",
            material_code: "YARN-PP-1",
            material_name: "Polipropilen İplik",
            base_uom: "kg",
            transaction_type: "receipt",
            quantity: "100",
            source_type: "manual",
            reference_code: "IRS-77",
            occurred_at: "2026-12-16T11:00:00Z",
            created_by: "u-wh",
            on_hand: "250.0000",
            reserved: "20.0000",
            available: "230.0000",
            balance_row_version: 2,
          },
          201,
        );
      }
      if (url.includes("/api/v1/inventory/sites/") && url.endsWith("/transactions")) {
        return makeJsonResponse([]);
      }
      if (url.includes("/api/v1/inventory/sites/") && url.endsWith("/requirements")) {
        return makeJsonResponse({
          site_id: SITE_A1.id,
          open_order_count: 2,
          total_materials_required: 1,
          shortage_material_count: receiptPosted ? 0 : 1,
          missing_bom_products: ["CARP-NO-BOM"],
          rows: [
            {
              material_id: "mat-1",
              material_code: "YARN-PP-1",
              material_name: "Polipropilen İplik",
              base_uom: "kg",
              required_quantity: "200.0000",
              on_hand: receiptPosted ? "250.0000" : "150.0000",
              reserved: "20.0000",
              available: receiptPosted ? "230.0000" : "130.0000",
              shortage_quantity: receiptPosted ? "0.0000" : "70.0000",
              is_sufficient: receiptPosted,
              contributing_orders: ["ORD-INV-1"],
            },
          ],
        });
      }
      return makeJsonResponse({ detail: "Unexpected" }, 500);
    });

    render(<PilotWorkspace />);

    await waitFor(() => {
      expect(screen.getByText(/Veli Depocu/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("tab", { name: "Stok & BOM" }));

    await waitFor(() => {
      expect(screen.getByText("Polipropilen İplik")).toBeInTheDocument();
      expect(screen.getByText(/Eksik: 70.0000/)).toBeInTheDocument();
      expect(screen.getByText(/CARP-NO-BOM/)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Stok Hareket Miktarı"), {
      target: { value: "100" },
    });
    fireEvent.change(screen.getByLabelText("Stok Referans Kodu"), {
      target: { value: "IRS-77" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Hareketi Kaydet" }));

    await waitFor(() => {
      expect(screen.getByText(/Yeterli \(0\)/)).toBeInTheDocument();
    });
    expect(postedCsrf).toBe("csrf-wh-7");
  });

  it("logs breakdown event and runs dynamic reschedule to produce a draft on Arıza & Yeniden Planla tab", async () => {
    const activePlan: PlanDto = {
      id: "plan-act-1",
      site_id: SITE_A1.id,
      plan_name: "Ana Plan",
      version_no: 1,
      horizon_start: "2026-12-14T06:00:00Z",
      horizon_end: "2026-12-17T06:00:00Z",
      status: "active",
      row_version: 2,
      objective_config: {},
      solver_status: "OPTIMAL",
      objective_value: "0",
      created_by: "u-planner",
      approved_by: "u-pm",
      approved_at: "2026-12-13T15:00:00Z",
      created_at: "2026-12-13T14:00:00Z",
    };

    let events: Array<Record<string, unknown>> = [];
    let operationalEvents: Array<Record<string, unknown>> = [];
    let historyItems: Array<Record<string, unknown>> = [];
    let postedCsrf: string | undefined;

    const draftRescheduledPlan: PlanDto = {
      id: "plan-draft-2",
      site_id: SITE_A1.id,
      plan_name: "Ana Plan (Reschedule)",
      version_no: 1,
      horizon_start: "2026-12-14T06:00:00Z",
      horizon_end: "2026-12-17T06:00:00Z",
      status: "draft",
      row_version: 1,
      objective_config: { deviation_weight: 10 },
      solver_status: "OPTIMAL",
      objective_value: null,
      created_by: "u-planner",
      approved_by: null,
      approved_at: null,
      created_at: "2026-12-14T08:31:00Z",
    };

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = (init?.headers as Record<string, string> | undefined) ?? {};

      if (url.endsWith("/api/v1/me")) {
        return makeJsonResponse({
          user: {
            user_id: "u-planner",
            company_id: "comp-a",
            email: "planner@a.example",
            full_name: "Ahmet Planlamacı",
            role: "planner",
            site_ids: [SITE_A1.id],
            permissions: ["sites:read", "machines:read", "machines:write", "plans:read", "plans:create"],
          },
          csrf_token: "csrf-rs-11",
        });
      }
      if (url.endsWith("/api/v1/sites")) {
        return makeJsonResponse([SITE_A1]);
      }
      if (url.includes("/api/v1/plans") && url.includes("/schedule")) {
        return makeJsonResponse({
          plan: draftRescheduledPlan,
          site_timezone: SITE_A1.timezone,
          kpis: {
            assignment_count: 1,
            order_count: 1,
            machine_count: 1,
            late_orders_count: 0,
            total_tardiness_minutes: 0,
            total_setup_minutes: 10,
            total_processing_minutes: 110,
            makespan_minutes: 230,
          },
          machines: [],
          assignments: [],
          constraints_applied: [],
          assumptions_and_warnings: [],
        });
      }
      if (url.includes("/api/v1/plans")) {
        return makeJsonResponse(
          historyItems.length > 0 ? [activePlan, draftRescheduledPlan] : [activePlan],
        );
      }
      if (url.includes("/api/v1/optimization-runs")) {
        return makeJsonResponse([]);
      }
      if (url.includes("/api/v1/machines")) {
        return makeJsonResponse([
          {
            id: "mach-l01",
            company_id: "comp-a",
            site_id: SITE_A1.id,
            code: "L01",
            name: "Tezgah 1",
            machine_type: "loom",
            status: "available",
            is_active: true,
          },
        ]);
      }
      if (url.includes("/api/v1/rescheduling/sites/") && url.endsWith("/triggers")) {
        return makeJsonResponse({
          site_id: SITE_A1.id,
          active_plan_id: activePlan.id,
          as_of_utc: "2026-12-14T08:30:00Z",
          reschedule_recommended: events.length > 0,
          highest_severity: events.length > 0 ? "critical" : null,
          triggers:
            events.length > 0
              ? [
                  {
                    trigger_type: "breakdown",
                    severity: "critical",
                    title: "L01 breakdown aktif planla çakışıyor",
                    detail: "Etkilenen siparişler: ORD-RS-2",
                    recommended_event_time_utc: "2026-12-14T08:30:00Z",
                    entity_id: "ev-1",
                    machine_code: "L01",
                    order_no: "ORD-RS-2",
                  },
                ]
              : [],
        });
      }
      if (
        url.includes("/api/v1/rescheduling/sites/") &&
        url.endsWith("/operational-events") &&
        init?.method === "POST"
      ) {
        postedCsrf = headers["X-CSRF-Token"];
        const opEv = {
          id: "op-ev-1",
          company_id: "comp-a",
          site_id: SITE_A1.id,
          machine_id: null,
          machine_code: null,
          order_id: null,
          order_no: null,
          base_plan_id: null,
          draft_plan_id: null,
          event_type: "shift_change",
          severity: "high",
          status: "open",
          occurred_at: "2026-12-14T08:30:00Z",
          ends_at: null,
          summary: "Gece vardiyası değişikliği",
          details: {},
          created_by: "u-planner",
          created_at: "2026-12-14T08:25:00Z",
        };
        operationalEvents = [opEv];
        return makeJsonResponse(opEv, 201);
      }
      if (url.includes("/api/v1/rescheduling/sites/") && url.endsWith("/operational-events")) {
        return makeJsonResponse(operationalEvents);
      }
      if (url.includes("/api/v1/rescheduling/sites/") && url.endsWith("/history")) {
        return makeJsonResponse(historyItems);
      }
      if (url.includes("/api/v1/rescheduling/sites/") && url.endsWith("/events") && init?.method === "POST") {
        postedCsrf = headers["X-CSRF-Token"];
        const ev = {
          id: "ev-1",
          site_id: SITE_A1.id,
          machine_id: "mach-l01",
          machine_code: "L01",
          machine_name: "Tezgah 1",
          event_type: "breakdown",
          starts_at: "2026-12-14T08:30:00Z",
          ends_at: "2026-12-14T12:30:00Z",
          reason: "Mil arızası",
        };
        events = [ev];
        return makeJsonResponse(ev, 201);
      }
      if (url.includes("/api/v1/rescheduling/sites/") && url.endsWith("/events")) {
        return makeJsonResponse(events);
      }
      if (url.includes("/api/v1/rescheduling/sites/") && url.endsWith("/reschedule") && init?.method === "POST") {
        postedCsrf = headers["X-CSRF-Token"];
        operationalEvents = operationalEvents.map((ev) => ({
          ...ev,
          status: "rescheduled",
          draft_plan_id: "plan-draft-2",
        }));
        historyItems = [
          {
            run_id: "run-rs-1",
            created_at: "2026-12-14T08:31:00Z",
            requested_by: "u-planner",
            requested_by_name: "Ahmet Planlamacı",
            solver_status: "optimal",
            solve_time_seconds: 0.42,
            event_time_utc: "2026-12-14T08:30:00Z",
            base_plan_id: activePlan.id,
            draft_plan_id: "plan-draft-2",
            draft_plan_name: "Ana Plan (Reschedule)",
            draft_plan_version: 1,
            draft_plan_status: "draft",
            draft_approved_by_name: null,
            draft_approved_at: null,
            include_urgent_orders: false,
            trigger_event_ids: ["op-ev-1"],
            deviation_weight: 10,
            makespan_delta: 30,
            total_lateness_delta: 0,
            setup_delta: 0,
            cost_impact_summary: null,
          },
        ];
        return makeJsonResponse(
          {
            run_id: "run-rs-1",
            base_plan_id: activePlan.id,
            base_plan_name: activePlan.plan_name,
            base_plan_version: 1,
            draft_plan_id: "plan-draft-2",
            draft_plan_name: "Ana Plan (Reschedule)",
            draft_plan_version: 1,
            solver_status: "OPTIMAL",
            solve_time_seconds: 0.42,
            event_time_utc: "2026-12-14T08:30:00Z",
            completed_count: 1,
            in_progress_locked_count: 0,
            in_progress_paused_count: 0,
            reassigned_count: 1,
            shifted_count: 0,
            unchanged_unstarted_count: 0,
            added_count: 0,
            weighted_lateness_delta: 0,
            total_lateness_delta: 0,
            makespan_delta: 30,
            setup_delta: 0,
            before_kpi: {
              makespan_minutes: 200,
              total_setup_minutes: 20,
              total_lateness_minutes: 0,
              weighted_lateness_minutes: 0,
              late_orders: 0,
            },
            after_kpi: {
              makespan_minutes: 230,
              total_setup_minutes: 20,
              total_lateness_minutes: 0,
              weighted_lateness_minutes: 0,
              late_orders: 0,
            },
            cost_impact: {
              late_orders_delta: 0,
              total_lateness_delta_minutes: 0,
              weighted_lateness_delta_minutes: 0,
              setup_delta_minutes: 0,
              makespan_delta_minutes: 30,
              reassigned_operations_count: 1,
              shifted_operations_count: 0,
              added_operations_count: 0,
              currency: "TRY",
              lateness_cost_delta: 0,
              setup_cost_delta: 0,
              reassignment_cost: 250,
              total_estimated_cost_delta: 250,
              cost_basis_note: "Kullanıcı birim oranlarıyla hesaplandı (makine değişimi).",
            },
            resolved_event_ids: ["op-ev-1"],
            changes: [
              {
                order_no: "ORD-RS-2#L1",
                sequence_no: 1,
                operation_code: "WEAVE",
                status: "reassigned",
                old_machine_code: "L01",
                new_machine_code: "L02",
                old_start_utc: "2026-12-14T09:00:00Z",
                new_start_utc: "2026-12-14T09:30:00Z",
                old_end_utc: "2026-12-14T11:00:00Z",
                new_end_utc: "2026-12-14T11:30:00Z",
                start_shift_minutes: 30,
                end_shift_minutes: 30,
                remaining_minutes: 120,
              },
            ],
          },
          201,
        );
      }
      return makeJsonResponse({ detail: "Unexpected" }, 500);
    });

    render(<PilotWorkspace />);

    await waitFor(() => {
      expect(screen.getByText(/Ahmet Planlamacı/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("tab", { name: "Arıza & Yeniden Planla" }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Duruş / Arıza Kaydet" })).toBeInTheDocument();
      expect(screen.getByText(/Aktif Plan Güncel/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Duruş / Arıza Kaydet" }));
    await waitFor(() => {
      expect(screen.getByText(/L01 için breakdown olayı kaydedildi/)).toBeInTheDocument();
      expect(screen.getByText(/Yeniden Planlama Öneriliyor/)).toBeInTheDocument();
      expect(screen.getByText(/L01 breakdown aktif planla çakışıyor/)).toBeInTheDocument();
    });
    expect(postedCsrf).toBe("csrf-rs-11");

    fireEvent.click(screen.getByRole("button", { name: "Olay Zamanını Uygula" }));

    fireEvent.change(screen.getByLabelText("Operasyonel Olay Özeti"), {
      target: { value: "Gece vardiyası değişikliği" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Operasyonel Olay Kaydet" }));
    await waitFor(() => {
      expect(screen.getByText(/Operasyonel olay kaydedildi/)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Makine Değişim Maliyeti"), {
      target: { value: "250" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Kalan İşleri Yeniden Planla" }));
    await waitFor(() => {
      expect(screen.getByText(/Ana Plan \(Reschedule\) v1.*Aktif plan değişmedi/)).toBeInTheDocument();
      expect(screen.getByText("L01 -> L02")).toBeInTheDocument();
      expect(screen.getByText("120 dk")).toBeInTheDocument();
      expect(screen.getByText(/\+250\.00 TRY/)).toBeInTheDocument();
      expect(screen.getByText(/Ana Plan \(Reschedule\) v1 \[draft\]/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Taslağı Plan Panosunda Karşılaştır/ }));
    await waitFor(() => {
      expect(screen.getByRole("tab", { name: "Planlar ve Onay" })).toHaveAttribute(
        "aria-selected",
        "true",
      );
    });
  });

  it("renders Pilot Gantt, plan comparison, historical draft restore, and order scope selection", async () => {
    const activePlan: PlanDto = {
      id: "plan-active-2",
      site_id: SITE_A1.id,
      plan_name: "Ana Üretim Planı",
      version_no: 2,
      horizon_start: "2026-12-14T05:00:00Z",
      horizon_end: "2026-12-16T05:00:00Z",
      status: "active",
      row_version: 3,
      objective_config: { objective_mode: "tardiness_first" },
      solver_status: "OPTIMAL",
      objective_value: "500.0",
      created_by: "u-planner",
      created_by_name: "Ahmet Planlamacı",
      approved_by: "u-pm",
      approved_by_name: "Mehmet Müdür",
      approved_at: "2026-12-14T04:30:00Z",
      created_at: "2026-12-14T04:00:00Z",
    };
    const draftPlan: PlanDto = {
      id: "plan-draft-3",
      site_id: SITE_A1.id,
      plan_name: "Ana Üretim Planı",
      version_no: 3,
      horizon_start: "2026-12-14T05:00:00Z",
      horizon_end: "2026-12-16T05:00:00Z",
      status: "draft",
      row_version: 1,
      objective_config: { objective_mode: "balanced" },
      solver_status: "FEASIBLE",
      objective_value: "420.0",
      created_by: "u-planner",
      created_by_name: "Ahmet Planlamacı",
      approved_by: null,
      approved_by_name: null,
      approved_at: null,
      created_at: "2026-12-14T06:00:00Z",
    };
    const supersededPlan: PlanDto = {
      id: "plan-old-1",
      site_id: SITE_A1.id,
      plan_name: "Ana Üretim Planı",
      version_no: 1,
      horizon_start: "2026-12-14T05:00:00Z",
      horizon_end: "2026-12-16T05:00:00Z",
      status: "superseded",
      row_version: 4,
      objective_config: {},
      solver_status: "OPTIMAL",
      objective_value: "600.0",
      created_by: "u-planner",
      approved_by: "u-pm",
      approved_by_name: "Mehmet Müdür",
      approved_at: "2026-12-13T18:00:00Z",
      created_at: "2026-12-13T17:00:00Z",
    };
    let plans: PlanDto[] = [draftPlan, activePlan, supersededPlan];

    const schedulePayload: PlanScheduleDto = {
      plan: draftPlan,
      site_timezone: "Europe/Istanbul",
      kpis: {
        assignment_count: 1,
        order_count: 1,
        machine_count: 1,
        late_orders_count: 0,
        total_tardiness_minutes: 0,
        total_setup_minutes: 15,
        total_processing_minutes: 165,
        makespan_minutes: 240,
      },
      machines: [
        {
          machine_id: "m-l02",
          machine_code: "L02",
          machine_name: "Dokuma Tezgah 2",
          machine_type: "DOKUMA",
          machine_group_code: "DOKUMA",
          assignment_count: 1,
          total_processing_minutes: 165,
          total_setup_minutes: 15,
        },
      ],
      assignments: [
        {
          id: "asgn-1",
          plan_id: draftPlan.id,
          order_id: "ord-501",
          order_no: "SIP-501",
          customer_name: "Anadolu Halı",
          order_priority: 2,
          requested_due_at: "2026-12-14T10:00:00Z",
          order_line_id: "ol-1",
          line_no: 1,
          product_id: "prod-1",
          product_code: "HALI-50",
          product_name: "Yün Halı",
          product_operation_id: "po-1",
          sequence_no: 1,
          operation_code: "WEAVE",
          operation_name: "Dokuma",
          machine_id: "m-l02",
          machine_code: "L02",
          machine_name: "Dokuma Tezgah 2",
          machine_type: "DOKUMA",
          machine_group_code: "DOKUMA",
          assigned_quantity: "100.0000",
          starts_at: "2026-12-14T06:00:00Z",
          ends_at: "2026-12-14T09:00:00Z",
          duration_minutes: 180,
          setup_minutes: 15,
          tardiness_minutes: 0,
          is_late: false,
          status: "planned",
        },
      ],
      constraints_applied: ["Vardiya ve çalışma takvimi kuralları uygulandı."],
      assumptions_and_warnings: ["Bu plan henüz Taslak durumundadır."],
    };

    const comparePayload: PlanComparisonDto = {
      baseline_plan: activePlan,
      candidate_plan: draftPlan,
      site_timezone: "Europe/Istanbul",
      baseline_kpis: {
        assignment_count: 1,
        order_count: 1,
        machine_count: 1,
        late_orders_count: 1,
        total_tardiness_minutes: 60,
        total_setup_minutes: 30,
        total_processing_minutes: 210,
        makespan_minutes: 360,
      },
      candidate_kpis: schedulePayload.kpis,
      kpi_delta: {
        late_orders_delta: -1,
        total_tardiness_minutes_delta: -60,
        total_setup_minutes_delta: -15,
        makespan_minutes_delta: -120,
        assignment_count_delta: 0,
      },
      changed_count: 1,
      unchanged_count: 0,
      diffs: [
        {
          order_line_id: "ol-1",
          product_operation_id: "po-1",
          order_no: "SIP-501",
          product_code: "HALI-50",
          sequence_no: 1,
          operation_name: "Dokuma",
          change_type: "machine_changed",
          baseline_machine_code: "L01",
          candidate_machine_code: "L02",
          baseline_starts_at: "2026-12-14T07:00:00Z",
          candidate_starts_at: "2026-12-14T06:00:00Z",
          baseline_ends_at: "2026-12-14T11:00:00Z",
          candidate_ends_at: "2026-12-14T09:00:00Z",
          start_delta_minutes: -60,
          end_delta_minutes: -120,
        },
      ],
    };

    const ordersPayload: OrderDto[] = [
      {
        id: "ord-501",
        company_id: "comp-a",
        site_id: SITE_A1.id,
        order_no: "SIP-501",
        customer_name: "Anadolu Halı",
        order_date: "2026-12-14",
        requested_due_at: "2026-12-14T10:00:00Z",
        priority: 2,
        status: "open",
        row_version: 1,
      },
    ];

    let restoreCsrf = "";
    const postedRunBodies: Array<Record<string, unknown>> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = (init?.headers as Record<string, string> | undefined) ?? {};
      if (url.endsWith("/api/v1/me")) {
        return makeJsonResponse({
          user: {
            user_id: "u-planner",
            company_id: "comp-a",
            email: "planner@a.example",
            full_name: "Ahmet Planlamacı",
            role: "planner",
            site_ids: [SITE_A1.id],
            permissions: ["sites:read", "plans:read", "plans:create", "orders:read"],
          },
          csrf_token: "csrf-p5",
        });
      }
      if (url.endsWith("/api/v1/sites")) {
        return makeJsonResponse([SITE_A1]);
      }
      if (url.endsWith(`/api/v1/plans?site_id=${encodeURIComponent(SITE_A1.id)}`)) {
        return makeJsonResponse(plans);
      }
      if (url.includes("/api/v1/optimization-runs") && (!init?.method || init.method === "GET")) {
        return makeJsonResponse([]);
      }
      if (url.endsWith(`/api/v1/plans/${draftPlan.id}/schedule`)) {
        return makeJsonResponse(schedulePayload);
      }
      if (url.includes(`/api/v1/plans/${draftPlan.id}/compare`)) {
        return makeJsonResponse(comparePayload);
      }
      if (url.endsWith(`/api/v1/plans/${supersededPlan.id}/restore-draft`) && init?.method === "POST") {
        restoreCsrf = headers["X-CSRF-Token"] ?? "";
        const restoredDraft: PlanDto = {
          ...supersededPlan,
          id: "plan-restored-4",
          version_no: 4,
          status: "draft",
          row_version: 1,
          approved_by: null,
          approved_by_name: null,
          approved_at: null,
        };
        plans = [restoredDraft, ...plans];
        return makeJsonResponse(restoredDraft, 201);
      }
      if (url.includes(`/api/v1/orders?site_id=${encodeURIComponent(SITE_A1.id)}`)) {
        return makeJsonResponse(ordersPayload);
      }
      if (url.endsWith("/api/v1/optimization-runs") && init?.method === "POST") {
        postedRunBodies.push(JSON.parse(String(init.body)) as Record<string, unknown>);
        return makeJsonResponse(
          {
            id: "run-scoped-1",
            plan_id: draftPlan.id,
            site_id: SITE_A1.id,
            requested_by: "u-planner",
            solver_name: "ortools-cpsat",
            solver_version: "9.11",
            model_version: "v1",
            random_seed: null,
            input_snapshot: {},
            parameters: { plan_name: "Pilot Üretim Planı" },
            status: "optimal",
            runtime_seconds: "0.42",
            objective_value: "420.0",
            lower_bound: "420.0",
            gap_percent: "0.0000",
            infeasibility_report: null,
            created_at: "2026-12-16T10:00:00Z",
            completed_at: "2026-12-16T10:00:01Z",
          } satisfies OptimizationRunDto,
          202,
        );
      }
      return makeJsonResponse({ detail: "Unexpected" }, 500);
    });

    render(<PilotWorkspace />);

    await waitFor(() => {
      expect(screen.getByText("Taslak")).toBeInTheDocument();
      expect(screen.getAllByText(/Mehmet Müdür/).length).toBeGreaterThanOrEqual(1);
    });

    // 1. Open Gantt & Detail view for draft plan
    const ganttButtons = screen.getAllByRole("button", { name: "Gantt & Detay" });
    fireEvent.click(ganttButtons[0]);
    await waitFor(() => {
      expect(screen.getByLabelText("Pilot Plan Gantt ve Detay Görünümü")).toBeInTheDocument();
      expect(screen.getByLabelText("Operasyon Detay Paneli")).toBeInTheDocument();
      expect(screen.getByText(/Vardiya ve çalışma takvimi kuralları uygulandı/)).toBeInTheDocument();
    });

    // 2. Compare draft plan against active plan
    const compareButtons = screen.getAllByRole("button", { name: "Aktif Planla Karşılaştır" });
    fireEvent.click(compareButtons[0]);
    await waitFor(() => {
      expect(screen.getByLabelText("Plan Karşılaştırması")).toBeInTheDocument();
      expect(screen.getByText(/⇄ Makine Değişti/)).toBeInTheDocument();
      expect(screen.getByText(/L01 → L02/)).toBeInTheDocument();
    });

    // 3. Restore superseded v1 as new draft v4
    fireEvent.click(screen.getByRole("button", { name: "Taslak Olarak Geri Yükle" }));
    await waitFor(() => {
      expect(screen.getByText(/v4/)).toBeInTheDocument();
    });
    expect(restoreCsrf).toBe("csrf-p5");

    // 4. Optimization tab: choose objective priority & selected order scope
    fireEvent.click(screen.getByRole("tab", { name: "Optimizasyon Çalıştır" }));
    fireEvent.change(screen.getByLabelText("Hedef Önceliği"), {
      target: { value: "makespan_first" },
    });
    fireEvent.change(screen.getByLabelText("Sipariş Kapsamı"), {
      target: { value: "selected" },
    });

    await waitFor(() => {
      expect(screen.getByText(/SIP-501 — Anadolu Halı/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Optimizasyonu Başlat" }));
    await waitFor(() => {
      expect(screen.getByText(/Optimizasyon işi kuyruğa alındı/)).toBeInTheDocument();
    });
    expect(postedRunBodies).toHaveLength(1);
    expect(postedRunBodies[0]?.order_ids).toEqual(["ord-501"]);
    expect(postedRunBodies[0]?.objective_config).toEqual({ objective_mode: "makespan_first" });
  });

  it("renders Phase 7 ML readiness, drift, model registry lifecycle, and predicts duration with CSRF", async () => {
    const evalPayload: DurationModelEvaluationDto = {
      model_version: "ridge_v1",
      ready: true,
      model_beats_baseline: true,
      recommended_mode: "ml_duration_model",
      readiness: {
        ready: true,
        total_records: 40,
        usable_records: 38,
        missing_timestamp_count: 1,
        invalid_duration_count: 1,
        missing_rate_count: 0,
        missing_pattern_count: 2,
        missing_width_count: 1,
        distinct_machines: 2,
        distinct_products: 3,
        span_days: 24.5,
        blocking_reasons: [],
      },
      train_count: 24,
      validation_count: 7,
      test_count: 7,
      baseline_test_metrics: {
        sample_count: 7,
        mae_minutes: 28.4,
        rmse_minutes: 34.1,
        bias_minutes: -6.2,
      },
      ml_test_metrics: {
        sample_count: 7,
        mae_minutes: 14.2,
        rmse_minutes: 18.0,
        bias_minutes: 1.1,
      },
      mae_improvement_ratio: 0.5,
      uncertainty_half_width_minutes: 19.5,
      drift: {
        status: "healthy",
        recent_sample_count: 10,
        validation_mae_minutes: 15.0,
        recent_mae_minutes: 14.8,
        mae_ratio: 0.99,
        mean_bias_minutes: 0.8,
        evaluation_window: "holdout_test",
      },
      feature_names: ["standard_baseline_minutes", "width_mm", "pattern:KLASIK", "shift:Gunduz"],
      active_model_id: null,
      active_model_version: null,
    };

    const optionsPayload: SiteMlPredictionOptionsDto = {
      machines: [{ id: "m-l01", code: "L01", name: "Dokuma Tezgah 1" }],
      products: [{ id: "p-01", code: "HALI-01", name: "Klasik Halı", base_uom: "m2" }],
      operations: [{ id: "op-weave", code: "WEAVE", name: "Dokuma" }],
      capabilities: [
        {
          machine_id: "m-l01",
          product_id: "p-01",
          operation_id: "op-weave",
          rate_per_hour: 50,
          setup_time_minutes: 15,
        },
      ],
    };

    const predPayload: DurationPredictionDto = {
      source: "ml_ridge_v1",
      point_minutes: 145.5,
      lower_minutes: 126.0,
      upper_minutes: 165.0,
      standard_baseline_minutes: 135.0,
      fallback_reason: null,
      model_version: "ridge-v1",
      recommended_mode: "ml_duration_model",
    };

    let modelsList: MlModelVersionDto[] = [];
    const csrfActions: Array<{ path: string; csrf: string }> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = (init?.headers as Record<string, string> | undefined) ?? {};
      if (url.endsWith("/api/v1/me")) {
        return makeJsonResponse({
          user: {
            user_id: "u-planner",
            company_id: "comp-a",
            email: "planner@a.example",
            full_name: "Ayşe Planlamacı",
            role: "planner",
            site_ids: [SITE_A1.id],
            permissions: ["sites:read", "plans:read", "plans:create"],
          },
          csrf_token: "csrf-ml-tok",
        });
      }
      if (url.endsWith("/api/v1/sites")) {
        return makeJsonResponse([SITE_A1]);
      }
      if (url.includes("/api/v1/plans")) {
        return makeJsonResponse([]);
      }
      if (url.includes("/api/v1/optimization-runs")) {
        return makeJsonResponse([]);
      }
      if (url.includes(`/api/v1/ml/sites/${SITE_A1.id}/duration-readiness`)) {
        const active = modelsList.find((m) => m.status === "active") ?? null;
        return makeJsonResponse({
          ...evalPayload,
          active_model_id: active?.id ?? null,
          active_model_version: active?.version_tag ?? null,
        });
      }
      if (url.endsWith(`/api/v1/ml/sites/${SITE_A1.id}/prediction-options`)) {
        return makeJsonResponse(optionsPayload);
      }
      if (url.endsWith(`/api/v1/ml/sites/${SITE_A1.id}/models`) && (!init?.method || init.method === "GET")) {
        return makeJsonResponse(modelsList);
      }
      if (
        url.endsWith(`/api/v1/ml/sites/${SITE_A1.id}/models/train`) &&
        init?.method === "POST"
      ) {
        csrfActions.push({ path: "train", csrf: headers["X-CSRF-Token"] ?? "" });
        const trained: MlModelVersionDto = {
          id: "ml-mod-1",
          site_id: SITE_A1.id,
          model_type: "duration_estimator",
          algorithm: "ridge",
          version_no: 1,
          version_tag: "ridge-v1",
          status: "candidate",
          model_beats_baseline: true,
          feature_names: evalPayload.feature_names ?? [],
          train_count: 24,
          validation_count: 7,
          test_count: 7,
          baseline_test_metrics: evalPayload.baseline_test_metrics,
          ml_test_metrics: evalPayload.ml_test_metrics,
          mae_improvement_ratio: 0.5,
          uncertainty_half_width_minutes: 19.5,
          validation_mae_minutes: 15.0,
          drift: evalPayload.drift,
          trained_by: "u-planner",
          trained_by_name: "Ayşe Planlamacı",
          trained_at: "2026-12-17T10:00:00Z",
          promoted_by: null,
          promoted_by_name: null,
          promoted_at: null,
        };
        modelsList = [trained];
        return makeJsonResponse(trained, 201);
      }
      if (
        url.endsWith(`/api/v1/ml/sites/${SITE_A1.id}/models/ml-mod-1/promote`) &&
        init?.method === "POST"
      ) {
        csrfActions.push({ path: "promote", csrf: headers["X-CSRF-Token"] ?? "" });
        modelsList = [{ ...modelsList[0], status: "active", promoted_at: "2026-12-17T10:05:00Z" }];
        return makeJsonResponse(modelsList[0]);
      }
      if (
        url.endsWith(`/api/v1/ml/sites/${SITE_A1.id}/models/ml-mod-1/archive`) &&
        init?.method === "POST"
      ) {
        csrfActions.push({ path: "archive", csrf: headers["X-CSRF-Token"] ?? "" });
        modelsList = [{ ...modelsList[0], status: "archived" }];
        return makeJsonResponse(modelsList[0]);
      }
      if (
        url.endsWith(`/api/v1/ml/sites/${SITE_A1.id}/predict-duration`) &&
        init?.method === "POST"
      ) {
        csrfActions.push({ path: "predict", csrf: headers["X-CSRF-Token"] ?? "" });
        return makeJsonResponse(predPayload);
      }
      return makeJsonResponse({ detail: "Unexpected" }, 500);
    });

    render(<PilotWorkspace />);

    await waitFor(() => {
      expect(screen.getByRole("tab", { name: "ML Tahmin & Drift" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("tab", { name: "ML Tahmin & Drift" }));

    await waitFor(() => {
      expect(screen.getByText("ML Süre Modeli Aktif")).toBeInTheDocument();
      expect(screen.getByText("Sağlıklı (Healthy)")).toBeInTheDocument();
      expect(screen.getByText(/38 \/ 40 kayıt/)).toBeInTheDocument();
      expect(screen.getByText(/Eksik desen: 2/)).toBeInTheDocument();
      expect(screen.getByText(/pattern:KLASIK/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Yeni Model Eğit ve Kaydet" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Aktif Et" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Aktif Et" }));
    await waitFor(() => {
      expect(screen.getByText("Aktif Kayıtlı Model (ridge-v1)")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Arşivle" }));
    await waitFor(() => {
      expect(screen.getByText("archived")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Süre Tahmini Hesapla" }));

    await waitFor(() => {
      expect(screen.getByLabelText("Süre Tahmin Sonucu")).toBeInTheDocument();
      expect(screen.getByText(/145\.50 dk/)).toBeInTheDocument();
    });
    expect(csrfActions).toEqual([
      { path: "train", csrf: "csrf-ml-tok" },
      { path: "promote", csrf: "csrf-ml-tok" },
      { path: "archive", csrf: "csrf-ml-tok" },
      { path: "predict", csrf: "csrf-ml-tok" },
    ]);
  });

  it("submits duration_source=ml_if_available and displays ML error/uncertainty summary on Planning Screen", async () => {
    const mlSchedulePayload: PlanScheduleDto = {
      plan: {
        id: "plan-ml-1",
        site_id: SITE_A1.id,
        plan_name: "ML Destekli Plan",
        version_no: 1,
        horizon_start: "2026-12-14T05:00:00Z",
        horizon_end: "2026-12-21T05:00:00Z",
        status: "draft",
        row_version: 1,
        objective_config: {},
        solver_status: "OPTIMAL",
        objective_value: "120",
        created_by: "u-planner",
        approved_by: null,
        approved_at: null,
        created_at: "2026-12-14T04:00:00Z",
      },
      site_timezone: "Europe/Istanbul",
      kpis: {
        assignment_count: 1,
        order_count: 1,
        machine_count: 1,
        late_orders_count: 0,
        total_tardiness_minutes: 0,
        total_setup_minutes: 10,
        total_processing_minutes: 130,
        makespan_minutes: 140,
      },
      machines: [
        {
          machine_id: "m-l01",
          machine_code: "L01",
          machine_name: "Dokuma 1",
          machine_type: "loom",
          machine_group_code: "DOKUMA",
          assignment_count: 1,
          total_processing_minutes: 130,
          total_setup_minutes: 10,
        },
      ],
      assignments: [
        {
          id: "asgn-ml-1",
          plan_id: "plan-ml-1",
          order_id: "ord-1",
          order_no: "SIP-ML-1",
          customer_name: "Pilot Halı",
          order_priority: 1,
          requested_due_at: "2026-12-15T12:00:00Z",
          order_line_id: "line-1",
          line_no: 1,
          product_id: "prod-1",
          product_code: "HALI-ML",
          product_name: "Klasik Halı",
          product_operation_id: "po-1",
          sequence_no: 1,
          operation_code: "WEAVE",
          operation_name: "Dokuma",
          machine_id: "m-l01",
          machine_code: "L01",
          machine_name: "Dokuma 1",
          machine_type: "loom",
          machine_group_code: "DOKUMA",
          assigned_quantity: "100",
          starts_at: "2026-12-14T05:00:00Z",
          ends_at: "2026-12-14T07:20:00Z",
          duration_minutes: 140,
          setup_minutes: 10,
          tardiness_minutes: 0,
          is_late: false,
          status: "planned",
          standard_duration_minutes: 100,
          predicted_duration_minutes: 130,
          uncertainty_half_width_minutes: 14.5,
        },
      ],
      constraints_applied: ["NoOverlap korundu"],
      assumptions_and_warnings: ["ML modeli kullanıldı"],
      ml_prediction_summary: {
        requested_mode: "ml_if_available",
        effective_mode: "ml_duration_model",
        model_version_id: "ml-mod-1",
        model_version_tag: "ridge-v2",
        baseline_mae_minutes: 28.0,
        ml_mae_minutes: 11.5,
        ml_rmse_minutes: 14.2,
        mae_improvement_ratio: 0.589,
        uncertainty_half_width_minutes: 14.5,
        drift_status: "healthy",
        drift_mae_ratio: 0.95,
        fallback_reason: null,
      },
    };

    const postedBodies: Array<Record<string, unknown>> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/me")) {
        return makeJsonResponse({
          user: {
            user_id: "u-planner",
            company_id: "comp-a",
            email: "planner@a.example",
            full_name: "Ayşe Planlamacı",
            role: "planner",
            site_ids: [SITE_A1.id],
            permissions: ["sites:read", "plans:read", "plans:create"],
          },
          csrf_token: "csrf-opt-ml",
        });
      }
      if (url.endsWith("/api/v1/sites")) {
        return makeJsonResponse([SITE_A1]);
      }
      if (url.endsWith(`/api/v1/plans?site_id=${encodeURIComponent(SITE_A1.id)}`)) {
        return makeJsonResponse([mlSchedulePayload.plan]);
      }
      if (url.endsWith("/api/v1/plans/plan-ml-1/schedule")) {
        return makeJsonResponse(mlSchedulePayload);
      }
      if (url.includes("/api/v1/optimization-runs") && (!init?.method || init.method === "GET")) {
        return makeJsonResponse([]);
      }
      if (url.endsWith(`/api/v1/ml/sites/${SITE_A1.id}/models`)) {
        return makeJsonResponse([
          {
            id: "ml-mod-1",
            site_id: SITE_A1.id,
            model_type: "duration_estimator",
            algorithm: "ridge",
            version_no: 2,
            version_tag: "ridge-v2",
            status: "active",
            model_beats_baseline: true,
            feature_names: ["quantity"],
            train_count: 20,
            validation_count: 7,
            test_count: 8,
            baseline_test_metrics: { sample_count: 8, mae_minutes: 28, rmse_minutes: 32, bias_minutes: 0 },
            ml_test_metrics: { sample_count: 8, mae_minutes: 11.5, rmse_minutes: 14.2, bias_minutes: 0 },
            mae_improvement_ratio: 0.589,
            uncertainty_half_width_minutes: 14.5,
            validation_mae_minutes: 11.0,
            drift: {
              status: "healthy",
              recent_sample_count: 8,
              validation_mae_minutes: 11.0,
              recent_mae_minutes: 10.5,
              mae_ratio: 0.95,
              mean_bias_minutes: 0.2,
              evaluation_window: "post_training",
            },
            trained_by: "u-planner",
            trained_by_name: "Ayşe",
            trained_at: "2026-12-14T03:00:00Z",
            promoted_by: "u-planner",
            promoted_by_name: "Ayşe",
            promoted_at: "2026-12-14T03:05:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/optimization-runs") && init?.method === "POST") {
        postedBodies.push(JSON.parse(String(init.body ?? "{}")) as Record<string, unknown>);
        return makeJsonResponse({
          id: "run-ml-99",
          plan_id: null,
          site_id: SITE_A1.id,
          requested_by: "u-planner",
          solver_name: "ortools-cpsat",
          solver_version: "9.11",
          model_version: "ridge-v2",
          random_seed: null,
          input_snapshot: {},
          parameters: { plan_name: "ML Destekli Plan" },
          status: "queued",
          runtime_seconds: null,
          objective_value: null,
          lower_bound: null,
          gap_percent: null,
          infeasibility_report: null,
          created_at: "2026-12-14T04:10:00Z",
          completed_at: null,
        });
      }
      return makeJsonResponse({ detail: "Unexpected" }, 500);
    });

    render(<PilotWorkspace />);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Gantt & Detay" })).toBeInTheDocument();
    });

    // Planning screen displays prediction error & conformal uncertainty
    fireEvent.click(screen.getByRole("button", { name: "Gantt & Detay" }));
    await waitFor(() => {
      expect(screen.getByLabelText("Tahmin Doğruluğu ve Belirsizlik Özeti")).toBeInTheDocument();
      expect(screen.getByText(/ML Süre Modeli \(ridge-v2\)/)).toBeInTheDocument();
      expect(screen.getByText(/11\.50 dk/)).toBeInTheDocument();
      expect(screen.getByText(/±14\.50 dk \/ operasyon/)).toBeInTheDocument();
      expect(screen.getByText(/130 dk \[116, 145\] dk \(Standart: 100 dk\)/)).toBeInTheDocument();
    });

    // Optimization panel sends duration_source = ml_if_available
    fireEvent.click(screen.getByRole("tab", { name: "Optimizasyon Çalıştır" }));
    fireEvent.change(screen.getByLabelText("Süre Tahmin Kaynağı"), {
      target: { value: "ml_if_available" },
    });
    await waitFor(() => {
      expect(screen.getByText(/Aktif ML Modeli:/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Optimizasyonu Başlat" }));
    await waitFor(() => {
      expect(postedBodies).toHaveLength(1);
    });
    expect(postedBodies[0]?.duration_source).toBe("ml_if_available");
  });

  it("renders Phase 8 read-only OT telemetry, ERP reconciliation, and enforces RBAC on telemetry ingest", async () => {
    const freshnessPayload: MachineFreshnessDto[] = [
      {
        machine_id: "m-l01",
        machine_code: "L01",
        machine_name: "Dokuma Tezgah 1",
        freshness_status: "fresh",
        last_seen_at: "2026-12-16T09:50:00Z",
        age_minutes: 2.5,
        last_quality_code: "good",
        last_event_type: "heartbeat",
      },
    ];
    const eventsPayload: MachineEventDto[] = [
      {
        id: "ev-1",
        site_id: SITE_A1.id,
        machine_id: "m-l01",
        machine_code: "L01",
        event_type: "speed_reading",
        event_value: "48.0",
        unit: "m2/h",
        occurred_at: "2026-12-16T09:49:00Z",
        source_type: "gateway_http",
        quality_code: "good",
      },
    ];
    const ingestPayload: TelemetryBatchIngestDto = {
      site_id: SITE_A1.id,
      received_count: 2,
      accepted_count: 1,
      duplicate_count: 0,
      rejected_count: 1,
      rejected: [
        {
          index: 1,
          machine_code: "L99",
          reasons: ["unit is required for measurement event_type 'speed_reading'."],
        },
      ],
    };
    const reconcilePayload: ReconciliationReportDto = {
      domain: "orders",
      external_count: 1,
      app_count: 1,
      matched_count: 0,
      mismatch_count: 1,
      missing_in_app_count: 0,
      missing_in_external_count: 0,
      diffs: [
        {
          entity_key: "SIP-101|HALI-01",
          diff_type: "quantity_mismatch",
          field: "quantity",
          external_value: "120",
          app_value: "100",
          detail: "Miktar farklı",
        },
      ],
    };

    let plannerMode = true;
    let ingestCsrf = "";
    let ingestGatewaySent: string | null = null;
    let reconcileCsrf = "";

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = (init?.headers as Record<string, string> | undefined) ?? {};
      if (url.endsWith("/api/v1/me")) {
        return makeJsonResponse({
          user: {
            user_id: plannerMode ? "u-planner" : "u-viewer",
            company_id: "comp-a",
            email: plannerMode ? "planner@a.example" : "viewer@a.example",
            full_name: plannerMode ? "Planlamacı" : "İzleyici",
            role: plannerMode ? "planner" : "viewer",
            site_ids: [SITE_A1.id],
            permissions: plannerMode
              ? ["sites:read", "machines:read", "machines:write", "orders:read", "inventory:read"]
              : ["sites:read", "machines:read", "orders:read"],
          },
          csrf_token: "csrf-int-tok",
        });
      }
      if (url.endsWith("/api/v1/sites")) {
        return makeJsonResponse([SITE_A1]);
      }
      if (url.includes("/api/v1/plans") || url.includes("/api/v1/optimization-runs")) {
        return makeJsonResponse([]);
      }
      if (url.includes("/telemetry/freshness")) {
        return makeJsonResponse(freshnessPayload);
      }
      if (url.includes("/telemetry/events")) {
        return makeJsonResponse(eventsPayload);
      }
      if (url.endsWith(`/api/v1/integrations/sites/${SITE_A1.id}/telemetry/batch`)) {
        ingestCsrf = headers["X-CSRF-Token"] ?? "";
        const body = JSON.parse(String(init?.body ?? "{}")) as {
          events?: Array<{ gateway_id?: string | null }>;
        };
        ingestGatewaySent = body.events?.[0]?.gateway_id ?? null;
        return makeJsonResponse(ingestPayload, 201);
      }
      if (url.endsWith(`/api/v1/integrations/sites/${SITE_A1.id}/reconcile/orders`)) {
        reconcileCsrf = headers["X-CSRF-Token"] ?? "";
        return makeJsonResponse(reconcilePayload);
      }
      return makeJsonResponse({ detail: "Unexpected" }, 500);
    });

    const { unmount } = render(<PilotWorkspace />);

    await waitFor(() => {
      expect(screen.getByRole("tab", { name: "OT / ERP İzleme" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("tab", { name: "OT / ERP İzleme" }));

    await waitFor(() => {
      expect(screen.getByText(/Salt Okunur OT\/ERP Entegrasyonu/)).toBeInTheDocument();
      expect(screen.getByText("ot/v1/{site_code}/{machine_code}/{event_type}")).toBeInTheDocument();
      expect(screen.getByLabelText("Telemetri Sağlık Özeti")).toBeInTheDocument();
      expect(screen.getByText("Güncel (Fresh)")).toBeInTheDocument();
      const eventsTable = screen.getByLabelText("Telemetri Olayları Tablosu");
      expect(within(eventsTable).getByText("speed_reading")).toBeInTheDocument();
    });

    const sourceSelect = screen.getByLabelText("Telemetri Kaynağı");
    expect(within(sourceSelect).getByRole("option", { name: "opc_ua_gateway" })).toBeInTheDocument();
    expect(within(sourceSelect).getByRole("option", { name: "mqtt_gateway" })).toBeInTheDocument();
    fireEvent.change(sourceSelect, { target: { value: "opc_ua_gateway" } });
    fireEvent.change(screen.getByLabelText("Telemetri Gateway Kimliği"), {
      target: { value: "gw-edge-01" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Telemetri Okuması Gönder" }));
    await waitFor(() => {
      expect(screen.getByText(/Kabul edilen: 1/)).toBeInTheDocument();
      const rejectedList = screen.getByLabelText("Reddedilen Telemetri Detayları");
      expect(
        within(rejectedList).getByText(/unit is required for measurement event_type 'speed_reading'/),
      ).toBeInTheDocument();
    });
    expect(ingestCsrf).toBe("csrf-int-tok");
    expect(ingestGatewaySent).toBe("gw-edge-01");

    fireEvent.click(screen.getByRole("button", { name: "Örnek Şablon Doldur" }));
    fireEvent.click(screen.getByRole("button", { name: "Salt Okunur Mutabakatı Çalıştır" }));
    await waitFor(() => {
      expect(screen.getByLabelText("Mutabakat Raporu")).toBeInTheDocument();
      expect(screen.getByText("SIP-101|HALI-01")).toBeInTheDocument();
      expect(screen.getByText("quantity_mismatch")).toBeInTheDocument();
    });
    expect(reconcileCsrf).toBe("csrf-int-tok");

    // Viewer lacking machines:write / maintenance:write does not see telemetry ingest form
    unmount();
    plannerMode = false;
    render(<PilotWorkspace />);
    await waitFor(() => {
      expect(screen.getByRole("tab", { name: "OT / ERP İzleme" })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("tab", { name: "OT / ERP İzleme" }));
    await waitFor(() => {
      expect(screen.getByText("Güncel (Fresh)")).toBeInTheDocument();
    });
    expect(
      screen.queryByRole("button", { name: "Telemetri Okuması Gönder" }),
    ).not.toBeInTheDocument();
  });

  it("renders Phase 10 Ops SLO metrics and audit logs for audit:read users and blocks unauthorized fetch", async () => {
    const opsPayload: OpsMetricsDto = {
      company_id: "comp-a",
      uptime_seconds: 3725,
      http_total_requests: 210,
      http_error_4xx: 2,
      http_error_5xx: 0,
      read_latency: {
        sample_count: 150,
        p50_ms: 12.4,
        p95_ms: 48.2,
        p99_ms: 82.0,
        max_ms: 110.5,
      },
      write_latency: {
        sample_count: 60,
        p50_ms: 25.0,
        p95_ms: 95.0,
        p99_ms: 140.0,
        max_ms: 190.0,
      },
      active_site_count: 2,
      active_session_count: 3,
      optimization_runs: {
        total_runs: 5,
        by_status: { optimal: 4, feasible: 1 },
        completed_runtime_p50_seconds: 1.4,
        completed_runtime_p95_seconds: 3.2,
      },
      slo_targets: {
        standard_read_p95_ms: 500,
        standard_write_p95_ms: 700,
        solver_submission_ms: 1000,
      },
      stale_running_runs_count: 1,
      alerts: [
        {
          code: "STALE_OPTIMIZATION_RUNS",
          severity: "critical",
          title: "Takılı Kalmış Optimizasyon İşi Var",
          detail: "1 optimizasyon koşusu >15 dk süredir running durumunda.",
          metric_value: 1,
          threshold_value: 0,
        },
      ],
      recent_errors: [],
      security_posture: {
        app_env: "development",
        overall_status: "warn",
        checks: [
          {
            key: "csrf_secret_strength",
            status: "pass",
            summary: "Session/CSRF signing secret meets minimum 16-byte length.",
          },
          {
            key: "ot_read_only_enforced",
            status: "pass",
            summary: "OT/PLC integrations are read-only.",
          },
        ],
      },
    };
    const auditPayload: AuditLogDto[] = [
      {
        id: 11,
        company_id: "comp-a",
        user_id: "u-pm",
        entity_type: "production_plan",
        entity_id: "plan-1",
        action: "plan_activate",
        old_values: null,
        new_values: { status: "active" },
        created_at: "2026-12-16T09:30:00Z",
      },
    ];
    const governancePayload = {
      site_id: SITE_A1.id,
      advisory_mode_enforced: true,
      auto_activation_disabled: true,
      self_approval_forbidden: true,
      draft_plans_count: 2,
      approved_plans_count: 1,
      active_plans_count: 1,
      feedback_count: 1,
      uat_approved_count: 1,
      uat_blocked_count: 0,
      has_measured_baseline: true,
      has_measured_pilot: true,
      exit_blockers: [],
    };
    const kpiEvalPayload = {
      site_id: SITE_A1.id,
      baseline: {
        id: "kpi-base",
        site_id: SITE_A1.id,
        label: "Baz Dönem",
        period_type: "baseline",
        data_source: "measured_factory",
        period_start: "2026-12-01T00:00:00Z",
        period_end: "2026-12-08T00:00:00Z",
        measurement_method: "Manuel üretim defteri",
        on_time_delivery_ratio: "0.7500",
        machine_utilization_ratio: "0.7000",
        makespan_minutes: 1500,
        overtime_minutes: 240,
        schedule_adherence_ratio: "0.7200",
        scrap_rate_ratio: "0.0400",
        energy_per_unit_kwh: "1.6000",
        data_quality_notes: null,
        recorded_by: "u-pm",
        created_at: "2026-12-08T10:00:00Z",
      },
      pilot: {
        id: "kpi-pilot",
        site_id: SITE_A1.id,
        label: "Pilot Dönem",
        period_type: "pilot",
        data_source: "measured_factory",
        period_start: "2026-12-09T00:00:00Z",
        period_end: "2026-12-16T00:00:00Z",
        measurement_method: "Plan-vs-Actual KPI raporu",
        on_time_delivery_ratio: "0.9000",
        machine_utilization_ratio: "0.8200",
        makespan_minutes: 1320,
        overtime_minutes: 120,
        schedule_adherence_ratio: "0.8800",
        scrap_rate_ratio: "0.0250",
        energy_per_unit_kwh: "1.4200",
        data_quality_notes: null,
        recorded_by: "u-pm",
        created_at: "2026-12-16T10:00:00Z",
      },
      snapshots: [],
      deltas: {
        on_time_delivery_delta: 0.15,
        machine_utilization_delta: 0.12,
        makespan_minutes_delta: -180,
        overtime_minutes_delta: -120,
        schedule_adherence_delta: 0.16,
        scrap_rate_delta: -0.015,
        energy_per_unit_kwh_delta: -0.18,
      },
      is_real_factory_evaluated: true,
      warnings: [],
    };
    const feedbackRows = [
      {
        id: "fb-1",
        site_id: SITE_A1.id,
        plan_id: null,
        author_user_id: "u-pm",
        author_name: "Mehmet Müdür",
        author_role: "production_manager",
        category: "uat_check",
        workflow_area: "Plan Onayı ve Gantt",
        outcome: "approved",
        rating: 5,
        summary: "Gantt planı vardiya ekipleri tarafından doğrulandı.",
        details: {},
        created_at: "2026-12-16T09:00:00Z",
      },
    ];

    let hasAuditRead = true;
    const requestedOpsUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes("/api/v1/ops/") || url.includes("/api/v1/audit-logs")) {
        requestedOpsUrls.push(`${method} ${url}`);
      }
      if (url.endsWith("/api/v1/me")) {
        return makeJsonResponse({
          user: {
            user_id: hasAuditRead ? "u-pm" : "u-planner",
            company_id: "comp-a",
            email: hasAuditRead ? "pm@a.example" : "planner@a.example",
            full_name: hasAuditRead ? "Mehmet Müdür" : "Ahmet Planlamacı",
            role: hasAuditRead ? "production_manager" : "planner",
            site_ids: [SITE_A1.id],
            permissions: hasAuditRead
              ? ["sites:read", "plans:read", "audit:read"]
              : ["sites:read", "plans:read"],
          },
          csrf_token: "csrf-ops-tok",
        });
      }
      if (url.endsWith("/api/v1/sites")) {
        return makeJsonResponse([SITE_A1]);
      }
      if (url.includes("/api/v1/plans") || url.includes("/api/v1/optimization-runs")) {
        return makeJsonResponse([]);
      }
      if (url.endsWith("/api/v1/ops/metrics")) {
        return makeJsonResponse(opsPayload);
      }
      if (url.includes("/api/v1/ops/pilot/governance")) {
        return makeJsonResponse(governancePayload);
      }
      if (url.includes("/api/v1/ops/pilot/kpi-evaluation")) {
        return makeJsonResponse(kpiEvalPayload);
      }
      if (url.includes("/api/v1/ops/pilot/feedback") && method === "GET") {
        return makeJsonResponse(feedbackRows);
      }
      if (url.includes("/api/v1/ops/pilot/feedback") && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        const created = {
          id: "fb-2",
          site_id: SITE_A1.id,
          plan_id: null,
          author_user_id: "u-pm",
          author_name: "Mehmet Müdür",
          author_role: "production_manager",
          category: String(body.category ?? "uat_check"),
          workflow_area: String(body.workflow_area ?? "Plan Onayı ve Gantt"),
          outcome: String(body.outcome ?? "approved"),
          rating: typeof body.rating === "number" ? body.rating : 5,
          summary: String(body.summary ?? ""),
          details: {},
          created_at: "2026-12-17T10:00:00Z",
        };
        feedbackRows.unshift(created);
        return makeJsonResponse(created, 201);
      }
      if (url.includes("/api/v1/audit-logs")) {
        return makeJsonResponse(auditPayload);
      }
      return makeJsonResponse({ detail: "Unexpected" }, 500);
    });

    const { unmount } = render(<PilotWorkspace />);

    await waitFor(() => {
      expect(screen.getByRole("tab", { name: "Sistem & SLO" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("tab", { name: "Sistem & SLO" }));

    await waitFor(() => {
      expect(screen.getByLabelText("SLO Gecikme Tablosu")).toBeInTheDocument();
      expect(screen.getAllByText("SLO Uygun").length).toBe(2);
      expect(screen.getByText("plan_activate")).toBeInTheDocument();
      expect(screen.getByText(/5 toplam/)).toBeInTheDocument();
      expect(screen.getByLabelText("Operasyonel Alarmlar")).toBeInTheDocument();
      expect(screen.getByText("Takılı Kalmış Optimizasyon İşi Var")).toBeInTheDocument();
      expect(screen.getByLabelText("Güvenlik Duruşu Tablosu")).toBeInTheDocument();
      expect(screen.getByText("csrf_secret_strength")).toBeInTheDocument();
      expect(screen.getByLabelText("Pilot KPI Karşılaştırma Tablosu")).toBeInTheDocument();
      expect(screen.getByText("+15.0 puan")).toBeInTheDocument();
      expect(screen.getByText("-180 dk")).toBeInTheDocument();
      expect(screen.getByText(/Evet \(otomatik aktivasyon kapalı\)/)).toBeInTheDocument();
      expect(screen.getByText("Gantt planı vardiya ekipleri tarafından doğrulandı.")).toBeInTheDocument();
    });
    expect(requestedOpsUrls).toHaveLength(5);

    fireEvent.change(screen.getByLabelText("Geri Bildirim Özeti"), {
      target: { value: "Operatör iş listesi vardiya devrinde onaylandı." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Geri Bildirim Kaydet" }));

    await waitFor(() => {
      expect(
        screen.getByText("Operatör iş listesi vardiya devrinde onaylandı."),
      ).toBeInTheDocument();
    });

    // User without audit:read sees alert and triggers zero requests to ops/audit endpoints
    unmount();
    hasAuditRead = false;
    requestedOpsUrls.length = 0;

    render(<PilotWorkspace />);
    await waitFor(() => {
      expect(screen.getByRole("tab", { name: "Sistem & SLO" })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("tab", { name: "Sistem & SLO" }));
    await waitFor(() => {
      expect(screen.getByText(/denetim yetkisi \(`audit:read`\) gereklidir/i)).toBeInTheDocument();
    });
    expect(requestedOpsUrls).toHaveLength(0);
  });

  it("renders Ana Veri & Siparişler tab, creates product family, shows compatible machines & history, and hides write forms for viewer", async () => {
    const families = [{ id: "fam-1", company_id: "comp-a", name: "Klasik", description: null }];
    const products = [
      {
        id: "prod-1",
        company_id: "comp-a",
        family_id: "fam-1",
        code: "H-KLASIK",
        name: "Klasik Bej",
        base_uom: "m2",
        width_mm: null,
        length_mm: null,
        pattern_code: null,
        color_code: null,
        is_active: true,
      },
    ];
    const ordersOverview = [
      {
        id: "ord-1",
        site_id: SITE_A1.id,
        order_no: "ORD-101",
        customer_name: "Musteri A",
        order_date: "2026-12-17",
        requested_due_at: "2026-12-24T17:00:00Z",
        priority: 2,
        status: "open",
        row_version: 1,
        lines: [
          {
            id: "line-1",
            line_no: 1,
            product_id: "prod-1",
            product_code: "H-KLASIK",
            product_name: "Klasik Bej",
            base_uom: "m2",
            quantity: "100.0000",
            completed_quantity: "25.0000",
            remaining_quantity: "75.0000",
            special_instructions: null,
            routing_steps: [],
            compatible_machines: ["L01", "L02"],
            bom_materials: [
              {
                material_code: "YARN-01",
                material_name: "Akrilik Iplik",
                base_uom: "kg",
                quantity_per_base_unit: "1.200000",
                scrap_factor: "0.02000",
              },
            ],
            compatibility_warnings: [],
          },
        ],
        change_history: [
          {
            id: 5,
            action: "add_line",
            user_id: "u-planner",
            old_values: null,
            new_values: { line_no: 1 },
            created_at: "2026-12-17T08:00:00Z",
          },
        ],
      },
    ];

    let canWrite = true;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v1/me")) {
        return makeJsonResponse({
          user: {
            user_id: canWrite ? "u-planner" : "u-viewer",
            company_id: "comp-a",
            email: canWrite ? "planner@a.example" : "viewer@a.example",
            full_name: canWrite ? "Ahmet Planlamacı" : "Veli İzleyici",
            role: canWrite ? "planner" : "viewer",
            site_ids: [SITE_A1.id],
            permissions: canWrite
              ? ["sites:read", "plans:read", "machines:read", "machines:write", "orders:read", "orders:write"]
              : ["sites:read", "plans:read", "machines:read", "orders:read"],
          },
          csrf_token: "csrf-md-tok",
        });
      }
      if (url.endsWith("/api/v1/sites")) {
        return makeJsonResponse([SITE_A1]);
      }
      if (url.includes("/api/v1/plans") || url.includes("/api/v1/optimization-runs")) {
        return makeJsonResponse([]);
      }
      if (url.endsWith("/api/v1/master-data/product-families") && method === "GET") {
        return makeJsonResponse(families);
      }
      if (url.endsWith("/api/v1/master-data/product-families") && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as { name: string };
        const created = { id: "fam-2", company_id: "comp-a", name: body.name, description: null };
        families.push(created);
        return makeJsonResponse(created, 201);
      }
      if (url.endsWith("/api/v1/master-data/products")) {
        return makeJsonResponse(products);
      }
      if (url.endsWith("/api/v1/master-data/operations")) {
        return makeJsonResponse([]);
      }
      if (url.includes("/api/v1/machines")) {
        return makeJsonResponse([]);
      }
      if (
        url.includes("/capabilities") ||
        url.includes("/shifts") ||
        url.includes("/machine-shifts") ||
        url.includes("/holidays") ||
        url.includes("/operations")
      ) {
        return makeJsonResponse([]);
      }
      if (url.includes("/orders-overview")) {
        return makeJsonResponse(ordersOverview);
      }
      return makeJsonResponse({ detail: "Unexpected" }, 500);
    });

    const { unmount } = render(<PilotWorkspace />);
    await waitFor(() => {
      expect(screen.getByRole("tab", { name: "Ana Veri & Siparişler" })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("tab", { name: "Ana Veri & Siparişler" }));

    await waitFor(() => {
      expect(screen.getByText("Klasik Bej")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Ürün Ailesi Adı"), {
      target: { value: "Yün Koleksiyon" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Aile Ekle" }));

    await waitFor(() => {
      expect(screen.getAllByText("Yün Koleksiyon").length).toBeGreaterThanOrEqual(1);
    });

    fireEvent.click(screen.getByRole("tab", { name: /Siparişler & Kalemler/ }));
    await waitFor(() => {
      expect(screen.getByText(/ORD-101 — Musteri A/)).toBeInTheDocument();
      expect(screen.getByText(/L01, L02/)).toBeInTheDocument();
      expect(screen.getByText(/YARN-01/)).toBeInTheDocument();
      expect(screen.getByText(/add_line/)).toBeInTheDocument();
    });

    // Viewer sees read-only notice and no write buttons
    unmount();
    canWrite = false;
    render(<PilotWorkspace />);
    await waitFor(() => {
      expect(screen.getByRole("tab", { name: "Ana Veri & Siparişler" })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("tab", { name: "Ana Veri & Siparişler" }));
    await waitFor(() => {
      expect(screen.getByText(/Salt okunur mod/i)).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: "Aile Ekle" })).not.toBeInTheDocument();
  });
});
