import { AdminUsersClient } from "@/components/users/AdminUsersClient";
import { listAdminUsers } from "@/modules/users/api";

export default async function CustomersPage() {
  const users = await listAdminUsers(["CUSTOMER"]);

  return (
    <main className="workspace">
      <section className="page-title">
        <div>
          <h1>Khách hàng</h1>
        </div>
      </section>

      <AdminUsersClient initialUsers={users} mode="customers" title="Danh sách khách hàng" />
    </main>
  );
}
