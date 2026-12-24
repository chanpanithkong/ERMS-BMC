"use client";

import React from "react";
import { usePathname } from "next/navigation";
import { PortalShell } from "@/components/portal-shell";

export default function PortalLayout({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  return path === "/portal/login" || path === "/portal/activate" ? <>{children}</> : <PortalShell>{children}</PortalShell>;
}
