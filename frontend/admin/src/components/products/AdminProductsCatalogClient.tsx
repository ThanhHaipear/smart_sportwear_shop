
"use client";

import { formatVariantSize, normalizeVariantSize } from "@/modules/ui/variant-size";
import { ArrowLeft } from "@phosphor-icons/react/ArrowLeft";
import { ArrowRight } from "@phosphor-icons/react/ArrowRight";
import { CheckCircle } from "@phosphor-icons/react/CheckCircle";
import Image from "next/image";
import Link from "@/components/ui/OperationsNavigation";
import { useRouter } from "next/navigation";
import { memo, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { ApiRequestError } from "@/modules/api/common";
import { NO_IMAGE } from "@/modules/ui/placeholder";
import { catalogImageSrc, normalizeImageUrl } from "@/modules/ui/image-url";
import { toSlug } from "@/modules/utils/slug";
import {
  addProductImage,
  createAdminProduct,
  createVariant,
  deleteProductImage,
  setPrimaryProductImage,
  fetchAdminProductDetail,
  updateAdminProduct,
  updateVariant,
  uploadProductImage
} from "@/modules/catalog-admin/browser-api";
import type {
  BrandResponse,
  CategoryResponse,
  ProductDetailResponse,
  ProductImageResponse,
  ProductVariantResponse
} from "@/modules/catalog-admin/types";
import { buildAdminProductStats, type AdminProduct } from "@/modules/product-management/products";

const PRODUCTS_PER_PAGE = 15;
const PRODUCT_THUMB_FALLBACK = NO_IMAGE;
const PRODUCT_IMAGE_IDEAL_WIDTH = 1200;
const PRODUCT_IMAGE_IDEAL_HEIGHT = 1800;
const PRODUCT_IMAGE_MIN_WIDTH = 800;
const PRODUCT_IMAGE_MIN_HEIGHT = 1200;
const PRODUCT_IMAGE_MAX_BYTES = 5 * 1024 * 1024;
const PRODUCT_IMAGE_MAX_BATCH = 10;
const PRODUCT_IMAGE_MIME_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);
const genderOptions = ["MEN", "WOMEN", "UNISEX"] as const;
const productTypeOptions = ["SPORTS_TOP", "SPORTS_BOTTOM", "SPORTS_SHOES", "SPORTS_UNIFORM", "SPORTS_ACCESSORY"] as const;
const sportOptions = [
  { value: "FOOTBALL", label: "Bóng đá" },
  { value: "RUNNING", label: "Chạy bộ" },
  { value: "BADMINTON", label: "Cầu lông" },
] as const;
const productTypeLabels = {
  SPORTS_TOP: "Áo thể thao",
  SPORTS_BOTTOM: "Quần thể thao",
  SPORTS_SHOES: "Giày thể thao",
  SPORTS_UNIFORM: "Bộ đồ thể thao",
  SPORTS_ACCESSORY: "Phụ kiện thể thao"
};
const productStatusLabels = { DRAFT: "Bản nháp", ACTIVE: "Đang bán", INACTIVE: "Đang ẩn" };
const listStatusLabels = { active: "Đang bán", draft: "Chưa bán", low: "Sắp hết hàng", out: "Hết hàng" };
const variantStatusOptions = ["ACTIVE", "OUT_OF_STOCK", "INACTIVE"] as const;
const quickSizeOptions = ["S", "M", "L", "XL", "XXL", "39", "40", "41", "42", "43"];

type ApiFieldErrorPayload = {
  field?: string;
  message?: string;
};

type ApiEnvelopePayload = {
  message?: string;
  data?: ApiFieldErrorPayload[] | null;
  errors?: ApiFieldErrorPayload[] | null;
};

type VariantDraft = ReturnType<typeof createEmptyVariantForm>;
type ProductEditorTab = "info" | "variants" | "images" | "review";

// One auto-generated row in the "create many variants" matrix (color × size).
type GenVariantRow = {
  key: string;
  color: string;
  size: string;
  sku: string;
  price: string;
};

// "All Black, Red , Red" -> ["All Black", "Red"] (trimmed, de-duped, blanks dropped).
function parseCsvList(input: string) {
  return Array.from(new Set(input.split(",").map((item) => item.trim()).filter(Boolean)));
}

// Turn a human label into an uppercase SKU token: "All Black" -> "ALLBLACK".
function skuToken(value: string) {
  return toSlug(value).replace(/-/g, "").toUpperCase();
}

function buildUniqueVariantSku(baseValue: string, color: string, size: string, existingSkus: string[]) {
  const base = skuToken(baseValue) || "SP";
  const root = [base, skuToken(color), skuToken(size)].filter(Boolean).join("-").slice(0, 100);
  const occupied = new Set(existingSkus.map((sku) => sku.trim().toUpperCase()));
  if (!occupied.has(root)) return root;

  // Preserve the readable base/color/size structure and add a deterministic
  // sequence only when that SKU is already occupied on the current product.
  for (let sequence = 2; sequence <= 999; sequence += 1) {
    const suffix = `-${String(sequence).padStart(2, "0")}`;
    const candidate = `${root.slice(0, 100 - suffix.length)}${suffix}`;
    if (!occupied.has(candidate)) return candidate;
  }
  return root;
}

const ADMIN_SIZE_ORDER = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "XXXL", "2XL", "3XL", "4XL"];
function adminSizeRank(label: string | null | undefined) {
  const idx = ADMIN_SIZE_ORDER.indexOf((label ?? "").trim().toUpperCase());
  if (idx !== -1) return idx;
  const num = Number(label);
  return Number.isFinite(num) ? 100 + num : 999;
}

// Group a product's variants by color so the editor shows one block per color
// (color once at the top) with its sizes listed inside, naturally ordered.
function groupVariantsByColor(variants: ProductVariantResponse[]): Array<[string, ProductVariantResponse[]]> {
  const groups = new Map<string, ProductVariantResponse[]>();
  for (const variant of variants) {
    const key = variant.color ?? "";
    const arr = groups.get(key) ?? [];
    arr.push(variant);
    groups.set(key, arr);
  }
  return Array.from(groups.entries()).map(
    ([color, list]) =>
      [color, [...list].sort((a, b) => adminSizeRank(a.size) - adminSizeRank(b.size))] as [string, ProductVariantResponse[]],
  );
}

const fieldLabelMap: Record<string, string> = {
  name: "Tên sản phẩm",
  slug: "Mã đường dẫn",
  categoryId: "Danh mục",
  brandId: "Thương hiệu",
  shortDescription: "Mô tả ngắn",
  description: "Mô tả chi tiết",
  gender: "Giới tính",
  sportType: "Môn thể thao",
  productType: "Loại sản phẩm",
  dataSource: "Nguồn dữ liệu",
  status: "Trạng thái",
  sku: "Mã hàng",
  size: "Kích cỡ",
  color: "Màu sắc",
  price: "Giá bán",
  stockQuantity: "Tồn kho"
};

function formatFieldErrors(items: ApiFieldErrorPayload[]) {
  const lines = items
    .map((item) => {
      const label = item.field ? fieldLabelMap[item.field] ?? item.field : null;
      const message = item.message?.trim();

      if (!message) {
        return null;
      }

      return label ? `${label}: ${message}` : message;
    })
    .filter((value): value is string => Boolean(value));

  return lines.length > 0 ? lines.join(" | ") : null;
}

function extractError(error: unknown, fallback: string) {
  if (error instanceof ApiRequestError) {
    const payload = error.payload as ApiEnvelopePayload | null;
    const fieldErrors = [
      ...(Array.isArray(payload?.errors) ? payload.errors : []),
      ...(Array.isArray(payload?.data) ? payload.data : [])
    ];
    const fieldMessage = formatFieldErrors(fieldErrors);

    if (fieldMessage) {
      return fieldMessage;
    }

    return payload?.message ?? fallback;
  }

  return fallback;
}

function formatPrice(value: string) {
  const amount = Number(value);
  if (!Number.isFinite(amount) || amount <= 0) {
    return "Liên hệ";
  }

  return `${Math.round(amount).toLocaleString("vi-VN")} ₫`;
}

function mapAdminStatus(status: ProductDetailResponse["status"], stock: number): AdminProduct["status"] {
  if (status !== "ACTIVE") {
    return "draft";
  }

  if (stock <= 0) {
    return "out";
  }

  if (stock <= 10) {
    return "low";
  }

  return "active";
}

