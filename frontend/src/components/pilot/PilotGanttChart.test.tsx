import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { EnrichedPlanAssignmentDto, PlanScheduleDto } from "../../api/pilotClient";
import { PilotGanttChart } from "./PilotGanttChart";

describe("PilotGanttChart windows", () => {
  it("bounds large render windows and can visit later machines/time and rows", () => {
    const plan: PlanScheduleDto["plan"] = {
      id: "synthetic-plan", site_id: "synthetic-site", plan_name: "Synthetic large schedule",
      version_no: 1, horizon_start: "2026-12-01T00:00:00Z",
      horizon_end: "2026-12-31T00:00:00Z", status: "draft",
      row_version: 1, solver_status: "FEASIBLE", objective_config: {},
      objective_value: null, created_by: "synthetic-planner",
      approved_by: null, approved_at: null, created_at: "2026-11-30T00:00:00Z",
    };
    const machines = Array.from({ length: 25 }, (_, i) => ({
      machine_id: `machine-${i}`, machine_code: `M-${i}`, machine_name: `Machine ${i}`,
      machine_type: "loom", machine_group_code: "loom", assignment_count: 8,
      total_processing_minutes: 60, total_setup_minutes: 0,
    }));
    const assignments: EnrichedPlanAssignmentDto[] = Array.from({ length: 201 }, (_, i) => {
      const machine = machines[i % machines.length];
      const day = i < 100 ? 1 : 20;
      return {
        id: `assignment-${i}`, plan_id: plan.id, order_id: `order-${i}`, order_no: `ORD-${i}`,
        customer_name: "Synthetic", order_priority: 1, requested_due_at: "2026-12-30T00:00:00Z",
        order_line_id: `line-${i}`, line_no: 1, product_id: "p", product_code: "P",
        product_name: "Synthetic product", product_operation_id: "op", sequence_no: 1,
        operation_code: "WEAVE", operation_name: "Dokuma", machine_id: machine.machine_id,
        machine_code: machine.machine_code, machine_name: machine.machine_name, machine_type: "loom",
        machine_group_code: "loom", assigned_quantity: "1.0",
        starts_at: `2026-12-${String(day).padStart(2, "0")}T01:00:00Z`,
        ends_at: `2026-12-${String(day).padStart(2, "0")}T02:00:00Z`,
        duration_minutes: 60, setup_minutes: 0, tardiness_minutes: 0, is_late: false, status: "planned",
      };
    });
    const schedule: PlanScheduleDto = {
      plan, site_timezone: "UTC", machines, assignments,
      kpis: { assignment_count: 201, order_count: 201, machine_count: 25, late_orders_count: 0,
        total_tardiness_minutes: 0, total_setup_minutes: 0, total_processing_minutes: 12060, makespan_minutes: 30000 },
      constraints_applied: [], assumptions_and_warnings: ["Synthetic only"],
    };
    const { container } = render(<PilotGanttChart schedule={schedule} siteTimezone="UTC" />);
    expect(container.querySelectorAll(".pilot-gantt-row")).toHaveLength(20);
    expect(container.querySelectorAll(".pilot-gantt-bar")).toHaveLength(80);
    fireEvent.click(screen.getByRole("button", { name: "Sonraki makineler" }));
    expect(container.querySelectorAll(".pilot-gantt-row")).toHaveLength(5);
    expect(container.querySelectorAll(".pilot-gantt-bar")).toHaveLength(20);
    fireEvent.click(screen.getByRole("button", { name: "Sonraki 14 gün" }));
    expect(container.querySelectorAll(".pilot-gantt-bar")).toHaveLength(20);
    fireEvent.click(screen.getByRole("button", { name: "Tablo Görünümü" }));
    const table = screen.getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(101);
    fireEvent.click(screen.getByRole("button", { name: "Sonraki atamalar" }));
    fireEvent.click(screen.getByRole("button", { name: "Sonraki atamalar" }));
    expect(within(table).getAllByRole("row")).toHaveLength(2);
    expect(within(table).getByText("ORD-200")).toBeInTheDocument();
  });
});
