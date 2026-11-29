"use client";

interface AgentReplayBarProps {
  isReplayMode: boolean;
  replayStep: number;
  totalSteps: number;
  isPlaying: boolean;
  onTogglePlay: () => void;
  onStepForward: () => void;
  onStepBackward: () => void;
  onSetStep: (step: number) => void;
  onExit: () => void;
}

export function AgentReplayBar({
  isReplayMode,
  replayStep,
  totalSteps,
  isPlaying,
  onTogglePlay,
  onStepForward,
  onStepBackward,
  onSetStep,
  onExit,
}: AgentReplayBarProps) {
  if (!isReplayMode) return null;

  return (
    <div className="fixed bottom-4 left-1/2 z-50 flex w-[95%] max-w-3xl -translate-x-1/2 flex-col gap-2 rounded-2xl border border-[#3B82F6] bg-white/95 p-3.5 shadow-xl backdrop-blur-md">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="flex h-2.5 w-2.5 rounded-full bg-[#2563EB] animate-pulse" />
          <h2 className="text-xs font-bold text-[#0F172A]">
            Chế độ phát lại sự kiện lịch sử (Read-Only Replay)
          </h2>
          <span className="rounded bg-blue-50 px-2 py-0.5 text-[10px] font-semibold text-blue-700 border border-blue-200">
            Chỉ đọc · 0 lệnh ghi · 0 LLM call
          </span>
        </div>

        <button
          type="button"
          onClick={onExit}
          className="text-xs font-semibold text-[#64748B] hover:text-[#0F172A]"
        >
          ✕ Thoát
        </button>
      </div>

      {/* Control buttons & Slider */}
      <div className="flex items-center gap-3">
        {/* Backward */}
        <button
          type="button"
          onClick={onStepBackward}
          disabled={replayStep <= 0}
          className="flex h-8 w-8 items-center justify-center rounded-lg border border-[#CBD5E1] bg-white text-xs font-bold text-[#334155] hover:bg-[#F8FAFC] disabled:opacity-40"
          title="Lùi 1 bước"
        >
          ⏮
        </button>

        {/* Play/Pause */}
        <button
          type="button"
          onClick={onTogglePlay}
          className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#2563EB] text-xs font-bold text-white shadow-xs hover:bg-[#1D4ED8]"
          title={isPlaying ? "Tạm dừng" : "Phát tự động"}
        >
          {isPlaying ? "⏸" : "▶"}
        </button>

        {/* Forward */}
        <button
          type="button"
          onClick={onStepForward}
          disabled={replayStep >= totalSteps}
          className="flex h-8 w-8 items-center justify-center rounded-lg border border-[#CBD5E1] bg-white text-xs font-bold text-[#334155] hover:bg-[#F8FAFC] disabled:opacity-40"
          title="Tiến 1 bước"
        >
          ⏭
        </button>

        {/* Range Slider */}
        <div className="flex-1">
          <input
            type="range"
            min={0}
            max={totalSteps}
            value={replayStep}
            onChange={(e) => onSetStep(Number(e.target.value))}
            className="h-2 w-full cursor-pointer appearance-none rounded-lg bg-[#E2E8F0] accent-[#2563EB]"
          />
        </div>

        {/* Step Indicator */}
        <span className="font-mono text-xs font-bold text-[#0F172A]">
          {replayStep} / {totalSteps}
        </span>
      </div>
    </div>
  );
}
