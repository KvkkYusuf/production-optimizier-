import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  fetchActivePlan,
  fetchCurrentSession,
  fetchOptimizationRuns,
  fetchPlans,
  fetchSites,
  logoutUser,
  type LoginResponseDto,
  type OptimizationRunDto,
  type PlanDto,
  type SiteDto,
  type UserSummaryDto,
} from "../../api/pilotClient";
import { ImportWizard } from "../ImportWizard";
import { PilotExecutionPanel } from "./PilotExecutionPanel";
import { PilotIntegrationsPanel } from "./PilotIntegrationsPanel";
import { PilotInventoryPanel } from "./PilotInventoryPanel";
import { PilotLoginForm } from "./PilotLoginForm";
import { PilotMasterDataPanel } from "./PilotMasterDataPanel";
import { PilotMlPanel } from "./PilotMlPanel";
import { PilotOpsPanel } from "./PilotOpsPanel";
import { PilotOptimizationPanel } from "./PilotOptimizationPanel";
import { PilotPlanBoard } from "./PilotPlanBoard";
import { PilotReschedulePanel } from "./PilotReschedulePanel";

type PilotTab =
  | "plans"
  | "master_data"
  | "optimize"
  | "reschedule"
  | "execution"
  | "inventory"
  | "ml"
  | "integrations"
  | "ops"
  | "import";

export interface PilotWorkspaceProps {
  baseUrl?: string;
}

interface SessionState {
  user: UserSummaryDto;
  csrfToken: string;
}

