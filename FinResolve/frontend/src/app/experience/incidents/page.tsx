"use client";

import { useRouter } from "next/navigation";
import { IncidentManagementWorkspace } from "@/components/IncidentManagementWorkspace";
import { SectionErrorBoundary } from "@/components/SectionErrorBoundary";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

export default function ExperienceIncidentsPage() {
  const router = useRouter();
  const { sessionToken, worldEpoch, incidentSummary } = useExperienceSession();

  const counts = incidentSummary?.counts;

  return (
    <div className="space-y-5">
      {/* Compact Truthful Incident KPI Strip */}
      <section aria-label="Thống kê nhanh sự cố" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {[
          { label: "Đang hoạt động", value: counts?.active ?? 0, tone: "text-[#0B1739]" },
          { label: "Cần bạn xử lý", value: counts?.needs_user ?? 0, tone: "text-[#B91C1C]" },
          { label: "Đang chờ điều tra", value: counts?.queued ?? 0, tone: "text-[#B45309]" },
          { label: "AI đang điều tra", value: counts?.ai_handling ?? 0, tone: "text-[#1D4ED8]" },
          {
            label: "Đã kiểm chứng phục hồi",
            value: counts?.verified_recovered ?? 0,
            tone: "text-[#047857]",
          },
        ].map((kpi) => (
          <div
            key={kpi.label}
            className="rounded-2xl border border-[#E2E8F0] bg-white px-4 py-3 shadow-xs"
          >
            <p className="text-[11px] font-medium text-[#64748B]">{kpi.label}</p>
            <p className={`mt-1 tabular-nums text-2xl font-bold ${kpi.tone}`}>{kpi.value}</p>
          </div>
        ))}
      </section>

      <SectionErrorBoundary title="Quản lý sự cố vận hành">
        <IncidentManagementWorkspace
          sessionToken={sessionToken}
          worldEpoch={worldEpoch}
          onSelectIncidentId={(id) =>
            router.push(`/experience/incidents/${encodeURIComponent(id)}`)
          }
        />
      </SectionErrorBoundary>
    </div>
  );
}
