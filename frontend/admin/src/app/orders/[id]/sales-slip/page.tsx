import Link from "next/link";
import { InventoryPrint } from "@/components/inventory/InventoryPrint";
import { apiRequest } from "@/modules/api/client";
import { adminEndpoints } from "@/modules/api/endpoints";
import type { AdminOrderResponse } from "@/modules/orders/types";

const dateTime = new Intl.DateTimeFormat("vi-VN", { timeZone: "Asia/Ho_Chi_Minh", dateStyle: "short", timeStyle: "short" });

export default async function OnlineSalesSlipPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const [order, movement] = await Promise.all([
    apiRequest<AdminOrderResponse>(adminEndpoints.orderDetail(id), { cache: "no-store" }).catch(() => null),
    apiRequest<{ recordedAt: string }>(adminEndpoints.inventoryOnlineSale(id), { cache: "no-store" }).catch(() => null)
  ]);
  if (!order || !movement) {
    return <main className="workspace"><section className="card panel">
      <p>Không tìm thấy phiếu bán online đã ghi sổ cho đơn này.</p><Link href="/orders">Quay lại Đơn hàng</Link>
    </section></main>;
  }
  const { shippingAddress: address } = order;
  const deliveryAddress = [address?.addressLine, address?.ward, address?.district, address?.province].filter(Boolean).join(", ");
  const fields = [
    { label: "Mã đơn online", value: order.orderCode },
    { label: "Ngày giờ đặt", value: dateTime.format(new Date(order.createdAt)) },
    { label: "Ngày giờ ghi sổ", value: dateTime.format(new Date(movement.recordedAt)) },
    { label: "Người nhận", value: address?.receiverName ?? order.customerName ?? "–" },
    { label: "Điện thoại", value: address?.phone ?? order.customerPhone ?? "–" },
    { label: "Địa chỉ giao hàng", value: deliveryAddress || "–" },
    { label: "Thanh toán", value: order.paymentMethod === "VIETQR" ? "Chuyển khoản VietQR" : order.paymentMethod === "COD" ? "Thu tiền khi giao" : order.paymentMethod }
  ];
  if (order.orderStatus === "CANCELLED") fields.push({ label: "Trạng thái", value: "Đã hủy" });
  return <InventoryPrint title="PHIẾU BÁN HÀNG ONLINE" code={`BH-ON-${order.orderCode.replace(/^ORD-/, "")}`}
    backHref={`/orders?keyword=${encodeURIComponent(order.orderCode)}`} online
    fields={fields} lines={order.items} note={order.note} />;
}
