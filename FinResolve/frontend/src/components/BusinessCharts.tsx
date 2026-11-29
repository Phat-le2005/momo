"use client";

import { useState } from "react";
import type { ExperienceOverviewResponse } from "@/lib/experience-api";

export interface TelemetryPoint {
  timestamp: string;
  rps: number | null;
  p95_latency_ms: number | null;
  error_rate: number | null;
  outbox_lag: number | null;
}

export interface BusinessChartsProps {
  overview: ExperienceOverviewResponse | null;
  history: TelemetryPoint[];
  timeWindow: "5m" | "15m" | "1h" | "24h";
  onChangeWindow: (w: "5m" | "15m" | "1h" | "24h") => void;
}

function formatAxisTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(11, 16);
  return d.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function MiniSeriesChart({
  title,
  subtitle,
  unit,
  points,
  color,
  fillColor,
}: {
  title: string;
  subtitle: string;
  unit: string;
  points: Array<{ ts: string; value: number }>;
  color: string;
  fillColor: string;
}) {
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);
  const [tableView, setTableView] = useState(false);

  const w = 360;
  const h = 118;
  const padX = 14;
  const padY = 14;

  const latest = points.length > 0 ? points[points.length - 1] : null;
  const maxVal = Math.max(1, ...points.map((p) => p.value));

  const coords = points.map((p, idx) => {
    const x =
      points.length === 1
        ? w / 2
        : padX + (idx / Math.max(1, points.length - 1)) * (w - padX * 2);
    const y = h - padY - (p.value / maxVal) * (h - padY * 2);
    return { x, y, ...p };
  });

  const linePath = coords.map((c, idx) => `${idx === 0 ? "M" : "L"} ${c.x} ${c.y}`).join(" ");
  const areaPath =
    coords.length > 1
      ? `${linePath} L ${coords[coords.length - 1].x} ${h - padY} L ${coords[0].x} ${h - padY} Z`
      : "";

  const activePoint = hoveredIdx !== null ? coords[hoveredIdx] ?? latest : latest;

  return (
    <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4 shadow-xs">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-bold text-[#0F172A]">{title}</h3>
          <p className="mt-0.5 text-[11px] text-[#64748B]">{subtitle}</p>
        </div>
        <div className="flex items-center gap-2">
          <span className="tabular-nums text-base font-bold text-[#0B1739]">
            {activePoint ? `${activePoint.value}${unit}` : "Chưa có dữ liệu"}
          </span>
          <button
            type="button"
            onClick={() => setTableView((v) => !v)}
            className="rounded-lg border border-[#E2E8F0] px-2 py-0.5 text-[10px] font-semibold text-[#64748B] hover:bg-[#F5F8FD]"
          >
            {tableView ? "Biểu đồ" : "Bảng"}
          </button>
        </div>
      </div>

      {points.length === 0 ? (
        <div className="mt-4 flex h-[118px] items-center justify-center rounded-xl border border-dashed border-[#CBD5E1] bg-[#F5F8FD] px-4 text-center text-xs text-[#64748B]">
          Chưa có mẫu dữ liệu thực trong khoảng thời gian này (không tạo điểm giả).
        </div>
      ) : tableView ? (
        <div className="mt-3 max-h-[126px] overflow-y-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[#E2E8F0] text-[10px] uppercase text-[#64748B]">
                <th className="py-1">Thời điểm</th>
                <th className="py-1 text-right">Giá trị</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#F1F5F9]">
              {points
                .slice()
                .reverse()
                .map((p) => (
                  <tr key={p.ts}>
                    <td className="py-1 text-[#475569]">{formatAxisTime(p.ts)}</td>
                    <td className="py-1 text-right tabular-nums font-semibold text-[#0F172A]">
                      {p.value}
                      {unit}
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="mt-3">
          <svg
            viewBox={`0 0 ${w} ${h}`}
            className="h-[118px] w-full overflow-visible"
            role="img"
            aria-label={`${title}: ${points.length} mẫu quan sát`}
          >
            <line x1={padX} y1={h - padY} x2={w - padX} y2={h - padY} stroke="#E2E8F0" strokeWidth="1" />
            <line x1={padX} y1={padY} x2={w - padX} y2={padY} stroke="#F1F5F9" strokeWidth="1" strokeDasharray="3 3" />
            {areaPath && <path d={areaPath} fill={fillColor} />}
            {coords.length > 1 && (
              <path d={linePath} fill="none" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
            )}
            {coords.map((c, idx) => (
              <circle
                key={`${c.ts}-${idx}`}
                cx={c.x}
                cy={c.y}
                r={hoveredIdx === idx ? 5 : 3.2}
                fill="#FFFFFF"
                stroke={color}
                strokeWidth="2"
                className="cursor-pointer transition-all"
                onMouseEnter={() => setHoveredIdx(idx)}
                onMouseLeave={() => setHoveredIdx(null)}
              />
            ))}
          </svg>
          <div className="mt-1 flex items-center justify-between text-[10px] text-[#64748B]">
            <span>{formatAxisTime(points[0].ts)}</span>
            <span>
              {points.length} mẫu thực trong phiên
              {hoveredIdx !== null && coords[hoveredIdx]
                ? ` · ${formatAxisTime(coords[hoveredIdx].ts)}`
                : ""}
            </span>
            <span>{formatAxisTime(points[points.length - 1].ts)}</span>
          </div>
        </div>
      )}
    </div>
  );
}

/**
 * Interactive Business & Operational Charts (Prompt 15.3 Section 13).
 * Strictly plots real observed samples from the active session (zero interpolated/fake points).
 */
export function BusinessCharts({
  overview,
  history,
  timeWindow,
  onChangeWindow,
}: BusinessChartsProps) {
  const rpsPoints = history
    .filter((p): p is TelemetryPoint & { rps: number } => typeof p.rps === "number")
    .map((p) => ({ ts: p.timestamp, value: Number(p.rps.toFixed(2)) }));

  const latencyPoints = history
    .filter(
      (p): p is TelemetryPoint & { p95_latency_ms: number } =>
        typeof p.p95_latency_ms === "number",
    )
    .map((p) => ({ ts: p.timestamp, value: Math.round(p.p95_latency_ms) }));

  const outboxPoints = history
    .filter((p): p is TelemetryPoint & { outbox_lag: number } => typeof p.outbox_lag === "number")
    .map((p) => ({ ts: p.timestamp, value: Math.round(p.outbox_lag) }));

  const anomalies = overview?.anomalies ?? [];
  const impactBars = [
    {
      label: "Đang kiểm tra / mở",
      count: anomalies.filter((a) =>
        ["OBSERVED", "INVESTIGATING", "RECOVERY_PENDING"].includes(a.lifecycle_state),
      ).length,
      color: "bg-[#2563EB]",
    },
    {
      label: "Đã kiểm chứng phục hồi",
      count: anomalies.filter(
        (a) => a.lifecycle_state === "RECOVERED" && a.verification_verdict === "VERIFIED_RECOVERY",
      ).length,
      color: "bg-[#10B981]",
    },
    {
      label: "Chuyển nhân viên hỗ trợ",
      count: anomalies.filter((a) => a.lifecycle_state === "ESCALATED").length,
      color: "bg-[#F59E0B]",
    },
    {
      label: "Chưa xác định kết quả",
      count: (overview?.recovery_commands ?? []).filter(
        (c) =>
          c.state === "UNKNOWN_OUTCOME" ||
          c.execution_certainty === "COMMAND_EXECUTION_UNKNOWN",
      ).length,
      color: "bg-[#EF4444]",
    },
  ];
  const maxImpact = Math.max(1, ...impactBars.map((b) => b.count));

  return (
    <section aria-label="Biểu đồ lưu lượng và hiệu quả vận hành" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-bold text-[#0B1739]">
            Biểu đồ vận hành &amp; Hiệu quả bảo vệ AI
          </h2>
          <p className="text-xs text-[#64748B]">
            Dữ liệu quan sát thực trong phiên hiện tại (không nội suy điểm lịch sử giả).
          </p>
        </div>
        <div
          role="group"
          aria-label="Chọn khoảng thời gian"
          className="inline-flex rounded-xl border border-[#E2E8F0] bg-white p-0.5 text-xs font-semibold"
        >
          {(["5m", "15m", "1h", "24h"] as const).map((w) => (
            <button
              key={w}
              type="button"
              onClick={() => onChangeWindow(w)}
              className={`rounded-lg px-2.5 py-1 transition ${
                timeWindow === w
                  ? "bg-[#2563EB] text-white"
                  : "text-[#64748B] hover:text-[#0F172A]"
              }`}
            >
              {w}
            </button>
          ))}
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <MiniSeriesChart
          title="Lưu lượng truy cập (RPS)"
          subtitle="Số yêu cầu mỗi giây từ cửa hàng FinShop"
          unit=" req/s"
          points={rpsPoints}
          color="#2563EB"
          fillColor="rgba(37, 99, 235, 0.12)"
        />
        <MiniSeriesChart
          title="Tốc độ phản hồi (P95)"
          subtitle="95% yêu cầu được phản hồi trong khoảng thời gian này"
          unit=" ms"
          points={latencyPoints}
          color="#0284C7"
          fillColor="rgba(2, 132, 199, 0.12)"
        />
        <MiniSeriesChart
          title="Hàng đợi đồng bộ dữ liệu"
          subtitle="Số thông tin đang chờ đồng bộ giữa cửa hàng và hệ thống giám sát"
          unit=" mục"
          points={outboxPoints}
          color="#F59E0B"
          fillColor="rgba(245, 158, 11, 0.14)"
        />

        {/* Guardian Impact Distribution */}
        <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4 shadow-xs">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-[#0F172A]">Hiệu quả bảo vệ của AI Guardian</h3>
              <p className="mt-0.5 text-[11px] text-[#64748B]">
                Phân bổ sự cố thực tế trong phiên hiện tại ({anomalies.length} sự cố)
              </p>
            </div>
            <span className="rounded-full bg-[#EAF3FF] px-2.5 py-0.5 text-[11px] font-semibold text-[#1D4ED8]">
              Mẫu: {anomalies.length}
            </span>
          </div>
          <div className="mt-4 space-y-2.5">
            {impactBars.map((bar) => (
              <div key={bar.label} className="space-y-1">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-[#475569]">{bar.label}</span>
                  <span className="tabular-nums font-bold text-[#0F172A]">{bar.count}</span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-[#F1F5F9]">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${bar.color}`}
                    style={{ width: `${(bar.count / maxImpact) * 100}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
