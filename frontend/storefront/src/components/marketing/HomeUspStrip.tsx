"use client";

import { ShieldCheck, RefreshCw, Truck, Camera } from "lucide-react";
import { VisualSearchDialog } from "@/modules/visual-search/VisualSearchDialog";

const USP_ITEMS = [
  { icon: ShieldCheck, title: "Chính hãng 100%", desc: "Cam kết hàng chính hãng" },
  { icon: RefreshCw, title: "Đổi trả 7 ngày", desc: "Miễn phí đổi size" },
  { icon: Truck, title: "Giao nhanh toàn quốc", desc: "Nhận hàng 2 - 4 ngày" },
];

export function HomeUspStrip() {
  return (
    <section className="border-b border-ivy-hairline bg-[#fafafa]">
      <div className="mx-auto grid max-w-342 grid-cols-2 gap-x-3 px-4 md:flex md:justify-evenly md:px-0">
        {USP_ITEMS.map(({ icon: Icon, title, desc }) => (
          <div
            key={title}
            className="flex items-center gap-3 py-5 md:justify-center md:py-6"
          >
            <Icon className="size-7 shrink-0 text-ivy-dark" strokeWidth={1.5} />
            <div>
              <p className="text-[13px] font-semibold uppercase tracking-wide text-ivy-dark md:text-[14px]">
                {title}
              </p>
              <p className="text-[12px] text-ivy-text-muted">{desc}</p>
            </div>
          </div>
        ))}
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
