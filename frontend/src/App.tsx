import { useCallback, useEffect, useMemo, useState } from "react";
import { fetchDemoComparison, fetchDemoReschedule, fetchRuntimeMode } from "./api/client";
import type {
  DemoCompareResponse,
  DemoRescheduleResponse,
  ScheduledOperationDto,
} from "./api/types";
import { ConstraintsAndWarnings } from "./components/ConstraintsAndWarnings";
import { DemoBanner } from "./components/DemoBanner";
import { GanttChart, operationKey } from "./components/GanttChart";
import { KpiComparisonCards } from "./components/KpiComparisonCards";
import { OperationDetailPanel } from "./components/OperationDetailPanel";
import { OrderSummaryTable } from "./components/OrderSummaryTable";
import { PilotWorkspace } from "./components/pilot/PilotWorkspace";
import { ReschedulePanel } from "./components/ReschedulePanel";

type PlanViewMode = "optimized" | "baseline" | "rescheduled";
type WorkspaceMode = "demo" | "pilot";

export function App() {
  const [workspaceMode, setWorkspaceMode] = useState<WorkspaceMode>("pilot");
  const [runtimeReady, setRuntimeReady] = useState(false);
  const [demoAvailable, setDemoAvailable] = useState(false);
  const [data, setData] = useState<DemoCompareResponse | null>(null);
  const [rescheduleData, setRescheduleData] = useState<DemoRescheduleResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [rescheduling, setRescheduling] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [maxTimeSeconds, setMaxTimeSeconds] = useState<number>(6);
  const [viewMode, setViewMode] = useState<PlanViewMode>("optimized");
  const [selectedOpKey, setSelectedOpKey] = useState<string | null>(null);

  const loadComparison = useCallback(async (timeLimitSec: number) => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const response = await fetchDemoComparison({
        max_time_seconds: timeLimitSec,
        include_downtime: false,
      });
      setData(response);
      const initialPlan = response.optimized_plan ?? response.baseline_plan;
      setViewMode(response.optimized_plan ? "optimized" : "baseline");
      const firstOp = initialPlan.operations[0] ?? null;
      setSelectedOpKey(firstOp ? operationKey(firstOp) : null);
    } catch (err) {
      const message =
        err instanceof Error ? err.message : "Beklenmeyen bir yükleme hatası oluştu.";
      setErrorMsg(message);
    } finally {
      setLoading(false);
    }
  }, []);

  const runBreakdownScenario = useCallback(async (timeLimitSec: number) => {
    setRescheduling(true);
    setErrorMsg(null);
    try {
      const response = await fetchDemoReschedule({
        max_time_seconds: timeLimitSec,
        deviation_weight: 10,
      });
      setRescheduleData(response);
      if (response.rescheduled_plan) {
        setViewMode("rescheduled");
        const firstOp = response.rescheduled_plan.operations[0] ?? null;
        setSelectedOpKey(firstOp ? operationKey(firstOp) : null);
      }
    } catch (err) {
      const message =
        err instanceof Error ? err.message : "Arıza senaryosu çalıştırılamadı.";
      setErrorMsg(message);
    } finally {
      setRescheduling(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    void fetchRuntimeMode().then((runtime) => {
      if (!active) return;
      if (runtime.demo_enabled === true) {
        setDemoAvailable(true);
        setWorkspaceMode("demo");
        void loadComparison(6);
      }
    }).catch(() => { /* Fail closed: do not submit an anonymous demo solve. */ })
      .finally(() => { if (active) setRuntimeReady(true); });
    return () => { active = false; };
  }, [loadComparison]);

  useEffect(() => {
    document.title =
      workspaceMode === "pilot"
        ? "Halı Üretim Planlama — Pilot Çalışma Alanı"
        : "Halı Üretim Planlama — Demo Gantt & Karşılaştırma";
  }, [workspaceMode]);

  const solutionLabel = data?.solution_source === "edd_fallback" ? "EDD (Güvenli Alternatif)" :
    data?.solution_source === "stage1_hybrid" ? "CP-SAT + EDD" : "CP-SAT";

  const activePlan = useMemo(() => {
    if (!data) {
      return null;
    }
    if (viewMode === "rescheduled" && rescheduleData?.rescheduled_plan) {
      return rescheduleData.rescheduled_plan;
    }
    if (viewMode === "optimized" && data.optimized_plan) {
      return data.optimized_plan;
    }
    return data.baseline_plan;
  }, [data, rescheduleData, viewMode]);

  const activeMachineKpis = useMemo(() => {
    if (!data) {
      return [];
    }
    if (viewMode === "rescheduled" && rescheduleData?.rescheduled_kpi) {
      return rescheduleData.rescheduled_kpi.per_machine;
    }
    if (viewMode === "optimized" && data.optimized_kpi) {
      return data.optimized_kpi.per_machine;
    }
    return data.baseline_kpi.per_machine;
  }, [data, rescheduleData, viewMode]);

  const selectedOperation: ScheduledOperationDto | null = useMemo(() => {
    if (!activePlan || !selectedOpKey) {
      return null;
    }
    return activePlan.operations.find((op) => operationKey(op) === selectedOpKey) ?? null;
  }, [activePlan, selectedOpKey]);

  if (!runtimeReady) return <main className="app-shell" role="status">Çalışma ortamı kontrol ediliyor...</main>;

  return (
    <div className="app-shell">
      <header className="app-header">
        <div>
          <h1>Halı Üretim Planlama &amp; Optimizasyon</h1>
          <p className="subtitle">
            {workspaceMode === "pilot"
              ? "Çok Kiracılı Tesis Planlama, Onay, Üretim Takibi ve Optimizasyon Çalışma Alanı"
              : "EDD Baz Çizelge vs OR-Tools CP-SAT Karşılaştırma Çalışma Alanı"}
          </p>
        </div>

        <div className="header-controls">
          <div className="mode-switcher" role="group" aria-label="Çalışma modu">
            {demoAvailable && <button
              type="button"
              className={`btn-tab ${workspaceMode === "demo" ? "tab-active" : ""}`}
              onClick={() => setWorkspaceMode("demo")}
              aria-pressed={workspaceMode === "demo"}
            >
              Demo Modu
            </button>}
            <button
              type="button"
              className={`btn-tab ${workspaceMode === "pilot" ? "tab-active" : ""}`}
              onClick={() => setWorkspaceMode("pilot")}
              aria-pressed={workspaceMode === "pilot"}
            >
              Pilot Çalışma Alanı
            </button>
          </div>

          {workspaceMode === "demo" && (
            <>
              <label htmlFor="solver-time-select">CP-SAT Süre Sınırı:</label>
              <select
                id="solver-time-select"
                value={String(maxTimeSeconds)}
                onChange={(e) => setMaxTimeSeconds(Number(e.target.value))}
                disabled={loading}
              >
                <option value="3">3 sn</option>
                <option value="6">6 sn</option>
                <option value="10">10 sn</option>
              </select>
              <button
                type="button"
                className="btn-primary"
                onClick={() => void loadComparison(maxTimeSeconds)}
                disabled={loading || rescheduling}
              >
                {loading ? "Hesaplanıyor..." : "Yeniden Karşılaştır"}
              </button>
              <button
                type="button"
                className="btn-warn"
                onClick={() => void runBreakdownScenario(maxTimeSeconds)}
                disabled={loading || rescheduling}
              >
                {rescheduling ? "Arıza Planlanıyor..." : "Arıza Senaryosu (L03)"}
              </button>
            </>
          )}
        </div>
      </header>

      {workspaceMode === "pilot" ? (
        <PilotWorkspace />
      ) : (
        <>
          {errorMsg && (
        <section className="error-panel" role="alert">
          <h2>Karşılaştırma yüklenemedi</h2>
          <p>{errorMsg}</p>
          <button
            type="button"
            className="btn-primary"
            onClick={() => void loadComparison(maxTimeSeconds)}
          >
            Tekrar Dene
          </button>
        </section>
      )}

      {loading && !data && (
        <section className="loading-panel" aria-busy="true" aria-live="polite">
          <p>Demo verisi yükleniyor ve EDD / CP-SAT çizelgeleri hesaplanıyor...</p>
        </section>
      )}

      {data && activePlan && (
        <main className="main-content">
          <DemoBanner
            isDemoData={data.is_demo_data}
            dataDisclaimer={data.data_disclaimer}
            optimizedStatus={data.optimized_status}
            solverStatus={data.solver_status}
            solutionSource={data.solution_source}
            solveTimeSeconds={data.solve_time_seconds}
            siteTimezone={data.site_timezone}
          />

          <KpiComparisonCards
            baselineKpi={data.baseline_kpi}
            optimizedKpi={data.optimized_kpi}
            deltas={data.deltas}
            solutionLabel={solutionLabel}
          />

          <section className="plan-switcher" aria-label="Gantt plan seçimi">
            <div className="switcher-buttons" role="group" aria-label="Görüntülenecek plan">
              <button
                type="button"
                className={`btn-tab ${viewMode === "optimized" ? "tab-active" : ""}`}
                onClick={() => setViewMode("optimized")}
                disabled={!data.optimized_plan}
                aria-pressed={viewMode === "optimized"}
              >
                {solutionLabel === "CP-SAT" ? "CP-SAT (Önerilen Taslak)" : solutionLabel}
              </button>
              <button
                type="button"
                className={`btn-tab ${viewMode === "baseline" ? "tab-active" : ""}`}
                onClick={() => setViewMode("baseline")}
                aria-pressed={viewMode === "baseline"}
              >
                EDD (Baz Plan)
              </button>
              {rescheduleData?.rescheduled_plan && (
                <button
                  type="button"
                  className={`btn-tab ${viewMode === "rescheduled" ? "tab-active" : ""}`}
                  onClick={() => setViewMode("rescheduled")}
                  aria-pressed={viewMode === "rescheduled"}
                >
                  Arıza Sonrası Yeniden Plan (Taslak)
                </button>
              )}
            </div>
            <span className="muted">
              Aktif görünüm: <strong>{activePlan.algorithm}</strong> ({activePlan.operations.length}{" "}
              operasyon)
            </span>
          </section>

          <div className="workspace-grid">
            <GanttChart
              plan={activePlan}
              machines={data.machines}
              machineKpis={activeMachineKpis}
              downtimes={
                viewMode === "rescheduled" && rescheduleData
                  ? rescheduleData.downtimes_applied
                  : data.downtimes
              }
              includeDowntime={viewMode === "rescheduled" ? true : data.include_downtime}
              selectedOpKey={selectedOpKey}
              onSelectOperation={(op) => setSelectedOpKey(operationKey(op))}
            />
            <OperationDetailPanel
              operation={selectedOperation}
              algorithm={activePlan.algorithm}
              siteTimezone={data.site_timezone}
              isDraft={activePlan.is_draft}
            />
          </div>

          {rescheduleData && <ReschedulePanel reschedule={rescheduleData} />}

          <OrderSummaryTable
            baselineSummaries={data.baseline_plan.order_summaries}
            optimizedSummaries={data.optimized_plan?.order_summaries ?? null}
            solutionLabel={solutionLabel}
            siteTimezone={data.site_timezone}
          />

          <ConstraintsAndWarnings
            constraints={data.constraints_applied}
            warnings={data.warnings}
          />
        </main>
      )}
        </>
      )}
    </div>
  );
}

export default App;
