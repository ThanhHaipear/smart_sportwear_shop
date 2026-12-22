"use client";

import { formatVariantSize } from "@/modules/ui/variant-size";
import { Fragment, memo, useCallback, useEffect, useRef, useState } from "react";
import Image from "next/image";
import { X } from "@phosphor-icons/react/X";
import { catalogImageSrc } from "@/modules/ui/image-url";
import { NO_IMAGE } from "@/modules/ui/placeholder";
import Link, { useOperationsHref } from "@/components/ui/OperationsNavigation";
import { useRouter } from "next/navigation";
import { ApiRequestError } from "@/modules/api/common";
import { cancelOrderByStaff, confirmManualRefund, fetchOrderDetail, fetchOrderRefunds, listAdminOrdersPage, updateOrderStatus } from "@/modules/orders/browser-api";
import { streamOrderChanges } from "@/modules/orders/order-stream";
import type { OrderRefundResponse } from "@/modules/orders/browser-api";
import type { OperationsRole } from "@/modules/auth/operations";
import { orderStatusLabels, paymentStatusLabels, warehouseOrderStatusLabels } from "@/modules/orders/status-labels";
import type { AdminOrderResponse, PageMeta } from "@/modules/orders/types";
import { PackingSlipQueueModal } from "@/components/orders/PackingSlipQueueModal";
import { WarehouseReturnForm } from "@/components/orders/WarehouseReturnForm";

const orderStatuses = [
  "PENDING_CONFIRMATION",
  "CONFIRMED",
  "PACKING",
  "SHIPPING",
  "DELIVERED",
  "CANCELLED"
] as const;
type OrderFilter = "all" | "WORK_QUEUE" | (typeof orderStatuses)[number];
const ORDERS_REFRESH_INTERVAL_MS = 5_000;
const ORDERS_RECONCILE_INTERVAL_MS = 30_000;
const ORDERS_RECONNECT_INTERVAL_MS = 5_000;

function preserveOrderThumbnails(order: AdminOrderResponse, previous?: AdminOrderResponse) {
  if (!previous) return order;
  return {
    ...order,
    items: order.items.map((item) => ({
      ...item,
      thumbnail: item.thumbnail || previous.items.find((oldItem) => oldItem.id === item.id)?.thumbnail || null,
    })),
  };
}

function matchesOrderFilter(orderStatus: string, filter: OrderFilter) {
  return filter === "all" || (filter === "WORK_QUEUE" ? ["CONFIRMED", "PACKING"].includes(orderStatus) : orderStatus === filter);
}

function countOrders(counts: Record<string, number> | undefined, filter: string) {
  if (!counts) return null;
  if (filter === "all") return Object.values(counts).reduce((sum, count) => sum + count, 0);
  if (filter === "WORK_QUEUE") return (counts.CONFIRMED ?? 0) + (counts.PACKING ?? 0);
  return counts[filter] ?? 0;
}

const editableOrderStatuses = ["PENDING_CONFIRMATION", "CONFIRMED", "PACKING", "SHIPPING", "DELIVERED"] as const;

const staffActionLabels: Record<string, string> = {
  CONFIRMED: "Xác nhận đơn",
  PACKING: "Bắt đầu đóng gói",
  SHIPPING: "Xác nhận bàn giao",
  DELIVERED: "Xác nhận đã giao",
};

function nextSalesStatus(order: AdminOrderResponse) {
  switch (order.orderStatus) {
    case "PENDING_CONFIRMATION": return "CONFIRMED";
    case "CONFIRMED": return "PACKING";
    case "PACKING": return "SHIPPING";
    case "SHIPPING": return order.warehouseHandedOverAt ? "DELIVERED" : undefined;
    default: return undefined;
  }
}

function StatusBadge({ status, warehouse = false }: { status: string; warehouse?: boolean }) {
  const labels = warehouse ? warehouseOrderStatusLabels : orderStatusLabels;
  return <span className="order-status-badge" data-status={status}>{labels[status] ?? status}</span>;
}

function extractError(error: unknown, fallback: string) {
  if (error instanceof ApiRequestError) {
    const payload = error.payload as { message?: string } | null;
    return payload?.message ?? fallback;
  }

  return fallback;
}