function createEmptyProductForm() {
  return {
    name: "",
    slug: "",
    shortDescription: "",
    description: "",
    categoryId: "",
    brandId: "",
    gender: "",
    sportType: "",
    productType: "SPORTS_TOP",
    isFeatured: false
  };
}

function createEmptyVariantForm() {
  return {
    sku: "",
    size: "",
    color: "",
    price: "",
    status: "ACTIVE"
  };
}

function createEmptyImageForm() {
  return {
    imageUrl: "",
    altText: "",
    color: "",
    isPrimary: false,
    sortOrder: ""
  };
}

function createEmptyUploadForm() {
  return {
    files: [] as Array<{
      id: string;
      file: File;
      width: number;
      height: number;
      orderOffset: number;
      warning: string | null;
      status: "pending" | "uploading" | "failed";
      error: string | null;
    }>,
    altText: "",
    color: "",
    isPrimary: false,
    sortOrder: ""
  };
}

function toAdminProduct(detail: ProductDetailResponse, categories: CategoryResponse[], brands: BrandResponse[]): AdminProduct {
  const stock = detail.variants.reduce((sum, item) => sum + item.availableQuantity, 0);
  const prices = detail.variants.map((item) => item.price).filter((value): value is number => value != null);
  const minPrice = prices.length ? Math.min(...prices) : 0;
  const maxPrice = prices.length ? Math.max(...prices) : 0;
  const firstVariant = detail.variants[0];

  return {
    id: detail.id,
    sku: firstVariant?.sku ?? detail.slug,
    name: detail.name,
    category: categories.find((item) => item.id === detail.category?.id)?.name ?? detail.category?.name ?? "Chưa phân loại",
    brand: brands.find((item) => item.id === detail.brand?.id)?.name ?? detail.brand?.name ?? "Chưa có thương hiệu",
    price: minPrice === maxPrice ? formatPrice(String(minPrice)) : `${formatPrice(String(minPrice))} - ${formatPrice(String(maxPrice))}`,
    stock,
    sold: 0,
    status: mapAdminStatus(detail.status, stock),
    isFeatured: detail.isFeatured,
    image: detail.images[0]?.imageUrl ?? NO_IMAGE
  };
}

function buildVariantDrafts(variants: ProductVariantResponse[]) {
  return Object.fromEntries(
    variants.map((item) => [
      item.id,
      {
        sku: item.sku,
        size: item.size ?? "",
        color: item.color ?? "",
        price: item.price != null ? String(item.price) : "",
        status: item.status
      }
    ])
  );
}

function buildProductForm(detail: ProductDetailResponse) {
  return {
    name: detail.name,
    slug: detail.slug,
    shortDescription: detail.shortDescription ?? "",
    description: detail.description ?? "",
    categoryId: detail.category?.id ?? "",
    brandId: detail.brand?.id ?? "",
    gender: detail.gender ?? "",
    sportType: detail.sportType ?? "",
    productType: detail.productType ?? "SPORTS_TOP",
    isFeatured: detail.isFeatured
  };
}
const VariantEditorCard = memo(function VariantEditorCard({
  variant,
  draft,
  saving,
  onDraftChange,
  onSave
}: {
  variant: ProductVariantResponse;
  draft: VariantDraft;
  saving: boolean;
  onDraftChange: (patch: Partial<VariantDraft>) => void;
  onSave: () => void;
}) {
  return (
    <tr title={variant.sku}>
      <td>
        <input className="admin-input" value={formatVariantSize(draft.size)} onChange={(event) => onDraftChange({ size: normalizeVariantSize(event.target.value) })} />
      </td>
      <td>
        <input className="admin-input" type="number" min={0} value={draft.price} onChange={(event) => onDraftChange({ price: event.target.value })} />
      </td>
      <td>
        <select className="select" value={draft.status} onChange={(event) => onDraftChange({ status: event.target.value })}>
          {variantStatusOptions.map((item) => (
            <option value={item} key={item}>
              {item === "OUT_OF_STOCK" ? "Hết hàng" : productStatusLabels[item]}
            </option>
          ))}
        </select>
      </td>
      <td className="variant-stock">{variant.availableQuantity}</td>
      <td>
        <button className="admin-btn secondary" type="button" onClick={onSave} disabled={saving}>
          {saving ? "..." : "Lưu"}
        </button>
      </td>
    </tr>
  );
});

const ProductImageCard = memo(function ProductImageCard({
  image,
  productName,
  saving,
  settingPrimary,
  onDelete,
  onSetPrimary
}: {
  image: ProductImageResponse;
  productName: string;
  saving: boolean;
  settingPrimary: boolean;
  onDelete: () => void;
  onSetPrimary: () => void;
}) {
  return (
    <article className={`admin-image-card${image.isPrimary ? " is-primary" : ""}`}>
      <Image
        src={catalogImageSrc(image.imageUrl, NO_IMAGE)}
        alt={image.altText ?? productName}
        width={320}
        height={320}
        sizes="(max-width: 768px) 100vw, 320px"
        style={{ width: "100%", height: "auto" }}
        unoptimized
      />
      <div>
        <strong>{image.altText ?? "Không có alt text"}</strong>
        <div className="table-subtle">
          {image.color ? `Màu: ${image.color} · ` : ""}
          {image.isPrimary ? "Ảnh chính (nổi bật)" : "Ảnh phụ"} · Thứ tự {image.sortOrder}
        </div>
      </div>
      <div className="admin-image-actions">
        {image.isPrimary ? (
          <span className="status active">Ảnh nổi bật</span>
        ) : (
          <button
            className="admin-btn secondary"
            type="button"
            onClick={onSetPrimary}
            disabled={settingPrimary || saving}
          >
            {settingPrimary ? "Đang đặt..." : "Đặt làm ảnh nổi bật"}
          </button>
        )}
        <button className="admin-btn secondary" type="button" onClick={onDelete} disabled={saving || settingPrimary}>
          {saving ? "Đang xóa..." : "Xóa ảnh"}
        </button>
      </div>
    </article>
  );
});

