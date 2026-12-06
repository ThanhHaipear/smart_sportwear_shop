import { AdminLoginForm } from "@/components/auth/AdminLoginForm";
import { getActiveOperationsRoles } from "@/modules/auth/server-session";

export default async function LoginPage() {
  return <AdminLoginForm activeRoles={await getActiveOperationsRoles()} />;
}
