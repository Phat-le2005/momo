"use client";

import { useEffect, useState } from "react";
import {
  getExperienceGuardianImpact,
  type ExperienceGuardianImpactResponse,
} from "@/lib/experience-api";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

function formatDurationMs(ms: number | null): string {
  if (ms === null || !Number.isFinite(ms)) return "Chưa đủ mẫu";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(1)} giây`;
}

const vnd = new Intl.NumberFormat("vi-VN", { style: "currency", currency: "VND" });

function formatAmount(amount: number | null): string {
  return amount === null ? "Chưa rõ" : vnd.format(amount);
}

export default function ExperienceReportsPage() {
  const session = useExperienceSession();
  return <Reports key={JSON.stringify([session.sessionToken, session.worldEpoch])} session={session} />;
}

function Reports({ session }: { session: ReturnType<typeof useExperienceSession> }) {
  const { sessionToken, overview, incidentSummary } = session;
  const [impact, setImpact] = useState<ExperienceGuardianImpactResponse | null>(null);
  const [impactError, setImpactError] = useState(false);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    if (!sessionToken) return;
    const controller = new AbortController();
    getExperienceGuardianImpact(sessionToken, controller.signal)
      .then(res => {
        if (!controller.signal.aborted) {
          setImpact(res);
          setImpactError(false);
        }
      })
      .catch(() => { if (!controller.signal.aborted) setImpactError(true); });
    return () => controller.abort();
  }, [sessionToken, overview?.updated_at, refresh]);

  const byCategory = incidentSummary?.counts.by_category ?? {};
  const catEntries = Object.entries(byCategory);

  return (
    <div className="space-y-6">
      <section className="fr-panel fr-panel-pad">
        <h2 className="text-base font-bold text-[#0B1739]">
          Báo cáo hiệu quả bảo vệ AI Guardian (Dữ liệu xác định trong phiên)
        </h2>
        <p className="mt-1 text-xs text-[#64748B]">
          Mọi chỉ số được tính trực tiếp từ bảng kiểm toán thực tế. Không quy đổi tổng giá trị giao
          dịch thành số tiền tiết kiệm nếu chưa có bằng chứng định lượng.
        </p>

        {impactError && <p role="alert" className="mt-3 flex flex-wrap items-center gap-3 text-sm text-red-800">
          {impact ? "Chưa đọc lại được báo cáo. Đang hiển thị lần đọc trước." : "Chưa đọc được báo cáo."}
          <button type="button" className="fr-button" onClick={() => setRefresh(n => n + 1)}>Đọc lại báo cáo</button>
        </p>}
        {!impact && !impactError && <p role="status" className="fr-explainer mt-3">Đang đọc báo cáo trong phiên…</p>}
        <dl className="fr-panel fr-facts mt-5">
          {[
            { label: "Sự cố đã phát hiện", val: impact?.counts.detected ?? "—" },
            { label: "Đã kiểm chứng phục hồi", val: impact?.counts.verified_recovered ?? "—" },
            { label: "Chuyển nhân viên hỗ trợ", val: impact?.counts.escalated_to_human ?? "—" },
            {
              label: "Thời gian phục hồi trung vị",
              val: formatDurationMs(impact?.resolution_latency_ms.median_ms ?? null),
            },
          ].map((k) => (
            <div key={k.label}><dt>{k.label}</dt><dd>{k.val}</dd></div>
          ))}
        </dl>

        <div className="mt-4 grid gap-4 sm:grid-cols-2 text-xs">
          <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4">
            <p className="text-[#64748B]">Lệnh chưa xác định kết quả (Uncertainty Guard)</p>
            <p className="mt-1 tabular-nums text-lg font-bold text-[#DC2626]">
              {impact?.counts.uncertain_outcome ?? "—"} lệnh
            </p>
          </div>
          <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4">
            <p className="text-[#64748B]">Hành động bị Policy Engine chặn</p>
            <p className="mt-1 tabular-nums text-lg font-bold text-[#0B1739]">
              {impact?.counts.policy_denied_actions ?? "—"} hành động
            </p>
          </div>
        </div>

        {impact?.commerce && (
          <dl className="mt-4 grid gap-4 text-sm sm:grid-cols-3" aria-label="Ảnh hưởng MiniStore">
            <div><dt>Đơn bị ảnh hưởng</dt><dd>{impact.commerce.unique_affected_orders}</dd></div>
            <div><dt>Thanh toán bị ảnh hưởng</dt><dd>{impact.commerce.unique_affected_payments}</dd></div>
            <div><dt>Đơn đã xác minh đồng bộ qua lệnh</dt><dd>{impact.commerce.unique_command_verified_orders}</dd></div>
          </dl>
        )}
        {impact?.commerce && (
          <>
            <dl className="mt-4 grid gap-4 text-sm sm:grid-cols-3" aria-label="Giá trị giao dịch liên quan">
              <div><dt>Giá trị thanh toán đã xác minh</dt><dd>{formatAmount(impact.commerce.transaction_values.verified_vnd)}</dd></div>
              <div><dt>Giá trị thanh toán chưa xác minh</dt><dd>{formatAmount(impact.commerce.transaction_values.unverified_vnd)}</dd></div>
              <div><dt>Thanh toán chưa rõ giá trị</dt><dd>{impact.commerce.transaction_values.unknown_value_payment_count}</dd></div>
              <div>
                <dt>Từ lúc ghi nhận đến phân loại đầu tiên</dt>
                <dd>{formatDurationMs(impact.commerce.first_decision_latency_ms.median_ms)} ({impact.commerce.first_decision_latency_ms.samples} mẫu)</dd>
              </div>
              <div><dt>Việc đã quá hạn</dt><dd>{impact.commerce.work_overdue}</dd></div>
              <div><dt>Việc đến hạn trong 1 giờ</dt><dd>{impact.commerce.work_due_within_hour}</dd></div>
            </dl>
            <details className="mt-4 rounded-2xl border p-3 text-sm">
              <summary>Lượt đọc và sử dụng mô hình đã ghi nhận</summary>
              <dl className="mt-2 grid gap-2 sm:grid-cols-3">
                <div><dt>Đọc logic</dt><dd>{impact.commerce.resources.logical_reads ?? "Chưa rõ"}</dd></div>
                <div><dt>Đọc vật lý</dt><dd>{impact.commerce.resources.physical_reads ?? "Chưa rõ"}</dd></div>
                <div><dt>Lượt COUNT</dt><dd>{impact.commerce.resources.count_attempts ?? "Chưa rõ"}</dd></div>
                <div><dt>Lượt GENERATE</dt><dd>{impact.commerce.resources.generate_attempts ?? "Chưa rõ"}</dd></div>
                <div><dt>Token GENERATE</dt><dd>{impact.commerce.resources.generate_usage_tokens ?? "Chưa rõ"}</dd></div>
              </dl>
            </details>
          </>
        )}
        {impact?.metadata.statistical_note && (
          <p className="mt-4 text-[11px] text-[#64748B]">{impact.metadata.statistical_note}</p>
        )}
      </section>

      <section className="fr-panel fr-panel-pad">
        <h3 className="text-sm font-bold text-[#0B1739]">Phân bố sự cố theo nhóm nghiệp vụ</h3>
        {catEntries.length === 0 ? (
          <p className="mt-3 text-xs text-[#64748B]">{incidentSummary ? "Chưa có sự cố nào được ghi nhận trong phiên." : "Chưa đọc được phân bố sự cố."}</p>
        ) : (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-[#E2E8F0] text-[10px] uppercase text-[#64748B]">
                  <th className="py-2">Nhóm nghiệp vụ</th>
                  <th className="py-2 text-right">Đang hoạt động</th>
                  <th className="py-2 text-right">Tổng ghi nhận</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F1F5F9]">
                {catEntries.map(([cat, stats]) => (
                  <tr key={cat}>
                    <td className="py-2 font-semibold text-[#0B1739]">{cat}</td>
                    <td className="py-2 text-right tabular-nums text-[#B45309]">{stats.active}</td>
                    <td className="py-2 text-right tabular-nums font-bold text-[#0B1739]">
                      {stats.total}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
