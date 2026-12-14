"use client";

import Link from "next/link";
import { useEffect, useState, useSyncExternalStore, type FormEvent } from "react";
import { ApiError, apiFetch } from "@/lib/api";
import { endpoints } from "@/lib/endpoints";
import { getAccessTokenSubject, onSessionChange } from "@/lib/session";
import type { ReviewSummary } from "@/modules/product/types";

type ReviewStatus = "PENDING" | "APPROVED" | "REJECTED";
type Eligibility = { eligible: boolean; reviewStatus: ReviewStatus | null };
type Review = {
  id: string;
  rating: number;
  title: string | null;
  content: string | null;
  verifiedPurchase: boolean;
  createdAt: string;
};

const statusMessages: Record<ReviewStatus, string> = {
  PENDING: "Đánh giá của bạn đang chờ duyệt.",
  APPROVED: "Đánh giá của bạn đã được duyệt.",
  REJECTED: "Đánh giá của bạn đã bị từ chối.",
};
const dateFormat = new Intl.DateTimeFormat("vi-VN", { dateStyle: "medium", timeZone: "Asia/Ho_Chi_Minh" });
const fieldClass = "w-full rounded-lg border border-ivy-hairline px-3 py-2 text-ivy-dark";
const buttonClass = "rounded-lg border border-ivy-dark px-4 py-2 font-medium disabled:opacity-50";

export function ProductReviews({ productId, summary }: { productId: string; summary?: ReviewSummary }) {
  const customer = useSyncExternalStore(onSessionChange, getAccessTokenSubject, () => null);
  const reviewsPath = `${endpoints.product(productId)}/reviews`;
  const [page, setPage] = useState(1);
  const [list, setList] = useState<{ page: number; reviews: Review[]; totalPages: number }>();
  const [listError, setListError] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    apiFetch<Review[]>(reviewsPath, { query: { page, limit: 5 }, cache: "no-store", signal: controller.signal })
      .then(({ data, meta }) => {
        if (!controller.signal.aborted) setList({ page, reviews: data, totalPages: Number(meta?.totalPages ?? 0) });
      })
      .catch(() => { if (!controller.signal.aborted) setListError(true); });
    return () => controller.abort();
  }, [reviewsPath, page, retry]);

  function changePage(next: number) {
    setListError(false);
    setList(undefined);
    setPage(next);
  }

  return (
    <section id="danh-gia" aria-labelledby="product-reviews-title" className="mt-12 scroll-mt-28 border-t border-ivy-hairline pt-8 text-ivy-dark">
      <h2 id="product-reviews-title" className="text-2xl font-semibold">Đánh giá sản phẩm</h2>
      {Boolean(summary?.reviewCount) && (
        <p className="mt-2 text-ivy-text">
          {summary?.averageRating.toLocaleString("vi-VN", { maximumFractionDigits: 1 })}/5 sao · {summary?.reviewCount} đánh giá
        </p>
      )}
      <div className="mt-5 rounded-lg border border-ivy-hairline p-4">
        {customer ? <ReviewForm key={customer} productId={productId} reviewsPath={reviewsPath} /> : (
          <p><Link href="/dang-nhap" className="font-semibold underline">Đăng nhập</Link> để đánh giá sản phẩm trong đơn đã giao.</p>
        )}
      </div>
      <div className="mt-5">
        {listError ? (
          <p role="alert">Không thể tải đánh giá. <button type="button" className="underline" onClick={() => {
            setListError(false);
            setRetry((value) => value + 1);
          }}>Thử lại</button></p>
        ) : list?.page !== page ? <p role="status">Đang tải đánh giá…</p> : list.reviews.length === 0 ? (
          <p>Chưa có đánh giá được duyệt.</p>
        ) : (
          <ul className="divide-y divide-ivy-hairline">
            {list.reviews.map((review) => (
              <li key={review.id} className="space-y-2 py-4">
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
                  <span className="font-semibold">{review.rating}/5 sao</span>
                  <span>{review.verifiedPurchase ? "Đã mua hàng" : "Khách hàng"}</span>
                  <time dateTime={review.createdAt} className="text-ivy-text">{dateFormat.format(new Date(review.createdAt))}</time>
                </div>
                {review.title && <p className="break-words font-medium">{review.title}</p>}
                {review.content && <p className="whitespace-pre-wrap break-words">{review.content}</p>}
              </li>
            ))}
          </ul>
        )}
        {list && (page > 1 || list.totalPages > 1) && (
          <nav aria-label="Phân trang đánh giá" className="mt-4 flex items-center gap-3">
            <button type="button" className={buttonClass} disabled={page <= 1} onClick={() => changePage(page - 1)}>Trang trước</button>
            <span>Trang {page}</span>
            <button type="button" className={buttonClass} disabled={page >= list.totalPages} onClick={() => changePage(page + 1)}>Trang sau</button>
          </nav>
        )}
      </div>
    </section>
  );
}

