import { redirect } from "next/navigation";

export default async function OnlineSalesSlipPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  redirect(`/orders/${encodeURIComponent(id)}/packing-slip`);
}
