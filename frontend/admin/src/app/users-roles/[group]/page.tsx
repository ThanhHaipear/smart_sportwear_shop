import Link from "@/components/ui/OperationsNavigation";
import { notFound } from "next/navigation";
import { AdminUsersClient } from "@/components/users/AdminUsersClient";
import { listAdminUsers } from "@/modules/users/api";
import { accountGroups } from "@/modules/users/groups";

export default async function AccountGroupPage({ params }: { params: Promise<{ group: string }> }) {
  const { group } = await params;
  const activeGroup = accountGroups.find((item) => item.slug === group);
  if (!activeGroup) notFound();
  const users = await listAdminUsers(activeGroup.roles);

  return (
    <main className="workspace">
      <section className="page-title">
        <h1>Phân quyền</h1>
      </section>
      <nav className="admin-inline-form wrap" aria-label="Nhóm tài khoản">
        {accountGroups.map((item) => (
          <Link
            key={item.slug}
            href={`/users-roles/${item.slug}`}
            prefetch={false}
            className={`admin-btn${item === activeGroup ? "" : " secondary"}`}
            aria-current={item === activeGroup ? "page" : undefined}
          >
            {item.label}
          </Link>
        ))}
      </nav>
      <AdminUsersClient
        key={activeGroup.slug}
        initialUsers={users}
        mode="roles"
        title={activeGroup.label}
        visibleRoles={activeGroup.roles}
        canCreateStaff={activeGroup.slug === "staff"}
      />
    </main>
  );
}
