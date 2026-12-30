import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import * as client from "./api/client";
import type {
  DemoCompareResponse,
  DemoRescheduleResponse,
  OrderSummaryDto,
  ScheduledOperationDto,
} from "./api/types";

function makeOps(prefix: string, machine: string, count: number): ScheduledOperationDto[] {
  return Array.from({ length: count }, (_, idx) => {
    const startMin = idx * 180;
    const endMin = startMin + 150;
    const baseMs = Date.parse("2026-12-14T05:00:00Z");
    return {
      order_no: `${prefix}-${String(idx + 1).padStart(3, "0")}`,
      product_code: "DEMO-KLASIK-BEJ",
      pattern_code: "KLASIK",
      color_code: "BEJ",
      quantity: 500,
      uom: "m2",
      priority: 1,
      sequence_no: 1,
      operation_code: "WEAVE",
      machine_group: "DOKUMA",
      machine_code: machine,
      setup_start_minute: startMin,
      setup_end_minute: startMin + 30,
      start_minute: startMin + 30,
      end_minute: endMin,
      setup_start_utc: new Date(baseMs + startMin * 60_000).toISOString(),
      start_utc: new Date(baseMs + (startMin + 30) * 60_000).toISOString(),
      end_utc: new Date(baseMs + endMin * 60_000).toISOString(),
      setup_minutes: 30,
      processing_minutes: 120,
      requested_due_at_utc: "2026-12-15T15:00:00Z",
      is_late: idx === 0,
      lateness_minutes: idx === 0 ? 60 : 0,
    };
  });
}

function makeSummaries(count: number): OrderSummaryDto[] {
  return Array.from({ length: count }, (_, idx) => ({
    order_no: `D-${String(idx + 1).padStart(3, "0")}`,
    product_code: "DEMO-KLASIK-BEJ",
    priority: 1,
    requested_due_at_utc: "2026-12-15T15:00:00Z",
    completed_at_utc: "2026-12-15T14:00:00Z",
    lateness_minutes: idx === 0 ? 60 : 0,
    weighted_lateness_minutes: idx === 0 ? 300 : 0,
  }));
}

function buildMockResponse(): DemoCompareResponse {
  const summaries = makeSummaries(12);
  const cpOps = makeOps("CPS", "L01", 2);
  const eddOps = makeOps("EDD", "L02", 2);

  return {
    is_demo_data: true,
    data_disclaimer: "Demo verisi - gercek fabrika basarisi degildir",
    plan_start_utc: "2026-12-14T05:00:00Z",
    site_timezone: "Europe/Istanbul",
    include_downtime: false,
    optimized_status: "FEASIBLE",
    solve_time_seconds: 1.25,
    constraints_applied: [
      "Makine-urun-operasyon uyumlulugu",
      "Ayni makinede cakismama",
    ],
    warnings: [
      {
        severity: "warning",
        file_name: "machine-capabilities.csv",
        row_number: null,
        field: "verified",
        code: "UNVERIFIED_DATA",
        message: "32 of 32 rows are unverified (verified=false).",
      },
    ],
    machines: [
      { machine_code: "L01", machine_group: "DOKUMA" },
      { machine_code: "L02", machine_group: "DOKUMA" },
      { machine_code: "F01", machine_group: "BITIRME" },
    ],
    downtimes: [],
    baseline_kpi: {
      algorithm: "EDD",
      status: "FEASIBLE",
      is_demo_data: true,
      total_orders: 12,
      on_time_orders: 4,
      late_orders: 8,
      on_time_delivery_rate: 0.333,
      total_lateness_minutes: 1200,
      weighted_lateness_minutes: 4000,
      total_setup_minutes: 600,
      total_processing_minutes: 3000,
      makespan_minutes: 2000,
      machine_utilization_rate: 0.65,
      per_machine: [
        {
          machine_code: "L01",
          operation_count: 1,
          processing_minutes: 120,
          setup_minutes: 30,
          available_minutes: 480,
          utilization_rate: 0.25,
        },
      ],
      unavailable_kpis: ["schedule_adherence", "scrap_rate", "energy_per_unit", "oee"],
    },
    optimized_kpi: {
      algorithm: "CP-SAT",
      status: "FEASIBLE",
      is_demo_data: true,
      total_orders: 12,
      on_time_orders: 9,
      late_orders: 3,
      on_time_delivery_rate: 0.75,
      total_lateness_minutes: 500,
      weighted_lateness_minutes: 1800,
      total_setup_minutes: 360,
      total_processing_minutes: 3000,
      makespan_minutes: 1700,
      machine_utilization_rate: 0.7,
      per_machine: [
        {
          machine_code: "L01",
          operation_count: 2,
          processing_minutes: 240,
          setup_minutes: 60,
          available_minutes: 480,
          utilization_rate: 0.5,
        },
      ],
      unavailable_kpis: ["schedule_adherence", "scrap_rate", "energy_per_unit", "oee"],
    },
    deltas: {
      weighted_lateness: { baseline: 4000, optimized: 1800, delta: -2200, improvement_pct: 55 },
      total_lateness: { baseline: 1200, optimized: 500, delta: -700, improvement_pct: 58.33 },
      setup_minutes: { baseline: 600, optimized: 360, delta: -240, improvement_pct: 40 },
      makespan_minutes: { baseline: 2000, optimized: 1700, delta: -300, improvement_pct: 15 },
      on_time_delivery_rate: {
        baseline: 0.333,
        optimized: 0.75,
        delta: 0.417,
        improvement_pct: 125.23,
      },
      machine_utilization_rate: {
        baseline: 0.65,
        optimized: 0.7,
        delta: 0.05,
        improvement_pct: 7.69,
      },
    },
    baseline_plan: {
      algorithm: "EDD",
      status: "FEASIBLE",
      is_draft: true,
      is_demo_data: true,
      plan_start_utc: "2026-12-14T05:00:00Z",
      site_timezone: "Europe/Istanbul",
      operations: eddOps,
      order_summaries: summaries,
    },
    optimized_plan: {
      algorithm: "CP-SAT",
      status: "FEASIBLE",
      is_draft: true,
      is_demo_data: true,
      plan_start_utc: "2026-12-14T05:00:00Z",
      site_timezone: "Europe/Istanbul",
      operations: cpOps,
      order_summaries: summaries,
    },
  };
}

