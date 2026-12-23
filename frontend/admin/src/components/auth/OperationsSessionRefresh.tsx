"use client";

import { useEffect, useState } from "react";
import { ensureOperationsSession } from "@/modules/auth/refresh";
import { operationsRoute, type OperationsRole } from "@/modules/auth/operations";

export function OperationsSessionRefresh({ role }: { role: OperationsRole }) {
  useEffect(() => {
    let active = true;
    const refresh = () => {
      if (document.visibilityState !== "visible") return;
      void ensureOperationsSession(role).then((session) => {
        if (!session && active && operationsRoute(window.location.pathname).role === role) {
          window.location.replace("/login");
        }
      }).catch(() => { /* The next request or visibility change can retry. */ });
    };
    refresh();
    const timer = window.setInterval(refresh, 15_000);
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("focus", refresh);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("focus", refresh);
    };
  }, [role]);
  return null;
}

export function ResumeOperationsSession({ role, destination }: { role: OperationsRole; destination: string }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    void ensureOperationsSession(role).then((session) => {
      if (active) window.location.replace(session ? destination : "/login");
    }).catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [role, destination]);

  return <div className="login-page">
    <div className="login-card card" role="status">
      <h1>{failed ? "Chưa thể gia hạn phiên" : "Đang gia hạn phiên đăng nhập…"}</h1>
      {failed && <>
        <p>Vui lòng kiểm tra kết nối và thử lại.</p>
        <button className="admin-btn" onClick={() => window.location.reload()}>Thử lại</button>
        <a className="admin-btn" href="/login">Đăng nhập</a>
      </>}
    </div>
  </div>;
}
