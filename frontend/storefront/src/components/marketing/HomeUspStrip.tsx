"use client";

import { ShieldCheck, RefreshCw, Truck, Camera } from "lucide-react";
import Link from "next/link";
import { VisualSearchDialog } from "@/modules/visual-search/VisualSearchDialog";

const USP_ITEMS = [
  { icon: ShieldCheck, title: "Chính hãng 100%", desc: "Cam kết hàng chính hãng" },
  { icon: RefreshCw, title: "Đổi trả 7 ngày", desc: "Xem điều kiện đổi trả", href: "/chinh-sach/doi-tra" },
  { icon: Truck, title: "Giao nhanh toàn quốc", desc: "Nhận hàng 2 - 4 ngày" },
];

export function HomeUspStrip() {
  return (
    <section className="border-b border-ivy-hairline bg-[#fafafa]">
      <div className="mx-auto grid max-w-342 grid-cols-2 gap-x-3 px-4 md:flex md:justify-evenly md:px-0">
        {USP_ITEMS.map(({ icon: Icon, title, desc, href }) => {
          const content = <>
            <Icon className="size-7 shrink-0 text-ivy-dark" strokeWidth={1.5} />
            <div>
              <p className="text-[13px] font-semibold uppercase tracking-wide text-ivy-dark md:text-[14px]">
                {title}
              </p>
              <p className="text-[12px] text-ivy-text-muted">{desc}</p>
            </div>
          </>;
          const className = "flex items-center gap-3 py-4 md:justify-center md:py-5";
          return href ? <Link key={title} href={href} className={`${className} hover:underline`}>{content}</Link>
            : <div key={title} className={className}>{content}</div>;
        })}
        <VisualSearchDialog trigger={(open) => (
          <button type="button" onClick={open} className="flex items-center gap-3 py-5 text-left md:justify-center md:py-6">
            <Camera className="size-7 shrink-0 text-ivy-dark" strokeWidth={1.5} />
            <span>
              <span className="block text-[13px] font-semibold uppercase tracking-wide text-ivy-dark md:text-[14px]">Tìm bằng hình ảnh</span>
              <span className="block text-[12px] text-ivy-text-muted">Chụp hoặc tải ảnh để tìm sản phẩm</span>
            </span>
          </button>
        )} />
      </div>
    </section>
  );
}