describe("App Gantt and Comparison UI", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(client, "fetchRuntimeMode").mockResolvedValue({ demo_enabled: true });
  });

  it("does not submit anonymous demo jobs when production disables demo", async () => {
    vi.spyOn(client, "fetchRuntimeMode").mockResolvedValue({ demo_enabled: false });
    const demo = vi.spyOn(client, "fetchDemoComparison");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 401 }));
    render(<App />);
    expect(await screen.findByRole("button", { name: "Pilot Çalışma Alanı" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Demo Modu" })).not.toBeInTheDocument();
    expect(demo).not.toHaveBeenCalled();
  });

  it("labels an EDD fallback rather than claiming a CP-SAT solution", async () => {
    const response = buildMockResponse();
    response.solution_source = "edd_fallback";
    response.solver_status = "UNKNOWN";
    response.optimized_plan = response.baseline_plan;
    response.optimized_kpi = response.baseline_kpi;
    vi.spyOn(client, "fetchDemoComparison").mockResolvedValue(response);
    render(<App />);
    expect(await screen.findByText(/EDD güvenli alternatif: tam CP-SAT optimum sonucu değildir/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "EDD (Güvenli Alternatif)" })).toBeInTheDocument();
    expect(screen.getByText(/Çözücü: UNKNOWN/i)).toBeInTheDocument();
  });

  it("renders Demo verisi badge, draft status, FEASIBLE label, KPIs, and Gantt bars", async () => {
    vi.spyOn(client, "fetchDemoComparison").mockResolvedValue(buildMockResponse());
    render(<App />);

    expect(await screen.findByText("Demo verisi")).toBeInTheDocument();
    expect(screen.getByText(/Taslak — Onay Bekliyor/i)).toBeInTheDocument();
    expect(screen.getByText(/Çözücü: FEASIBLE/i)).toBeInTheDocument();
    expect(screen.getByText(/OEE \(Availability/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /CPS-001 WEAVE L01/i })).toBeInTheDocument();
    expect(screen.getByText("L01")).toBeInTheDocument();
    expect(screen.getByText("F01")).toBeInTheDocument();
  });

  it("switches Gantt view between CP-SAT and EDD and updates detail panel", async () => {
    vi.spyOn(client, "fetchDemoComparison").mockResolvedValue(buildMockResponse());
    render(<App />);

    const cpBar = await screen.findByRole("button", { name: /CPS-002 WEAVE L01/i });
    fireEvent.click(cpBar);
    expect(screen.getByText("CPS-002 — WEAVE")).toBeInTheDocument();
    expect(screen.getByText(/500 m2/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /EDD \(Baz Plan\)/i }));
    expect(await screen.findByRole("button", { name: /EDD-001 WEAVE L02/i })).toBeInTheDocument();
  });

  it("paginates order summary table when orders exceed 10", async () => {
    vi.spyOn(client, "fetchDemoComparison").mockResolvedValue(buildMockResponse());
    render(<App />);

    expect(await screen.findByText("Sayfa 1 / 2")).toBeInTheDocument();
    expect(screen.getByText("D-001")).toBeInTheDocument();
    expect(screen.queryByText("D-011")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Sonraki" }));
    expect(screen.getByText("Sayfa 2 / 2")).toBeInTheDocument();
    expect(screen.getByText("D-011")).toBeInTheDocument();
  });

  it("shows error state and recovers when retry succeeds", async () => {
    const spy = vi
      .spyOn(client, "fetchDemoComparison")
      .mockRejectedValueOnce(new Error("Baglanti reddedildi"))
      .mockResolvedValueOnce(buildMockResponse());

    render(<App />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Baglanti reddedildi");
    fireEvent.click(screen.getByRole("button", { name: "Tekrar Dene" }));

    await waitFor(() => {
      expect(screen.getByText("Demo verisi")).toBeInTheDocument();
    });
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it("runs breakdown scenario, shows frozen/reassigned badges and ARIZA block", async () => {
    vi.spyOn(client, "fetchDemoComparison").mockResolvedValue(buildMockResponse());
    const baseOps = makeOps("RES", "L01", 2);
    const resMock: DemoRescheduleResponse = {
      is_demo_data: true,
      data_disclaimer: "Demo verisi - gercek fabrika basarisi degildir",
      plan_start_utc: "2026-12-14T05:00:00Z",
      site_timezone: "Europe/Istanbul",
      event_time_utc: "2026-12-15T07:00:00Z",
      status: "OPTIMAL",
      solve_time_seconds: 0.35,
      downtimes_applied: [
        {
          machine_code: "L01",
          event_type: "breakdown",
          starts_at_utc: "2026-12-14T07:00:00Z",
          ends_at_utc: "2026-12-14T11:00:00Z",
          reason: "Demo arıza senaryosu",
        },
      ],
      machines: [
        { machine_code: "L01", machine_group: "DOKUMA" },
        { machine_code: "L02", machine_group: "DOKUMA" },
      ],
      warnings: [],
      summary: {
        completed_count: 1,
        in_progress_locked_count: 0,
        in_progress_paused_count: 0,
        reassigned_count: 1,
        shifted_count: 0,
        unchanged_unstarted_count: 0,
        weighted_lateness_delta: 300,
        total_lateness_delta: 60,
        makespan_delta: 120,
        setup_delta: 0,
      },
      original_kpi: buildMockResponse().baseline_kpi,
      rescheduled_kpi: buildMockResponse().optimized_kpi,
      changes: [
        {
          order_no: "RES-001",
          sequence_no: 1,
          operation_code: "WEAVE",
          status: "completed",
          old_machine_code: "L01",
          new_machine_code: "L01",
          old_start_utc: "2026-12-14T05:00:00Z",
          new_start_utc: "2026-12-14T05:00:00Z",
          old_end_utc: "2026-12-14T07:30:00Z",
          new_end_utc: "2026-12-14T07:30:00Z",
          start_shift_minutes: 0,
          end_shift_minutes: 0,
        },
        {
          order_no: "RES-002",
          sequence_no: 1,
          operation_code: "WEAVE",
          status: "reassigned",
          old_machine_code: "L01",
          new_machine_code: "L02",
          old_start_utc: "2026-12-14T08:00:00Z",
          new_start_utc: "2026-12-14T08:30:00Z",
          old_end_utc: "2026-12-14T10:30:00Z",
          new_end_utc: "2026-12-14T11:00:00Z",
          start_shift_minutes: 30,
          end_shift_minutes: 30,
        },
      ],
      original_plan: {
        algorithm: "CP-SAT",
        status: "FEASIBLE",
        is_draft: true,
        is_demo_data: true,
        plan_start_utc: "2026-12-14T05:00:00Z",
        site_timezone: "Europe/Istanbul",
        operations: baseOps,
        order_summaries: makeSummaries(2),
      },
      rescheduled_plan: {
        algorithm: "CP-SAT-RESCHEDULE",
        status: "OPTIMAL",
        is_draft: true,
        is_demo_data: true,
        plan_start_utc: "2026-12-14T05:00:00Z",
        site_timezone: "Europe/Istanbul",
        operations: baseOps,
        order_summaries: makeSummaries(2),
      },
    };
    const resSpy = vi.spyOn(client, "fetchDemoReschedule").mockResolvedValue(resMock);

    render(<App />);
    const btn = await screen.findByRole("button", { name: "Arıza Senaryosu (L03)" });
    fireEvent.click(btn);

    expect(await screen.findByText("Arıza Senaryosu ve Plan Değişiklikleri")).toBeInTheDocument();
    expect(screen.getByText("TAMAMLANDI — SABİT")).toBeInTheDocument();
    expect(screen.getByText("MAKİNE DEĞİŞTİ")).toBeInTheDocument();
    expect(screen.getByText("ARIZA")).toBeInTheDocument();
    expect(resSpy).toHaveBeenCalledTimes(1);
  });
});
