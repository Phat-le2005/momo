import type { ReactNode } from "react";
import { ExperienceShell } from "@/components/experience/ExperienceShell";
import { ExperienceSessionProvider } from "@/providers/ExperienceSessionProvider";

export default function ExperienceLayout({ children }: { children: ReactNode }) {
  return (
    <ExperienceSessionProvider>
      <ExperienceShell>{children}</ExperienceShell>
    </ExperienceSessionProvider>
  );
}
