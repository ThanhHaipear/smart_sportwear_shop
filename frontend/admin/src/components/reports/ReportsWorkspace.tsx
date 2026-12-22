"use client";

import Link from "@/components/ui/OperationsNavigation";
import { FormEvent, useEffect, useRef, useState } from "react";
import { RevenueChart } from "@/components/ui/AdminCharts";
import { fetchCustomerReport, fetchProductReport, fetchReports } from "@/modules/reports/browser-api";
import { listAdminOrdersPage } from "@/modules/orders/browser-api";
import { orderStatusLabels, paymentStatusLabels } from "@/modules/orders/status-labels";
import type { AdminOrderResponse } from "@/modules/orders/types";
import type {
  CustomerReportResponse,
  OverviewReportResponse,
  ProductReportResponse,
  ReportFilters,
  RevenueGranularity,
  RevenueReportResponse
} from "@/modules/reports/api";

type Props = {
  overview: OverviewReportResponse;
  initialRevenue: RevenueReportResponse;
  initialCustomers: CustomerReportResponse;
  initialProducts: ProductReportResponse;
};

const GRANULARITIES: Array<{ value: RevenueGranularity; label: string }> = [
  { value: "DAY", label: "Theo ngày" },
  { value: "MONTH", label: "Theo tháng" },
  { value: "YEAR", label: "Theo năm" }
];

const EMPTY_META = { page: 1, limit: 10, total: 0, totalPages: 0 };

function money(value: number) {
  return `${Math.round(value).toLocaleString("vi-VN")} ₫`;
}