const OrderRow = memo(function OrderRow({
  order,
  role,
  detail,
  refunds,
  statusDraft,
  noteDraft,
  savingId,
  onStatusChange,
  onNoteChange,
  onLoadDetail,
  onSaveStatus,
  onStaffCancel,
  onManualConfirmRefund,
}: {
  order: AdminOrderResponse;
  role: OperationsRole;
  detail: AdminOrderResponse | undefined;
  refunds: OrderRefundResponse[] | undefined;
  statusDraft: string;
  noteDraft: string;
  savingId: string | null;
  onStatusChange: (value: string) => void;
  onNoteChange: (value: string) => void;
  onLoadDetail: () => void;
  onSaveStatus: (next: string) => void;
  onStaffCancel: () => void;
  onManualConfirmRefund: (refund: OrderRefundResponse) => void;
}) {
  const isTerminal = ["DELIVERED", "CANCELLED"].includes(order.orderStatus);
  const warehouse = role === "WAREHOUSE_STAFF";
  const sales = role === "SALES_STAFF";
  const unpaidCod = order.paymentMethod === "COD" && order.paymentStatus === "UNPAID";
  const canConfirmCod = !warehouse && unpaidCod && order.orderStatus === "DELIVERED";
  const packing = order.orderStatus === "CONFIRMED" ? ["PACKING"] : order.orderStatus === "PACKING" ? ["SHIPPING"] : [];
  const allowedStatuses = warehouse ? packing : editableOrderStatuses;
  const showStatus = !isTerminal && allowedStatuses.length > 0;
  const canCancel = !isTerminal && (role === "ADMIN" || (role === "SALES_STAFF" && !order.warehouseHandedOverAt && order.orderStatus !== "SHIPPING"));
  const showStatusSelector = !warehouse && showStatus;
  const nextStatus = showStatusSelector ? statusDraft : allowedStatuses[0];
  const savingOrder = savingId === order.id || savingId === `staff-cancel:${order.id}`;
  const salesNext = nextSalesStatus(order);

  return (
    <Fragment>
    <tr>
      <td>
        <strong>{order.orderCode}</strong>
        {!sales && !warehouse && <div className="table-subtle">{orderStatusLabels[order.orderStatus] ?? order.orderStatus}</div>}
        <div className="table-subtle">{new Date(order.createdAt).toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" })}</div>
      </td>
      <td>
        {order.customerName}
        <div className="table-subtle" style={{ overflowWrap: "anywhere" }}>
          {warehouse || sales ? order.customerPhone || "Chưa có số điện thoại" : order.customerEmail || "Chưa có email tài khoản"}
        </div>
      </td>
      {(sales || warehouse) && <td><StatusBadge status={order.orderStatus} warehouse={warehouse} /></td>}
      {!warehouse && <td>
        {order.paymentMethod}
        <div className="table-subtle">{paymentStatusLabels[order.paymentStatus] ?? order.paymentStatus}</div>
      </td>}
      {!warehouse && <td>{Math.round(order.totalAmount).toLocaleString("vi-VN")}₫</td>}
      <td>
        {sales ? <div className="sales-order-actions">
          {salesNext && <button className="admin-btn" type="button" onClick={() => onSaveStatus(salesNext)} disabled={savingId !== null || order.warehouseHandoverPending}>
            {savingOrder ? "Đang xử lý…" : order.warehouseHandoverPending ? "Đang bàn giao…" : salesNext === "DELIVERED" && unpaidCod ? "Xác nhận đã giao và thu COD" : staffActionLabels[salesNext]}
          </button>}
          {canConfirmCod && <button className="admin-btn" type="button" onClick={() => onSaveStatus("DELIVERED")} disabled={savingId !== null}>Xác nhận đã thu COD</button>}
          <button className="admin-btn secondary" type="button" onClick={onLoadDetail}>Chi tiết</button>
        </div> : <>
        <div className="order-actions">
          {showStatus || canCancel ? <div className={`order-action-fields${showStatusSelector ? "" : " order-action-fields--note"}`}>
            {showStatusSelector && <select className="select" aria-label="Trạng thái đơn hàng" value={statusDraft} onChange={(event) => onStatusChange(event.target.value)}>
              {Array.from(new Set([order.orderStatus, ...allowedStatuses])).map((status) => (
                <option value={status} key={status} disabled={status === "DELIVERED" && !order.warehouseHandedOverAt}>
                  {orderStatusLabels[status] ?? status}
                </option>
              ))}
            </select>}
            <input className="admin-input" aria-label={canCancel ? "Ghi chú hoặc lý do hủy" : "Ghi chú nội bộ"}
              placeholder={canCancel ? "Ghi chú hoặc lý do hủy" : "Ghi chú nội bộ"} value={noteDraft} onChange={(event) => onNoteChange(event.target.value)} />
          </div> : null}
          <div className="order-action-buttons">
          {showStatus && nextStatus ? <button className="admin-btn" type="button" onClick={() => onSaveStatus(nextStatus)}
            disabled={savingOrder || (warehouse && savingId !== null) || order.warehouseHandoverPending || nextStatus === order.orderStatus}>
            {savingId === order.id ? "Đang lưu..." : order.warehouseHandoverPending ? "Đang ghi phiếu xuất..."
              : warehouse ? staffActionLabels[nextStatus]
              : nextStatus === "DELIVERED" && unpaidCod ? "Xác nhận đã giao và thu COD"
              : nextStatus === "SHIPPING" && !order.warehouseHandedOverAt ? "Xác nhận bàn giao" : "Lưu trạng thái"}
          </button> : null}
          {canConfirmCod && <button className="admin-btn" type="button" onClick={() => onSaveStatus("DELIVERED")} disabled={savingOrder}>
            {savingOrder ? "Đang xác nhận…" : "Xác nhận đã thu COD"}
          </button>}
          {canCancel ? (
            <button className="admin-btn" style={{ background: "var(--admin-danger)", color: "white" }} type="button" onClick={onStaffCancel} disabled={order.warehouseHandoverPending || savingOrder}>
              {savingId === `staff-cancel:${order.id}` ? "Đang xử lý..." : "Hủy đơn"}
            </button>
          ) : null}
          <button className="admin-btn secondary" type="button" onClick={onLoadDetail} disabled={savingId === `detail:${order.id}`}>
            {savingId === `detail:${order.id}` ? "Đang tải..." : detail ? "Ẩn chi tiết" : "Chi tiết"}
          </button>
          <Link className="admin-btn secondary" href={`/orders/${order.id}/packing-slip`}>
            {warehouse && order.orderStatus === "CANCELLED" ? "Xem chứng từ hủy"
              : warehouse && ["SHIPPING", "DELIVERED"].includes(order.orderStatus) ? "Xem chứng từ giao hàng"
                : "Phiếu giao hàng"}
          </Link>
          </div>
        </div>

        {refunds ? (
          <div className="admin-subcard admin-subcard-tight">
            <strong>Giao dịch hoàn tiền</strong>
            {refunds.length ? refunds.map((refund) => (
              <div className="admin-inline-form wrap" key={refund.id}>
                <span className="table-subtle">
                  {refund.refundCode} · {refund.provider} · {Math.round(refund.amount).toLocaleString("vi-VN")}₫ · <strong>{refund.status}</strong>
                  {refund.gatewayTransactionNo ? ` · GD: ${refund.gatewayTransactionNo}` : ""}
                </span>
                {refund.refundAccountNumber ? (
                  <span className="table-subtle">
                    Nhận hoàn: <strong>{refund.refundBankName}</strong> · {refund.refundAccountNumber} · {refund.refundAccountName}
                  </span>
                ) : refund.provider === "MANUAL" ? (
                  <span className="table-subtle" style={{ color: "#b45309" }}>Khách chưa cung cấp tài khoản nhận hoàn.</span>
                ) : null}
                {refund.provider === "MANUAL"
                  && refund.refundAccountNumber
                  && ["PENDING", "PROCESSING"].includes(refund.status) ? (
                    <span className="table-subtle" style={{ color: "#166534" }}>
                      Chuyển đúng số tiền và nhập nội dung <strong>{refund.refundCode}</strong>; SePay sẽ tự xác nhận giao dịch tiền ra.
                    </span>
                  ) : null}
                {refund.provider === "MANUAL" && !['COMPLETED', 'CANCELLED'].includes(refund.status) ? (
                  <button className="admin-btn secondary" type="button" onClick={() => onManualConfirmRefund(refund)} disabled={savingId === `manual-refund:${refund.id}`}>
                    {savingId === `manual-refund:${refund.id}` ? "Đang xác nhận..." : "Xác nhận đã hoàn thủ công"}
                  </button>
                ) : refund.manualReference ? <span className="table-subtle">Biên nhận: {refund.manualReference}</span> : null}
              </div>
            )) : <div className="table-subtle">Chưa có giao dịch hoàn tiền.</div>}
          </div>
        ) : null}
        </>}
      </td>
    </tr>
    {detail && !sales ? (
      <tr className="order-detail-row">
        <td colSpan={warehouse ? 4 : 5}>
          <OrderDetailContent detail={detail} order={order} role={role} />
        </td>
      </tr>
    ) : null}
    </Fragment>
  );
});

function OrderDetailContent({ detail, order, role }: { detail: AdminOrderResponse; order: AdminOrderResponse; role: OperationsRole }) {
  const warehouse = role === "WAREHOUSE_STAFF";
  const address = detail.shippingAddress;
  return (
    <div className="order-detail-panel">
            <section className="order-detail-products" aria-label="Sản phẩm trong đơn hàng">
              <h3>Sản phẩm trong đơn ({detail.items.length})</h3>
              <div className="order-product-list">
                {detail.items.map((item) => (
                  <article className="order-product-item" key={item.id}>
                    <Image src={catalogImageSrc(item.thumbnail, NO_IMAGE)} alt={item.productName} width={72} height={72} unoptimized
                      onError={(event) => { if (event.currentTarget.src !== NO_IMAGE) event.currentTarget.src = NO_IMAGE; }} />
                    <div className="order-product-copy">
                      <strong>{item.productName}</strong>
                      {warehouse ? (
                        <>
                          <span>Mã hàng: {item.sku}</span>
                          <span>Kích cỡ: {formatVariantSize(item.size) || "—"} · Màu: {item.color || "—"}</span>
                          <span>Số lượng: {item.quantity}</span>
                        </>
                      ) : (
                        <>
                          <span>{item.sku}{item.size ? ` · Kích cỡ ${formatVariantSize(item.size)}` : ""}{item.color ? ` · ${item.color}` : ""}</span>
                          <span>{Math.round(item.unitPrice).toLocaleString("vi-VN")}₫ × {item.quantity}</span>
                        </>
                      )}
                    </div>
                    {!warehouse && <strong className="order-product-total">{Math.round(item.lineTotal).toLocaleString("vi-VN")}₫</strong>}
                  </article>
                ))}
              </div>
            </section>
            <section className="order-detail-summary" aria-label="Thông tin chi tiết đơn hàng">
              <h3>Chi tiết đơn</h3>
              <div><span>Người nhận</span><strong>{address?.receiverName || detail.customerName}</strong></div>
              <div><span>Số điện thoại giao hàng</span><strong>{address?.phone || detail.customerPhone || "Chưa có"}</strong></div>
              <div><span>Địa chỉ giao hàng</span><strong>{[address?.addressLine, address?.ward, address?.district, address?.province].filter(Boolean).join(", ") || "Chưa có"}</strong></div>
              <div><span>Ghi chú khách</span><strong>{detail.note ?? "Không có"}</strong></div>
              <div><span>Ghi chú nội bộ</span><strong>{detail.internalNote ?? "Không có"}</strong></div>
              {detail.cancellationReason && <div><span>Lý do hủy</span><strong>{detail.cancellationReason}</strong></div>}
              {role !== "SALES_STAFF" && order.warehouseHandedOverAt && ["SHIPPING", "CANCELLED"].includes(order.orderStatus) && <WarehouseReturnForm order={detail} />}
            </section>
          </div>
  );
}

function visiblePages(currentPage: number, totalPages: number) {
  const count = Math.min(5, totalPages);
  const start = Math.max(1, Math.min(currentPage - 2, totalPages - count + 1));
  return Array.from({ length: count }, (_, index) => start + index);
}

function SalesOrderDrawer({ order, detail, error, message, loading, saving, note, onNote, onSave, onCancel, onClose, onRetry }: {
  order: AdminOrderResponse;
  detail?: AdminOrderResponse;
  error: string | null;
  message: string | null;
  loading: boolean;
  saving: boolean;
  note: string;
  onNote: (value: string) => void;
  onSave: (status: string) => void;
  onCancel: (reason: string) => void;
  onClose: () => void;
  onRetry: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [cancelReason, setCancelReason] = useState("");
  const [selectedStatus, setSelectedStatus] = useState(order.orderStatus);
  const next = nextSalesStatus(order);
  const terminal = ["CANCELLED", "DELIVERED"].includes(order.orderStatus);
  const unpaidCod = order.paymentMethod === "COD" && order.paymentStatus === "UNPAID";
  const cancellable = !terminal && !order.warehouseHandedOverAt && !order.warehouseHandoverPending && order.orderStatus !== "SHIPPING";
  useEffect(() => { dialogRef.current?.showModal(); }, []);
  useEffect(() => setSelectedStatus(order.orderStatus), [order.orderStatus]);

  return (
    <dialog ref={dialogRef} className="sales-order-drawer" aria-labelledby="sales-order-drawer-title" onCancel={(event) => { event.preventDefault(); onClose(); }}>
      <header className="sales-drawer-header">
        <div><h2 id="sales-order-drawer-title">Đơn {order.orderCode}</h2><StatusBadge status={order.orderStatus} /></div>
        <button className="admin-icon-btn" type="button" aria-label="Đóng chi tiết đơn" onClick={onClose}><X size={22} /></button>
      </header>
      <div className="sales-drawer-body">
        {message && <p className="action-message" role="status">{message}</p>}
        {error ? <div className="empty-state" role="alert">{error} <button className="admin-btn secondary" type="button" onClick={onRetry}>Thử lại</button></div>
          : loading || !detail ? <p role="status">Đang tải chi tiết đơn hàng…</p>
            : <>
                <OrderDetailContent order={order} detail={detail} role="SALES_STAFF" />
                <section className="sales-drawer-totals" aria-label="Thông tin thanh toán">
                  <span>{paymentStatusLabels[detail.paymentStatus] ?? detail.paymentStatus} · {detail.paymentMethod}</span>
                  <strong>{Math.round(detail.totalAmount).toLocaleString("vi-VN")} ₫</strong>
                </section>
              </>}
        {!terminal && <section className="sales-drawer-section">
          <h3>Cập nhật đơn hàng</h3>
          <label>Ghi chú nội bộ (không bắt buộc)<textarea className="admin-textarea" value={note} onChange={(event) => onNote(event.target.value)} disabled={saving} /></label>
          {next && <button className="admin-btn" type="button" disabled={saving || order.warehouseHandoverPending} onClick={() => onSave(next)}>{next === "DELIVERED" && unpaidCod ? "Xác nhận đã giao và thu COD" : staffActionLabels[next]}</button>}
          <details className="sales-status-alternatives">
            <summary>Điều chỉnh trạng thái khác</summary>
            <div className="admin-inline-form wrap">
              <select className="select" aria-label="Trạng thái đơn hàng" value={selectedStatus} onChange={(event) => setSelectedStatus(event.target.value)} disabled={saving}>
                {editableOrderStatuses.map((status) => <option key={status} value={status} disabled={status === "DELIVERED" && !order.warehouseHandedOverAt}>{orderStatusLabels[status]}</option>)}
              </select>
              <button type="button" className="admin-btn secondary" disabled={saving || order.warehouseHandoverPending || selectedStatus === order.orderStatus} onClick={() => onSave(selectedStatus)}>Lưu trạng thái</button>
            </div>
          </details>
        </section>}
        {order.orderStatus === "DELIVERED" && unpaidCod && <section className="sales-drawer-section">
          <h3>Thu tiền COD</h3>
          <button className="admin-btn" type="button" disabled={saving} onClick={() => onSave("DELIVERED")}>Xác nhận đã thu COD</button>
        </section>}
        {cancellable && <details className="sales-drawer-cancel">
          <summary>Hủy đơn hàng</summary>
          <p>Đơn hàng sẽ ngừng xử lý. Nếu khách đã thanh toán, cửa hàng cần xử lý hoàn tiền.</p>
          <label>Lý do hủy đơn<textarea className="admin-textarea" value={cancelReason} onChange={(event) => setCancelReason(event.target.value)} required disabled={saving} /></label>
          <button className="admin-btn sales-cancel-button" type="button" disabled={!cancelReason.trim() || saving} onClick={() => onCancel(cancelReason.trim())}>Xác nhận hủy đơn</button>
        </details>}
      </div>
    </dialog>
  );
}

export function AdminOrdersClient({
  role,
  initialOrders,
  pageMeta: initialPageMeta,
  initialKeyword,
  initialStatus,
  loadError: initialLoadError
}: {
  role: OperationsRole;
  initialOrders: AdminOrderResponse[];
  pageMeta: PageMeta;
  initialKeyword: string;
  initialStatus: string;
  loadError: string | null;
}) {
  const router = useRouter();
  const operationsHref = useOperationsHref();
  const [orders, setOrders] = useState(initialOrders);
  const [pageMeta, setPageMeta] = useState(initialPageMeta);
  const [loadError, setLoadError] = useState(initialLoadError);
  const [searchTerm, setSearchTerm] = useState(initialKeyword);
  const [statusFilter, setStatusFilter] = useState<OrderFilter>(initialStatus as OrderFilter);
  const [statusDrafts, setStatusDrafts] = useState<Record<string, string>>(Object.fromEntries(initialOrders.map((item) => [item.id, item.orderStatus])));
  const [noteDrafts, setNoteDrafts] = useState<Record<string, string>>({});
  const [orderDetails, setOrderDetails] = useState<Record<string, AdminOrderResponse>>({});
  const [refundsByOrder, setRefundsByOrder] = useState<Record<string, OrderRefundResponse[]>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [showPackingModal, setShowPackingModal] = useState(false);
  const [salesDetailId, setSalesDetailId] = useState<string | null>(null);
  const [salesDetailLoading, setSalesDetailLoading] = useState(false);
  const [salesDetailError, setSalesDetailError] = useState<string | null>(null);
  const [statusCounts, setStatusCounts] = useState(initialPageMeta.statusCounts);
  const [printableCount, setPrintableCount] = useState(initialPageMeta.printableCount);
  const ordersRef = useRef(initialOrders);
  const streamConnectedRef = useRef(false);
  const refreshOrdersRef = useRef<(() => void) | null>(null);
  const salesDetailRequestRef = useRef(0);
  const orderDetailCacheRef = useRef<Record<string, AdminOrderResponse>>({});
  const sales = role === "SALES_STAFF";
  const warehouse = role === "WAREHOUSE_STAFF";
  const staffQueue = sales || warehouse;
  const statusLabels = warehouse ? warehouseOrderStatusLabels : orderStatusLabels;
  const selectedSalesOrder = salesDetailId ? orders.find((order) => order.id === salesDetailId) ?? orderDetails[salesDetailId] : undefined;
  const displayedTotal = staffQueue ? countOrders(statusCounts, initialStatus) ?? pageMeta.total : pageMeta.total;
  const displayedPages = staffQueue && statusCounts ? Math.ceil(displayedTotal / pageMeta.limit) : pageMeta.totalPages;
  const pendingCancellationCount = role === "ADMIN" ? orders.filter((order) =>
    order.orderStatus === "CANCELLED"
    && ["PAID", "PARTIALLY_REFUNDED"].includes(order.paymentStatus)).length : 0;

  useEffect(() => { ordersRef.current = orders; }, [orders]);

  const applySnapshot = useCallback((incoming: AdminOrderResponse[], meta: PageMeta) => {
    const previous = new Map(ordersRef.current.map((order) => [order.id, order]));
    const snapshot = incoming.map((order) => preserveOrderThumbnails(
      order, orderDetailCacheRef.current[order.id] ?? previous.get(order.id)));
    const byId = new Map(snapshot.map((order) => [order.id, order]));
    ordersRef.current = snapshot;
    setOrders(snapshot);
    setPageMeta(meta);
    setLoadError(null);
    setStatusCounts(meta.statusCounts);
    setPrintableCount(meta.printableCount);
    setStatusDrafts((current) => Object.fromEntries(snapshot.map((order) => [order.id,
      previous.get(order.id)?.orderStatus === order.orderStatus ? current[order.id] ?? order.orderStatus : order.orderStatus,
    ])));
    for (const order of snapshot) {
      if (orderDetailCacheRef.current[order.id]) orderDetailCacheRef.current[order.id] = order;
    }
    // Refresh open detail panels as well as the list without closing them.
    setOrderDetails((current) => Object.fromEntries(Object.entries(current)
      .map(([id, detail]) => [id, byId.get(id) ?? detail])));
    if (role === "ADMIN") {
      setRefundsByOrder((current) => {
        const next = { ...current };
        for (const order of snapshot) {
          if (order.refunds === undefined) continue;
          const hasCancelledPayment = order.orderStatus === "CANCELLED"
            && ["PAID", "PARTIALLY_REFUNDED", "REFUNDED"].includes(order.paymentStatus);
          if (order.refunds.length || hasCancelledPayment || next[order.id] !== undefined) next[order.id] = order.refunds;
        }
        return next;
      });
    }
  }, [role]);

  useEffect(() => {
    if (initialLoadError) setLoadError(initialLoadError);
    else applySnapshot(initialOrders, initialPageMeta);
  }, [initialOrders, initialPageMeta, initialLoadError, applySnapshot]);

  function navigate(nextPage: number, keyword = searchTerm, status = statusFilter) {
    const params = new URLSearchParams();
    if (nextPage > 1) params.set("page", String(nextPage));
    if (keyword.trim()) params.set("keyword", keyword.trim());
    if (status !== "all" || staffQueue) params.set("status", status);
    router.replace(operationsHref(`/orders${params.size ? `?${params.toString()}` : ""}`));
  }

  useEffect(() => {
    const lastPage = Math.max(1, pageMeta.totalPages);
    if (!loadError && pageMeta.page > lastPage) navigate(lastPage, initialKeyword, statusFilter);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadError, pageMeta.page, pageMeta.totalPages, initialKeyword, statusFilter]);

  useEffect(() => {
    if (sales || searchTerm === initialKeyword) return;
    const timer = window.setTimeout(() => navigate(1, searchTerm, statusFilter), 400);
    return () => window.clearTimeout(timer);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchTerm]);

  useEffect(() => {
    if (savingId || salesDetailLoading) return;
    let active = true;
    let refreshing = false;
    let refreshAgain = false;
    let refreshFailed = false;
    let lastRefreshAt = 0;
    const refresh = async () => {
      if (!active || document.visibilityState !== "visible") return;
      if (refreshing) {
        // An event received during a request may refer to a later transaction.
        refreshAgain = true;
        return;
      }
      refreshing = true;
      try {
        const page = await listAdminOrdersPage(initialPageMeta.page, initialPageMeta.limit,
          initialKeyword || undefined, initialStatus === "all" ? undefined : initialStatus);
        if (!active) return;
        applySnapshot(page.items, page.meta);
        if (salesDetailId && !page.items.some((order) => order.id === salesDetailId)) {
          // The drawer may stay open after an external status change moves the order out of its filter.
          const detail = await fetchOrderDetail(salesDetailId);
          if (active) {
            orderDetailCacheRef.current[salesDetailId] = detail;
            setOrderDetails((current) => ({ ...current, [salesDetailId]: detail }));
          }
        }
        refreshFailed = false;
        lastRefreshAt = Date.now();
      } catch {
        // Keep the last successful snapshot visible and retry on the next tick.
        refreshFailed = true;
      } finally {
        refreshing = false;
        if (active && refreshAgain) {
          refreshAgain = false;
          void refresh();
        }
      }
    };
    refreshOrdersRef.current = () => { void refresh(); };
    void refresh();
    const timer = window.setInterval(() => {
      if (!refreshing && (!streamConnectedRef.current || refreshFailed || Date.now() - lastRefreshAt >= ORDERS_RECONCILE_INTERVAL_MS)) void refresh();
    }, ORDERS_REFRESH_INTERVAL_MS);
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      active = false;
      refreshOrdersRef.current = null;
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [initialOrders, initialPageMeta.page, initialPageMeta.limit, initialKeyword, initialStatus, savingId,
    salesDetailId, salesDetailLoading, applySnapshot]);

  useEffect(() => {
    const controller = new AbortController();
    let retryTimer: number | undefined;
    const connect = async () => {
      try {
        await streamOrderChanges(controller.signal, () => {
          streamConnectedRef.current = true;
          refreshOrdersRef.current?.();
        });
      } catch {
        // Polling continues while the stream is disconnected.
      } finally {
        if (!controller.signal.aborted) {
          streamConnectedRef.current = false;
          retryTimer = window.setTimeout(connect, ORDERS_RECONNECT_INTERVAL_MS);
        }
      }
    };
    void connect();
    return () => {
      controller.abort();
      streamConnectedRef.current = false;
      window.clearTimeout(retryTimer);
    };
  }, []);

  async function handleUpdate(id: string, next: string) {
    if (staffQueue && savingId) return;
    const currentOrder = orders.find((item) => item.id === id) ?? (sales ? orderDetails[id] : undefined);
    const confirmCod = next === "DELIVERED" && currentOrder?.paymentMethod === "COD" && currentOrder.paymentStatus === "UNPAID" && role !== "WAREHOUSE_STAFF";
    if (!currentOrder || !next || (next === currentOrder.orderStatus && !confirmCod)) {
      setMessage("Hãy chọn trạng thái tiếp theo trước khi lưu.");
      return;
    }
    try {
      setSavingId(id);
      setMessage(null);
      const firstHandover = next === "SHIPPING" && !currentOrder.warehouseHandedOverAt;
      if (firstHandover) {
        const fullOrder = currentOrder.items.length ? currentOrder : await fetchOrderDetail(id);
        const items = fullOrder.items.map((item) => `${item.sku}: ${item.quantity}`).join("\n");
        if (!window.confirm(`Xác nhận đã bàn giao đơn ${currentOrder.orderCode} cho đơn vị giao hàng?\n\n${items}\n\nSau khi xác nhận, kho sẽ ghi phiếu xuất.`)) return;
      }
      if (confirmCod && !window.confirm(`Xác nhận đơn ${currentOrder.orderCode} đã giao và đã thu đủ ${currentOrder.totalAmount.toLocaleString("vi-VN")} ₫ tiền COD?`)) return;
      const updated = await updateOrderStatus(id, { status: next, reason: noteDrafts[id]?.trim() || undefined, handoverConfirmed: firstHandover, codPaymentConfirmed: confirmCod });
      applyUpdatedOrder(currentOrder, updated);
      setMessage(updated.warehouseHandoverPending ? `Kho đang xử lý phiếu xuất cho đơn ${updated.orderCode}.`
        : firstHandover ? `Đã xác nhận bàn giao đơn ${updated.orderCode}.` : confirmCod ? `Đã xác nhận thu COD cho đơn ${updated.orderCode}.` : `Đã cập nhật trạng thái đơn ${updated.orderCode}.`);
    } catch (error) {
      setMessage(extractError(error, "Không cập nhật được trạng thái đơn hàng"));
    } finally {
      setSavingId(null);
    }
  }

  async function handleStaffCancel(id: string, cancellationReason?: string) {
    if (sales && savingId) return;
    const order = orders.find((item) => item.id === id) ?? (sales ? orderDetails[id] : undefined);
    if (!order) return;
    const reason = cancellationReason?.trim() || noteDrafts[id]?.trim();
    if (!reason) {
      // alert(), not setMessage(): the note field sits far down a long order
      // list (see the admin orders table), so a passive banner is easy to miss -
      // this must interrupt the click so the admin actually sees it.
      window.alert("Hãy nhập lý do cửa hàng hủy đơn vào ô ghi chú trước khi thực hiện.");
      return;
    }
    if (!window.confirm(`Cửa hàng chủ động hủy đơn ${order.orderCode}?`)) return;
    try {
      setSavingId(`staff-cancel:${id}`);
      setMessage(null);
      const updated = await cancelOrderByStaff(id, reason);
      applyUpdatedOrder(order, updated);
      setMessage(updated.paymentStatus === "PAID"
        ? `Đã hủy đơn ${updated.orderCode}; giao dịch hoàn tiền đang chờ xử lý.`
        : `Cửa hàng đã hủy đơn ${updated.orderCode}.`);
    } catch (error) {
      setMessage(extractError(error, "Không hủy được đơn hàng"));
    } finally {
      setSavingId(null);
    }
  }

  function applyUpdatedOrder(previous: AdminOrderResponse, updated: AdminOrderResponse) {
    const merged = preserveOrderThumbnails(updated, orderDetailCacheRef.current[updated.id] ?? previous);
    orderDetailCacheRef.current[updated.id] = merged;
    setOrders((current) => current.map((item) => item.id === updated.id ? merged : item)
      .filter((item) => !staffQueue || matchesOrderFilter(item.orderStatus, statusFilter)));
    setOrderDetails((current) => ({ ...current, [updated.id]: merged }));
    setStatusDrafts((current) => ({ ...current, [updated.id]: updated.orderStatus }));
    if (staffQueue) {
      if (previous.orderStatus !== updated.orderStatus) {
        setStatusCounts((current) => current && ({ ...current,
          [previous.orderStatus]: Math.max(0, (current[previous.orderStatus] ?? 0) - 1),
          [updated.orderStatus]: (current[updated.orderStatus] ?? 0) + 1,
        }));
        if (warehouse && previous.orderStatus === "CONFIRMED") setPrintableCount((current) => current === undefined ? current : Math.max(0, current - 1));
      }
      router.refresh();
    }
  }

  async function handleManualConfirmRefund(orderId: string, refund: OrderRefundResponse) {
    if (refund.provider === "MANUAL" && !refund.refundAccountNumber) {
      setMessage("Chưa thể xác nhận: khách hàng chưa cung cấp tài khoản nhận hoàn.");
      return;
    }
    const reference = window.prompt("Nhập mã giao dịch chuyển khoản/biên nhận hoàn tiền:")?.trim();
    if (!reference) { setMessage("Cần nhập mã giao dịch hoặc biên nhận để xác nhận hoàn tiền."); return; }
    const note = window.prompt("Ghi chú hoàn tiền (không bắt buộc):")?.trim();
    if (!window.confirm(`Xác nhận đã thực sự hoàn ${Math.round(refund.amount).toLocaleString("vi-VN")}₫ cho khách?`)) return;
    try {
      setSavingId(`manual-refund:${refund.id}`); setMessage(null);
      const updatedRefund = await confirmManualRefund(refund.id, reference, note);
      const updatedOrder = await fetchOrderDetail(orderId);
      setRefundsByOrder((current) => ({
        ...current,
        [orderId]: [updatedRefund, ...(current[orderId] ?? []).filter((item) => item.id !== updatedRefund.id)]
      }));
      setOrders((current) => current.map((item) => item.id === orderId ? updatedOrder : item));
      setOrderDetails((current) => ({ ...current, [orderId]: updatedOrder }));
      setStatusDrafts((current) => ({ ...current, [orderId]: updatedOrder.orderStatus }));
      setMessage(`Đã xác nhận hoàn tiền thủ công ${updatedRefund.refundCode}; đơn đã được hủy.`);
    } catch (error) { setMessage(extractError(error, "Không xác nhận được hoàn tiền thủ công")); }
    finally { setSavingId(null); }
  }

  async function handleLoadDetail(id: string) {
    if (orderDetails[id]) {
      setOrderDetails((current) => {
        const next = { ...current };
        delete next[id];
        return next;
      });
      return;
    }
    const cached = orderDetailCacheRef.current[id];
    if (cached) {
      setOrderDetails((current) => ({ ...current, [id]: cached }));
      return;
    }

    try {
      setSavingId(`detail:${id}`);
      setMessage(null);
      const [detail, refunds] = await Promise.all([fetchOrderDetail(id), role === "ADMIN" ? fetchOrderRefunds(id) : Promise.resolve(undefined)]);
      orderDetailCacheRef.current[id] = detail;
      setOrderDetails((current) => ({ ...current, [id]: detail }));
      setOrders((current) => current.map((item) => (item.id === detail.id ? detail : item)));
      if (refunds) setRefundsByOrder((current) => ({ ...current, [id]: refunds }));
    } catch (error) {
      setMessage(extractError(error, "Không tải được chi tiết đơn hàng"));
    } finally {
      setSavingId(null);
    }
  }

  async function loadSalesDetail(id: string) {
    const request = ++salesDetailRequestRef.current;
    setSalesDetailId(id);
    setSalesDetailLoading(true);
    setSalesDetailError(null);
    setMessage(null);
    try {
      const detail = await fetchOrderDetail(id);
      if (request !== salesDetailRequestRef.current) return;
      orderDetailCacheRef.current[id] = detail;
      setOrderDetails((current) => ({ ...current, [id]: detail }));
      setOrders((current) => current.map((item) => item.id === detail.id ? detail : item)
        .filter((item) => statusFilter === "all" || item.orderStatus === statusFilter));
      if (statusFilter !== "all" && detail.orderStatus !== statusFilter) router.refresh();
    } catch (error) {
      if (request === salesDetailRequestRef.current) setSalesDetailError(extractError(error, "Không tải được chi tiết đơn hàng."));
    } finally {
      if (request === salesDetailRequestRef.current) setSalesDetailLoading(false);
    }
  }

  function closeSalesDetail() {
    salesDetailRequestRef.current += 1;
    setSalesDetailId(null);
    setSalesDetailLoading(false);
  }

  const quickStatuses = warehouse
    ? [["WORK_QUEUE", "Cần xử lý"], ["CONFIRMED", "Chờ soạn"], ["PACKING", "Đang đóng gói"], ["SHIPPING", "Đã bàn giao"], ["all", "Tất cả"]] as const
    : [["PENDING_CONFIRMATION", "Chờ xác nhận"], ["SHIPPING", "Đang giao"], ["all", "Tất cả"]] as const;

  return (
    <section className="card panel">
      <div className="panel-header">
        <div>
          <h2>Danh sách đơn hàng</h2>
          {pendingCancellationCount > 0 ? (
            <p style={{ marginTop: 8, color: "#b45309", fontWeight: 700 }}>
              Có {pendingCancellationCount} đơn đã hủy đang chờ hoàn tiền trên trang này.
            </p>
          ) : null}
        </div>
        {!sales && <div className="warehouse-print-action">
          <button className="admin-btn" type="button" disabled={warehouse && (printableCount === undefined || printableCount === 0)} onClick={() => setShowPackingModal(true)}>
            {warehouse ? `In phiếu chờ soạn (${printableCount ?? "…"})` : "In phiếu giao hàng"}
          </button>
          {warehouse && printableCount === 0 && <span className="table-subtle" role="status">Không có đơn chờ soạn để in phiếu.</span>}
        </div>}
      </div>
      {message ? <p className="action-message">{message}</p> : null}
      {loadError ? <p className="action-message" role="alert">{loadError}</p> : null}
      {showPackingModal ? <PackingSlipQueueModal onClose={() => setShowPackingModal(false)} /> : null}
      {role !== "ADMIN" && <div className="order-queue-filters" role="group" aria-label="Lọc nhanh đơn hàng">
        {quickStatuses.map(([status, label]) => (
          <button key={status} className={`admin-btn${statusFilter === status ? "" : " secondary"}`} type="button"
            aria-pressed={statusFilter === status} onClick={() => {
              setStatusFilter(status);
              navigate(1, searchTerm, status);
            }}>{label}<span className="order-queue-count">({countOrders(statusCounts, status) ?? "…"})</span></button>
        ))}
      </div>}
      {sales ? <form className="sales-order-search" role="search" onSubmit={(event) => { event.preventDefault(); navigate(1, searchTerm); }}>
        <input className="admin-input" aria-label="Tìm mã đơn, tên hoặc số điện thoại" placeholder="Mã đơn, tên hoặc số điện thoại" value={searchTerm} onChange={(event) => setSearchTerm(event.target.value)} />
        <button className="admin-btn secondary" type="submit">Tìm đơn</button>
        <select className="select" aria-label="Lọc theo trạng thái" value={statusFilter} onChange={(event) => {
          const status = event.target.value as typeof statusFilter;
          setStatusFilter(status);
          navigate(1, searchTerm, status);
        }}>
          <option value="all">Tất cả trạng thái</option>
          {orderStatuses.map((status) => <option value={status} key={status}>{orderStatusLabels[status]}</option>)}
        </select>
      </form> : <div className="admin-form-grid" style={{ marginBottom: 16 }}>
        <input className="admin-input" aria-label="Tìm theo mã đơn" placeholder="Tìm theo mã đơn" value={searchTerm} onChange={(event) => setSearchTerm(event.target.value)} />
        <select className="select" aria-label="Lọc theo trạng thái" value={statusFilter} onChange={(event) => {
          const status = event.target.value as OrderFilter;
          setStatusFilter(status);
          navigate(1, searchTerm, status);
        }}>
          {warehouse && <option value="WORK_QUEUE">Cần xử lý</option>}
          <option value="all">Tất cả trạng thái</option>
          {orderStatuses.filter((status) => !warehouse || status !== "PENDING_CONFIRMATION").map((status) => <option value={status} key={status}>{statusLabels[status] ?? status}</option>)}
        </select>
      </div>}
      {!loadError && orders.length === 0 ? (
        <div className={`empty-state${staffQueue ? " sales-orders-empty" : ""}`}>{sales && statusFilter === "PENDING_CONFIRMATION" && !initialKeyword ? "Không có đơn nào cần xác nhận." : warehouse && statusFilter === "WORK_QUEUE" && !initialKeyword ? "Không có đơn chờ soạn hoặc đang đóng gói." : "Không có đơn hàng nào khớp bộ lọc hiện tại."}
          {staffQueue && initialKeyword && statusFilter !== "all" && <button className="admin-btn secondary" type="button" onClick={() => { setStatusFilter("all"); navigate(1, initialKeyword, "all"); }}>Tìm trong tất cả trạng thái</button>}
        </div>
      ) : orders.length > 0 ? (
        <div className="table-scroll">
        <table className={`data-table orders-table${role === "WAREHOUSE_STAFF" ? " orders-table--warehouse" : sales ? " orders-table--sales" : ""}`}>
          <thead>
            <tr>
              <th>Mã đơn</th>
              <th>{role === "WAREHOUSE_STAFF" ? "Người nhận" : "Khách hàng"}</th>
              {staffQueue && <th>Trạng thái</th>}
              {role !== "WAREHOUSE_STAFF" && <><th>Thanh toán</th><th>Giá trị</th></>}
              <th>Thao tác</th>
            </tr>
          </thead>
          <tbody>
            {orders.map((order) => (
              <OrderRow
                key={order.id}
                order={order}
                role={role}
                detail={sales ? undefined : orderDetails[order.id]}
                refunds={refundsByOrder[order.id]}
                statusDraft={statusDrafts[order.id] ?? order.orderStatus}
                noteDraft={noteDrafts[order.id] ?? ""}
                savingId={savingId}
                onStatusChange={(value) => setStatusDrafts((current) => ({ ...current, [order.id]: value }))}
                onNoteChange={(value) => setNoteDrafts((current) => ({ ...current, [order.id]: value }))}
                onLoadDetail={() => void (sales ? loadSalesDetail(order.id) : handleLoadDetail(order.id))}
                onSaveStatus={(next) => void handleUpdate(order.id, next)}
                onStaffCancel={() => void handleStaffCancel(order.id)}
                onManualConfirmRefund={(refund) => void handleManualConfirmRefund(order.id, refund)}
              />
            ))}
          </tbody>
        </table>
        </div>
      ) : null}
      {sales && selectedSalesOrder && <SalesOrderDrawer key={selectedSalesOrder.id} order={selectedSalesOrder} detail={orderDetails[selectedSalesOrder.id]}
        error={salesDetailError} message={message} loading={salesDetailLoading} saving={savingId !== null || salesDetailLoading} note={noteDrafts[selectedSalesOrder.id] ?? ""}
        onNote={(value) => setNoteDrafts((current) => ({ ...current, [selectedSalesOrder.id]: value }))}
        onSave={(next) => void handleUpdate(selectedSalesOrder.id, next)} onCancel={(reason) => void handleStaffCancel(selectedSalesOrder.id, reason)}
        onClose={closeSalesDetail} onRetry={() => void loadSalesDetail(selectedSalesOrder.id)} />}
      {displayedPages > 0 && pageMeta.page <= displayedPages ? (
        <div className="admin-pager">
          <div className="admin-pager-info">
            {(pageMeta.page - 1) * pageMeta.limit + 1}–{Math.min(pageMeta.page * pageMeta.limit, displayedTotal)} / {displayedTotal.toLocaleString("vi-VN")} đơn hàng
          </div>
          <div className="admin-pager-controls" aria-label="Phân trang đơn hàng">
            <button className="admin-pager-btn" type="button" disabled={pageMeta.page <= 1} onClick={() => navigate(pageMeta.page - 1)}>Trước</button>
            {visiblePages(pageMeta.page, displayedPages).map((page) => (
              <button
                className={`admin-pager-btn admin-pager-number${page === pageMeta.page ? " active" : ""}`}
                type="button"
                aria-current={page === pageMeta.page ? "page" : undefined}
                onClick={() => navigate(page)}
                key={page}
              >
                {page}
              </button>
            ))}
            <button className="admin-pager-btn" type="button" disabled={pageMeta.page >= displayedPages} onClick={() => navigate(pageMeta.page + 1)}>Sau</button>
          </div>
        </div>
      ) : null}
    </section>
  );
}
