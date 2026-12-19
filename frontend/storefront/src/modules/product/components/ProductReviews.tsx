"use client";

import Link from "next/link";
import { useEffect, useState, useSyncExternalStore, type FormEvent } from "react";
import { ApiError, apiFetch } from "@/lib/api";
import { endpoints } from "@/lib/endpoints";
import { getAccessTokenSubject, onSessionChange } from "@/lib/session";
import type { ReviewSummary } from "@/modules/product/types";
import { useReviewSummary } from "@/modules/product/components/ReviewSummaryProvider";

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
const REVIEW_REFRESH_INTERVAL_MS = 5_000;

function subscribeToReviewRefresh(refresh: () => void) {
  const refreshIfVisible = () => {
    if (document.visibilityState === "visible") refresh();
  };
  const timer = window.setInterval(refreshIfVisible, REVIEW_REFRESH_INTERVAL_MS);
  document.addEventListener("visibilitychange", refreshIfVisible);
  window.addEventListener("focus", refreshIfVisible);
  return () => {
    window.clearInterval(timer);
    document.removeEventListener("visibilitychange", refreshIfVisible);
    window.removeEventListener("focus", refreshIfVisible);
  };
}

export function ProductReviews({ productId, summary }: { productId: string; summary?: ReviewSummary }) {
  const customer = useSyncExternalStore(onSessionChange, getAccessTokenSubject, () => null);
  const reviewSummary = useReviewSummary();
  const setSummary = reviewSummary?.setSummary;
  const currentSummary = reviewSummary?.summary ?? summary;
  const reviewsPath = `${endpoints.product(productId)}/reviews`;
  const [page, setPage] = useState(1);
  const [rating, setRating] = useState<number | "">("");
  const [list, setList] = useState<{ page: number; reviews: Review[]; totalPages: number }>();
  const [listError, setListError] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let loading = false;
    let hasLoaded = false;
    async function refresh() {
      if (loading || controller.signal.aborted) return;
      loading = true;
      try {
        const { data, meta } = await apiFetch<Review[]>(reviewsPath, {
          query: { page, limit: 5, rating }, cache: "no-store", signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        const totalPages = Number(meta?.totalPages ?? 0);
        const summary = meta?.reviewSummary as ReviewSummary | undefined;
        if (summary && typeof summary.averageRating === "number" && typeof summary.reviewCount === "number") {
          setSummary?.(summary);
        }
        if (page > Math.max(1, totalPages)) {
          setPage(Math.max(1, totalPages));
          return;
        }
        setList({ page, reviews: data, totalPages });
        setListError(false);
        hasLoaded = true;
      } catch {
        if (!controller.signal.aborted && !hasLoaded) setListError(true);
      } finally {
        loading = false;
      }
    }
    void refresh();
    const unsubscribe = subscribeToReviewRefresh(() => void refresh());
    return () => {
      unsubscribe();
      controller.abort();
    };
  }, [reviewsPath, page, rating, retry, setSummary]);

  function changePage(next: number) {
    setListError(false);
    setList(undefined);
    setPage(next);
  }

  return (
    <section id="danh-gia" aria-labelledby="product-reviews-title" className="mt-12 scroll-mt-28 border-t border-ivy-hairline pt-8 text-ivy-dark">
      <h2 id="product-reviews-title" className="text-2xl font-semibold">Đánh giá sản phẩm</h2>
      {Boolean(currentSummary?.reviewCount) && (
        <p className="mt-2 text-ivy-text">
          {currentSummary?.averageRating.toLocaleString("vi-VN", { maximumFractionDigits: 1 })}/5 sao · {currentSummary?.reviewCount} đánh giá
        </p>
      )}
      <div className="mt-5 rounded-lg border border-ivy-hairline p-4">
        {customer ? <ReviewForm key={customer} productId={productId} reviewsPath={reviewsPath} /> : (
          <p><Link href="/dang-nhap" className="font-semibold underline">Đăng nhập</Link> để đánh giá sản phẩm trong đơn đã giao.</p>
        )}
      </div>
      <div className="mt-5">
        <label className="mb-4 flex flex-wrap items-center gap-3">
          <span>Số sao</span>
          <select className={`${fieldClass} max-w-40`} value={rating} onChange={(event) => {
            setRating(event.target.value === "" ? "" : Number(event.target.value));
            changePage(1);
          }}>
            <option value="">Tất cả</option>
            {[5, 4, 3, 2, 1].map((value) => <option key={value} value={value}>{value} sao</option>)}
          </select>
        </label>
        {listError ? (
          <p role="alert">Không thể tải đánh giá. <button type="button" className="underline" onClick={() => {
            setListError(false);
            setRetry((value) => value + 1);
          }}>Thử lại</button></p>
        ) : list?.page !== page ? <p role="status">Đang tải đánh giá…</p> : list.reviews.length === 0 ? (
          <p>{rating ? `Chưa có đánh giá ${rating} sao được duyệt.` : "Chưa có đánh giá được duyệt."}</p>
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
  const hasReview = Boolean(eligibility?.reviewStatus);

  useEffect(() => {
    if (submitting) return;
    const controller = new AbortController();
    let loading = false;
    let hasLoaded = hasReview;
    async function refresh() {
      if (loading || controller.signal.aborted) return;
      loading = true;
      try {
        const { data } = await apiFetch<Eligibility>(`/api/v1/me/products/${productId}/review-eligibility`, {
          cache: "no-store", signal: controller.signal,
        });
        if (!controller.signal.aborted) {
          setEligibility(data);
          setCheckError(false);
          hasLoaded = true;
        }
      } catch {
        if (!controller.signal.aborted && !hasLoaded) setCheckError(true);
      } finally {
        loading = false;
      }
    }
    void refresh();
    const unsubscribe = hasReview ? subscribeToReviewRefresh(() => void refresh()) : undefined;
    return () => {
      unsubscribe?.();
      controller.abort();
    };
  }, [productId, check, hasReview, submitting]);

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
