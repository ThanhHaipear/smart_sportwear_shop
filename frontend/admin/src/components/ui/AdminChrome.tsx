"use client";

import { ArrowCounterClockwise } from "@phosphor-icons/react/ArrowCounterClockwise";
import { ChartLineUp } from "@phosphor-icons/react/ChartLineUp";
import { Flag } from "@phosphor-icons/react/Flag";
import { GearSix } from "@phosphor-icons/react/GearSix";
import { House } from "@phosphor-icons/react/House";
import { List } from "@phosphor-icons/react/List";
import { MagnifyingGlass } from "@phosphor-icons/react/MagnifyingGlass";
import { Package } from "@phosphor-icons/react/Package";
import { Receipt } from "@phosphor-icons/react/Receipt";
import { Scroll } from "@phosphor-icons/react/Scroll";
import { ShieldCheck } from "@phosphor-icons/react/ShieldCheck";
import { SignOut } from "@phosphor-icons/react/SignOut";
import { Star } from "@phosphor-icons/react/Star";
import { TreeStructure } from "@phosphor-icons/react/TreeStructure";
import { TShirt } from "@phosphor-icons/react/TShirt";
import { Users } from "@phosphor-icons/react/Users";
import { X } from "@phosphor-icons/react/X";
import Image from "next/image";
import Link, { useOperationsHref, useOperationsPathname } from "@/components/ui/OperationsNavigation";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { adminLogout } from "@/modules/auth/api";
import { clearAuthSession, getBrowserSession } from "@/modules/auth/session";

import { canOpenOperationsPage, type OperationsRole } from "@/modules/auth/operations";

type NavItem = {
  label: string;
  href: string;
  icon: typeof House;
  staffOnly?: boolean;
};

type NavGroup = {
  title: string;
  items: NavItem[];
};

const navGroups: NavGroup[] = [
  {
    title: "Điều hành",
    items: [
      { label: "Tổng quan", href: "/", icon: House },
      { label: "Đơn hàng", href: "/orders", icon: Receipt },
      { label: "Tra cứu khách hàng", href: "/customer-lookup", icon: MagnifyingGlass, staffOnly: true },
      { label: "Tồn kho", href: "/inventory", icon: Package },
      { label: "Khách hàng", href: "/customers", icon: Users },
      { label: "Báo cáo", href: "/reports", icon: ChartLineUp },
      { label: "Đổi trả", href: "/returns", icon: ArrowCounterClockwise },
    ],
  },
  {
    title: "Catalog",
    items: [
      { label: "Sản phẩm", href: "/products", icon: TShirt },
      { label: "Đánh giá sản phẩm", href: "/reviews", icon: Star },
      { label: "Giảm giá", href: "/discounts", icon: TShirt },
      { label: "Danh mục", href: "/categories", icon: TreeStructure },
      { label: "Thương hiệu", href: "/brands", icon: Flag },
    ],
  },
  {
    title: "Hệ thống",
    items: [
      { label: "Nhật ký", href: "/audit-logs", icon: Scroll },
      { label: "Phân quyền", href: "/users-roles", icon: ShieldCheck },
      { label: "Cấu hình", href: "/system-config", icon: GearSix },
    ],
  },
];

function getPageMeta(pathname: string) {
  const metaByPrefix = [
    { prefix: "/orders", title: "Đơn hàng", subtitle: "Theo dõi vòng đời đơn, thanh toán và tiến độ xử lý." },
    { prefix: "/customer-lookup", title: "Tra cứu khách hàng", subtitle: "Xem lịch sử đơn hàng theo tài khoản." },
    { prefix: "/inventory", title: "Tồn kho", subtitle: "Kiểm soát nhập xuất, điều chỉnh và cảnh báo SKU tồn thấp." },
    { prefix: "/products", title: "Sản phẩm", subtitle: "Quản lý thông tin sản phẩm, SKU, ảnh và dữ liệu nguồn." },
    { prefix: "/reviews", title: "Đánh giá sản phẩm", subtitle: "Duyệt đánh giá trước khi hiển thị trên trang sản phẩm." },
    { prefix: "/discounts", title: "Giảm giá", subtitle: "Quản lý chương trình giảm giá theo lịch." },
    { prefix: "/categories", title: "Danh mục", subtitle: "Sắp xếp hệ thống danh mục để storefront và tìm kiếm rõ ràng hơn." },
    { prefix: "/brands", title: "Thương hiệu", subtitle: "Tập trung quản trị thương hiệu, nhận diện và trạng thái hiển thị." },
    { prefix: "/customers", title: "Khách hàng", subtitle: "Theo dõi tình trạng tài khoản và phân loại người dùng." },
    { prefix: "/reports", title: "Báo cáo", subtitle: "Xem snapshot kinh doanh theo thời gian thực từ backend." },
    { prefix: "/audit-logs", title: "Nhật ký", subtitle: "Theo dõi mọi thao tác nhạy cảm để kiểm soát vận hành." },
    { prefix: "/returns", title: "Đổi trả", subtitle: "Xử lý hoàn hàng, hoàn tiền và các case hậu mãi." },
    { prefix: "/users-roles", title: "Phân quyền", subtitle: "Điều chỉnh vai trò nội bộ và quyền vận hành hệ thống." },
    { prefix: "/system-config", title: "Cấu hình", subtitle: "Quản lý các tham số vận hành thuộc schema V2." },
  ];

  return metaByPrefix.find((item) => pathname.startsWith(item.prefix)) ?? {
    title: "Tổng quan",
    subtitle: "Bảng điều hành trung tâm cho toàn bộ vận hành của cửa hàng.",
  };
}

