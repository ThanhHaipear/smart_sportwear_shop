import Link from "next/link";
import { SearchX } from "lucide-react";
import { fetchSearchResults } from "@/modules/category/queries";
import { fetchBestSellingProducts } from "@/modules/product/queries";
import { mapProductListItem } from "@/modules/product/mappers";
import { ProductCard } from "@/modules/product/components/ProductCard";

const EXPLORE_LINKS = [
  { label: "Áo thể thao", href: "/danh-muc/ao-the-thao" },
  { label: "Chạy bộ", href: "/tim-kiem?sportType=RUNNING" },
  { label: "Bóng đá", href: "/tim-kiem?sportType=FOOTBALL" },
  { label: "Giày thể thao", href: "/danh-muc/giay-the-thao" },
];

const SEARCH_TERMS = ["áo chạy bộ", "giày chạy bộ", "quần chạy bộ", "áo thể thao", "quần thể thao", "giày thể thao",
  "áo bóng đá", "giày bóng đá", "bóng đá", "chạy bộ", "cầu lông", "đồng phục", "phụ kiện", "áo", "quần", "giày"];

function fold(value: string) {
  return value.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/đ/g, "d").trim().replace(/\s+/g, " ");
}

function isSingleEdit(left: string, right: string) {
  if (left === right || Math.abs(left.length - right.length) > 1) return false;
  if (left.length > right.length) [left, right] = [right, left];
  let first = 0;
  while (first < left.length && left[first] === right[first]) first++;
  if (left.length !== right.length) return left.slice(first) === right.slice(first + 1);
  return left.slice(first + 1) === right.slice(first + 1)
    || (left[first] === right[first + 1] && left[first + 1] === right[first] && left.slice(first + 2) === right.slice(first + 2));
}

function searchHref(query: string) {
  return query ? `/tim-kiem?q=${encodeURIComponent(query)}` : "/tim-kiem";
}

function broadenedKeywords(query: string) {
  const words = query.trim().split(/\s+/).filter(Boolean);
  const folded = fold(query);
  const corrections = folded.length >= 3 ? SEARCH_TERMS.filter((term) => isSingleEdit(folded, fold(term))) : [];
  const phrases = words.length > 1 ? [words.slice(0, -1).join(" "), words.slice(1).join(" "), words[0]] : [];
  return [...new Set([...corrections, ...phrases])].filter((word) => word.length >= 2 && word !== query).slice(0, 3);
}

export async function SearchEmptyState({ query, hasFilters, isSaleListing }: {
  query: string;
  hasFilters: boolean;
  isSaleListing: boolean;
}) {
  const candidates = [...new Set([...(hasFilters && query ? [query] : []), ...broadenedKeywords(query)])];
  const matches = (await Promise.all(candidates.map(async (keyword) => ({
    keyword, result: await fetchSearchResults(keyword, 1, 4),
  })))).filter(({ result }) => !result.error && result.products.length > 0);
  const closest = matches[0];
  const products = closest ? closest.result.products : await fetchBestSellingProducts(4);

  return (
    <div className="space-y-8">
      <section className="rounded-xl border border-ivy-hairline bg-[#fafafa] px-5 py-8 text-center md:px-9">
        <SearchX className="mx-auto mb-3 size-9 text-ivy-text-muted" strokeWidth={1.5} />
        <h2 className="text-xl font-semibold text-ivy-dark">{isSaleListing ? "Hiện chưa có sản phẩm ưu đãi phù hợp" : "Chưa tìm thấy sản phẩm phù hợp"}</h2>
        <p className="mt-2 text-sm leading-6 text-ivy-text">{query ? "Thử từ khóa ngắn hơn hoặc xem các nhóm sản phẩm bên dưới." : "Thử thay đổi bộ lọc hoặc khám phá các sản phẩm khác."}</p>
        {hasFilters ? <Link href={searchHref(query)} className="mt-4 inline-flex rounded-full bg-ivy-dark px-5 py-2.5 text-sm font-semibold text-white">Bỏ bộ lọc</Link> : null}
        {matches.length > 0 ? <div className="mt-5"><p className="mb-2 text-sm font-semibold text-ivy-dark">Từ khóa có kết quả</p><div className="flex flex-wrap justify-center gap-2">{matches.map(({ keyword, result }) => <Link key={keyword} href={searchHref(keyword)} className="rounded-full border border-ivy-hairline bg-white px-4 py-2 text-sm text-ivy-dark hover:border-ivy-dark">{keyword} ({result.meta.total})</Link>)}</div></div> : null}
        <div className="mt-5"><p className="mb-2 text-sm font-semibold text-ivy-dark">Khám phá danh mục</p><div className="flex flex-wrap justify-center gap-2">{EXPLORE_LINKS.map((link) => <Link key={link.href} href={link.href} className="rounded-full border border-ivy-hairline bg-white px-4 py-2 text-sm text-ivy-dark hover:border-ivy-dark">{link.label}</Link>)}</div></div>
      </section>
      {products.length > 0 ? <section>
        <h2 className="mb-5 text-xl font-semibold text-ivy-dark">{closest ? `Sản phẩm phù hợp với “${closest.keyword}”` : "Sản phẩm bán chạy bạn có thể thích"}</h2>
        <div className="grid grid-cols-2 gap-x-4 gap-y-8 sm:grid-cols-3 lg:grid-cols-4">
          {products.map((product) => <ProductCard key={product.id} product={mapProductListItem(product)} />)}
        </div>
      </section> : null}
    </div>
  );
}
