"use client";

import { useEffect, useRef, useState } from "react";
import {
  getExperienceAnalyticsTimeseries,
  getExperienceGuardianImpact,
  type AnalyticsWindow,
  type ExperienceAnalyticsTimeseriesResponse,
  type ExperienceGuardianImpactResponse,
  type ExperienceOverviewResponse,
} from "@/lib/experience-api";

export interface BusinessChartsProps {
  sessionToken: string | null;
  overview: ExperienceOverviewResponse | null;
  timeWindow: AnalyticsWindow;
  onChangeWindow: (w: AnalyticsWindow) => void;
  onSelectIncidentId?: (incidentId: string) => void;
  refreshTick?: number;
}

const WINDOW_OPTIONS: readonly AnalyticsWindow[] = ["5m", "15m", "1h", "24h", "7d"];

function formatAxisTime(iso: string, window: AnalyticsWindow): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(11, 16);
  if (window === "24h" || window === "7d") {
    return d.toLocaleString("vi-VN", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }
  return d.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function formatDurationMs(ms: number | null): string {
  if (ms === null || !Number.isFinite(ms)) return "Chưa đủ mẫu";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(1)} giây`;
}

function completenessLabelVi(code: string | undefined): string {
  switch (code) {
    case "COMPLETE":
      return "Đầy đủ mẫu trong khung";
    case "PARTIAL":
      return "Mẫu rút gọn (đã lấy mẫu đều)";
    case "SNAPSHOT_ONLY":
      return "Mới có 1 điểm đo thực";
    case "EMPTY":
      return "Chưa có điểm đo trong khung";
    default:
      return "Đang đồng bộ";
  }
}

function MiniSeriesChart({
  title,
  subtitle,
  unit,
  points,
  markers = [],
  onSelectIncidentId,
  color,
  fillColor,
  window,
  loading,
}: {
  title: string;
  subtitle: string;
  unit: string;
  points: Array<{ ts: string; ms: number; value: number | null; isGap?: boolean }>;
  markers?: Array<{ incidentId: string; ms: number; lifecycle: string }>;
  onSelectIncidentId?: (incidentId: string) => void;
  color: string;
  fillColor: string;
  window: AnalyticsWindow;
  loading: boolean;
}) {
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);
  const [tableView, setTableView] = useState(false);

  const w = 360;
  const h = 118;
  const padX = 14;
  const padY = 14;

  const validPoints = points.filter(
    (p): p is { ts: string; ms: number; value: number; isGap?: boolean } =>
      typeof p.value === "number" && !p.isGap,
  );
  const latest = validPoints.length > 0 ? validPoints[validPoints.length - 1] : null;
  const maxVal = Math.max(1, ...validPoints.map((p) => p.value));

  // Proportional timestamp X-axis (never falsely spaces uneven samples evenly)
  const minMs = validPoints.length > 0 ? validPoints[0].ms : 0;
  const maxMs = validPoints.length > 0 ? validPoints[validPoints.length - 1].ms : 0;
  const spanMs = Math.max(1, maxMs - minMs);

  const toX = (ms: number, fallbackIdx: number) =>
    validPoints.length === 1
      ? w / 2
      : maxMs > minMs
        ? padX + ((ms - minMs) / spanMs) * (w - padX * 2)
        : padX + (fallbackIdx / Math.max(1, validPoints.length - 1)) * (w - padX * 2);

  // Split into contiguous non-gap segments so missing intervals render as honest visual gaps
  const segments: Array<Array<{ x: number; y: number; ts: string; ms: number; value: number }>> =
    [];
  let curSeg: Array<{ x: number; y: number; ts: string; ms: number; value: number }> = [];
  let validIdx = 0;
  for (const p of points) {
    if (p.isGap || typeof p.value !== "number") {
      if (curSeg.length > 0) {
        segments.push(curSeg);
        curSeg = [];
      }
      continue;
    }
    const x = toX(p.ms, validIdx++);
    const y = h - padY - (p.value / maxVal) * (h - padY * 2);
    curSeg.push({ x, y, ts: p.ts, ms: p.ms, value: p.value });
  }
  if (curSeg.length > 0) segments.push(curSeg);

  const coords = segments.flat();
  const activePoint = hoveredIdx !== null ? (coords[hoveredIdx] ?? latest) : latest;

  const visibleMarkers =
    maxMs > minMs
      ? markers
          .filter((m) => m.ms >= minMs && m.ms <= maxMs)
          .map((m) => ({ ...m, x: padX + ((m.ms - minMs) / spanMs) * (w - padX * 2) }))
      : [];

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

      {loading && validPoints.length === 0 ? (
        <div className="mt-4 h-[118px] animate-pulse rounded-xl bg-[#F1F5F9]" />
      ) : validPoints.length === 0 ? (
        <div className="mt-4 flex h-[118px] items-center justify-center rounded-xl border border-dashed border-[#CBD5E1] bg-[#F5F8FD] px-4 text-center text-xs text-[#64748B]">
          Chưa có mẫu dữ liệu thực trong khung {window} (không tạo điểm giả).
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
              {validPoints
                .slice()
                .reverse()
                .map((p) => (
                  <tr key={p.ts}>
                    <td className="py-1 text-[#475569]">{formatAxisTime(p.ts, window)}</td>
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
            aria-label={`${title}: ${validPoints.length} mẫu quan sát thực trong khung ${window}`}
          >
            <line
              x1={padX}
              y1={h - padY}
              x2={w - padX}
              y2={h - padY}
              stroke="#E2E8F0"
              strokeWidth="1"
            />
            <line
              x1={padX}
              y1={padY}
              x2={w - padX}
              y2={padY}
              stroke="#F1F5F9"
              strokeWidth="1"
              strokeDasharray="3 3"
            />
            {segments.map((seg, sIdx) => {
              const segLine = seg
                .map((c, idx) => `${idx === 0 ? "M" : "L"} ${c.x} ${c.y}`)
                .join(" ");
              const segArea =
                seg.length > 1
                  ? `${segLine} L ${seg[seg.length - 1].x} ${h - padY} L ${seg[0].x} ${h - padY} Z`
                  : "";
              return (
                <g key={sIdx}>
                  {segArea && <path d={segArea} fill={fillColor} />}
                  {seg.length > 1 && (
                    <path
                      d={segLine}
                      fill="none"
                      stroke={color}
                      strokeWidth="2.2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  )}
                </g>
              );
            })}
            {/* Clickable Incident Annotation Markers */}
            {visibleMarkers.map((mk) => (
              <g
                key={mk.incidentId}
                className={onSelectIncidentId ? "cursor-pointer" : undefined}
                onClick={() => onSelectIncidentId?.(mk.incidentId)}
              >
                <line
                  x1={mk.x}
                  y1={padY}
                  x2={mk.x}
                  y2={h - padY}
                  stroke={mk.lifecycle === "RECOVERED" ? "#10B981" : "#EF4444"}
                  strokeWidth="1.4"
                  strokeDasharray="3 2"
                />
                <circle
                  cx={mk.x}
                  cy={padY}
                  r={4}
                  fill={mk.lifecycle === "RECOVERED" ? "#10B981" : "#EF4444"}
                />
              </g>
            ))}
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
            <span>{formatAxisTime(validPoints[0].ts, window)}</span>
            <span>
              {validPoints.length} mẫu thực ({window})
              {hoveredIdx !== null && coords[hoveredIdx]
                ? ` · ${formatAxisTime(coords[hoveredIdx].ts, window)}`
                : ""}
            </span>
            <span>{formatAxisTime(validPoints[validPoints.length - 1].ts, window)}</span>
          </div>
        </div>
      )}
    </div>
  );
}

/**
 * Real Server-Backed Business & Operational Charts (Prompt 15.3.1 P0 #3).
 * Fetches persisted PostgreSQL telemetry from `/api/v1/experience/analytics/timeseries`
 * and deterministic impact metrics from `/api/v1/experience/analytics/guardian-impact`.
 * Preserves history across page refresh and never fabricates points.
 */
export function BusinessCharts({
  sessionToken,
  overview,
  timeWindow,
  onChangeWindow,
  onSelectIncidentId,
  refreshTick = 0,
}: BusinessChartsProps) {
  const [fetchState, setFetchState] = useState<{
    key: string;
    series: ExperienceAnalyticsTimeseriesResponse | null;
    impact: ExperienceGuardianImpactResponse | null;
    errorMsg: string | null;
  }>({
    key: "",
    series: null,
    impact: null,
    errorMsg: null,
  });
  const reqIdRef = useRef(0);

  const sessionId = overview?.session_id ?? null;
  const worldEpoch = overview?.world_epoch ?? 0;
  const activeKey = sessionToken
    ? `${sessionToken}:${sessionId ?? ""}:${worldEpoch}:${timeWindow}:${refreshTick}`
    : "";

  useEffect(() => {
    if (!sessionToken || !activeKey) return;

    const reqId = ++reqIdRef.current;
    const controller = new AbortController();

    Promise.all([
      getExperienceAnalyticsTimeseries(sessionToken, timeWindow, controller.signal),
      getExperienceGuardianImpact(sessionToken, controller.signal),
    ])
      .then(([tsRes, impRes]) => {
        if (reqIdRef.current !== reqId) return;
        setFetchState({ key: activeKey, series: tsRes, impact: impRes, errorMsg: null });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || reqIdRef.current !== reqId) return;
        setFetchState((prev) => ({
          key: activeKey,
          series: prev.series,
          impact: prev.impact,
          errorMsg:
            err instanceof Error ? err.message : "Không thể tải dữ liệu biểu đồ từ máy chủ.",
        }));
      });

    return () => {
      controller.abort();
    };
  }, [sessionToken, timeWindow, activeKey]);

  const isCurrent = fetchState.key === activeKey && activeKey !== "";
  const loading = Boolean(activeKey) && !isCurrent;
  const series = activeKey ? fetchState.series : null;
  const impact = activeKey ? fetchState.impact : null;
  const errorMsg = isCurrent ? fetchState.errorMsg : null;

  const datapoints = series?.datapoints ?? [];
  const chartMarkers = (series?.incident_markers ?? [])
    .map((mk) => {
      const ms = Date.parse(mk.detected_at);
      if (Number.isNaN(ms)) return null;
      return {
        incidentId: mk.incident_id ?? mk.anomaly_id,
        ms,
        lifecycle: mk.lifecycle_state,
      };
    })
    .filter((x): x is { incidentId: string; ms: number; lifecycle: string } => x !== null);

  const toSeries = (
    pick: (dp: (typeof datapoints)[number]) => number | null | undefined,
    roundFn: (v: number) => number,
  ) =>
    datapoints
      .map((dp) => {
        const ms = Date.parse(dp.timestamp);
        if (Number.isNaN(ms)) return null;
        if (dp.is_gap) {
          return { ts: dp.timestamp, ms, value: null, isGap: true };
        }
        const val = pick(dp);
        if (typeof val !== "number" || !Number.isFinite(val)) return null;
        return { ts: dp.timestamp, ms, value: roundFn(val), isGap: false };
      })
      .filter(
        (x): x is { ts: string; ms: number; value: number | null; isGap: boolean } => x !== null,
      );

  const rpsPoints = toSeries(
    (dp) => dp.rps,
    (v) => Number(v.toFixed(2)),
  );
  const latencyPoints = toSeries(
    (dp) => dp.p95_latency_ms,
    (v) => Math.round(v),
  );
  const outboxPoints = toSeries(
    (dp) => dp.outbox_lag,
    (v) => Math.round(v),
  );

  // Strict separation: Incident lifecycle bars vs Recovery Command safety counters
  const incidentBars = [
    {
      label: "Đang kiểm tra / mở",
      count: impact?.counts.investigating_or_open ?? 0,
      color: "bg-[#2563EB]",
    },
    {
      label: "Đã kiểm chứng phục hồi",
      count: impact?.counts.verified_recovered ?? 0,
      color: "bg-[#10B981]",
    },
    {
      label: "Chuyển nhân viên hỗ trợ",
      count: impact?.counts.escalated_to_human ?? 0,
      color: "bg-[#F59E0B]",
    },
  ];
  const maxIncident = Math.max(1, ...incidentBars.map((b) => b.count));

  return (
    <section aria-label="Biểu đồ lưu lượng và hiệu quả vận hành" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-bold text-[#0B1739]">
            Biểu đồ vận hành &amp; Hiệu quả bảo vệ AI
          </h2>
          <p className="text-xs text-[#64748B]">
            Truy vấn trực tiếp từ dữ liệu quan sát thực đã lưu (không tạo điểm giả) ·{" "}
            <span className="font-medium text-[#334155]">
              {completenessLabelVi(series?.metadata.completeness)}
            </span>
            {series?.metadata.freshness && series.metadata.freshness !== "UNKNOWN" && (
              <> · Độ mới: {series.metadata.freshness}</>
            )}
          </p>
        </div>
        <div
          role="group"
          aria-label="Chọn khoảng thời gian"
          className="inline-flex rounded-xl border border-[#E2E8F0] bg-white p-0.5 text-xs font-semibold"
        >
          {WINDOW_OPTIONS.map((w) => (
            <button
              key={w}
              type="button"
              onClick={() => onChangeWindow(w)}
              aria-pressed={timeWindow === w}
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

      {errorMsg && (
        <div
          role="alert"
          className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-2.5 text-xs text-[#991B1B]"
        >
          Không thể tải dữ liệu biểu đồ từ máy chủ: {errorMsg}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <MiniSeriesChart
          title="Lưu lượng truy cập thực (RPS)"
          subtitle="Số yêu cầu mỗi giây đo từ hệ thống bán hàng"
          unit=" req/s"
          points={rpsPoints}
          markers={chartMarkers}
          onSelectIncidentId={onSelectIncidentId}
          color="#2563EB"
          fillColor="rgba(37, 99, 235, 0.10)"
          window={timeWindow}
          loading={loading}
        />
        <MiniSeriesChart
          title="Độ trễ phản hồi (p95)"
          subtitle="Đỉnh p95 quan sát được theo từng khung đo thực tế"
          unit=" ms"
          points={latencyPoints}
          markers={chartMarkers}
          onSelectIncidentId={onSelectIncidentId}
          color="#0EA5E9"
          fillColor="rgba(14, 165, 233, 0.10)"
          window={timeWindow}
          loading={loading}
        />
        <MiniSeriesChart
          title="Tồn đọng đồng bộ (Outbox Lag)"
          subtitle="Số thông tin đang chờ đồng bộ giữa thanh toán và đơn hàng"
          unit=""
          points={outboxPoints}
          markers={chartMarkers}
          onSelectIncidentId={onSelectIncidentId}
          color="#F59E0B"
          fillColor="rgba(245, 158, 11, 0.12)"
          window={timeWindow}
          loading={loading}
        />

        {/* Deterministic Guardian Impact Card (strictly separating Incidents vs Commands) */}
        <div className="rounded-2xl border border-[#E2E8F0] bg-white p-4 shadow-xs">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-[#0F172A]">Hiệu quả xử lý sự cố của AI</h3>
              <p className="mt-0.5 text-[11px] text-[#64748B]">
                Tổng số sự cố ghi nhận trong phiên: <strong>{impact?.counts.detected ?? 0}</strong>
              </p>
            </div>
            <div className="text-right text-[11px] text-[#475569]">
              <div>
                Trung vị phục hồi:{" "}
                <strong className="text-[#0B1739]">
                  {formatDurationMs(impact?.resolution_latency_ms.median_ms ?? null)}
                </strong>
              </div>
              <div className="text-[10px] text-[#64748B]">
                p95: {formatDurationMs(impact?.resolution_latency_ms.p95_ms ?? null)}
              </div>
            </div>
          </div>

          <div className="mt-3 space-y-2.5">
            {incidentBars.map((bar) => (
              <div key={bar.label}>
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-[#334155]">{bar.label}</span>
                  <span className="tabular-nums font-bold text-[#0F172A]">{bar.count} sự cố</span>
                </div>
                <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-[#F1F5F9]">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${bar.color}`}
                    style={{ width: `${(bar.count / maxIncident) * 100}%` }}
                  />
                </div>
              </div>
            ))}
          </div>

          {/* Separate Command Safety Counters (never mixed into Incident counts) */}
          <div className="mt-3.5 grid grid-cols-2 gap-2 border-t border-[#F1F5F9] pt-3 text-[11px]">
            <div className="rounded-xl bg-[#F8FAFC] px-2.5 py-1.5">
              <span className="text-[#64748B]">Lệnh chưa xác định kết quả</span>
              <p className="mt-0.5 tabular-nums text-sm font-bold text-[#DC2626]">
                {impact?.counts.uncertain_outcome ?? 0} lệnh
              </p>
            </div>
            <div className="rounded-xl bg-[#F8FAFC] px-2.5 py-1.5">
              <span className="text-[#64748B]">Policy Engine đã chặn</span>
              <p className="mt-0.5 tabular-nums text-sm font-bold text-[#0B1739]">
                {impact?.counts.policy_denied_actions ?? 0} hành động
              </p>
            </div>
          </div>

          {impact?.metadata.statistical_note && (
            <p className="mt-2 text-[10px] text-[#64748B]">{impact.metadata.statistical_note}</p>
          )}
        </div>
      </div>
    </section>
  );
}
