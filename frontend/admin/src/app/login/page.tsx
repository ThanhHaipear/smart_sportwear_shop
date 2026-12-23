import { AdminLoginForm } from "@/components/auth/AdminLoginForm";
import { getActiveOperationsRoles } from "@/modules/auth/server-session";
import { ResumeOperationsSession } from "@/components/auth/OperationsSessionRefresh";
import { canOpenOperationsPage, operationsRoute } from "@/modules/auth/operations";

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ resume?: string | string[] }> }) {
  const { resume } = await searchParams;
  if (typeof resume === "string" && resume.startsWith("/") && !resume.startsWith("//")) {
    const destination = new URL(resume, "http://localhost");
    const { role, pathname } = operationsRoute(destination.pathname);
    if (destination.origin === "http://localhost" && role && canOpenOperationsPage(role, pathname)) {
      destination.searchParams.delete("_rsc");
      return <ResumeOperationsSession role={role} destination={destination.pathname + destination.search} />;
    }
  }
  return <AdminLoginForm activeRoles={await getActiveOperationsRoles()} />;
}
