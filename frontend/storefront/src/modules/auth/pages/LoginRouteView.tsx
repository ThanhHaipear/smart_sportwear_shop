import { AuthPageLayout } from "@/modules/auth/components/AuthPageLayout";
import { LoginPageClient } from "@/modules/auth/components/LoginPageClient";

export function LoginRouteView({ nextPath = "/" }: { nextPath?: string }) {
  return (
    <AuthPageLayout
      title="Đăng nhập"
      description="Đăng nhập để theo dõi đơn hàng, lưu địa chỉ và quản lý danh sách yêu thích."
    >
      <LoginPageClient nextPath={nextPath} />
    </AuthPageLayout>
  );
}
