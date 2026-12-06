import { redirect } from "next/navigation";
import { operationsHref } from "@/modules/auth/operations";
import { getOperationsSession } from "@/modules/auth/server-session";

export default async function OnlineSalesSlipPage({ params }: { params: Promise<{ id: string }> }) {
  const [{ id }, session] = await Promise.all([params, getOperationsSession()]);
  redirect(operationsHref(session?.role ?? null, `/orders/${encodeURIComponent(id)}/packing-slip`));
}
