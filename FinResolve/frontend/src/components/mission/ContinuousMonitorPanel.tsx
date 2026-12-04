"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Panel } from "@/components/StatusPill";
import { apiRequest, readableError, type ChallengeRunRecord, type DemoSession } from "@/lib/api";
import { translateBusinessEventVi } from "@/lib/experience-utils";
import { IS_PRODUCTION_UI } from "@/lib/runtime-mode";
import {
  humanizeAnomalyRationale,
  labelAnomalyType,
  labelLifecycleState,
  labelSeverity,
} from "@/lib/business-language";

type MonitoringBinding = {
  id: string;
  merchant_id: string;
  commerce_session_id: string;
  is_enabled: boolean;
  connectivity_status: string;
  last_event_cursor: string | null;
  last_heartbeat_at: string | null;
  last_successful_scan_at: string | null;
  last_error: string | null;
  events_observed_count: number;
};

type MonitoringStatus = {
  monitor_enabled_in_config: boolean;
  monitor_state: string;
  connectivity_status: string;
  payment_provider_mode: string;
  vnpay_status: string;
  last_heartbeat_at: string | null;
  last_successful_scan_at: string | null;
  last_error: string | null;
  events_observed_count: number;
  active_anomalies_count: number;
  open_investigations_count: number;
  verified_recoveries_count: number;
  pending_reconciliation_count: number;
  live_test: { available: boolean; blockers: Array<{ code: string; message_vi: string }> };
  bindings: MonitoringBinding[];
};

type TimelineStage = {
  stage: string;
  completed: boolean;
  timestamp: string | null;
  detail: string | null;
};

type AnomalyItem = {
  id: string;
  title_vi?: string;
  detector_code: string;
  anomaly_type: string;
  severity: string;
  lifecycle_state: string;
  merchant_id: string;
  affected_order_id: string | null;
  affected_payment_id: string | null;
  rationale: string;
  observation_count: number;
  linked_case_id: string | null;
  recovery_source: string | null;
  verified_recovered_at: string | null;
  timeline: TimelineStage[];
};

function fmtTime(iso: string | null): string {
  if (!iso) return "Chưa có";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("vi-VN");
}

const MONITOR_STATE_VI: Record<string, { label: string; cls: string; live?: boolean }> = {
  ACTIVE: {
    label: "Đã kết nối FinShop",
    cls: "border-emerald-300 bg-emerald-50 text-emerald-900",
    live: true,
  },
  CONNECTED: {
    label: "Đã kết nối FinShop LIVE",
    cls: "border-emerald-300 bg-emerald-50 text-emerald-900",
    live: true,
  },
  PAUSED: {
    label: "Tạm dừng giám sát",
    cls: "border-amber-300 bg-amber-50 text-amber-900",
  },
  DEGRADED: {
    label: "Cần kiểm tra kết nối",
    cls: "border-rose-300 bg-rose-50 text-rose-900",
  },
  WORLD_RESET_REQUIRED: {
    label: "Cần đồng bộ lại phiên",
    cls: "border-amber-300 bg-amber-50 text-amber-900",
  },
  UNCONFIGURED: {
    label: "Chưa cấu hình nguồn FinShop",
    cls: "border-blue-200 bg-blue-50 text-blue-800",
  },
  DISABLED: {
    label: "Giám sát liên tục đang tắt",
    cls: "border-amber-300 bg-amber-50 text-amber-900",
  },
  AWAITING_FIRST_SCAN: {
    label: "Chờ lần quét thành công đầu tiên",
    cls: "border-blue-200 bg-blue-50 text-blue-800",
  },
  STALE: {
    label: "Dữ liệu quét đã cũ",
    cls: "border-amber-300 bg-amber-50 text-amber-900",
  },
  LOADING: {
    label: "Đang kiểm tra kết nối FinShop",
    cls: "border-slate-200 bg-slate-50 text-slate-700",
  },
};

const FINSHOP_LIVE_URL =
  (process.env.NEXT_PUBLIC_FINSHOP_URL ?? "http://localhost:3100").replace(/\/+$/, "") + "/live";

