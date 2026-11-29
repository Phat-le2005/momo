/** Pure helper functions for Agent Console (Prompt 27).
 *
 * Kept pure so both React components and Node test runners exercise the exact
 * same formatting, deduplication, and status labeling logic.
 */

import type { TraceEventEnvelope } from "./agent-console-api";

/** Pure helper to format badges with truthful color tokens. */
export function resolveRunStatusBadge(status: string | null | undefined): {
  label: string;
  badgeCls: string;
  dotCls: string;
} {
  const s = (status || "").toUpperCase();
  switch (s) {
    case "VERIFIED":
      return {
        label: "Đã xác minh (Verified)",
        badgeCls: "bg-[#ECFDF5] text-[#047857] border-[#A7F3D0]",
        dotCls: "bg-[#10B981]",
      };
    case "RUNNING":
      return {
        label: "Đang xử lý",
        badgeCls: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]",
        dotCls: "bg-[#3B82F6] animate-pulse",
      };
    case "WAITING_APPROVAL":
      return {
        label: "Chờ phê duyệt",
        badgeCls: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
        dotCls: "bg-[#F59E0B]",
      };
    case "BLOCKED":
      return {
        label: "Chặn bởi Policy",
        badgeCls: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]",
        dotCls: "bg-[#EF4444]",
      };
    case "FAILED":
      return {
        label: "Thất bại / Lỗi",
        badgeCls: "bg-[#FFF1F2] text-[#BE123C] border-[#FECDD3]",
        dotCls: "bg-[#F43F5E]",
      };
    case "STILL_INCONSISTENT":
      return {
        label: "Còn bất nhất (Inconsistent)",
        badgeCls: "bg-[#FFF7ED] text-[#C2410C] border-[#FFEDD5]",
        dotCls: "bg-[#F97316]",
      };
    case "UNKNOWN":
    default:
      return {
        label: "Chưa xác minh (Unknown)",
        badgeCls: "bg-[#F8FAFC] text-[#475569] border-[#CBD5E1]",
        dotCls: "bg-[#94A3B8]",
      };
  }
}

/** Pure helper to format step node styles. */
export function resolveStepNodeColor(
  status: string,
  isHalt: boolean,
): { borderCls: string; bgCls: string; textCls: string; icon: string } {
  if (isHalt) {
    if (status === "WAITING_APPROVAL") {
      return {
        borderCls: "border-[#F59E0B] ring-2 ring-[#FEF3C7]",
        bgCls: "bg-[#FFFBEB]",
        textCls: "text-[#B45309]",
        icon: "⏸",
      };
    }
    if (status === "BLOCKED" || status === "FAILED") {
      return {
        borderCls: "border-[#EF4444] ring-2 ring-[#FEE2E2]",
        bgCls: "bg-[#FEF2F2]",
        textCls: "text-[#B91C1C]",
        icon: "🛑",
      };
    }
    if (status === "STILL_INCONSISTENT" || status === "UNKNOWN") {
      return {
        borderCls: "border-[#F97316] ring-2 ring-[#FFEDD5]",
        bgCls: "bg-[#FFF7ED]",
        textCls: "text-[#C2410C]",
        icon: "⚠️",
      };
    }
  }

  switch (status.toUpperCase()) {
    case "VERIFIED":
    case "PASSED":
      return {
        borderCls: "border-[#10B981]",
        bgCls: "bg-[#ECFDF5]",
        textCls: "text-[#047857]",
        icon: "✓",
      };
    case "RUNNING":
      return {
        borderCls: "border-[#3B82F6] ring-2 ring-[#DBEAFE]",
        bgCls: "bg-[#EFF6FF]",
        textCls: "text-[#1D4ED8]",
        icon: "⟳",
      };
    case "WAITING_APPROVAL":
      return {
        borderCls: "border-[#F59E0B]",
        bgCls: "bg-[#FFFBEB]",
        textCls: "text-[#B45309]",
        icon: "⏸",
      };
    case "BLOCKED":
      return {
        borderCls: "border-[#EF4444]",
        bgCls: "bg-[#FEF2F2]",
        textCls: "text-[#B91C1C]",
        icon: "🛑",
      };
    case "STILL_INCONSISTENT":
      return {
        borderCls: "border-[#F97316]",
        bgCls: "bg-[#FFF7ED]",
        textCls: "text-[#C2410C]",
        icon: "⚠️",
      };
    case "UNKNOWN":
      return {
        borderCls: "border-[#94A3B8]",
        bgCls: "bg-[#F8FAFC]",
        textCls: "text-[#475569]",
        icon: "?",
      };
    case "NOT_REACHED":
    default:
      return {
        borderCls: "border-[#E2E8F0] border-dashed",
        bgCls: "bg-white",
        textCls: "text-[#94A3B8]",
        icon: "○",
      };
  }
}

export function formatRunDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "Đang chạy / Chưa đo";
  if (ms < 1000) return `${ms}ms`;
  const secs = (ms / 1000).toFixed(1);
  return `${secs}s`;
}

export function formatVietnamTime(iso: string | null | undefined): string {
  if (!iso) return "Chưa có";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("vi-VN", {
    timeZone: "Asia/Ho_Chi_Minh",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

/** Pure helper to deduplicate incoming cursor events against existing by seq/event_id. */
export function deduplicateTraceEvents(
  existing: TraceEventEnvelope[],
  incoming: TraceEventEnvelope[],
): TraceEventEnvelope[] {
  const map = new Map<string, TraceEventEnvelope>();
  for (const ev of existing) {
    map.set(ev.event_id || `seq_${ev.seq}`, ev);
  }
  for (const ev of incoming) {
    map.set(ev.event_id || `seq_${ev.seq}`, ev);
  }
  return Array.from(map.values()).sort((a, b) => a.seq - b.seq);
}

/** Pure filter helper for timeline inspection. */
export function filterTraceEvents(
  events: TraceEventEnvelope[],
  search: string,
  actorFilter: string,
): TraceEventEnvelope[] {
  return events.filter((ev) => {
    if (actorFilter !== "ALL" && ev.actor_role !== actorFilter) {
      return false;
    }
    if (!search.trim()) return true;
    const q = search.toLowerCase();
    const haystack = `${ev.title_vi} ${ev.kind} ${ev.actor_role} ${ev.tool_name || ""} ${ev.decision_summary || ""}`.toLowerCase();
    return haystack.includes(q);
  });
}