export function AdminProductsCatalogClient({
  initialProducts,
  initialSearchTerm = "",
  categories,
  brands
}: {
  initialProducts: AdminProduct[];
  initialSearchTerm?: string;
  categories: CategoryResponse[];
  brands: BrandResponse[];
}) {
  const router = useRouter();
  const [products, setProducts] = useState(initialProducts);
  const [editorOpen, setEditorOpen] = useState(false);
  const [selectedProductId, setSelectedProductId] = useState("");
  const editorRef = useRef<HTMLElement>(null);
  const listScrollRef = useRef<number | null>(null);
  const [detail, setDetail] = useState<ProductDetailResponse | null>(null);
  const detailCacheRef = useRef<Record<string, ProductDetailResponse>>({});
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailRetry, setDetailRetry] = useState(0);
  const [productForm, setProductForm] = useState(createEmptyProductForm);
  const [slugDirty, setSlugDirty] = useState(false);
  const [variantForm, setVariantForm] = useState(createEmptyVariantForm());
  const [variantSkuDirty, setVariantSkuDirty] = useState(false);
  const [variantDrafts, setVariantDrafts] = useState<Record<string, VariantDraft>>({});
  // "Create many variants" matrix state.
  const [genColors, setGenColors] = useState("");
  const [genSizes, setGenSizes] = useState("");
  const [genBaseSku, setGenBaseSku] = useState("");
  const [bulkPrice, setBulkPrice] = useState("");
  const [genRows, setGenRows] = useState<GenVariantRow[]>([]);
  const [imageForm, setImageForm] = useState(createEmptyImageForm());
  const [uploadForm, setUploadForm] = useState(createEmptyUploadForm());
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState<string | null>(null);
  const [searchTerm, setSearchTerm] = useState(initialSearchTerm);
  const [statusFilter, setStatusFilter] = useState<"all" | AdminProduct["status"] | "featured">("all");
  const [activeTab, setActiveTab] = useState<ProductEditorTab>("info");
  const [page, setPage] = useState(1);
  const deferredSearchTerm = useDeferredValue(searchTerm);

  useEffect(() => {
    setSearchTerm(initialSearchTerm);
  }, [initialSearchTerm]);

  const selectedProduct = useMemo(() => products.find((item) => item.id === selectedProductId) ?? null, [products, selectedProductId]);
  const selectedProductImage = useMemo(() => {
    if (detail?.id === selectedProductId) {
      const primaryImage = detail.images.find((image) => image.isPrimary) ?? detail.images[0];
      if (primaryImage?.imageUrl) {
        return primaryImage.imageUrl;
      }
    }

    return selectedProduct?.image ?? PRODUCT_THUMB_FALLBACK;
  }, [detail, selectedProduct, selectedProductId]);
  const parsedGenSizes = Array.from(new Set(parseCsvList(genSizes).map(normalizeVariantSize)));
  const missingCategorySetup = categories.length === 0;
  const missingBrandSetup = brands.length === 0;
  const editorReady = !selectedProductId || detail?.id === selectedProductId;
  const productStatus = detail?.status ?? "DRAFT";
  const isDraft = productStatus !== "ACTIVE";
  const hasBasicInfo = Boolean(productForm.name.trim() && productForm.slug.trim() && productForm.categoryId && productForm.brandId);
  const activeVariants = detail?.variants.filter((variant) => variant.status === "ACTIVE") ?? [];
  const publishSteps: { tab: Exclude<ProductEditorTab, "review">; label: string; missing: boolean }[] = [
    { tab: "info", label: "Bổ sung thông tin cơ bản", missing: !hasBasicInfo },
    {
      tab: "variants",
      label: activeVariants.length ? "Sửa giá biến thể" : "Thêm biến thể và giá bán",
      missing: !activeVariants.length || activeVariants.some((variant) => !(Number(variant.price) > 0))
    },
    { tab: "images", label: "Thêm ảnh sản phẩm", missing: !detail?.images.length }
  ];
  const missingPublishSteps = publishSteps.filter((step) => step.missing);
  const variantsReady = !publishSteps[1].missing;
  const imagesReady = !publishSteps[2].missing;
  const workflowSteps: { tab: ProductEditorTab; label: string; done: boolean; hint: string }[] = [
    { tab: "info", label: "Thông tin", done: Boolean(selectedProductId) && hasBasicInfo, hint: selectedProductId ? "Tên, danh mục, thương hiệu" : "Lưu bản nháp trước" },
    { tab: "variants", label: "Biến thể và giá", done: variantsReady, hint: `${detail?.variants.length ?? 0} biến thể` },
    { tab: "images", label: "Hình ảnh", done: imagesReady, hint: `${detail?.images.length ?? 0} ảnh` },
  ];
  if (isDraft) {
    workflowSteps.push({ tab: "review", label: "Mở bán", done: false, hint: missingPublishSteps.length ? "Cần hoàn thiện" : "Sẵn sàng mở bán" });
  }
  const canSave = editorReady && hasBasicInfo && saving === null;
  const filteredProducts = useMemo(() => {
    const keyword = deferredSearchTerm.trim().toLowerCase();

    return products.filter((product) => {
      const matchesStatus =
        statusFilter === "all"
          ? true
          : statusFilter === "featured"
            ? Boolean(product.isFeatured)
            : product.status === statusFilter;
      if (!matchesStatus) {
        return false;
      }

      if (!keyword) {
        return true;
      }

      const haystack = [product.name, product.sku, product.category, product.brand].join(" ").toLowerCase();
      return haystack.includes(keyword);
    });
  }, [deferredSearchTerm, products, statusFilter]);

  const totalPages = Math.max(1, Math.ceil(filteredProducts.length / PRODUCTS_PER_PAGE));
  const currentPage = Math.min(page, totalPages);
  const pagedProducts = useMemo(
    () => filteredProducts.slice((currentPage - 1) * PRODUCTS_PER_PAGE, currentPage * PRODUCTS_PER_PAGE),
    [filteredProducts, currentPage]
  );

  // Reset to the first page whenever the filter/search result set changes.
  useEffect(() => {
    setPage(1);
  }, [deferredSearchTerm, statusFilter]);

  useEffect(() => {
    if (editorOpen) editorRef.current?.scrollIntoView({ block: "start" });
    else if (listScrollRef.current !== null) window.scrollTo({ top: listScrollRef.current });
  }, [editorOpen]);

  useEffect(() => {
    if (!message) return;
    const timer = setTimeout(() => setMessage(null), 4000);
    return () => clearTimeout(timer);
  }, [message]);

  useEffect(() => {
    if (!selectedProductId) {
      setDetail(null);
      return;
    }

    let active = true;

    async function loadDetail() {
      try {
        setDetailLoading(true);
        const cached = detailCacheRef.current[selectedProductId];
        if (cached) {
          setDetail(cached);
          setSlugDirty(true);
          setProductForm(buildProductForm(cached));
          setVariantDrafts(buildVariantDrafts(cached.variants));
          return;
        }

        const response = await fetchAdminProductDetail(selectedProductId);
        if (!active) {
          return;
        }

        detailCacheRef.current[response.id] = response;
        setDetail(response);
        setSlugDirty(true);
        setProductForm(buildProductForm(response));
        setVariantDrafts(buildVariantDrafts(response.variants));
      } catch (error) {
        if (active) {
          setMessage(extractError(error, "Không tải được chi tiết sản phẩm"));
        }
      } finally {
        if (active) {
          setDetailLoading(false);
        }
      }
    }

    void loadDetail();

    return () => {
      active = false;
    };
  }, [selectedProductId, detailRetry]);

  function upsertProductCard(nextDetail: ProductDetailResponse) {
    const nextProduct = toAdminProduct(nextDetail, categories, brands);
    setProducts((current) => {
      const existingIndex = current.findIndex((item) => item.id === nextProduct.id);
      if (existingIndex === -1) {
        return [nextProduct, ...current];
      }

      const clone = current.slice();
      clone[existingIndex] = { ...clone[existingIndex], ...nextProduct, sold: clone[existingIndex].sold };
      return clone;
    });
  }

  async function refreshDetail(productId: string) {
    const response = await fetchAdminProductDetail(productId);
    detailCacheRef.current[response.id] = response;
    setDetail(response);
    upsertProductCard(response);
    setVariantDrafts(buildVariantDrafts(response.variants));
    return response;
  }
  async function handleCreateOrUpdateProduct(publish = false) {
    if (!canSave || (publish && (!selectedProductId || missingPublishSteps.length))) return;
    try {
      setSaving("product");
      setMessage(null);

      const sportType = productForm.sportType || null;
      const sportChanged = sportType !== (detail?.sportType ?? null);
      const payload = {
        name: productForm.name.trim(),
        slug: productForm.slug.trim(),
        shortDescription: productForm.shortDescription || null,
        description: productForm.description || null,
        categoryId: productForm.categoryId,
        brandId: productForm.brandId,
        gender: productForm.gender || null,
        sportType,
        ...(sportChanged ? { attributes: { sportCodes: sportType ? [sportType] : [] } } : {}),
        productType: productForm.productType,
        isFeatured: productForm.isFeatured
      };

      if (selectedProductId) {
        const updated = await updateAdminProduct(selectedProductId, publish ? { ...payload, status: "ACTIVE" } : payload);
        detailCacheRef.current[updated.id] = updated;
        setDetail(updated);
        setProductForm(buildProductForm(updated));
        upsertProductCard(updated);
        if (publish) goToEditorTab("info");
        setMessage(publish ? `Đã đưa ${updated.name} lên bán.` : `Đã lưu ${updated.name}.`);
        router.refresh();
        return;
      }

      const created = await createAdminProduct({ ...payload, status: "DRAFT" });
      detailCacheRef.current[created.id] = created;
      setSelectedProductId(created.id);
      setDetail(created);
      setProductForm(buildProductForm(created));
      upsertProductCard(created);
      goToEditorTab("variants");
      setMessage(`Đã lưu bản nháp ${created.name}. Hãy thêm biến thể và giá bán.`);
      router.refresh();
    } catch (error) {
      setMessage(extractError(error, "Không lưu được sản phẩm"));
    } finally {
      setSaving(null);
    }
  }

  async function handleProductStatus(status: "DRAFT" | "INACTIVE") {
    if (!selectedProductId || saving) return;
    try {
      setSaving("product-status");
      const updated = await updateAdminProduct(selectedProductId, { status });
      detailCacheRef.current[updated.id] = updated;
      setDetail(updated);
      upsertProductCard(updated);
      setMessage(status === "INACTIVE" ? "Đã ẩn sản phẩm khỏi trang bán hàng." : "Đã chuyển sản phẩm về bản nháp.");
      router.refresh();
    } catch (error) {
      setMessage(extractError(error, "Không đổi được trạng thái sản phẩm"));
    } finally {
      setSaving(null);
    }
  }

  function handleGenerateMatrix() {
    const colors = parseCsvList(genColors);
    const sizes = parsedGenSizes;
    const colorList = colors.length ? colors : [""];
    const sizeList = sizes.length ? sizes : [""];

    if (colorList.length === 1 && colorList[0] === "" && sizeList.length === 1 && sizeList[0] === "") {
      setMessage("Hãy nhập ít nhất một kích cỡ hoặc một màu để tạo bảng biến thể.");
      return;
    }

    const base = (genBaseSku.trim() ? skuToken(genBaseSku) : skuToken(detail?.slug ?? productForm.slug ?? productForm.name ?? "SP")) || "SP";
    // Skip color/size pairs that already exist on this product.
    const existing = new Set((detail?.variants ?? []).map((v) => `${(v.color ?? "").toLowerCase()}|${(v.size ?? "").toLowerCase()}`));

    const rows: GenVariantRow[] = [];
    for (const color of colorList) {
      for (const size of sizeList) {
        if (existing.has(`${color.toLowerCase()}|${size.toLowerCase()}`)) continue;
        const skuParts = [base, color ? skuToken(color) : "", size ? skuToken(size) : ""].filter(Boolean);
        rows.push({
          key: `${color}__${size}`,
          color,
          size,
          sku: skuParts.join("-"),
          price: bulkPrice
        });
      }
    }

    if (rows.length === 0) {
      setGenRows([]);
      setMessage("Tất cả tổ hợp màu/kích cỡ này đã tồn tại — không có biến thể mới để tạo.");
      return;
    }

    setGenRows(rows);
    setMessage(`Đã tạo bảng ${rows.length} biến thể. Điền giá bán rồi bấm "Lưu tất cả".`);
  }

  function applyBulkToRows() {
    if (!bulkPrice) return;
    setGenRows((rows) => rows.map((row) => ({ ...row, price: bulkPrice })));
  }

  function updateGenRow(key: string, patch: Partial<GenVariantRow>) {
    setGenRows((rows) => rows.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  }

  function removeGenRow(key: string) {
    setGenRows((rows) => rows.filter((row) => row.key !== key));
  }

  async function handleSaveAllVariants() {
    if (!selectedProductId || genRows.length === 0) return;

    if (genRows.some((row) => !(Number(row.price) > 0))) {
      setMessage('Mỗi biến thể cần giá bán > 0. Dùng "Áp dụng cho tất cả" để điền nhanh.');
      return;
    }

    try {
      setSaving("variant-bulk");
      setMessage(null);
      let created = 0;
      const failed: string[] = [];
      const failedRows: GenVariantRow[] = [];

      for (const row of genRows) {
        try {
          await createVariant(selectedProductId, {
            sku: row.sku,
            size: row.size,
            color: row.color,
            price: Number(row.price),
            status: "ACTIVE"
          });
          created += 1;
        } catch (error) {
          failed.push(`${row.sku}: ${extractError(error, "lỗi")}`);
          failedRows.push(row);
        }
      }

      setGenRows(failedRows);
      if (!failedRows.length) {
        setGenColors("");
        setGenSizes("");
        setGenBaseSku("");
        setBulkPrice("");
      }
      setMessage(
        failed.length
          ? `Đã tạo ${created} biến thể. Đã giữ ${failed.length} dòng lỗi để sửa: ${failed.slice(0, 3).join(" | ")}`
          : `Đã tạo ${created} biến thể mới.`
      );
      if (created > 0) await refreshDetail(selectedProductId);
    } catch (error) {
      setMessage(extractError(error, "Các biến thể đã lưu, nhưng chưa tải lại được danh sách."));
    } finally {
      setSaving(null);
    }
  }

  async function handleCreateVariant() {
    if (!selectedProductId) {
      setMessage("Hãy tạo sản phẩm trước khi thêm biến thể.");
      return;
    }

    try {
      setSaving("variant-create");
      setMessage(null);
      const generatedSku = buildUniqueVariantSku(
        detail?.slug ?? productForm.slug ?? productForm.name,
        variantForm.color,
        variantForm.size,
        detail?.variants.map((variant) => variant.sku) ?? []
      );
      await createVariant(selectedProductId, {
        sku: variantForm.sku.trim() || generatedSku,
        size: variantForm.size,
        color: variantForm.color,
        price: Number(variantForm.price),
        status: variantForm.status
      });
      await refreshDetail(selectedProductId);
      setVariantForm(createEmptyVariantForm());
      setVariantSkuDirty(false);
      setMessage("Đã thêm biến thể mới.");
    } catch (error) {
      setMessage(extractError(error, "Không thêm được biến thể"));
    } finally {
      setSaving(null);
    }
  }

  async function handleUpdateVariant(variantId: string) {
    const draft = variantDrafts[variantId];
    if (!draft) {
      return;
    }

    try {
      setSaving(`variant-${variantId}`);
      setMessage(null);
      const updated = await updateVariant(variantId, {
        size: draft.size,
        color: draft.color,
        price: Number(draft.price),
        status: draft.status
      });

      setVariantDrafts((current) => ({
        ...current,
        [variantId]: {
          ...current[variantId],
          size: updated.size ?? "",
          color: updated.color ?? "",
          price: updated.price != null ? String(updated.price) : "",
          status: updated.status,
          sku: updated.sku
        }
      }));

      if (selectedProductId) {
        await refreshDetail(selectedProductId);
      }
      setMessage(`Đã cập nhật biến thể ${updated.sku}.`);
    } catch (error) {
      setMessage(extractError(error, "Không cập nhật được biến thể"));
    } finally {
      setSaving(null);
    }
  }

  async function handleAddImageByUrl() {
    if (!selectedProductId) {
      setMessage("Hãy tạo sản phẩm trước khi thêm ảnh.");
      return;
    }

    try {
      setSaving("image-url");
      setMessage(null);
      await addProductImage(selectedProductId, {
        imageUrl: normalizeImageUrl(imageForm.imageUrl, ""),
        // A pasted URL is not necessarily managed by our Cloudinary account.
        // Only the upload endpoint should persist a storage-provider publicId.
        publicId: null,
        altText: imageForm.altText || null,
        color: imageForm.color.trim() || null,
        sortOrder: Number(imageForm.sortOrder || 0),
        isPrimary: imageForm.isPrimary
      });
      await refreshDetail(selectedProductId);
      setImageForm(createEmptyImageForm());
      setMessage("Đã thêm ảnh bằng URL.");
    } catch (error) {
      setMessage(extractError(error, "Không thêm được ảnh"));
    } finally {
      setSaving(null);
    }
  }

  async function handleUploadImage() {
    if (!selectedProductId) {
      setMessage("Hãy tạo sản phẩm trước khi tải ảnh lên.");
      return;
    }

    if (!uploadForm.files.length) {
      setMessage("Bạn chưa chọn tệp ảnh.");
      return;
    }

    setSaving("image-upload");
    setMessage(null);
    const queue = [...uploadForm.files];
    const failedIds = new Set<string>();
    let uploadedCount = 0;

    // Each successful upload saves and queues its own Catalog change.
    for (let index = 0; index < queue.length; index += 1) {
      const item = queue[index];
      setUploadForm((current) => ({
        ...current,
        files: current.files.map((candidate) =>
          candidate.id === item.id ? { ...candidate, status: "uploading", error: null } : candidate
        )
      }));
      try {
        const formData = new FormData();
        formData.append("file", item.file);
        if (uploadForm.altText.trim()) formData.append("altText", uploadForm.altText.trim());
        if (uploadForm.color.trim()) formData.append("color", uploadForm.color.trim());
        formData.append("isPrimary", String(uploadForm.isPrimary && item.orderOffset === 0));
        formData.append("sortOrder", String(Number(uploadForm.sortOrder || 0) + item.orderOffset));
        await uploadProductImage(selectedProductId, formData);
        uploadedCount += 1;
        setUploadForm((current) => ({
          ...current,
          isPrimary: current.isPrimary && item.orderOffset === 0 ? false : current.isPrimary,
          files: current.files.filter((candidate) => candidate.id !== item.id)
        }));
      } catch (error) {
        failedIds.add(item.id);
        const errorMessage = extractError(error, "Không tải được ảnh lên");
        setUploadForm((current) => ({
          ...current,
          files: current.files.map((candidate) =>
            candidate.id === item.id ? { ...candidate, status: "failed", error: errorMessage } : candidate
          )
        }));
      }
    }

    try {
      if (uploadedCount > 0) await refreshDetail(selectedProductId);
      setMessage(
        failedIds.size
          ? `Đã tải lên ${uploadedCount}/${queue.length} ảnh. ${failedIds.size} ảnh lỗi được giữ lại để thử lại.`
           : `Đã lưu ${uploadedCount} ảnh. Kết quả tìm bằng ảnh sẽ cập nhật sau khi lập chỉ mục.`
      );
    } catch (error) {
      setMessage(`Đã tải lên ${uploadedCount} ảnh nhưng chưa tải lại được thư viện ảnh. ${extractError(error, "Hãy tải lại trang.")}`);
    } finally {
      setSaving(null);
    }
  }

  async function handleUploadFilesSelected(fileList: FileList | null) {
    if (!fileList?.length) {
      setUploadForm((current) => ({ ...current, files: [] }));
      return;
    }
    setSaving("image-inspect");
    const selected = Array.from(fileList).slice(0, PRODUCT_IMAGE_MAX_BATCH);
    const rejected: string[] = [];
    const inspected = await Promise.all(selected.map(async (file, index) => {
      if (!PRODUCT_IMAGE_MIME_TYPES.has(file.type)) {
        rejected.push(`${file.name}: sai định dạng`);
        return null;
      }
      if (file.size > PRODUCT_IMAGE_MAX_BYTES) {
        rejected.push(`${file.name}: vượt quá 5 MB`);
        return null;
      }
      try {
        const bitmap = await createImageBitmap(file);
        const { width, height } = bitmap;
        bitmap.close();
        const ratio = width / height;
        const idealRatio = PRODUCT_IMAGE_IDEAL_WIDTH / PRODUCT_IMAGE_IDEAL_HEIGHT;
        let warning: string | null = null;
        if (width < PRODUCT_IMAGE_MIN_WIDTH || height < PRODUCT_IMAGE_MIN_HEIGHT) {
          warning = `Ảnh hơi nhỏ; nên dùng ít nhất ${PRODUCT_IMAGE_MIN_WIDTH}×${PRODUCT_IMAGE_MIN_HEIGHT} px.`;
        } else if (Math.abs(ratio - idealRatio) > 0.05) {
          warning = "Ảnh không theo tỷ lệ 2:3 nên phần rìa có thể bị cắt.";
        }
        return { id: `${file.name}-${file.size}-${file.lastModified}-${index}`, file, width, height, orderOffset: index, warning, status: "pending" as const, error: null };
      } catch {
        rejected.push(`${file.name}: không đọc được ảnh`);
        return null;
      }
    }));
    const accepted = inspected
      .filter((item): item is NonNullable<typeof item> => item !== null)
      .map((item, orderOffset) => ({ ...item, orderOffset }));
    setUploadForm((current) => ({ ...current, files: accepted }));
    setSaving(null);
    const excess = fileList.length > PRODUCT_IMAGE_MAX_BATCH ? ` Chỉ nhận ${PRODUCT_IMAGE_MAX_BATCH} ảnh đầu tiên.` : "";
    setMessage(rejected.length ? `${rejected.join(" | ")}.${excess}` : excess.trim() || null);
  }

  async function handleDeleteImage(image: ProductImageResponse) {
    if (!selectedProductId) {
      return;
    }

    try {
      setSaving(`image-delete-${image.id}`);
      setMessage(null);
      await deleteProductImage(selectedProductId, image.id);
      await refreshDetail(selectedProductId);
      setMessage("Đã xóa ảnh khỏi sản phẩm.");
    } catch (error) {
      setMessage(extractError(error, "Không xóa được ảnh"));
    } finally {
      setSaving(null);
    }
  }

  async function handleSetPrimaryImage(image: ProductImageResponse) {
    if (!selectedProductId || image.isPrimary) {
      return;
    }

    try {
      setSaving(`image-primary-${image.id}`);
      setMessage(null);
      await setPrimaryProductImage(selectedProductId, image.id);
      await refreshDetail(selectedProductId);
      setMessage("Đã đặt ảnh nổi bật cho sản phẩm.");
    } catch (error) {
      setMessage(extractError(error, "Không đặt được ảnh nổi bật"));
    } finally {
      setSaving(null);
    }
  }

  function hasUnsavedInput() {
    const savedForm = detail ? buildProductForm(detail) : createEmptyProductForm();
    return JSON.stringify(productForm) !== JSON.stringify(savedForm)
      || JSON.stringify(variantForm) !== JSON.stringify(createEmptyVariantForm())
      || JSON.stringify(variantDrafts) !== JSON.stringify(buildVariantDrafts(detail?.variants ?? []))
      || Boolean(genColors || genSizes || genBaseSku || bulkPrice || genRows.length)
      || JSON.stringify(imageForm) !== JSON.stringify(createEmptyImageForm())
      || Boolean(uploadForm.files.length);
  }

  function resetEditor(productId: string) {
    setSelectedProductId(productId);
    setDetailLoading(Boolean(productId));
    setDetail(null);
    setSlugDirty(false);
    setProductForm(createEmptyProductForm());
    setVariantForm(createEmptyVariantForm());
    setVariantSkuDirty(false);
    setVariantDrafts({});
    setGenColors("");
    setGenSizes("");
    setGenBaseSku("");
    setBulkPrice("");
    setGenRows([]);
    setImageForm(createEmptyImageForm());
    setUploadForm(createEmptyUploadForm());
    setActiveTab("info");
    setMessage(null);
  }

  function selectProduct(productId: string) {
    if (saving) return;
    listScrollRef.current = window.scrollY;
    resetEditor(productId);
    setEditorOpen(true);
  }

  function closeEditor() {
    if (saving) return;
    if (hasUnsavedInput() && !window.confirm("Bạn có thông tin chưa lưu. Quay lại danh sách sản phẩm?")) return;
    resetEditor("");
    setEditorOpen(false);
  }

  function goToEditorTab(tab: ProductEditorTab) {
    setActiveTab(tab);
    editorRef.current?.scrollIntoView({ block: "start" });
  }

  if (!editorOpen) return (
    <>
      <section className="kpi-grid" aria-label="Thống kê sản phẩm">
        {buildAdminProductStats(initialProducts).map((item) => (
          <article className="card kpi-card product-stat" data-tone={item.tone} key={item.label}>
            <div className="kpi-label"><span>{item.label}</span></div>
            <div className="kpi-value">{item.value}</div>
          </article>
        ))}
      </section>
      <section className="card panel product-list-panel">
        <div className="panel-header">
          <div>
            <h2>Danh sách sản phẩm</h2>
          </div>
          <button className="admin-btn" type="button" onClick={() => selectProduct("")} disabled={saving !== null}>
            Tạo sản phẩm mới
          </button>
        </div>
        <div className="admin-form-grid" style={{ marginBottom: 16 }}>
          <input
            className="admin-input"
            placeholder="Tìm theo tên, mã hàng, danh mục hoặc thương hiệu"
            value={searchTerm}
            onChange={(event) => setSearchTerm(event.target.value)}
          />
          <select className="select" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as "all" | AdminProduct["status"] | "featured")}>
            <option value="all">Tất cả trạng thái</option>
            <option value="active">Đang bán ổn định</option>
            <option value="low">Sắp hết hàng</option>
            <option value="out">Hết hàng</option>
            <option value="draft">Bản nháp / ẩn</option>
            <option value="featured">Sản phẩm nổi bật</option>
          </select>
        </div>

        {products.length === 0 ? (
          <div className="empty-state">Hiện chưa có sản phẩm nào.</div>
        ) : filteredProducts.length === 0 ? (
          <div className="empty-state">Không có sản phẩm nào khớp bộ lọc hiện tại.</div>
        ) : (
          <>
            <div className="table-scroll">
            <table className="data-table product-list-table">
              <thead>
                <tr>
                  <th>Sản phẩm</th>
                  <th title="Mã riêng của từng phiên bản màu sắc và kích cỡ">Mã hàng (SKU)</th>
                  <th>Tồn</th>
                  <th>Trạng thái</th>
                  <th>Thao tác</th>
                </tr>
              </thead>
              <tbody>
                {pagedProducts.map((product) => (
                  <tr
                    key={product.id ?? product.sku}
                    className={selectedProductId && product.id === selectedProductId ? "row-selected" : ""}
                    onClick={() => product.id && selectProduct(product.id)}
                  >
                    <td>
                      <div className="product-cell">
                        <Image
                          src={catalogImageSrc(product.image, NO_IMAGE)}
                          alt={product.name}
                          width={52}
                          height={52}
                          unoptimized
                          onError={(event) => {
                            const img = event.currentTarget as HTMLImageElement;
                            if (img.src !== PRODUCT_THUMB_FALLBACK) {
                              img.src = PRODUCT_THUMB_FALLBACK;
                            }
                          }}
                        />
                        <div>
                          <strong>{product.name}</strong>
                          <div className="table-subtle">
                            {product.category} · {product.brand}
                            {product.isFeatured ? " · Nổi bật" : ""}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="product-list-sku">{product.sku}</td>
                    <td>{product.stock}</td>
                    <td>
                      <span className={`status ${product.status}`}>{listStatusLabels[product.status]}</span>
                    </td>
                    <td><button className="admin-btn secondary" type="button" disabled={!product.id || saving !== null}
                      aria-label={`Chỉnh sửa ${product.name}`} onClick={(event) => { event.stopPropagation(); if (product.id) selectProduct(product.id); }}>Chỉnh sửa</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>

            <div className="admin-pager">
              <span className="admin-pager-info">
                {(currentPage - 1) * PRODUCTS_PER_PAGE + 1}
                –{Math.min(currentPage * PRODUCTS_PER_PAGE, filteredProducts.length)} / {filteredProducts.length} sản phẩm
              </span>
              <div className="admin-pager-controls">
                <button
                  type="button"
                  className="admin-pager-btn"
                  onClick={() => setPage((current) => Math.max(1, current - 1))}
                  disabled={currentPage <= 1}
                >
                  Trước
                </button>
                <span className="admin-pager-page">
                  Trang {currentPage}/{totalPages}
                </span>
                <button
                  type="button"
                  className="admin-pager-btn"
                  onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
                  disabled={currentPage >= totalPages}
                >
                  Sau
                </button>
              </div>
            </div>
          </>
        )}
      </section>
    </>
  );

  return (
      <section ref={editorRef} className="card product-editor" aria-label="Chỉnh sửa sản phẩm">
        <div className="product-editor-toolbar">
          <button className="admin-btn secondary" type="button" onClick={closeEditor} disabled={saving !== null}><ArrowLeft size={18} />Danh sách sản phẩm</button>
          {editorReady && <div className="product-editor-buttons">
            {activeTab === "info" && <button className="admin-btn" type="button" disabled={!canSave} onClick={() => void handleCreateOrUpdateProduct()}>
              {saving === "product" ? "Đang lưu…" : !selectedProductId ? "Lưu bản nháp và tiếp tục" : productStatus === "DRAFT" ? "Lưu bản nháp" : "Lưu thay đổi"}
            </button>}
            {isDraft && selectedProductId && activeTab === "info" && <button className="admin-btn secondary" type="button" disabled={!hasBasicInfo || saving !== null} onClick={() => goToEditorTab("variants")}>Tiếp tục: Biến thể <ArrowRight size={18} /></button>}
            {isDraft && activeTab === "variants" && <button className="admin-btn" type="button" disabled={!variantsReady || saving !== null} onClick={() => goToEditorTab("images")}>Tiếp tục: Hình ảnh <ArrowRight size={18} /></button>}
            {isDraft && activeTab === "images" && <button className="admin-btn" type="button" disabled={!imagesReady || saving !== null} onClick={() => goToEditorTab("review")}>Kiểm tra và mở bán <ArrowRight size={18} /></button>}
            {isDraft && activeTab === "review" && <button className="admin-btn" type="button" disabled={!canSave || missingPublishSteps.length > 0} onClick={() => void handleCreateOrUpdateProduct(true)}>{saving === "product" ? "Đang mở bán…" : "Đưa lên bán"}</button>}
          </div>}
        </div>
        <div className="editor-head">
          {selectedProduct ? (
            <Image
              className="editor-thumb"
              src={selectedProductImage}
              alt={selectedProduct.name}
              width={56}
              height={56}
              unoptimized
              onError={(event) => {
                const img = event.currentTarget as HTMLImageElement;
                if (!img.src.includes("data:image/svg+xml")) {
                  img.src = PRODUCT_THUMB_FALLBACK;
                }
              }}
            />
          ) : (
            <span className="editor-thumb placeholder">＋</span>
          )}
          <div className="editor-identity">
            <h2>{selectedProduct ? selectedProduct.name : "Sản phẩm mới"}</h2>
            <div className="table-subtle">
              {selectedProduct
                ? [selectedProduct.category, selectedProduct.brand, selectedProduct.sku].filter(Boolean).join(" · ")
                : "Lưu bản nháp để thêm biến thể và hình ảnh."}
            </div>
          </div>
          {detail ? (
            <span className={`status ${productStatus === "ACTIVE" ? "active" : "draft"}`}>
              {productStatusLabels[productStatus as keyof typeof productStatusLabels] ?? productStatus}
            </span>
          ) : null}
        </div>

        {editorReady && <nav className="product-workflow" aria-label={isDraft ? "Các bước đưa sản phẩm lên bán" : "Chỉnh sửa sản phẩm"}>
          {workflowSteps.map((step, index) => (
            <button type="button" key={step.tab} className={`product-workflow-step${activeTab === step.tab ? " active" : ""}`} aria-current={activeTab === step.tab ? "step" : undefined} disabled={saving !== null || (!selectedProductId && step.tab !== "info")} onClick={() => goToEditorTab(step.tab)}>
              {isDraft && <span className={`workflow-step-number${step.done ? " complete" : ""}`}>{step.done ? <CheckCircle size={22} weight="fill" aria-label="Hoàn tất" /> : index + 1}</span>}
              <span><strong>{step.label}</strong><small>{step.hint}</small></span>
            </button>
          ))}
        </nav>}

        {message ? <p className="action-message" role="status">{message}</p> : null}
        {!editorReady ? (
          <div className="empty-state">
            {detailLoading ? "Đang tải sản phẩm…" : (
              <button className="admin-btn secondary" type="button" onClick={() => setDetailRetry((attempt) => attempt + 1)}>
                Tải lại thông tin sản phẩm
              </button>
            )}
          </div>
        ) : null}

        <fieldset className="product-editor-fields" disabled={!editorReady || saving !== null}>
          {editorReady && activeTab === "info" ? (
            <div className="editor-panel">
              {!selectedProductId && <p className="panel-copy">Nhập tên sản phẩm, chọn danh mục và thương hiệu để lưu bản nháp.</p>}
              {missingCategorySetup || missingBrandSetup ? (
                <div className="empty-state">
                  {[
                    missingCategorySetup ? "Danh mục đang trống" : null,
                    missingBrandSetup ? "Thương hiệu đang trống" : null
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                  . Hãy tạo dữ liệu nền ở trang quản trị tương ứng rồi quay lại đây.
                </div>
              ) : null}
              <div className="admin-form-grid">
                <label className="product-field admin-form-full">
                  Tên sản phẩm
                  <input className="admin-input" required value={productForm.name} onChange={(event) => {
                    const name = event.target.value;
                    setProductForm((current) => ({ ...current, name, ...(!slugDirty && { slug: toSlug(name) }) }));
                  }} />
                </label>
                <label className="product-field">
                  Danh mục
                  <select className="select" required value={productForm.categoryId} onChange={(event) => setProductForm((current) => ({ ...current, categoryId: event.target.value }))} disabled={missingCategorySetup}>
                    <option value="">Chọn danh mục</option>
                    {categories.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}
                  </select>
                </label>
                <label className="product-field">
                  Thương hiệu
                  <select className="select" required value={productForm.brandId} onChange={(event) => setProductForm((current) => ({ ...current, brandId: event.target.value }))} disabled={missingBrandSetup}>
                    <option value="">Chọn thương hiệu</option>
                    {brands.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}
                  </select>
                </label>
                <label className="product-field">
                  Loại sản phẩm
                  <select className="select" value={productForm.productType} onChange={(event) => setProductForm((current) => ({ ...current, productType: event.target.value }))}>
                    {!productTypeOptions.some((item) => item === productForm.productType) ? <option value={productForm.productType}>{productForm.productType}</option> : null}
                    {productTypeOptions.map((item) => <option value={item} key={item}>{productTypeLabels[item]}</option>)}
                  </select>
                </label>
                <label className="product-field admin-form-full">
                  Mô tả chi tiết
                  <textarea className="admin-textarea" value={productForm.description} onChange={(event) => setProductForm((current) => ({ ...current, description: event.target.value }))} />
                </label>
              </div>
              <details className="product-editor-details" key={selectedProductId}>
                <summary>Thông tin bổ sung</summary>
                <div className="admin-form-grid">
                  <label className="product-field">
                    Mã đường dẫn
                    <input className="admin-input" required value={productForm.slug} onChange={(event) => {
                      setSlugDirty(true);
                      setProductForm((current) => ({ ...current, slug: event.target.value }));
                    }} />
                  </label>
                  <label className="product-field">
                    Đối tượng
                    <select className="select" value={productForm.gender} onChange={(event) => setProductForm((current) => ({ ...current, gender: event.target.value }))}>
                      <option value="">Không phân loại</option>
                      {productForm.gender && !genderOptions.some((item) => item === productForm.gender) ? <option value={productForm.gender}>{productForm.gender}</option> : null}
                      {genderOptions.map((item) => <option value={item} key={item}>{item === "MEN" ? "Nam" : item === "WOMEN" ? "Nữ" : "Nam và nữ"}</option>)}
                    </select>
                  </label>
                  <label className="product-field">
                    Môn thể thao
                    <select className="select" value={productForm.sportType} onChange={(event) => setProductForm((current) => ({ ...current, sportType: event.target.value }))}>
                      <option value="">Không phân loại</option>
                      {productForm.sportType && !sportOptions.some(({ value }) => value === productForm.sportType) ? <option value={productForm.sportType}>{productForm.sportType}</option> : null}
                      {sportOptions.map(({ value, label }) => <option value={value} key={value}>{label}</option>)}
                    </select>
                  </label>
                  <label className="admin-check">
                    <input type="checkbox" checked={productForm.isFeatured} onChange={(event) => setProductForm((current) => ({ ...current, isFeatured: event.target.checked }))} />
                    Sản phẩm nổi bật
                  </label>
                  <label className="product-field admin-form-full">
                    Mô tả ngắn
                    <input className="admin-input" value={productForm.shortDescription} onChange={(event) => setProductForm((current) => ({ ...current, shortDescription: event.target.value }))} />
                  </label>
                </div>
                {detail ? (
                  <div className="page-actions">
                    {productStatus !== "INACTIVE" ? (
                      <button className="admin-btn secondary" type="button" onClick={() => void handleProductStatus("INACTIVE")}>Đặt trạng thái ẩn</button>
                    ) : null}
                    {productStatus !== "DRAFT" ? (
                      <button className="admin-btn secondary" type="button" onClick={() => void handleProductStatus("DRAFT")}>Chuyển về bản nháp</button>
                    ) : null}
                  </div>
                ) : null}
              </details>
            </div>
          ) : null}

          {editorReady && activeTab === "variants" ? (
            <div className="editor-panel">
              <p className="table-subtle">Mỗi mã hàng (SKU) là một phiên bản màu sắc, kích cỡ riêng. Mã hàng mới có số lượng tồn bằng 0. Để nhập hàng, vào <Link href="/inventory"><u>Tồn kho</u></Link> và chốt phiếu nhập.</p>
              <details className="product-editor-details">
                <summary>Tạo nhiều biến thể theo màu và kích cỡ</summary>
                <p className="table-subtle" style={{ marginBottom: 10 }}>
                  Nhập nhiều màu và kích cỡ (cách nhau bằng dấu phẩy) → hệ thống tạo mọi tổ hợp. Bỏ trống màu nếu sản phẩm chỉ khác kích cỡ.
                </p>
                <div className="admin-form-grid">
                  <input className="admin-input" placeholder="Màu (vd: All Black, Red, White)" value={genColors} onChange={(event) => setGenColors(event.target.value)} />
                  <input className="admin-input" placeholder="Kích cỡ (vd: S, M, L, XL)" value={genSizes} onChange={(event) => setGenSizes(event.target.value)} />
                  <input className="admin-input" placeholder="Mã hàng cơ sở (tự sinh nếu trống)" value={genBaseSku} onChange={(event) => setGenBaseSku(event.target.value)} />
                </div>
                <div className="variant-chip-toolbar">
                  <span className="table-subtle">Chọn nhanh kích cỡ</span>
                  {quickSizeOptions.map((size) => (
                    <button
                      type="button"
                      className={`variant-chip${parsedGenSizes.includes(size) ? " active" : ""}`}
                      key={size}
                      onClick={() => {
                        const next = new Set(parsedGenSizes);
                        if (next.has(size)) next.delete(size);
                        else next.add(size);
                        setGenSizes(Array.from(next, formatVariantSize).join(", "));
                      }}
                    >
                      {formatVariantSize(size)}
                    </button>
                  ))}
                </div>
                <div className="page-actions">
                  <button className="admin-btn secondary" type="button" onClick={handleGenerateMatrix}>
                    Tạo bảng
                  </button>
                </div>

                {genRows.length > 0 ? (
                  <>
                    <div className="admin-form-grid" style={{ marginTop: 12 }}>
                      <input className="admin-input" type="number" min={0} placeholder="Giá bán (áp dụng tất cả)" value={bulkPrice} onChange={(event) => setBulkPrice(event.target.value)} />
                      <button className="admin-btn secondary" type="button" onClick={applyBulkToRows} disabled={!bulkPrice}>
                        Áp dụng cho tất cả
                      </button>
                    </div>
                    <div style={{ overflowX: "auto", marginTop: 10 }}>
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Màu</th>
                            <th>Kích cỡ</th>
                            <th title="Mã riêng của từng phiên bản màu sắc và kích cỡ">Mã hàng (SKU)</th>
                            <th>Giá bán</th>
                            <th />
                          </tr>
                        </thead>
                        <tbody>
                          {genRows.map((row) => (
                            <tr key={row.key}>
                              <td>{row.color || "—"}</td>
                              <td>{formatVariantSize(row.size) || "—"}</td>
                              <td>
                                <input className="admin-input" value={row.sku} onChange={(event) => updateGenRow(row.key, { sku: event.target.value })} />
                              </td>
                              <td>
                                <input className="admin-input" type="number" min={0} value={row.price} onChange={(event) => updateGenRow(row.key, { price: event.target.value })} />
                              </td>
                              <td>
                                <button className="admin-btn secondary" type="button" onClick={() => removeGenRow(row.key)}>
                                  Xoá
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <div className="page-actions">
                      <button className="admin-btn" type="button" onClick={() => void handleSaveAllVariants()} disabled={saving === "variant-bulk"}>
                        {saving === "variant-bulk" ? "Đang tạo..." : `Lưu tất cả (${genRows.length})`}
                      </button>
                    </div>
                  </>
                ) : null}
              </details>
              <details className="product-editor-details" open={!detail?.variants.length}>
                <summary>Thêm một biến thể</summary>
                <div className="admin-form-grid">
                  <input className="admin-input" aria-label="Mã hàng" placeholder="Mã hàng (tự sinh)" value={variantForm.sku} onChange={(event) => {
                    setVariantSkuDirty(event.target.value.trim().length > 0);
                    setVariantForm((current) => ({ ...current, sku: event.target.value }));
                  }} />
                  <input className="admin-input" aria-label="Kích cỡ" placeholder="Kích cỡ (nếu có)" value={formatVariantSize(variantForm.size)} onChange={(event) => {
                    const size = normalizeVariantSize(event.target.value);
                    setVariantForm((current) => ({
                      ...current,
                      size,
                      sku: variantSkuDirty ? current.sku : buildUniqueVariantSku(detail?.slug ?? productForm.slug ?? productForm.name, current.color, size, detail?.variants.map((variant) => variant.sku) ?? [])
                    }));
                  }} />
                  <input className="admin-input" aria-label="Màu sắc" placeholder="Màu (nếu có)" value={variantForm.color} onChange={(event) => {
                    const color = event.target.value;
                    setVariantForm((current) => ({
                      ...current,
                      color,
                      sku: variantSkuDirty ? current.sku : buildUniqueVariantSku(detail?.slug ?? productForm.slug ?? productForm.name, color, current.size, detail?.variants.map((variant) => variant.sku) ?? [])
                    }));
                  }} />
                  <input className="admin-input" type="number" min={0} aria-label="Giá bán" placeholder="Giá bán" value={variantForm.price} onChange={(event) => setVariantForm((current) => ({ ...current, price: event.target.value }))} />
                  <select className="select" aria-label="Trạng thái biến thể" value={variantForm.status} onChange={(event) => setVariantForm((current) => ({ ...current, status: event.target.value }))}>
                    {variantStatusOptions.map((item) => <option value={item} key={item}>{item === "OUT_OF_STOCK" ? "Hết hàng" : productStatusLabels[item]}</option>)}
                  </select>
                </div>
                <div className="page-actions">
                  <button className="admin-btn" type="button" onClick={() => void handleCreateVariant()} disabled={saving === "variant-create"}>
                    {saving === "variant-create" ? "Đang thêm..." : "Thêm biến thể"}
                  </button>
                </div>
              </details>
              {detail?.variants.length ? (
                <div className="admin-stack">
                  {groupVariantsByColor(detail.variants).map(([color, variantsInColor]) => (
                    <div className="variant-color-group" key={color || "__no_color__"}>
                      <div className="variant-color-head">
                        <span className="editor-subcard-title">Màu: {color || "— (chưa đặt màu)"}</span>
                        <span className="tab-count">{variantsInColor.length} kích cỡ</span>
                      </div>
                      <div className="variant-size-table-wrap">
                        <table className="variant-size-table">
                          <thead>
                            <tr>
                              <th>Kích cỡ</th>
                              <th>Giá bán</th>
                              <th>Trạng thái</th>
                              <th>Tồn</th>
                              <th aria-hidden />
                            </tr>
                          </thead>
                          <tbody>
                            {variantsInColor.map((variant) => {
                              const draft = variantDrafts[variant.id];
                              if (!draft) return null;
                              return (
                                <VariantEditorCard
                                  key={variant.id}
                                  variant={variant}
                                  draft={draft}
                                  saving={saving === `variant-${variant.id}`}
                                  onDraftChange={(patch) => setVariantDrafts((current) => ({ ...current, [variant.id]: { ...current[variant.id], ...patch } }))}
                                  onSave={() => void handleUpdateVariant(variant.id)}
                                />
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}

          {editorReady && activeTab === "images" ? (
            <div className="editor-panel">
              <div className="admin-subcard">
                <div className="editor-subcard-title">Tải ảnh lên</div>
                <p className="table-subtle">
                   Tối đa {PRODUCT_IMAGE_MAX_BATCH} ảnh JPEG, PNG hoặc WebP, 5 MB mỗi ảnh. Nên dùng tỷ lệ 2:3.
                </p>
                <div className="admin-form-grid">
                  <input className="admin-input admin-form-full" type="file" multiple accept="image/jpeg,image/png,image/webp" disabled={saving === "image-upload"} onChange={(event) => {
                    void handleUploadFilesSelected(event.currentTarget.files);
                    event.currentTarget.value = "";
                  }} />
                  {uploadForm.files.length ? (
                    <div className="admin-form-full table-subtle">
                      <strong>Đã chọn {uploadForm.files.length} ảnh</strong>
                      {uploadForm.files.map((item, index) => (
                        <div key={item.id} style={{ marginTop: 6 }}>
                          {index + 1}. {item.file.name} · {item.width}×{item.height} px · {(item.file.size / 1024 / 1024).toFixed(2)} MB
                          {item.status === "uploading" ? " · Đang tải ảnh..." : item.status === "failed" ? " · Tải ảnh lỗi" : ""}
                          {item.warning ? <div style={{ color: "var(--admin-warning, #b45309)" }}>{item.warning}</div> : null}
                          {item.error ? <div style={{ color: "var(--admin-danger, #b91c1c)" }}>{item.error}</div> : null}
                        </div>
                      ))}
                    </div>
                  ) : null}
                  <details className="product-editor-details admin-form-full">
                    <summary>Tùy chọn ảnh</summary>
                    <div className="admin-form-grid">
                      <input className="admin-input" placeholder="Mô tả chung cho các ảnh" value={uploadForm.altText} onChange={(event) => setUploadForm((current) => ({ ...current, altText: event.target.value }))} />
                      <select className="admin-input" aria-label="Màu áp dụng cho ảnh tải lên" value={uploadForm.color} onChange={(event) => setUploadForm((current) => ({ ...current, color: event.target.value }))}>
                        <option value="">Dùng chung cho mọi màu</option>
                        {Array.from(new Set((detail?.variants ?? []).map((v) => v.color).filter((c): c is string => Boolean(c)))).map((c) => (
                          <option value={c} key={c}>{c}</option>
                        ))}
                      </select>
                      <input className="admin-input" type="number" min={0} aria-label="Thứ tự hiển thị bắt đầu" placeholder="Thứ tự hiển thị bắt đầu" value={uploadForm.sortOrder} onChange={(event) => setUploadForm((current) => ({ ...current, sortOrder: event.target.value }))} />
                      <label className="admin-check">
                        <input type="checkbox" checked={uploadForm.isPrimary} onChange={(event) => setUploadForm((current) => ({ ...current, isPrimary: event.target.checked }))} />
                        Đặt ảnh đầu tiên làm ảnh chính
                      </label>
                    </div>
                  </details>
                </div>
                <div className="page-actions">
                  <button className="admin-btn" type="button" onClick={() => void handleUploadImage()} disabled={saving === "image-upload" || uploadForm.files.length === 0}>
                    {saving === "image-upload" ? "Đang tải ảnh…" : uploadForm.files.length ? `Tải lên ${uploadForm.files.length} ảnh` : "Tải ảnh lên"}
                  </button>
                </div>
              </div>
              <details className="product-editor-details">
                <summary>Thêm ảnh bằng liên kết</summary>
                <div className="admin-form-grid">
                  <div className="admin-form-full">
                    <input className="admin-input" aria-label="Liên kết ảnh" placeholder="Dán liên kết ảnh" value={imageForm.imageUrl} onChange={(event) => setImageForm((current) => ({ ...current, imageUrl: event.target.value }))} />
                  </div>
                  <input className="admin-input" placeholder="Mô tả ảnh (alt text)" value={imageForm.altText} onChange={(event) => setImageForm((current) => ({ ...current, altText: event.target.value }))} />
                  <select className="admin-input" aria-label="Màu áp dụng cho ảnh" value={imageForm.color} onChange={(event) => setImageForm((current) => ({ ...current, color: event.target.value }))}>
                    <option value="">Dùng chung cho mọi màu</option>
                    {Array.from(new Set((detail?.variants ?? []).map((v) => v.color).filter((c): c is string => Boolean(c)))).map((c) => (
                      <option value={c} key={c}>{c}</option>
                    ))}
                  </select>
                  <input className="admin-input" type="number" min={0} aria-label="Thứ tự hiển thị" placeholder="Thứ tự hiển thị" value={imageForm.sortOrder} onChange={(event) => setImageForm((current) => ({ ...current, sortOrder: event.target.value }))} />
                  <label className="admin-check">
                    <input type="checkbox" checked={imageForm.isPrimary} onChange={(event) => setImageForm((current) => ({ ...current, isPrimary: event.target.checked }))} />
                    Đặt làm ảnh chính
                  </label>
                </div>
                <div className="page-actions">
                  <button className="admin-btn secondary" type="button" onClick={() => void handleAddImageByUrl()} disabled={saving === "image-url"}>
                    {saving === "image-url" ? "Đang thêm..." : "Thêm ảnh bằng URL"}
                  </button>
                </div>
              </details>
              {detail?.images.length ? (
                <div className="admin-gallery">
                  {detail.images.map((image) => (
                    <ProductImageCard
                      key={image.id}
                      image={image}
                      productName={detail.name}
                      saving={saving === `image-delete-${image.id}`}
                      settingPrimary={saving === `image-primary-${image.id}`}
                      onDelete={() => void handleDeleteImage(image)}
                      onSetPrimary={() => void handleSetPrimaryImage(image)}
                    />
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}

          {editorReady && activeTab === "review" && <div className="editor-panel product-review-panel">
            <h3>Kiểm tra trước khi mở bán</h3>
            <p className="panel-copy">{missingPublishSteps.length ? "Hoàn thiện các mục còn thiếu trước khi đưa sản phẩm lên cửa hàng." : "Sản phẩm đã đủ thông tin, biến thể có giá bán và hình ảnh. Bạn có thể đưa sản phẩm lên bán."}</p>
            <div className="product-review-summary">
              {publishSteps.map((step, index) => <div key={step.tab} className={`product-review-row${step.missing ? " incomplete" : ""}`}>
                <div><strong>{["Thông tin sản phẩm", "Biến thể và giá bán", "Hình ảnh"][index]}</strong><span>{step.missing ? step.label : "Đã hoàn tất"}</span></div>
                <button type="button" className="admin-btn secondary" onClick={() => goToEditorTab(step.tab)}>{step.missing ? "Hoàn thiện" : "Kiểm tra"}</button>
              </div>)}
            </div>
          </div>}
        </fieldset>
      </section>
  );
}
