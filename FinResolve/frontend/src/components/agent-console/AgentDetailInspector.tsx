"use client";

import { useState } from "react";
import { PolicyDecisionTrace, selectPolicyTrace } from "@/components/PolicyDecisionTrace";
import {
  type AgentRunDetail,
  type StepNode,
  type TraceEventEnvelope,
} from "@/lib/agent-console-api";

interface AgentDetailInspectorProps {
  runDetail: AgentRunDetail | null;
  selectedStep: StepNode | null;
  selectedEvent: TraceEventEnvelope | null;
  activeTab: "inspector" | "technical_json" | "evidence" | "tools";
  onTabChange: (tab: "inspector" | "technical_json" | "evidence" | "tools") => void;
}

export function AgentDetailInspector({
  runDetail,
  selectedStep,
  selectedEvent,
  activeTab,
  onTabChange,
}: AgentDetailInspectorProps) {
  const [copied, setCopied] = useState(false);

  if (!runDetail) {
    return (
      <div className="flex h-full items-center justify-center rounded-xl border border-[#E2E8F0] bg-white p-6 text-center text-xs text-[#94A3B8]">
        Chọn một lượt chạy để xem chi tiết bằng chứng, policy và verification.
      </div>
    );
  }

  const { summary, proposal, approval, command_execution, verification, evidence_items, tool_calls, redacted_technical_json } = runDetail;
  const anchor = runDetail.events.find((event) => event.run_id === runDetail.run_id && event.case_id === summary.case_id);
  const policyTrace = anchor && selectPolicyTrace(
    runDetail.events.filter((event) => event.session_id === anchor.session_id &&
      event.case_id === anchor.case_id && event.run_id === anchor.run_id && event.world_epoch === anchor.world_epoch)
      .map((event) => ({ kind: event.kind, payload: event.metadata })),
    anchor.run_id,
    anchor.world_epoch,
  );

  const handleCopyJson = () => {
    navigator.clipboard.writeText(JSON.stringify(redacted_technical_json, null, 2));
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="flex h-full flex-col rounded-xl border border-[#E2E8F0] bg-white shadow-2xs">
      {/* Inspector Tabs Header */}
      <div className="border-b border-[#E2E8F0] px-3 pt-3">
        <div className="flex items-center justify-between pb-2">
          <h2 className="text-xs font-bold uppercase tracking-wider text-[#0F172A]">
            Khung chi tiết & Kiểm chứng
          </h2>
          <span className="font-mono text-[11px] text-[#2563EB]">
            {runDetail.run_id}
          </span>
        </div>

        {/* Tab Buttons */}
        <div className="flex flex-wrap gap-1">
          {[
            { id: "inspector", label: "Tổng quan & Quyết định" },
            { id: "evidence", label: `Bằng chứng (${evidence_items.length})` },
            { id: "tools", label: `Công cụ (${tool_calls.length})` },
            { id: "technical_json", label: "JSON kỹ thuật" },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => onTabChange(tab.id as typeof activeTab)}
              className={`border-b-2 px-2.5 py-1.5 text-xs font-medium transition-colors ${
                activeTab === tab.id
                  ? "border-[#2563EB] text-[#2563EB]"
                  : "border-transparent text-[#64748B] hover:text-[#0F172A]"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Tab Contents Area */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {/* TAB 1: INSPECTOR */}
        {activeTab === "inspector" && (
          <div className="space-y-4 text-xs">
            {/* Active Highlight Step / Event info if selected */}
            {selectedStep && (
              <div className="rounded-lg border border-[#BFDBFE] bg-[#EFF6FF] p-3 text-[#1D4ED8]">
                <div className="flex items-center justify-between">
                  <span className="font-bold">
                    Giai đoạn #{selectedStep.step_index}: {selectedStep.title_vi}
                  </span>
                  <span className="text-[11px] font-semibold">
                    {selectedStep.status_label_vi}
                  </span>
                </div>
                <p className="mt-1 text-xs text-[#1E40AF] leading-relaxed">
                  {selectedStep.summary_vi || selectedStep.description_vi}
                </p>
                {selectedStep.is_current_halt && (
                  <p className="mt-1.5 font-bold text-red-600">
                    ⚠️ Luồng xử lý đang tạm dừng hoặc kết thúc tại bước này.
                  </p>
                )}
              </div>
            )}

            {selectedEvent && (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <div className="flex items-center justify-between text-slate-700">
                  <span className="font-bold">
                    Sự kiện #{selectedEvent.seq}: {selectedEvent.title_vi}
                  </span>
                  <span className="font-mono text-[11px]">
                    {selectedEvent.actor_role}
                  </span>
                </div>
                {selectedEvent.decision_summary && (
                  <p className="mt-1 text-slate-600">
                    {selectedEvent.decision_summary}
                  </p>
                )}
              </div>
            )}

            {/* Decision Summary Card */}
            <div className="rounded-xl border border-[#E2E8F0] p-3.5 bg-white">
              <h3 className="text-xs font-bold text-[#0F172A]">
                Tóm tắt quyết định của Agent (Decision Summary)
              </h3>
              <p className="mt-1.5 leading-relaxed text-[#334155]">
                {summary.decision_summary_vi ||
                  "Chưa có tóm tắt quyết định được ghi nhận cho lượt chạy này."}
              </p>
            </div>

            {policyTrace && <PolicyDecisionTrace {...policyTrace}/>}

            {/* Read-Back Verification Card */}
            <div className="rounded-xl border border-[#E2E8F0] p-3.5 bg-white">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-bold text-[#0F172A]">
                  Xác minh hậu điều kiện (Verifier Read-Back)
                </h3>
                {verification ? (
                  <span
                    className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                      verification.verdict === "PASSED" && summary.status === "VERIFIED"
                        ? "bg-green-100 text-green-800"
                        : verification.verdict === "STILL_INCONSISTENT"
                        ? "bg-orange-100 text-orange-800"
                        : "bg-slate-100 text-slate-800"
                    }`}
                  >
                    {verification.verdict}
                  </span>
                ) : (
                  <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-500">
                    CHƯA CÓ VERIFICATION
                  </span>
                )}
              </div>

              {verification ? (
                <div className="mt-2 space-y-1.5">
                  <p className="text-[#64748B]">
                    Thời điểm kiểm chứng: {new Date(verification.checked_at).toLocaleTimeString("vi-VN")}
                  </p>
                  <div className="rounded bg-[#F8FAFC] p-2 font-mono text-[11px] text-[#334155]">
                    <pre className="overflow-x-auto whitespace-pre-wrap">
                      {JSON.stringify(verification.postconditions, null, 2)}
                    </pre>
                  </div>
                </div>
              ) : (
                <p className="mt-2 text-[#94A3B8]">
                  Chưa ghi nhận bản đọc lại độc lập từ Verifier. Kết quả không được hiển thị là hoàn tất thành công.
                </p>
              )}
              {verification && summary.status !== "VERIFIED" && <p className="mt-2 text-amber-800">Bản kiểm chứng lịch sử này chưa xác nhận trạng thái hiện tại của lượt chạy.</p>}
            </div>

            {/* Policy & Approval Section */}
            <div className="rounded-xl border border-[#E2E8F0] p-3.5 bg-white">
              <h3 className="text-xs font-bold text-[#0F172A]">
                Chính sách & Phê duyệt (Policy Evaluation)
              </h3>
              {proposal ? (
                <div className="mt-2 space-y-2">
                  <div className="flex items-center justify-between">
                    <span>Hành động đề xuất: <strong>{proposal.action_type}</strong></span>
                    <span className="rounded bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-700 border border-amber-200">
                      Rủi ro: {proposal.risk_level}
                    </span>
                  </div>
                  <p className="text-[#64748B]">Trạng thái: <strong>{proposal.status}</strong></p>
                  {approval && (
                    <div className="rounded bg-slate-50 p-2 text-[11px]">
                      <p>Người duyệt: {approval.approver_role}</p>
                      <p>Quyết định: {approval.decision}</p>
                      <p>Chính sách: {approval.policy_version}</p>
                    </div>
                  )}
                </div>
              ) : (
                <p className="mt-2 text-[#94A3B8]">
                  Chưa phát sinh đề xuất hành động cần qua cổng Policy.
                </p>
              )}
            </div>

            {/* Execution Section */}
            <div className="rounded-xl border border-[#E2E8F0] p-3.5 bg-white">
              <h3 className="text-xs font-bold text-[#0F172A]">
                Lệnh ghi nghiệp vụ (Execution Command)
              </h3>
              {command_execution ? (
                <div className="mt-2 space-y-1.5 font-mono text-[11px]">
                  <p className="text-[#334155]">
                    Lệnh: <strong>{command_execution.command || "ACTION_EXECUTE"}</strong>
                  </p>
                  <p className="text-[#64748B]">Trạng thái: {command_execution.state}</p>
                  {command_execution.execution_certainty && (
                    <p className="text-[#64748B]">
                      Độ chắc chắn thực thi: {command_execution.execution_certainty}
                    </p>
                  )}
                </div>
              ) : (
                <p className="mt-2 text-[#94A3B8]">
                  Không gửi lệnh ghi nào sang hệ thống nguồn trong lượt chạy này.
                </p>
              )}
            </div>
          </div>
        )}

        {/* TAB 2: EVIDENCE */}
        {activeTab === "evidence" && (
          <div className="space-y-3 text-xs">
            {evidence_items.length === 0 ? (
              <p className="p-6 text-center text-[#94A3B8]">Chưa có bằng chứng nào được ghi nhận.</p>
            ) : (
              evidence_items.map((ev) => (
                <div key={ev.id} className="rounded-xl border border-[#E2E8F0] p-3 bg-white">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-bold text-[#2563EB]">{ev.id}</span>
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                        ev.kind === "OBSERVED_FACT"
                          ? "bg-green-50 text-green-700 border border-green-200"
                          : "bg-slate-100 text-slate-700"
                      }`}
                    >
                      {ev.kind}
                    </span>
                  </div>
                  <p className="mt-1 text-[#64748B]">Nguồn: {ev.source} ({ev.source_ref})</p>
                  <div className="mt-2 rounded bg-[#F8FAFC] p-2 font-mono text-[11px]">
                    <pre className="overflow-x-auto whitespace-pre-wrap">
                      {JSON.stringify(ev.payload, null, 2)}
                    </pre>
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {/* TAB 3: TOOLS */}
        {activeTab === "tools" && (
          <div className="space-y-3 text-xs">
            {tool_calls.length === 0 ? (
              <p className="p-6 text-center text-[#94A3B8]">Chưa có lệnh gọi công cụ nào trong lượt này.</p>
            ) : (
              tool_calls.map((t, i) => (
                <div key={i} className="rounded-xl border border-[#E2E8F0] p-3 bg-white">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-bold text-[#0F172A]">
                      #{t.step}: {t.tool_name}
                    </span>
                    <span className="rounded bg-blue-50 px-2 py-0.5 text-[10px] font-bold text-blue-700 border border-blue-200">
                      {t.status}
                    </span>
                  </div>
                  <div className="mt-2 grid grid-cols-1 md:grid-cols-2 gap-2 font-mono text-[11px]">
                    <div className="rounded bg-slate-50 p-2">
                      <p className="font-sans font-bold text-slate-700 mb-1">Tham số (Args):</p>
                      <pre className="overflow-x-auto whitespace-pre-wrap">{JSON.stringify(t.arguments, null, 2)}</pre>
                    </div>
                    <div className="rounded bg-slate-50 p-2">
                      <p className="font-sans font-bold text-slate-700 mb-1">Kết quả (Result):</p>
                      <pre className="overflow-x-auto whitespace-pre-wrap">{JSON.stringify(t.result, null, 2)}</pre>
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {/* TAB 4: TECHNICAL JSON */}
        {activeTab === "technical_json" && (
          <div className="space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold text-[#64748B]">
                Payload đã kiểm duyệt (Server-Side Redacted)
              </span>
              <button
                type="button"
                onClick={handleCopyJson}
                className="rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1 text-xs font-medium text-[#334155] hover:bg-[#F8FAFC]"
              >
                {copied ? "✓ Đã sao chép" : "Sao chép JSON"}
              </button>
            </div>

            <div className="rounded-xl border border-[#CBD5E1] bg-[#0F172A] p-3 text-slate-200 font-mono text-[11px]">
              <pre className="overflow-x-auto whitespace-pre-wrap">
                {JSON.stringify(redacted_technical_json, null, 2)}
              </pre>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
