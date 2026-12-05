import { browserApiRequest, browserApiRequestEnvelope } from "@/modules/api/browser-client";
import { adminEndpoints } from "@/modules/api/endpoints";
import type { InventoryAdjustmentBatch, InventoryBalance, InventoryBatch, InventoryDocument, InventoryDraft, InventoryItemResponse, InventoryPage, InventoryRegisterEntry, InventoryTransactionResponse, LedgerEntry, LedgerFilters, PageMeta } from "@/modules/inventory/types";
import type { InventoryPackaging, InventoryUnitSettings } from "@/modules/inventory/types";

function toPage<T>(data: T[], meta: Record<string, unknown> | undefined): InventoryPage<T> {
  return { items: data, meta: { page: 1, limit: 0, total: 0, totalPages: 0, ...(meta as Partial<PageMeta> | undefined) } };
}

export async function importStock(input: { variantId: string; quantity: number; note?: string }) {
  return browserApiRequest<InventoryItemResponse>(adminEndpoints.inventoryImport, {
    method: "POST",
    body: JSON.stringify({ ...input, requestId: crypto.randomUUID() })
  });
}

export async function exportStock(input: { variantId: string; quantity: number; note?: string }) {
  return browserApiRequest<InventoryItemResponse>(adminEndpoints.inventoryExport, {
    method: "POST",
    body: JSON.stringify({ ...input, requestId: crypto.randomUUID() })
  });
}

export async function adjustStock(input: { variantId: string; type: string; quantity: number; note?: string; requestId?: string; batchId?: string }) {
  return browserApiRequest<InventoryItemResponse>(adminEndpoints.inventoryAdjust, {
    method: "POST",
    body: JSON.stringify({ ...input, requestId: input.requestId ?? crypto.randomUUID() })
  });
}

export function listInventoryAdjustmentBatches(variant: string) {
  return browserApiRequest<InventoryAdjustmentBatch[]>(adminEndpoints.inventoryAdjustmentBatches, { query: { variant }, cache: "no-store" });
}

export async function listInventoryPage(page = 1, limit = 25, keyword?: string) {
  const response = await browserApiRequestEnvelope<InventoryItemResponse[]>(adminEndpoints.inventory, {
    query: { page, limit, keyword }, cache: "no-store"
  });
  return toPage(response.data, response.meta);
}

export async function listInventoryTransactionPage(page = 1, limit = 20) {
  const response = await browserApiRequestEnvelope<InventoryTransactionResponse[]>(adminEndpoints.inventoryTransactions, {
    query: { page, limit }, cache: "no-store"
  });
  return toPage(response.data, response.meta);
}

export async function listInventoryDocuments(page: number) {
  const response = await browserApiRequestEnvelope<InventoryRegisterEntry[]>(adminEndpoints.inventoryDocumentRegister, { query: { page }, cache: "no-store" });
  return toPage(response.data, response.meta);
}

export function getInventoryDocument(id: string) {
  return browserApiRequest<InventoryDocument>(adminEndpoints.inventoryDocument(id), { cache: "no-store" });
}

export function getInventoryUnits(variantId: string) {
  return browserApiRequest<InventoryUnitSettings>(adminEndpoints.inventoryQuantityUnits(variantId), { cache: "no-store" });
}

export function saveInventoryUnits(variantId: string, input: InventoryPackaging & {
  expected: InventoryPackaging | null; confirmBaseQuantity: boolean;
}) {
  return browserApiRequest<InventoryUnitSettings>(adminEndpoints.inventoryQuantityUnits(variantId), {
    method: "PATCH", body: JSON.stringify(input)
  });
}

export function saveInventoryDraft(draft: InventoryDraft, revision?: number) {
  const existing = revision !== undefined;
  return browserApiRequest<InventoryDocument>(existing ? adminEndpoints.inventoryDocument(draft.id) : adminEndpoints.inventoryDocuments, {
    method: existing ? "PATCH" : "POST",
    body: JSON.stringify(existing ? { draft, revision } : draft)
  });
}

export function postInventoryDocument(id: string, revision: number) {
  return browserApiRequest<InventoryDocument>(adminEndpoints.inventoryDocumentPost(id), {
    method: "POST", body: JSON.stringify({ revision })
  });
}

export async function listInventoryLedger(page: number, query: LedgerFilters) {
  const response = await browserApiRequestEnvelope<LedgerEntry[]>(adminEndpoints.inventoryLedger, { query: { page, ...query }, cache: "no-store" });
  return toPage(response.data, response.meta);
}

export function getInventoryBalance(query: Pick<LedgerFilters, "from" | "through" | "variant">) {
  return browserApiRequest<InventoryBalance>(adminEndpoints.inventoryBalance, { query, cache: "no-store" });
}

export async function listInventoryBatches(page: number, keyword?: string) {
  const response = await browserApiRequestEnvelope<InventoryBatch[]>(adminEndpoints.inventoryBatches, { query: { page, keyword }, cache: "no-store" });
  return toPage(response.data, response.meta);
}
