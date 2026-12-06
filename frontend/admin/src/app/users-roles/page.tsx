import { redirect } from "next/navigation";
import { operationsHref } from "@/modules/auth/operations";
import { getOperationsSession } from "@/modules/auth/server-session";

export default async function UsersRolesPage() {
  const session = await getOperationsSession();
  redirect(operationsHref(session?.role ?? null, "/users-roles/admin"));
}
