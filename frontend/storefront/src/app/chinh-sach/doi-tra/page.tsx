import type { Metadata } from "next";
import Link from "next/link";
import { Breadcrumb } from "@/components/shared/Breadcrumb";

export const metadata: Metadata = { title: "Chính sách đổi trả | Điểm Đến Thể Thao" };

export default function ReturnPolicyPage() {
  return (
    <main className="page-below-header flex-1 border-b border-ivy-hairline">
      <Breadcrumb items={[{ label: "Trang chủ", href: "/" }, { label: "Chính sách đổi trả" }]} />
      <article className="mx-auto max-w-3xl px-4 pb-16 pt-4 text-[15px] leading-7 text-ivy-text md:px-0">
        <h1 className="mb-4 text-[30px] font-semibold text-ivy-dark md:text-[40px]">Chính sách đổi trả</h1>
        <p className="mb-8 rounded-xl border border-ivy-hairline bg-[#fafafa] p-4">Bạn có thể tạo yêu cầu trả hàng trong vòng <strong>7 ngày kể từ khi đơn được ghi nhận giao thành công</strong>. Shop sẽ xem xét yêu cầu và kiểm tra hàng trước khi xác nhận hoàn tiền.</p>

        <section className="mb-8">
          <h2 className="mb-3 text-xl font-semibold text-ivy-dark">Điều kiện trả hàng</h2>
          <ul className="list-disc space-y-2 pl-5">
            <li>Đơn đã giao và còn trong thời hạn trả hàng được hệ thống ghi nhận.</li>
            <li>Sản phẩm và số lượng yêu cầu trả phải đúng với đơn đã mua. Tổng số đang yêu cầu trả và đã trả không vượt số lượng đã mua.</li>
            <li>Nhân viên sẽ xét duyệt yêu cầu và kiểm tra tình trạng sản phẩm nhận lại.</li>
          </ul>
        </section>

        <section className="mb-8">
          <h2 className="mb-3 text-xl font-semibold text-ivy-dark">Các bước yêu cầu trả hàng</h2>
          <ol className="list-decimal space-y-2 pl-5">
            <li>Đăng nhập và mở đơn đã giao trong tài khoản của bạn.</li>
            <li>Tạo yêu cầu trả hàng cho sản phẩm và số lượng phù hợp.</li>
            <li>Chờ shop duyệt và liên hệ để xác nhận cách gửi, địa chỉ nhận và bên chịu phí gửi trả trước khi gửi hàng.</li>
            <li>Shop kiểm nhận từng mặt hàng trước khi tạo hoàn tiền.</li>
          </ol>
          <Link href="/tra-cuu-don-hang" className="mt-4 inline-flex rounded-lg bg-ivy-dark px-5 py-2.5 font-semibold text-white">Tra cứu đơn hàng</Link>
        </section>

        <section className="mb-8">
          <h2 className="mb-3 text-xl font-semibold text-ivy-dark">Hoàn tiền</h2>
          <p>Khoản hoàn phụ thuộc kết quả kiểm nhận và giới hạn số tiền đã thanh toán. Bạn cần cung cấp ngân hàng, số tài khoản và tên chủ tài khoản trong yêu cầu hoàn tiền. Tiền được xử lý qua chuyển khoản và ghi nhận khi giao dịch được xác nhận.</p>
        </section>

        <section className="rounded-xl border border-ivy-hairline p-5">
          <h2 className="mb-3 text-xl font-semibold text-ivy-dark">Muốn đổi kích thước?</h2>
          <p>Luồng trực tuyến hiện hỗ trợ trả hàng và hoàn tiền. Liên hệ shop để được hướng dẫn cách đổi size và xác nhận các chi phí áp dụng.</p>
          <div className="mt-4 flex flex-wrap gap-4"><Link href="/lien-he" className="font-semibold text-ivy-dark underline">Liên hệ hỗ trợ</Link><a href="tel:02438341002" className="font-semibold text-ivy-dark underline">0243 834 1002</a></div>
        </section>
      </article>
    </main>
  );
}
