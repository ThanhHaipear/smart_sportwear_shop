import { AdminSystemCenterClient } from "@/components/system/AdminSystemCenterClient";
import { listAdminSettings } from "@/modules/settings/api";
import { SalesPrioritySettings } from "@/components/system/SalesPrioritySettings";
import { apiRequest } from "@/modules/api/client";
import { adminEndpoints } from "@/modules/api/endpoints";
import type { PriorityConfiguration } from "@/modules/settings/sales-priorities";

export default async function SystemConfigPage() {
  const [settings, priorities] = await Promise.all([
    listAdminSettings(),
    apiRequest<PriorityConfiguration>(adminEndpoints.salesPriorities, { cache: "no-store" }).catch(() => null)
  ]);

  return (
    <main className="workspace">
      <section className="page-title">
        <div>
          <h1>Hệ thống</h1>
          <p>Quản lý các tham số vận hành trong bảng site_settings của schema V2.</p>
        </div>
      </section>

      <SalesPrioritySettings initial={priorities} />
      <AdminSystemCenterClient initialSettings={settings} />
    </main>
  );
}
