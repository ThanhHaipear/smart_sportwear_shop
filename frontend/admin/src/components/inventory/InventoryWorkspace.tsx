"use client";

import { formatVariantSize, normalizeVariantSize } from "@/modules/ui/variant-size";
import Link from "@/components/ui/OperationsNavigation";
import { useCallback, useRef, useState } from "react";
import { adjustStock, getInventoryDocument, listInventoryAdjustmentBatches, listInventoryDocuments, listInventoryPage } from "@/modules/inventory/browser-api";
import type { DocumentKind, InventoryDocument, InventoryItemResponse, InventoryPage } from "@/modules/inventory/types";
import { inventoryBaseUnitLabel } from "@/modules/inventory/quantity";
import { InventoryDocumentForm } from "./InventoryDocumentForm";
import { InventoryReports } from "./InventoryReports";
import { VariantCombobox } from "./VariantCombobox";
import { InventoryPager, inventoryError, stockTime, useInventoryData } from "./inventory-view";
import styles from "./InventoryWorkspace.module.css";

const tabs = [
  { id: "stock", title: "Tồn hiện tại" },
  { id: "documents", title: "Phiếu kho" },
  { id: "ledger", title: "Sổ kho" },
  { id: "batches", title: "Tuổi tồn" }
] as const;

type Tab = typeof tabs[number]["id"];

export function InventoryWorkspace({ initialItemsPage }: { initialItemsPage: InventoryPage<InventoryItemResponse> }) {
  const [tab, setTab] = useState<Tab>("stock");
  const [version, setVersion] = useState(0);
  const [form, setForm] = useState<{ key: string; id: string; kind: DocumentKind; document?: InventoryDocument } | null>(null);
  const [loadingDocument, setLoadingDocument] = useState(false);
  const [error, setError] = useState("");
  const options = initialItemsPage.items;

  async function openDocument(id: string) {
    setError("");
    setLoadingDocument(true);
    try {
      const document = await getInventoryDocument(id);
      setForm({ key: crypto.randomUUID(), id, kind: document.header.kind, document });
      setTab("documents");
    } catch (failure) {
      setError(inventoryError(failure));
    } finally {
      setLoadingDocument(false);
    }
  }

  function start(kind: DocumentKind) {
    const id = crypto.randomUUID();
    setForm({ key: id, id, kind });
    setError("");
    setTab("documents");
  }

  return (
    <>
      <section id="inventory-action-form" className={`card panel ${styles.toolbarPanel}`}>
        <div className={styles.toolbar}>
          <nav className={styles.sections} aria-label="Quản lý kho">
            {tabs.map(({ id, title }) => (
              <button key={id} type="button" className={styles.sectionButton}
                aria-pressed={tab === id} onClick={() => setTab(id)}>
                {title}
              </button>
            ))}
          </nav>
          <div className={styles.actions}>
            <button type="button" className="admin-btn secondary" onClick={() => start("STORE_SALE")}>
              Tạo phiếu xuất kho
            </button>
            <button type="button" className="admin-btn" onClick={() => start("IMPORT")}>
              Tạo phiếu nhập
            </button>
          </div>
        </div>
        {loadingDocument && <p role="status">Đang tải phiếu…</p>}
        {error && <p role="alert" className="action-message">{error}</p>}
      </section>
      {tab === "stock" && <CurrentStock initial={initialItemsPage} />}
      {tab === "documents" && <>
        {form && <InventoryDocumentForm key={form.key} id={form.id} kind={form.kind} initial={form.document}
          options={options} onSaved={() => setVersion((value) => value + 1)} onClose={() => setForm(null)} />}
        <DocumentsList key={version} onOpen={openDocument} />
      </>}
      {(tab === "ledger" || tab === "batches") && <InventoryReports key={tab} mode={tab} options={options} onOpen={openDocument} />}
    </>
  );
}

