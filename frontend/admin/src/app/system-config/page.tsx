import { AdminSystemCenterClient } from "@/components/system/AdminSystemCenterClient";
import { listAdminSettings } from "@/modules/settings/api";
import { SalesPrioritySettings } from "@/components/system/SalesPrioritySettings";
import { InventoryUnitSettings } from "@/components/system/InventoryUnitSettings";
import { SystemConfigSections } from "@/components/system/SystemConfigSections";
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
          <h1>Cấu hình</h1>
        </div>
      </section>

      <SystemConfigSections
        quantity={<InventoryUnitSettings />}
        priority={<SalesPrioritySettings initial={priorities.data ?? null} initialCandidates={candidates.data ?? null}
          initialSearchError={candidates.error ?? ""} />}
        settings={<AdminSystemCenterClient initialSettings={settings} />}
      />
    </main>
  );
}
