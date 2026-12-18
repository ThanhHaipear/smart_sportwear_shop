import { InventoryWorkspace } from "@/components/inventory/InventoryWorkspace";
import { listInventoryItems } from "@/modules/inventory/api";

export default async function InventoryPage() {
  const itemsPage = await listInventoryItems().catch(() => null);

  return (
    <main className="workspace">
      <section className="page-title">
        <div>
          <h1>Tồn kho</h1>
          <p>Lập phiếu kho và theo dõi số lượng theo mã hàng (SKU) của từng màu sắc, kích cỡ.</p>
        </div>
      </section>

      {!itemsPage ? (
        <section className="card panel">
          <div className="empty-state">
            Không tải được dữ liệu tồn kho. Phiên đăng nhập có thể đã hết hạn – hãy tải lại trang hoặc đăng nhập lại.
          </div>
        </section>
      ) : (
        <InventoryWorkspace initialItemsPage={itemsPage} />
      )}
    </main>
  );
}
