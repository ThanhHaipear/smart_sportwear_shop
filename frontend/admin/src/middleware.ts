import { NextRequest, NextResponse } from "next/server";
import { canOpenOperationsPage, operationsHome, operationsHref, operationsRoles, operationsRoute, operationsSessionRole } from "@/modules/auth/operations";
import {
  ACCESS_COOKIE_MAX_AGE, LEGACY_ACCESS_COOKIE, LEGACY_REFRESH_COOKIE,
  OPERATIONS_ROLE_HEADER, REFRESH_COOKIE_MAX_AGE, operationsSessionCookies,
} from "@/modules/auth/session";

export function middleware(request: NextRequest) {
  const { role, pathname } = operationsRoute(request.nextUrl.pathname);
  const destination = request.nextUrl.clone();
  const headers = new Headers(request.headers);
  headers.delete(OPERATIONS_ROLE_HEADER);

  if (role) {
    const names = operationsSessionCookies(role);
    const token = request.cookies.get(names.access)?.value;
    if (pathname !== "/login" && operationsSessionRole(token, 5_000) === role) {
      if (canOpenOperationsPage(role, pathname)) {
        headers.set(OPERATIONS_ROLE_HEADER, role);
        destination.pathname = pathname;
        return NextResponse.rewrite(destination, { request: { headers } });
      }
      destination.pathname = operationsHref(role, operationsHome(role));
    } else if (pathname !== "/login" && request.cookies.get(names.refresh)?.value && canOpenOperationsPage(role, pathname)) {
      // Rotation is coordinated in the browser, including across tabs. An expired
      // server-rendered navigation can resume the original URL after renewal.
      destination.pathname = "/login";
      destination.search = "";
      destination.searchParams.set("resume", request.nextUrl.pathname + request.nextUrl.search);
      return NextResponse.redirect(destination, 303);
    } else {
      destination.pathname = "/login";
    }
    destination.search = "";
    return NextResponse.redirect(destination);
  }

  const activeRoles = operationsRoles.filter((candidate) => {
    const names = operationsSessionCookies(candidate);
    return operationsSessionRole(request.cookies.get(names.access)?.value) === candidate || Boolean(request.cookies.get(names.refresh)?.value);
  });
  const legacyAccess = request.cookies.get(LEGACY_ACCESS_COOKIE)?.value;
  const legacyRole = operationsSessionRole(legacyAccess);
  const migrateLegacy = legacyRole && legacyAccess && !activeRoles.includes(legacyRole);
  if (migrateLegacy) activeRoles.push(legacyRole);

  if (pathname === "/login" && !legacyAccess) {
    return NextResponse.next({ request: { headers } });
  }

  const eligibleRoles = activeRoles.filter((candidate) => canOpenOperationsPage(candidate, pathname));
  if (pathname === "/login") {
    destination.pathname = "/login";
  } else if (eligibleRoles.length === 1) {
    destination.pathname = operationsHref(eligibleRoles[0], pathname);
  } else if (activeRoles.length === 1) {
    destination.pathname = operationsHref(activeRoles[0], operationsHome(activeRoles[0]));
    destination.search = "";
  } else {
    destination.pathname = "/login";
    destination.search = "";
  }

  const response = NextResponse.redirect(destination);
  if (migrateLegacy) {
    const names = operationsSessionCookies(legacyRole);
    const options = { path: "/", sameSite: "lax" as const, secure: request.nextUrl.protocol === "https:" };
    response.cookies.set(names.access, legacyAccess, { ...options, maxAge: ACCESS_COOKIE_MAX_AGE });
    const refresh = request.cookies.get(LEGACY_REFRESH_COOKIE)?.value;
    if (refresh) response.cookies.set(names.refresh, refresh, { ...options, maxAge: REFRESH_COOKIE_MAX_AGE });
  }
  if (legacyAccess) {
    response.cookies.delete(LEGACY_ACCESS_COOKIE);
    response.cookies.delete(LEGACY_REFRESH_COOKIE);
    response.cookies.delete("sss_user_role");
  }
  return response;
}

export const config = {
  // Keep public assets and the Next image optimizer available without a session.
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\..*).*)"]
};