function CurrentStock({ initial }: { initial: InventoryPage<InventoryItemResponse> }) {
  const [page, setPage] = useState(1);
  const [keyword, setKeyword] = useState("");
  const [search, setSearch] = useState("");
  const [version, setVersion] = useState(0);
  const [adjusting, setAdjusting] = useState(false);
  const fetchStock = useCallback(() => listInventoryPage(page, 25, normalizeVariantSize(keyword) || undefined), [page, keyword]);
  const { data, error } = useInventoryData(fetchStock, page === 1 && !keyword ? initial : null, version);
  return (
    <section className="card panel">
      <div className="panel-header">
        <h2>Tồn kho hiện tại</h2>
        <button type="button" className="admin-btn secondary" onClick={() => setAdjusting(!adjusting)}>{adjusting ? "Đóng điều chỉnh" : "Điều chỉnh tồn"}</button>
      </div>
      {adjusting && <AdjustStock options={data?.items ?? []} onSaved={() => setVersion((value) => value + 1)} />}
      <form className={styles.stockSearch} onSubmit={(event) => { event.preventDefault(); setPage(1); setKeyword(search.trim()); }} role="search">
        <label htmlFor="stock-lookup">Tra cứu tồn kho hiện tại</label>
        <input id="stock-lookup" className="admin-input" aria-label="Tìm tồn kho" placeholder="Mã hàng, tên sản phẩm, kích cỡ hoặc màu" value={search} onChange={(event) => setSearch(event.target.value)} />
        <button className="admin-btn secondary">Tìm tồn kho</button>
      </form>
      {error && <p role="alert">{error}</p>}
      <div className="table-scroll">
        <table className={`data-table ${styles.stockTable}`}>
          <thead><tr><th title="Mã riêng của từng phiên bản màu sắc và kích cỡ">Mã hàng (SKU)</th><th>Sản phẩm</th><th>Kích cỡ / màu</th><th>Đơn vị tính</th><th>Tồn thực</th><th>Đang giữ</th><th>Khả dụng</th></tr></thead>
          <tbody>{data?.items.map((item) => <tr key={item.variantId}>
            <td>{item.sku}</td><td>{item.productName}</td><td>{formatVariantSize(item.size) || "–"} / {item.color ?? "–"}</td>
            <td title={item.packaging ? "Đơn vị cơ sở đã thiết lập" : "Đơn vị hiển thị theo loại sản phẩm"}>{inventoryBaseUnitLabel(item)}</td>
            <td>{item.stockQuantity.toLocaleString("vi-VN")}</td>
            <td>{item.reservedQuantity.toLocaleString("vi-VN")}</td>
            <td>{item.availableQuantity.toLocaleString("vi-VN")}</td>
          </tr>)}</tbody>
        </table>
      </div>
      {data?.items.length === 0 && <p>Không tìm thấy mã hàng phù hợp.</p>}
      {data && <InventoryPager meta={data.meta} onPage={setPage} />}
    </section>
  );
}

function AdjustStock({ options, onSaved }: { options: InventoryItemResponse[]; onSaved: () => void }) {
  const [variantId, setVariantId] = useState("");
  const [baseUnit, setBaseUnit] = useState<string>();
  const [direction, setDirection] = useState("ADJUSTMENT_UP");
  const [batchChoice, setBatchChoice] = useState("");
  const [batchVersion, setBatchVersion] = useState(0);
  const [quantity, setQuantity] = useState(1);
  const [note, setNote] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const request = useRef<{ key: string; id: string } | null>(null);
  const increasing = direction === "ADJUSTMENT_UP";
  const loadBatches = useCallback(() => variantId && increasing ? listInventoryAdjustmentBatches(variantId) : Promise.resolve([]), [variantId, increasing]);
  const batches = useInventoryData(loadBatches, null, batchVersion);
  const batchReady = !increasing || (batches.data !== null && (
    batchChoice === "unknown" || batches.data.some((batch) => batch.id === batchChoice)
  ));

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!variantId || !note.trim() || busy || !batchReady) return;
    const batchId = increasing && batchChoice !== "unknown" ? batchChoice : undefined;
    const input = { variantId, type: direction, quantity, note: note.trim(), batchId };
    const key = JSON.stringify(input);
    if (request.current?.key !== key) request.current = { key, id: crypto.randomUUID() };
    setBusy(true);
    try {
      await adjustStock({ ...input, requestId: request.current.id });
      request.current = null;
      setNote("");
      setMessage(batchId ? "Đã tăng tồn cho lô nhập đã chọn." : "Đã ghi điều chỉnh vào sổ kho.");
      if (increasing) setBatchVersion((version) => version + 1);
      onSaved();
    } catch (failure) {
      setMessage(inventoryError(failure));
    } finally {
      setBusy(false);
    }
  }

  return <form className={styles.adjustmentForm} onSubmit={submit}>
    <div className={styles.adjustmentHeading}><h3>Điều chỉnh số lượng tồn</h3><p>Chọn chính xác mặt hàng cần tăng hoặc giảm tồn kho.</p></div>
    <div className={styles.adjustmentItem}>
    <label htmlFor="adjustment-product">Mặt hàng cần điều chỉnh</label>
    <VariantCombobox options={options} value={variantId} inputId="adjustment-product" label="Chọn mặt hàng cần điều chỉnh" placeholder="Tìm và chọn mặt hàng cần điều chỉnh" onChange={(item) => {
      if (item.variantId === variantId) return;
      setVariantId(item.variantId);
      setBaseUnit(inventoryBaseUnitLabel(item));
      setBatchChoice("");
    }} />
    </div>
    <label>Loại điều chỉnh<select className="select" aria-label="Loại điều chỉnh" value={direction} onChange={(event) => {
      setDirection(event.target.value);
      setBatchChoice("");
    }}>
      <option value="ADJUSTMENT_UP">Tăng tồn</option><option value="ADJUSTMENT_DOWN">Giảm tồn</option>
    </select></label>
    {increasing && variantId && <>
      <label className={styles.adjustmentBatch}>Lô nhập để tăng tồn<select className="select" aria-label="Lô nhập để tăng tồn" value={batchChoice} required disabled={busy || !batches.data}
        onChange={(event) => setBatchChoice(event.target.value)}>
        <option value="" disabled>{batches.loading ? "Đang tải lô nhập…" : "Chọn lô theo ngày nhập"}</option>
        {batches.data?.map((batch) => <option key={batch.id} value={batch.id}>
          {stockTime.format(new Date(batch.receivedAt))}{batch.documentCode ? ` · ${batch.documentCode}` : ""} · Còn {batch.remaining}
        </option>)}
        <option value="unknown">Chưa rõ ngày nhập</option>
      </select></label>
      {batches.error && <>
        <span role="alert">{batches.error}</span>
        <button type="button" className="admin-btn secondary" onClick={() => setBatchVersion((version) => version + 1)}>Tải lại lô nhập</button>
      </>}
    </>}
    <label>Số lượng điều chỉnh{baseUnit ? ` (${baseUnit})` : ""}
      <input className="admin-input" type="number" min={1} max={2147483647} required value={quantity}
        onChange={(event) => setQuantity(event.target.valueAsNumber || 0)} />
    </label>
    <label className={styles.adjustmentReason}>Lý do điều chỉnh<input className="admin-input" aria-label="Lý do điều chỉnh" required maxLength={1000} placeholder="Ví dụ: Kiểm kê thực tế" value={note} onChange={(event) => setNote(event.target.value)} /></label>
    <button className="admin-btn" disabled={busy || !variantId || !batchReady}>Ghi điều chỉnh</button>
    {message && <span className={styles.adjustmentMessage} role="status">{message}</span>}
  </form>;
}

