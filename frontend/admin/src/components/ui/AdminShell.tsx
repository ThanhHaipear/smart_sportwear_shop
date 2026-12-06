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

  useEffect(() => {
    setSidebarOpen(false);
  }, [pathname]);

  if (isLoginPage || isPrintPage) {
    return <>{children}</>;
  }

  return (
    <div className="admin-shell">
      <Sidebar role={role} open={sidebarOpen} onClose={() => setSidebarOpen(false)} />
      {sidebarOpen ? <button className="sidebar-backdrop" aria-label="Đóng menu" onClick={() => setSidebarOpen(false)} /> : null}
      <div className="content-area">
        <AdminTopbar role={role} onOpenSidebar={() => setSidebarOpen(true)} />
        <div className="content">{children}</div>
      </div>
    </div>
  );
}
