import Link from "@/components/ui/OperationsNavigation";
import { InventoryPrint } from "@/components/inventory/InventoryPrint";
import { apiRequest } from "@/modules/api/client";
import { adminEndpoints } from "@/modules/api/endpoints";
import type { InventoryDocument } from "@/modules/inventory/types";
import type { AdminUserResponse } from "@/modules/users/types";

const dateTime = new Intl.DateTimeFormat("vi-VN", {
  timeZone: "Asia/Ho_Chi_Minh", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23"
});

export default async function PrintStockDocumentPage({ params, searchParams }: {
  params: Promise<{ id: string }>; searchParams: Promise<{ kind?: string }>;
}) {
  const [{ id }, { kind }] = await Promise.all([params, searchParams]);
  const document = await apiRequest<InventoryDocument>(adminEndpoints.inventoryDocument(id), { cache: "no-store" }).catch(() => null);
  if (!document?.header.postedAt || (kind === "sale" && !document.header.salesCode)) {
    return <main className="workspace"><section className="card panel">
      <p>Phiếu chưa được chốt hoặc không thể tải.</p><Link href="/inventory">Quay lại Tồn kho</Link>
    </section></main>;
  }

  const { header, lines } = document;
  const employee = header.postedBy
    ? await apiRequest<AdminUserResponse>(adminEndpoints.userDetail(header.postedBy), { cache: "no-store" }).catch(() => null)
    : null;
  const inbound = header.kind === "IMPORT";
  const sale = kind === "sale";
  return <InventoryPrint
    title={sale ? "PHIẾU BÁN HÀNG TẠI CỬA HÀNG" : inbound ? "PHIẾU NHẬP KHO"
      : header.kind === "RESEND" ? "PHIẾU XUẤT GIAO LẠI" : "PHIẾU XUẤT KHO"}
    code={sale ? header.salesCode! : header.documentCode} backHref="/inventory" inbound={inbound}
    fields={[
      ...(sale ? [{ label: "Mã phiếu xuất", value: header.documentCode }] : []),
      ...(header.title ? [{ label: "Tên phiếu", value: header.title }] : []),
      ...(header.relatedOrderCode ? [{ label: "Mã đơn gốc", value: header.relatedOrderCode }] : []),
      { label: inbound ? "Ngày giờ nhận" : "Ngày giờ xuất", value: dateTime.format(new Date(header.occurredAt)) },
      { label: "Ngày giờ chốt", value: dateTime.format(new Date(document.header.postedAt)) },
      { label: "Người chốt", value: employee?.fullName || header.postedBy || "–" }
    ]}
    lines={lines.map((line) => ({ ...line, receivedAt: dateTime.format(new Date(line.occurredAt)) }))}
    note={header.note}
  />;
}
