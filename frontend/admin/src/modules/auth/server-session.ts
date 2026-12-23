import { cookies, headers } from "next/headers";
import { operationsRole, operationsRoles, operationsSessionRole } from "./operations";
import { OPERATIONS_ROLE_HEADER, operationsSessionCookies } from "./session";

export async function getOperationsSession() {
  const role = operationsRole((await headers()).get(OPERATIONS_ROLE_HEADER));
  if (!role) return null;
  const accessToken = (await cookies()).get(operationsSessionCookies(role).access)?.value;
  return accessToken && operationsSessionRole(accessToken) === role ? { role, accessToken } : null;
}

export async function getActiveOperationsRoles() {
  const cookieStore = await cookies();
  return operationsRoles.filter((role) => {
    const names = operationsSessionCookies(role);
    return operationsSessionRole(cookieStore.get(names.access)?.value) === role || Boolean(cookieStore.get(names.refresh)?.value);
  });
}
