"use client";

import { useState } from "react";
import { GuardianCore } from "@/components/GuardianCore";
import type { ExperienceAnomaly } from "@/lib/experience-api";
import type {
  NetworkNodeId,
  NetworkNodeStatus,
  NodeVisualModel,
  VisualStateSnapshot,
} from "@/lib/guardian-visual-state";

const NODE_COORDS: Record<NetworkNodeId, { x: number; y: number; iconPath: string }> = {
  customer: {
    x: 112,
    y: 78,
    iconPath: "M16 21v-2a4 4 0 00-4-4H6a4 4 0 00-4 4v2M9 11a4 4 0 100-8 4 4 0 000 8z",
  },
  orders: {
    x: 340,
    y: 44,
    iconPath: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2",
  },
  payment: {
    x: 568,
    y: 78,
    iconPath: "M2 7h20v10a2 2 0 01-2 2H4a2 2 0 01-2-2V7zm0 4h20",
  },
  refund: {
    x: 604,
    y: 226,
    iconPath: "M3 10h10a5 5 0 015 5v2M3 10l4-4M3 10l4 4",
  },
  inventory: {
    x: 516,
    y: 350,
    iconPath: "M20 7l-8-4-8 4m16 0l-8 4m8-4v10l-8 4m0-10L4 7m8 4v10M4 7v10l8 4",
  },
  outbox: {
    x: 164,
    y: 350,
    iconPath: "M22 12h-6l-2 3h-4l-2-3H2",
  },
  policy: {
    x: 76,
    y: 226,
    iconPath: "M12 3l7.5 3.3v5.4c0 4.6-3.1 8.8-7.5 10-4.4-1.2-7.5-5.4-7.5-10V6.3L12 3z",
  },
};

const CENTER_X = 340;
const CENTER_Y = 205;

function statusStyles(status: NetworkNodeStatus): {
  stroke: string;
  pillBg: string;
  pillText: string;
  dot: string;
  labelVi: string;
} {
  switch (status) {
    case "ANOMALY":
      return {
        stroke: "#EF4444",
        pillBg: "bg-[#FEF2F2] border-[#FECACA]",
        pillText: "text-[#B91C1C]",
        dot: "bg-[#EF4444]",
        labelVi: "Bất thường",
      };
    case "RECOVERY_PENDING":
      return {
        stroke: "#F59E0B",
        pillBg: "bg-[#FFFBEB] border-[#FDE68A]",
        pillText: "text-[#B45309]",
        dot: "bg-[#F59E0B]",
        labelVi: "Đang phục hồi",
      };
    case "INVESTIGATING":
      return {
        stroke: "#0284C7",
        pillBg: "bg-[#E0F2FE] border-[#7DD3FC]",
        pillText: "text-[#0369A1]",
        dot: "bg-[#0284C7]",
        labelVi: "Đang đối chiếu",
      };
    case "VERIFIED":
      return {
        stroke: "#10B981",
        pillBg: "bg-[#ECFDF5] border-[#A7F3D0]",
        pillText: "text-[#047857]",
        dot: "bg-[#10B981]",
        labelVi: "Đã xác minh",
      };
    case "ACTIVE":
      return {
        stroke: "#2563EB",
        pillBg: "bg-[#EAF3FF] border-[#BFDBFE]",
        pillText: "text-[#1D4ED8]",
        dot: "bg-[#2563EB]",
        labelVi: "Tín hiệu mới",
      };
    case "HEALTHY":
      return {
        stroke: "#93C5FD",
        pillBg: "bg-white border-[#DBEAFE]",
        pillText: "text-[#1D4ED8]",
        dot: "bg-[#2563EB]",
        labelVi: "Đang giám sát",
      };
    case "STALE":
      return {
        stroke: "#F59E0B",
        pillBg: "bg-[#FFFBEB] border-[#FDE68A]",
        pillText: "text-[#92400E]",
        dot: "bg-[#F59E0B]",
        labelVi: "Dữ liệu cũ",
      };
    case "DISCONNECTED":
      return {
        stroke: "#CBD5E1",
        pillBg: "bg-[#F8FAFC] border-[#CBD5E1]",
        pillText: "text-[#64748B]",
        dot: "bg-[#94A3B8]",
        labelVi: "Mất kết nối",
      };
    default:
      return {
        stroke: "#CBD5E1",
        pillBg: "bg-white border-[#E2E8F0]",
        pillText: "text-[#475569]",
        dot: "bg-[#94A3B8]",
        labelVi: "Chưa đủ bằng chứng",
      };
  }
}

