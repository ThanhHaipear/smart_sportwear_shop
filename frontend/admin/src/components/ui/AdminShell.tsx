"use client";

import { useOperationsPathname } from "@/components/ui/OperationsNavigation";
import { useEffect, useState } from "react";
import { AdminTopbar, Sidebar } from "@/components/ui/AdminChrome";

import type { OperationsRole } from "@/modules/auth/operations";

export function AdminShell({ children, role }: { children: React.ReactNode; role: OperationsRole | null }) {
  const pathname = useOperationsPathname();
  const isLoginPage = pathname === "/login";
  const isPrintPage = pathname.includes("/packing-slip");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);

  useEffect(() => {
    setSidebarOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!role) return;
    const compactScreen = window.matchMedia("(max-width: 1180px)");
    function syncSidebar() {
      let stored: string | null = null;
      try {
        stored = localStorage.getItem(`dhq-admin-menu-${role}`);
      } catch {
        // The menu can still be toggled when browser storage is disabled.
      }
      setSidebarCollapsed(stored === null ? compactScreen.matches : stored === "collapsed");
    }
    syncSidebar();
    compactScreen.addEventListener("change", syncSidebar);
    return () => compactScreen.removeEventListener("change", syncSidebar);
  }, [role]);

  function toggleSidebar() {
    const collapsed = !sidebarCollapsed;
    setSidebarCollapsed(collapsed);
    try {
      localStorage.setItem(`dhq-admin-menu-${role}`, collapsed ? "collapsed" : "expanded");
    } catch {
      // Keep the current page preference when storage is disabled.
    }
  }

  if (isLoginPage || isPrintPage) {
    return <>{children}</>;
  }

  return (
    <div className={`admin-shell${sidebarCollapsed ? " sidebar-collapsed" : ""}${role && role !== "ADMIN" ? " staff-shell" : ""}`}>
      <Sidebar role={role} open={sidebarOpen} onClose={() => setSidebarOpen(false)} />
      {sidebarOpen ? <button className="sidebar-backdrop" aria-label="Đóng menu" onClick={() => setSidebarOpen(false)} /> : null}
      <div className="content-area">
        <AdminTopbar role={role} sidebarOpen={sidebarOpen} sidebarCollapsed={sidebarCollapsed} onOpenSidebar={() => setSidebarOpen(true)} onToggleSidebar={toggleSidebar} />
        <div className="content">{children}</div>
      </div>
    </div>
  );
}
