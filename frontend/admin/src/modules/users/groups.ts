export const accountGroups = [
  { slug: "admin", label: "Quản trị viên", roles: ["ADMIN"] },
  { slug: "staff", label: "Nhân viên", roles: ["SALES_STAFF", "WAREHOUSE_STAFF"] },
  { slug: "customers", label: "Khách hàng", roles: ["CUSTOMER"] },
] as const;
