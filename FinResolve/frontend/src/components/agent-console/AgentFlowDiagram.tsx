"use client";

import {
  resolveStepNodeColor,
  type StepNode,
} from "@/lib/agent-console-api";

interface AgentFlowDiagramProps {
  steps: StepNode[];
  selectedStepId: string | null;
  onSelectStep: (stepId: string) => void;
}

export function AgentFlowDiagram({
  steps,
  selectedStepId,
  onSelectStep,
}: AgentFlowDiagramProps) {
  if (!steps || steps.length === 0) {
    return (
      <div className="flex h-32 items-center justify-center rounded-xl border border-dashed border-[#CBD5E1] bg-white text-xs text-[#94A3B8]">
        Chưa có dữ liệu sơ đồ luồng cho lượt chạy này.
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-2xs">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-xs font-bold uppercase tracking-wider text-[#64748B]">
            Tiến độ luồng Agentic
          </span>
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-[#475569]">
            7 giai đoạn
          </span>
        </div>
        <p className="text-xs text-[#94A3B8]">
          Nhấp vào bước bất kỳ để xem bằng chứng & quyết định tương ứng
        </p>
      </div>

      {/* Responsive Horizontal / Wrapped Flow */}
      <div className="grid gap-3" style={{gridTemplateColumns:"repeat(auto-fit, minmax(min(100%, 170px), 1fr))"}}>
        {steps.map((step) => {
          const isSelected = selectedStepId === step.id;
          const { borderCls, bgCls, textCls, icon } = resolveStepNodeColor(
            step.status,
            step.is_current_halt,
          );

          return (
            <div key={step.id} className="relative flex flex-col">
              <button
                type="button"
                aria-pressed={isSelected}
                onClick={() => onSelectStep(step.id)}
                className={`group flex h-full flex-col justify-between rounded-xl border p-3 text-left transition-all ${borderCls} ${bgCls} ${
                  isSelected ? "ring-2 ring-[#2563EB] shadow-xs" : "hover:shadow-xs"
                }`}
              >
                {/* Step Header */}
                <div className="flex items-center justify-between gap-1">
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-black/5 text-[11px] font-bold text-slate-700">
                    {step.step_index}
                  </span>
                  <div className="flex items-center gap-1">
                    {step.is_current_halt && (
                      <span className="inline-flex items-center rounded-full bg-red-100 px-1.5 py-0.2 text-[10px] font-bold text-red-700">
                        DỪNG TẠI ĐÂY
                      </span>
                    )}
                    <span className={`text-xs font-bold ${textCls}`}>
                      {icon}
                    </span>
                  </div>
                </div>

                {/* Step Title & Status */}
                <div className="my-2">
                  <h2 className="text-xs font-bold text-[#0F172A] leading-snug">
                    {step.title_vi}
                  </h2>
                  <p className={`mt-0.5 text-[11px] font-semibold ${textCls}`}>
                    {step.status_label_vi}
                  </p>
                </div>

                {/* Short Summary */}
                <p className="line-clamp-2 text-[11px] leading-relaxed text-[#64748B]">
                  {step.summary_vi || step.description_vi}
                </p>
              </button>

            </div>
          );
        })}
      </div>
    </div>
  );
}
