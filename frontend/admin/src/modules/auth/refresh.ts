import { ApiRequestError, buildApiUrl } from "@/modules/api/common";
import { operationsRoute, operationsSessionRole, type OperationsRole } from "./operations";
import { clearAuthSession, getBrowserSession, persistAuthSession, type AuthTokens } from "./session";

const REFRESH_MARGIN_MS = 60_000;
const pending = new Map<OperationsRole, Promise<AuthTokens | null>>();

export async function withSessionLock<T>(role: OperationsRole, action: () => Promise<T>): Promise<T> {
  // Refresh tokens rotate on use. Coordinate all tabs on the admin origin.
  if (navigator.locks) return navigator.locks.request(`dhq-admin-session-${role}`, action);
  return action();
}

export function ensureOperationsSession(
  role = operationsRoute(window.location.pathname).role,
  rejectedAccessToken?: string,
): Promise<AuthTokens | null> {
  if (!role) return Promise.resolve(null);
  const current = getBrowserSession(role);
  if (current && current.accessToken !== rejectedAccessToken &&
      operationsSessionRole(current.accessToken, REFRESH_MARGIN_MS) === role) return Promise.resolve(current);

  const existing = pending.get(role);
  if (existing) return existing;

  const request = withSessionLock(role, async () => {
    // Another tab may have rotated the token while this tab waited for the lock.
    const session = getBrowserSession(role);
    if (!session) return null;
    if (session.accessToken !== rejectedAccessToken &&
        operationsSessionRole(session.accessToken, REFRESH_MARGIN_MS) === role) return session;
    if (!session.refreshToken) {
      if (session.accessToken !== rejectedAccessToken && operationsSessionRole(session.accessToken) === role) return session;
      clearAuthSession(role);
      return null;
    }

    const response = await fetch(buildApiUrl("/api/v1/auth/refresh"), {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      credentials: "include",
      cache: "no-store",
      signal: AbortSignal.timeout(15_000),
      body: JSON.stringify({ refreshToken: session.refreshToken }),
    });
    const payload = await response.json().catch(() => null);
    // A login or logout may have replaced the cookies during the request.
    if (getBrowserSession(role)?.refreshToken !== session.refreshToken) return null;
    if (response.status === 401 || response.status === 403) {
      clearAuthSession(role);
      return null;
    }
    if (!response.ok) throw new ApiRequestError(response.status, response.statusText, payload);

    const data = payload?.data ?? payload;
    if (typeof data?.accessToken !== "string" || typeof data?.refreshToken !== "string") {
      throw new ApiRequestError(502, "Invalid refresh response", null);
    }
    if (operationsSessionRole(data.accessToken) !== role) {
      clearAuthSession(role);
      return null;
    }
    const tokens = { accessToken: data.accessToken, refreshToken: data.refreshToken };
    persistAuthSession(tokens, role);
    return tokens;
  });
  pending.set(role, request);
  void request.then(() => pending.delete(role), () => pending.delete(role));
  return request;
}
