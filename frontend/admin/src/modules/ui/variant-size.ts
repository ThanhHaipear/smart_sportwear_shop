export function formatVariantSize(size: string | null | undefined): string {
  return size?.trim().toUpperCase() === "ONE_SIZE" ? "Một kích cỡ" : size ?? "";
}

export function normalizeVariantSize(size: string): string {
  return size.trim().toLocaleLowerCase("vi") === "một kích cỡ" ? "ONE_SIZE" : size;
}