export function Sidebar({ open, onClose, role }: { open: boolean; onClose: () => void; role: OperationsRole | null }) {
  const pathname = useOperationsPathname();
  const navRef = useRef<HTMLElement>(null);

  useEffect(() => {
    const activeLink = navRef.current?.querySelector<HTMLAnchorElement>("a.active");
    activeLink?.scrollIntoView({ block: "nearest" });
  }, [pathname, role]);

  return (
    <aside className={`sidebar${open ? " is-open" : ""}`}>
      <button className="sidebar-close" type="button" aria-label="Đóng menu" onClick={onClose}>
        <X size={22} />
      </button>
      <div className="admin-brand">
        <div className="admin-brand-logo">
          <Image src="/logo.png" alt="Điểm Đến Thể Thao" width={64} height={64} priority />
        </div>
        <div className="admin-brand-text">
          <strong>Điểm Đến</strong>
          <span>Sport Admin</span>
        </div>
      </div>

      {role === "ADMIN" && <div className="sidebar-summary">
        <span className="sidebar-summary-label">Hệ thống quản trị</span>
        <p>Điều phối đơn hàng, kho, catalog và cấu hình vận hành trong một nơi.</p>
      </div>}

      <nav ref={navRef} className="side-nav" aria-label="Admin">
        {navGroups.map((group) => ({
          ...group, items: group.items.filter((item) => (!item.staffOnly || role === "SALES_STAFF") && canOpenOperationsPage(role, item.href)),
        })).filter((group) => group.items.length > 0).map((group) => (
          <div key={group.title} className="side-nav-group">
            <p className="side-nav-title">{group.title}</p>
            <div className="side-nav-list">
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);

                return (
                  <Link className={active ? "active" : ""} href={item.href} key={item.label} prefetch={false}>
                    <Icon size={18} weight="duotone" />
                    <span>{role === "WAREHOUSE_STAFF" && item.href === "/orders" ? "Soạn và bàn giao đơn" : item.label}</span>
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>
    </aside>
  );
}

export function AdminTopbar({ onOpenSidebar, role }: { onOpenSidebar: () => void; role: OperationsRole | null }) {
  const router = useRouter();
  const pathname = useOperationsPathname();
  const operationsHref = useOperationsHref();
  const pageMeta = getPageMeta(pathname);
  const [searchTerm, setSearchTerm] = useState("");

  useEffect(() => {
    function syncSearchTerm() {
      const keyword = pathname.startsWith("/products")
        ? new URLSearchParams(window.location.search).get("q") ?? ""
        : "";
      setSearchTerm(keyword);
    }

    syncSearchTerm();
    window.addEventListener("popstate", syncSearchTerm);
    return () => window.removeEventListener("popstate", syncSearchTerm);
  }, [pathname]);

  function handleSearch(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const params = new URLSearchParams();
    const keyword = searchTerm.trim();

    if (keyword) {
      params.set("q", keyword);
    } else {
      params.delete("q");
    }

    const query = params.toString();
    router.push(operationsHref(`/products${query ? `?${query}` : ""}`));
  }

  async function handleLogout() {
    if (!role) return;
    const session = getBrowserSession();
    const logout = session?.refreshToken ? adminLogout(session.refreshToken).catch(() => undefined) : undefined;
    clearAuthSession(role);
    await logout;
    window.location.replace("/login");
  }

  return (
    <header className="admin-topbar" aria-label={`${pageMeta.title} - Admin Console`}>
      <button className="sidebar-open" type="button" aria-label="Mở menu" onClick={onOpenSidebar}>
        <List size={22} />
      </button>
      <div className="admin-topbar-main">
        <div className="admin-page-intro">
          <span className="admin-page-kicker">{role === "WAREHOUSE_STAFF" ? "Nhân viên kho" : role === "SALES_STAFF" ? "Nhân viên đơn hàng" : "Admin Console"}</span>
        </div>
        {role === "ADMIN" && <form className="admin-search" role="search" onSubmit={handleSearch}>
          <MagnifyingGlass size={20} />
          <input
            aria-label="Tìm kiếm sản phẩm"
            placeholder="Tìm sản phẩm toàn cục theo tên, SKU, danh mục hoặc thương hiệu..."
            value={searchTerm}
            onChange={(event) => setSearchTerm(event.target.value)}
          />
        </form>}
      </div>

      <div className="admin-actions">
        {role === "ADMIN" && <span className="admin-badge">Đồng bộ thời gian thực</span>}
        <a className="admin-btn secondary" href="/login" target="_blank" rel="noopener">
          Đăng nhập tài khoản khác
        </a>
        <button className="admin-btn secondary" onClick={handleLogout} aria-label="Đăng xuất">
          <SignOut size={18} weight="duotone" />
          Đăng xuất
        </button>
      </div>
    </header>
  );
}
