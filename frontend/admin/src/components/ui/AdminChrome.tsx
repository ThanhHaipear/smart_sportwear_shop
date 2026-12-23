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
import { UserCircle } from "@phosphor-icons/react/UserCircle";
import { SidebarSimple } from "@phosphor-icons/react/SidebarSimple";
import { X } from "@phosphor-icons/react/X";
import Image from "next/image";
import Link, { useOperationsHref, useOperationsPathname } from "@/components/ui/OperationsNavigation";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { adminLogout, getAdminProfile, type AdminUser } from "@/modules/auth/api";
import { clearAuthSession, getBrowserSession } from "@/modules/auth/session";
import { ensureOperationsSession, withSessionLock } from "@/modules/auth/refresh";

import { canOpenOperationsPage, operationsRoleLabels, type OperationsRole } from "@/modules/auth/operations";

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
    title: "Hàng hóa",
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

export function Sidebar({ open, onClose, role }: { open: boolean; onClose: () => void; role: OperationsRole | null }) {
  const pathname = useOperationsPathname();
  const navRef = useRef<HTMLElement>(null);
  const visibleGroups = navGroups.map((group) => ({
    ...group, items: group.items.filter((item) => (!item.staffOnly || role === "SALES_STAFF") && canOpenOperationsPage(role, item.href)),
  })).filter((group) => group.items.length > 0);
  const systemGroup = visibleGroups.find((group) => group.title === "Hệ thống");

  useEffect(() => {
    const activeLink = navRef.current?.querySelector<HTMLAnchorElement>("a.active");
    activeLink?.scrollIntoView({ block: "nearest" });
  }, [pathname, role]);

  function renderGroup(group: NavGroup) {
    return (
      <div key={group.title} className="side-nav-group">
        <p className="side-nav-title">{group.title}</p>
        <div className="side-nav-list">
          {group.items.map((item) => {
            const Icon = item.icon;
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            const label = role === "WAREHOUSE_STAFF" && item.href === "/orders" ? "Soạn và bàn giao đơn" : item.label;

            return (
              <Link className={active ? "active" : ""} href={item.href} key={item.label} prefetch={false} aria-label={label} title={label} aria-current={active ? "page" : undefined}>
                <Icon size={18} weight="duotone" />
                <span>{label}</span>
              </Link>
            );
          })}
        </div>
      </div>
    );
  }

  return (
    <aside id="operations-sidebar" className={`sidebar${open ? " is-open" : ""}`}>
      <button className="sidebar-close" type="button" aria-label="Đóng menu" onClick={onClose}>
        <X size={22} />
      </button>
      <div className="admin-brand">
        <div className="admin-brand-logo">
          <Image src="/logo.png" alt="Điểm Đến Thể Thao" width={64} height={64} priority />
        </div>
        <div className="admin-brand-text">
          <strong>Điểm Đến</strong>
          <span>Thể thao</span>
        </div>
      </div>

      <nav ref={navRef} className="side-nav" aria-label="Menu điều hành">
        <div className="side-nav-scroll">{visibleGroups.filter((group) => group !== systemGroup).map(renderGroup)}</div>
        {systemGroup && <div className="side-nav-system">{renderGroup(systemGroup)}</div>}
      </nav>
    </aside>
  );
}

export function AdminTopbar({ onOpenSidebar, onToggleSidebar, sidebarOpen, sidebarCollapsed, role }: {
  onOpenSidebar: () => void;
  onToggleSidebar: () => void;
  sidebarOpen: boolean;
  sidebarCollapsed: boolean;
  role: OperationsRole | null;
}) {
  const router = useRouter();
  const pathname = useOperationsPathname();
  const operationsHref = useOperationsHref();
  const [searchTerm, setSearchTerm] = useState("");
  const [profile, setProfile] = useState<AdminUser | null>(null);
  const currentProfile = profile?.role === role ? profile : null;

  useEffect(() => {
    if (!role) return;
    const controller = new AbortController();
    getAdminProfile(controller.signal).then((user) => {
      if (!controller.signal.aborted) setProfile(user);
    }).catch(() => undefined);
    return () => controller.abort();
  }, [role]);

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
    await ensureOperationsSession(role).catch(() => null);
    await withSessionLock(role, async () => {
      const session = getBrowserSession(role);
      const logout = session?.refreshToken ? adminLogout(session.refreshToken).catch(() => undefined) : undefined;
      clearAuthSession(role);
      await logout;
    });
    window.location.replace("/login");
  }

  return (
    <header className="admin-topbar" aria-label="Thanh điều hướng">
      <button className="sidebar-toggle admin-icon-btn" type="button" aria-label={sidebarCollapsed ? "Mở rộng menu" : "Thu gọn menu"} title={sidebarCollapsed ? "Mở rộng menu" : "Thu gọn menu"} aria-controls="operations-sidebar" aria-expanded={!sidebarCollapsed} onClick={onToggleSidebar}>
        <SidebarSimple size={21} />
      </button>
      <button className="sidebar-open" type="button" aria-label="Mở menu" aria-controls="operations-sidebar" aria-expanded={sidebarOpen} onClick={onOpenSidebar}>
        <List size={22} />
      </button>
      <div className="admin-topbar-main">
        {role === "ADMIN" && <form className="admin-search" role="search" onSubmit={handleSearch}>
          <MagnifyingGlass size={20} />
          <input
            aria-label="Tìm kiếm sản phẩm"
            placeholder="Tên sản phẩm, mã hàng, danh mục, thương hiệu"
            value={searchTerm}
            onChange={(event) => setSearchTerm(event.target.value)}
          />
        </form>}
      </div>

      <div className="admin-actions">
        {role === "ADMIN" && <span className="admin-badge">Đồng bộ thời gian thực</span>}
        {role && <div className="admin-account" aria-label="Tài khoản đang đăng nhập">
          <UserCircle size={30} weight="duotone" aria-hidden />
          <div className="admin-account-details">
            {currentProfile && <strong title={`${currentProfile.fullName || currentProfile.email} (${currentProfile.email})`}>{currentProfile.fullName || currentProfile.email}</strong>}
            <span>{`Vai trò · ${operationsRoleLabels[role]}`}</span>
          </div>
        </div>}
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
