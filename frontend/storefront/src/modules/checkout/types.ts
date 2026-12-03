export interface CheckoutItemPreview {
  variantId: string;
  productId: string;
  productName: string;
  sku: string;
  quantity: number;
  unitPrice: number;
  baseUnitPrice: number;
  discountAmount: number;
  promotionName?: string | null;
  lineTotal: number;
  valid: boolean;
  errorMessage?: string | null;
}

export interface CheckoutPreviewResponse {
  items: CheckoutItemPreview[];
  subtotal: number;
  discountAmount: number;
  shippingFee: number;
  totalAmount: number;
  canCheckout: boolean;
  quoteVersion: string;
}
