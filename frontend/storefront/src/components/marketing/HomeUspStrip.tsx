"use client";

import { useEffect, useState } from "react";
import { ShieldCheck, RefreshCw, Truck, Camera, Search } from "lucide-react";
import { getVisualSearchStatus } from "@/modules/visual-search/api";

const USP_ITEMS = [
  { icon: ShieldCheck, title: "Chính hãng 100%", desc: "Cam kết hàng chính hãng" },
  { icon: RefreshCw, title: "Đổi trả 7 ngày", desc: "Miễn phí đổi size" },
  { icon: Truck, title: "Giao nhanh toàn quốc", desc: "Nhận hàng 2 - 4 ngày" },
];

export function HomeUspStrip() {
  const [imageSearch, setImageSearch] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    void getVisualSearchStatus(controller.signal).then((status) => {
      if (!controller.signal.aborted) setImageSearch(status.enabled && status.available);
    }).catch(() => {});
    return () => controller.abort();
  }, []);
  const items = [...USP_ITEMS, imageSearch
    ? { icon: Camera, title: "Tìm bằng hình ảnh", desc: "Chụp ảnh, ra sản phẩm" }
    : { icon: Search, title: "Tìm kiếm sản phẩm", desc: "Tìm theo tên hoặc mã sản phẩm" }];
  return (
    <section className="border-b border-ivy-hairline bg-[#fafafa]">
      <div className="mx-auto grid max-w-342 grid-cols-2 px-4 md:grid-cols-4 md:px-0">
        {items.map(({ icon: Icon, title, desc }) => (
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
      </div>
    </section>
  );
}