function ReviewForm({ productId, reviewsPath }: { productId: string; reviewsPath: string }) {
  const [eligibility, setEligibility] = useState<Eligibility>();
  const [checkError, setCheckError] = useState(false);
  const [check, setCheck] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    apiFetch<Eligibility>(`/api/v1/me/products/${productId}/review-eligibility`, { cache: "no-store", signal: controller.signal })
      .then(({ data }) => { if (!controller.signal.aborted) setEligibility(data); })
      .catch(() => { if (!controller.signal.aborted) setCheckError(true); });
    return () => controller.abort();
  }, [productId, check]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!eligibility?.eligible || submitting) return;
    const form = new FormData(event.currentTarget);
    setSubmitting(true);
    setError("");
    try {
      await apiFetch(reviewsPath, {
        method: "POST",
        body: JSON.stringify({
          rating: Number(form.get("rating")),
          title: String(form.get("title")).trim() || null,
          content: String(form.get("content")).trim() || null,
        }),
      });
      setEligibility({ eligible: false, reviewStatus: "PENDING" });
    } catch (reason) {
      if (reason instanceof ApiError && [403, 409].includes(reason.status)) {
        setEligibility(undefined);
        setCheck((value) => value + 1);
      } else {
        setError("Không thể gửi đánh giá. Vui lòng thử lại.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  if (checkError) return <p role="alert">Không thể kiểm tra quyền đánh giá. <button type="button" className="underline" onClick={() => {
    setCheckError(false);
    setCheck((value) => value + 1);
  }}>Thử lại</button></p>;
  if (!eligibility) return <p role="status">Đang kiểm tra đơn hàng…</p>;
  if (eligibility.reviewStatus) return <p role="status">{statusMessages[eligibility.reviewStatus]}</p>;
  if (!eligibility.eligible) return <p>Bạn có thể đánh giá sau khi đơn hàng chứa sản phẩm này đã giao thành công.</p>;

  return (
    <form onSubmit={submit} className="space-y-4">
      <h3 className="text-lg font-semibold">Viết đánh giá</h3>
      <label className="block max-w-48 space-y-1">
        <span>Số sao</span>
        <select name="rating" required defaultValue="" className={fieldClass}>
          <option value="" disabled>Chọn số sao</option>
          {[5, 4, 3, 2, 1].map((rating) => <option key={rating} value={rating}>{rating} sao</option>)}
        </select>
      </label>
      <label className="block space-y-1"><span>Tiêu đề (tùy chọn)</span><input name="title" maxLength={200} className={fieldClass} /></label>
      <label className="block space-y-1"><span>Nội dung (tùy chọn)</span><textarea name="content" rows={4} className={fieldClass} /></label>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      <button type="submit" disabled={submitting} className={`${buttonClass} bg-ivy-dark text-white`}>
        {submitting ? "Đang gửi…" : "Gửi đánh giá"}
      </button>
    </form>
  );
}
