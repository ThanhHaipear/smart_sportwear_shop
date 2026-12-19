import { notFound } from "next/navigation";
import { Breadcrumb } from "@/components/shared/Breadcrumb";
import { ProductCard } from "@/modules/product/components/ProductCard";
import { ProductDescriptionTabs } from "@/modules/product/components/ProductDescriptionTabs";
import { ProductDetailInteractive } from "@/modules/product/components/ProductDetailInteractive";
import { ProductReviews } from "@/modules/product/components/ProductReviews";
import { ReviewSummaryProvider } from "@/modules/product/components/ReviewSummaryProvider";
import { mapProductDetail, mapProductListItem } from "@/modules/product/mappers";
import { fetchFrequentlyBoughtTogether, fetchProductDetail } from "@/modules/product/queries";
import type { ProductDetail } from "@/modules/product/types";
import { ProductViewTracker } from "@/modules/recommendation/ProductViewTracker";
import { RecommendationSection } from "@/modules/recommendation/RecommendationSection";
import { customerDescription, productDetailRows, productSizeGuide } from "@/modules/product/presentation";

export async function ProductDetailScreen({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  const rawProduct: ProductDetail | null = await fetchProductDetail(slug);
  if (!rawProduct) notFound();

  const product = mapProductDetail(rawProduct);
  const recommendation = await fetchFrequentlyBoughtTogether(rawProduct.id);
  const boughtTogether = recommendation.items
    .slice(0, 4)
    .map((item) => ({ product: mapProductListItem(item.product), algorithm: item.algorithm }));

  return (
    <main className="site-main page-below-header flex-1 border-b border-ivy-hairline">
      <ProductViewTracker productId={product.id} />
      <Breadcrumb items={[{ label: "Trang chủ", href: "/" }, { label: product.name }]} />
      <div className="mx-auto max-w-[1368px] px-4 pb-16 md:px-0">
        <ReviewSummaryProvider key={product.id} initialSummary={product.reviewSummary}>
          <ProductDetailInteractive
            productId={product.id}
            name={product.name}
            ratingPercentage={(product.reviewSummary?.averageRating ?? 0) * 20}
            reviewCount={product.reviewSummary?.reviewCount ?? 0}
            price={product.price}
            colors={product.colors}
            sizes={product.sizes}
            variants={rawProduct.variants}
            images={product.images}
            sizeGuide={productSizeGuide(rawProduct)}
          />
          <div className="mt-12">
            <ProductDescriptionTabs description={customerDescription(product.description)} details={productDetailRows(rawProduct)} />
          </div>
          <ProductReviews productId={product.id} summary={product.reviewSummary} />
        </ReviewSummaryProvider>
        <RecommendationSection
          title="Thường mua cùng nhau"
          sourceProductIds={[product.id]}
          responseSourceKey={recommendation.sourceKey}
          requestId={recommendation.requestId}
          items={boughtTogether}
        />
        {product.relatedProducts.length > 0 && (
          <section className="mt-16">
            <h2 className="mb-8 text-center text-[20px] font-semibold uppercase tracking-[3px] text-ivy-dark md:text-[42px]">
              Sản phẩm tương tự
            </h2>
            <div className="grid grid-cols-2 gap-7 sm:grid-cols-3 lg:grid-cols-4">
              {product.relatedProducts.slice(0, 4).map((relatedProduct) => (
                <ProductCard key={relatedProduct.id} product={relatedProduct} />
              ))}
            </div>
          </section>
        )}
      </div>
    </main>
  );
}
