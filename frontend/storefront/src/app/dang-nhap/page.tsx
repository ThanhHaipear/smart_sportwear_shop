import { LoginRouteView } from "@/modules/auth/pages/LoginRouteView";

import type { Metadata } from "next";
import { checkoutReturnPath } from "@/modules/auth/complete-sign-in";

export const metadata: Metadata = { title: "Đăng nhập | Điểm Đến Thể Thao" };

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ next?: string | string[] }> }) {
  const { next } = await searchParams;
  return <LoginRouteView nextPath={checkoutReturnPath(next, "/")} />;
}
