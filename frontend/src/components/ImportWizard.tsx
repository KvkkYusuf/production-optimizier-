import { useMemo, useState } from "react";
import {
  commitImportFile,
  getImportTemplateUrl,
  previewImportFile,
  type ImportCommitResponse,
  type ImportEntityType,
  type ImportPreviewResponse,
} from "../api/importClient";

export interface ImportWizardProps {
  siteId: string;
  csrfToken: string;
  baseUrl?: string;
}

function generateIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `imp-${crypto.randomUUID()}`;
  }
  return `imp-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

function formatCellValue(value: unknown): string {
  if (value === null || value === undefined) {
    return "—";
  }
  return String(value);
}

export function ImportWizard({ siteId, csrfToken, baseUrl = "" }: ImportWizardProps) {
  const [entityType, setEntityType] = useState<ImportEntityType>("orders");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [idempotencyKey, setIdempotencyKey] = useState<string>(() => generateIdempotencyKey());
  const [preview, setPreview] = useState<ImportPreviewResponse | null>(null);
  const [commitResult, setCommitResult] = useState<ImportCommitResponse | null>(null);
  const [busy, setBusy] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const previewColumns = useMemo(() => {
    if (!preview || preview.preview_rows.length === 0) {
      return [];
    }
    return Object.keys(preview.preview_rows[0]);
  }, [preview]);

  const handleEntityChange = (nextType: ImportEntityType) => {
    setEntityType(nextType);
    setPreview(null);
    setCommitResult(null);
    setErrorMsg(null);
    setIdempotencyKey(generateIdempotencyKey());
  };

  const handleFileChange = (file: File | null) => {
    setSelectedFile(file);
    setPreview(null);
    setCommitResult(null);
    setErrorMsg(null);
    setIdempotencyKey(generateIdempotencyKey());
  };

  const handlePreview = async () => {
    if (!selectedFile) {
      setErrorMsg("Lütfen .csv veya .xlsx uzantılı bir dosya seçin.");
      return;
    }
    setBusy(true);
    setErrorMsg(null);
    setCommitResult(null);
    try {
      const response = await previewImportFile({
        siteId,
        entityType,
        idempotencyKey,
        file: selectedFile,
        csrfToken,
        baseUrl,
      });
      setPreview(response);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Dosya ön izleme doğrulaması başarısız oldu.",
      );
    } finally {
      setBusy(false);
    }
  };

  const handleCommit = async () => {
    if (!selectedFile || !preview || !preview.can_commit) {
      return;
    }
    setBusy(true);
    setErrorMsg(null);
    try {
      const response = await commitImportFile({
        siteId,
        entityType,
        idempotencyKey,
        file: selectedFile,
        csrfToken,
        baseUrl,
      });
      setCommitResult(response);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Veritabanına aktarım sırasında hata oluştu.",
      );
    } finally {
      setBusy(false);
    }
  };

  const commitDisabled =
    busy ||
    !selectedFile ||
    !preview ||
    !preview.can_commit ||
    preview.error_rows > 0 ||
    preview.valid_rows === 0 ||
    commitResult !== null;

  return (
    <section className="import-wizard" aria-label="Excel ve CSV Veri İçe Aktarma Sihirbazı">
      <h2>Excel / CSV Veri İçe Aktarma Sihirbazı</h2>

      <div className="import-step-1">
        <label htmlFor="import-entity-select">Veri Türü</label>
        <select
          id="import-entity-select"
          value={entityType}
          onChange={(e) => handleEntityChange(e.target.value as ImportEntityType)}
          disabled={busy}
        >
          <option value="orders">Siparişler</option>
          <option value="machines">Makineler</option>
          <option value="products">Ürünler</option>
        </select>

        <a
          href={getImportTemplateUrl(entityType, baseUrl)}
          download={`${entityType}-template.csv`}
        >
          Örnek CSV Şablonunu İndir
        </a>

        <label htmlFor="import-file-input">Dosya (.csv / .xlsx)</label>
        <input
          id="import-file-input"
          type="file"
          accept=".csv,.xlsx"
          onChange={(e) => handleFileChange(e.target.files?.[0] ?? null)}
          disabled={busy}
        />

        <button
          type="button"
          onClick={() => void handlePreview()}
          disabled={busy || !selectedFile}
        >
          Ön İzle ve Doğrula
        </button>
      </div>

      {errorMsg && (
        <div role="alert" className="import-error-alert">
          {errorMsg}
        </div>
      )}

      {preview && (
        <div className="import-step-2">
          <h3>2. Doğrulama ve Ön İzleme</h3>
          <div className="import-counters">
            <span>Toplam Satır: {preview.total_rows}</span>
            <span>Geçerli: {preview.valid_rows}</span>
            <span>Hatalı: {preview.error_rows}</span>
          </div>

          {preview.already_committed && (
            <p role="status">Bu içe aktarma anahtarı daha önce veritabanına işlendi.</p>
          )}

          {preview.errors.length > 0 && (
            <div className="import-errors-section">
              <h4>Satır Hataları</h4>
              {preview.errors_truncated && (
                <p>Yalnızca ilk {preview.errors.length} hata gösteriliyor.</p>
              )}
              <table>
                <thead>
                  <tr>
                    <th>Satır</th>
                    <th>Alan</th>
                    <th>Kod</th>
                    <th>Hata Mesajı</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.errors.map((err, idx) => (
                    <tr key={`${err.row_number ?? "hdr"}-${err.code}-${idx}`}>
                      <td>{err.row_number ?? "—"}</td>
                      <td>{err.field ?? "—"}</td>
                      <td>{err.code}</td>
                      <td>{err.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {preview.preview_rows.length > 0 && (
            <div className="import-preview-table">
              <h4>Geçerli Satır Ön İzlemesi</h4>
              <table>
                <thead>
                  <tr>
                    {previewColumns.map((col) => (
                      <th key={col}>{col}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preview.preview_rows.map((row, idx) => (
                    <tr key={idx}>
                      {previewColumns.map((col) => (
                        <td key={col}>{formatCellValue(row[col])}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <button type="button" onClick={() => void handleCommit()} disabled={commitDisabled}>
            Veritabanına Aktar
          </button>
        </div>
      )}

      {commitResult && (
        <div role="status" className="import-step-3">
          <h3>3. Aktarım Tamamlandı</h3>
          <p>
            İş No: {commitResult.job_id} — Eklenen Kayıt: {commitResult.inserted_count}
            {commitResult.inserted_lines > 0
              ? ` (${commitResult.inserted_lines} sipariş kalemi)`
              : ""}
          </p>
          {commitResult.idempotent_replay && (
            <p>İdempotent tekrar: veri zaten işlenmişti, mükerrer kayıt oluşturulmadı.</p>
          )}
        </div>
      )}
    </section>
  );
}
