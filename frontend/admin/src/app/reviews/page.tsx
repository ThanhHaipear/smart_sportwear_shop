import { redirect } from "next/navigation";
import { AdminReviews } from "@/components/reviews/AdminReviews";
import { getOperationsSession } from "@/modules/auth/server-session";
import { operationsHome, operationsHref } from "@/modules/auth/operations";

export default async function ReviewsPage() {
  const session = await getOperationsSession();
  if (!session) redirect("/login");
  if (session.role !== "ADMIN") redirect(operationsHref(session.role, operationsHome(session.role)));

  return (
    <main className="workspace">
      <section className="page-title"><div><h1>Đánh giá sản phẩm</h1></div></section>
      <AdminReviews />
    </main>
  );
}
