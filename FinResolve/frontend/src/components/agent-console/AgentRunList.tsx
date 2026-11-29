"use client";

import {
  formatRunDuration,
  formatVietnamTime,
  resolveRunStatusBadge,
  type AgentRunSummary,
} from "@/lib/agent-console-api";

interface AgentRunListProps {
  runs: AgentRunSummary[];
  totalRuns: number;
  selectedRunId: string | null;
  statusFilter: string;
  searchTerm: string;
  onSelectRun: (runId: string) => void;
  onStatusFilterChange: (status: string) => void;
  onSearchChange: (search: string) => void;
}

const STATUS_OPTIONS = [
  { value: "QUEUED", label: "Chờ worker" },
  { value: "WAITING_EVIDENCE", label: "Chờ bằng chứng" },
  { value: "CANCELLED", label: "Đã hủy" },
  { value: "ALL", label: "Tất cả" },
  { value: "RUNNING", label: "Đang chạy" },
  { value: "VERIFIED", label: "Đã xác minh" },
  { value: "WAITING_APPROVAL", label: "Chờ duyệt" },
  { value: "BLOCKED", label: "Bị chặn" },
  { value: "FAILED", label: "Lỗi" },
  { value: "STILL_INCONSISTENT", label: "Còn bất nhất" },
  { value: "UNKNOWN", label: "Chưa xác minh" },
];

export function AgentRunList({
  runs,
  totalRuns,
  selectedRunId,
  statusFilter,
  searchTerm,
  onSelectRun,
  onStatusFilterChange,
  onSearchChange,
}: AgentRunListProps) {
  return (
    <div className="flex h-full flex-col rounded-xl border border-[#E2E8F0] bg-white shadow-2xs">
      {/* Sidebar Header */}
      <div className="border-b border-[#E2E8F0] p-3">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-bold uppercase tracking-wider text-[#0F172A]">
            Danh sách lượt chạy ({totalRuns})
          </h2>
          <span className="text-[11px] text-[#94A3B8]">
            {runs.length} hiển thị
          </span>
        </div>

        {/* Search Input */}
        <div className="mt-2.5">
          <input
            type="text"
            value={searchTerm}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Tìm theo Run/Job/Case/Đơn..."
            className="w-full rounded-lg border border-[#CBD5E1] bg-[#F8FAFC] px-3 py-1.5 text-xs text-[#0F172A] placeholder-[#94A3B8] focus:border-[#2563EB] focus:bg-white focus:outline-hidden"
          />
        </div>

        {/* Status Filter Chips */}
        <div className="mt-2.5 flex flex-wrap gap-1">
          {STATUS_OPTIONS.map((opt) => {
            const active = statusFilter === opt.value;
            return (
              <button
                key={opt.value}
                type="button"
                onClick={() => onStatusFilterChange(opt.value)}
                className={`rounded-md px-2 py-0.5 text-[11px] font-medium transition-colors ${
                  active
                    ? "bg-[#2563EB] text-white"
                    : "bg-[#F1F5F9] text-[#64748B] hover:bg-[#E2E8F0]"
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Runs Scrollable List */}
      <div className="flex-1 overflow-y-auto p-2 space-y-2">
        {runs.length === 0 ? (
          <div className="p-6 text-center text-xs text-[#94A3B8]">
            Không tìm thấy lượt chạy nào phù hợp với bộ lọc.
          </div>
        ) : (
          runs.map((r) => {
            const isSelected = selectedRunId === r.run_id;
            const badge = resolveRunStatusBadge(r.status);

            return (
              <button
                key={r.run_id}
                type="button"
                onClick={() => onSelectRun(r.run_id)}
                className={`w-full rounded-xl border p-3 text-left transition-all ${
                  isSelected
                    ? "border-[#2563EB] bg-[#EFF6FF] shadow-xs ring-1 ring-[#2563EB]"
                    : "border-[#E2E8F0] bg-white hover:border-[#CBD5E1] hover:bg-[#F8FAFC]"
                }`}
              >
                {/* Header: Run ID & Status Badge */}
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono text-xs font-bold text-[#0F172A]">
                      {r.run_id}
                    </span>
                    {r.trace_completeness === "PARTIAL" && (
                      <span className="rounded bg-amber-50 px-1 py-0.2 text-[9px] font-bold text-amber-700 border border-amber-200">
                        Trace một phần
                      </span>
                    )}
                  </div>
                  <span
                    className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-bold ${badge.badgeCls}`}
                  >
                    <span className={`h-1.5 w-1.5 rounded-full ${badge.dotCls}`} />
                    {badge.label}
                  </span>
                </div>

                {/* Trigger Summary / Case Goal */}
                <p className="mt-1.5 line-clamp-2 text-xs font-medium text-[#334155]">
                  {r.trigger_summary_vi}
                </p>

                {/* Meta details footer */}
                <div className="mt-2.5 flex flex-wrap items-center justify-between text-[11px] text-[#64748B]">
                  <span>{r.started_at ? "Bắt đầu: " : "Tạo: "}{formatVietnamTime(r.started_at || r.created_at)}</span>
                  <span>Thời lượng: {formatRunDuration(r.duration_ms)}</span>
                </div>

                <div className="mt-1 flex items-center justify-between text-[11px] text-[#94A3B8]">
                  <span>{r.tools_called_count} tool calls · {r.evidence_count} bằng chứng</span>
                  <span className="font-mono text-[10px] text-slate-500">
                    {r.model_mode}
                  </span>
                </div>
              </button>
            );
          })
        )}
      </div>
    </div>
  );
}
