"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { BusinessCharts } from "@/components/BusinessCharts";
import { SectionErrorBoundary } from "@/components/SectionErrorBoundary";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

export default function ExperienceMonitoringPage() {
  const router = useRouter();
  const { sessionToken, overview, timeWindow, setTimeWindow } = useExperienceSession();

  return (
    <div className="space-y-6">


      <section
        aria-label="Tình trạng nguồn dữ liệu"
        className="fr-panel fr-panel-pad text-sm"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="fr-section-heading">Nguồn dữ liệu giám sát</h2>
          <Link href="/experience/guardian" className="fr-link">Mở Guardian</Link>
        </div>
        {overview?.caro_available && (
          <Link href="/experience/business/caro?view=health" className="mt-2 inline-block font-semibold text-[#A50064]">
            Cửa sổ nghiệp vụ MiniStore
          </Link>
        )}
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
          <div className="rounded-2xl bg-[#F8FAFC] p-3.5">
            <p className="text-[#64748B]">Kết nối cửa hàng</p>
            <p className="mt-1 font-bold text-[#0B1739]">
              {overview?.guardian.connectivity_status ?? "Đang kiểm tra"}
            </p>
          </div>
          <div className="rounded-2xl bg-[#F8FAFC] p-3.5">
            <p className="text-[#64748B]">Monitor &amp; Supervisor Worker</p>
            <p className="mt-1 font-bold text-[#0B1739]">
              {overview ? (overview.guardian.worker_healthy ? "Đang hoạt động" : "Chưa xác nhận hoạt động") : "Đang đọc trạng thái"}
            </p>
          </div>
          <div className="rounded-2xl bg-[#F8FAFC] p-3.5">
            <p className="text-[#64748B]">Lần quét thành công gần nhất</p>
            <p className="mt-1 font-mono font-semibold text-[#0B1739]">
              {overview?.freshness_meta?.last_successful_scan_at
                ? new Date(overview.freshness_meta.last_successful_scan_at).toLocaleTimeString(
                    "vi-VN",
                  )
                : "Chưa có dữ liệu"}
            </p>
          </div>
        </div>
      </section>

      <SectionErrorBoundary title="Biểu đồ giám sát vận hành">
        <BusinessCharts
          sessionToken={sessionToken}
          overview={overview}
          timeWindow={timeWindow}
          onChangeWindow={setTimeWindow}
          onSelectIncidentId={(id) =>
            router.push(`/experience/incidents/${encodeURIComponent(id)}`)
          }
        />
      </SectionErrorBoundary>
    </div>
  );
}
