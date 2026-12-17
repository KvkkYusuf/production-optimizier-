import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  archiveMlModel,
  fetchMlDurationReadiness,
  fetchMlModels,
  fetchMlPredictionOptions,
  predictOperationDuration,
  promoteMlModel,
  trainMlModel,
  type DriftSummaryDto,
  type DurationModelEvaluationDto,
  type DurationPredictionDto,
  type MlModelVersionDto,
  type SiteMlPredictionOptionsDto,
} from "../../api/pilotClient";
import { formatSiteDateTime } from "../../utils/formatters";

export interface PilotMlPanelProps {
  siteId: string;
  siteTimezone: string;
  permissions: string[];
  csrfToken: string;
  baseUrl?: string;
}

function driftBadgeInfo(status: DriftSummaryDto["status"]): {
  label: string;
  toneClass: string;
} {
  switch (status) {
    case "healthy":
      return { label: "Sağlıklı (Healthy)", toneClass: "solver-badge-ok" };
    case "warning":
      return { label: "Uyarı (Warning)", toneClass: "solver-badge-warn" };
    case "drift_detected":
      return { label: "Sapma Tespit Edildi", toneClass: "solver-badge-error" };
    default:
      return { label: "Yetersiz Veri", toneClass: "solver-badge-neutral" };
  }
}

function formatMetric(value: number | null, suffix = ""): string {
  if (value === null || Number.isNaN(value)) {
    return "—";
  }
  return `${value.toFixed(2)}${suffix}`;
}

