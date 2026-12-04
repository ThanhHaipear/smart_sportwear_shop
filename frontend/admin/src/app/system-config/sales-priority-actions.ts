"use server";

import { apiRequest, ApiRequestError } from "@/modules/api/client";
import { adminEndpoints } from "@/modules/api/endpoints";
import { MAX_PRIORITY_SELECTIONS } from "@/modules/settings/sales-priorities";
import type { PriorityCandidatePage, PriorityConfiguration, PrioritySearch, PrioritySelection } from "@/modules/settings/sales-priorities";

function failure(error: unknown, fallback: string) {
  if (error instanceof ApiRequestError && error.status === 401) return "Phiên đăng nhập đã hết hạn.";
  return error instanceof ApiRequestError ? (error.payload as { message?: string } | null)?.message ?? fallback : fallback;
}

export async function loadPriorityCandidates(query: PrioritySearch) {
  try {
    return { data: await apiRequest<PriorityCandidatePage>(adminEndpoints.salesPriorityCandidates, { query, cache: "no-store" }) };
  } catch (error) {
    return { error: failure(error, "Không tải được sản phẩm trong kho.") };
  }
}

export async function loadAllPriorityCandidates(query: Omit<PrioritySearch, "page">, selectedIds: string[]) {
  const limitError = `Chỉ có thể chọn tối đa ${MAX_PRIORITY_SELECTIONS} sản phẩm. Hãy thu hẹp bộ lọc.`;
  if (selectedIds.length > MAX_PRIORITY_SELECTIONS) return { error: limitError };
  const seen = new Set(selectedIds);
  const selections: PrioritySelection[] = [];
  let page = 1;
  while (true) {
    const result = await loadPriorityCandidates({ ...query, page });
    if (!result.data) return { error: result.error ?? "Không tải được sản phẩm trong kho." };

    for (const { productId, name } of result.data.items) {
      if (seen.has(productId)) continue;
      if (seen.size >= MAX_PRIORITY_SELECTIONS) return { error: limitError };
      seen.add(productId);
      selections.push({ productId, name, channels: [] });
    }
    if (!result.data.hasMore) return { data: selections };
    page++;
  }
}

export async function loadPriorityConfiguration() {
  try {
    return { data: await apiRequest<PriorityConfiguration>(adminEndpoints.salesPriorities, { cache: "no-store" }) };
  } catch (error) {
    return { error: failure(error, "Không tải được cấu hình ưu tiên bán.") };
  }
}

export async function savePriorityConfiguration(revision: number, selections: Pick<PrioritySelection, "productId" | "channels">[]) {
  try {
    return { data: await apiRequest<PriorityConfiguration>(adminEndpoints.salesPriorities, {
      method: "PATCH", body: JSON.stringify({ revision, selections })
    }) };
  } catch (error) {
    return { error: failure(error, "Không lưu được cấu hình ưu tiên bán.") };
  }
}
