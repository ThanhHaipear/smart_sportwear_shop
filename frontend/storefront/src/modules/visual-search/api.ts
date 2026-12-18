import { apiFetch } from "@/lib/api";
import { endpoints } from "@/lib/endpoints";
import type { VisualSearchResult } from "@/modules/product/types";

export type VisualSearchStatus = {
  enabled: boolean;
  available: boolean;
  autoRegion?: boolean;
};

export type VisualSearchRegion = [left: number, top: number, right: number, bottom: number];

export const REGION_LABELS = {
  tops: "Áo",
  bottoms: "Quần",
  uniforms: "Cả bộ",
  "accessory-socks": "Vớ",
  "accessory-guards": "Miếng bảo vệ ống đồng",
  shoes: "Giày",
};

export type VisualSearchRegionOption = {
  kind: keyof typeof REGION_LABELS;
  box: VisualSearchRegion;
  products: VisualSearchResult[];
};

function readRegion(value: unknown): VisualSearchRegion | undefined {
  if (!Array.isArray(value) || value.length !== 4 ||
      !value.every((coordinate) => Number.isFinite(coordinate) && coordinate >= 0 && coordinate <= 1) ||
      value[0] >= value[2] || value[1] >= value[3]) return undefined;
  return [value[0], value[1], value[2], value[3]];
}

function readRegionOptions(value: unknown): VisualSearchRegionOption[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((option) => {
    if (!option || typeof option !== "object" || !Object.hasOwn(REGION_LABELS, option.kind) ||
        !Array.isArray(option.products) || option.products.length === 0) return [];
    const box = readRegion(option.box);
    return box ? [{ kind: option.kind, box, products: option.products }] : [];
  });
}

export async function getVisualSearchStatus(signal?: AbortSignal): Promise<VisualSearchStatus> {
  const { data } = await apiFetch<VisualSearchStatus>(endpoints.visualSearchStatus, {
    cache: "no-store",
    signal,
  });
  return data;
}

export async function searchProductsByImage(
  image: Blob,
  limit = 4,
  signal?: AbortSignal,
  autoRegion = false,
) {
  const body = new FormData();
  body.append("image", image, "visual-search.jpg");
  const { data, meta } = await apiFetch<VisualSearchResult[]>(endpoints.visualSearch, {
    method: "POST",
    query: { limit, autoRegion: autoRegion || undefined },
    body,
    signal,
  });
  return {
    products: data,
    region: autoRegion ? readRegion(meta?.queryRegion) : undefined,
    regionOptions: autoRegion ? readRegionOptions(meta?.queryRegions) : [],
  };
}