function defaultLocalDatetimeInput(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}`;
}

export function PilotMlPanel({
  siteId,
  siteTimezone,
  permissions,
  csrfToken,
  baseUrl = "",
}: PilotMlPanelProps) {
  const canReadPlans = permissions.includes("plans:read");
  const canCreatePlans = permissions.includes("plans:create");

  const [minSamples, setMinSamples] = useState<number>(30);
  const [evaluation, setEvaluation] = useState<DurationModelEvaluationDto | null>(null);
  const [options, setOptions] = useState<SiteMlPredictionOptionsDto | null>(null);
  const [models, setModels] = useState<MlModelVersionDto[]>([]);
  const [loading, setLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [registryBusy, setRegistryBusy] = useState<boolean>(false);
  const [registryNotice, setRegistryNotice] = useState<string | null>(null);
  const [registryError, setRegistryError] = useState<string | null>(null);

  const [machineId, setMachineId] = useState<string>("");
  const [productId, setProductId] = useState<string>("");
  const [operationId, setOperationId] = useState<string>("");
  const [quantity, setQuantity] = useState<string>("100");
  const [setupMinutes, setSetupMinutes] = useState<string>("0");
  const [plannedStartLocal, setPlannedStartLocal] = useState<string>(defaultLocalDatetimeInput);
  const [predicting, setPredicting] = useState<boolean>(false);
  const [predictError, setPredictError] = useState<string | null>(null);
  const [prediction, setPrediction] = useState<DurationPredictionDto | null>(null);

  const loadMlData = useCallback(
    async (samplesThreshold: number) => {
      if (!canReadPlans) {
        return;
      }
      setLoading(true);
      setErrorMsg(null);
      try {
        const [evalResp, optsResp, modelsResp] = await Promise.all([
          fetchMlDurationReadiness(siteId, samplesThreshold, baseUrl),
          fetchMlPredictionOptions(siteId, baseUrl),
          fetchMlModels(siteId, baseUrl),
        ]);
        setEvaluation(evalResp);
        setOptions(optsResp);
        setModels(modelsResp);
        setMachineId((prev) =>
          prev && optsResp.machines.some((m) => m.id === prev)
            ? prev
            : (optsResp.machines[0]?.id ?? ""),
        );
        setProductId((prev) =>
          prev && optsResp.products.some((p) => p.id === prev)
            ? prev
            : (optsResp.products[0]?.id ?? ""),
        );
        setOperationId((prev) =>
          prev && optsResp.operations.some((op) => op.id === prev)
            ? prev
            : (optsResp.operations[0]?.id ?? ""),
        );
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "ML değerlendirme verileri alınamadı.");
      } finally {
        setLoading(false);
      }
    },
    [baseUrl, canReadPlans, siteId],
  );

  useEffect(() => {
    setPrediction(null);
    setPredictError(null);
    void loadMlData(minSamples);
    // Load on mount or siteId change; minSamples changes use the explicit refresh button.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteId, canReadPlans, baseUrl]);

  const matchedCapability = useMemo(() => {
    if (!options || !machineId || !operationId) {
      return null;
    }
    const exact = options.capabilities.find(
      (c) =>
        c.machine_id === machineId &&
        c.product_id === productId &&
        c.operation_id === operationId,
    );
    if (exact) {
      return exact;
    }
    return (
      options.capabilities.find(
        (c) =>
          c.machine_id === machineId &&
          c.product_id === null &&
          c.operation_id === operationId,
      ) ?? null
    );
  }, [machineId, operationId, options, productId]);

  const selectedProduct = useMemo(
    () => options?.products.find((p) => p.id === productId) ?? null,
    [options, productId],
  );

  async function handlePredictSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!machineId || !productId || !operationId) {
      setPredictError("Makine, ürün ve operasyon seçimi zorunludur.");
      return;
    }
    const qtyNum = Number(quantity);
    if (!Number.isFinite(qtyNum) || qtyNum <= 0) {
      setPredictError("Miktar sıfırdan büyük olmalıdır.");
      return;
    }
    const setupNum = Number(setupMinutes);
    if (!Number.isInteger(setupNum) || setupNum < 0) {
      setPredictError("Hazırlık süresi 0 veya pozitif tam sayı olmalıdır.");
      return;
    }
    const parsedDate = new Date(plannedStartLocal);
    if (Number.isNaN(parsedDate.getTime())) {
      setPredictError("Geçerli bir planlanan başlangıç tarihi girin.");
      return;
    }

    setPredicting(true);
    setPredictError(null);
    try {
      const resp = await predictOperationDuration(
        siteId,
        {
          machine_id: machineId,
          product_id: productId,
          operation_id: operationId,
          quantity: quantity.trim(),
          planned_start_utc: parsedDate.toISOString(),
          setup_minutes: setupNum,
          min_samples: minSamples,
        },
        csrfToken,
        baseUrl,
      );
      setPrediction(resp);
    } catch (err) {
      setPredictError(err instanceof Error ? err.message : "Süre tahmini hesaplanamadı.");
    } finally {
      setPredicting(false);
    }
  }

  async function handleTrainModel() {
    setRegistryBusy(true);
    setRegistryError(null);
    setRegistryNotice(null);
    try {
      const trained = await trainMlModel(siteId, { min_samples: minSamples }, csrfToken, baseUrl);
      setRegistryNotice(
        trained.model_beats_baseline
          ? `${trained.version_tag} eğitildi (Durum: ${trained.status}).`
          : `${trained.version_tag} eğitildi ancak baz oranı geçemediği için reddedildi (rejected).`,
      );
      await loadMlData(minSamples);
    } catch (err) {
      setRegistryError(err instanceof Error ? err.message : "Model eğitilemedi.");
    } finally {
      setRegistryBusy(false);
    }
  }

  async function handlePromoteModel(modelId: string) {
    setRegistryBusy(true);
    setRegistryError(null);
    setRegistryNotice(null);
    try {
      const promoted = await promoteMlModel(siteId, modelId, csrfToken, baseUrl);
      setRegistryNotice(`${promoted.version_tag} tesisin aktif ML süre modeli yapıldı.`);
      await loadMlData(minSamples);
    } catch (err) {
      setRegistryError(err instanceof Error ? err.message : "Model aktive edilemedi.");
    } finally {
      setRegistryBusy(false);
    }
  }

  async function handleArchiveModel(modelId: string) {
    setRegistryBusy(true);
    setRegistryError(null);
    setRegistryNotice(null);
    try {
      const archived = await archiveMlModel(siteId, modelId, csrfToken, baseUrl);
      setRegistryNotice(`${archived.version_tag} arşivlendi.`);
      await loadMlData(minSamples);
    } catch (err) {
      setRegistryError(err instanceof Error ? err.message : "Model arşivlenemedi.");
    } finally {
      setRegistryBusy(false);
    }
  }

  if (!canReadPlans) {
    return (
      <section className="pilot-card">
        <p role="alert">ML süre değerlendirmesi için plan okuma yetkisi (`plans:read`) gereklidir.</p>
      </section>
    );
  }

  const driftInfo = evaluation ? driftBadgeInfo(evaluation.drift.status) : null;

  return (
    <section className="pilot-card" aria-label="ML Süre Tahmini ve Drift İzleme">
      <div className="pilot-card-header">
        <div>
          <h3>ML İşlem Süresi Değerlendirmesi ve Güvenli Tahmin</h3>
          <p className="muted">
            ML modeli yalnızca kronolojik doğrulama kapısını ve baz oran (standard_rates) kıyasını
            geçtiğinde önerilir; aksi durumda otomatik olarak standart makine hızına döner. Tesis
            saat dilimi: <strong>{siteTimezone}</strong>
          </p>
        </div>
        <div className="pilot-inline-controls">
          <label>
            Min. Örnek
            <input
              type="number"
              aria-label="Minimum Örnek Sayısı"
              min={10}
              max={1000}
              value={minSamples}
              onChange={(e) => {
                const v = Number(e.target.value);
                if (Number.isFinite(v)) {
                  setMinSamples(Math.max(10, Math.min(1000, Math.round(v))));
                }
              }}
            />
          </label>
          <button
            type="button"
            className="btn-secondary"
            disabled={loading}
            onClick={() => void loadMlData(minSamples)}
          >
            {loading ? "Yükleniyor..." : "Değerlendirmeyi Yenile"}
          </button>
        </div>
      </div>

      {errorMsg && (
        <div role="alert" className="import-error-alert">
          {errorMsg}
        </div>
      )}

      {evaluation && (
        <>
          <div className="pilot-kpi-strip" aria-label="ML Özet Metrikleri">
            <div className="pilot-kpi-pill">
              <span className="muted">
                Önerilen Mod ({evaluation.active_model_version ?? evaluation.model_version})
              </span>
              <span
                className={`solver-badge ${
                  evaluation.active_model_version ||
                  evaluation.recommended_mode === "ml_duration_model"
                    ? "solver-badge-ok"
                    : "solver-badge-warn"
                }`}
              >
                {evaluation.active_model_version
                  ? `Aktif Kayıtlı Model (${evaluation.active_model_version})`
                  : evaluation.recommended_mode === "ml_duration_model"
                    ? "ML Süre Modeli Aktif"
                    : "Standart Makine Hızı (Fallback)"}
              </span>
            </div>

            <div className="pilot-kpi-pill">
              <span className="muted">Veri Hazırlığı</span>
              <strong>
                {evaluation.readiness.usable_records} / {evaluation.readiness.total_records} kayıt
              </strong>
              <span className="muted">
                {evaluation.readiness.distinct_machines} makine •{" "}
                {evaluation.readiness.distinct_products} ürün •{" "}
                {evaluation.readiness.span_days.toFixed(1)} gün
              </span>
              <span className="muted">
                Eksik desen: {evaluation.readiness.missing_pattern_count ?? 0} • Eksik en:{" "}
                {evaluation.readiness.missing_width_count ?? 0}
              </span>
            </div>

            <div className="pilot-kpi-pill">
              <span className="muted">Drift Durumu</span>
              {driftInfo && (
                <span className={`solver-badge ${driftInfo.toneClass}`}>{driftInfo.label}</span>
              )}
              <span className="muted">
                Son {evaluation.drift.recent_sample_count} örnek • Oran:{" "}
                {formatMetric(evaluation.drift.mae_ratio, "x")}
                {evaluation.drift.evaluation_window
                  ? ` (${evaluation.drift.evaluation_window})`
                  : ""}
              </span>
            </div>

            <div className="pilot-kpi-pill">
              <span className="muted">MAE İyileştirme & Konformal Bant</span>
              <strong>
                {evaluation.mae_improvement_ratio !== null
                  ? `%${(evaluation.mae_improvement_ratio * 100).toFixed(1)}`
                  : "—"}
              </strong>
              <span className="muted">
                ±{formatMetric(evaluation.uncertainty_half_width_minutes, " dk")}
              </span>
            </div>
          </div>

          {evaluation.readiness.blocking_reasons.length > 0 && (
            <div className="pilot-transparency-box" role="status">
              <strong>Veri Hazırlığı Engelleyici Nedenler:</strong>
              <ul>
                {evaluation.readiness.blocking_reasons.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
              <p className="muted">
                Eksik zaman damgası: {evaluation.readiness.missing_timestamp_count} • Geçersiz
                süre: {evaluation.readiness.invalid_duration_count} • Eksik kapasite oranı:{" "}
                {evaluation.readiness.missing_rate_count}
              </p>
            </div>
          )}

          <div className="pilot-section-divider">
            <h4>
              Kronolojik Holdout Karşılaştırması (Eğitim: {evaluation.train_count} / Doğrulama:{" "}
              {evaluation.validation_count} / Test: {evaluation.test_count})
            </h4>
            <table className="pilot-table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Test Örneği</th>
                  <th>MAE (dk)</th>
                  <th>RMSE (dk)</th>
                  <th>Bias (dk)</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Standart Hız (Baseline)</td>
                  <td>{evaluation.baseline_test_metrics?.sample_count ?? "—"}</td>
                  <td>{formatMetric(evaluation.baseline_test_metrics?.mae_minutes ?? null)}</td>
                  <td>{formatMetric(evaluation.baseline_test_metrics?.rmse_minutes ?? null)}</td>
                  <td>{formatMetric(evaluation.baseline_test_metrics?.bias_minutes ?? null)}</td>
                </tr>
                <tr>
                  <td>Ridge ML ({evaluation.model_version})</td>
                  <td>{evaluation.ml_test_metrics?.sample_count ?? "—"}</td>
                  <td>{formatMetric(evaluation.ml_test_metrics?.mae_minutes ?? null)}</td>
                  <td>{formatMetric(evaluation.ml_test_metrics?.rmse_minutes ?? null)}</td>
                  <td>{formatMetric(evaluation.ml_test_metrics?.bias_minutes ?? null)}</td>
                </tr>
              </tbody>
            </table>

            {evaluation.feature_names && evaluation.feature_names.length > 0 && (
              <div className="pilot-transparency-box" aria-label="Model Özellikleri">
                <strong>Model Özellikleri ({evaluation.feature_names.length}):</strong>{" "}
                <span className="muted">{evaluation.feature_names.join(", ")}</span>
              </div>
            )}
          </div>

          <div className="pilot-section-divider" aria-label="Model Versiyonları ve Kayıt Defteri">
            <div className="pilot-card-header">
              <div>
                <h4>Model Versiyonları ve Kayıt Defteri</h4>
                <p className="muted">
                  Optimizasyon motoru yalnızca aktif edilen ve baz oranları geçen kayıtlı modeli
                  kullanır.
                </p>
              </div>
              {canCreatePlans && (
                <button
                  type="button"
                  className="btn-primary"
                  disabled={registryBusy || loading}
                  onClick={() => void handleTrainModel()}
                >
                  {registryBusy ? "İşleniyor..." : "Yeni Model Eğit ve Kaydet"}
                </button>
              )}
            </div>

            {registryError && (
              <div role="alert" className="import-error-alert">
                {registryError}
              </div>
            )}
            {registryNotice && (
              <div role="status" className="pilot-status-note">
                {registryNotice}
              </div>
            )}

            {models.length === 0 ? (
              <p className="muted">Bu tesis için henüz kayıtlı ML model versiyonu yok.</p>
            ) : (
              <div className="table-scroll">
                <table className="pilot-table">
                  <thead>
                    <tr>
                      <th>Versiyon</th>
                      <th>Durum</th>
                      <th>Eğitim Zamanı ({siteTimezone})</th>
                      <th>Baz MAE (dk)</th>
                      <th>ML MAE / RMSE (dk)</th>
                      <th>İyileştirme</th>
                      <th>Belirsizlik</th>
                      <th>Drift</th>
                      <th>İşlem</th>
                    </tr>
                  </thead>
                  <tbody>
                    {models.map((m) => {
                      const mDrift = driftBadgeInfo(m.drift.status);
                      const canPromote =
                        canCreatePlans &&
                        m.model_beats_baseline &&
                        (m.status === "candidate" || m.status === "archived");
                      const canArchive =
                        canCreatePlans && (m.status === "active" || m.status === "candidate");
                      return (
                        <tr key={m.id}>
                          <td>
                            <strong>{m.version_tag}</strong> ({m.algorithm})
                          </td>
                          <td>
                            <span className={`status-badge status-badge-${m.status}`}>
                              {m.status}
                            </span>
                          </td>
                          <td>{formatSiteDateTime(m.trained_at, siteTimezone)}</td>
                          <td>{formatMetric(m.baseline_test_metrics?.mae_minutes ?? null)}</td>
                          <td>
                            {formatMetric(m.ml_test_metrics?.mae_minutes ?? null)} /{" "}
                            {formatMetric(m.ml_test_metrics?.rmse_minutes ?? null)}
                          </td>
                          <td>
                            {m.mae_improvement_ratio !== null
                              ? `%${(m.mae_improvement_ratio * 100).toFixed(1)}`
                              : "—"}
                          </td>
                          <td>±{formatMetric(m.uncertainty_half_width_minutes, " dk")}</td>
                          <td>
                            <span className={`solver-badge ${mDrift.toneClass}`}>
                              {mDrift.label}
                            </span>
                          </td>
                          <td className="pilot-actions-cell">
                            {canPromote && (
                              <button
                                type="button"
                                className="btn-primary"
                                disabled={registryBusy}
                                onClick={() => void handlePromoteModel(m.id)}
                              >
                                Aktif Et
                              </button>
                            )}
                            {canArchive && (
                              <button
                                type="button"
                                className="btn-secondary"
                                disabled={registryBusy}
                                onClick={() => void handleArchiveModel(m.id)}
                              >
                                Arşivle
                              </button>
                            )}
                            {!canPromote && !canArchive && "—"}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}

      <div className="pilot-section-divider">
        <form className="pilot-subform" onSubmit={(e) => void handlePredictSubmit(e)}>
          <h4>Operasyon Süresi Tahmin Et (What-If)</h4>
          {options && (
            <div className="pilot-form-grid">
              <label>
                Makine
                <select
                  aria-label="Tahmin Makine Seçimi"
                  value={machineId}
                  onChange={(e) => setMachineId(e.target.value)}
                >
                  {options.machines.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.code} — {m.name}
                    </option>
                  ))}
                </select>
              </label>

              <label>
                Ürün
                <select
                  aria-label="Tahmin Ürün Seçimi"
                  value={productId}
                  onChange={(e) => setProductId(e.target.value)}
                >
                  {options.products.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.code} — {p.name} ({p.base_uom})
                    </option>
                  ))}
                </select>
              </label>

              <label>
                Operasyon
                <select
                  aria-label="Tahmin Operasyon Seçimi"
                  value={operationId}
                  onChange={(e) => setOperationId(e.target.value)}
                >
                  {options.operations.map((op) => (
                    <option key={op.id} value={op.id}>
                      {op.code} — {op.name}
                    </option>
                  ))}
                </select>
              </label>

              <label>
                Miktar {selectedProduct ? `(${selectedProduct.base_uom})` : ""}
                <input
                  type="number"
                  step="any"
                  min="0.01"
                  aria-label="Tahmin Miktarı"
                  value={quantity}
                  onChange={(e) => setQuantity(e.target.value)}
                />
              </label>

              <label>
                Hazırlık Süresi (dk)
                <input
                  type="number"
                  min={0}
                  step={1}
                  aria-label="Tahmin Hazırlık Süresi"
                  value={setupMinutes}
                  onChange={(e) => setSetupMinutes(e.target.value)}
                />
              </label>

              <label>
                Planlanan Başlangıç
                <input
                  type="datetime-local"
                  aria-label="Planlanan Başlangıç Zamanı"
                  value={plannedStartLocal}
                  onChange={(e) => setPlannedStartLocal(e.target.value)}
                />
              </label>
            </div>
          )}

          {options &&
            (matchedCapability ? (
              <p className="muted">
                Eşleşen kapasite oranı: <strong>{matchedCapability.rate_per_hour}</strong> birim/saat
                (varsayılan setup: {matchedCapability.setup_time_minutes} dk)
              </p>
            ) : (
              <p className="muted" role="status">
                Uyarı: Seçili makine/ürün/operasyon kombinasyonu için tanımlı kapasite oranı
                bulunamadı.
              </p>
            ))}

          {predictError && (
            <div role="alert" className="import-error-alert">
              {predictError}
            </div>
          )}

          <button
            type="submit"
            className="btn-primary"
            disabled={predicting || !options || options.machines.length === 0}
          >
            {predicting ? "Hesaplanıyor..." : "Süre Tahmini Hesapla"}
          </button>
        </form>

        {prediction && (
          <div className="pilot-detail-panel" aria-label="Süre Tahmin Sonucu">
            <strong>
              Tahmin Kaynağı:{" "}
              {prediction.source === "ml_ridge_v1"
                ? "ML Ridge Modeli (ml_ridge_v1)"
                : "Standart Hız Yedeği (standard_rate_fallback)"}
            </strong>
            <div className="pilot-detail-grid">
              <div>
                <strong>Nokta Tahmin:</strong> {prediction.point_minutes.toFixed(2)} dk
              </div>
              <div>
                <strong>Güven Aralığı:</strong> [{prediction.lower_minutes.toFixed(2)},{" "}
                {prediction.upper_minutes.toFixed(2)}] dk
              </div>
              <div>
                <strong>Standart Baz Süre:</strong>{" "}
                {prediction.standard_baseline_minutes.toFixed(2)} dk
              </div>
              {prediction.fallback_reason && (
                <div>
                  <strong>Fallback Nedeni:</strong> {prediction.fallback_reason}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
