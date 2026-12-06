import { apiRequestEnvelope } from "@/modules/api/client";
import { adminEndpoints } from "@/modules/api/endpoints";
import type { AdminUserResponse } from "@/modules/users/types";

export async function listAdminUsers(roles: readonly string[]) {
  const byRole = await Promise.all(roles.map(async (role) => {
    const users: AdminUserResponse[] = [];
    const limit = 100;
    for (let page = 1; ; page++) {
      const response = await apiRequestEnvelope<AdminUserResponse[]>(adminEndpoints.users, {
        query: { role, page, limit },
        cache: "no-store",
      });
      users.push(...response.data);
      if (response.data.length < limit || page >= Number(response.meta?.totalPages ?? Infinity)) break;
    }
    return users;
  }));
  return byRole.flat();
}
