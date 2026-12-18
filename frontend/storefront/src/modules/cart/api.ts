import { apiFetch } from "@/lib/api";
import { endpoints } from "@/lib/endpoints";
import { getAccessToken } from "@/lib/session";
import type { CartResponse } from "@/modules/cart/types";

export const CART_CHANGED_EVENT = "storefront:cart-changed";

let guestCartRequest: Promise<CartResponse> | null = null;

async function fetchCart() {
  const result = await apiFetch<CartResponse>(endpoints.cart, { cache: "no-store" });
  return result.data;
}

export function getCart() {
  if (getAccessToken()) return fetchCart();
  if (!guestCartRequest) {
    guestCartRequest = fetchCart().finally(() => { guestCartRequest = null; });
  }
  return guestCartRequest;
}

export async function claimGuestCart() {
  if (guestCartRequest) await guestCartRequest.catch(() => undefined);
  const result = await apiFetch<CartResponse>(`${endpoints.cart}/claim`, { method: "POST" });
  return result.data;
}

export async function addCartItem(variantId: string, quantity: number) {
  if (!getAccessToken()) await getCart();
  const result = await apiFetch<CartResponse>(`${endpoints.cart}/items`, {
    method: "POST",
    body: JSON.stringify({ variantId, quantity }),
  });
  return result.data;
}

export async function updateCartItem(id: string, quantity: number) {
  const result = await apiFetch<CartResponse>(`${endpoints.cart}/items/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ quantity }),
  });
  return result.data;
}

export async function removeCartItem(id: string) {
  const result = await apiFetch<CartResponse>(`${endpoints.cart}/items/${id}`, {
    method: "DELETE",
  });
  return result.data;
}

export type { CartItem, CartResponse } from "@/modules/cart/types";
