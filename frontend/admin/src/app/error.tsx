"use client";

import { useEffect } from "react";
import { ensureOperationsSession } from "@/modules/auth/refresh";
import { getBrowserSession } from "@/modules/auth/session";
import { operationsRoute } from "@/modules/auth/operations";

export default function GlobalError({
  error,
  reset
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  const normalizedMessage = error.message?.toLowerCase() ?? "";
  const isAuthError = normalizedMessage.includes("unauthorized") || normalizedMessage.includes("401");
  const isNetworkError =
    normalizedMessage.includes("fetch failed") ||
    normalizedMessage.includes("econnrefused") ||
    normalizedMessage.includes("network");

  async function handleRecovery() {
    if (isAuthError) {
      const { role } = operationsRoute(window.location.pathname);
      try {
        if (role && await ensureOperationsSession(role, getBrowserSession(role)?.accessToken)) {
          window.location.reload();
          return;
        }
      } catch {
        reset();
        return;
      }
      window.location.replace("/login");
      return;
    }
    reset();
  }

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        minHeight: "60vh",
        gap: 16,
        padding: 32,
        textAlign: "center"
      }}
    >
      <div style={{ fontSize: 48 }}>⚠️</div>
      <h2 style={{ fontSize: "1.25rem", fontWeight: 700, margin: 0 }}>
        {isAuthError ? "Phiên đăng nhập không còn hợp lệ" : isNetworkError ? "Không kết nối được hệ thống" : "Trang bị lỗi"}
      </h2>
      <p style={{ color: "var(--text-muted)", margin: 0, maxWidth: 420 }}>
        {isAuthError
          ? "Thử khôi phục phiên để tiếp tục sử dụng trang quản trị."
          : isNetworkError
            ? "Vui lòng kiểm tra kết nối mạng và thử tải lại trang. Nếu vẫn gặp lỗi, hãy liên hệ quản trị viên."
            : error.message ?? "Đã xảy ra lỗi không mong muốn."}
      </p>
      <button
        className="admin-btn"
        type="button"
        onClick={handleRecovery}
        style={{ marginTop: 8 }}
      >
        {isAuthError ? "Khôi phục phiên" : "Thử lại"}
      </button>
    </div>
  );
}
