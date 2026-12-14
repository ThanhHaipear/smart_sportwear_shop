import type { Metadata } from "next";
import { AuthPageLayout } from "@/modules/auth/components/AuthPageLayout";
import { ForgotPasswordPageClient } from "@/modules/auth/components/ForgotPasswordPageClient";

export const metadata: Metadata = { title: "Quên mật khẩu | Điểm Đến Thể Thao" };

export default function ForgotPasswordPage() {
  return (
    <AuthPageLayout
      title="Quên mật khẩu"
      description="Nhập email bạn dùng để đăng ký tài khoản. Chúng tôi sẽ gửi liên kết để bạn đặt lại mật khẩu."
    >
      <ForgotPasswordPageClient />
    </AuthPageLayout>
  );
}
