"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { ExperienceShell } from "@/components/experience/ExperienceShell";
import { ExperienceSessionProvider } from "@/providers/ExperienceSessionProvider";

export default function ExperienceLayout({ children }: { children: ReactNode }) {
  // Operations uses platform access and has no guest experience session.
  const path = usePathname();
  if (path === "/experience/operations") return children;

  return (
    <ExperienceSessionProvider>
      <ExperienceShell>{children}</ExperienceShell>
    </ExperienceSessionProvider>
  );
}
