"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useContext, type ComponentProps, type ReactNode } from "react";
import { operationsHref, operationsRoute, type OperationsRole } from "@/modules/auth/operations";

const OperationsRoleContext = createContext<OperationsRole | null>(null);

export function OperationsNavigation({ role, children }: { role: OperationsRole | null; children: ReactNode }) {
  return <OperationsRoleContext value={role}>{children}</OperationsRoleContext>;
}

export function useOperationsHref() {
  const role = useContext(OperationsRoleContext);
  return (href: string) => operationsHref(role, href);
}

export function useOperationsRole() {
  return useContext(OperationsRoleContext);
}

export function useOperationsPathname() {
  return operationsRoute(usePathname()).pathname;
}

export default function OperationsLink(props: Omit<ComponentProps<typeof Link>, "href"> & { href: string }) {
  const href = useOperationsHref();
  return <Link {...props} href={href(props.href)} />;
}
