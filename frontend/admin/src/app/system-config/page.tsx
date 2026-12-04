import { AdminSystemCenterClient } from "@/components/system/AdminSystemCenterClient";
import { listAdminSettings } from "@/modules/settings/api";
import { SalesPrioritySettings } from "@/components/system/SalesPrioritySettings";
import { loadPriorityCandidates, loadPriorityConfiguration } from "./sales-priority-actions";

export default async function SystemConfigPage() {
  const [settings, priorities, candidates] = await Promise.all([
    listAdminSettings(),
    loadPriorityConfiguration(),
    loadPriorityCandidates({ keyword: "", page: 1 })
  ]);

  return (
    <main className="workspace">
      <section className="page-title">
        <div>
          <h1>Hệ thống</h1>
          <p>Quản lý các tham số vận hành trong bảng site_settings của schema V2.</p>
        </div>
      </section>

      <SalesPrioritySettings initial={priorities.data ?? null} initialCandidates={candidates.data ?? null}
        initialSearchError={candidates.error ?? ""} />
      <AdminSystemCenterClient initialSettings={settings} />
    </main>
  );
}
