"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { getApiErrorMessage } from "@/lib/api-errors";
import { completeCustomerSignIn } from "@/modules/auth/complete-sign-in";
import { login } from "@/modules/auth/api";
import { GoogleSignInButton } from "@/modules/auth/components/GoogleSignInButton";

export function LoginPageClient({ nextPath = "/" }: { nextPath?: string }) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setLoading(true);
    setError(null);
    setMessage(null);
    try {
      const response = await login({ email, password });
      const destination = await completeCustomerSignIn(response.tokens, nextPath);
      setMessage(`Chào mừng ${response.user.fullName}, bạn đã đăng nhập thành công.`);
      router.push(destination);
    } catch (error) {
      setError(getApiErrorMessage(error, "Đăng nhập không thành công."));
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <form method="post" className="space-y-5" onSubmit={handleSubmit}>
        <div>
          <label htmlFor="login-email" className="mb-2 block text-[13px] font-semibold uppercase tracking-[0.04em] text-ivy-dark">Email</label>
          <input
            id="login-email"
            name="email"
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="Nhập email của bạn"
            className="h-12 w-full border border-ivy-hairline px-4 text-[15px] text-ivy-dark outline-none focus:border-ivy-dark"
          />
        </div>
        <div>
          <label htmlFor="login-password" className="mb-2 block text-[13px] font-semibold uppercase tracking-[0.04em] text-ivy-dark">Mật khẩu</label>
          <input
            id="login-password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="Nhập mật khẩu"
            className="h-12 w-full border border-ivy-hairline px-4 text-[15px] text-ivy-dark outline-none focus:border-ivy-dark"
          />
          <div className="mt-2 text-right">
            <Link id="quen-mat-khau" href="/quen-mat-khau" className="scroll-mt-32 text-[14px] text-ivy-dark underline">
              Quên mật khẩu?
            </Link>
          </div>
        </div>
        {error ? <p role="alert" className="text-[14px] text-[#C62127]">{error}</p> : null}
        {message ? <p role="status" className="text-[14px] text-[#257A4D]">{message}</p> : null}
        <button
          type="submit"
          disabled={loading}
          className="h-12 w-full rounded-tl-[20px] rounded-br-[20px] bg-ivy-dark px-6 text-[14px] font-semibold uppercase tracking-[0.05em] text-white disabled:opacity-60"
        >
          {loading ? "Đang đăng nhập..." : "Đăng nhập"}
        </button>
      </form>

      {process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID ? (
        <div className="mt-6">
          <div className="mb-4 flex items-center gap-4">
            <span className="h-px flex-1 bg-ivy-hairline" />
            <span className="text-[13px] uppercase tracking-[0.04em] text-ivy-text">Hoặc</span>
            <span className="h-px flex-1 bg-ivy-hairline" />
          </div>
          <GoogleSignInButton
            nextPath={nextPath}
            onError={(message) => {
              setError(message);
              setMessage(null);
            }}
            onSuccess={(fullName) => {
              setError(null);
              setMessage(`Chào mừng ${fullName}, bạn đã đăng nhập bằng Google.`);
            }}
          />
        </div>
      ) : null}

      <p className="mt-6 text-center text-[14px] text-ivy-text">
        Chưa có tài khoản?{" "}
        <Link href={nextPath === "/" ? "/dang-ky" : `/dang-ky?next=${encodeURIComponent(nextPath)}`} className="font-semibold text-ivy-dark underline">Đăng ký</Link>
      </p>
    </>
  );
}