export function PilotWorkspace({ baseUrl = "" }: PilotWorkspaceProps) {
  const [checkingSession, setCheckingSession] = useState<boolean>(true);
  const [session, setSession] = useState<SessionState | null>(null);
  const [sites, setSites] = useState<SiteDto[]>([]);
  const [selectedSiteId, setSelectedSiteId] = useState<string>("");
  const [plans, setPlans] = useState<PlanDto[]>([]);
  const requestGeneration = useRef(0);
  const [planPageCount, setPlanPageCount] = useState(0);
  const [planOffset, setPlanOffset] = useState(0);
  const [nextPlanOffset, setNextPlanOffset] = useState<number | null>(null);
  const [runs, setRuns] = useState<OptimizationRunDto[]>([]);
  const [activeTab, setActiveTab] = useState<PilotTab>("plans");
  const [focusedPlanId, setFocusedPlanId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadSiteResources = useCallback(
    async (siteId: string, offset = 0) => {
      const generation = ++requestGeneration.current;
      if (!siteId) {
        setPlans([]);
        setRuns([]);
        return;
      }
      setErrorMsg(null);
      try {
        const [loadedPlans, loadedRuns] = await Promise.all([
          fetchPlans(siteId, baseUrl, offset),
          fetchOptimizationRuns(siteId, baseUrl),
        ]);
        const active = !loadedPlans.items.some((plan) => plan.status === "active")
          && (offset > 0 || loadedPlans.nextOffset !== null) ? await fetchActivePlan(siteId, baseUrl) : null;
        if (generation !== requestGeneration.current) return;
        setPlans(active ? [active, ...loadedPlans.items] : loadedPlans.items);
        setPlanPageCount(loadedPlans.items.length);
        setPlanOffset(offset);
        setNextPlanOffset(loadedPlans.nextOffset);
        setRuns(loadedRuns);
      } catch (err) {
        if (generation === requestGeneration.current) setErrorMsg(err instanceof Error ? err.message : "Tesis verileri yüklenemedi.");
      }
    },
    [baseUrl],
  );

  const initializeAuthenticatedWorkspace = useCallback(
    async (authSession: SessionState) => {
      setSession(authSession);
      setErrorMsg(null);
      try {
        const availableSites = await fetchSites(baseUrl);
        setSites(availableSites);
        const firstSiteId = availableSites[0]?.id ?? "";
        setSelectedSiteId(firstSiteId);
        await loadSiteResources(firstSiteId);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "Yetkili tesisler alınamadı.");
      }
    },
    [baseUrl, loadSiteResources],
  );

  useEffect(() => {
    let active = true;
    const probe = async () => {
      try {
        const me = await fetchCurrentSession(baseUrl);
        if (!active) {
          return;
        }
        if (me) {
          await initializeAuthenticatedWorkspace({
            user: me.user,
            csrfToken: me.csrf_token,
          });
        }
      } catch (err) {
        if (active) {
          setErrorMsg(err instanceof Error ? err.message : "Oturum durumu doğrulanamadı.");
        }
      } finally {
        if (active) {
          setCheckingSession(false);
        }
      }
    };
    void probe();
    return () => {
      active = false;
    };
  }, [baseUrl, initializeAuthenticatedWorkspace]);

  const handleLoginSuccess = (resp: LoginResponseDto) => {
    void initializeAuthenticatedWorkspace({
      user: resp.user,
      csrfToken: resp.csrf_token,
    });
  };

  const handleSiteChange = (siteId: string) => {
    setPlans([]);
    setRuns([]);
    setPlanOffset(0);
    setNextPlanOffset(null);
    setPlanPageCount(0);
    setFocusedPlanId(null);
    setSelectedSiteId(siteId);
    void loadSiteResources(siteId);
  };

  const handleLogout = async () => {
    if (!session) {
      return;
    }
    try {
      await logoutUser(session.csrfToken, baseUrl);
    } finally {
      ++requestGeneration.current;
      setSession(null);
      setSites([]);
      setSelectedSiteId("");
      setPlans([]);
      setRuns([]);
      setActiveTab("plans");
      setErrorMsg(null);
    }
  };

  const selectedSite = useMemo(
    () => sites.find((s) => s.id === selectedSiteId) ?? null,
    [sites, selectedSiteId],
  );

  if (checkingSession) {
    return (
      <section className="loading-panel" aria-busy="true">
        <p>Oturum doğrulanıyor...</p>
      </section>
    );
  }

  if (!session) {
    return <PilotLoginForm onLoginSuccess={handleLoginSuccess} baseUrl={baseUrl} />;
  }

  const canImport = session.user.permissions.includes("imports:execute");

  return (
    <main className="pilot-workspace" aria-label="Pilot Çalışma Alanı">
      <div className="pilot-banner">
        <strong>Pilot Çalışma Alanı — Yetkili Oturum</strong> ({session.user.full_name} /{" "}
        {session.user.role})
      </div>

      <section className="pilot-toolbar">
        <div className="pilot-site-picker">
          <label htmlFor="pilot-site-select">Tesis Seçimi:</label>
          <select
            id="pilot-site-select"
            value={selectedSiteId}
            onChange={(e) => handleSiteChange(e.target.value)}
            disabled={sites.length === 0}
          >
            {sites.map((site) => (
              <option key={site.id} value={site.id}>
                {site.name} ({site.timezone})
              </option>
            ))}
          </select>
        </div>

        <button type="button" className="btn-secondary" onClick={() => void handleLogout()}>
          Çıkış Yap
        </button>
      </section>

      {errorMsg && (
        <div role="alert" className="import-error-alert">
          {errorMsg}
        </div>
      )}

      {!selectedSite ? (
        <p className="muted">Hesabınıza atanmış aktif bir tesis bulunamadı.</p>
      ) : (
        <>
          <div className="pilot-tabs" role="tablist" aria-label="Pilot Modülleri">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "plans"}
              className={`btn-tab ${activeTab === "plans" ? "tab-active" : ""}`}
              onClick={() => setActiveTab("plans")}
            >
              Planlar ve Onay
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "master_data"}
              className={`btn-tab ${activeTab === "master_data" ? "tab-active" : ""}`}
              onClick={() => setActiveTab("master_data")}
            >
              Ana Veri & Siparişler
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "optimize"}
              className={`btn-tab ${activeTab === "optimize" ? "tab-active" : ""}`}
              onClick={() => setActiveTab("optimize")}
            >
              Optimizasyon Çalıştır
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "reschedule"}
              className={`btn-tab ${activeTab === "reschedule" ? "tab-active" : ""}`}
              onClick={() => setActiveTab("reschedule")}
            >
              Arıza & Yeniden Planla
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "execution"}
              className={`btn-tab ${activeTab === "execution" ? "tab-active" : ""}`}
              onClick={() => setActiveTab("execution")}
            >
              Saha & Gerçekleşen KPI
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "inventory"}
              className={`btn-tab ${activeTab === "inventory" ? "tab-active" : ""}`}
              onClick={() => setActiveTab("inventory")}
            >
              Stok & BOM
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "ml"}
              className={`btn-tab ${activeTab === "ml" ? "tab-active" : ""}`}
              onClick={() => setActiveTab("ml")}
            >
              ML Tahmin & Drift
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "integrations"}
              className={`btn-tab ${activeTab === "integrations" ? "tab-active" : ""}`}
              onClick={() => setActiveTab("integrations")}
            >
              OT / ERP İzleme
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "ops"}
              className={`btn-tab ${activeTab === "ops" ? "tab-active" : ""}`}
              onClick={() => setActiveTab("ops")}
            >
              Sistem & SLO
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "import"}
              className={`btn-tab ${activeTab === "import" ? "tab-active" : ""}`}
              onClick={() => setActiveTab("import")}
            >
              Excel / CSV İçe Aktarma
            </button>
          </div>

          {activeTab === "plans" && (
            <>
            <div className="pilot-inline-form" aria-label="Plan sayfaları">
              <button type="button" className="btn-secondary" disabled={planOffset === 0}
                onClick={() => void loadSiteResources(selectedSite.id, Math.max(0, planOffset - 100))}>Önceki planlar</button>
              <span>Planlar {planPageCount ? planOffset + 1 : 0}–{planOffset + planPageCount}{plans.length > planPageCount ? " (+ aktif plan)" : ""}</span>
              <button type="button" className="btn-secondary" disabled={nextPlanOffset === null}
                onClick={() => nextPlanOffset !== null && void loadSiteResources(selectedSite.id, nextPlanOffset)}>Sonraki planlar</button>
            </div>
            <PilotPlanBoard
              key={selectedSite.id}
              siteTimezone={selectedSite.timezone}
              plans={plans}
              permissions={session.user.permissions}
              csrfToken={session.csrfToken}
              onPlansChanged={() => loadSiteResources(selectedSite.id)}
              baseUrl={baseUrl}
              selectedPlanIdOverride={focusedPlanId}
              onClearPlanSelectionOverride={() => setFocusedPlanId(null)}
            />
            </>
          )}

          {activeTab === "master_data" && (
            <PilotMasterDataPanel
              key={selectedSite.id}
              siteId={selectedSite.id}
              siteTimezone={selectedSite.timezone}
              permissions={session.user.permissions}
              csrfToken={session.csrfToken}
              baseUrl={baseUrl}
            />
          )}

          {activeTab === "optimize" && (
            <PilotOptimizationPanel
              key={selectedSite.id}
              siteId={selectedSite.id}
              siteTimezone={selectedSite.timezone}
              runs={runs}
              permissions={session.user.permissions}
              csrfToken={session.csrfToken}
              onRunsChanged={() => loadSiteResources(selectedSite.id)}
              onOpenPlan={(planId) => {
                setFocusedPlanId(planId);
                setActiveTab("plans");
              }}
              baseUrl={baseUrl}
            />
          )}

          {activeTab === "reschedule" && (
            <PilotReschedulePanel
              key={selectedSite.id}
              siteId={selectedSite.id}
              siteTimezone={selectedSite.timezone}
              plans={plans}
              permissions={session.user.permissions}
              csrfToken={session.csrfToken}
              onPlansChanged={() => loadSiteResources(selectedSite.id)}
              onOpenPlan={(planId) => {
                setFocusedPlanId(planId);
                setActiveTab("plans");
              }}
              baseUrl={baseUrl}
            />
          )}

          {activeTab === "execution" && (
            <PilotExecutionPanel
              key={selectedSite.id}
              siteId={selectedSite.id}
              siteTimezone={selectedSite.timezone}
              plans={plans}
              permissions={session.user.permissions}
              csrfToken={session.csrfToken}
              baseUrl={baseUrl}
            />
          )}

          {activeTab === "inventory" && (
            <PilotInventoryPanel
              key={selectedSite.id}
              siteId={selectedSite.id}
              siteTimezone={selectedSite.timezone}
              permissions={session.user.permissions}
              csrfToken={session.csrfToken}
              baseUrl={baseUrl}
            />
          )}

          {activeTab === "ml" && (
            <PilotMlPanel
              key={selectedSite.id}
              siteId={selectedSite.id}
              siteTimezone={selectedSite.timezone}
              permissions={session.user.permissions}
              csrfToken={session.csrfToken}
              baseUrl={baseUrl}
            />
          )}

          {activeTab === "integrations" && (
            <PilotIntegrationsPanel
              key={selectedSite.id}
              siteId={selectedSite.id}
              siteTimezone={selectedSite.timezone}
              permissions={session.user.permissions}
              csrfToken={session.csrfToken}
              baseUrl={baseUrl}
            />
          )}

          {activeTab === "ops" && (
            <PilotOpsPanel
              key={selectedSite.id}
              siteId={selectedSite.id}
              siteTimezone={selectedSite.timezone}
              permissions={session.user.permissions}
              csrfToken={session.csrfToken}
              baseUrl={baseUrl}
            />
          )}

          {activeTab === "import" &&
            (canImport ? (
              <ImportWizard
                siteId={selectedSite.id}
                csrfToken={session.csrfToken}
                baseUrl={baseUrl}
              />
            ) : (
              <section className="pilot-card">
                <p role="alert">Bu tesis için dosya içe aktarma yetkiniz (`imports:execute`) yok.</p>
              </section>
            ))}
        </>
      )}
    </main>
  );
}
