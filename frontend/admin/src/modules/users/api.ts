import { apiRequest, apiRequestEnvelope } from "@/modules/api/client";
import { adminEndpoints } from "@/modules/api/endpoints";
import type { AdminUserResponse } from "@/modules/users/types";

type CustomerLookup = Pick<AdminUserResponse, "id" | "fullName" | "email" | "phone">;

export function searchCustomers(keyword: string, page: number) {
  return apiRequestEnvelope<CustomerLookup[]>(adminEndpoints.customerLookup, {
    query: { keyword, page },
    cache: "no-store",
  });
}

export function getLookupCustomer(id: string) {
  return apiRequest<CustomerLookup>(`${adminEndpoints.customerLookup}/${id}`, { cache: "no-store" });
}

export async function getCustomerCount(): Promise<number | null> {
  try {
    const response = await apiRequestEnvelope<AdminUserResponse[]>(adminEndpoints.users, {
      query: { role: "CUSTOMER", page: 1, limit: 1 },
      cache: "no-store",
    });
    const total = response.meta?.total;
    return typeof total === "number" && Number.isSafeInteger(total) && total >= 0 ? total : null;
  } catch {
    return null;
  }
}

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
