"use client";

import { useState } from "react";
import Link from "next/link";
import { getApiErrorMessage } from "@/lib/api-errors";
import { forgotPassword } from "@/modules/auth/api";

export function ForgotPasswordPageClient() {
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setLoading(true);
    setError(null);
    setSent(false);
    try {
      await forgotPassword(email.trim());
      setSent(true);
    } catch (error) {
      setError(getApiErrorMessage(error, "Không thể gửi yêu cầu đặt lại mật khẩu."));
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <form method="post" className="space-y-5" onSubmit={handleSubmit}>
        <div>
          <label htmlFor="recovery-email" className="mb-2 block text-[13px] font-semibold uppercase tracking-[0.04em] text-ivy-dark">Email</label>
          <input
            id="recovery-email"
            name="email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="Nhập email của bạn"
            className="h-12 w-full border border-ivy-hairline px-4 text-[15px] text-ivy-dark outline-none focus:border-ivy-dark"
          />
        </div>
        {error ? <p role="alert" className="text-[14px] text-[#C62127]">{error}</p> : null}
        {sent ? (
          <p role="status" className="text-[14px] leading-6 text-[#257A4D]">
            Nếu email này thuộc tài khoản đăng nhập bằng mật khẩu, bạn sẽ nhận được liên kết đặt lại mật khẩu. Hãy kiểm tra cả thư mục spam.
          </p>
        ) : null}
        <button
          type="submit"
          disabled={loading}
          className="h-12 w-full rounded-tl-[20px] rounded-br-[20px] bg-ivy-dark px-6 text-[14px] font-semibold uppercase tracking-[0.05em] text-white disabled:opacity-60"
        >
          {loading ? "Đang gửi..." : "Gửi liên kết đặt lại"}
        </button>
      </form>

      <p className="mt-6 text-center text-[14px]">
        <Link href="/dang-nhap" className="font-semibold text-ivy-dark underline">Quay lại đăng nhập</Link>
      </p>
    </>
  );
}
