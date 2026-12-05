import type { EnteredInventoryQuantity, InventoryPackaging, InventoryUnit } from "./types";

export const MAX_STOCK_QUANTITY = 2147483647;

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
