import Link from "next/link";
import { Footprints, Package, PersonStanding, Shirt, Sparkles, Trophy } from "lucide-react";
import { SHOW_COLLECTIONS } from "@/modules/content/data/layout";

const CATEGORIES = [
  { label: "Áo thể thao", href: "/danh-muc/ao-the-thao", icon: Shirt },
  { label: "Quần thể thao", href: "/danh-muc/quan-the-thao", icon: PersonStanding },
  { label: "Đồng phục bóng đá", href: "/danh-muc/dong-phuc-the-thao", icon: Trophy },
  { label: "Giày thể thao", href: "/danh-muc/giay-the-thao", icon: Footprints },
  { label: "Phụ kiện", href: "/danh-muc/phu-kien-the-thao", icon: Package },
  { label: "Bộ sưu tập", href: "/bo-suu-tap", icon: Sparkles },
];

export function HomeCategoryGrid() {
  return (
    <section className="mb-16 mt-14">
      <div className="mb-8 text-center">
        <h2 className="inline-block border-b border-ivy-dark pb-2 font-[Montserrat,sans-serif] text-[18px] font-light uppercase tracking-wide text-ivy-dark md:text-[28px]">
          Mua theo danh mục
        </h2>
      </div>

      <div className={`grid grid-cols-3 gap-4 md:gap-6 ${SHOW_COLLECTIONS ? "md:grid-cols-6" : "md:grid-cols-5"}`}>
        {CATEGORIES.filter(({ href }) => SHOW_COLLECTIONS || href !== "/bo-suu-tap").map(({ label, href, icon: Icon }) => (
          <Link
            key={href}
            href={href}
            className="group flex flex-col items-center gap-3 rounded-xl border border-ivy-hairline p-4 text-center transition-colors hover:border-ivy-dark hover:bg-[#fafafa]"
          >
            <span className="flex size-16 items-center justify-center rounded-full bg-[#f3f3f3] transition-colors group-hover:bg-ivy-dark">
              <Icon
                className="size-7 text-ivy-dark transition-colors group-hover:text-white"
                strokeWidth={1.5}
              />
            </span>
            <span className="text-[13px] font-medium leading-tight text-ivy-dark">
              {label}
            </span>
          </Link>
        ))}
      </div>
      <div className="mt-6 text-center">
        <Link href="/tim-kiem" className="inline-flex items-center rounded-full border border-ivy-dark px-6 py-2.5 text-sm font-semibold text-ivy-dark hover:bg-gray-50">
          Lọc sản phẩm
        </Link>
      </div>
    </section>
  );
}
