"use client";

import { useRouter } from "next/navigation";
import { GuardianBadge } from "@/components/GuardianBadge";
import { LivingBusinessNetwork } from "@/components/LivingBusinessNetwork";
import { SectionErrorBoundary } from "@/components/SectionErrorBoundary";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

export default function ExperienceGuardianPage() {
  const router = useRouter();
  const { overview, visualSnapshot, setFocusMode } = useExperienceSession();

  const budget = overview?.llm_budget;
  const timeline = overview?.timeline ?? [];

  return (
    <div className="space-y-6">
      {/* Guardian Core Header */}
      <section className="flex flex-wrap items-center justify-between gap-4 rounded-3xl border border-[#DBEAFE] bg-white p-5 shadow-xs">
        <div className="flex items-center gap-4">
          <GuardianBadge state={visualSnapshot.guardianState} />
          <div>
            <h2 className="text-base font-bold text-[#0B1739]">AI Guardian — Bảo vệ tự hành</h2>
            <p className="mt-0.5 text-xs text-[#64748B]">
              {budget?.exhausted
                ? budget.friendly_notice_vi ??
                  "Phân tích AI nâng cao đang tạm giới hạn; bộ giám sát xác định vẫn tiếp tục theo dõi."
                : "Đang quan sát dòng dữ liệu thực tế giữa khách hàng, đơn hàng, thanh toán và kho hàng."}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => setFocusMode(true)}
          className="rounded-xl bg-[#0B1739] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1E293B]"
        >
          Mở Focus Mode
        </button>
      </section>

      {/* Living Business Network */}
      <SectionErrorBoundary title="Living Business Network">
        <LivingBusinessNetwork
          snapshot={visualSnapshot}
          onSelectAnomaly={(a) =>
            router.push(`/experience/incidents/${encodeURIComponent(a.id)}`)
          }
        />
      </SectionErrorBoundary>

      {/* Recent AI Activity (clean, grouped) */}
      <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
        <h3 className="text-sm font-bold text-[#0B1739]">
          Hoạt động AI Guardian gần đây ({timeline.length})
        </h3>
        {timeline.length === 0 ? (
          <p className="mt-3 text-xs text-[#64748B]">
            Chưa có hoạt động điều tra nào trong phiên hiện tại.
          </p>
        ) : (
          <ol className="mt-3 space-y-2.5 border-l-2 border-[#DBEAFE] pl-4">
            {timeline.slice(0, 12).map((item) => (
              <li key={item.id} className="text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-[#0B1739]">{item.label_vi}</span>
                  <span className="shrink-0 text-[10px] text-[#64748B]">
                    {new Date(item.timestamp).toLocaleTimeString("vi-VN")}
                  </span>
                </div>
                {item.detail_vi && <p className="mt-0.5 text-[#475569]">{item.detail_vi}</p>}
              </li>
            ))}
          </ol>
        )}
      </section>

      {/* Collapsible Technical AI Diagnostics */}
      <details className="rounded-2xl border border-[#E2E8F0] bg-white p-4 text-xs">
        <summary className="cursor-pointer font-bold text-[#334155]">
          Thông số kỹ thuật mô hình &amp; ngân sách LLM (dành cho kỹ sư &amp; giám khảo)
        </summary>
        <div className="mt-3 grid gap-3 sm:grid-cols-3 text-[#475569]">
          <div>
            <strong>Chế độ mô hình:</strong> {overview?.guardian.model_mode ?? "—"} (
            {overview?.guardian.model_name ?? "—"})
          </div>
          <div>
            <strong>Lượt gọi LLM:</strong>{" "}
            {budget ? `${budget.calls_used ?? 0}/${budget.budget_calls ?? 0}` : "—"}
          </div>
          <div>
            <strong>Token đã dùng:</strong>{" "}
            {budget
              ? `${(budget.tokens_used ?? 0).toLocaleString("vi-VN")}/${(budget.budget_tokens ?? 0).toLocaleString("vi-VN")}`
              : "—"}
          </div>
        </div>
      </details>
    </div>
  );
}
