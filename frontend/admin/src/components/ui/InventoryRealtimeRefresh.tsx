"use client";

import { useEffect } from "react";
import { usePathname } from "next/navigation";

const INVENTORY_PATH = "/inventory";
const REFRESH_INTERVAL_MS = 30_000;

export function InventoryRealtimeRefresh() {
  const pathname = usePathname();

  useEffect(() => {
    if (pathname !== INVENTORY_PATH) return;
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") window.dispatchEvent(new Event("inventory:refresh")); }, REFRESH_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [pathname]);

  return null;
}
