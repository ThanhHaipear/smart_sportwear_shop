"use client";

import { useEffect, useState } from "react";
import { browserApiRequest, browserApiRequestEnvelope } from "@/modules/api/browser-client";

type ReviewStatus = "PENDING" | "APPROVED" | "REJECTED";
type Review = {
  id: string;
  productId: string;
  productName: string;
  title: string | null;
  content: string | null;
  rating: number;
  status: ReviewStatus;
  verifiedPurchase: boolean;
  createdAt: string;
};

const root = "/api/v1/admin/reviews";
const labels: Record<ReviewStatus, string> = {
  PENDING: "Chờ duyệt",
  APPROVED: "Đã duyệt",
  REJECTED: "Đã từ chối",
};
const dateFormat = new Intl.DateTimeFormat("vi-VN", { dateStyle: "short", timeStyle: "short", timeZone: "Asia/Ho_Chi_Minh" });

export function AdminReviews() {
  const [status, setStatus] = useState<ReviewStatus | "">("PENDING");
  const [rating, setRating] = useState<number | "">("");
  const [page, setPage] = useState(1);
  const [list, setList] = useState<{ reviews: Review[]; totalPages: number }>();
  const [loadError, setLoadError] = useState(false);
  const [reload, setReload] = useState(0);
  const [saving, setSaving] = useState<string>();
  const [message, setMessage] = useState<{ error: boolean; text: string }>();

  useEffect(() => {
    const controller = new AbortController();
    browserApiRequestEnvelope<Review[]>(root, {
      query: { status, rating, page, limit: 20 },
      cache: "no-store",
      signal: controller.signal,
    }).then(({ data, meta }) => {
      if (!controller.signal.aborted) setList({ reviews: data, totalPages: Number(meta?.totalPages ?? 0) });
    }).catch(() => {
      if (!controller.signal.aborted) setLoadError(true);
    });
    return () => controller.abort();
  }, [status, rating, page, reload]);

  function clearList() {
    setList(undefined);
    setLoadError(false);
  }

  async function moderate(review: Review, nextStatus: "APPROVED" | "REJECTED") {
    setSaving(review.id);
    setMessage(undefined);
    try {
      await browserApiRequest(`${root}/${review.id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus }),
      });
      setMessage({ error: false, text: nextStatus === "APPROVED" ? "Đã duyệt đánh giá." : "Đã từ chối đánh giá." });
      if (status && list?.reviews.length === 1 && page > 1) setPage(page - 1);
      clearList();
      setReload((value) => value + 1);
    } catch {
      setMessage({ error: true, text: "Không thể cập nhật đánh giá. Vui lòng tải lại danh sách và thử lại." });
    } finally {
      setSaving(undefined);
    }
  }

  return (
    <section className="card panel" aria-label="Quản lý đánh giá">
      <div style={{ display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap" }}>
        <label>
          Trạng thái{" "}
          <select className="admin-btn secondary" value={status} disabled={Boolean(saving)} onChange={(event) => {
            clearList();
            setMessage(undefined);
            setPage(1);
            setStatus(event.target.value as ReviewStatus | "");
          }}>
            <option value="">Tất cả</option>
            {Object.entries(labels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label>
          Số sao{" "}
          <select className="admin-btn secondary" value={rating} disabled={Boolean(saving)} onChange={(event) => {
            clearList();
            setMessage(undefined);
            setPage(1);
            setRating(event.target.value === "" ? "" : Number(event.target.value));
          }}>
            <option value="">Tất cả</option>
            {[5, 4, 3, 2, 1].map((value) => <option key={value} value={value}>{value} sao</option>)}
          </select>
        </label>
      </div>
      {message && <p role={message.error ? "alert" : "status"}>{message.text}</p>}
      {loadError ? (
        <p role="alert">Không thể tải đánh giá. <button type="button" className="admin-btn secondary" onClick={() => {
          clearList();
          setReload((value) => value + 1);
        }}>Thử lại</button></p>
      ) : !list ? <p role="status">Đang tải đánh giá…</p> : list.reviews.length === 0 ? (
        <p>Không có đánh giá ở trang này.</p>
      ) : (
        <div style={{ overflowX: "auto", marginTop: 16 }}>
          <table className="data-table">
            <thead><tr><th>Sản phẩm</th><th>Đánh giá</th><th>Ngày gửi</th><th>Trạng thái</th><th>Thao tác</th></tr></thead>
            <tbody>
              {list.reviews.map((review) => (
                <tr key={review.id}>
                  <td>{review.productName || review.productId}</td>
                  <td style={{ minWidth: 220, overflowWrap: "anywhere", whiteSpace: "normal" }}>
                    <strong>{review.rating}/5 sao</strong>
                    {review.verifiedPurchase && <div className="table-subtle">Đã mua hàng</div>}
                    {review.title && <div><strong>{review.title}</strong></div>}
                    {review.content && <div style={{ whiteSpace: "pre-wrap" }}>{review.content}</div>}
                  </td>
                  <td><time dateTime={review.createdAt}>{dateFormat.format(new Date(review.createdAt))}</time></td>
                  <td>{labels[review.status]}</td>
                  <td>
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      {review.status !== "APPROVED" && <button type="button" className="admin-btn" disabled={Boolean(saving)}
                        onClick={() => void moderate(review, "APPROVED")}>Duyệt</button>}
                      {review.status !== "REJECTED" && <button type="button" className="admin-btn secondary" disabled={Boolean(saving)}
                        onClick={() => void moderate(review, "REJECTED")}>Từ chối</button>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list && (page > 1 || list.totalPages > 1) && (
        <nav aria-label="Phân trang đánh giá" style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 16 }}>
          <button type="button" className="admin-btn secondary" disabled={page === 1 || Boolean(saving)} onClick={() => {
            clearList();
            setPage(page - 1);
          }}>Trang trước</button>
          <span>Trang {page}</span>
          <button type="button" className="admin-btn secondary" disabled={page >= list.totalPages || Boolean(saving)} onClick={() => {
            clearList();
            setPage(page + 1);
          }}>Trang sau</button>
        </nav>
      )}
    </section>
  );
}
