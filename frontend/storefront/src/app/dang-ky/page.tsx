import type { Metadata } from "next";
import { AuthPageLayout } from "@/modules/auth/components/AuthPageLayout";
import { RegisterPageClient } from "@/modules/auth/components/RegisterPageClient";
import { checkoutReturnPath } from "@/modules/auth/complete-sign-in";

export const metadata: Metadata = { title: "Đăng ký | Điểm Đến Thể Thao" };

export default async function RegisterPage({ searchParams }: { searchParams: Promise<{ next?: string | string[] }> }) {
  const { next } = await searchParams;
  return (
    <AuthPageLayout
      title="Đăng ký"
      description="Tạo tài khoản để nhận ưu đãi thành viên, lưu sản phẩm yêu thích và thanh toán nhanh hơn."
    >
      <RegisterPageClient nextPath={checkoutReturnPath(next, "/tai-khoan")} />
    </AuthPageLayout>
  );
}
