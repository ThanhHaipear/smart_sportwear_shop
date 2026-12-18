import { formatVariantSize } from "@/modules/ui/variant-size";
import Link from "@/components/ui/OperationsNavigation";
import { ApiRequestError } from "@/modules/api/client";
import { listAdminOrders } from "@/modules/orders/api";
import { orderStatusLabels, paymentStatusLabels } from "@/modules/orders/status-labels";
import { getLookupCustomer, searchCustomers } from "@/modules/users/api";
import { operationsHref } from "@/modules/auth/operations";
import { getOperationsSession } from "@/modules/auth/server-session";

type LookupParams = { keyword?: string; customerId?: string; resultPage?: string; orderPage?: string };

const lookupPath = "/customer-lookup";
const uuid = /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i;
const orderDate = new Intl.DateTimeFormat("vi-VN", {
  dateStyle: "short", timeStyle: "short", timeZone: "Asia/Ho_Chi_Minh",
});
const currency = new Intl.NumberFormat("vi-VN", { style: "currency", currency: "VND" });

function pageNumber(raw: string | undefined) {
  const number = Number(raw);
  return Number.isSafeInteger(number) && number > 0 && number <= 100_000_000 ? number : 1;
}

function lookupUrl(query: LookupParams) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value) params.set(key, value);
  }
  return `${lookupPath}${params.size ? `?${params.toString()}` : ""}`;
}

export default async function CustomerLookupPage({ searchParams }: { searchParams: Promise<LookupParams> }) {
  const [params, session] = await Promise.all([searchParams, getOperationsSession()]);
  const keyword = typeof params.keyword === "string" ? params.keyword.trim() : "";
  const customerId = typeof params.customerId === "string" && uuid.test(params.customerId) ? params.customerId : undefined;
  const resultPage = pageNumber(params.resultPage);
  const orderPage = pageNumber(params.orderPage);
  const searchQuery = { keyword, resultPage: resultPage > 1 ? String(resultPage) : undefined };
  const validKeyword = keyword.length >= 2 && keyword.length <= 150;
  const [search, customer] = await Promise.all([
    validKeyword && !customerId ? searchCustomers(keyword, resultPage).catch(() => null) : null,
    customerId ? getLookupCustomer(customerId).catch((error: unknown) => {
      if (error instanceof ApiRequestError && error.status === 404) return null;
      return undefined;
    }) : null,
  ]);
  const history = customer ? await listAdminOrders({ customerId: customer.id, page: orderPage, limit: 20 })
    .catch(() => null) : null;

  return (
    <main className="workspace">
      <section className="page-title"><h1>Tra cứu khách hàng</h1></section>
      {!customerId && <section className="card panel">
        <form className="customer-lookup-search" role="search" action={operationsHref(session?.role ?? null, lookupPath)}>
          <label htmlFor="customer-keyword">Tên, email hoặc số điện thoại</label>
          <input key={keyword} className="admin-input" id="customer-keyword" name="keyword" type="search"
            placeholder="Nhập thông tin khách hàng" defaultValue={keyword} minLength={2} maxLength={150} required />
          <button className="admin-btn" type="submit">Tìm khách hàng</button>
        </form>
        <p className="table-subtle">Chỉ hiển thị tài khoản khách hàng.</p>
        {keyword && !validKeyword && <p role="alert" className="action-message">Nhập từ 2 đến 150 ký tự để tìm khách hàng.</p>}
        {validKeyword && !search && <p role="alert" className="action-message">Không tải được kết quả tìm kiếm.</p>}
        {search && (search.data.length ? (
          <>
            <div className="table-scroll">
              <table className="data-table">
                <thead><tr><th>Họ tên</th><th>Email</th><th>Số điện thoại</th><th>Lịch sử</th></tr></thead>
                <tbody>{search.data.map((user) => (
                  <tr key={user.id}>
                    <td>{user.fullName}</td><td>{user.email}</td><td>{user.phone || "—"}</td>
                    <td><Link className="admin-btn secondary" href={lookupUrl({ ...searchQuery, customerId: user.id })}
                      >Xem đơn hàng</Link></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            <LookupPagination page={Number(search.meta?.page ?? resultPage)} totalPages={Number(search.meta?.totalPages ?? 1)}
              url={(page) => lookupUrl({ keyword, resultPage: String(page) })} label="Kết quả tìm kiếm" />
          </>
        ) : <p>Không tìm thấy khách hàng phù hợp.</p>)}
      </section>}
      {customerId && <div className="page-actions"><Link className="admin-btn secondary" href={lookupUrl(searchQuery)}>← Quay lại kết quả tìm kiếm</Link></div>}
      {customerId && !customer && <p role="alert">{customer === null ? "Không tìm thấy khách hàng." : "Không tải được thông tin khách hàng."}</p>}
      {customer && (
        <section className="card panel">
          <div className="panel-header">
            <div>
              <h2>Lịch sử đơn hàng của {customer.fullName}</h2>
              <p className="panel-copy">{customer.email}{customer.phone && ` · ${customer.phone}`}</p>
            </div>
          </div>
          {!history ? <p role="alert">Không tải được lịch sử đơn hàng.</p> : history.meta.total === 0 ? <p>Tài khoản này chưa có đơn hàng.</p> : (
            <>
              <div className="table-scroll">
                <table className="data-table">
                  <thead><tr><th>Mã đơn</th><th>Ngày đặt</th><th>Trạng thái</th><th>Thanh toán</th><th>Tổng tiền</th><th>Sản phẩm</th></tr></thead>
                  <tbody>{history.items.map((order) => (
                    <tr key={order.id}>
                      <td><strong>{order.orderCode}</strong></td>
                      <td>{orderDate.format(new Date(order.createdAt))}</td>
                      <td><span className="order-status-badge" data-status={order.orderStatus}>{orderStatusLabels[order.orderStatus] ?? order.orderStatus}</span></td>
                      <td>{paymentStatusLabels[order.paymentStatus] ?? order.paymentStatus}</td>
                      <td>{currency.format(order.totalAmount)}</td>
                      <td>{order.items.length ? <details>
                        <summary>{order.items.length} mặt hàng</summary>
                        <ul>{order.items.map((item) => (
                          <li key={item.id}>{[item.productName, item.sku, formatVariantSize(item.size), item.color].filter(Boolean).join(" · ")} × {item.quantity}</li>
                        ))}</ul>
                      </details> : "—"}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
              <LookupPagination page={history.meta.page} totalPages={history.meta.totalPages}
                url={(page) => lookupUrl({ ...searchQuery, customerId, orderPage: String(page) })} label="Lịch sử đơn hàng" />
            </>
          )}
        </section>
      )}
    </main>
  );
}

function LookupPagination({ page, totalPages, url, label }: {
  page: number; totalPages: number; url: (page: number) => string; label: string;
}) {
  if (totalPages <= 1) return null;
  return (
    <nav className="admin-inline-form wrap" aria-label={label}>
      {page > 1 && <Link className="admin-btn secondary" href={url(page - 1)}>Trước</Link>}
      <span>Trang {page} / {totalPages}</span>
      {page < totalPages && <Link className="admin-btn secondary" href={url(page + 1)}>Sau</Link>}
    </nav>
  );
}
