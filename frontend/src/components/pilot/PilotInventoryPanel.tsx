import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  fetchSiteInventoryBalances,
  fetchSiteInventoryTransactions,
  fetchSiteMaterialRequirements,
  recordInventoryTransaction,
  type InventoryBalanceDto,
  type InventoryTransactionDto,
  type InventoryTxType,
  type MaterialRequirementsDto,
} from "../../api/pilotClient";

export interface PilotInventoryPanelProps {
  siteId: string;
  siteTimezone: string;
  permissions: string[];
  csrfToken: string;
  baseUrl?: string;
}

const TX_LABELS: Record<InventoryTxType, string> = {
  receipt: "Giriş (Receipt)",
  issue: "Sarf / Çıkış (Issue)",
  adjustment: "Sayım Düzeltme (Adjustment)",
  reservation: "Rezervasyon",
  release: "Rezervasyon İade",
};

function formatSiteTimestamp(isoString: string, timeZone: string): string {
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) {
    return isoString;
  }
  return dt.toLocaleString("tr-TR", {
    timeZone,
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function PilotInventoryPanel({
  siteId,
  siteTimezone,
  permissions,
  csrfToken,
  baseUrl = "",
}: PilotInventoryPanelProps) {
  const canWriteInventory = permissions.includes("inventory:write");

  const [balances, setBalances] = useState<InventoryBalanceDto[]>([]);
  const [transactions, setTransactions] = useState<InventoryTransactionDto[]>([]);
  const [requirements, setRequirements] = useState<MaterialRequirementsDto | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const [selectedMaterialId, setSelectedMaterialId] = useState<string>("");
  const [txType, setTxType] = useState<InventoryTxType>("receipt");
  const [quantity, setQuantity] = useState<string>("");
  const [referenceCode, setReferenceCode] = useState<string>("");

  const loadInventoryState = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [balData, txData, reqData] = await Promise.all([
        fetchSiteInventoryBalances(siteId, baseUrl),
        fetchSiteInventoryTransactions(siteId, baseUrl),
        fetchSiteMaterialRequirements(siteId, baseUrl),
      ]);
      setBalances(balData);
      setTransactions(txData);
      setRequirements(reqData);
      setSelectedMaterialId((current) => {
        if (current && balData.some((b) => b.material_id === current)) {
          return current;
        }
        return balData[0]?.material_id ?? "";
      });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Stok ve BOM verileri yüklenemedi.");
    } finally {
      setLoading(false);
    }
  }, [baseUrl, siteId]);

  useEffect(() => {
    void loadInventoryState();
  }, [loadInventoryState]);

  async function handleTransactionSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedMaterialId) {
      return;
    }
    const targetBalance = balances.find((b) => b.material_id === selectedMaterialId);
    setSubmitting(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const saved = await recordInventoryTransaction(
        siteId,
        {
          material_id: selectedMaterialId,
          transaction_type: txType,
          quantity: quantity.trim(),
          reference_code: referenceCode.trim() || null,
          expected_row_version: targetBalance?.row_version ?? null,
        },
        csrfToken,
        baseUrl,
      );
      setStatusMsg(
        `${saved.material_code} için ${TX_LABELS[txType]} kaydedildi (Eldeki: ${saved.on_hand ?? "-"}).`,
      );
      setQuantity("");
      setReferenceCode("");
      await loadInventoryState();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Stok hareketi kaydedilemedi.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="pilot-card" aria-label="Stok ve BOM Malzeme İhtiyacı Paneli">
      <div className="pilot-card-header">
        <div>
          <h3>Tesis Stok Bakiyeleri ve Açık Sipariş Malzeme İhtiyacı (BOM)</h3>
          <p className="muted">
            Tüm hareketler satır sürüm kilidi (`row_version`) ve audit log ile atomik olarak kaydedilir.
          </p>
        </div>
      </div>

      {errorMsg && (
        <div role="alert" className="import-error-alert">
          {errorMsg}
        </div>
      )}
      {statusMsg && (
        <div role="status" className="pilot-status-banner">
          {statusMsg}
        </div>
      )}

      {loading && <p className="muted">Stok verileri yükleniyor...</p>}

      {canWriteInventory && balances.length > 0 && (
        <form className="pilot-subform" onSubmit={(e) => void handleTransactionSubmit(e)}>
          <h4>Yeni Stok Hareketi</h4>
          <div className="pilot-form-grid">
            <label>
              Malzeme
              <select
                aria-label="Stok Malzeme Seçimi"
                value={selectedMaterialId}
                onChange={(e) => setSelectedMaterialId(e.target.value)}
              >
                {balances.map((b) => (
                  <option key={b.material_id} value={b.material_id}>
                    {b.material_code} — {b.material_name} ({b.base_uom})
                  </option>
                ))}
              </select>
            </label>
            <label>
              Hareket Tipi
              <select
                aria-label="Stok Hareket Tipi"
                value={txType}
                onChange={(e) => setTxType(e.target.value as InventoryTxType)}
              >
                {(Object.keys(TX_LABELS) as InventoryTxType[]).map((key) => (
                  <option key={key} value={key}>
                    {TX_LABELS[key]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Miktar
              <input
                aria-label="Stok Hareket Miktarı"
                type="number"
                step="0.0001"
                value={quantity}
                onChange={(e) => setQuantity(e.target.value)}
                required
              />
            </label>
            <label>
              Referans Kodu
              <input
                aria-label="Stok Referans Kodu"
                value={referenceCode}
                onChange={(e) => setReferenceCode(e.target.value)}
                placeholder="Örn: IRS-2026-001"
              />
            </label>
          </div>
          <div className="pilot-action-row">
            <button type="submit" className="btn-primary" disabled={submitting}>
              Hareketi Kaydet
            </button>
          </div>
        </form>
      )}

      <div className="pilot-subsection">
        <h4>Tesis Stok Bakiyeleri</h4>
        {balances.length === 0 ? (
          <p className="muted">Bu şirket için henüz malzeme kartı tanımlanmamış.</p>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>Kod</th>
                <th>Malzeme Adı</th>
                <th>Birim</th>
                <th>Eldeki</th>
                <th>Rezerve</th>
                <th>Kullanılabilir</th>
              </tr>
            </thead>
            <tbody>
              {balances.map((b) => (
                <tr key={b.material_id}>
                  <td>
                    <strong>{b.material_code}</strong>
                  </td>
                  <td>{b.material_name}</td>
                  <td>{b.base_uom}</td>
                  <td>{b.on_hand}</td>
                  <td>{b.reserved}</td>
                  <td>{b.available}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {requirements && (
        <div className="pilot-subsection">
          <h4>
            Açık Sipariş Malzeme İhtiyacı ({requirements.open_order_count} sipariş,{" "}
            {requirements.shortage_material_count} eksik kalem)
          </h4>
          {requirements.missing_bom_products.length > 0 && (
            <div role="alert" className="import-error-alert">
              BOM / reçetesi eksik ürünler: {requirements.missing_bom_products.join(", ")}
            </div>
          )}
          {requirements.rows.length === 0 ? (
            <p className="muted">Açık siparişler için hesaplanacak BOM malzeme ihtiyacı yok.</p>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Malzeme</th>
                  <th>Gerekli</th>
                  <th>Kullanılabilir</th>
                  <th>Eksik (Shortage)</th>
                  <th>İlgili Siparişler</th>
                </tr>
              </thead>
              <tbody>
                {requirements.rows.map((r) => (
                  <tr key={r.material_id}>
                    <td>
                      <strong>{r.material_code}</strong> ({r.base_uom})
                    </td>
                    <td>{r.required_quantity}</td>
                    <td>{r.available}</td>
                    <td>
                      {r.is_sufficient ? (
                        <span>Yeterli (0)</span>
                      ) : (
                        <strong>Eksik: {r.shortage_quantity}</strong>
                      )}
                    </td>
                    <td>{r.contributing_orders.join(", ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {transactions.length > 0 && (
        <div className="pilot-subsection">
          <h4>Son Stok Hareketleri</h4>
          <table className="data-table">
            <thead>
              <tr>
                <th>Zaman</th>
                <th>Malzeme</th>
                <th>Tip</th>
                <th>Miktar</th>
                <th>Referans</th>
              </tr>
            </thead>
            <tbody>
              {transactions.map((tx) => (
                <tr key={tx.id}>
                  <td>{formatSiteTimestamp(tx.occurred_at, siteTimezone)}</td>
                  <td>{tx.material_code}</td>
                  <td>{tx.transaction_type}</td>
                  <td>{tx.quantity}</td>
                  <td>{tx.reference_code ?? "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
