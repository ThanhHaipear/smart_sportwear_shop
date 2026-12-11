import type { Metadata } from "next";
import { AuthPageLayout } from "@/modules/auth/components/AuthPageLayout";
import { RegisterPageClient } from "@/modules/auth/components/RegisterPageClient";

export const metadata: Metadata = { title: "Đăng ký | Điểm Đến Thể Thao" };

export default function RegisterPage() {
  return (
    <AuthPageLayout
      title="Đăng ký"
      description="Tạo tài khoản để nhận ưu đãi thành viên, lưu sản phẩm yêu thích và thanh toán nhanh hơn."
    >
      <RegisterPageClient />
    </AuthPageLayout>
  );
}
