import { cookies } from "next/headers";
import { ACCESS_TOKEN_COOKIE } from "@/modules/auth/session";
import { operationsSessionRole } from "@/modules/auth/operations";
﻿import type { Metadata } from "next";
import type { Viewport } from "next";
import { AdminShell } from "@/components/ui/AdminShell";
import { NavigationProgress } from "@/components/ui/NavigationProgress";
import { InventoryRealtimeRefresh } from "@/components/ui/InventoryRealtimeRefresh";
import { DataRealtimeRefresh } from "@/components/ui/DataRealtimeRefresh";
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
  const role = operationsSessionRole((await cookies()).get(ACCESS_TOKEN_COOKIE)?.value);
  return (
    <html lang="vi">
      <body>
        <NavigationProgress />
        <InventoryRealtimeRefresh />
        <DataRealtimeRefresh />
        <AdminShell role={role}>{children}</AdminShell>
      </body>
    </html>
  );
}
