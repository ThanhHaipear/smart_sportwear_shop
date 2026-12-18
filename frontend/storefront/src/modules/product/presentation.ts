import type { ProductDetail } from "@/modules/product/types";

const MATERIALS: Record<string, string> = {
  POLYESTER: "Polyester", POLYESTER_ELASTANE: "Polyester pha elastane",
  POLYESTER_MESH: "Vải lưới polyester", THERMAL_POLYESTER: "Polyester giữ nhiệt",
  LIGHTWEIGHT_SHELL: "Vải ngoài nhẹ", WATER_RESISTANT_SHELL: "Vải ngoài kháng nước",
  WOVEN_POLYESTER: "Polyester dệt thoi", TECHNICAL_KNIT: "Vải dệt kim kỹ thuật",
  STRETCH_WOVEN: "Vải dệt thoi co giãn", WATER_RESISTANT_WOVEN: "Vải dệt thoi kháng nước",
  ENGINEERED_MESH: "Lưới kỹ thuật", KNIT_MESH: "Lưới dệt kim", SYNTHETIC_UPPER: "Thân giày bằng vật liệu tổng hợp",
  BPA_FREE_PLASTIC: "Nhựa không chứa BPA", COTTON_ELASTANE: "Cotton pha elastane",
  POLYPROPYLENE_EVA: "Polypropylene và EVA", COTTON: "Cotton", NYLON: "Nylon",
};
const FITS: Record<string, string> = {
  ATHLETIC: "Phom thể thao", SLIM: "Phom ôm", REGULAR: "Phom thường", COMPRESSION: "Phom bó sát",
  TAPERED: "Phom thuôn dần", NEUTRAL: "Trung tính", STABLE: "Ưu tiên ổn định",
  TURF: "Sân cỏ nhân tạo", INDOOR: "Sân trong nhà", ONE_SIZE: "Một kích cỡ",
};
const SPORTS: Record<string, string> = {
  RUNNING: "Chạy bộ", FOOTBALL: "Bóng đá", BADMINTON: "Cầu lông", GYM: "Tập gym",
  YOGA: "Yoga", BASKETBALL: "Bóng rổ", TENNIS: "Quần vợt", SWIMMING: "Bơi lội",
};
const GENDERS: Record<string, string> = { MEN: "Nam", WOMEN: "Nữ", UNISEX: "Nam và nữ" };
const KIT_TYPES: Record<string, string> = { HOME: "Sân nhà", AWAY: "Sân khách", THIRD: "Áo đấu thứ ba" };

function publicValue(value: unknown, labels: Record<string, string> = {}) {
  if (typeof value !== "string" || !value.trim()) return "";
  const clean = value.trim();
  return labels[clean.toUpperCase()] ?? (/^[A-Z0-9]+(?:_[A-Z0-9]+)+$/.test(clean) ? "" : clean);
}

export function productDetailRows(product: ProductDetail): Array<[string, string]> {
  const attributes = product.attributes ?? {};
  const sports = Array.isArray(attributes.sportCodes) ? attributes.sportCodes : [product.sportType || attributes.sportType];
  const values: Array<[string, string]> = [
    ["Thương hiệu", product.brand?.name ?? ""],
    ["Loại sản phẩm", product.category?.name ?? ""],
    ["Đối tượng", publicValue(product.gender || attributes.gender, GENDERS)],
    ["Chất liệu", publicValue(attributes.material, MATERIALS)],
    ["Kiểu dáng / thiết kế", publicValue(attributes.fit, FITS)],
    ["Môn thể thao phù hợp", [...new Set(sports.map((sport) => publicValue(sport, SPORTS)).filter(Boolean))].join(", ")],
    ["Đội tuyển", publicValue(attributes.team)],
    ["Mẫu áo đấu", publicValue(attributes.kit_type, KIT_TYPES)],
    ["Mã mẫu của thương hiệu", publicValue(attributes.brand_product_code)],
  ];
  return values.filter(([, value]) => Boolean(value));
}

export function customerDescription(description?: string) {
  return description?.replace(/Sản phẩm pilot hư cấu, ảnh synthetic không chứa logo, dùng cho demo và đánh giá tìm kiếm hình ảnh\.?/gi,
    "Sản phẩm và hình ảnh minh họa dùng để trải nghiệm cửa hàng.");
}

export interface SizeGuideData {
  caption: string;
  headings: string[];
  rows: string[][];
  instructions: string;
}