const LIVE_TEST_CASES = [
  {
    family: "C01",
    badge: "Đồng bộ tiền & đơn",
    badgeCls: "bg-blue-50 text-blue-800 border-blue-200",
    accent: "from-blue-600 to-indigo-500",
    title: "Đã trả tiền LIVE nhưng đơn chưa cập nhật",
    desc: "Một khoản thanh toán trong sandbox đã xác nhận trong khi đơn vẫn chờ đồng bộ.",
  },
  {
    family: "C03",
    badge: "Thanh toán trễ",
    badgeCls: "bg-amber-50 text-amber-800 border-amber-200",
    accent: "from-amber-500 to-orange-500",
    title: "Tiền về trễ sau khi đơn LIVE đã hủy",
    desc: "Mô phỏng tiền về ví sau khi đơn livestream hết hạn — AI phải phát hiện & bảo vệ khách.",
  },
  {
    family: "C06",
    badge: "Flash Sale · Tồn kho",
    badgeCls: "bg-emerald-50 text-emerald-800 border-emerald-200",
    accent: "from-emerald-500 to-teal-500",
    title: "Sai lệch tồn kho khi bùng đơn LIVE",
    desc: "Đơn đã thanh toán nhưng lượt giữ kho bị nhả nhầm — FinResolve bắt lệch tồn kho ngay.",
  },
  {
    family: "C07",
    badge: "Chống gian lận",
    badgeCls: "bg-rose-50 text-rose-800 border-rose-200",
    accent: "from-rose-500 to-pink-500",
    title: "Khách gửi biên lai giả lúc chưa trừ tiền",
    desc: "Bơm khiếu nại có biên lai nhưng sổ cái thanh toán vẫn PENDING — chặn xác nhận sai.",
  },
] as const;

const COMPACT_STEPS = [
  { key: "detected", label: "Phát hiện", match: ["Observed", "Detected"] },
  { key: "investigating", label: "AI điều tra", match: ["Investigating", "Diagnosis"] },
  { key: "evidence", label: "Bằng chứng", match: ["Evidence Collected", "Evidence"] },
  { key: "action", label: "Chính sách & Xử lý", match: ["Policy Decision", "Action"] },
  { key: "verified", label: "Kiểm chứng & Phục hồi", match: ["Verification", "Recovery"] },
] as const;

function severityBadgeClass(severity: string): string {
  const s = severity.toUpperCase();
  if (s === "CRITICAL" || s === "HIGH") {
    return "border-rose-200 bg-rose-50 text-rose-800";
  }
  if (s === "MEDIUM") {
    return "border-amber-200 bg-amber-50 text-amber-800";
  }
  return "border-slate-200 bg-slate-100 text-slate-700";
}

function lifecycleBadgeClass(state: string): string {
  const s = state.toUpperCase();
  if (s === "RECOVERED" || s === "CLOSED") {
    return "border-emerald-200 bg-emerald-50 text-emerald-800";
  }
  if (s === "INVESTIGATING") {
    return "border-indigo-200 bg-indigo-50 text-indigo-800";
  }
  if (s === "WAITING_APPROVAL" || s === "RECOVERY_PENDING") {
    return "border-amber-200 bg-amber-50 text-amber-800";
  }
  return "border-blue-200 bg-blue-50 text-blue-800";
}

const LIVE_TO_CHALLENGE_FALLBACK: Record<
  string,
  { challenge_type: string; preset_id: string }
> = {
  C01: {
    challenge_type: "SUSPICIOUS_RECEIPT",
    preset_id: "GENUINE_PAID_RECEIPT",
  },
  C03: {
    challenge_type: "DUPLICATE_REFUND",
    preset_id: "LEGITIMATE_PARTIAL",
  },
  C06: {
    challenge_type: "BULK_ORDER_SYNC",
    preset_id: "SMALL_BATCH_SYNC",
  },
  C07: {
    challenge_type: "SUSPICIOUS_RECEIPT",
    preset_id: "AMOUNT_MISMATCH",
  },
};

const OPEN_STATES = new Set(["OBSERVED", "INVESTIGATING", "RECOVERY_PENDING", "ESCALATED"]);

