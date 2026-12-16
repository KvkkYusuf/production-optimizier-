import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ImportCommitResponse, ImportPreviewResponse } from "../api/importClient";
import { ImportWizard } from "./ImportWizard";

describe("ImportWizard", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("displays row errors from preview and keeps commit disabled", async () => {
    const mockPreview: ImportPreviewResponse = {
      job_id: "11111111-1111-1111-1111-111111111111",
      site_id: "22222222-2222-2222-2222-222222222222",
      entity_type: "orders",
      idempotency_key: "imp-test-key-01",
      status: "preview",
      file_format: "csv",
      total_rows: 2,
      valid_rows: 1,
      error_rows: 1,
      can_commit: false,
      already_committed: false,
      preview_rows: [
        {
          row_number: 2,
          order_no: "ORD-101",
          customer_name: "Musteri 1",
          product_code: "P-101",
          quantity: "100",
          uom: "m2",
        },
      ],
      errors: [
        {
          row_number: 3,
          field: "customer_name",
          code: "FORMULA_INJECTION",
          message: "Cell 'customer_name' contains forbidden formula prefix.",
        },
      ],
      errors_truncated: false,
    };

    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify(mockPreview), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    render(
      <ImportWizard
        siteId="22222222-2222-2222-2222-222222222222"
        csrfToken="csrf-secret-token"
      />,
    );

    const fileInput = screen.getByLabelText("Dosya (.csv / .xlsx)");
    const file = new File(["order_no\nORD-101\n"], "orders.csv", { type: "text/csv" });
    fireEvent.change(fileInput, { target: { files: [file] } });

    fireEvent.click(screen.getByRole("button", { name: "Ön İzle ve Doğrula" }));

    await waitFor(() => {
      expect(screen.getByText("FORMULA_INJECTION")).toBeInTheDocument();
    });
    expect(screen.getByText("Toplam Satır: 2")).toBeInTheDocument();
    expect(screen.getByText("Geçerli: 1")).toBeInTheDocument();
    expect(screen.getByText("Hatalı: 1")).toBeInTheDocument();

    const commitBtn = screen.getByRole("button", { name: "Veritabanına Aktar" });
    expect(commitBtn).toBeDisabled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("commits valid preview with CSRF header and shows confirmation summary", async () => {
    const validPreview: ImportPreviewResponse = {
      job_id: "33333333-3333-3333-3333-333333333333",
      site_id: "22222222-2222-2222-2222-222222222222",
      entity_type: "products",
      idempotency_key: "imp-test-key-02",
      status: "preview",
      file_format: "xlsx",
      total_rows: 1,
      valid_rows: 1,
      error_rows: 0,
      can_commit: true,
      already_committed: false,
      preview_rows: [{ row_number: 2, product_code: "P-900", name: "Halı 900", base_uom: "m2" }],
      errors: [],
      errors_truncated: false,
    };
    const commitResp: ImportCommitResponse = {
      job_id: "33333333-3333-3333-3333-333333333333",
      site_id: "22222222-2222-2222-2222-222222222222",
      entity_type: "products",
      idempotency_key: "imp-test-key-02",
      status: "committed",
      idempotent_replay: false,
      inserted_count: 1,
      inserted_lines: 0,
    };

    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify(validPreview), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(commitResp), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );

    render(
      <ImportWizard
        siteId="22222222-2222-2222-2222-222222222222"
        csrfToken="csrf-secret-token"
      />,
    );

    fireEvent.change(screen.getByLabelText("Veri Türü"), { target: { value: "products" } });
    const fileInput = screen.getByLabelText("Dosya (.csv / .xlsx)");
    const file = new File([new Uint8Array([80, 75, 3, 4])], "products.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    fireEvent.change(fileInput, { target: { files: [file] } });

    fireEvent.click(screen.getByRole("button", { name: "Ön İzle ve Doğrula" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Veritabanına Aktar" })).toBeEnabled();
    });

    fireEvent.click(screen.getByRole("button", { name: "Veritabanına Aktar" }));
    await waitFor(() => {
      expect(screen.getByText("3. Aktarım Tamamlandı")).toBeInTheDocument();
    });
    expect(screen.getByText(/Eklenen Kayıt: 1/)).toBeInTheDocument();

    expect(fetchMock).toHaveBeenCalledTimes(2);
    const [, commitInit] = fetchMock.mock.calls[1];
    expect((commitInit?.headers as Record<string, string>)["X-CSRF-Token"]).toBe(
      "csrf-secret-token",
    );
    expect(commitInit?.credentials).toBe("include");
  });
});
