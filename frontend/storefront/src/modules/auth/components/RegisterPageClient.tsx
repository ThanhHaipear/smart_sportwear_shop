"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ApiError } from "@/lib/api";
import { completeCustomerSignIn } from "@/modules/auth/complete-sign-in";
import { register } from "@/modules/auth/api";

const labelClass = "mb-2 block text-[13px] font-semibold uppercase tracking-[0.04em] text-ivy-dark";
const fieldClass = "h-12 w-full border border-ivy-hairline px-4 text-[15px] text-ivy-dark outline-none focus:border-ivy-dark";
const fieldErrorClass = "mt-2 text-[13px] text-[#C62127]";
const initialForm = { fullName: "", email: "", phone: "", password: "", confirmPassword: "" };
type RegisterField = keyof typeof initialForm;
type FieldErrors = Partial<Record<RegisterField, string>>;

export function RegisterPageClient({ nextPath = "/tai-khoan" }: { nextPath?: string }) {
  const router = useRouter();
  const [form, setForm] = useState(initialForm);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const updateField = (field: RegisterField, value: string) => {
    setForm((current) => ({ ...current, [field]: value }));
    setFieldErrors((current) => ({ ...current, [field]: undefined,
      ...(field === "password" ? { confirmPassword: undefined } : {}) }));
    setError(null);
  };

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setMessage(null);
    const formElement = event.currentTarget;
    const fullName = form.fullName.trim();
    const email = form.email.trim();
    const phone = form.phone.trim();
    const emailInput = formElement.elements.namedItem("email") as HTMLInputElement;
    const errors: FieldErrors = {};

    if (!fullName) errors.fullName = "Vui lòng nhập họ và tên.";
    else if (fullName.length > 150) errors.fullName = "Họ và tên không được vượt quá 150 ký tự.";
    if (!email) errors.email = "Vui lòng nhập email.";
    else if (emailInput.validity.typeMismatch || email.length > 255) errors.email = "Email không hợp lệ. Vui lòng nhập đầy đủ địa chỉ email.";
    if (phone && !/^[0-9+\-() ]{8,20}$/.test(phone)) errors.phone = "Số điện thoại không hợp lệ (8–20 ký tự).";
    if (!form.password) errors.password = "Vui lòng nhập mật khẩu.";
    else if (!/^(?=.*[A-Za-z])(?=.*\d).{8,72}$/.test(form.password)) errors.password = "Mật khẩu phải từ 8 đến 72 ký tự, có ít nhất một chữ cái và một chữ số.";
    else if (new TextEncoder().encode(form.password).length > 72) errors.password = "Mật khẩu quá dài. Vui lòng sử dụng ít ký tự hơn.";
    if (!form.confirmPassword) errors.confirmPassword = "Vui lòng xác nhận mật khẩu.";
    else if (form.password !== form.confirmPassword) errors.confirmPassword = "Mật khẩu xác nhận chưa khớp.";
    setFieldErrors(errors);
    const firstInvalidField = Object.keys(errors)[0];
    if (firstInvalidField) {
      (formElement.elements.namedItem(firstInvalidField) as HTMLInputElement)?.focus();
      return;
    }

    setLoading(true);
    try {
      const response = await register({
        fullName,
        email,
        phone: phone || undefined,
        password: form.password,
      });
      const destination = await completeCustomerSignIn(response.tokens, nextPath);
      setMessage("Tài khoản đã được tạo thành công.");
      router.push(destination);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        setFieldErrors({ email: "Email này đã được sử dụng. Vui lòng nhập email khác hoặc đăng nhập." });
        emailInput.focus();
      } else if (error instanceof ApiError && (error.status === 400 || error.status === 422)) {
        setError("Thông tin đăng ký không hợp lệ. Vui lòng kiểm tra và thử lại.");
      } else if (error instanceof ApiError && error.status === 429) {
        setError("Bạn đã gửi quá nhiều yêu cầu. Vui lòng thử lại sau.");
      } else if (error instanceof ApiError && (error.status === 408 || error.status === 504)) {
        setError("Máy chủ phản hồi quá chậm. Vui lòng thử lại.");
      } else {
        setError("Đăng ký không thành công. Vui lòng thử lại.");
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <form method="post" className="space-y-5" onSubmit={handleSubmit} noValidate>
        <div>
          <label htmlFor="register-name" className={labelClass}>Họ và tên</label>
          <input
            id="register-name"
            name="fullName"
            autoComplete="name"
            required
            maxLength={150}
            aria-invalid={Boolean(fieldErrors.fullName)}
            aria-describedby={fieldErrors.fullName ? "register-name-error" : undefined}
            value={form.fullName}
            onChange={(event) => updateField("fullName", event.target.value)}
            className={fieldClass}
          />
          {fieldErrors.fullName ? <p id="register-name-error" role="alert" className={fieldErrorClass}>{fieldErrors.fullName}</p> : null}
        </div>
        <div>
          <label htmlFor="register-email" className={labelClass}>Email</label>
          <input
            id="register-email"
            name="email"
            type="email"
            autoComplete="email"
            required
            maxLength={255}
            aria-invalid={Boolean(fieldErrors.email)}
            aria-describedby={fieldErrors.email ? "register-email-error" : undefined}
            value={form.email}
            onChange={(event) => updateField("email", event.target.value)}
            className={fieldClass}
          />
          {fieldErrors.email ? <p id="register-email-error" role="alert" className={fieldErrorClass}>{fieldErrors.email}</p> : null}
        </div>
        <div>
          <label htmlFor="register-phone" className={labelClass}>Số điện thoại (không bắt buộc)</label>
          <input
            id="register-phone"
            name="phone"
            type="tel"
            autoComplete="tel"
            maxLength={20}
            aria-invalid={Boolean(fieldErrors.phone)}
            aria-describedby={fieldErrors.phone ? "register-phone-error" : undefined}
            value={form.phone}
            onChange={(event) => updateField("phone", event.target.value)}
            className={fieldClass}
          />
          {fieldErrors.phone ? <p id="register-phone-error" role="alert" className={fieldErrorClass}>{fieldErrors.phone}</p> : null}
        </div>
        <div>
          <label htmlFor="register-password" className={labelClass}>Mật khẩu</label>
          <input
            id="register-password"
            name="password"
            type="password"
            autoComplete="new-password"
            aria-invalid={Boolean(fieldErrors.password)}
            aria-describedby={fieldErrors.password ? "register-password-hint register-password-error" : "register-password-hint"}
            required
            minLength={8}
            maxLength={72}
            pattern={String.raw`(?=.*[A-Za-z])(?=.*\d).{8,72}`}
            value={form.password}
            onChange={(event) => updateField("password", event.target.value)}
            className={fieldClass}
          />
          <p id="register-password-hint" className="mt-2 text-[13px] text-ivy-text">Từ 8 đến 72 ký tự, có ít nhất một chữ cái và một chữ số.</p>
          {fieldErrors.password ? <p id="register-password-error" role="alert" className={fieldErrorClass}>{fieldErrors.password}</p> : null}
        </div>
        <div>
          <label htmlFor="register-confirm-password" className={labelClass}>Xác nhận mật khẩu</label>
          <input
            id="register-confirm-password"
            name="confirmPassword"
            type="password"
            autoComplete="new-password"
            required
            aria-invalid={Boolean(fieldErrors.confirmPassword)}
            aria-describedby={fieldErrors.confirmPassword ? "register-confirm-password-error" : undefined}
            value={form.confirmPassword}
            onChange={(event) => updateField("confirmPassword", event.target.value)}
            className={fieldClass}
          />
          {fieldErrors.confirmPassword ? <p id="register-confirm-password-error" role="alert" className={fieldErrorClass}>{fieldErrors.confirmPassword}</p> : null}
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