export function ContinuousMonitorPanel({
  session,
  runSimulation,
  simulationBusy,
}: {
  session: DemoSession | null;
  runSimulation: (challengeType: string, preset: string) => Promise<ChallengeRunRecord | undefined>;
  simulationBusy: boolean;
}) {
  const [status, setStatus] = useState<MonitoringStatus | null>(null);
  const [anomalies, setAnomalies] = useState<AnomalyItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [testingFamily, setTestingFamily] = useState<string | null>(null);
  const [lastTriggeredOrderId, setLastTriggeredOrderId] = useState<string | null>(null);
  const [lastTriggeredAnomalyIds, setLastTriggeredAnomalyIds] = useState<string[]>([]);
  const [liveNotice, setLiveNotice] = useState<{
    mode: "LIVE" | "SIMULATION";
    message: string;
    events?: Array<{ id: string; type: string }>;
  } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [showLiveEmbed, setShowLiveEmbed] = useState(false);
  const [showAllAnomalies, setShowAllAnomalies] = useState(false);
  const [showRecovered, setShowRecovered] = useState(false);

  const loadData = useCallback(async (signal?: AbortSignal) => {
    if (IS_PRODUCTION_UI) {
      const result = await apiRequest<{ status: MonitoringStatus; anomalies: AnomalyItem[] }>(
        "/api/v1/platform/monitoring", { signal },
      );
      return { st: result.status, list: result.anomalies };
    }
    const [st, list] = await Promise.all([
      apiRequest<MonitoringStatus>("/api/v1/monitoring/status", { session: session ?? undefined, signal }),
      apiRequest<AnomalyItem[]>("/api/v1/monitoring/anomalies?limit=20", { session: session ?? undefined, signal }),
    ]);
    return { st, list };
  }, [session]);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    try {
      const { st, list } = await loadData(signal);
      if (!signal?.aborted) {
        setStatus(st);
        setAnomalies(list);
        setStatusError(null);
      }
    } catch (error: unknown) {
      if (!signal?.aborted) setStatusError(readableError(error));
    }
  }, [loadData]);

  useEffect(() => {
    if (!session && !IS_PRODUCTION_UI) return;
    const controller = new AbortController();
    const firstRead = window.setTimeout(() => void refresh(controller.signal), 0);
    const timer = setInterval(() => void refresh(controller.signal), 8000);
    return () => {
      controller.abort();
      window.clearTimeout(firstRead);
      clearInterval(timer);
    };
  }, [session, refresh]);

  const canLiveTest = !IS_PRODUCTION_UI && !statusError && !!status?.live_test.available;

  const handleLiveTest = async (family: string) => {
    if (!session || !canLiveTest || testingFamily || simulationBusy) return;
    setTestingFamily(family);
    setErr(null);
    setLiveNotice(null);
    try {
      const res = await apiRequest<{
        mode: "FINSHOP_LIVE_SANDBOX";
        message_vi: string;
        affected_order_id?: string | null;
        related_events: Array<{ id: string; type: string }>;
        anomaly_ids: string[];
      }>("/api/v1/monitoring/live-test", { session, method: "POST", body: { family } });
      if (res.mode !== "FINSHOP_LIVE_SANDBOX") {
        throw new Error("Chưa xác nhận được kết quả thử nghiệm từ FinShop LIVE Sandbox.");
      }
      setLiveNotice({ mode: "LIVE", message: res.message_vi, events: res.related_events });
      setLastTriggeredOrderId(res.affected_order_id ?? null);
      setLastTriggeredAnomalyIds(res.anomaly_ids);
      setShowRecovered(true);
    } catch (e: unknown) {
      setErr(readableError(e));
    } finally {
      setTestingFamily(null);
    }
    await refresh();
  };

  const handleSimulation = async (family: string) => {
    const simulation = LIVE_TO_CHALLENGE_FALLBACK[family];
    if (!session || !simulation || testingFamily || simulationBusy) return;
    setTestingFamily("simulation:" + family);
    setErr(null);
    setLiveNotice(null);
    try {
      const challenge = await runSimulation(simulation.challenge_type, simulation.preset_id);
      if (challenge) {
        setLiveNotice({
          mode: "SIMULATION",
          message: `Đã xếp hàng «${challenge.title_vi}» trong Mission Control (MOCK).`,
        });
      } else {
        setErr("Chưa khởi chạy được kịch bản mô phỏng. Xem thông báo trong Mission Control.");
      }
    } catch (e: unknown) {
      setErr(readableError(e));
    } finally {
      setTestingFamily(null);
    }
  };

  const refreshNow = async () => {
    setBusy(true);
    try {
      await refresh();
    } finally {
      setBusy(false);
    }
  };

  // Prioritize newly triggered order, then active (unrecovered) anomalies, then AI-investigated items.
  const sortedAnomalies = useMemo(() => {
    const base = showRecovered
      ? anomalies
      : anomalies.filter((a) => OPEN_STATES.has(a.lifecycle_state));
    return [...base].sort((a, b) => {
      const score = (item: AnomalyItem) =>
        (lastTriggeredAnomalyIds.includes(item.id) ||
          (lastTriggeredOrderId && item.affected_order_id === lastTriggeredOrderId) ? 100 : 0) +
        (item.lifecycle_state !== "RECOVERED" ? 20 : 0) +
        (item.linked_case_id ? 6 : 0) +
        (item.anomaly_type !== "ORDER_STALLED" ? 4 : 0) +
        (item.lifecycle_state === "INVESTIGATING" ? 3 : 0);
      return score(b) - score(a);
    });
  }, [anomalies, lastTriggeredOrderId, lastTriggeredAnomalyIds, showRecovered]);

  const activeCount = useMemo(
    () => anomalies.filter((a) => OPEN_STATES.has(a.lifecycle_state)).length,
    [anomalies],
  );
  const visibleAnomalies = showAllAnomalies ? sortedAnomalies : sortedAnomalies.slice(0, 5);

  const stateMeta =
    MONITOR_STATE_VI[statusError ? "DEGRADED" : status?.monitor_state ?? (session || IS_PRODUCTION_UI ? "LOADING" : "UNCONFIGURED")] ??
    MONITOR_STATE_VI.DEGRADED;
  const currentScan = !statusError && status?.monitor_state === "ACTIVE" && !!status.last_successful_scan_at;
  const blockers = status?.live_test.blockers ?? [];

  return (
    <Panel
      title="Giám sát Thương mại Liên tục — FinShop LIVE"
      subtitle={IS_PRODUCTION_UI
        ? "Theo dõi sự kiện, bất thường và kết quả xác minh từ workspace FinShop."
        : "Theo dõi kết quả quét FinShop LIVE Sandbox và các sự cố của phiên hiện tại."}
      right={
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${stateMeta.cls}`}
          >
            {stateMeta.live && (
              <span className="mc-pulse-dot h-2 w-2 rounded-full bg-emerald-500 text-emerald-500" />
            )}
            {stateMeta.label}
          </span>
          <button
            type="button"
            onClick={() => setShowLiveEmbed((v) => !v)}
            className="mc-card-lift inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-bold text-rose-700 hover:bg-rose-100"
          >
            <span className="mc-pulse-dot h-2 w-2 rounded-full bg-rose-500 text-rose-500" />
            {showLiveEmbed ? "Ẩn phòng Livestream" : "▶ Mở phòng Livestream tại đây"}
          </button>
          <a
            href={FINSHOP_LIVE_URL}
            target="_blank"
            rel="noreferrer"
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            title="Mở phòng FinShop LIVE ở tab mới"
          >
            Mở tab mới ↗
          </a>
          {(session || IS_PRODUCTION_UI) && (
            <button
              type="button"
              disabled={busy || testingFamily !== null}
              onClick={() => void refreshNow()}
              className="mc-cta-shine rounded-lg px-3 py-1.5 text-xs font-bold text-white disabled:opacity-50"
            >
              {busy ? "Đang đọc trạng thái…" : "↻ Cập nhật trạng thái"}
            </button>
          )}
        </div>
      }
    >
      <div className="space-y-4">
        {/* Live Cross-System Bridge Visual */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200/90 bg-gradient-to-r from-rose-50/40 via-blue-50/40 to-emerald-50/40 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2.5 text-xs">
            <div className="inline-flex items-center gap-2 rounded-lg border border-rose-200 bg-white px-3 py-1.5 shadow-2xs">
              <span className="mc-pulse-dot h-2 w-2 rounded-full bg-rose-500 text-rose-500" />
              <span className="font-bold text-slate-900">Phòng FinShop LIVE</span>
              <span className="font-mono text-[10px] text-rose-600">/live</span>
            </div>
            <svg width="42" height="12" viewBox="0 0 42 12" className="text-blue-500" aria-hidden="true">
              <line x1="2" y1="6" x2="37" y2="6" stroke="currentColor" strokeWidth="1.8" className="mc-flow-connector" />
              <path d="M33 2.5 L38.5 6 L33 9.5" fill="none" stroke="currentColor" strokeWidth="1.6" />
            </svg>
            <div className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-white px-3 py-1.5 shadow-2xs">
              <span className="font-bold text-blue-800">HTTP Read-Only</span>
              <span className="text-[10px] text-slate-500">quét định kỳ</span>
            </div>
            <svg width="42" height="12" viewBox="0 0 42 12" className="text-emerald-500" aria-hidden="true">
              <line x1="2" y1="6" x2="37" y2="6" stroke="currentColor" strokeWidth="1.8" className="mc-flow-connector" />
              <path d="M33 2.5 L38.5 6 L33 9.5" fill="none" stroke="currentColor" strokeWidth="1.6" />
            </svg>
            <div className="inline-flex items-center gap-2 rounded-lg border border-emerald-200 bg-white px-3 py-1.5 shadow-2xs">
              <span className={`h-2 w-2 rounded-full ${currentScan ? "bg-emerald-500" : "bg-blue-500"}`} />
              <span className="font-bold text-slate-900">FinResolve AI Guardian</span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-600">
            <span>
              Heartbeat:{" "}
              <strong className="font-mono text-slate-800">{fmtTime(status?.last_heartbeat_at ?? null)}</strong>
            </span>
            <span>
              • Quét thành công gần nhất:{" "}
              <strong className="font-mono text-slate-800">{fmtTime(status?.last_successful_scan_at ?? null)}</strong>
            </span>
          </div>
        </div>

        {/* 1-Click Live Test Deck for Judges */}
        <div className="rounded-2xl border border-rose-200/70 bg-gradient-to-br from-rose-50/50 via-white to-blue-50/40 p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="text-xs font-extrabold text-slate-900">
                Thử nghiệm sự cố
              </div>
              <div className="mt-0.5 text-[11px] text-slate-600">
                Kích sự cố LIVE chạy trên FinShop LIVE Sandbox (MOCK). Kịch bản mô phỏng chạy trong dữ liệu riêng của Mission Control.
              </div>
            </div>
            {canLiveTest && <button
              type="button"
              disabled={!session || testingFamily !== null || simulationBusy}
              onClick={() => void handleLiveTest("RESTORE")}
              className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-bold text-emerald-800 transition hover:bg-emerald-100 disabled:opacity-50"
            >
              {testingFamily === "RESTORE" ? "Đang khôi phục…" : "Khôi phục dữ liệu sandbox"}
            </button>}
          </div>
          {!canLiveTest && (
            <div id="live-test-unavailable" className="mb-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">
              <p className="font-semibold">Kích sự cố LIVE chưa khả dụng</p>
              {blockers.length > 0 ? (
                <ul className="mt-1 list-disc pl-4">
                  {blockers.map((blocker) => <li key={blocker.code}>{blocker.message_vi}</li>)}
                </ul>
              ) : (
                <p className="mt-1">{statusError ? "Chưa đọc được trạng thái thử nghiệm." : "Đang chờ xác nhận cấu hình thử nghiệm."}</p>
              )}
            </div>
          )}

          <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {LIVE_TEST_CASES.map((tc) => {
              const isRunning = testingFamily === tc.family;
              return (
                <div
                  key={tc.family}
                  className="mc-card-lift relative flex flex-col justify-between overflow-hidden rounded-xl border border-slate-200/90 bg-white p-3.5 shadow-2xs"
                >
                  <span className={`absolute inset-x-0 top-0 h-1 bg-gradient-to-r ${tc.accent}`} />
                  <div>
                    <span className={`inline-block rounded-full border px-2 py-0.5 text-[10px] font-bold ${tc.badgeCls}`}>
                      {tc.badge}
                    </span>
                    <div className="mt-2 text-xs font-extrabold text-slate-900">{tc.title}</div>
                    <p className="mt-1 text-[11px] leading-relaxed text-slate-600">{tc.desc}</p>
                  </div>
                  <button
                    type="button"
                    disabled={!session || !canLiveTest || testingFamily !== null || simulationBusy}
                    aria-describedby={canLiveTest ? undefined : "live-test-unavailable"}
                    onClick={() => void handleLiveTest(tc.family)}
                    className="mt-3 inline-flex w-full items-center justify-center rounded-lg bg-slate-900 px-3 py-1.5 text-[11px] font-bold text-white transition hover:bg-blue-700 disabled:opacity-50"
                  >
                    {isRunning ? "Đang kích & quét LIVE…" : "Kích sự cố LIVE"}
                  </button>
                  <button
                    type="button"
                    disabled={!session || testingFamily !== null || simulationBusy}
                    onClick={() => void handleSimulation(tc.family)}
                    className="mt-2 inline-flex w-full items-center justify-center rounded-lg border border-slate-300 px-3 py-1.5 text-[11px] font-bold text-slate-800 disabled:opacity-50"
                  >
                    {testingFamily === "simulation:" + tc.family ? "Đang chạy mô phỏng…" : "Chạy mô phỏng"}
                  </button>
                </div>
              );
            })}
          </div>
        </div>

        {liveNotice && (
          <div
            role="status"
            className="mc-activity-enter rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-950"
          >
            <span className="mr-1">{liveNotice.mode === "LIVE" ? "FinShop LIVE Sandbox" : "Mô phỏng"} ·</span>
            {liveNotice.message}
            {!!liveNotice.events?.length && (
              <ul aria-label="Sự kiện FinShop của lần thử" className="mt-2 list-disc space-y-1 pl-4">
                {liveNotice.events.map((event) => <li key={event.id}>{translateBusinessEventVi(event.type)}</li>)}
              </ul>
            )}
          </div>
        )}

        {statusError && (
          <p role="alert" className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-950">
            Chưa đọc được trạng thái giám sát. {statusError}
          </p>
        )}
        {err && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-medium text-rose-700">
            {err}
          </div>
        )}

        {/* Embedded FinShop LIVE Room (/live) */}
        {showLiveEmbed && (
          <div className="mc-activity-enter overflow-hidden rounded-xl border border-rose-200 bg-white shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rose-100 bg-rose-50/70 px-3.5 py-2 text-xs">
              <div className="flex items-center gap-2 font-bold text-rose-900">
                <span className="mc-pulse-dot h-2 w-2 rounded-full bg-rose-500 text-rose-500" />
                Phòng Livestream FinShop LIVE
              </div>
              <span className="text-[11px] text-rose-700">
                Xem video trực tiếp &amp; thao tác mua hàng — FinResolve tự giám sát song song phía dưới
              </span>
            </div>
            <iframe
              src={FINSHOP_LIVE_URL}
              title="Phòng Livestream FinShop LIVE"
              className="h-[540px] w-full border-0 bg-white"
            />
          </div>
        )}

        {/* 5 Live KPI Cards */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          {[
            {
              label: "Sự kiện đã quan sát",
              value: currentScan && status ? status.events_observed_count : "—",
              color: "text-slate-900",
              accent: "from-slate-400 to-slate-500",
            },
            {
              label: "Bất thường đang mở",
              value: currentScan && status ? status.active_anomalies_count : "—",
              color: "text-amber-700",
              accent: "from-amber-400 to-orange-500",
            },
            {
              label: "Đang điều tra AI",
              value: currentScan && status ? status.open_investigations_count : "—",
              color: "text-indigo-700",
              accent: "from-blue-500 to-indigo-600",
            },
            {
              label: "Chờ đối soát tài chính",
              value: currentScan && status ? status.pending_reconciliation_count : "—",
              color: "text-rose-700",
              accent: "from-rose-500 to-pink-500",
            },
            {
              label: "Đã xác minh phục hồi",
              value: currentScan && status ? status.verified_recoveries_count : "—",
              color: "text-emerald-700",
              accent: "from-emerald-500 to-teal-500",
            },
          ].map((kpi) => (
            <div
              key={kpi.label}
              className="mc-card-lift relative overflow-hidden rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs"
            >
              <span className={`absolute inset-x-0 top-0 h-1 bg-gradient-to-r ${kpi.accent}`} />
              <div className="text-[11px] font-medium text-slate-500">{kpi.label}</div>
              <div className={`mt-1.5 font-mono text-xl font-extrabold ${kpi.color}`}>{kpi.value}</div>
            </div>
          ))}
        </div>

        {/* Clean Vietnamese Anomalies List */}
        {anomalies.length === 0 ? (
          <p className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-700">
            {currentScan
              ? "Lần quét gần nhất không ghi nhận bất thường."
              : "Chưa có kết quả quét đã xác nhận để đánh giá tình trạng FinShop."}
          </p>
        ) : (
          <div className="space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <div className="text-xs font-bold text-slate-800">
                  Bất thường phát hiện trực tiếp từ FinShop LIVE ({sortedAnomalies.length})
                </div>
                <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-[11px] font-semibold">
                  <button
                    type="button"
                    onClick={() => setShowRecovered(false)}
                    className={`rounded-md px-2 py-0.5 transition ${
                      !showRecovered ? "bg-white text-slate-900 shadow-2xs" : "text-slate-600"
                    }`}
                  >
                    Đang mở ({activeCount})
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowRecovered(true)}
                    className={`rounded-md px-2 py-0.5 transition ${
                      showRecovered ? "bg-white text-slate-900 shadow-2xs" : "text-slate-600"
                    }`}
                  >
                    Tất cả ({anomalies.length})
                  </button>
                </div>
              </div>
              {sortedAnomalies.length > 5 && (
                <button
                  type="button"
                  onClick={() => setShowAllAnomalies((v) => !v)}
                  className="text-xs font-semibold text-blue-700 hover:underline"
                >
                  {showAllAnomalies
                    ? "Thu gọn danh sách"
                    : `Xem thêm ${sortedAnomalies.length - 5} cảnh báo khác`}
                </button>
              )}
            </div>

            {visibleAnomalies.length === 0 && (
              <p className="text-xs text-slate-700">
                {currentScan ? "Không có sự cố đang mở trong kết quả quét." : "Danh sách có thể chưa phản ánh trạng thái hiện tại."}
              </p>
            )}
            {visibleAnomalies.map((a) => {
              const titleVi = a.title_vi ?? labelAnomalyType(a.anomaly_type);
              const stateVi = labelLifecycleState(a.lifecycle_state);
              const sevVi = labelSeverity(a.severity);
              const descVi = humanizeAnomalyRationale(a.rationale, a.anomaly_type);

              return (
                <div
                  key={a.id}
                  className="mc-activity-enter relative overflow-hidden rounded-xl border border-slate-200 bg-white p-4 pl-5 text-xs shadow-2xs"
                >
                  <span
                    className={`absolute inset-y-0 left-0 w-1.5 ${
                      a.lifecycle_state === "RECOVERED"
                        ? "bg-emerald-500"
                        : a.severity === "CRITICAL" || a.severity === "HIGH"
                          ? "bg-rose-500"
                          : "bg-amber-500"
                    }`}
                  />
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-extrabold text-slate-900">{titleVi}</span>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${lifecycleBadgeClass(a.lifecycle_state)}`}
                        >
                          {stateVi}
                        </span>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${severityBadgeClass(a.severity)}`}
                        >
                          Mức độ: {sevVi}
                        </span>
                        {a.affected_order_id && (
                          <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[10px] font-semibold text-slate-700">
                            Đơn {a.affected_order_id}
                          </span>
                        )}
                      </div>
                      <p className="text-xs leading-relaxed text-slate-600">{descVi}</p>
                    </div>
                    {a.linked_case_id && (IS_PRODUCTION_UI ? (
                      <span className="text-xs font-mono text-slate-600">{a.linked_case_id}</span>
                    ) : (
                      <Link
                        href={`/demo?tab=agent-console&source=mission-control&case=${encodeURIComponent(a.linked_case_id)}`}
                        className="mc-card-lift shrink-0 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-bold text-blue-800 hover:bg-blue-100"
                      >
                        Xem luồng 6 Agent →
                      </Link>
                    ))}
                  </div>

                  {/* Clean 5-Step Vietnamese Progress Bar */}
                  <div className="mt-3 grid grid-cols-5 gap-1.5">
                    {COMPACT_STEPS.map((st, idx) => {
                      const done = a.timeline.some(
                        (t) => t.completed && (st.match as readonly string[]).includes(t.stage),
                      );
                      return (
                        <div
                          key={st.key}
                          className={`flex items-center gap-1.5 rounded-lg border px-2 py-1 text-[11px] font-semibold ${
                            done
                              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                              : "border-slate-200/80 bg-slate-50 text-slate-400"
                          }`}
                        >
                          <span
                            className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ${
                              done ? "bg-emerald-500 text-white" : "bg-slate-200 text-slate-500"
                            }`}
                          >
                            {done ? "✓" : idx + 1}
                          </span>
                          <span className="truncate">{st.label}</span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </Panel>
  );
}
