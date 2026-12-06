import { NextRequest, NextResponse } from "next/server";
import { ACCESS_TOKEN_COOKIE } from "@/modules/auth/session";
import { canOpenOperationsPage, operationsHome, operationsSessionRole } from "@/modules/auth/operations";

export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const role = operationsSessionRole(request.cookies.get(ACCESS_TOKEN_COOKIE)?.value);
  if (pathname === "/login" && !role) return NextResponse.next();
  if (role && pathname !== "/login" && canOpenOperationsPage(role, pathname)) return NextResponse.next();

  const destination = request.nextUrl.clone();
  destination.pathname = role ? operationsHome(role) : "/login";
  destination.search = "";
  return NextResponse.redirect(destination);
}

export const config = {
  // Authentication applies to application routes only. Public assets must stay
  // reachable without cookies because Next's image optimizer fetches local
  // images (for example /logo.png) from the server without the browser session.
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\..*).*)"]
};
