"use client";

import type { AgentConsoleOverviewResponse } from "@/lib/agent-console-api";

interface AgentConsoleTopBarProps {
  overview: AgentConsoleOverviewResponse | null;
  loading: boolean;
  isPaused: boolean;
  isReplayMode: boolean;
  onTogglePause: () => void;
  onRefresh: () => void;
  onEnterReplay: () => void;
  onExitReplay: () => void;
}

export function AgentConsoleTopBar({
  overview,
  loading,
  isPaused,
  isReplayMode,
  onTogglePause,
  onRefresh,
  onEnterReplay,
  onExitReplay,
}: AgentConsoleTopBarProps) {
  const connStatus = overview?.connectivity_status || "DISCONNECTED";
  const isConnected = connStatus === "CONNECTED";
  const isReadOnly = overview?.workspace_role === "READ_ONLY_PREVIEW";

  const modelMode = overview?.configured_model_mode || "DEMO_RULES";
  const isLlm = modelMode === "LLM_API";
  const modelProvider = overview?.configured_provider || "DEMO_RULES";
  const modelName = overview?.configured_model_name || "deterministic-rules";

  return (
    <header className="border-b border-[#E2E8F0] bg-white px-4 py-3 shadow-2xs">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        {/* Title & Core Meta Badges */}
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-2">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#2563EB] text-xs font-bold text-white shadow-xs">
              AC
            </span>
            <h1 className="text-base font-bold text-[#0F172A]">
              Agent Console
            </h1>
          </div>

          <span className="text-slate-300">|</span>

          {/* Source Mode Badge */}
          <div className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-2 py-0.5 text-xs font-medium text-[#475569]">
            <span className="h-1.5 w-1.5 rounded-full bg-[#10B981]" />
            <span>Nguồn: <strong>MOCK Sandbox</strong></span>
          </div>

          {/* Model Inference Mode Badge */}
          <div
            className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium ${
              isLlm
                ? "border-[#BFDBFE] bg-[#EFF6FF] text-[#1D4ED8]"
                : "border-[#CBD5E1] bg-[#F8FAFC] text-[#475569]"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                isLlm ? "bg-[#3B82F6]" : "bg-[#94A3B8]"
              }`}
            />
            {isLlm ? (
              <span>
                Cấu hình: <strong>LLM API</strong> ({modelProvider}:{modelName})
              </span>
            ) : (
              <span>
                Cấu hình: <strong>DEMO_RULES</strong> · Mode đã chạy xem theo run
              </span>
            )}
          </div>

          {/* Connectivity Status Badge */}
          <div
            className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium ${
              isConnected
                ? "border-[#A7F3D0] bg-[#ECFDF5] text-[#047857]"
                : isReadOnly
                ? "border-[#FDE68A] bg-[#FFFBEB] text-[#B45309]"
                : "border-[#FECACA] bg-[#FEF2F2] text-[#B91C1C]"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                isConnected
                  ? "bg-[#10B981]"
                  : isReadOnly
                  ? "bg-[#F59E0B]"
                  : "bg-[#EF4444]"
              }`}
            />
            <span>
              {isConnected
                ? "Kết nối nguồn: OK"
                : isReadOnly
                ? "Chế độ chỉ xem"
                : "Mất kết nối nguồn"}
            </span>
          </div>

          {/* Session & Epoch */}
          {overview && (
            <div className="hidden rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-[#64748B] sm:inline-block">
              {overview.session_id.slice(0, 14)}... · Epoch #{overview.world_epoch}
            </div>
          )}
        </div>

        {/* Action Controls */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Pause / Live Poll Toggle */}
          <button
            type="button"
            onClick={onTogglePause}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
              isPaused
                ? "border-[#FDE68A] bg-[#FFFBEB] text-[#B45309] hover:bg-[#FEF3C7]"
                : "border-[#A7F3D0] bg-[#ECFDF5] text-[#047857] hover:bg-[#D1FAE5]"
            }`}
            title={isPaused ? "Bấm để tiếp tục cập nhật trực tiếp" : "Bấm để tạm dừng cập nhật giao diện"}
          >
            <span
              className={`h-2 w-2 rounded-full ${
                isPaused ? "bg-[#F59E0B]" : "bg-[#10B981] animate-ping"
              }`}
            />
            <span>{isPaused ? "Đã tạm dừng cập nhật" : "Đang cập nhật trực tiếp"}</span>
          </button>

          {/* Read-Only Replay Toggle */}
          {isReplayMode ? (
            <button
              type="button"
              onClick={onExitReplay}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#3B82F6] bg-[#2563EB] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1D4ED8]"
            >
              <span>✕ Thoát Replay</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={onEnterReplay}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#CBD5E1] bg-white px-3 py-1.5 text-xs font-medium text-[#334155] hover:bg-[#F8FAFC]"
              title="Phát lại diễn biến lịch sử sự kiện từng bước (chỉ đọc)"
            >
              <span>▶ Xem Replay lịch sử</span>
            </button>
          )}

          {/* Refresh Button */}
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E2E8F0] bg-white px-3 py-1.5 text-xs font-medium text-[#475569] hover:bg-[#F8FAFC] disabled:opacity-50"
          >
            <span className={loading ? "animate-spin" : ""}>↻</span>
            <span>{loading ? "Đang tải..." : "Làm mới"}</span>
          </button>
        </div>
      </div>

      {/* D08 Outbox Backlog Warning Banner (if active) */}
      {overview?.d08_backlog_active && (
        <div className="mt-2.5 flex items-start gap-2.5 rounded-lg border border-[#FDE68A] bg-[#FFFBEB] p-2.5 text-xs text-[#B45309]">
          <span className="text-sm">⚠️</span>
          <div className="flex-1">
            <strong>Cảnh báo D08 Outbox Backlog:</strong> {overview.d08_backlog_note_vi}
          </div>
        </div>
      )}
    </header>
  );
}
