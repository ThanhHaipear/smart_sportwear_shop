"use client";

import Link from "@/components/ui/OperationsNavigation";
import { useCallback, useState } from "react";
import { getInventoryBalance, listInventoryBatches, listInventoryLedger } from "@/modules/inventory/browser-api";
import type { InventoryItemResponse, LedgerFilters } from "@/modules/inventory/types";
import { formatStockQuantity } from "@/modules/inventory/quantity";
import { InventoryPager, stockTime, useInventoryData } from "./inventory-view";
import { VariantCombobox } from "./VariantCombobox";

const labels: Record<string, string> = {
  IMPORT: "Nhập kho", STORE_SALE: "Bán trực tiếp", ONLINE_SALE: "Bán online", RESEND: "Xuất giao lại", ONLINE_RESTOCK: "Hoàn hàng online",
  OPENING: "Tồn mở sổ", ADJUSTMENT_UP: "Điều chỉnh tăng", ADJUSTMENT_DOWN: "Điều chỉnh giảm", EXPORT: "Xuất kho"
};

function formatTime(at: string | null) {
  return at ? stockTime.format(new Date(at)) : "–";
}

export function InventoryReports({ mode, options, onOpen }: {
  mode: "ledger" | "batches"; options: InventoryItemResponse[]; onOpen: (id: string) => void;
}) {
  return mode === "ledger" ? <Ledger options={options} onOpen={onOpen} /> : <Batches onOpen={onOpen} />;
}

