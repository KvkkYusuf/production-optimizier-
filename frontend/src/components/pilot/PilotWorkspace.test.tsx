import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type {
  LoginResponseDto,
  OptimizationRunDto,
  PlanDto,
  SiteDto,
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

  it("renders shop-floor worklist and honest Plan-vs-Actual KPI report on execution tab", async () => {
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

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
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
          items: [
            {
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
              actual_started_at: null,
              actual_ended_at: null,
              good_quantity: "0",
              scrap_quantity: "0",
              downtime_minutes: 0,
              energy_kwh: null,
            },
          ],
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
          operations: [],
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
      expect(screen.getByText("ORD-PILOT-1")).toBeInTheDocument();
      expect(screen.getByText("%75.0")).toBeInTheDocument();
      expect(screen.getByText("%5.0")).toBeInTheDocument();
      expect(screen.getAllByText("Ölçüm yok").length).toBeGreaterThanOrEqual(1);
    });
    expect(screen.getByRole("button", { name: "Başlat" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Gerçekleşme Kaydet" })).toBeInTheDocument();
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
    let postedCsrf: string | undefined;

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
      if (url.includes("/api/v1/plans")) {
        return makeJsonResponse([activePlan]);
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
    });

    fireEvent.click(screen.getByRole("button", { name: "Duruş / Arıza Kaydet" }));
    await waitFor(() => {
      expect(screen.getByText(/L01 için breakdown olayı kaydedildi/)).toBeInTheDocument();
    });
    expect(postedCsrf).toBe("csrf-rs-11");

    fireEvent.click(screen.getByRole("button", { name: "Kalan İşleri Yeniden Planla" }));
    await waitFor(() => {
      expect(screen.getByText(/Ana Plan \(Reschedule\) v1.*Aktif plan değişmedi/)).toBeInTheDocument();
      expect(screen.getByText("L01 -> L02")).toBeInTheDocument();
    });
  });
});
