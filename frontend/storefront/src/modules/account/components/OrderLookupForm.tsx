"use client";

import { useState } from "react";
import Link from "next/link";
import { ApiError } from "@/lib/api";
import { lookupOrder } from "@/modules/account/api";
import { getOrderStatusLabel } from "@/modules/account/order-labels";
import type { OrderTrackingResult } from "@/modules/account/types";

const PAYMENT_LABELS: Record<string, string> = {
  UNPAID: "Chưa thanh toán", PENDING: "Chờ thanh toán", PAID: "Đã thanh toán",
  FAILED: "Thanh toán không thành công", REFUNDED: "Đã hoàn tiền",
  PARTIALLY_REFUNDED: "Đã hoàn một phần", CANCELLED: "Đã hủy thanh toán", EXPIRED: "Hết hạn thanh toán",
};

export function OrderLookupForm({ isGuest }: { isGuest: boolean }) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<OrderTrackingResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const values = new FormData(event.currentTarget);
    const code = String(values.get("orderCode") ?? "");
    const phone = String(values.get("phone") ?? "");
    setResult(null);
    setError(null);
    setBusy(true);
    try {
      setResult(await lookupOrder(code.trim().toUpperCase(), phone.trim()));
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) setError("Không tìm thấy đơn hàng. Hãy kiểm tra lại mã đơn và số điện thoại nhận hàng.");
      else if (err instanceof ApiError && err.status === 429) setError("Bạn đã tra cứu quá nhiều lần. Vui lòng chờ một phút rồi thử lại.");
      else if (err instanceof ApiError && (err.status === 400 || err.status === 422)) setError("Vui lòng nhập mã đơn hàng và số điện thoại hợp lệ.");
      else setError("Chưa thể tra cứu đơn hàng lúc này. Vui lòng thử lại sau.");
    } finally {
      setBusy(false);
    }
  }

  const inputClass = "mt-2 h-12 w-full rounded-lg border border-ivy-hairline bg-white px-4 text-[15px] text-ivy-dark outline-none focus:border-ivy-dark";
  return (
    <section className="mb-8 rounded-xl border border-ivy-hairline p-5 md:p-8">
      <h2 className="text-[22px] font-semibold text-ivy-dark">Kiểm tra trạng thái đơn hàng</h2>
      <p className="mt-2 text-sm leading-6 text-ivy-text">Nhập mã đơn và số điện thoại người nhận đã dùng khi đặt hàng.</p>
      <form method="post" onSubmit={submit} className="mt-5 grid max-w-2xl gap-4 sm:grid-cols-2">
        <label className="text-sm font-semibold text-ivy-dark">Mã đơn hàng
          <input name="orderCode" required maxLength={64} disabled={busy} onChange={() => { setResult(null); setError(null); }} placeholder="VD: ORD-1234ABCD" autoCapitalize="characters" className={inputClass} />
        </label>
        <label className="text-sm font-semibold text-ivy-dark">Số điện thoại nhận hàng
          <input name="phone" required maxLength={25} type="tel" disabled={busy} onChange={() => { setResult(null); setError(null); }} placeholder="VD: 0912345678" autoComplete="tel" className={inputClass} />
        </label>
        <button type="submit" disabled={busy} className="min-h-12 rounded-lg bg-ivy-dark px-6 text-sm font-semibold text-white disabled:opacity-50 sm:col-span-2">{busy ? "Đang tra cứu…" : "Tra cứu"}</button>
      </form>
      {error ? <p role="alert" className="mt-4 text-sm text-[#C62127]">{error}</p> : null}
      {result ? <div role="status" className="mt-6 max-w-2xl rounded-xl border border-ivy-hairline bg-[#f8f9f8] p-5">
        <p className="text-sm text-ivy-text-muted">Đơn {result.orderCode}</p>
        <h3 className="mt-1 text-lg font-semibold text-ivy-dark">{getOrderStatusLabel(result.orderStatus)}</h3>
        <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">
          <div><dt className="text-ivy-text-muted">Ngày đặt hàng</dt><dd className="font-medium text-ivy-dark">{new Date(result.placedAt).toLocaleDateString("vi-VN")}</dd></div>
          <div><dt className="text-ivy-text-muted">Thanh toán</dt><dd className="font-medium text-ivy-dark">{PAYMENT_LABELS[result.paymentStatus] ?? "Đang cập nhật"}</dd></div>
        </dl>
      </div> : null}
      {isGuest ? <p className="mt-5 text-sm text-ivy-text">Đã có tài khoản? <Link href="/dang-nhap?next=/tra-cuu-don-hang" className="font-semibold text-ivy-dark underline">Đăng nhập</Link> để xem đầy đủ lịch sử và chi tiết đơn hàng.</p> : null}
    </section>
  );
}
