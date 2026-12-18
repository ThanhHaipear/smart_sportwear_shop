import { AdminCategoriesClient } from "@/components/catalog/AdminCategoriesClient";
import { listAdminCategories } from "@/modules/catalog-admin/api";

export default async function CategoriesPage() {
  const categories = await listAdminCategories();

  return (
    <main className="workspace">
      <section className="page-title">
        <div>
          <h1>Danh mục</h1>
          <p>Sắp xếp sản phẩm theo danh mục trên cửa hàng trực tuyến.</p>
        </div>
      </section>

      <AdminCategoriesClient initialItems={categories} />
    </main>
  );
}
