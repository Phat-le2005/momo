"use client";

import { Panel, StatusPill } from "@/components/StatusPill";
import type { SupervisorActivityItem, SupervisorJobSummary } from "@/lib/api";

const ACTIVITY_KIND_BADGE: Record<string, { label: string; color: string }> = {
  EVENT_RECEIVED: { label: "Tiếp nhận sự kiện", color: "bg-amber-100 text-amber-900 border-amber-300" },
  CASE_CREATED: { label: "Tạo hồ sơ", color: "bg-slate-100 text-slate-800 border-slate-300" },
  JOB_QUEUED: { label: "Xếp hàng đợi", color: "bg-amber-100 text-amber-900 border-amber-300" },
  JOB_CLAIMED: { label: "Worker nhận việc", color: "bg-indigo-100 text-indigo-900 border-indigo-300" },
  INVESTIGATION_STARTED: { label: "Bắt đầu điều tra", color: "bg-indigo-100 text-indigo-900 border-indigo-300" },
  LLM_CALL_STARTED: { label: "Gọi LLM", color: "bg-violet-100 text-violet-900 border-violet-300" },
  LLM_CALL_SUCCEEDED: { label: "LLM phản hồi", color: "bg-emerald-100 text-emerald-900 border-emerald-300" },
  LLM_CALL_FAILED: { label: "LLM lỗi", color: "bg-rose-100 text-rose-900 border-rose-300" },
  BUDGET_EXHAUSTED: { label: "Hết ngân sách", color: "bg-rose-100 text-rose-900 border-rose-300" },
  TOOL_INVOKED: { label: "Gọi công cụ đọc", color: "bg-sky-100 text-sky-900 border-sky-300" },
  TOOL_RESULT_RECEIVED: { label: "Kết quả công cụ", color: "bg-sky-50 text-sky-900 border-sky-200" },
  PLAN_REVISED: { label: "Điều chỉnh kế hoạch", color: "bg-violet-50 text-violet-900 border-violet-200" },
  TASKFORCE_ACTIVATED: { label: "Taskforce", color: "bg-indigo-100 text-indigo-900 border-indigo-300" },
  RISK_EVALUATED: { label: "Đánh giá rủi ro", color: "bg-rose-100 text-rose-900 border-rose-300" },
  ACTION_PROPOSED: { label: "Đề xuất hành động", color: "bg-indigo-100 text-indigo-900 border-indigo-300" },
  WAITING_APPROVAL: { label: "Phê duyệt", color: "bg-amber-100 text-amber-900 border-amber-300" },
  ACTION_EXECUTED: { label: "Đã thực thi", color: "bg-emerald-100 text-emerald-900 border-emerald-300" },
  VERIFICATION_COMPLETED: { label: "Verifier kiểm chứng", color: "bg-emerald-100 text-emerald-900 border-emerald-300" },
  INVESTIGATION_COMPLETED: { label: "Hoàn tất", color: "bg-emerald-100 text-emerald-900 border-emerald-300" },
  INVESTIGATION_FAILED: { label: "Thất bại", color: "bg-rose-100 text-rose-900 border-rose-300" },
  JOB_CANCELLED: { label: "Đã hủy", color: "bg-slate-200 text-slate-800 border-slate-300" },
  WORKER_RECOVERED: { label: "Khôi phục worker", color: "bg-amber-100 text-amber-900 border-amber-300" },
  SUPERVISOR_STATE: { label: "Trạng thái AI", color: "bg-slate-100 text-slate-800 border-slate-300" },
};