function DocumentsList({ onOpen }: { onOpen: (id: string) => void }) {
  const [page, setPage] = useState(1);
  const load = useCallback(() => listInventoryDocuments(page), [page]);
  const { data, error, loading } = useInventoryData(load);
  return <section className="card panel">
    <div className="panel-header"><h2>Phiếu kho</h2></div>
    {loading && <p role="status">Đang tải phiếu kho…</p>}
    {error && <p role="alert">{error}</p>}
    {data?.items.length === 0 && <p>Chưa có phiếu kho.</p>}
    {!!data?.items.length && <div className="table-scroll"><table className="data-table">
      <thead><tr><th>Mã phiếu</th><th>Loại phiếu</th><th>Ngày giờ nhập / xuất</th><th>Trạng thái kho</th><th>Chứng từ bán hàng</th></tr></thead>
      <tbody>{data.items.map((header) => <tr key={`${header.kind}:${header.id}`}>
        <td>{header.kind === "ONLINE_SALE" ? <>
          <strong>{header.documentCode}</strong>
          <div className="table-subtle">{header.orderCode}</div>
        </> : <>
          <button type="button" className="admin-btn secondary" onClick={() => onOpen(header.id)}>{header.documentCode}</button>
          {header.title && <div>{header.title}</div>}
          {header.orderCode && <div className="table-subtle">{header.orderCode}</div>}
        </>}</td>
        <td>{header.kind === "ONLINE_SALE" ? "Xuất bán online" : header.kind === "IMPORT" ? "Nhập kho"
          : header.kind === "RESEND" ? "Xuất giao lại" : "Xuất bán trực tiếp"}</td>
        <td>{stockTime.format(new Date(header.occurredAt))}</td><td>{header.postedAt ? "Đã chốt" : "Nháp"}</td>
        <td>{header.kind === "ONLINE_SALE" ? <Link className="admin-btn secondary" href={`/orders/${header.id}/packing-slip`}>Phiếu giao hàng</Link>
          : header.salesCode ? <Link href={`/inventory/documents/${header.id}/print?kind=sale`}>{header.salesCode}</Link>
          : header.kind === "RESEND" && header.postedAt ? <Link href={`/inventory/documents/${header.id}/print`}>Phiếu xuất giao lại</Link> : "–"}</td>
      </tr>)}</tbody>
    </table></div>}
    {data && <InventoryPager meta={data.meta} onPage={setPage} />}
  </section>;
}
