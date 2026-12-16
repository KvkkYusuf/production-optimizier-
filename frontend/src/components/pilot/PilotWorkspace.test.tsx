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
});