function Ledger({ options, onOpen }: { options: InventoryItemResponse[]; onOpen: (id: string) => void }) {
  const [filters, setFilters] = useState<LedgerFilters>({});
  const [applied, setApplied] = useState<LedgerFilters>({});
  const [page, setPage] = useState(1);
  const [filterError, setFilterError] = useState("");
  const loadLedger = useCallback(() => listInventoryLedger(page, applied), [page, applied]);
  const loadBalance = useCallback(() => getInventoryBalance({ from: applied.from, through: applied.through, variant: applied.variant }), [applied]);
  const ledger = useInventoryData(loadLedger);
  const balance = useInventoryData(loadBalance);
  const summary = balance.data;

  return <section className="card panel">
    <div className="panel-header"><h2>Sổ kho</h2></div>
    <form className="admin-inline-form wrap" onSubmit={(event) => {
      event.preventDefault();
      if (filters.from && filters.through && filters.from > filters.through) {
        setFilterError("Ngày bắt đầu phải trước hoặc bằng ngày kết thúc."); return;
      }
      setFilterError(""); setPage(1); setApplied({ ...filters });
    }}>
      <label>Từ ngày <input className="admin-input" type="date" value={filters.from ?? ""} onChange={(event) => setFilters({ ...filters, from: event.target.value || undefined })} /></label>
      <label>Đến ngày <input className="admin-input" type="date" value={filters.through ?? ""} onChange={(event) => setFilters({ ...filters, through: event.target.value || undefined })} /></label>
      <VariantCombobox options={options} value={filters.variant ?? ""} onChange={(item) => setFilters({ ...filters, variant: item.variantId })} />
      {filters.variant && <button type="button" className="admin-btn secondary" onClick={() => setFilters({ ...filters, variant: undefined })}>Bỏ lọc mã hàng</button>}
      <select className="select" aria-label="Loại biến động" value={filters.kind ?? ""} onChange={(event) => setFilters({ ...filters, kind: event.target.value || undefined })}>
        <option value="">Mọi biến động</option>
        {Object.entries(labels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
      <input className="admin-input" aria-label="Tìm theo mã hoặc tên" placeholder="Mã hàng, tên, mã phiếu hoặc mã đơn" value={filters.keyword ?? ""}
        onChange={(event) => setFilters({ ...filters, keyword: event.target.value || undefined })} />
      <button className="admin-btn">Lọc</button>
    </form>
    {filterError && <p role="alert">{filterError}</p>}
    {(ledger.error || balance.error) && <p role="alert">{ledger.error || balance.error}</p>}
    {balance.loading && <p role="status">Đang tải số liệu…</p>}
    {summary && summary.until === summary.from && <p className="table-subtle">Kỳ đã chọn kết thúc trước mốc mở sổ ({formatTime(summary.openedAt)}).</p>}
    {summary && summary.until !== summary.from && <>
      <p className="table-subtle">Đối chiếu từ {formatTime(summary.from)}{summary.until ? " đến hết ngày đã chọn" : " đến hiện tại"} theo ngày ghi sổ. Tổng hợp tính mọi biến động của các mã hàng đang chọn.</p>
      {summary.baseUnit ? <p>Đơn vị ghi sổ · {summary.baseUnit}</p> : !applied.variant &&
        <p className="table-subtle">Số liệu cộng theo đơn vị cơ sở của từng mã hàng. Chọn một mã hàng để xem theo đơn vị của sản phẩm.</p>}
      <div className="table-scroll"><table className="data-table">
        <thead><tr><th>Tồn đầu</th><th>Nhập</th><th>Bán trực tiếp</th><th>Bán online</th><th>Giao lại</th><th>Hoàn</th><th>Điều chỉnh</th><th>Tồn cuối</th></tr></thead>
        <tbody><tr><td>{summary.opening}</td><td>{summary.inbound}</td><td>{summary.storeSales}</td><td>{summary.onlineSales}</td>
          <td>{summary.resends}</td><td>{summary.returned}</td><td>{summary.adjustments}</td><td><strong>{summary.closing}</strong></td></tr></tbody>
      </table></div>
    </>}
    {ledger.data?.items.length === 0 && <p>Không có biến động phù hợp.</p>}
    {!!ledger.data?.items.length && <div className="table-scroll"><table className="data-table">
      <thead><tr><th>Ngày nghiệp vụ</th><th>Ghi sổ</th><th title="Mã riêng của từng phiên bản màu sắc và kích cỡ">Mã hàng (SKU)</th><th>Biến động</th><th>Số lượng</th><th>Tồn trước → sau</th><th>Chứng từ</th><th>Người thao tác</th><th>Ghi chú</th></tr></thead>
      <tbody>{ledger.data.items.map((entry) => {
        const delta = entry.beforeStock === null || entry.afterStock === null ? null : entry.afterStock - entry.beforeStock;
        return <tr key={entry.id}>
          <td>{formatTime(entry.occurredAt)}</td><td>{formatTime(entry.recordedAt)}</td><td>{entry.sku}</td>
          <td>{labels[entry.type] ?? entry.type}</td><td>{delta !== null && delta > 0 ? "+" : ""}{formatStockQuantity(delta ?? entry.quantity, entry.baseUnit)}</td>
          <td>{entry.beforeStock ?? "–"} → {entry.afterStock ?? "–"}</td>
          <td>{entry.documentId && <button type="button" className="admin-btn secondary" onClick={() => onOpen(entry.documentId!)}>{entry.documentCode}</button>}
            {entry.orderId && (["ONLINE_SALE", "ONLINE_RESTOCK"].includes(entry.type)
              ? <Link href={`/orders/${entry.orderId}/packing-slip`}>{entry.orderCode}</Link>
              : <Link href={`/orders?status=all&keyword=${encodeURIComponent(entry.orderCode ?? "")}`}>{entry.orderCode}</Link>)}
            {!entry.orderId && entry.orderCode && <div className="table-subtle">{entry.orderCode}</div>}
            {!entry.documentId && !entry.orderId && "–"}</td>
          <td title={entry.actorId ?? undefined}>{entry.actorId?.slice(0, 8) ?? "–"}</td><td>{entry.note || "–"}</td>
        </tr>;
      })}</tbody>
    </table></div>}
    {ledger.data && <InventoryPager meta={ledger.data.meta} onPage={setPage} />}
  </section>;
}

function Batches({ onOpen }: { onOpen: (id: string) => void }) {
  const [search, setSearch] = useState("");
  const [keyword, setKeyword] = useState("");
  const [page, setPage] = useState(1);
  const load = useCallback(() => listInventoryBatches(page, keyword || undefined), [page, keyword]);
  const { data, error, loading } = useInventoryData(load);
  return <section className="card panel">
    <div className="panel-header"><h2>Tuổi tồn theo đợt nhập</h2></div>
    <form className="admin-inline-form wrap" onSubmit={(event) => { event.preventDefault(); setPage(1); setKeyword(search.trim()); }}>
      <input className="admin-input" aria-label="Tìm theo mã hàng hoặc sản phẩm" placeholder="Mã hàng hoặc tên sản phẩm" value={search} onChange={(event) => setSearch(event.target.value)} />
      <button className="admin-btn">Tìm</button>
    </form>
    <p className="table-subtle">Số lượng bán trong 30 ngày theo sổ mới, gộp hai kênh và đã trừ hoàn đơn online.</p>
    {loading && <p role="status">Đang tải đợt nhập…</p>}
    {error && <p role="alert">{error}</p>}
    {data?.items.length === 0 && <p>Không có đợt nhập còn hàng.</p>}
    {!!data?.items.length && <div className="table-scroll"><table className="data-table">
      <thead><tr><th title="Mã riêng của từng phiên bản màu sắc và kích cỡ">Mã hàng (SKU)</th><th>Sản phẩm</th><th>Thực nhận</th><th>Tuổi tồn</th><th>Nhập ban đầu</th>
        <th>Còn trong đợt</th><th>Khả dụng theo mã hàng</th><th>Bán 30 ngày</th><th>Phiếu nhập</th></tr></thead>
      <tbody>{data.items.map((batch) => <tr key={batch.id}>
        <td>{batch.sku}</td><td>{batch.productName}</td><td>{batch.receivedAt ? formatTime(batch.receivedAt) : "Chưa rõ ngày nhập"}</td>
        <td>{batch.ageDays === null ? "–" : `${batch.ageDays} ngày`}</td>
        <td>{formatStockQuantity(batch.initial, batch.baseUnit)}</td><td>{formatStockQuantity(batch.remaining, batch.baseUnit)}</td>
        <td>{formatStockQuantity(batch.available, batch.baseUnit)}</td><td>{formatStockQuantity(batch.soldLast30Days, batch.baseUnit)}</td>
        <td>{batch.documentId ? <button type="button" className="admin-btn secondary" onClick={() => onOpen(batch.documentId!)}>Xem phiếu</button> : "–"}</td>
      </tr>)}</tbody>
    </table></div>}
    {data && <InventoryPager meta={data.meta} onPage={setPage} />}
  </section>;
}
