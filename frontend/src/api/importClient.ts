import { ApiError } from "./client";

export type ImportEntityType = "products" | "machines" | "orders";

export interface ImportRowErrorDto {
  row_number: number | null;
  field: string | null;
  code: string;
  message: string;
}

export interface ImportPreviewResponse {
  job_id: string;
  site_id: string;
  entity_type: ImportEntityType;
  idempotency_key: string;
  status: "preview" | "committed" | "failed";
  file_format: "csv" | "xlsx" | null;
  total_rows: number;
  valid_rows: number;
  error_rows: number;
  can_commit: boolean;
  already_committed: boolean;
  preview_rows: Array<Record<string, unknown>>;
  errors: ImportRowErrorDto[];
  errors_truncated: boolean;
}

export interface ImportCommitResponse {
  job_id: string;
  site_id: string;
  entity_type: ImportEntityType;
  idempotency_key: string;
  status: "committed";
  idempotent_replay: boolean;
  inserted_count: number;
  inserted_lines: number;
}

export interface ImportUploadParams {
  siteId: string;
  entityType: ImportEntityType;
  idempotencyKey: string;
  file: File;
  csrfToken: string;
  baseUrl?: string;
}

export function getImportTemplateUrl(entityType: ImportEntityType, baseUrl = ""): string {
  return `${baseUrl}/api/v1/imports/templates/${entityType}`;
}

function buildFormData(params: ImportUploadParams): FormData {
  const formData = new FormData();
  formData.append("site_id", params.siteId);
  formData.append("entity_type", params.entityType);
  formData.append("idempotency_key", params.idempotencyKey);
  formData.append("file", params.file);
  return formData;
}

async function parseImportResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let detail = `İçe aktarma hatası (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string" && body.detail.trim().length > 0) {
        detail = body.detail;
      }
    } catch {
      // Keep generic safe message when response is not JSON.
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

export async function previewImportFile(
  params: ImportUploadParams,
): Promise<ImportPreviewResponse> {
  const response = await fetch(`${params.baseUrl ?? ""}/api/v1/imports/preview`, {
    method: "POST",
    credentials: "include",
    headers: {
      "X-CSRF-Token": params.csrfToken,
      Accept: "application/json",
    },
    body: buildFormData(params),
  });
  return parseImportResponse<ImportPreviewResponse>(response);
}

export async function commitImportFile(
  params: ImportUploadParams,
): Promise<ImportCommitResponse> {
  const response = await fetch(`${params.baseUrl ?? ""}/api/v1/imports/commit`, {
    method: "POST",
    credentials: "include",
    headers: {
      "X-CSRF-Token": params.csrfToken,
      Accept: "application/json",
    },
    body: buildFormData(params),
  });
  return parseImportResponse<ImportCommitResponse>(response);
}
