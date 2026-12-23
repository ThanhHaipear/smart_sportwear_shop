"use client";

import { SoccerBall } from "@phosphor-icons/react/SoccerBall";
import { Eye } from "@phosphor-icons/react/Eye";
import { EyeSlash } from "@phosphor-icons/react/EyeSlash";
import { useRef, useState } from "react";
import { adminLogin } from "@/modules/auth/api";
import { persistAuthSession } from "@/modules/auth/session";
import { withSessionLock } from "@/modules/auth/refresh";
import { ApiRequestError } from "@/modules/api/common";

import { operationsHome, operationsHref, operationsRole, operationsRoleLabels, type OperationsRole } from "@/modules/auth/operations";

export function AdminLoginForm({ activeRoles }: { activeRoles: OperationsRole[] }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [passwordVisible, setPasswordVisible] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<{ email?: string; password?: string }>({});
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  async function handleSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    const nextErrors: typeof fieldErrors = {};
    const normalizedEmail = email.trim();
    if (!normalizedEmail) nextErrors.email = "Vui lòng nhập email.";
    else if (emailRef.current?.validity.typeMismatch) nextErrors.email = "Email chưa đúng định dạng.";
    if (!password) nextErrors.password = "Vui lòng nhập mật khẩu.";
    setFieldErrors(nextErrors);
    if (nextErrors.email || nextErrors.password) {
      (nextErrors.email ? emailRef : passwordRef).current?.focus();
      return;
    }
    setLoading(true);

    try {
      const data = await adminLogin(normalizedEmail, password);

      const role = operationsRole(data.user.role);
      if (!role) {
        setError("Tài khoản không có quyền truy cập trang quản trị");
        return;
      }

      await withSessionLock(role, async () => persistAuthSession(data.tokens, role));
      window.location.assign(operationsHref(role, operationsHome(role)));
    } catch (err: unknown) {
      if (err instanceof ApiRequestError && err.status === 401) {
        setError("Email hoặc mật khẩu không đúng.");
      } else if (err instanceof ApiRequestError && err.status === 403) {
        setError("Tài khoản không thể đăng nhập. Vui lòng liên hệ quản trị viên.");
      } else if (err instanceof ApiRequestError && err.status === 429) {
        setError("Bạn đã thử đăng nhập quá nhiều lần. Vui lòng thử lại sau.");
      } else if (err instanceof ApiRequestError && err.status === 400) {
        setError("Thông tin đăng nhập chưa hợp lệ. Vui lòng kiểm tra email và mật khẩu.");
      } else {
        setError("Không thể đăng nhập lúc này. Vui lòng thử lại sau.");
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="login-page">
      <div className="login-card card">
        <div className="login-brand">
          <span className="login-logo">
            <SoccerBall size={24} weight="fill" />
          </span>
          <strong>Điểm Đến Thể Thao</strong>
        </div>
        <h1 className="login-heading">Đăng nhập</h1>
        <p className="login-sub">Dành cho nhân viên DHQ</p>

        <form className="login-form" onSubmit={handleSubmit} noValidate>
          <div className="login-field">
            <label htmlFor="email" className="login-label">
              Email
            </label>
            <input
              id="email"
              ref={emailRef}
              type="email"
              className="admin-input"
              placeholder="name@dhq.vn"
              autoComplete="email"
              required
              value={email}
              aria-invalid={Boolean(fieldErrors.email)}
              aria-describedby={fieldErrors.email ? "login-email-error" : undefined}
              onChange={(e) => { setEmail(e.target.value); setFieldErrors((current) => ({ ...current, email: undefined })); setError(null); }}
              disabled={loading}
            />
            {fieldErrors.email && <span id="login-email-error" className="login-field-error" role="alert">{fieldErrors.email}</span>}
          </div>

          <div className="login-field">
            <label htmlFor="password" className="login-label">
              Mật khẩu
            </label>
            <div className="login-password">
              <input
                id="password"
                ref={passwordRef}
                type={passwordVisible ? "text" : "password"}
                className="admin-input"
                placeholder="••••••••"
                autoComplete="current-password"
                required
                value={password}
                aria-invalid={Boolean(fieldErrors.password)}
                aria-describedby={fieldErrors.password ? "login-password-error" : undefined}
                onChange={(e) => { setPassword(e.target.value); setFieldErrors((current) => ({ ...current, password: undefined })); setError(null); }}
                disabled={loading}
              />
              <button type="button" className="login-password-toggle" aria-label={passwordVisible ? "Ẩn mật khẩu" : "Hiện mật khẩu"} onClick={() => setPasswordVisible((visible) => !visible)}>
                {passwordVisible ? <EyeSlash size={20} /> : <Eye size={20} />}
              </button>
            </div>
            {fieldErrors.password && <span id="login-password-error" className="login-field-error" role="alert">{fieldErrors.password}</span>}
          </div>

          {error && (
            <p className="login-error" role="alert">
              {error}
            </p>
          )}

          <button
            type="submit"
            className="admin-btn login-submit"
            disabled={loading}
          >
            {loading ? "Đang đăng nhập..." : "Đăng nhập"}
          </button>
        </form>
        {activeRoles.length > 0 && (
          <nav className="login-sessions" aria-label="Phiên đang đăng nhập">
            <p>Phiên đang đăng nhập</p>
            {activeRoles.map((role) => (
              <a key={role} className="admin-btn secondary" href={operationsHref(role, operationsHome(role))}>
                {operationsRoleLabels[role]}
              </a>
            ))}
          </nav>
        )}
      </div>

      <style>{`
        .login-page {
          display: flex;
          align-items: center;
          justify-content: center;
          min-height: 100dvh;
          padding: 24px;
          background: var(--admin-bg);
        }

        .login-card {
          width: 100%;
          max-width: 420px;
          padding: 32px;
        }

        .login-brand {
          display: flex;
          align-items: center;
          gap: 10px;
          margin-bottom: 24px;
          font-weight: 900;
          font-size: 18px;
          text-transform: uppercase;
          letter-spacing: 0;
          color: var(--admin-text);
        }

        .login-logo {
          display: grid;
          width: 40px;
          height: 40px;
          place-items: center;
          border-radius: var(--admin-radius-md);
          background: var(--admin-accent);
          color: #ffffff;
          flex: 0 0 40px;
        }

        .login-heading {
          margin: 0 0 6px;
          font-family: var(--font-display), Arial, sans-serif;
          font-size: 28px;
          line-height: 1.1;
          text-transform: uppercase;
          color: var(--admin-text);
        }

        .login-sub {
          margin: 0 0 20px;
          color: var(--admin-muted);
          font-size: 14px;
        }

        .login-form {
          display: grid;
          gap: 14px;
        }

        .login-field {
          display: grid;
          gap: 6px;
        }

        .login-label {
          font-size: 13px;
          font-weight: 750;
          color: var(--admin-text);
          text-transform: uppercase;
          letter-spacing: 0.02em;
        }

        .login-password {
          position: relative;
        }

        .login-password input {
          width: 100%;
          padding-right: 48px;
        }

        .login-password-toggle {
          position: absolute;
          right: 4px;
          top: 50%;
          transform: translateY(-50%);
          display: grid;
          width: 38px;
          height: 38px;
          place-items: center;
          border: 0;
          border-radius: 8px;
          background: transparent;
          color: var(--admin-muted);
        }

        .login-password-toggle:hover {
          background: var(--admin-accent-soft);
          color: var(--admin-accent);
        }

        .login-field-error {
          font-size: 13px;
          color: #b91c1c;
        }

        .login-field input[aria-invalid="true"] {
          border-color: #dc2626;
        }

        .login-field input[aria-invalid="true"]:focus {
          outline-color: #dc2626;
        }

        .login-error {
          margin: 0;
          padding: 10px 14px;
          border-radius: var(--admin-radius-sm);
          background: rgba(220, 38, 38, 0.1);
          color: var(--admin-danger);
          font-size: 14px;
          font-weight: 700;
        }

        .login-submit {
          width: 100%;
          margin-top: 4px;
          min-height: 46px;
          font-size: 15px;
        }

        .login-submit:disabled {
          opacity: 0.65;
          cursor: not-allowed;
        }

        .login-sessions {
          display: grid;
          gap: 8px;
          margin-top: 24px;
        }

        .login-sessions p {
          margin: 0;
          color: var(--admin-muted);
          font-size: 14px;
        }
      `}</style>
    </div>
  );
}
