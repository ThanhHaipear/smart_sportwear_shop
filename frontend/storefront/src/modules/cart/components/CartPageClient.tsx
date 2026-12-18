"use client";

import { useEffect, useMemo, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import { getApiErrorMessage } from "@/lib/api-errors";
import { catalogImageUrl, shouldBypassImageOptimization } from "@/lib/image";
import { emitSessionChange, getAccessToken, onSessionChange } from "@/lib/session";
import { getCart, removeCartItem, updateCartItem } from "@/modules/cart/api";
import { NO_IMAGE } from "@/modules/ui/placeholder";
import type { CartItem, CartResponse } from "@/modules/cart/types";
import { saveCheckoutSelection } from "@/modules/checkout/selection";
import { CartRecommendations } from "@/modules/recommendation/CartRecommendations";
import { finishGuestCartClaim, hasPendingGuestCartClaim } from "@/modules/auth/complete-sign-in";

function CartThumbnail({ productId, productName, thumbnail }: Pick<CartItem, "productId" | "productName" | "thumbnail">) {
  const src = catalogImageUrl(thumbnail || NO_IMAGE);
  return (
    <Link href={`/sanpham/${productId}`} className="relative col-start-2 row-span-2 row-start-1 aspect-[0.78] w-[76px] self-start overflow-hidden rounded-md bg-[#f5f5f5] xl:col-auto xl:row-auto xl:w-[120px]">
      <Image
        src={src}
        alt={productName}
        fill
        sizes="(max-width: 1279px) 76px, 120px"
        unoptimized={shouldBypassImageOptimization(src)}
        className="object-cover"
      />
    </Link>
  );
}

export function CartPageClient() {
  const [cart, setCart] = useState<CartResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pendingItemId, setPendingItemId] = useState<string | null>(null);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  const loadCart = async () => {
    setLoading(true);
    setError(null);
    try {
      const response = getAccessToken() && hasPendingGuestCartClaim()
        ? (await finishGuestCartClaim()).cart : await getCart();
      setCart(response);
      setSelectedIds(response.items.map((item) => item.id));
      emitSessionChange();
    } catch (err) {
      setError(getApiErrorMessage(err, "Không thể tải giỏ hàng."));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadCart();
  }, []);

  // Track login state so the "save cart" prompt only shows for guests. Deferred
  // off the effect body to avoid a synchronous setState; kept in sync on login/logout.
  useEffect(() => {
    const sync = () => setIsAuthenticated(Boolean(getAccessToken()));
    const timer = setTimeout(sync, 0);
    const unsubscribe = onSessionChange(sync);
    return () => {
      clearTimeout(timer);
      unsubscribe();
    };
  }, []);

  const selectedSubtotal = useMemo(() => cart?.items
    .filter((item) => selectedIds.includes(item.id))
    .reduce((sum, item) => sum + item.lineTotal, 0) ?? 0, [cart, selectedIds]);

  const handleQuantityChange = async (itemId: string, quantity: number) => {
    if (quantity < 1) return;
    setPendingItemId(itemId);
    try {
      const response = await updateCartItem(itemId, quantity);
      setCart(response);
      emitSessionChange();
    } catch (err) {
      setError(getApiErrorMessage(err, "Không thể cập nhật số lượng."));
    } finally {
      setPendingItemId(null);
    }
  };

  const handleRemove = async (itemId: string) => {
    setPendingItemId(itemId);
    try {
      const response = await removeCartItem(itemId);
      setCart(response);
      emitSessionChange();
    } catch (err) {
      setError(getApiErrorMessage(err, "Không thể xóa sản phẩm khỏi giỏ."));
    } finally {
      setPendingItemId(null);
    }
  };

  return (
    <main className="page-below-header flex-1 border-b border-ivy-hairline">
      <div className="mx-auto max-w-[1368px] px-4 py-6 xl:px-0 xl:py-12">
        <div className="mb-6 xl:mb-10">
          <p className="mb-3 text-[13px] uppercase tracking-[0.24em] text-ivy-text-muted">Điểm Đến Thể Thao</p>
          <h1 className="text-[28px] font-semibold uppercase tracking-[0.06em] text-ivy-dark xl:text-[40px]">Giỏ hàng</h1>
        </div>

        {error ? <div className="mb-6 flex items-center gap-3 text-[14px] text-[#C62127]" role="alert">
          <p>{error}</p>
          <button type="button" onClick={() => void loadCart()} className="font-semibold underline">Thử lại</button>
        </div> : null}

        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px] xl:gap-10">
          <section className="overflow-hidden border border-ivy-hairline">
            <div className="hidden grid-cols-[24px_120px_minmax(0,1fr)_110px_120px_110px] gap-4 border-b border-ivy-hairline px-5 py-4 text-[13px] font-semibold uppercase tracking-[0.04em] text-ivy-text-muted xl:grid">
              <span />
              <span>Sản phẩm</span>
              <span>Thông tin</span>
              <span>Đơn giá</span>
              <span>Số lượng</span>
              <span>Tạm tính</span>
            </div>

            {loading ? (
              <div className="px-6 py-10 text-[15px] text-ivy-text">Đang tải giỏ hàng...</div>
            ) : cart && cart.items.length > 0 ? (
              <>
                {cart.items.map((item) => (
                  <div
                    key={item.id}
                    className="grid grid-cols-[18px_76px_minmax(0,1fr)] items-start gap-x-3 gap-y-2 border-b border-ivy-hairline px-3 py-4 xl:grid-cols-[24px_120px_minmax(0,1fr)_110px_120px_110px] xl:items-center xl:gap-4 xl:px-5 xl:py-6"
                  >
                    <input
                      type="checkbox"
                      aria-label={`Chọn ${item.productName} để thanh toán`}
                      checked={selectedIds.includes(item.id)}
                      onChange={(event) => setSelectedIds((current) => event.target.checked
                        ? [...current, item.id]
                        : current.filter((id) => id !== item.id))}
                      className="col-start-1 row-start-1 mt-1 size-4 accent-ivy-dark xl:col-auto xl:row-auto xl:mt-0"
                    />
                    <CartThumbnail productId={item.productId} productName={item.productName} thumbnail={item.thumbnail} />
                    <div className="col-start-3 row-start-1 min-w-0 xl:col-auto xl:row-auto">
                      <Link href={`/sanpham/${item.productId}`} className="mb-1 block break-words text-[15px] font-semibold text-ivy-dark xl:mb-3 xl:text-[18px]">{item.productName}</Link>
                      <p className="text-[13px] leading-5 text-ivy-text xl:text-[14px] xl:leading-7">Màu sắc: {item.color || "Đang cập nhật"}</p>
                      <p className="text-[13px] leading-5 text-ivy-text xl:text-[14px] xl:leading-7">Kích thước: {item.size || "Đang cập nhật"}</p>
                      <p className="mt-1 text-sm font-medium text-ivy-dark xl:hidden">{item.price.toLocaleString("vi-VN")}đ / sản phẩm</p>
                    </div>
                    <div className="hidden text-[16px] font-semibold text-ivy-dark xl:block">{item.price.toLocaleString("vi-VN")}đ</div>
                    <div className="col-start-3 row-start-2 flex flex-wrap items-center justify-between gap-2 xl:contents">
                    <div className="flex items-center">
                      <button
                        aria-label={`Giảm số lượng ${item.productName}`}
                        className="flex h-9 w-8 items-center justify-center border border-ivy-hairline text-ivy-dark disabled:opacity-50 xl:h-10 xl:w-10"
                        onClick={() => void handleQuantityChange(item.id, item.quantity - 1)}
                        disabled={item.quantity <= 1 || pendingItemId === item.id}
                      >
                        -
                      </button>
                      <div className="flex h-9 w-8 items-center justify-center border-y border-ivy-hairline text-ivy-dark xl:h-10 xl:w-9">
                        {item.quantity}
                      </div>
                      <button
                        aria-label={`Tăng số lượng ${item.productName}`}
                        className="flex h-9 w-8 items-center justify-center border border-ivy-hairline text-ivy-dark disabled:opacity-50 xl:h-10 xl:w-10"
                        onClick={() => void handleQuantityChange(item.id, item.quantity + 1)}
                        disabled={pendingItemId === item.id}
                      >
                        +
                      </button>
                    </div>
                    <div className="text-[15px] font-semibold text-ivy-dark xl:text-[16px]">{item.lineTotal.toLocaleString("vi-VN")}đ</div>
                    </div>
                    <div className="col-start-3 row-start-3 xl:col-span-6 xl:row-auto">
                      <button
                        className="text-[13px] uppercase tracking-[0.04em] text-ivy-text underline"
                        onClick={() => void handleRemove(item.id)}
                        disabled={pendingItemId === item.id}
                      >
                        Xóa sản phẩm
                      </button>
                    </div>
                  </div>
                ))}

                <div className="flex items-center justify-between px-4 py-4 xl:px-6 xl:py-5">
                  <Link href="/" className="text-[14px] underline text-ivy-dark">
                    Tiếp tục mua sắm
                  </Link>
                  <button
                    className="text-[14px] text-ivy-text"
                    onClick={() => void Promise.all(cart.items.map((item) => handleRemove(item.id)))}
                  >
                    Xóa tất cả
                  </button>
                </div>
              </>
            ) : (
              <div className="px-6 py-10 text-[15px] text-ivy-text">
                Giỏ hàng của bạn đang trống. Hãy chọn sản phẩm ở trang danh mục hoặc chi tiết sản phẩm.
              </div>
            )}
          </section>

          <aside className="h-fit border border-ivy-hairline px-4 py-5 xl:px-6 xl:py-8">
            <h2 className="mb-4 text-[22px] font-semibold uppercase tracking-[0.04em] text-ivy-dark xl:mb-6 xl:text-[28px]">Tóm tắt đơn hàng</h2>
            <div className="space-y-4 border-b border-ivy-hairline pb-6">
              <div className="flex items-center justify-between text-[15px] text-ivy-text">
                <span>Tạm tính</span>
                <span>{selectedSubtotal.toLocaleString("vi-VN")}đ</span>
              </div>
              <div className="flex items-center justify-between text-[15px] text-ivy-text">
                <span>Phí vận chuyển</span>
                <span>Được tính ở bước thanh toán</span>
              </div>
            </div>
            <div className="flex items-center justify-between py-6 text-[24px] font-semibold text-ivy-dark">
              <span>Tổng cộng</span>
              <span>{selectedSubtotal.toLocaleString("vi-VN")}đ</span>
            </div>

            <div className="space-y-4">
              <Link
                href="/thanh-toan"
                onClick={(event) => {
                  if (selectedIds.length === 0) event.preventDefault();
                  else saveCheckoutSelection(selectedIds, isAuthenticated ? undefined : cart?.items
                    .filter((item) => selectedIds.includes(item.id)).map((item) => item.variantId));
                }}
                className="flex h-12 w-full items-center justify-center rounded-tl-[20px] rounded-br-[20px] bg-ivy-dark text-[14px] font-semibold uppercase tracking-[0.05em] text-white"
              >
                Tiến hành thanh toán
              </Link>
              {!isAuthenticated ? (
                <Link
                  href="/dang-nhap?next=/gio-hang"
                  className="flex h-12 items-center justify-center rounded-tl-[20px] rounded-br-[20px] border border-ivy-dark text-[14px] font-semibold uppercase tracking-[0.05em] text-ivy-dark"
                >
                  Đăng nhập để lưu giỏ
                </Link>
              ) : null}
            </div>
          </aside>
        </div>
        {cart && cart.items.length > 0 ? (
          <CartRecommendations productIds={cart.items.map((item) => item.productId)} />
        ) : null}
      </div>
    </main>
  );
}
