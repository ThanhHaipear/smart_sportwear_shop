"use client";

import { formatVariantSize } from "@/modules/ui/variant-size";
import { Fragment, memo, useEffect, useRef, useState } from "react";
import Image from "next/image";
import Link, { useOperationsHref } from "@/components/ui/OperationsNavigation";
import { useRouter } from "next/navigation";
import { ApiRequestError } from "@/modules/api/common";
import { cancelOrderByStaff, confirmManualRefund, fetchOrderDetail, fetchOrderRefunds, updateOrderStatus } from "@/modules/orders/browser-api";
import type { OrderRefundResponse } from "@/modules/orders/browser-api";
import type { OperationsRole } from "@/modules/auth/operations";
import { orderStatusLabels, paymentStatusLabels } from "@/modules/orders/status-labels";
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

const editableOrderStatuses = ["PENDING_CONFIRMATION", "CONFIRMED", "PACKING", "SHIPPING", "DELIVERED"] as const;

const staffActionLabels: Record<string, string> = {
  PACKING: "Bắt đầu đóng gói",
  SHIPPING: "Xác nhận bàn giao",
};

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
  const packing = order.orderStatus === "CONFIRMED" ? ["PACKING"] : order.orderStatus === "PACKING" ? ["SHIPPING"] : [];
  const allowedStatuses = warehouse ? packing : editableOrderStatuses;
  const showStatus = !isTerminal && allowedStatuses.length > 0;
  const canCancel = !isTerminal && (role === "ADMIN" || (role === "SALES_STAFF" && !order.warehouseHandedOverAt && order.orderStatus !== "SHIPPING"));
  const showStatusSelector = !warehouse && showStatus;
  const nextStatus = showStatusSelector ? statusDraft : allowedStatuses[0];
  const savingOrder = savingId === order.id || savingId === `staff-cancel:${order.id}`;
  const address = detail?.shippingAddress;

  return (
    <Fragment>
    <tr>
      <td>
        <strong>{order.orderCode}</strong>
        <div className="table-subtle">{orderStatusLabels[order.orderStatus] ?? order.orderStatus}</div>
        <div className="table-subtle">{new Date(order.createdAt).toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" })}</div>
      </td>
      <td>
        {order.customerName}
        <div className="table-subtle" style={{ overflowWrap: "anywhere" }}>
          {warehouse ? order.customerPhone || "Chưa có số điện thoại" : order.customerEmail || "Chưa có email tài khoản"}
        </div>
      </td>
      {!warehouse && <td>
        {order.paymentMethod}
        <div className="table-subtle">{paymentStatusLabels[order.paymentStatus] ?? order.paymentStatus}</div>
      </td>}
      {!warehouse && <td>{Math.round(order.totalAmount).toLocaleString("vi-VN")}₫</td>}
      <td>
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
            disabled={savingOrder || order.warehouseHandoverPending || nextStatus === order.orderStatus}>
            {savingId === order.id ? "Đang lưu..." : order.warehouseHandoverPending ? "Đang ghi phiếu xuất..."
              : warehouse ? staffActionLabels[nextStatus]
              : nextStatus === "SHIPPING" && !order.warehouseHandedOverAt ? "Xác nhận bàn giao" : "Lưu trạng thái"}
          </button> : null}
          {canCancel ? (
            <button className="admin-btn" style={{ background: "var(--admin-danger)", color: "white" }} type="button" onClick={onStaffCancel} disabled={order.warehouseHandoverPending || savingOrder}>
              {savingId === `staff-cancel:${order.id}` ? "Đang xử lý..." : "Hủy đơn"}
            </button>
          ) : null}
          <button className="admin-btn secondary" type="button" onClick={onLoadDetail} disabled={savingId === `detail:${order.id}`}>
            {savingId === `detail:${order.id}` ? "Đang tải..." : detail ? "Ẩn chi tiết" : "Chi tiết"}
          </button>
          {role !== "SALES_STAFF" && <Link className="admin-btn secondary" href={`/orders/${order.id}/packing-slip`}>Phiếu giao hàng</Link>}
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
      </td>
    </tr>
    {detail ? (
      <tr className="order-detail-row">
        <td colSpan={warehouse ? 3 : 5}>
          <div className="order-detail-panel">
            <section className="order-detail-products" aria-label="Sản phẩm trong đơn hàng">
              <h3>Sản phẩm trong đơn ({detail.items.length})</h3>
              <div className="order-product-list">
                {detail.items.map((item) => (
                  <article className="order-product-item" key={item.id}>
                    {item.thumbnail ? (
                      <Image src={item.thumbnail} alt={item.productName} width={72} height={72} unoptimized />
                    ) : (
                      <div className="order-product-placeholder" aria-hidden="true">Ảnh</div>
                    )}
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
        </td>
      </tr>
    ) : null}
    </Fragment>
  );
});

function visiblePages(currentPage: number, totalPages: number) {
  const count = Math.min(5, totalPages);
  const start = Math.max(1, Math.min(currentPage - 2, totalPages - count + 1));
  return Array.from({ length: count }, (_, index) => start + index);
}

export function AdminOrdersClient({
  role,
  initialOrders,
  pageMeta,
  initialKeyword,
  initialStatus,
  loadError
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
  const [searchTerm, setSearchTerm] = useState(initialKeyword);
  const [statusFilter, setStatusFilter] = useState<"all" | (typeof orderStatuses)[number]>(initialStatus as "all" | (typeof orderStatuses)[number]);
  const [statusDrafts, setStatusDrafts] = useState<Record<string, string>>(Object.fromEntries(initialOrders.map((item) => [item.id, item.orderStatus])));
  const [noteDrafts, setNoteDrafts] = useState<Record<string, string>>({});
  const [orderDetails, setOrderDetails] = useState<Record<string, AdminOrderResponse>>({});
  const [refundsByOrder, setRefundsByOrder] = useState<Record<string, OrderRefundResponse[]>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [showPackingModal, setShowPackingModal] = useState(false);
  const orderDetailCacheRef = useRef<Record<string, AdminOrderResponse>>({});
  const pendingCancellationCount = role === "ADMIN" ? orders.filter((order) =>
    order.orderStatus === "CANCELLED"
    && ["PAID", "PARTIALLY_REFUNDED"].includes(order.paymentStatus)).length : 0;

  useEffect(() => {
    setOrders(initialOrders);
    setStatusDrafts(Object.fromEntries(initialOrders.map((item) => [item.id, item.orderStatus])));
  }, [initialOrders]);

  function navigate(nextPage: number, keyword = searchTerm, status = statusFilter) {
    const params = new URLSearchParams();
    if (nextPage > 1) params.set("page", String(nextPage));
    if (keyword.trim()) params.set("keyword", keyword.trim());
    if (status !== "all") params.set("status", status);
    router.replace(operationsHref(`/orders${params.size ? `?${params.toString()}` : ""}`));
  }

  useEffect(() => {
    if (searchTerm === initialKeyword) return;
    const timer = window.setTimeout(() => navigate(1, searchTerm, statusFilter), 400);
    return () => window.clearTimeout(timer);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchTerm]);

  useEffect(() => {
    if (role !== "ADMIN") return;
    const cancellationOrders = initialOrders.filter((order) =>
      order.orderStatus === "CANCELLED"
      && ["PAID", "PARTIALLY_REFUNDED", "REFUNDED"].includes(order.paymentStatus));
    if (!cancellationOrders.length) return;
    void Promise.all(cancellationOrders.map(async (order) => {
      const refunds = await fetchOrderRefunds(order.id);
      setRefundsByOrder((current) => ({ ...current, [order.id]: refunds }));
    })).catch(() => undefined);
  }, [initialOrders, role]);

  async function handleUpdate(id: string, next: string) {
    const currentOrder = orders.find((item) => item.id === id);
    if (!currentOrder || !next || next === currentOrder.orderStatus) {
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
      const updated = await updateOrderStatus(id, { status: next, reason: noteDrafts[id]?.trim() || undefined, handoverConfirmed: firstHandover });
      orderDetailCacheRef.current[id] = updated;
      setOrders((current) => current.map((item) => (item.id === id ? updated : item)));
      setOrderDetails((current) => ({ ...current, [id]: updated }));
      setStatusDrafts((current) => ({ ...current, [id]: updated.orderStatus }));
      setMessage(updated.warehouseHandoverPending ? `Kho đang xử lý phiếu xuất cho đơn ${updated.orderCode}.`
        : firstHandover ? `Đã xác nhận bàn giao đơn ${updated.orderCode}.` : `Đã cập nhật trạng thái đơn ${updated.orderCode}.`);
    } catch (error) {
      setMessage(extractError(error, "Không cập nhật được trạng thái đơn hàng"));
    } finally {
      setSavingId(null);
    }
  }

  const pendingHandover = orders.some((order) => order.warehouseHandoverPending);
  useEffect(() => {
    if (!pendingHandover) return;
    const timer = window.setInterval(() => router.refresh(), 5_000);
    return () => window.clearInterval(timer);
  }, [pendingHandover, router]);

  async function handleStaffCancel(id: string) {
    const order = orders.find((item) => item.id === id);
    if (!order) return;
    const reason = noteDrafts[id]?.trim();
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
      orderDetailCacheRef.current[id] = updated;
      setOrders((current) => current.map((item) => item.id === id ? updated : item));
      setOrderDetails((current) => ({ ...current, [id]: updated }));
      setStatusDrafts((current) => ({ ...current, [id]: updated.orderStatus }));
      setMessage(updated.paymentStatus === "PAID"
        ? `Đã hủy đơn ${updated.orderCode}; giao dịch hoàn tiền đang chờ xử lý.`
        : `Cửa hàng đã hủy đơn ${updated.orderCode}.`);
    } catch (error) {
      setMessage(extractError(error, "Không hủy được đơn hàng"));
    } finally {
      setSavingId(null);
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
        {role !== "SALES_STAFF" && <button className="admin-btn" type="button" onClick={() => setShowPackingModal(true)}>
          In phiếu giao hàng
        </button>}
      </div>
      {message ? <p className="action-message">{message}</p> : null}
      {loadError ? <p className="action-message" role="alert">{loadError}</p> : null}
      {showPackingModal ? <PackingSlipQueueModal onClose={() => setShowPackingModal(false)} /> : null}
      {role !== "ADMIN" && <div className="order-queue-filters" role="group" aria-label="Lọc nhanh đơn hàng">
        {(role === "WAREHOUSE_STAFF"
          ? [["CONFIRMED", "Chờ soạn"], ["PACKING", "Đang đóng gói"], ["SHIPPING", "Đã bàn giao"]] as const
          : [["PENDING_CONFIRMATION", "Chờ xác nhận"], ["SHIPPING", "Đang giao"]] as const
        ).map(([status, label]) => (
          <button key={status} className={`admin-btn${statusFilter === status ? "" : " secondary"}`} type="button"
            aria-pressed={statusFilter === status} onClick={() => {
              const next = statusFilter === status ? "all" : status;
              setStatusFilter(next);
              navigate(1, searchTerm, next);
            }}>{label}</button>
        ))}
      </div>}
      <div className="admin-form-grid" style={{ marginBottom: 16 }}>
        <input className="admin-input" aria-label="Tìm theo mã đơn" placeholder="Tìm theo mã đơn" value={searchTerm} onChange={(event) => setSearchTerm(event.target.value)} />
        <select className="select" aria-label="Lọc theo trạng thái" value={statusFilter} onChange={(event) => {
          const status = event.target.value as "all" | (typeof orderStatuses)[number];
          setStatusFilter(status);
          navigate(1, searchTerm, status);
        }}>
          <option value="all">Tất cả trạng thái</option>
          {orderStatuses.filter((status) => role !== "WAREHOUSE_STAFF" || status !== "PENDING_CONFIRMATION").map((status) => <option value={status} key={status}>{orderStatusLabels[status] ?? status}</option>)}
        </select>
      </div>
      {!loadError && orders.length === 0 ? (
        <div className="empty-state">Không có đơn hàng nào khớp bộ lọc hiện tại.</div>
      ) : orders.length > 0 ? (
        <div className="table-scroll">
        <table className={`data-table orders-table${role === "WAREHOUSE_STAFF" ? " orders-table--warehouse" : ""}`}>
          <thead>
            <tr>
              <th>Mã đơn</th>
              <th>{role === "WAREHOUSE_STAFF" ? "Người nhận" : "Khách hàng"}</th>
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
                detail={orderDetails[order.id]}
                refunds={refundsByOrder[order.id]}
                statusDraft={statusDrafts[order.id] ?? order.orderStatus}
                noteDraft={noteDrafts[order.id] ?? ""}
                savingId={savingId}
                onStatusChange={(value) => setStatusDrafts((current) => ({ ...current, [order.id]: value }))}
                onNoteChange={(value) => setNoteDrafts((current) => ({ ...current, [order.id]: value }))}
                onLoadDetail={() => void handleLoadDetail(order.id)}
                onSaveStatus={(next) => void handleUpdate(order.id, next)}
                onStaffCancel={() => void handleStaffCancel(order.id)}
                onManualConfirmRefund={(refund) => void handleManualConfirmRefund(order.id, refund)}
              />
            ))}
          </tbody>
        </table>
        </div>
      ) : null}
      {pageMeta.totalPages > 0 ? (
        <div className="admin-pager">
          <div className="admin-pager-info">
            {(pageMeta.page - 1) * pageMeta.limit + 1}–{Math.min(pageMeta.page * pageMeta.limit, pageMeta.total)} / {pageMeta.total.toLocaleString("vi-VN")} đơn hàng
          </div>
          <div className="admin-pager-controls" aria-label="Phân trang đơn hàng">
            <button className="admin-pager-btn" type="button" disabled={pageMeta.page <= 1} onClick={() => navigate(pageMeta.page - 1)}>Trước</button>
            {visiblePages(pageMeta.page, pageMeta.totalPages).map((page) => (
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
            <button className="admin-pager-btn" type="button" disabled={pageMeta.page >= pageMeta.totalPages} onClick={() => navigate(pageMeta.page + 1)}>Sau</button>
          </div>
        </div>
      ) : null}
    </section>
  );
}