// Reference measurements from knowledge/size-guide.md, not product-specific measurements.
const TOP_ROWS = [
  ["S", "155–163", "45–55", "80–86"], ["M", "163–168", "55–65", "86–92"],
  ["L", "168–173", "65–75", "92–98"], ["XL", "173–178", "75–85", "98–104"],
  ["XXL", "178–185", "85–95", "104–112"], ["3XL", "185+", "95–110", "112–120"],
];
const BOTTOM_ROWS = [
  ["S", "62–68", "86–92", "94–97"], ["M", "68–74", "92–98", "97–100"],
  ["L", "74–80", "98–104", "100–103"], ["XL", "80–88", "104–112", "103–106"],
  ["XXL", "88–96", "112–120", "106–109"],
];
const SHOE_ROWS = [
  ["35", "22,0"], ["36", "22,5"], ["37", "23,0"], ["38", "23,5"], ["39", "24,0–24,5"],
  ["40", "25,0"], ["41", "25,5"], ["42", "26,0–26,5"], ["43", "27,0"], ["44", "27,5–28,0"], ["45", "28,5"],
];
const MEASUREMENTS = [
  { name: "Chiều cao (cm)", min: "heightMin", max: "heightMax" },
  { name: "Cân nặng (kg)", min: "weightMin", max: "weightMax" },
  { name: "Vòng ngực", min: "chestMin", max: "chestMax" },
  { name: "Vòng eo", min: "waistMin", max: "waistMax" },
  { name: "Vòng mông", min: "hipMin", max: "hipMax" },
  { name: "Dài bàn chân", min: "footLengthMin", max: "footLengthMax" },
];

function range(row: Record<string, unknown>, min: string, max: string) {
  const lower = typeof row[min] === "number" && Number.isFinite(row[min]) ? String(row[min]) : "";
  const upper = typeof row[max] === "number" && Number.isFinite(row[max]) ? String(row[max]) : "";
  return lower && upper ? `${lower}–${upper}` : lower ? `Từ ${lower}` : upper ? `Đến ${upper}` : "";
}

export function productSizeGuide(product: ProductDetail): SizeGuideData {
  const sizes = new Set(product.variants.map((variant) => variant.size?.toUpperCase().replace(/^3XL$/, "XXXL")));
  const offered = (rows: string[][]) => rows.filter(([size]) => sizes.has(size.toUpperCase().replace(/^3XL$/, "XXXL")));
  const rawChart = product.attributes?.sizeChart;
  if (Array.isArray(rawChart)) {
    const chart = rawChart.filter((row): row is Record<string, unknown> => row !== null && typeof row === "object" && typeof row.size === "string" && sizes.has(row.size.toUpperCase().replace(/^3XL$/, "XXXL")));
    const columns = MEASUREMENTS.filter(({ min, max }) => chart.some((row) => range(row, min, max)));
    if (chart.length && columns.length) return {
      caption: "Bảng số đo của sản phẩm", headings: ["Size", ...columns.map((column) => column.name)],
      rows: chart.map((row) => [String(row.size), ...columns.map(({ min, max }) => {
        const value = range(row, min, max);
        if (!value) return "—";
        if (min.startsWith("height") || min.startsWith("weight")) return value;
        const unit = typeof row.unit === "string" && row.unit.trim() ? row.unit : "(chưa rõ đơn vị)";
        return `${value} ${unit}`;
      })]),
      instructions: "Đối chiếu số đo cơ thể với bảng của sản phẩm. Nếu ở giữa hai size, hãy cân nhắc size lớn hơn.",
    };
  }
  const caption = "Bảng size tham khảo chung. Mẫu này chưa có bảng số đo riêng, size thực tế có thể khác theo thương hiệu và kiểu dáng.";
  const category = (product.category?.slug || product.category?.name || "").normalize("NFD")
    .replace(/\p{M}/gu, "").toLowerCase().replace(/đ/g, "d").replace(/\s+/g, "-");
  const type = product.productType || product.attributes?.productType;
  if (category.includes("giay") || type === "SPORTS_SHOES" || type === "FOOTWEAR") return {
    caption, headings: ["Size EU", "Dài bàn chân (cm)"], rows: offered(SHOE_ROWS),
    instructions: "Đo từ gót chân tới đầu ngón dài nhất. Khi chạy bộ, nên chừa khoảng trống để bàn chân vận động thoải mái.",
  };
  if (category.includes("quan") || type === "SPORTS_BOTTOM") return {
    caption, headings: ["Size", "Vòng eo (cm)", "Vòng mông (cm)", "Dài quần (cm)"], rows: offered(BOTTOM_ROWS),
    instructions: "Đo vòng eo tự nhiên, vòng mông lớn nhất và chiều dài cần mặc. Ưu tiên số đo lớn hơn nếu hai số đo thuộc hai size khác nhau.",
  };
  if (category.includes("ao") || category.includes("dong-phuc") || ["SPORTS_TOP", "SPORTS_UNIFORM", "APPAREL"].includes(String(type))) return {
    caption, headings: ["Size", "Cao (cm)", "Nặng (kg)", "Vòng ngực (cm)"], rows: offered(TOP_ROWS),
    instructions: "Đo vòng ngực ở phần lớn nhất, giữ thước ngang. Ưu tiên số đo cơ thể và chọn size lớn hơn nếu ở giữa hai size. Với bộ đồng phục, hãy kiểm tra thêm vòng eo và vòng mông.",
  };
  return { caption: "Mẫu này chưa có bảng số đo cụ thể.", headings: [], rows: [], instructions: "Kiểm tra kích thước đang bán và liên hệ shop nếu bạn cần xác nhận độ vừa vặn." };
}
