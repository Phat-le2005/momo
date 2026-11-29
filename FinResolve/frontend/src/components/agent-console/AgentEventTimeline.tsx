"use client";

import { useMemo, useState } from "react";
import {
  filterTraceEvents,
  formatVietnamTime,
  type TraceEventEnvelope,
} from "@/lib/agent-console-api";

interface AgentEventTimelineProps {
  events: TraceEventEnvelope[];
  selectedEventId: string | null;
  onSelectEvent: (eventId: string) => void;
}

const ACTOR_OPTIONS = [
  { value: "ALL", label: "Tất cả vai trò" },
  { value: "SUPERVISOR", label: "Supervisor" },
  { value: "PLANNER", label: "AI Planner" },
  { value: "TOOL_EXECUTOR", label: "Tool Executor" },
  { value: "POLICY_GATEWAY", label: "Policy Gateway" },
  { value: "ACTION_EXECUTOR", label: "Action Executor" },
  { value: "VERIFIER", label: "Verifier" },
];

export function AgentEventTimeline({
  events,
  selectedEventId,
  onSelectEvent,
}: AgentEventTimelineProps) {
  const [actorFilter, setActorFilter] = useState("ALL");
  const [timelineSearch, setTimelineSearch] = useState("");

  const filtered = useMemo(() => {
    return filterTraceEvents(events, timelineSearch, actorFilter);
  }, [events, timelineSearch, actorFilter]);

  return (
    <div className="flex h-full flex-col rounded-xl border border-[#E2E8F0] bg-white shadow-2xs">
      {/* Header & Filters */}
      <div className="border-b border-[#E2E8F0] p-3">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2">
            <h2 className="text-xs font-bold uppercase tracking-wider text-[#0F172A]">
              Dòng thời gian sự kiện (Trace Timeline)
            </h2>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-[#475569]">
              {filtered.length} / {events.length} sự kiện
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Search */}
            <input
              type="text"
              value={timelineSearch}
              onChange={(e) => setTimelineSearch(e.target.value)}
              placeholder="Lọc sự kiện..."
              className="rounded-lg border border-[#CBD5E1] bg-[#F8FAFC] px-2.5 py-1 text-xs text-[#0F172A] placeholder-[#94A3B8] focus:border-[#2563EB] focus:bg-white focus:outline-hidden"
            />

            {/* Actor select */}
            <select
              value={actorFilter}
              onChange={(e) => setActorFilter(e.target.value)}
              className="rounded-lg border border-[#CBD5E1] bg-[#F8FAFC] px-2 py-1 text-xs text-[#0F172A] focus:border-[#2563EB] focus:outline-hidden"
            >
              {ACTOR_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* Events Scroll Area */}
      <div className="flex-1 overflow-y-auto p-3 space-y-2">
        {filtered.length === 0 ? (
          <div className="p-8 text-center text-xs text-[#94A3B8]">
            Không có sự kiện nào khớp với điều kiện lọc.
          </div>
        ) : (
          filtered.map((ev) => {
            const isSelected = selectedEventId === ev.event_id;

            return (
              <button
                key={ev.event_id}
                type="button"
                onClick={() => onSelectEvent(ev.event_id)}
                className={`group flex w-full flex-col rounded-xl border p-3 text-left transition-all ${
                  isSelected
                    ? "border-[#2563EB] bg-[#EFF6FF] ring-1 ring-[#2563EB] shadow-xs"
                    : "border-[#E2E8F0] bg-white hover:border-[#CBD5E1] hover:bg-[#F8FAFC]"
                }`}
              >
                {/* Event Header */}
                <div className="flex flex-wrap items-center justify-between gap-1 text-[11px]">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono font-bold text-slate-500">
                      #{ev.seq}
                    </span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.2 font-mono text-[10px] font-semibold text-slate-700">
                      {ev.actor_role}
                    </span>
                    {ev.tool_name && (
                      <span className="rounded bg-blue-50 px-1.5 py-0.2 font-mono text-[10px] font-semibold text-blue-700 border border-blue-200">
                        tool: {ev.tool_name}
                      </span>
                    )}
                  </div>

                  <span className="text-[#94A3B8]">
                    {formatVietnamTime(ev.timestamp)}
                  </span>
                </div>

                {/* Event Title */}
                <h3 className="mt-1.5 text-xs font-semibold text-[#0F172A]">
                  {ev.title_vi}
                </h3>

                {/* Decision / Detail Summary */}
                {ev.decision_summary && (
                  <p className="mt-1 line-clamp-2 text-xs text-[#475569] leading-relaxed">
                    {ev.decision_summary}
                  </p>
                )}

                {/* Footer metadata if present */}
                {(ev.duration_ms || ev.token_usage) && (
                  <div className="mt-2 flex items-center gap-2 text-[10px] text-[#94A3B8]">
                    {ev.duration_ms && <span>Thời lượng: {ev.duration_ms}ms</span>}
                    {ev.token_usage && (
                      <span>Tokens: {JSON.stringify(ev.token_usage)}</span>
                    )}
                  </div>
                )}
              </button>
            );
          })
        )}
      </div>
    </div>
  );
}
