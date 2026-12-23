import { getOperationsSession } from "@/modules/auth/server-session";
import { OperationsNavigation } from "@/components/ui/OperationsNavigation";
﻿import type { Metadata } from "next";
import type { Viewport } from "next";
import { AdminShell } from "@/components/ui/AdminShell";
import { NavigationProgress } from "@/components/ui/NavigationProgress";
import { InventoryRealtimeRefresh } from "@/components/ui/InventoryRealtimeRefresh";
import { DataRealtimeRefresh } from "@/components/ui/DataRealtimeRefresh";
import { OperationsSessionRefresh } from "@/components/auth/OperationsSessionRefresh";
import "./globals.css";

export const metadata: Metadata = {
  title: "DHQ Admin",
  description: "Bảng quản trị vận hành DHQ",
  icons: {
    icon: "/logo.png",
    shortcut: "/logo.png",
    apple: "/logo.png",
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const role = (await getOperationsSession())?.role ?? null;
  return (
    <html lang="vi">
      <body>
        <OperationsNavigation role={role}>
          <NavigationProgress />
          {role && <OperationsSessionRefresh role={role} />}
          {role && <InventoryRealtimeRefresh />}
          {role && <DataRealtimeRefresh />}
          <AdminShell role={role}>{children}</AdminShell>
        </OperationsNavigation>
      </body>
    </html>
  );
}
