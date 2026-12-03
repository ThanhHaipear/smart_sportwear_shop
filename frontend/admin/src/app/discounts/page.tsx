import { AdminDiscounts } from "@/components/discounts/AdminDiscounts";
import { listAdminCategories } from "@/modules/catalog-admin/api";
import { listAdminProducts } from "@/modules/product-management/api";

export default async function DiscountsPage() {
  const [categories, products] = await Promise.all([listAdminCategories(), listAdminProducts()]);
  return (
    <main className="workspace">
      <section className="page-title"><div><h1>Giảm giá</h1></div></section>
      <AdminDiscounts categories={categories.map(({ id, name }) => ({ id, name }))}
        products={products.flatMap(({ id, name }) => id ? [{ id, name }] : [])} />
    </main>
  );
}
