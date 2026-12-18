"use client";

import { useEffect, useState } from "react";
import { ApiRequestError } from "@/modules/api/common";
import type { PageMeta } from "@/modules/inventory/types";

export const stockTime = new Intl.DateTimeFormat("vi-VN", {
  timeZone: "Asia/Ho_Chi_Minh", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23"
});

export function inventoryError(error: unknown) {
  return error instanceof ApiRequestError
    ? (error.payload as { message?: string } | null)?.message ?? "Không thể xử lý yêu cầu."
    : "Không thể xử lý yêu cầu. Vui lòng thử lại.";
}

export function InventoryPager({ meta, onPage }: { meta: PageMeta; onPage: (page: number) => void }) {
  return (
    <div className="admin-pager">
      <span className="admin-pager-info">{meta.total} kết quả · Trang {meta.page}/{Math.max(1, meta.totalPages)}</span>
      <div className="admin-pager-controls">
        <button type="button" className="admin-btn secondary" disabled={meta.page <= 1} onClick={() => onPage(meta.page - 1)}>Trước</button>
        {meta.totalPages > 1 && (
          <select className="select" aria-label="Chọn trang" value={meta.page} onChange={(event) => onPage(Number(event.target.value))}>
            {Array.from({ length: meta.totalPages }, (_, index) => {
              const page = index + 1;
              return <option key={page} value={page}>Trang {page}</option>;
            })}
          </select>
        )}
        <button type="button" className="admin-btn secondary" disabled={meta.page >= meta.totalPages} onClick={() => onPage(meta.page + 1)}>Sau</button>
      </div>
    </div>
  );
}

export function useInventoryData<T>(load: () => Promise<T>, initial: T | null = null, refresh = 0) {
  const [result, setResult] = useState<{ load: typeof load; initial: T | null; refresh: number; data: T | null; error: string } | null>(null);
  useEffect(() => {
    let active = true;
    load().then((data) => {
      if (active) setResult({ load, initial, refresh, data, error: "" });
    }, (failure) => {
      if (active) setResult({ load, initial, refresh, data: null, error: inventoryError(failure) });
    });
    return () => { active = false; };
  }, [load, refresh, initial]);
  const current = result?.load === load && result.refresh === refresh && result.initial === initial ? result : null;
  return { data: current?.data ?? initial, error: current?.error ?? "", loading: !current };
}
