"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { ExperienceShell } from "@/components/experience/ExperienceShell";
import { ExperienceSessionProvider } from "@/providers/ExperienceSessionProvider";

export default function ExperienceLayout({ children }: { children: ReactNode }) {
  const platform = usePathname() === "/experience/operations";

  return (
    <ExperienceSessionProvider active={!platform}>
      <ExperienceShell platform={platform}>{children}</ExperienceShell>
    </ExperienceSessionProvider>
  );
}
