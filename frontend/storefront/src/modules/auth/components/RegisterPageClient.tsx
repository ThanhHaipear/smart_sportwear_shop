"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { getApiErrorMessage } from "@/lib/api-errors";
import { completeCustomerSignIn } from "@/modules/auth/complete-sign-in";
import { register } from "@/modules/auth/api";

const labelClass = "mb-2 block text-[13px] font-semibold uppercase tracking-[0.04em] text-ivy-dark";
const fieldClass = "h-12 w-full border border-ivy-hairline px-4 text-[15px] text-ivy-dark outline-none focus:border-ivy-dark";

export function RegisterPageClient({ nextPath = "/tai-khoan" }: { nextPath?: string }) {
  const router = useRouter();
  const [form, setForm] = useState({ fullName: "", email: "", phone: "", password: "", confirmPassword: "" });
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setMessage(null);

    if (form.password !== form.confirmPassword) {
      setError("Mật khẩu xác nhận chưa khớp.");
      return;
    }

    setLoading(true);
    try {
      const response = await register({
        fullName: form.fullName.trim(),
        email: form.email,
        phone: form.phone.trim() || undefined,
        password: form.password,
      });
      const destination = await completeCustomerSignIn(response.tokens, nextPath);
      setMessage("Tài khoản đã được tạo thành công.");
      router.push(destination);
    } catch (error) {
      setError(getApiErrorMessage(error, "Đăng ký không thành công."));
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <form method="post" className="space-y-5" onSubmit={handleSubmit}>
        <div>
          <label htmlFor="register-name" className={labelClass}>Họ và tên</label>
          <input
            id="register-name"
            name="fullName"
            autoComplete="name"
            required
            maxLength={150}
            value={form.fullName}
            onChange={(event) => setForm({ ...form, fullName: event.target.value })}
            className={fieldClass}
          />
        </div>
        <div>
          <label htmlFor="register-email" className={labelClass}>Email</label>
          <input
            id="register-email"
            name="email"
            type="email"
            autoComplete="email"
            required
            value={form.email}
            onChange={(event) => setForm({ ...form, email: event.target.value })}
            className={fieldClass}
          />
        </div>
        <div>
          <label htmlFor="register-phone" className={labelClass}>Số điện thoại (không bắt buộc)</label>
          <input
            id="register-phone"
            name="phone"
            type="tel"
            autoComplete="tel"
            value={form.phone}
            onChange={(event) => setForm({ ...form, phone: event.target.value })}
            className={fieldClass}
          />
        </div>
        <div>
          <label htmlFor="register-password" className={labelClass}>Mật khẩu</label>
          <input
            id="register-password"
            name="password"
            type="password"
            autoComplete="new-password"
            aria-describedby="register-password-hint"
            required
            minLength={8}
            maxLength={72}
            pattern={String.raw`(?=.*[A-Za-z])(?=.*\d).{8,72}`}
            value={form.password}
            onChange={(event) => setForm({ ...form, password: event.target.value })}
            className={fieldClass}
          />
          <p id="register-password-hint" className="mt-2 text-[13px] text-ivy-text">Từ 8 đến 72 ký tự, có ít nhất một chữ cái và một chữ số.</p>
        </div>
        <div>
          <label htmlFor="register-confirm-password" className={labelClass}>Xác nhận mật khẩu</label>
          <input
            id="register-confirm-password"
            name="confirmPassword"
            type="password"
            autoComplete="new-password"
            required
            value={form.confirmPassword}
            onChange={(event) => setForm({ ...form, confirmPassword: event.target.value })}
            className={fieldClass}
          />
        </div>
        {error ? <p role="alert" className="text-[14px] text-[#C62127]">{error}</p> : null}
        {message ? <p role="status" className="text-[14px] text-[#257A4D]">{message}</p> : null}
        <button
          type="submit"
          disabled={loading}
          className="h-12 w-full rounded-tl-[20px] rounded-br-[20px] bg-ivy-dark px-6 text-[14px] font-semibold uppercase tracking-[0.05em] text-white disabled:opacity-60"
        >
          {loading ? "Đang tạo..." : "Tạo tài khoản"}
        </button>
      </form>

      <p className="mt-6 text-center text-[14px] text-ivy-text">
        Đã có tài khoản?{" "}
        <Link href={nextPath === "/tai-khoan" ? "/dang-nhap" : `/dang-nhap?next=${encodeURIComponent(nextPath)}`} className="font-semibold text-ivy-dark underline">Đăng nhập</Link>
      </p>
    </>
  );
}
