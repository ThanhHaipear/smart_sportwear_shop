export type InventoryItemResponse = {
  variantId: string;
  productId: string;
  productName: string;
  thumbnail: string | null;
  sku: string;
  size: string | null;
  color: string | null;
  stockQuantity: number;
  reservedQuantity: number;
  availableQuantity: number;
};

export type PageMeta = {
  page: number;
  limit: number;
  total: number;
  totalPages: number;
};

export type InventoryPage<T> = {
  items: T[];
  meta: PageMeta;
};

export type DocumentKind = "IMPORT" | "STORE_SALE" | "RESEND";
export type InventoryDocumentHeader = {
  id: string;
  kind: DocumentKind;
  title: string | null;
  relatedOrderCode: string | null;
  documentCode: string;
  salesCode: string | null;
  occurredAt: string;
  note: string | null;
  createdBy: string;
  createdAt: string;
  postedBy: string | null;
  postedAt: string | null;
  revision: number;
};
export type InventoryDocumentLine = {
  id: string;
  variantId: string;
  sku: string;
  productName: string;
  size: string | null;
  color: string | null;
  quantity: number;
  occurredAt: string;
};
export type InventoryDocument = { header: InventoryDocumentHeader; lines: InventoryDocumentLine[] };
export type InventoryRegisterEntry = Pick<InventoryDocumentHeader, "id" | "documentCode" | "occurredAt" | "postedAt" | "salesCode" | "title"> & {
  kind: DocumentKind | "ONLINE_SALE";
  orderCode: string | null;
};
export type InventoryDraft = {
  id: string;
  kind: DocumentKind;
  title?: string;
  relatedOrderCode?: string;
  occurredAt: string;
  note: string;
  lines: { variantId: string; quantity: number; occurredAt?: string }[];
};

export type LedgerFilters = { from?: string; through?: string; variant?: string; kind?: string; keyword?: string };
export type LedgerEntry = {
  id: string;
  sku: string;
  type: string;
  quantity: number;
  beforeStock: number | null;
  afterStock: number | null;
  afterReserved: number | null;
  occurredAt: string | null;
  recordedAt: string;
  documentId: string | null;
  documentCode: string | null;
  orderId: string | null;
  orderCode: string | null;
  actorId: string | null;
  note: string | null;
};
export type InventoryBalance = {
  openedAt: string;
  from: string;
  until: string | null;
  opening: number;
  inbound: number;
  storeSales: number;
  onlineSales: number;
  resends: number;
  returned: number;
  adjustments: number;
  closing: number;
};
export type InventoryBatch = {
  id: string;
  sku: string;
  productName: string;
  receivedAt: string | null;
  initial: number;
  remaining: number;
  documentId: string | null;
  ageDays: number | null;
  available: number;
  soldLast30Days: number;
};

export type InventoryAdjustmentBatch = {
  id: string;
  receivedAt: string;
  remaining: number;
  documentCode: string | null;
};

export type InventoryTransactionResponse = {
  id: string;
  variantId: string;
  sku: string;
  orderId: string | null;
  type: string;
  quantity: number;
  beforeStockQuantity: number;
  afterStockQuantity: number;
  beforeReservedQuantity: number;
  afterReservedQuantity: number;
  note: string | null;
  createdById: string | null;
  createdByName: string | null;
  createdAt: string;
};
