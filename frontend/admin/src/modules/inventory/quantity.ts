import type { EnteredInventoryQuantity, InventoryPackaging, InventoryUnit } from "./types";

export const MAX_STOCK_QUANTITY = 2147483647;

export function inventoryBaseUnitLabel(item?: { packaging?: InventoryPackaging | null; productType?: string | null; productName?: string | null }) {
  if (item?.packaging?.baseUnit) return item.packaging.baseUnit;
  switch (item?.productType) {
    case "SPORTS_SHOES": return "đôi";
    case "SPORTS_UNIFORM": return "bộ";
    case "SPORTS_TOP":
    case "SPORTS_BOTTOM": return "cái";
  }
  // Older catalog entries may not have a product type yet.
  const name = item?.productName?.trim().toLocaleLowerCase("vi-VN") ?? "";
  if (/^(giày|dép|tất|vớ)(\s|$)/.test(name)) return "đôi";
  if (/^(áo|quần|vợt|túi|mũ|bình)(\s|$)/.test(name)) return "cái";
  if (/^(bộ)(\s|$)/.test(name)) return "bộ";
  if (/^(quả|bóng|cầu lông)(\s|$)/.test(name)) return "quả";
  if (/^hộp(\s|$)/.test(name)) return "hộp";
  return "sản phẩm";
}

export function inventoryUnitLabel(unit: InventoryUnit, baseUnit: string) {
  if (unit === "CASE") return "thùng";
  if (unit === "TUBE") return "ống";
  return baseUnit;
}

export function inventoryUnitFactor(unit: InventoryUnit, packaging?: InventoryPackaging | null) {
  if (unit === "CASE" && packaging) return packaging.unitsPerTube * packaging.tubesPerCase;
  if (unit === "TUBE" && packaging) return packaging.unitsPerTube;
  return 1;
}

export function formatStockQuantity(quantity: number, baseUnit?: string | null) {
  return baseUnit ? `${quantity} ${baseUnit}` : String(quantity);
}

export function formatDocumentQuantity(quantity: number, entered?: EnteredInventoryQuantity | null) {
  if (!entered || entered.unit === "BASE") return formatStockQuantity(quantity, entered?.baseUnit);
  return `${entered.quantity} ${inventoryUnitLabel(entered.unit, entered.baseUnit)} = ${formatStockQuantity(quantity, entered.baseUnit)}`;
}
