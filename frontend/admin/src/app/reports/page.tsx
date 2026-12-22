import { ReportsWorkspace } from "@/components/reports/ReportsWorkspace";
import {
  getCustomerReport,
  getOverviewReport,
  getProductReport,
  getRevenueReport
} from "@/modules/reports/api";

export default async function ReportsPage() {
  const [overview, revenue, customers, products] = await Promise.all([
    getOverviewReport(),
    getRevenueReport("MONTH"),
    getCustomerReport(),
    getProductReport()
  ]);

  return <ReportsWorkspace overview={overview} initialRevenue={revenue} initialCustomers={customers} initialProducts={products} />;
}
