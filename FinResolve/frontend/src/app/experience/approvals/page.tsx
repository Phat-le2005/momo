"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { listExperienceIncidents, type BusinessIncident } from "@/lib/experience-api";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

export default function ExperienceApprovalsPage() {
  const state = useExperienceSession();
  return <Approvals key={JSON.stringify([state.sessionToken, state.worldEpoch])} state={state} />;
}

function Approvals({ state }: { state: ReturnType<typeof useExperienceSession> }) {
  const { sessionToken, overview, isReadOnlyPreview, error, refreshNow } = state;
  const [riskIncidents, setRiskIncidents] = useState<BusinessIncident[] | null>(null);
  const [incidentError, setIncidentError] = useState(false);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    if (!sessionToken) return;
    const controller = new AbortController();
    listExperienceIncidents(
      sessionToken,
      { page: 1, page_size: 20, status_filter: "NEEDS_USER", grouped: false },
      controller.signal,
    )
      .then((res) => {
        if (!controller.signal.aborted) {
          setRiskIncidents(res.items);
          setIncidentError(false);
        }
      })
      .catch(() => { if (!controller.signal.aborted) setIncidentError(true); });
    return () => controller.abort();
  }, [sessionToken, refresh]);

  const approvals = overview?.approvals ?? [];

  return (
    <div className="space-y-6">
      <section className="rounded-3xl border border-[#FDE68A] bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-bold text-[#0B1739]">
              Đề xuất đang chờ bạn phê duyệt{overview ? " · Đang hiển thị " + approvals.length : ""}
            </h2>
            <p className="mt-0.5 text-xs text-[#64748B]">
              Mọi hành động rủi ro tài chính đều đi qua Policy Engine, xác thực chữ ký và kiểm
              chứng độc lập.
            </p>
          </div>
          <Link href="/risks" className="text-xs font-semibold text-[#2563EB] hover:underline">
            Xem ma trận rủi ro →
          </Link>
        </div>

        <div className="mt-2 flex gap-3">
          <button type="button" className="text-xs font-semibold text-blue-700" onClick={() => {
            void refreshNow();
            setRefresh(value => value + 1);
          }}>Tải lại phê duyệt và sự cố</button>
        </div>
        {error && <p role="alert" className="mt-2 text-xs text-rose-700">
          Chưa đọc lại được đề xuất. {overview && "Đang hiển thị lần đọc trước."}
        </p>}
        {!overview ? (!error && <p role="status">Đang tải đề xuất…</p>) : approvals.length === 0 ? (
          <div className="mt-4 rounded-2xl border border-dashed border-[#CBD5E1] bg-[#F8FAFC] p-6 text-center text-xs text-[#64748B]">
            Hiện không có đề xuất hành động nào đang chờ phê duyệt trong phiên này.
          </div>
        ) : (
          <ul className="mt-4 space-y-3">
            {approvals.map((p) => (
              <li
                key={p.proposal_id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#FDE68A] bg-[#FFFBEB]/60 p-4 text-xs"
              >
                <div>
                  <p className="font-bold text-[#92400E]">{p.action_type}</p>
                  <p className="mt-0.5 text-[#78350F]">
                    Mức rủi ro: <strong>{p.risk_level}</strong> · Trạng thái:{" "}
                    <strong>{p.status}</strong>
                  </p>
                </div>
                <Link
                  href={`/cases?case=${encodeURIComponent(p.case_id)}`}
                  className="rounded-xl bg-[#0B1739] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1E293B]"
                >
                  {isReadOnlyPreview ? "Xem hồ sơ chỉ đọc →" : "Xem bằng chứng và xem xét phê duyệt →"}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
        <h2 className="text-sm font-bold text-[#0B1739]">
          Sự cố cần quyết định hoặc hỗ trợ thủ công{riskIncidents ? " · Đang hiển thị " + riskIncidents.length : ""}
        </h2>
        {incidentError && <p role="alert" className="mt-2 text-xs text-rose-700">
          Chưa đọc được sự cố cần quyết định. {riskIncidents && "Đang hiển thị lần đọc trước."}
        </p>}
        {!riskIncidents ? (!incidentError && <p role="status">Đang tải sự cố…</p>) : riskIncidents.length === 0 ? (
          <p className="mt-3 text-xs text-[#64748B]">
            Không có sự cố nào đang cần quyết định thủ công.
          </p>
        ) : (
          <ul className="mt-3 space-y-2.5">
            {riskIncidents.map((inc) => (
              <li key={inc.incident_id}>
                <Link
                  href={`/experience/incidents/${encodeURIComponent(inc.incident_id)}`}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-3.5 hover:border-[#2563EB]"
                >
                  <div>
                    <p className="text-sm font-bold text-[#0B1739]">{inc.title_vi}</p>
                    <p className="mt-0.5 text-xs text-[#64748B]">
                      {inc.recommended_action.action_vi}
                    </p>
                  </div>
                  <span className="shrink-0 text-xs font-semibold text-[#2563EB]">
                    Mở hồ sơ →
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
