export type OrderItemResponse = {
  id: string;
  productId: string;
  variantId: string;
  productName: string;
  sku: string;
  size: string | null;
  color: string | null;
  thumbnail: string | null;
  unitPrice: number;
  quantity: number;
  lineTotal: number;
};

export type ShippingAddressResponse = {
  receiverName: string | null;
  phone: string | null;
  province: string | null;
  district: string | null;
  ward: string | null;
  addressLine: string | null;
};

export type AdminOrderResponse = {
  id: string;
  orderCode: string;
  customerId: string;
  customerName: string;
  customerEmail?: string | null;
  customerPhone: string | null;
  orderStatus: string;
  warehouseHandedOverAt?: string | null;
  warehouseHandoverPending?: boolean;
  paymentStatus: string;
  paymentMethod: string;
  subtotalAmount: number;
  shippingFee: number;
  discountAmount: number;
  totalAmount: number;
  note: string | null;
  internalNote: string | null;
  cancellationRequestedBy: "CUSTOMER" | "STAFF" | "SYSTEM" | null;
  cancellationReason: string | null;
  cancellationRequestedAt: string | null;
  items: OrderItemResponse[];
  refunds?: OrderRefundResponse[];
  shippingAddress: ShippingAddressResponse | null;
  createdAt: string;
};

export type OrderRefundResponse = {
  id: string;
  refundCode: string;
  amount: number;
  provider: string;
  status: string;
  reason: string | null;
  gatewayRequestId: string | null;
  gatewayTransactionNo: string | null;
  manualReference: string | null;
  manualNote: string | null;
  refundBankCode: string | null;
  refundBankName: string | null;
  refundAccountNumber: string | null;
  refundAccountName: string | null;
  refundedAt: string | null;
  createdAt: string;
};

export type PageMeta = { page: number; limit: number; total: number; totalPages: number; statusCounts?: Record<string, number>; printableCount?: number };
export type AdminOrderPage = { items: AdminOrderResponse[]; meta: PageMeta };