export function ReportsWorkspace({ overview: initialOverview, initialRevenue, initialCustomers, initialProducts }: Props) {
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [appliedFilters, setAppliedFilters] = useState<ReportFilters>({});
  const [overview, setOverview] = useState(initialOverview);
  const lastServerOverview = useRef(initialOverview);
  const [granularity, setGranularity] = useState<RevenueGranularity>(initialRevenue.granularity);
  const [revenue, setRevenue] = useState(initialRevenue);
  const [customers, setCustomers] = useState(initialCustomers);
  const [products, setProducts] = useState(initialProducts);
  const [loading, setLoading] = useState(false);
  const [orderLoading, setOrderLoading] = useState(false);
  const [orderSearch, setOrderSearch] = useState("");
  const [selectedCustomer, setSelectedCustomer] = useState<{ id: string; name: string } | null>(null);
  const [customerOrders, setCustomerOrders] = useState<AdminOrderResponse[]>([]);
  const [orderResultTotal, setOrderResultTotal] = useState(0);
  const [orderPage, setOrderPage] = useState(1);
  const [orderTotalPages, setOrderTotalPages] = useState(0);
  const [productOrderSearch, setProductOrderSearch] = useState("");
  const [selectedProduct, setSelectedProduct] = useState<{ id: string; name: string } | null>(null);
  const [productOrders, setProductOrders] = useState<AdminOrderResponse[]>([]);
  const [productOrderTotal, setProductOrderTotal] = useState(0);
  const [productOrderPage, setProductOrderPage] = useState(1);
  const [productOrderTotalPages, setProductOrderTotalPages] = useState(0);
  const [error, setError] = useState<string | null>(null);

  // The admin layout refreshes server data periodically. Keep active dates,
  // granularity and pagination when those unfiltered props arrive.
  useEffect(() => {
    if (lastServerOverview.current === initialOverview) return;
    lastServerOverview.current = initialOverview;
    if (appliedFilters.dateFrom || appliedFilters.dateTo) return;
    setOverview(initialOverview);
    setRevenue(current => current.granularity === initialRevenue.granularity ? initialRevenue : current);
    setCustomers(current => current.meta.page === 1 ? initialCustomers : current);
    setProducts(current => current.meta.page === 1 ? initialProducts : current);
  }, [initialOverview, initialRevenue, initialCustomers, initialProducts, appliedFilters.dateFrom, appliedFilters.dateTo]);

  async function load(nextGranularity = granularity, filters: ReportFilters = appliedFilters) {
    setLoading(true);
    setError(null);
    try {
      const [nextOverview, nextRevenue, nextCustomers, nextProducts] = await fetchReports(filters, nextGranularity);
      setOverview(nextOverview);
      setRevenue(nextRevenue);
      setCustomers(nextCustomers);
      setProducts(nextProducts);
      setGranularity(nextGranularity);
      setAppliedFilters(filters);
      setSelectedCustomer(null);
      setCustomerOrders([]);
      setOrderSearch("");
      setOrderResultTotal(0);
      closeProductOrders();
      setProductOrderSearch("");
    } catch {
      setError("Không tải được dữ liệu báo cáo. Vui lòng thử lại.");
    } finally {
      setLoading(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void load(granularity, { dateFrom, dateTo });
  }

  function changeGranularity(next: RevenueGranularity) {
    void load(next);
  }

  function clearDates() {
    setDateFrom("");
    setDateTo("");
    void load(granularity, {});
  }

  async function loadCustomerPage(page: number) {
    setLoading(true);
    setError(null);
    try {
      setCustomers(await fetchCustomerReport(appliedFilters, page));
    } catch {
      setError("Không tải được trang khách hàng.");
    } finally {
      setLoading(false);
    }
  }

  async function loadProductPage(page: number) {
    setLoading(true);
    setError(null);
    try {
      setProducts(await fetchProductReport(appliedFilters, page));
    } catch {
      setError("Không tải được trang mặt hàng.");
    } finally {
      setLoading(false);
    }
  }

  async function showCustomerOrders(customerId: string, customerName: string) {
    setSelectedCustomer({ id: customerId, name: customerName });
    setOrderSearch("");
    setOrderLoading(true);
    setError(null);
    try {
      const result = await listAdminOrdersPage(1, 20, undefined, undefined, customerId);
      setCustomerOrders(result.items);
      setOrderResultTotal(result.meta.total);
      setOrderPage(result.meta.page);
      setOrderTotalPages(result.meta.totalPages);
    } catch {
      setCustomerOrders([]);
      setError("Không tải được đơn hàng của khách hàng.");
    } finally {
      setOrderLoading(false);
    }
  }

  async function searchOrder(event: FormEvent) {
    event.preventDefault();
    const keyword = orderSearch.trim();
    if (!keyword) return;
    setSelectedCustomer(null);
    setOrderLoading(true);
    setError(null);
    try {
      const result = await listAdminOrdersPage(1, 20, keyword, undefined, undefined, appliedFilters.dateFrom, appliedFilters.dateTo);
      setCustomerOrders(result.items);
      setOrderResultTotal(result.meta.total);
      setOrderPage(result.meta.page);
      setOrderTotalPages(result.meta.totalPages);
    } catch {
      setCustomerOrders([]);
      setError("Không tìm được thông tin đơn hàng. Vui lòng thử lại.");
    } finally {
      setOrderLoading(false);
    }
  }

  async function loadOrderPage(page: number) {
    setOrderLoading(true);
    setError(null);
    try {
      const result = await listAdminOrdersPage(page, 20, selectedCustomer ? undefined : orderSearch.trim(), undefined, selectedCustomer?.id,
        selectedCustomer ? undefined : appliedFilters.dateFrom, selectedCustomer ? undefined : appliedFilters.dateTo);
      setCustomerOrders(result.items);
      setOrderResultTotal(result.meta.total);
      setOrderPage(result.meta.page);
      setOrderTotalPages(result.meta.totalPages);
    } catch {
      setError("Không tải được trang đơn hàng.");
    } finally {
      setOrderLoading(false);
    }
  }

  async function showProductOrders(productId: string, productName: string) {
    setSelectedProduct({ id: productId, name: productName });
    setProductOrderSearch("");
    await loadProductOrderPage(1, productId, "");
  }

  async function searchProductOrder(event: FormEvent) {
    event.preventDefault();
    const keyword = productOrderSearch.trim();
    if (!keyword) return;
    setSelectedProduct(null);
    await loadProductOrderPage(1, undefined, keyword);
  }

  async function loadProductOrderPage(page: number, productId = selectedProduct?.id, keyword = productOrderSearch.trim()) {
    setOrderLoading(true);
    setError(null);
    try {
      const result = await listAdminOrdersPage(page, 20, productId ? undefined : keyword, productId ? "DELIVERED" : undefined, undefined,
        productId ? undefined : appliedFilters.dateFrom, productId ? undefined : appliedFilters.dateTo, productId);
      setProductOrders(result.items);
      setProductOrderTotal(result.meta.total);
      setProductOrderPage(result.meta.page);
      setProductOrderTotalPages(result.meta.totalPages);
    } catch {
      setProductOrders([]);
      setError("Không tải được đơn hàng liên quan đến mặt hàng.");
    } finally {
      setOrderLoading(false);
    }
  }

  function closeProductOrders() {
    setSelectedProduct(null);
    setProductOrderSearch("");
    setProductOrders([]);
    setProductOrderTotal(0);
  }

  return (
    <main className="workspace">
      <section className="page-title">
        <div>
          <h1>Báo cáo bán hàng</h1>
          <p>Thống kê doanh thu theo thời gian, khách hàng và mặt hàng từ dữ liệu đơn hàng thực tế.</p>
        </div>
      </section>

      <section className="kpi-grid">
        <article className="card kpi-card"><div className="kpi-label"><span>Tổng tiền đã thu</span></div><div className="kpi-value">{money(overview.grossRevenue)}</div><p className="panel-copy">Theo ngày thanh toán</p></article>
        <article className="card kpi-card"><div className="kpi-label"><span>Tiền thực nhận</span></div><div className="kpi-value">{money(overview.realizedRevenue)}</div><p className="panel-copy">Đã hoàn {money(overview.refundedAmount)}</p></article>
        <article className="card kpi-card"><div className="kpi-label"><span>Tổng đơn đã đặt</span></div><div className="kpi-value">{overview.totalOrders.toLocaleString("vi-VN")}</div><p className="panel-copy">Đã hủy {overview.cancelledOrders.toLocaleString("vi-VN")} đơn</p></article>
        <article className="card kpi-card"><div className="kpi-label"><span>Đơn đang xử lý</span></div><div className="kpi-value">{overview.pendingOrders.toLocaleString("vi-VN")}</div><p className="panel-copy">Theo ngày đặt đơn</p></article>
      </section>

      <section className="card panel">
        <form className="report-filter-form" onSubmit={submit}>
          <label>Từ ngày<input type="date" value={dateFrom} max={dateTo || undefined} onChange={(e) => setDateFrom(e.target.value)} /></label>
          <label>Đến ngày<input type="date" value={dateTo} min={dateFrom || undefined} onChange={(e) => setDateTo(e.target.value)} /></label>
          <button className="filter-chip active" type="submit" disabled={loading}>{loading ? "Đang tải..." : "Áp dụng"}</button>
          <button className="filter-chip" type="button" disabled={loading} onClick={clearDates}>Xóa ngày</button>
        </form>
        <p className="panel-copy">{appliedFilters.dateFrom || appliedFilters.dateTo ? `Đang xem ${appliedFilters.dateFrom || "từ đầu"} → ${appliedFilters.dateTo || "hiện tại"}. ` : "Đang xem toàn bộ thời gian. "}Tiền đã thu và đã hoàn tính theo ngày giao dịch, đơn hàng theo ngày đặt, mặt hàng theo ngày giao.</p>
        <p className="panel-copy">Yêu cầu hoàn tiền đang chờ (theo ngày tạo): <strong>{money(overview.pendingRefundAmount)}</strong> · COD đã giao chưa xác nhận thanh toán: <strong>{money(overview.unpaidDeliveredCodAmount)}</strong></p>
        {error && <p className="action-message report-error">{error}</p>}
      </section>

      <section className="card panel">
        <div className="panel-header">
          <div><h2>Tiền thu và hoàn theo thời gian</h2><p className="panel-copy">{revenue.dateFrom || "Tất cả"} → {revenue.dateTo || "Hiện tại"}</p></div>
          <div className="filters">
            {GRANULARITIES.map((item) => <button key={item.value} type="button" disabled={loading} className={`filter-chip${granularity === item.value ? " active" : ""}`} onClick={() => changeGranularity(item.value)}>{item.label}</button>)}
          </div>
        </div>
        {revenue.points.length ? <RevenueChart data={revenue.points} showCashFlow /> : <p className="report-empty">Không có dữ liệu tiền thu hoặc hoàn trong khoảng đã chọn.</p>}
      </section>

      <section className="card panel">
        <div className="panel-header"><div><h2>Bán hàng theo khách hàng</h2><p className="panel-copy">Gồm mọi khách có đơn đặt hoặc giao dịch trong kỳ, kể cả đơn đã hủy. Xếp hạng theo tiền thực nhận.</p></div></div>
        <form className="report-order-search" onSubmit={searchOrder}>
          <input aria-label="Tìm theo mã đơn hàng" placeholder="Nhập mã đơn hàng để tìm khách hàng..." value={orderSearch} onChange={(event) => setOrderSearch(event.target.value)} />
          <button className="filter-chip active" type="submit" disabled={orderLoading || !orderSearch.trim()}>{orderLoading ? "Đang tìm..." : "Tìm đơn"}</button>
          {(selectedCustomer || orderSearch.trim() || customerOrders.length > 0) && <button className="filter-chip" type="button" onClick={() => { setSelectedCustomer(null); setCustomerOrders([]); setOrderResultTotal(0); setOrderSearch(""); }}>Đóng kết quả</button>}
        </form>
        <div className="table-scroll"><table className="data-table"><thead><tr><th>#</th><th>Khách hàng</th><th>Email</th><th>Tổng đơn</th><th>Đã hủy</th><th>Đã thu</th><th>Đã hoàn</th><th>Thực nhận</th></tr></thead><tbody>
          {!customers.customers.length && <tr><td colSpan={8} className="report-empty">Không có dữ liệu khách hàng.</td></tr>}
          {customers.customers.map((item, index) => <tr className="report-customer-row" key={item.customerId} onClick={() => void showCustomerOrders(item.customerId, item.customerName)}><td>{((customers.meta ?? EMPTY_META).page - 1) * (customers.meta ?? EMPTY_META).limit + index + 1}</td><td><button className="report-customer-link" type="button">{item.customerName}</button></td><td>{item.email}</td><td>{item.totalOrders.toLocaleString("vi-VN")}</td><td>{item.cancelledOrders.toLocaleString("vi-VN")}</td><td>{money(item.grossRevenue)}</td><td>{money(item.refundedAmount)}</td><td>{money(item.totalRevenue)}</td></tr>)}
        </tbody></table></div>
        <ReportPager label="khách hàng" meta={customers.meta ?? EMPTY_META} loading={loading} onPage={loadCustomerPage} />
        {(selectedCustomer || orderSearch.trim() || customerOrders.length > 0) && <OrderResults title={selectedCustomer ? `Lịch sử đơn hàng của ${selectedCustomer.name} (mọi thời điểm)` : `Kết quả cho mã đơn “${orderSearch.trim()}”`} orders={customerOrders} total={orderResultTotal} page={orderPage} totalPages={orderTotalPages} loading={orderLoading} onPage={loadOrderPage} />}
      </section>

      <section className="card panel">
        <div className="panel-header"><div><h2>Bán hàng theo mặt hàng</h2><p className="panel-copy">Giá trị hàng đã giao sau giảm giá và trả hàng, không bao gồm phí vận chuyển. Giá trị hàng có thể bao gồm đơn COD chưa thu tiền.</p></div></div>
        <form className="report-order-search" onSubmit={searchProductOrder}>
          <input aria-label="Tìm đơn hàng trong báo cáo mặt hàng" placeholder="Nhập mã đơn hàng để xem các sản phẩm đã mua..." value={productOrderSearch} onChange={(event) => setProductOrderSearch(event.target.value)} />
          <button className="filter-chip active" type="submit" disabled={orderLoading || !productOrderSearch.trim()}>{orderLoading ? "Đang tìm..." : "Tìm đơn"}</button>
          {(selectedProduct || productOrderSearch.trim() || productOrders.length > 0) && <button className="filter-chip" type="button" onClick={closeProductOrders}>Đóng kết quả</button>}
        </form>
        <div className="table-scroll"><table className="data-table"><thead><tr><th>#</th><th>Mặt hàng</th><th>Đã giao</th><th>Đã trả</th><th>Bán ròng</th><th>Giá trị đã giao</th><th>Giá trị sau trả</th></tr></thead><tbody>
          {!products.bestSelling.length && <tr><td colSpan={7} className="report-empty">Không có dữ liệu mặt hàng.</td></tr>}
          {products.bestSelling.map((item, index) => <tr className="report-customer-row" key={item.productId} onClick={() => void showProductOrders(item.productId, item.productName)}><td>{((products.meta ?? EMPTY_META).page - 1) * (products.meta ?? EMPTY_META).limit + index + 1}</td><td><button className="report-customer-link" type="button">{item.productName}</button></td><td>{item.deliveredQuantity.toLocaleString("vi-VN")}</td><td>{item.returnedQuantity.toLocaleString("vi-VN")}</td><td>{item.totalQuantitySold.toLocaleString("vi-VN")}</td><td>{money(item.deliveredValue)}</td><td>{money(item.totalRevenue)}</td></tr>)}
        </tbody></table></div>
        <ReportPager label="mặt hàng" meta={products.meta ?? EMPTY_META} loading={loading} onPage={loadProductPage} />
        {(selectedProduct || productOrderSearch.trim() || productOrders.length > 0) && <OrderResults title={selectedProduct ? `Đơn đã giao có ${selectedProduct.name} (mọi thời điểm)` : `Kết quả cho mã đơn “${productOrderSearch.trim()}”`} orders={productOrders} total={productOrderTotal} page={productOrderPage} totalPages={productOrderTotalPages} loading={orderLoading} onPage={loadProductOrderPage} />}
      </section>
    </main>
  );
}

function OrderResults({ title, orders, total, page, totalPages, loading, onPage }: { title: string; orders: AdminOrderResponse[]; total: number; page: number; totalPages: number; loading: boolean; onPage: (page: number) => Promise<void> }) {
  return <div className="report-order-results">
    <div className="report-order-results-head"><h3>{title}</h3><span>{total.toLocaleString("vi-VN")} đơn hàng</span></div>
    {loading ? <p className="report-empty">Đang tải đơn hàng...</p> : !orders.length ? <p className="report-empty">Không tìm thấy đơn hàng phù hợp.</p> : <div className="table-scroll"><table className="data-table"><thead><tr><th>Mã đơn</th><th>Khách hàng</th><th>Mặt hàng đã mua</th><th>Ngày đặt</th><th>Trạng thái đơn</th><th>Thanh toán</th><th>Giá trị đơn</th></tr></thead><tbody>
      {orders.map((order) => <tr key={order.id}><td><Link className="report-order-code" href={`/orders?keyword=${encodeURIComponent(order.orderCode)}`}>{order.orderCode}</Link></td><td>{order.customerName}<div className="table-subtle">{order.customerPhone || "—"}</div></td><td>{order.items.map((item) => <div className="report-order-item" key={item.id}>{item.productName} <span>× {item.quantity}</span></div>)}</td><td>{new Date(order.createdAt).toLocaleString("vi-VN")}</td><td>{orderStatusLabels[order.orderStatus] ?? order.orderStatus}</td><td>{paymentStatusLabels[order.paymentStatus] ?? order.paymentStatus}<div className="table-subtle">{order.paymentMethod}</div></td><td>{money(order.totalAmount)}</td></tr>)}
    </tbody></table></div>}
    {totalPages > 1 && <ReportPager label="đơn hàng" meta={{ page, limit: 20, total, totalPages }} loading={loading} onPage={onPage} />}
  </div>;
}

function ReportPager({ label, meta, loading, onPage }: { label: string; meta: { page: number; limit: number; total: number; totalPages: number }; loading: boolean; onPage: (page: number) => Promise<void> }) {
  return <div className="admin-pager">
    <span className="admin-pager-info">Tổng {meta.total.toLocaleString("vi-VN")} {label}</span>
    <div className="admin-pager-controls">
      <button className="admin-pager-btn" type="button" disabled={loading || meta.page <= 1} onClick={() => void onPage(meta.page - 1)}>Trước</button>
      <span className="admin-pager-page">Trang {meta.page}/{Math.max(1, meta.totalPages)}</span>
      <button className="admin-pager-btn" type="button" disabled={loading || meta.page >= meta.totalPages} onClick={() => void onPage(meta.page + 1)}>Sau</button>
    </div>
  </div>;
}
