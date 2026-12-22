import { apiFetch } from "@/lib/api";
import { endpoints } from "@/lib/endpoints";
import type {
  AddressResponse,
  OrderResponse,
  OrderTrackingResult,
  PagedResult,
  RefundResponse,
  WishlistResponse,
} from "@/modules/account/types";
import type { ProductListItem } from "@/modules/product/types";

export async function lookupOrder(orderCode: string, phone: string) {
  const result = await apiFetch<OrderTrackingResult>(endpoints.orderLookup, {
    method: "POST", body: JSON.stringify({ orderCode, phone }), cache: "no-store",
  });
  return result.data;
}

export async function getWishlist() {
  const result = await apiFetch<WishlistResponse>(endpoints.wishlist.root);
  return result.data;
}

export async function addWishlistItem(productId: string) {
  const result = await apiFetch<WishlistResponse>(endpoints.wishlist.items, {
    method: "POST",
    body: JSON.stringify({ productId }),
  });
  return result.data;
}

export async function removeWishlistItem(productId: string) {
  const result = await apiFetch<WishlistResponse>(endpoints.wishlist.item(productId), {
    method: "DELETE",
  });
  return result.data;
}

export async function listAddresses() {
  const result = await apiFetch<AddressResponse[]>(endpoints.addresses.root);
  return result.data;
}

type AddressInput = {
  receiverName: string;
  phone: string;
  province: string;
  // Vietnam's 2025 administrative reform dropped this tier - optional now.
  district?: string;
  ward: string;
  addressLine: string;
  isDefault?: boolean;
};

export function normalizeAddress(payload: AddressInput) {
  const address = {
    ...payload,
    receiverName: payload.receiverName.trim(),
    phone: payload.phone.trim(),
    province: payload.province.trim(),
    district: payload.district?.trim(),
    ward: payload.ward.trim(),
    addressLine: payload.addressLine.trim(),
  };
  if (!address.receiverName) throw new Error("Vui lòng nhập họ và tên người nhận.");
  if (address.receiverName.length > 150) throw new Error("Họ và tên người nhận không được vượt quá 150 ký tự.");
  if (!/^[0-9+\-() ]{8,20}$/.test(address.phone)) throw new Error("Vui lòng nhập số điện thoại hợp lệ (8–20 ký tự).");
  if (!address.province) throw new Error("Vui lòng chọn tỉnh/thành phố.");
  if (!address.ward) throw new Error("Vui lòng chọn phường/xã.");
  if (!address.addressLine) throw new Error("Vui lòng nhập địa chỉ chi tiết (số nhà, đường, thôn hoặc buôn).");
  if (address.addressLine.length > 255) throw new Error("Địa chỉ chi tiết không được vượt quá 255 ký tự.");
  return address;
}

export async function createAddress(payload: AddressInput) {
  const result = await apiFetch<AddressResponse>(endpoints.addresses.root, {
    method: "POST",
    body: JSON.stringify(normalizeAddress(payload)),
  });
  return result.data;
}

export async function updateAddress(
  id: string,
  payload: Partial<{
    receiverName: string;
    phone: string;
    province: string;
    district: string;
    ward: string;
    addressLine: string;
  }>,
) {
  const result = await apiFetch<AddressResponse>(endpoints.addresses.item(id), {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return result.data;
}

export async function deleteAddress(id: string) {
  await apiFetch(endpoints.addresses.item(id), {
    method: "DELETE",
  });
}

export async function setDefaultAddress(id: string) {
  const result = await apiFetch<AddressResponse>(endpoints.addresses.default(id), {
    method: "PATCH",
  });
  return result.data;
}

export async function listMyOrders(query?: { page?: number; limit?: number; status?: string }) {
  const result = await apiFetch<OrderResponse[]>(endpoints.orders.mine, {
    method: "GET",
    query,
    cache: "no-store",
  });
  return result as PagedResult<OrderResponse[]>;
}

export async function getOrderDetail(id: string) {
  const result = await apiFetch<OrderResponse>(endpoints.orders.detail(id), { cache: "no-store" });
  await fillMissingOrderThumbnails(result.data);
  return result.data;
}

async function fillMissingOrderThumbnails(order: OrderResponse) {
  const items = order.items.filter((item) => !item.thumbnail);
  const productIds = [...new Set(items.map((item) => item.productId))];
  const batches: Promise<Pick<ProductListItem, "id" | "thumbnail">[]>[] = [];
  for (let start = 0; start < productIds.length; start += 100) {
    batches.push(apiFetch<Pick<ProductListItem, "id" | "thumbnail">[]>(endpoints.productCards, {
      query: { ids: productIds.slice(start, start + 100).join(",") },
    }).then(({ data }) => data).catch(() => []));
  }
  const cards = (await Promise.all(batches)).flat();
  const thumbnails = new Map(cards.map((card) => [card.id, card.thumbnail]));
  for (const item of items) {
    item.thumbnail = thumbnails.get(item.productId) ?? null;
  }
}

/**
 * Enforces server-side that the order is actually invoice-eligible (paid,
 * not cancelled) and assigns its invoice number on first call - see
 * OrderService.getOrderInvoice. Throws ApiError on an ineligible order.
 */
export async function getOrderInvoice(id: string) {
  const result = await apiFetch<OrderResponse>(`${endpoints.orders.detail(id)}/invoice`);
  return result.data;
}

export type RefundDestinationInput = {
  bankCode: string;
  bankName: string;
  accountNumber: string;
  accountName: string;
};

export async function cancelOrder(
  id: string,
  input?: { reason?: string } & Partial<RefundDestinationInput>,
) {
  const result = await apiFetch<OrderResponse>(`${endpoints.orders.detail(id)}/cancel`, {
    method: "POST",
    body: JSON.stringify({
      reason: input?.reason || null,
      bankCode: input?.bankCode || null,
      bankName: input?.bankName || null,
      accountNumber: input?.accountNumber || null,
      accountName: input?.accountName || null,
    }),
  });
  await fillMissingOrderThumbnails(result.data);
  return result.data;
}

export async function getOrderRefunds(id: string) {
  const result = await apiFetch<RefundResponse[]>(endpoints.orders.refunds(id), { cache: "no-store" });
  return result.data;
}

export async function updateRefundDestination(id: string, input: RefundDestinationInput) {
  const result = await apiFetch<RefundResponse>(endpoints.orders.refundDestination(id), {
    method: "PUT",
    body: JSON.stringify(input),
  });
  return result.data;
}

export type {
  AddressResponse,
  OrderItem,
  OrderResponse,
  PagedResult,
  RefundResponse,
  WishlistItem,
  WishlistResponse,
} from "@/modules/account/types";
