import { operationsRoute, operationsSessionRole, type OperationsRole } from "./operations";

export const LEGACY_ACCESS_COOKIE = "sss_access_token";
export const LEGACY_REFRESH_COOKIE = "sss_refresh_token";
export const OPERATIONS_ROLE_HEADER = "x-dhq-operations-role";
export const ACCESS_COOKIE_MAX_AGE = 60 * 60 * 24 * 7;
export const REFRESH_COOKIE_MAX_AGE = 60 * 60 * 24 * 30;

export interface AuthTokens {
  accessToken: string;
  refreshToken: string;
}

export function operationsSessionCookies(role: OperationsRole) {
  const scope = role.toLowerCase();
  return { access: `dhq_admin_${scope}_access`, refresh: `dhq_admin_${scope}_refresh` };
}

function setCookie(name: string, value: string, maxAge: number) {
  const secure = window.location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `${name}=${encodeURIComponent(value)}; Max-Age=${maxAge}; Path=/; SameSite=Lax${secure}`;
}

function readCookie(name: string): string | undefined {
  const cookie = document.cookie.split("; ").find((part) => part.startsWith(`${name}=`));
  return cookie === undefined ? undefined : decodeURIComponent(cookie.slice(name.length + 1));
}

export function persistAuthSession(tokens: AuthTokens, role: OperationsRole): void {
  if (operationsSessionRole(tokens.accessToken) !== role) {
    throw new Error("Phiên đăng nhập không hợp lệ. Vui lòng thử lại.");
  }
  const names = operationsSessionCookies(role);
  setCookie(names.access, tokens.accessToken, ACCESS_COOKIE_MAX_AGE);
  setCookie(names.refresh, tokens.refreshToken, REFRESH_COOKIE_MAX_AGE);
}

export function clearAuthSession(role: OperationsRole): void {
  const names = operationsSessionCookies(role);
  setCookie(names.access, "", 0);
  setCookie(names.refresh, "", 0);
}

export function getBrowserSession(role?: OperationsRole | null): AuthTokens | null {
  if (typeof window === "undefined") return null;
  role ??= operationsRoute(window.location.pathname).role;
  if (!role) return null;
  const names = operationsSessionCookies(role);
  const accessToken = readCookie(names.access) ?? "";
  const refreshToken = readCookie(names.refresh) ?? "";
  return accessToken || refreshToken ? { accessToken, refreshToken } : null;
}
