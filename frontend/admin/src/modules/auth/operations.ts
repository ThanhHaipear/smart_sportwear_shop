export type OperationsRole = "ADMIN" | "SALES_STAFF" | "WAREHOUSE_STAFF";

export const operationsRoles: OperationsRole[] = ["ADMIN", "SALES_STAFF", "WAREHOUSE_STAFF"];

export const operationsRoleLabels: Record<OperationsRole, string> = {
  ADMIN: "Quản trị viên",
  SALES_STAFF: "Nhân viên đơn hàng",
  WAREHOUSE_STAFF: "Nhân viên kho",
};

const routePrefixes: Record<OperationsRole, string> = {
  ADMIN: "/quan-tri",
  SALES_STAFF: "/nhan-vien-don-hang",
  WAREHOUSE_STAFF: "/nhan-vien-kho",
};

export function operationsRoute(pathname: string) {
  const prefix = `/${pathname.split("/")[1]}`;
  const role = operationsRoles.find((candidate) => routePrefixes[candidate] === prefix) ?? null;
  return { role, pathname: role ? pathname.slice(prefix.length) || "/" : pathname };
}

export function operationsHref(role: OperationsRole | null, href: string) {
  if (!role) return href;
  return routePrefixes[role] + href.replace(/^\/(?=$|[?#])/, "");
}

export function operationsRole(value: unknown): OperationsRole | null {
  if (value === "ADMIN" || value === "SALES_STAFF" || value === "WAREHOUSE_STAFF") return value;
  return null;
}

export function operationsSessionRole(token: string | undefined, minimumValidityMs = 0): OperationsRole | null {
  if (!token) return null;
  try {
    const [header, body, signature] = token.split(".");
    if (!header || !body || !signature) return null;
    const base64 = body.replace(/-/g, "+").replace(/_/g, "/");
    const payload = JSON.parse(atob(base64.padEnd(Math.ceil(base64.length / 4) * 4, "=")));
    return payload.type === "access" && typeof payload.exp === "number" && payload.exp * 1000 > Date.now() + minimumValidityMs
      ? operationsRole(payload.role)
      : null;
  } catch {
    return null;
  }
}

export function operationsHome(role: OperationsRole) {
  if (role === "WAREHOUSE_STAFF") return "/inventory";
  if (role === "SALES_STAFF") return "/orders";
  return "/";
}

export function canOpenOperationsPage(role: OperationsRole | null, path: string): boolean {
  if (role === "ADMIN") return true;
  if (role === "SALES_STAFF") return path === "/orders" || path === "/customer-lookup";
  if (role !== "WAREHOUSE_STAFF") return false;
  return path === "/orders" || path === "/inventory" || path === "/orders/packing-slip-batch"
    || /^\/orders\/[a-f0-9-]{36}\/packing-slip$/i.test(path)
    || /^\/inventory\/documents\/[a-f0-9-]{36}\/print$/i.test(path);
}
