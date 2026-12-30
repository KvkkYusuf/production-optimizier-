import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  assignMachineShift,
  createMachine,
  createOperation,
  createOrder,
  createOrderLine,
  createProduct,
  createProductFamily,
  createProductOperation,
  createSiteCapability,
  createSiteHoliday,
  createSiteShift,
  fetchOperations,
  fetchProductFamilies,
  fetchProductOperations,
  fetchProducts,
  fetchSiteCapabilities,
  fetchSiteHolidays,
  fetchSiteMachineShifts,
  fetchSiteMachines,
  fetchSiteOrdersOverview,
  fetchSiteShifts,
  type HolidayDto,
  type MachineCapabilityDto,
  type MachineShiftDto,
  type OperationDto,
  type OrderOverviewDto,
  type ProductDto,
  type ProductFamilyDto,
  type ProductOperationDto,
  type ShiftDto,
  type SiteMachineDto,
} from "../../api/pilotClient";
import { formatSiteDateTime } from "../../utils/formatters";

type MasterDataSection = "products" | "machines" | "shifts" | "routings" | "orders";

export interface PilotMasterDataPanelProps {
  siteId: string;
  siteTimezone: string;
  permissions: string[];
  csrfToken: string;
  baseUrl?: string;
}

export function PilotMasterDataPanel({
  siteId,
  siteTimezone,
  permissions,
  csrfToken,
  baseUrl = "",
}: PilotMasterDataPanelProps) {
  const canReadMachines = permissions.includes("machines:read");
  const canWriteMachines = permissions.includes("machines:write");
  const canReadOrders = permissions.includes("orders:read");
  const canWriteOrders = permissions.includes("orders:write");

  const [section, setSection] = useState<MasterDataSection>("products");
  const [loading, setLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  const [families, setFamilies] = useState<ProductFamilyDto[]>([]);
  const [products, setProducts] = useState<ProductDto[]>([]);
  const [operations, setOperations] = useState<OperationDto[]>([]);
  const [machines, setMachines] = useState<SiteMachineDto[]>([]);
  const [capabilities, setCapabilities] = useState<MachineCapabilityDto[]>([]);
  const [shifts, setShifts] = useState<ShiftDto[]>([]);
  const [machineShifts, setMachineShifts] = useState<MachineShiftDto[]>([]);
  const [holidays, setHolidays] = useState<HolidayDto[]>([]);
  const [orders, setOrders] = useState<OrderOverviewDto[]>([]);
  const [orderOffset, setOrderOffset] = useState(0);
  const [nextOrderOffset, setNextOrderOffset] = useState<number | null>(null);
  const [selectedRoutingProductId, setSelectedRoutingProductId] = useState<string>("");
  const [productRoutings, setProductRoutings] = useState<ProductOperationDto[]>([]);

  // Forms state
  const [famName, setFamName] = useState<string>("");
  const [prodCode, setProdCode] = useState<string>("");
  const [prodName, setProdName] = useState<string>("");
  const [prodUom, setProdUom] = useState<string>("m2");
  const [prodFamilyId, setProdFamilyId] = useState<string>("");
  const [opCode, setOpCode] = useState<string>("");
  const [opName, setOpName] = useState<string>("");

  const [machCode, setMachCode] = useState<string>("");
  const [machName, setMachName] = useState<string>("");
  const [machType, setMachType] = useState<string>("loom");
  const [capMachineId, setCapMachineId] = useState<string>("");
  const [capProductId, setCapProductId] = useState<string>("");
  const [capOperationId, setCapOperationId] = useState<string>("");
  const [capRate, setCapRate] = useState<string>("45");
  const [capUom, setCapUom] = useState<string>("m2");

  const [shiftName, setShiftName] = useState<string>("");
  const [shiftStart, setShiftStart] = useState<string>("08:00");
  const [shiftEnd, setShiftEnd] = useState<string>("16:00");
  const [shiftOvernight, setShiftOvernight] = useState<boolean>(false);
  const [msMachineId, setMsMachineId] = useState<string>("");
  const [msShiftId, setMsShiftId] = useState<string>("");
  const [msWeekday, setMsWeekday] = useState<string>("1");
  const [holidayDay, setHolidayDay] = useState<string>("2026-12-25");

  const [rtOpId, setRtOpId] = useState<string>("");
  const [rtSeq, setRtSeq] = useState<string>("10");
  const [rtSetup, setRtSetup] = useState<string>("15");

  const [ordNo, setOrdNo] = useState<string>("");
  const [ordCust, setOrdCust] = useState<string>("");
  const [ordDate, setOrdDate] = useState<string>("2026-12-17");
  const [ordDue, setOrdDue] = useState<string>("2026-12-24T17:00");
  const [ordPriority, setOrdPriority] = useState<string>("3");
  const [lineOrderId, setLineOrderId] = useState<string>("");
  const [lineNo, setLineNo] = useState<string>("1");
  const [lineProductId, setLineProductId] = useState<string>("");
  const [lineQty, setLineQty] = useState<string>("100");
  const [lineDoneQty, setLineDoneQty] = useState<string>("0");

  const loadMasterData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      if (canReadMachines) {
        const [fams, prods, ops, machs, caps, shs, mshs, hols] = await Promise.all([
          fetchProductFamilies(baseUrl),
          fetchProducts(baseUrl),
          fetchOperations(baseUrl),
          fetchSiteMachines(siteId, baseUrl),
          fetchSiteCapabilities(siteId, baseUrl),
          fetchSiteShifts(siteId, baseUrl),
          fetchSiteMachineShifts(siteId, baseUrl),
          fetchSiteHolidays(siteId, baseUrl),
        ]);
        setFamilies(fams);
        setProducts(prods);
        setOperations(ops);
        setMachines(machs);
        setCapabilities(caps);
        setShifts(shs);
        setMachineShifts(mshs);
        setHolidays(hols);
        if (!selectedRoutingProductId && prods[0]) {
          setSelectedRoutingProductId(prods[0].id);
        }
        if (!capMachineId && machs[0]) {
          setCapMachineId(machs[0].id);
        }
        if (!msMachineId && machs[0]) {
          setMsMachineId(machs[0].id);
        }
        if (!msShiftId && shs[0]) {
          setMsShiftId(shs[0].id);
        }
        if (!rtOpId && ops[0]) {
          setRtOpId(ops[0].id);
        }
        if (!lineProductId && prods[0]) {
          setLineProductId(prods[0].id);
        }
      }
      if (canReadOrders) {
        const page = await fetchSiteOrdersOverview(siteId, baseUrl, orderOffset);
        setOrders(page.items);
        setNextOrderOffset(page.nextOffset);
        if ((!lineOrderId || !page.items.some((o) => o.id === lineOrderId)) && page.items[0]) {
          setLineOrderId(page.items[0].id);
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Ana veri ve siparişler yüklenemedi.");
    } finally {
      setLoading(false);
    }
  }, [
    baseUrl,
    canReadMachines,
    canReadOrders,
    capMachineId,
    lineOrderId,
    orderOffset,
    lineProductId,
    msMachineId,
    msShiftId,
    rtOpId,
    selectedRoutingProductId,
    siteId,
  ]);

  useEffect(() => {
    void loadMasterData();
  }, [loadMasterData]);

  useEffect(() => {
    if (!canReadMachines || !selectedRoutingProductId) {
      setProductRoutings([]);
      return;
    }
    let active = true;
    void fetchProductOperations(selectedRoutingProductId, baseUrl)
      .then((rows) => {
        if (active) {
          setProductRoutings(rows);
        }
      })
      .catch(() => {
        if (active) {
          setProductRoutings([]);
        }
      });
    return () => {
      active = false;
    };
  }, [baseUrl, canReadMachines, selectedRoutingProductId]);

  const handleCreateFamily = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!famName.trim()) {
      return;
    }
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await createProductFamily({ name: famName.trim() }, csrfToken, baseUrl);
      setFamName("");
      setActionMsg("Ürün ailesi eklendi.");
      await loadMasterData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Ürün ailesi eklenemedi.");
    }
  };

  const handleCreateProduct = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!prodCode.trim() || !prodName.trim()) {
      return;
    }
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await createProduct(
        {
          code: prodCode.trim(),
          name: prodName.trim(),
          base_uom: prodUom.trim(),
          family_id: prodFamilyId || null,
        },
        csrfToken,
        baseUrl,
      );
      setProdCode("");
      setProdName("");
      setActionMsg("Ürün kartı eklendi.");
      await loadMasterData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Ürün kartı eklenemedi.");
    }
  };

  const handleCreateOperation = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!opCode.trim() || !opName.trim()) {
      return;
    }
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await createOperation({ code: opCode.trim(), name: opName.trim() }, csrfToken, baseUrl);
      setOpCode("");
      setOpName("");
      setActionMsg("Operasyon eklendi.");
      await loadMasterData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Operasyon eklenemedi.");
    }
  };

  const handleCreateMachine = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!machCode.trim() || !machName.trim()) {
      return;
    }
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await createMachine(
        {
          site_id: siteId,
          code: machCode.trim(),
          name: machName.trim(),
          machine_type: machType.trim(),
        },
        csrfToken,
        baseUrl,
      );
      setMachCode("");
      setMachName("");
      setActionMsg("Makine eklendi.");
      await loadMasterData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Makine eklenemedi.");
    }
  };

  const handleCreateCapability = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!capMachineId || (!capProductId && !capOperationId)) {
      setErrorMsg("Makine yetkinliği için ürün veya operasyon seçilmelidir.");
      return;
    }
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await createSiteCapability(
        siteId,
        {
          machine_id: capMachineId,
          product_id: capProductId || null,
          operation_id: capOperationId || null,
          rate_per_hour: Number(capRate),
          rate_uom: capUom.trim(),
        },
        csrfToken,
        baseUrl,
      );
      setActionMsg("Makine yetkinliği kaydedildi.");
      await loadMasterData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Makine yetkinliği kaydedilemedi.");
    }
  };

  const handleCreateShift = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!shiftName.trim()) {
      return;
    }
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await createSiteShift(
        siteId,
        {
          name: shiftName.trim(),
          start_time: shiftStart,
          end_time: shiftEnd,
          crosses_midnight: shiftOvernight,
        },
        csrfToken,
        baseUrl,
      );
      setShiftName("");
      setActionMsg("Vardiya tanımlandı.");
      await loadMasterData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Vardiya eklenemedi.");
    }
  };

  const handleAssignMachineShift = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!msMachineId || !msShiftId) {
      return;
    }
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await assignMachineShift(
        siteId,
        { machine_id: msMachineId, shift_id: msShiftId, weekday: Number(msWeekday) },
        csrfToken,
        baseUrl,
      );
      setActionMsg("Makine vardiya ataması eklendi.");
      await loadMasterData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Vardiya ataması yapılamadı.");
    }
  };

  const handleCreateHoliday = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!holidayDay) {
      return;
    }
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await createSiteHoliday(siteId, holidayDay, csrfToken, baseUrl);
      setActionMsg("Tatil günü eklendi.");
      await loadMasterData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Tatil günü eklenemedi.");
    }
  };

  const handleCreateRouting = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!selectedRoutingProductId || !rtOpId) {
      return;
    }
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await createProductOperation(
        selectedRoutingProductId,
        {
          operation_id: rtOpId,
          sequence_no: Number(rtSeq),
          fixed_setup_minutes: Number(rtSetup),
        },
        csrfToken,
        baseUrl,
      );
      const refreshed = await fetchProductOperations(selectedRoutingProductId, baseUrl);
      setProductRoutings(refreshed);
      setActionMsg("Rota adımı eklendi.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Rota adımı eklenemedi.");
    }
  };

  const handleCreateOrder = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!ordNo.trim() || !ordCust.trim()) {
      return;
    }
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await createOrder(
        {
          site_id: siteId,
          order_no: ordNo.trim(),
          customer_name: ordCust.trim(),
          order_date: ordDate,
          requested_due_at: `${ordDue}:00Z`,
          priority: Number(ordPriority),
        },
        csrfToken,
        baseUrl,
      );
      setOrdNo("");
      setOrdCust("");
      setActionMsg("Sipariş oluşturuldu.");
      await loadMasterData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Sipariş oluşturulamadı.");
    }
  };

  const handleCreateOrderLine = async (evt: FormEvent) => {
    evt.preventDefault();
    if (!lineOrderId || !lineProductId) {
      return;
    }
    setErrorMsg(null);
    setActionMsg(null);
    try {
      await createOrderLine(
        lineOrderId,
        {
          line_no: Number(lineNo),
          product_id: lineProductId,
          quantity: Number(lineQty),
          completed_quantity: Number(lineDoneQty),
        },
        csrfToken,
        baseUrl,
      );
      setActionMsg("Sipariş kalemi eklendi.");
      await loadMasterData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Sipariş kalemi eklenemedi.");
    }
  };

  return (
    <section className="pilot-card" aria-label="Ana Veri ve Sipariş Yönetimi">
      <div className="pilot-card-header">
        <div>
          <h3>Ana Veri, Makine Yetkinlikleri, Rotalar ve Sipariş Yönetimi</h3>
          <p className="muted">
            Ürün aileleri, operasyon rotaları, makine hız/yetkinlikleri, vardiya takvimi ve
            sipariş kalemleri ({siteTimezone}).
          </p>
        </div>
        <button
          type="button"
          className="btn-secondary"
          disabled={loading}
          onClick={() => void loadMasterData()}
        >
          {loading ? "Yükleniyor..." : "Yenile"}
        </button>
      </div>

      {!canWriteMachines && !canWriteOrders && (
        <p className="muted">
          Salt okunur mod: değişiklik için planlama (`machines:write` / `orders:write`) yetkisi
          gereklidir.
        </p>
      )}

      {errorMsg && (
        <div role="alert" className="import-error-alert">
          {errorMsg}
        </div>
      )}
      {actionMsg && (
        <div role="status" className="pilot-banner">
          {actionMsg}
        </div>
      )}

      <div className="pilot-tabs" role="tablist" aria-label="Ana Veri Alt Sekmeleri">
        <button
          type="button"
          role="tab"
          aria-selected={section === "products"}
          className={`btn-tab ${section === "products" ? "tab-active" : ""}`}
          onClick={() => setSection("products")}
        >
          Ürün & Operasyon ({products.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={section === "machines"}
          className={`btn-tab ${section === "machines" ? "tab-active" : ""}`}
          onClick={() => setSection("machines")}
        >
          Makine & Yetkinlik ({machines.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={section === "shifts"}
          className={`btn-tab ${section === "shifts" ? "tab-active" : ""}`}
          onClick={() => setSection("shifts")}
        >
          Vardiya & Takvim ({shifts.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={section === "routings"}
          className={`btn-tab ${section === "routings" ? "tab-active" : ""}`}
          onClick={() => setSection("routings")}
        >
          Ürün Rotaları
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={section === "orders"}
          className={`btn-tab ${section === "orders" ? "tab-active" : ""}`}
          onClick={() => setSection("orders")}
        >
          Siparişler & Kalemler ({orders.length})
        </button>
      </div>

      {section === "products" && (
        <div className="pilot-section-divider">
          <h4>Ürün Aileleri ({families.length})</h4>
          {canWriteMachines && (
            <form onSubmit={(e) => void handleCreateFamily(e)} className="pilot-inline-form">
              <input
                type="text"
                aria-label="Ürün Ailesi Adı"
                value={famName}
                onChange={(e) => setFamName(e.target.value)}
                placeholder="Örn: Akrilik Klasik"
                required
              />
              <button type="submit" className="btn-secondary">
                Aile Ekle
              </button>
            </form>
          )}
          <ul>
            {families.map((f) => (
              <li key={f.id}>{f.name}</li>
            ))}
          </ul>

          <h4>Ürünler ({products.length})</h4>
          {canWriteMachines && (
            <form onSubmit={(e) => void handleCreateProduct(e)} className="pilot-inline-form">
              <input
                type="text"
                aria-label="Ürün Kodu"
                value={prodCode}
                onChange={(e) => setProdCode(e.target.value)}
                placeholder="Ürün Kodu"
                required
              />
              <input
                type="text"
                aria-label="Ürün Adı"
                value={prodName}
                onChange={(e) => setProdName(e.target.value)}
                placeholder="Ürün Adı"
                required
              />
              <input
                type="text"
                aria-label="Birim"
                value={prodUom}
                onChange={(e) => setProdUom(e.target.value)}
                placeholder="m2"
                required
              />
              <select
                aria-label="Ürün Ailesi Seç"
                value={prodFamilyId}
                onChange={(e) => setProdFamilyId(e.target.value)}
              >
                <option value="">Aile yok</option>
                {families.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name}
                  </option>
                ))}
              </select>
              <button type="submit" className="btn-primary">
                Ürün Ekle
              </button>
            </form>
          )}
          <table className="pilot-table" aria-label="Ürünler Tablosu">
            <thead>
              <tr>
                <th>Kod</th>
                <th>Ad</th>
                <th>Birim</th>
                <th>Durum</th>
              </tr>
            </thead>
            <tbody>
              {products.map((p) => (
                <tr key={p.id}>
                  <td>{p.code}</td>
                  <td>{p.name}</td>
                  <td>{p.base_uom}</td>
                  <td>{p.is_active ? "Aktif" : "Pasif"}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <h4>Operasyonlar ({operations.length})</h4>
          {canWriteMachines && (
            <form onSubmit={(e) => void handleCreateOperation(e)} className="pilot-inline-form">
              <input
                type="text"
                aria-label="Operasyon Kodu"
                value={opCode}
                onChange={(e) => setOpCode(e.target.value)}
                placeholder="WEAVE"
                required
              />
              <input
                type="text"
                aria-label="Operasyon Adı"
                value={opName}
                onChange={(e) => setOpName(e.target.value)}
                placeholder="Dokuma"
                required
              />
              <button type="submit" className="btn-secondary">
                Operasyon Ekle
              </button>
            </form>
          )}
          <ul>
            {operations.map((o) => (
              <li key={o.id}>
                <code>{o.code}</code> — {o.name}
              </li>
            ))}
          </ul>
        </div>
      )}

      {section === "machines" && (
        <div className="pilot-section-divider">
          <h4>Makineler</h4>
          {canWriteMachines && (
            <form onSubmit={(e) => void handleCreateMachine(e)} className="pilot-inline-form">
              <input
                type="text"
                aria-label="Makine Kodu"
                value={machCode}
                onChange={(e) => setMachCode(e.target.value)}
                placeholder="L03"
                required
              />
              <input
                type="text"
                aria-label="Makine Adı"
                value={machName}
                onChange={(e) => setMachName(e.target.value)}
                placeholder="Dokuma Tezgahı 3"
                required
              />
              <input
                type="text"
                aria-label="Makine Tipi"
                value={machType}
                onChange={(e) => setMachType(e.target.value)}
                placeholder="loom"
                required
              />
              <button type="submit" className="btn-primary">
                Makine Ekle
              </button>
            </form>
          )}
          <table className="pilot-table" aria-label="Makineler Tablosu">
            <thead>
              <tr>
                <th>Kod</th>
                <th>Ad</th>
                <th>Tip</th>
                <th>Durum</th>
              </tr>
            </thead>
            <tbody>
              {machines.map((m) => (
                <tr key={m.id}>
                  <td>{m.code}</td>
                  <td>{m.name}</td>
                  <td>{m.machine_type}</td>
                  <td>{m.status}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <h4>Makine Yetkinlikleri ({capabilities.length})</h4>
          {canWriteMachines && (
            <form onSubmit={(e) => void handleCreateCapability(e)} className="pilot-inline-form">
              <select
                aria-label="Yetkinlik Makine"
                value={capMachineId}
                onChange={(e) => setCapMachineId(e.target.value)}
              >
                {machines.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.code} — {m.name}
                  </option>
                ))}
              </select>
              <select
                aria-label="Yetkinlik Ürün"
                value={capProductId}
                onChange={(e) => setCapProductId(e.target.value)}
              >
                <option value="">Tüm ürünler</option>
                {products.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.code}
                  </option>
                ))}
              </select>
              <select
                aria-label="Yetkinlik Operasyon"
                value={capOperationId}
                onChange={(e) => setCapOperationId(e.target.value)}
              >
                <option value="">Tüm operasyonlar</option>
                {operations.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.code}
                  </option>
                ))}
              </select>
              <input
                type="number"
                step="0.1"
                aria-label="Hız / Saat"
                value={capRate}
                onChange={(e) => setCapRate(e.target.value)}
                required
              />
              <input
                type="text"
                aria-label="Hız Birimi"
                value={capUom}
                onChange={(e) => setCapUom(e.target.value)}
                required
              />
              <button type="submit" className="btn-secondary">
                Yetkinlik Ekle
              </button>
            </form>
          )}
          <table className="pilot-table" aria-label="Yetkinlik Tablosu">
            <thead>
              <tr>
                <th>Makine</th>
                <th>Ürün</th>
                <th>Operasyon</th>
                <th>Hız</th>
              </tr>
            </thead>
            <tbody>
              {capabilities.map((c) => (
                <tr key={c.id}>
                  <td>{c.machine_code}</td>
                  <td>{c.product_code ?? "Tümü"}</td>
                  <td>{c.operation_code ?? "Tümü"}</td>
                  <td>
                    {c.rate_per_hour} {c.rate_uom}/sa
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {section === "shifts" && (
        <div className="pilot-section-divider">
          <h4>Vardiyalar ve Tatiller</h4>
          {canWriteMachines && (
            <>
              <form onSubmit={(e) => void handleCreateShift(e)} className="pilot-inline-form">
                <input
                  type="text"
                  aria-label="Vardiya Adı"
                  value={shiftName}
                  onChange={(e) => setShiftName(e.target.value)}
                  placeholder="Sabah Vardiyası"
                  required
                />
                <input
                  type="time"
                  aria-label="Başlangıç Saati"
                  value={shiftStart}
                  onChange={(e) => setShiftStart(e.target.value)}
                  required
                />
                <input
                  type="time"
                  aria-label="Bitiş Saati"
                  value={shiftEnd}
                  onChange={(e) => setShiftEnd(e.target.value)}
                  required
                />
                <label className="pilot-checkbox-label">
                  <input
                    type="checkbox"
                    checked={shiftOvernight}
                    onChange={(e) => setShiftOvernight(e.target.checked)}
                  />
                  Gece yarısını geçer
                </label>
                <button type="submit" className="btn-primary">
                  Vardiya Ekle
                </button>
              </form>

              <form
                onSubmit={(e) => void handleAssignMachineShift(e)}
                className="pilot-inline-form"
              >
                <select
                  aria-label="Vardiya Makine"
                  value={msMachineId}
                  onChange={(e) => setMsMachineId(e.target.value)}
                >
                  {machines.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.code}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Atanacak Vardiya"
                  value={msShiftId}
                  onChange={(e) => setMsShiftId(e.target.value)}
                >
                  {shifts.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  min={1}
                  max={7}
                  aria-label="Haftanın Günü"
                  value={msWeekday}
                  onChange={(e) => setMsWeekday(e.target.value)}
                />
                <button type="submit" className="btn-secondary">
                  Makineye Ata
                </button>
              </form>

              <form onSubmit={(e) => void handleCreateHoliday(e)} className="pilot-inline-form">
                <input
                  type="date"
                  aria-label="Tatil Günü"
                  value={holidayDay}
                  onChange={(e) => setHolidayDay(e.target.value)}
                />
                <button type="submit" className="btn-secondary">
                  Tatil Ekle
                </button>
              </form>
            </>
          )}
          <p className="muted">
            Makine vardiya atamaları: {machineShifts.length} • Tatil günleri:{" "}
            {holidays.map((h) => h.day).join(", ") || "Yok"}
          </p>
        </div>
      )}

      {section === "routings" && (
        <div className="pilot-section-divider">
          <h4>Ürün Operasyon Rotaları</h4>
          <div className="pilot-inline-form">
            <select
              aria-label="Rota Ürünü Seç"
              value={selectedRoutingProductId}
              onChange={(e) => setSelectedRoutingProductId(e.target.value)}
            >
              {products.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.code} — {p.name}
                </option>
              ))}
            </select>
          </div>
          {canWriteMachines && selectedRoutingProductId && (
            <form onSubmit={(e) => void handleCreateRouting(e)} className="pilot-inline-form">
              <select
                aria-label="Rota Operasyonu"
                value={rtOpId}
                onChange={(e) => setRtOpId(e.target.value)}
              >
                {operations.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.code} — {o.name}
                  </option>
                ))}
              </select>
              <input
                type="number"
                aria-label="Sıra No"
                value={rtSeq}
                onChange={(e) => setRtSeq(e.target.value)}
                required
              />
              <input
                type="number"
                aria-label="Sabit Hazırlık (dk)"
                value={rtSetup}
                onChange={(e) => setRtSetup(e.target.value)}
                required
              />
              <button type="submit" className="btn-primary">
                Rota Adımı Ekle
              </button>
            </form>
          )}
          <table className="pilot-table" aria-label="Ürün Rotası Tablosu">
            <thead>
              <tr>
                <th>Sıra</th>
                <th>Operasyon</th>
                <th>Sabit Hazırlık</th>
                <th>Min Bekleme</th>
              </tr>
            </thead>
            <tbody>
              {productRoutings.map((r) => (
                <tr key={r.id}>
                  <td>{r.sequence_no}</td>
                  <td>
                    {r.operation_code} ({r.operation_name})
                  </td>
                  <td>{r.fixed_setup_minutes} dk</td>
                  <td>{r.min_wait_minutes} dk</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {section === "orders" && (
        <div className="pilot-section-divider">
          <h4>Siparişler, Kalemler, Uyumlu Makineler ve Değişiklik Geçmişi</h4>
          <div className="pilot-inline-form">
            <button type="button" className="btn-secondary" disabled={loading || orderOffset === 0}
              onClick={() => setOrderOffset(Math.max(0, orderOffset - 50))}>Önceki siparişler</button>
            <span>{orderOffset + 1}–{orderOffset + orders.length}</span>
            <button type="button" className="btn-secondary" disabled={loading || nextOrderOffset === null}
              onClick={() => nextOrderOffset !== null && setOrderOffset(nextOrderOffset)}>Sonraki siparişler</button>
          </div>
          {canWriteOrders && (
            <>
              <form onSubmit={(e) => void handleCreateOrder(e)} className="pilot-inline-form">
                <input
                  type="text"
                  aria-label="Sipariş No"
                  value={ordNo}
                  onChange={(e) => setOrdNo(e.target.value)}
                  placeholder="ORD-2026-01"
                  required
                />
                <input
                  type="text"
                  aria-label="Müşteri Adı"
                  value={ordCust}
                  onChange={(e) => setOrdCust(e.target.value)}
                  placeholder="Müşteri"
                  required
                />
                <input
                  type="date"
                  aria-label="Sipariş Tarihi"
                  value={ordDate}
                  onChange={(e) => setOrdDate(e.target.value)}
                  required
                />
                <input
                  type="datetime-local"
                  aria-label="Teslim Tarihi"
                  value={ordDue}
                  onChange={(e) => setOrdDue(e.target.value)}
                  required
                />
                <input
                  type="number"
                  min={1}
                  max={5}
                  aria-label="Öncelik"
                  value={ordPriority}
                  onChange={(e) => setOrdPriority(e.target.value)}
                  required
                />
                <button type="submit" className="btn-primary">
                  Sipariş Oluştur
                </button>
              </form>

              <form onSubmit={(e) => void handleCreateOrderLine(e)} className="pilot-inline-form">
                <select
                  aria-label="Kalem Siparişi"
                  value={lineOrderId}
                  onChange={(e) => setLineOrderId(e.target.value)}
                >
                  {orders.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.order_no}
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  aria-label="Kalem No"
                  value={lineNo}
                  onChange={(e) => setLineNo(e.target.value)}
                  required
                />
                <select
                  aria-label="Kalem Ürünü"
                  value={lineProductId}
                  onChange={(e) => setLineProductId(e.target.value)}
                >
                  {products.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.code}
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  step="0.01"
                  aria-label="Miktar"
                  value={lineQty}
                  onChange={(e) => setLineQty(e.target.value)}
                  required
                />
                <input
                  type="number"
                  step="0.01"
                  aria-label="Tamamlanan Miktar"
                  value={lineDoneQty}
                  onChange={(e) => setLineDoneQty(e.target.value)}
                  required
                />
                <button type="submit" className="btn-secondary">
                  Kalem Ekle
                </button>
              </form>
            </>
          )}

          {orders.map((ord) => (
            <div key={ord.id} className="pilot-gantt-box">
              <strong>
                {ord.order_no} — {ord.customer_name}
              </strong>{" "}
              (Öncelik: {ord.priority}, Durum: {ord.status}, Teslim:{" "}
              {formatSiteDateTime(ord.requested_due_at, siteTimezone)})
              {ord.lines.map((ln) => (
                <div key={ln.id} style={{ marginTop: "6px" }}>
                  <span>
                    Kalem #{ln.line_no}: {ln.product_code} ({ln.quantity} {ln.base_uom}, Kalan:{" "}
                    <strong>{ln.remaining_quantity}</strong>) • Uyumlu Makineler:{" "}
                    {ln.compatible_machines.join(", ") || "Yok"}
                  </span>
                  {ln.bom_materials.length > 0 && (
                    <div className="muted">
                      BOM:{" "}
                      {ln.bom_materials
                        .map((b) => `${b.material_code}: ${b.quantity_per_base_unit} ${b.base_uom}`)
                        .join(", ")}
                    </div>
                  )}
                  {ln.compatibility_warnings.map((w) => (
                    <div key={w} className="muted">
                      Uyarı: {w}
                    </div>
                  ))}
                </div>
              ))}
              {ord.change_history.length > 0 && (
                <div className="muted" style={{ marginTop: "6px" }}>
                  Son değişiklikler:{" "}
                  {ord.change_history
                    .map((h) => `${h.action} (${formatSiteDateTime(h.created_at, siteTimezone)})`)
                    .join(" • ")}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