export interface LivingBusinessNetworkProps {
  snapshot: VisualStateSnapshot<ExperienceAnomaly>;
  onSelectAnomaly?: (anomaly: ExperienceAnomaly) => void;
  compact?: boolean;
}

/**
 * Living Business Network 2.0 — Evidence-scoped, interactive topology map.
 * Powered strictly by Truthful Visual State Engine:
 * - Zero global VERIFIED leaks across unrelated nodes.
 * - Directional signal animations fire ONLY on genuinely unseen event IDs or active work.
 * - Clicking any node opens an interactive Node Inspector listing ALL related anomalies.
 * - Unattributed Open-World degradation anomalies are displayed transparently without guessing.
 */
export function LivingBusinessNetwork({
  snapshot,
  onSelectAnomaly,
  compact = false,
}: LivingBusinessNetworkProps) {
  const [displayMode, setDisplayMode] = useState<"map" | "table">("map");
  const [selectedNodeId, setSelectedNodeId] = useState<NetworkNodeId | null>(null);

  const nodes = snapshot.nodes;
  const selectedNode: NodeVisualModel<ExperienceAnomaly> | null = selectedNodeId
    ? nodes.find((n) => n.id === selectedNodeId) ?? null
    : null;

  return (
    <section
      aria-label="Bản đồ mạng lưới vận hành trực tiếp (Living Business Network)"
      className="relative overflow-hidden rounded-3xl border border-[#DBEAFE] bg-white shadow-sm shadow-blue-950/5"
    >
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#EFF6FF] bg-gradient-to-r from-[#F8FAFF] via-white to-[#F8FAFF] px-5 py-3.5">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`h-2 w-2 rounded-full ${
                snapshot.freshness === "FRESH"
                  ? "bg-[#2563EB]"
                  : snapshot.freshness === "STALE"
                    ? "bg-[#F59E0B]"
                    : "bg-[#94A3B8]"
              }`}
            />
            <h2 className="text-sm font-bold tracking-tight text-[#0B1739]">
              Living Business Network
            </h2>
            <span
              className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                snapshot.freshness === "FRESH"
                  ? "border-[#DBEAFE] bg-[#EAF3FF] text-[#1D4ED8]"
                  : snapshot.freshness === "STALE"
                    ? "border-[#FDE68A] bg-[#FFFBEB] text-[#B45309]"
                    : "border-[#E2E8F0] bg-[#F8FAFC] text-[#64748B]"
              }`}
            >
              {snapshot.freshness === "FRESH"
                ? "Dữ liệu thời gian thực"
                : snapshot.freshness === "STALE"
                  ? "Dữ liệu đã cũ (STALE)"
                  : snapshot.isReadOnlyPreview
                    ? "Chế độ chỉ xem"
                    : "Chưa kết nối nguồn"}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-[#64748B]">
            Nhấn vào bất kỳ thành phần nào để kiểm tra vai trò, dữ liệu quan sát và toàn bộ sự cố liên quan.
          </p>
        </div>

        <div
          role="tablist"
          aria-label="Chế độ hiển thị mạng lưới"
          className="inline-flex rounded-xl border border-[#E2E8F0] bg-[#F8FAFF] p-0.5 text-xs font-semibold"
        >
          <button
            type="button"
            role="tab"
            aria-selected={displayMode === "map"}
            onClick={() => setDisplayMode("map")}
            className={`rounded-lg px-3 py-1 transition ${
              displayMode === "map"
                ? "bg-white text-[#2563EB] shadow-xs"
                : "text-[#64748B] hover:text-[#0B1739]"
            }`}
          >
            Bản đồ mạng
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={displayMode === "table"}
            onClick={() => setDisplayMode("table")}
            className={`rounded-lg px-3 py-1 transition ${
              displayMode === "table"
                ? "bg-white text-[#2563EB] shadow-xs"
                : "text-[#64748B] hover:text-[#0B1739]"
            }`}
          >
            Bảng dữ liệu
          </button>
        </div>
      </div>

      {/* Unattributed Open-World Operational Anomaly Banner (never guessed onto unrelated nodes) */}
      {snapshot.openWorldAnomalies.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#FDE68A] bg-[#FFFBEB]/85 px-5 py-2.5 text-xs">
          <div className="flex items-center gap-2 text-[#92400E]">
            <span className="h-2 w-2 rounded-full bg-[#F59E0B]" />
            <span>
              <strong>Bất thường vận hành mở ({snapshot.openWorldAnomalies.length}):</strong>{" "}
              {snapshot.openWorldAnomalies[0].anomaly_type} — chưa gán nguyên nhân cho node đơn lẻ vì
              chưa đủ bằng chứng cục bộ.
            </span>
          </div>
          {onSelectAnomaly && (
            <button
              type="button"
              onClick={() => onSelectAnomaly(snapshot.openWorldAnomalies[0])}
              className="rounded-lg border border-[#FCD34D] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#B45309] hover:bg-[#FEF3C7]"
            >
              Xem phân tích →
            </button>
          )}
        </div>
      )}

      {displayMode === "table" ? (
        /* Accessible Tabular Alternative */
        <div className="overflow-x-auto p-4">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[#E2E8F0] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                <th className="py-2.5 pr-3">Thành phần</th>
                <th className="py-2.5 pr-3">Trạng thái thực</th>
                <th className="py-2.5 pr-3">Dữ liệu quan sát</th>
                <th className="py-2.5">Sự cố &amp; Bằng chứng</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#F1F5F9]">
              {nodes.map((node) => {
                const st = statusStyles(node.status);
                return (
                  <tr key={node.id} className="hover:bg-[#F8FAFF]">
                    <td className="py-3 pr-3 font-semibold text-[#0B1739]">
                      {node.labelVi}{" "}
                      <span className="font-normal text-[#94A3B8]">({node.labelEn})</span>
                    </td>
                    <td className="py-3 pr-3">
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${st.pillBg} ${st.pillText}`}
                      >
                        <span className={`h-1.5 w-1.5 rounded-full ${st.dot}`} />
                        {st.labelVi}
                      </span>
                    </td>
                    <td className="py-3 pr-3 font-mono text-[#334155]">{node.metricText}</td>
                    <td className="py-3 text-[#475569]">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span>{node.detailVi}</span>
                        {node.anomalies.length > 0 && onSelectAnomaly && (
                          <div className="flex flex-wrap gap-1.5">
                            {node.anomalies.map((a) => (
                              <button
                                key={a.id}
                                type="button"
                                onClick={() => onSelectAnomaly(a)}
                                className="rounded-lg bg-[#EAF3FF] px-2.5 py-1 text-[11px] font-semibold text-[#1D4ED8] hover:bg-[#DBEAFE]"
                              >
                                {a.affected_order_id ?? a.detector_code} →
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        /* Interactive Living SVG + Keyboard-Navigable Node Map */
        <div
          className={`fr-grid-surface relative px-3 py-4 sm:px-5 ${
            compact ? "min-h-[340px]" : "min-h-[420px]"
          }`}
        >
          <div className="relative mx-auto w-full max-w-[680px]" style={{ aspectRatio: "680 / 400" }}>
            <svg
              viewBox="0 0 680 400"
              className="pointer-events-none absolute inset-0 h-full w-full"
              aria-hidden="true"
            >
              {nodes.map((node) => {
                const coords = NODE_COORDS[node.id];
                const st = statusStyles(node.status);
                const shouldAnimateSignal =
                  node.hasFreshSignal ||
                  node.status === "ANOMALY" ||
                  node.status === "INVESTIGATING" ||
                  node.status === "RECOVERY_PENDING";
                const isFast = node.status === "ANOMALY" || node.status === "INVESTIGATING";

                return (
                  <g key={node.id}>
                    <line
                      x1={CENTER_X}
                      y1={CENTER_Y}
                      x2={coords.x}
                      y2={coords.y}
                      stroke={st.stroke}
                      strokeOpacity={node.status === "UNKNOWN" || node.status === "DISCONNECTED" ? 0.35 : 0.45}
                      strokeWidth={node.status === "ANOMALY" ? 2.6 : 1.75}
                      strokeDasharray={node.status === "DISCONNECTED" || node.status === "STALE" ? "4 5" : undefined}
                    />
                    {shouldAnimateSignal && (
                      <line
                        x1={coords.x}
                        y1={coords.y}
                        x2={CENTER_X}
                        y2={CENTER_Y}
                        stroke={st.stroke}
                        strokeWidth={node.status === "ANOMALY" ? 2.6 : 2}
                        strokeLinecap="round"
                        className={isFast ? "fr-signal-line-fast" : "fr-signal-line"}
                      />
                    )}
                  </g>
                );
              })}
            </svg>

            {/* Center Guardian Core 2.0 */}
            <div
              className="absolute z-10 -translate-x-1/2 -translate-y-1/2"
              style={{ left: "50%", top: "51.25%" }}
            >
              <GuardianCore state={snapshot.guardianState} size={compact ? "sm" : "md"} />
            </div>

            {/* 7 Interactive Business Nodes */}
            {nodes.map((node) => {
              const coords = NODE_COORDS[node.id];
              const st = statusStyles(node.status);
              const leftPct = `${(coords.x / 680) * 100}%`;
              const topPct = `${(coords.y / 400) * 100}%`;
              const isSelected = selectedNodeId === node.id;

              return (
                <button
                  key={node.id}
                  type="button"
                  onClick={() => setSelectedNodeId((prev) => (prev === node.id ? null : node.id))}
                  style={{ left: leftPct, top: topPct }}
                  aria-pressed={isSelected}
                  aria-label={`${node.labelVi}: ${st.labelVi}, ${node.metricText}`}
                  className={`group absolute z-20 -translate-x-1/2 -translate-y-1/2 rounded-2xl border px-3 py-2 text-left shadow-sm transition-all duration-200 hover:scale-[1.03] hover:shadow-md ${
                    st.pillBg
                  } ${
                    isSelected
                      ? "ring-2 ring-[#2563EB] ring-offset-1"
                      : node.status === "ANOMALY"
                        ? "ring-2 ring-[#EF4444]/35"
                        : ""
                  }`}
                >
                  <div className="flex items-center gap-1.5">
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      className={`h-3.5 w-3.5 shrink-0 ${st.pillText}`}
                      aria-hidden="true"
                    >
                      <path
                        d={coords.iconPath}
                        stroke="currentColor"
                        strokeWidth="1.9"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                    </svg>
                    <span className="whitespace-nowrap text-[11px] font-bold text-[#0B1739] sm:text-xs">
                      {node.labelVi}
                    </span>
                    {node.activeAnomalies.length > 0 && (
                      <span
                        title={`${node.activeAnomalies.length} sự cố đang hoạt động`}
                        className="rounded-full bg-[#EF4444] px-1.5 py-0.2 text-[10px] font-bold text-white"
                      >
                        {node.activeAnomalies.length}
                      </span>
                    )}
                    {node.activeAnomalies.length === 0 && node.verifiedAnomalies.length > 0 && (
                      <span
                        title={`${node.verifiedAnomalies.length} sự cố đã kiểm chứng phục hồi`}
                        className="rounded-full bg-[#10B981] px-1.5 py-0.2 text-[10px] font-bold text-white"
                      >
                        ✓{node.verifiedAnomalies.length}
                      </span>
                    )}
                  </div>
                  <p className={`mt-0.5 whitespace-nowrap font-mono text-[10px] font-medium ${st.pillText}`}>
                    {node.metricText}
                  </p>
                </button>
              );
            })}
          </div>

          {/* Interactive Node Detail Inspector Panel (supports multiple anomalies per node!) */}
          {selectedNode ? (
            <div
              role="region"
              aria-label={`Chi tiết thành phần ${selectedNode.labelVi}`}
              className="mt-3 rounded-2xl border border-[#BFDBFE] bg-white p-4 text-xs shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-bold text-[#0B1739]">
                      {selectedNode.labelVi} ({selectedNode.labelEn})
                    </span>
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                        statusStyles(selectedNode.status).pillBg
                      } ${statusStyles(selectedNode.status).pillText}`}
                    >
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${statusStyles(selectedNode.status).dot}`}
                      />
                      {statusStyles(selectedNode.status).labelVi}
                    </span>
                  </div>
                  <p className="mt-1 text-[#475569]">{selectedNode.roleVi}</p>
                  <p className="mt-1 font-mono text-[11px] text-[#64748B]">
                    Quan sát: {selectedNode.metricText}
                    {selectedNode.updatedAt
                      ? ` · Cập nhật: ${new Date(selectedNode.updatedAt).toLocaleTimeString("vi-VN")}`
                      : ""}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setSelectedNodeId(null)}
                  className="rounded-lg border border-[#E2E8F0] px-2.5 py-1 text-[11px] font-semibold text-[#64748B] hover:bg-[#F8FAFF]"
                >
                  Đóng
                </button>
              </div>

              {selectedNode.anomalies.length > 0 ? (
                <div className="mt-3 space-y-2 border-t border-[#EFF6FF] pt-3">
                  <p className="text-[11px] font-bold uppercase tracking-wider text-[#64748B]">
                    Sự cố liên quan trực tiếp ({selectedNode.anomalies.length})
                  </p>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {selectedNode.anomalies.map((anom) => (
                      <button
                        key={anom.id}
                        type="button"
                        onClick={() => onSelectAnomaly?.(anom)}
                        className="flex flex-col items-start rounded-xl border border-[#DBEAFE] bg-[#F8FAFF] p-2.5 text-left transition hover:border-[#2563EB] hover:bg-[#EAF3FF]/60"
                      >
                        <div className="flex w-full items-center justify-between gap-2">
                          <span className="font-semibold text-[#0B1739]">{anom.anomaly_type}</span>
                          <span className="font-mono text-[10px] font-bold text-[#1D4ED8]">
                            {anom.lifecycle_state}
                          </span>
                        </div>
                        <p className="mt-1 line-clamp-2 text-[11px] text-[#475569]">
                          {anom.rationale}
                        </p>
                        <span className="mt-1.5 font-mono text-[10px] text-[#2563EB]">
                          {anom.affected_order_id ?? anom.id} · Mở Incident Detail →
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <p className="mt-2.5 border-t border-[#EFF6FF] pt-2.5 text-[11px] text-[#64748B]">
                  {selectedNode.detailVi}
                </p>
              )}
            </div>
          ) : (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[#E2E8F0] bg-white/95 px-4 py-2.5 text-[11px] text-[#64748B]">
              <div className="flex flex-wrap items-center gap-3.5">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-[#2563EB]" /> Giám sát / Tín hiệu mới
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-[#0284C7]" /> AI đang đối chiếu
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-[#EF4444]" /> Bất thường
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-[#10B981]" /> Đã xác minh (theo node)
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-[#94A3B8]" /> Chưa đủ bằng chứng / Mất kết nối
                </span>
              </div>
              <span className="font-medium text-[#1D4ED8]">Nhấn node để kiểm tra</span>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