function formatTimeVi(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString("vi-VN", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch {
    return iso;
  }
}

export function ActivityTimelinePanel({
  activities,
  activeJobs,
  busy,
  onCancelJob,
}: {
  activities: SupervisorActivityItem[];
  activeJobs: SupervisorJobSummary[];
  busy: boolean;
  onCancelJob: (jobId: string) => void;
}) {
  const inflight = activeJobs.filter(
    (j) => j.status === "QUEUED" || j.status === "RUNNING" || j.status === "CANCELLING",
  );

  return (
    <Panel
      title="Hoạt động Agent thời gian thực"
      subtitle="Sự kiện bền vững được ghi từng bước trực tiếp trong lúc Worker đang thực thi"
    >
      {inflight.length > 0 && (
        <div className="mb-3 space-y-2 rounded-xl border border-indigo-200 bg-indigo-50/50 p-3">
          <div className="text-xs font-bold text-indigo-950">
            Tác vụ đang trong hàng đợi / đang chạy ({inflight.length})
          </div>
          {inflight.map((job) => (
            <div
              key={job.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-200 bg-white px-2.5 py-2 text-xs"
            >
              <div>
                <span className="font-semibold text-slate-900">{job.job_type}</span>{" "}
                <span className="font-mono text-[11px] text-slate-500">({job.id})</span>
              </div>
              <div className="flex items-center gap-2">
                <StatusPill value={job.status} />
                {job.status !== "CANCELLING" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onCancelJob(job.id)}
                    className="rounded border border-rose-300 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-900 hover:bg-rose-100"
                  >
                    Hủy
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {activities.length === 0 ? (
        <p className="py-6 text-center text-sm text-slate-500">
          Chưa có hoạt động nào trong phiên này. Hãy chọn một thử thách để xem Worker tự động điều
          tra theo từng bước.
        </p>
      ) : (
        <ol className="relative max-h-[500px] space-y-2.5 overflow-y-auto pl-5 pr-1 before:absolute before:bottom-3 before:left-[7px] before:top-3 before:w-[2px] before:bg-gradient-to-b before:from-blue-400 before:via-slate-200 before:to-slate-100">
          {activities.map((act, idx) => {
            const badge = ACTIVITY_KIND_BADGE[act.kind] ?? {
              label: act.kind,
              color: "bg-slate-100 text-slate-800 border-slate-300",
            };
            const isNewest = idx === 0;
            const isLlmOk = act.kind === "LLM_CALL_SUCCEEDED";
            const isVerified =
              act.kind === "VERIFICATION_COMPLETED" || act.kind === "ACTION_EXECUTED";
            const isError =
              act.kind === "LLM_CALL_FAILED" ||
              act.kind === "INVESTIGATION_FAILED" ||
              act.kind === "BUDGET_EXHAUSTED";
            const dotClass = isError
              ? "bg-rose-500 text-rose-500"
              : isVerified || isLlmOk
                ? "bg-emerald-500 text-emerald-500"
                : act.kind === "LLM_CALL_STARTED"
                  ? "bg-violet-500 text-violet-500"
                  : "bg-blue-500 text-blue-500";
            return (
              <li
                key={act.id}
                className={`mc-activity-enter relative rounded-xl border p-3 text-xs transition-colors ${
                  isVerified
                    ? "border-emerald-200 bg-emerald-50/50"
                    : isLlmOk
                      ? "border-emerald-200/80 bg-white shadow-2xs"
                      : isError
                        ? "border-rose-200 bg-rose-50/50"
                        : "border-slate-200/90 bg-white hover:border-blue-200"
                }`}
              >
                <span
                  className={`absolute -left-[21px] top-3.5 h-3 w-3 rounded-full border-2 border-white shadow-2xs ${dotClass} ${
                    isNewest ? "mc-pulse-dot" : ""
                  }`}
                />
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-[11px] font-semibold text-slate-500">
                    #{act.seq} • {formatTimeVi(act.created_at)}
                  </span>
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${badge.color}`}
                  >
                    {badge.label}
                  </span>
                </div>
                <div className="mt-1 font-semibold text-slate-900">{act.title_vi}</div>
                {act.detail_vi && <div className="mt-0.5 text-slate-600">{act.detail_vi}</div>}
              </li>
            );
          })}
        </ol>
      )}
    </Panel>
  );
}
