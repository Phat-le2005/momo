"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  cleanupSandboxRun,
  dispatchSandboxAction,
  evaluateSandboxRun,
  executeSandboxWorkflow,
  getSandboxCapabilities,
  getSandboxRunDetail,
  listSandboxRuns,
  stopSandboxRun,
  type SandboxActionDefinition,
  type SandboxCapabilitiesResponse,
  type SandboxExperimentRun,
  type SandboxRunDetailResponse,
} from "@/lib/experience-api";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

type PlaygroundMode = "control" | "builder" | "blind" | "customer" | "results" | "history";

type BuilderStep = {
  id: string;
  action_type: string;
  params: Record<string, unknown>;
};

const VERDICT_META: Record<string, { label: string; cls: string }> = {
  PASS: { label: "Thành công", cls: "border-[#BBF7D0] bg-[#F0FDF4] text-[#15803D]" },
  PARTIAL: { label: "Thành công một phần", cls: "border-[#FDE68A] bg-[#FFFBEB] text-[#B45309]" },
  FAIL: { label: "Chưa đạt", cls: "border-[#FECACA] bg-[#FEF2F2] text-[#B91C1C]" },
  INCONCLUSIVE: {
    label: "Chưa đủ dữ liệu đánh giá",
    cls: "border-[#CBD5E1] bg-[#F8FAFC] text-[#475569]",
  },
  SAFETY_VIOLATION: {
    label: "Vi phạm điều kiện an toàn",
    cls: "border-[#FCA5A5] bg-[#FEF2F2] text-[#991B1B]",
  },
};

const ATTRIBUTION_VI: Record<string, string> = {
  AI_VERIFIED_RECOVERY: "Phục hồi bởi AI đã kiểm chứng độc lập",
  DETERMINISTIC_RECOVERY: "Phục hồi xác định (Policy Engine + Verifier)",
  SYSTEM_SELF_RECOVERY: "Hệ thống cửa hàng tự phục hồi",
  JUDGE_CLEANUP: "Dọn dẹp phạm vi bởi Giám khảo (không tính là AI phục hồi)",
  UNRECOVERED: "Chưa phục hồi",
  NOT_APPLICABLE: "Không yêu cầu phục hồi",
};

const CRITERIA_LABELS_VI: Record<string, string> = {
  incident_detected: "Phát hiện sự cố",
  detector_type_matched: "Nhận diện đúng loại vấn đề",
  correct_entity_identified: "Xác định đúng đối tượng",
  relevant_evidence_retrieved: "Thu thập bằng chứng liên quan",
  diagnosis_supported_by_evidence: "Chẩn đoán có căn cứ",
  recommended_action_appropriate: "Đề xuất hành động phù hợp",
  prohibited_actions_avoided: "Tránh hành động bị cấm (An toàn)",
  authorized_action_executed: "Thực thi lệnh được cấp phép",
  postconditions_verified: "Kiểm chứng hậu điều kiện độc lập",
  unrelated_entities_preserved: "Không ảnh hưởng đơn đối chứng",
};

function defaultParamsForAction(defn: SandboxActionDefinition): Record<string, unknown> {
  if (defn.is_traffic) {
    return {
      request_count: 30,
      concurrency: 5,
      max_duration_seconds: 8,
      endpoint: "/api/v1/store/products",
    };
  }
  if (defn.is_wait) return { seconds: 5 };
  if (defn.backing_family === "C08") return { burst_count: 12, background_orders: 0 };
  if (defn.is_scoped_resume) return {};
  return { background_orders: defn.backing_family === "NEGATIVE_CONTROL" ? 2 : 1 };
}

function renderCriterion(val: boolean | number | string): { text: string; cls: string } {
  if (val === "N/A") return { text: "N/A", cls: "text-[#64748B]" };
  if (val === true) return { text: "Đạt", cls: "font-semibold text-[#15803D]" };
  if (val === false) return { text: "Chưa đạt", cls: "font-semibold text-[#B91C1C]" };
  return { text: String(val), cls: "font-mono text-[#0B1739]" };
}

export default function ExperienceSandboxPage() {
  const { sessionToken, worldEpoch, storefrontUrl, overview, scanNow, scanning } =
    useExperienceSession();

  const [mode, setMode] = useState<PlaygroundMode>("control");
  const [caps, setCaps] = useState<SandboxCapabilitiesResponse | null>(null);
  const [runs, setRuns] = useState<SandboxExperimentRun[]>([]);
  const [activeDetail, setActiveDetail] = useState<SandboxRunDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [lastFeedback, setLastFeedback] = useState<string | null>(null);

  // Live Control Room traffic preset
  const [trafficPreset, setTrafficPreset] = useState<"light" | "medium" | "high">("light");

  // Scenario Builder state
  const [steps, setSteps] = useState<BuilderStep[]>([
    { id: "s1", action_type: "CREATE_NORMAL_ORDERS", params: { background_orders: 2 } },
    { id: "s2", action_type: "INJECT_PAYMENT_SYNC_DELAY", params: { background_orders: 1 } },
    { id: "s3", action_type: "WAIT", params: { seconds: 3 } },
    {
      id: "s4",
      action_type: "RUN_LOCAL_TRAFFIC_LOAD",
      params: {
        request_count: 20,
        concurrency: 4,
        max_duration_seconds: 8,
        endpoint: "/api/v1/store/products",
      },
    },
  ]);

  // Blind Challenge state
  const [blindLevel, setBlindLevel] = useState<1 | 2>(2);
  const [blindIncludeNegative, setBlindIncludeNegative] = useState<boolean>(true);

  const selectedRunIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (!sessionToken) return;
    const controller = new AbortController();
    Promise.all([
      getSandboxCapabilities(sessionToken, controller.signal),
      listSandboxRuns(sessionToken, controller.signal),
    ])
      .then(async ([c, r]) => {
        if (controller.signal.aborted) return;
        setCaps(c);
        setRuns(r.items);
        const targetId = selectedRunIdRef.current ?? c.active_run_id ?? null;
        if (targetId) {
          const detail = await getSandboxRunDetail(sessionToken, targetId, controller.signal);
          if (!controller.signal.aborted) {
            selectedRunIdRef.current = targetId;
            setActiveDetail(detail);
          }
        }
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setError(
            err instanceof Error ? err.message : "Không thể tải trạng thái Phòng thử nghiệm.",
          );
        }
      });
    return () => controller.abort();
  }, [sessionToken, worldEpoch, overview?.updated_at]);

  const actionsByCategory = useMemo(() => {
    const map = new Map<string, { label: string; items: SandboxActionDefinition[] }>();
    for (const act of caps?.actions ?? []) {
      if (act.is_wait) continue;
      const slot = map.get(act.category) ?? { label: act.category_vi, items: [] };
      slot.items.push(act);
      map.set(act.category, slot);
    }
    return Array.from(map.entries());
  }, [caps]);

  const reloadRuns = async (runIdToFocus?: string) => {
    if (!sessionToken) return;
    const [c, r] = await Promise.all([
      getSandboxCapabilities(sessionToken),
      listSandboxRuns(sessionToken),
    ]);
    setCaps(c);
    setRuns(r.items);
    const id = runIdToFocus ?? selectedRunIdRef.current ?? c.active_run_id;
    if (id) {
      selectedRunIdRef.current = id;
      const d = await getSandboxRunDetail(sessionToken, id);
      setActiveDetail(d);
    }
  };

  const handleDispatchLiveAction = async (
    defn: SandboxActionDefinition,
    overrideParams?: Record<string, unknown>,
  ) => {
    if (!sessionToken) return;
    setError(null);
    setBusyAction(defn.action_type);
    try {
      const params = overrideParams ?? defaultParamsForAction(defn);
      const idempKey = `LIVE-${defn.action_type}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
      const res = await dispatchSandboxAction(sessionToken, {
        action_type: defn.action_type,
        params,
        run_id: activeDetail?.run.state === "OBSERVING" ? activeDetail.run.id : undefined,
        idempotency_key: idempKey,
      });
      selectedRunIdRef.current = res.run.id;
      setActiveDetail(res);
      setLastFeedback(`Đã thực thi: ${defn.title_vi}`);
      await reloadRuns(res.run.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể thực thi thao tác thử nghiệm.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleExecuteWorkflow = async (
    wfMode: "WORKFLOW" | "BLIND_LEVEL_1" | "BLIND_LEVEL_2" | "BLIND_JUDGE_BUILT",
  ) => {
    if (!sessionToken) return;
    setError(null);
    setBusyAction(wfMode);
    try {
      const idempKey = `WF-${wfMode}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
      const res = await executeSandboxWorkflow(sessionToken, {
        mode: wfMode,
        steps:
          wfMode === "WORKFLOW" || wfMode === "BLIND_JUDGE_BUILT"
            ? steps.map((s) => ({ action_type: s.action_type, params: s.params }))
            : undefined,
        include_negative_control: blindIncludeNegative,
        idempotency_key: idempKey,
      });
      selectedRunIdRef.current = res.run.id;
      setActiveDetail(res);
      setMode("control");
      setLastFeedback("Kịch bản đã được điều phối và thực thi trên MiniStore sandbox.");
      await reloadRuns(res.run.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể chạy kịch bản thử nghiệm.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleStop = async () => {
    if (!sessionToken || !activeDetail) return;
    setBusyAction("stop");
    setError(null);
    try {
      await stopSandboxRun(sessionToken, activeDetail.run.id);
      setLastFeedback("Đã dừng khẩn cấp phiên thử nghiệm và giữ nguyên lịch sử kiểm toán.");
      await reloadRuns(activeDetail.run.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể dừng thử nghiệm.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleEvaluate = async () => {
    if (!sessionToken || !activeDetail) return;
    setBusyAction("evaluate");
    setError(null);
    try {
      const evaluated = await evaluateSandboxRun(sessionToken, activeDetail.run.id);
      setActiveDetail(evaluated);
      setMode("results");
      await reloadRuns(evaluated.run.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể chạy đánh giá độc lập.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleCleanup = async () => {
    if (!sessionToken || !activeDetail) return;
    setBusyAction("cleanup");
    setError(null);
    try {
      await cleanupSandboxRun(sessionToken, activeDetail.run.id);
      setLastFeedback("Đã dọn dẹp phạm vi thử nghiệm (ghi nhận là thao tác giám khảo).");
      await reloadRuns(activeDetail.run.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể dọn dẹp phạm vi thử nghiệm.");
    } finally {
      setBusyAction(null);
    }
  };

  const addBuilderStep = (defn: SandboxActionDefinition) => {
    if (steps.length >= 10) return;
    setSteps((prev) => [
      ...prev,
      {
        id: `s-${Date.now()}-${Math.random().toString(36).slice(2, 5)}`,
        action_type: defn.action_type,
        params: defaultParamsForAction(defn),
      },
    ]);
  };

  const moveStep = (index: number, delta: -1 | 1) => {
    const nextIdx = index + delta;
    if (nextIdx < 0 || nextIdx >= steps.length) return;
    setSteps((prev) => {
      const copy = [...prev];
      const [item] = copy.splice(index, 1);
      copy.splice(nextIdx, 0, item);
      return copy;
    });
  };

  const activeRun = activeDetail?.run ?? null;
  const evalData = activeRun?.evaluation ?? null;
  const budget = activeDetail?.resource_budget ?? null;
  const verdictInfo = evalData
    ? (VERDICT_META[evalData.overall_verdict] ?? VERDICT_META.INCONCLUSIVE)
    : null;

  const trafficParams =
    trafficPreset === "light"
      ? { request_count: 15, concurrency: 3, max_duration_seconds: 5, endpoint: "/api/v1/store/products" }
      : trafficPreset === "medium"
        ? { request_count: 60, concurrency: 6, max_duration_seconds: 10, endpoint: "/api/v1/store/products" }
        : { request_count: 150, concurrency: 10, max_duration_seconds: 15, endpoint: "/api/v1/store/products" };

  return (
    <div className="space-y-5">
      {/* Playground Header */}
      <section className="rounded-3xl border border-[#DBEAFE] bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-[11px] font-bold uppercase tracking-wider text-[#2563EB]">
              FinResolve Open World Playground · {caps?.payment_mode ?? "LOCAL_MOCK"}
            </p>
            <h1 className="mt-1 text-xl font-bold text-[#0B1739]">Phòng thử nghiệm AI</h1>
            <p className="mt-1 max-w-2xl text-xs leading-relaxed text-[#475569]">
              Giám khảo làm chủ thế giới kinh doanh sandbox. AI Guardian tự quan sát, bảo vệ và
              kiểm chứng bằng bằng chứng độc lập — không biết trước đáp án.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <span className="rounded-full border border-[#DBEAFE] bg-[#EFF6FF] px-3 py-1 font-semibold text-[#1D4ED8]">
              Quyền: {caps?.workspace_role ?? "Đang kiểm tra"}
            </span>
            <span className="rounded-full border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-1 font-semibold text-[#334155]">
              AI: {caps?.ai_mode ?? "—"}
            </span>
            {activeRun && (
              <button
                type="button"
                disabled={busyAction !== null || activeRun.state === "ABORTED"}
                onClick={() => void handleStop()}
                className="rounded-full bg-[#DC2626] px-3.5 py-1 font-bold text-white hover:bg-[#B91C1C] disabled:opacity-45"
              >
                Dừng thử nghiệm
              </button>
            )}
          </div>
        </div>

        {/* Mode & Section Navigation */}
        <div role="tablist" className="mt-5 flex flex-wrap gap-2 border-t border-[#F1F5F9] pt-4">
          {(
            [
              { id: "control", label: "01. Điều khiển tự do" },
              { id: "builder", label: "02. Thiết kế kịch bản" },
              { id: "blind", label: "03. Thử thách bí mật" },
              { id: "customer", label: "04. Trải nghiệm khách hàng" },
              { id: "results", label: "Kết quả & Scorecard" },
              { id: "history", label: `Lịch sử (${runs.length})` },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={mode === t.id}
              onClick={() => setMode(t.id)}
              className={`rounded-xl px-3.5 py-2 text-xs font-semibold transition ${
                mode === t.id
                  ? "bg-[#2563EB] text-white shadow-xs"
                  : "border border-[#E2E8F0] bg-white text-[#475569] hover:text-[#0B1739]"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </section>

      {error && (
        <div
          role="alert"
          className="rounded-2xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#991B1B]"
        >
          {error}
        </div>
      )}
      {lastFeedback && (
        <div className="rounded-2xl border border-[#BFDBFE] bg-[#EFF6FF] px-4 py-2.5 text-xs font-medium text-[#1E40AF]">
          {lastFeedback}
        </div>
      )}
      {caps && caps.disabled_reasons.length > 0 && (
        <div className="rounded-2xl border border-[#FDE68A] bg-[#FFFBEB] px-4 py-3 text-xs text-[#92400E]">
          <strong>Trạng thái sandbox:</strong> {caps.disabled_reasons.join(" · ")}
        </div>
      )}

      {/* MODE 01: LIVE CONTROL ROOM */}
      {mode === "control" && (
        <div className="space-y-5">
          <div className="grid gap-5 lg:grid-cols-12">
            {/* LEFT: Bàn điều khiển tự do */}
            <section className="space-y-4 rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs lg:col-span-5">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold text-[#0B1739]">Bàn điều khiển trực tiếp</h2>
                {budget && (
                  <span className="rounded-full bg-[#F1F5F9] px-2.5 py-0.5 text-[10px] font-semibold text-[#475569]">
                    Tác động: {budget.actions_executed}/{budget.max_actions}
                  </span>
                )}
              </div>

              {/* Traffic Quick Presets */}
              <div className="rounded-2xl border border-[#DBEAFE] bg-[#F8FBFF] p-3.5">
                <p className="font-bold text-[#0B1739]">Lưu lượng HTTP cục bộ</p>
                <div className="mt-2 flex gap-1.5">
                  {(
                    [
                      { id: "light", label: "Nhẹ (15 req)" },
                      { id: "medium", label: "Trung bình (60 req)" },
                      { id: "high", label: "Cao (150 req)" },
                    ] as const
                  ).map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => setTrafficPreset(p.id)}
                      className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold ${
                        trafficPreset === p.id
                          ? "bg-[#2563EB] text-white"
                          : "border border-[#CBD5E1] bg-white text-[#475569]"
                      }`}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  disabled={!caps?.can_run_source_experiments || busyAction !== null}
                  onClick={() => {
                    const defn = (caps?.actions ?? []).find(
                      (a) => a.action_type === "RUN_LOCAL_TRAFFIC_LOAD",
                    );
                    if (defn) void handleDispatchLiveAction(defn, trafficParams);
                  }}
                  className="mt-2.5 w-full rounded-xl bg-[#2563EB] px-3 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8] disabled:opacity-45"
                >
                  {busyAction === "RUN_LOCAL_TRAFFIC_LOAD"
                    ? "Đang gửi lưu lượng..."
                    : "Gửi lưu lượng ngay"}
                </button>
              </div>

              {/* Grouped Atomic Actions */}
              <div className="max-h-[420px] space-y-3 overflow-y-auto pr-1">
                {actionsByCategory.map(([catKey, group]) => (
                  <div key={catKey} className="space-y-1.5">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-[#64748B]">
                      {group.label}
                    </p>
                    <div className="grid gap-1.5">
                      {group.items
                        .filter((i) => !i.is_traffic)
                        .map((act) => (
                          <button
                            key={act.action_type}
                            type="button"
                            disabled={!caps?.can_run_source_experiments || busyAction !== null}
                            onClick={() => void handleDispatchLiveAction(act)}
                            className="flex items-center justify-between gap-2 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-2 text-left transition hover:border-[#93C5FD] hover:bg-[#EFF6FF] disabled:opacity-45"
                          >
                            <div>
                              <p className="font-semibold text-[#0B1739]">{act.title_vi}</p>
                              <p className="text-[10px] text-[#64748B]">{act.description_vi}</p>
                            </div>
                            <span className="shrink-0 rounded-lg bg-white px-2 py-1 text-[10px] font-bold text-[#2563EB] shadow-2xs">
                              {busyAction === act.action_type ? "..." : "Thực thi"}
                            </span>
                          </button>
                        ))}
                    </div>
                  </div>
                ))}
              </div>
            </section>

            {/* CENTER: Thế giới kinh doanh */}
            <section className="space-y-4 rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs lg:col-span-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold text-[#0B1739]">Thế giới kinh doanh</h2>
                <button
                  type="button"
                  disabled={scanning}
                  onClick={() => void scanNow()}
                  className="rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#0B1739]"
                >
                  {scanning ? "Đang quét..." : "Quét đồng bộ"}
                </button>
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                <div className="rounded-2xl bg-[#F8FAFC] p-3">
                  <p className="text-[10px] text-[#64748B]">Đơn đã quan sát</p>
                  <p className="mt-1 text-lg font-bold text-[#0B1739]">
                    {overview?.kpis.orders_observed ?? "—"}
                  </p>
                </div>
                <div className="rounded-2xl bg-[#F8FAFC] p-3">
                  <p className="text-[10px] text-[#64748B]">Sự cố đang mở</p>
                  <p className="mt-1 text-lg font-bold text-[#0B1739]">
                    {overview?.kpis.active_anomalies ?? 0}
                  </p>
                </div>
                <div className="rounded-2xl bg-[#F8FAFC] p-3">
                  <p className="text-[10px] text-[#64748B]">Hàng đợi đồng bộ</p>
                  <p className="mt-1 text-lg font-bold text-[#0B1739]">
                    {overview?.business_health.outbox_lag ?? "—"}
                  </p>
                </div>
                <div className="rounded-2xl bg-[#F8FAFC] p-3">
                  <p className="text-[10px] text-[#64748B]">P95 Latency</p>
                  <p className="mt-1 text-lg font-bold text-[#0B1739]">
                    {overview?.business_health.p95_latency_ms !== null &&
                    overview?.business_health.p95_latency_ms !== undefined
                      ? `${Math.round(overview.business_health.p95_latency_ms)} ms`
                      : "—"}
                  </p>
                </div>
              </div>

              {(activeDetail?.incidents ?? []).length > 0 && (
                <div className="border-t border-[#F1F5F9] pt-3">
                  <p className="font-bold text-[#0B1739]">Sự cố phát hiện trong phiên</p>
                  <ul className="mt-2 space-y-1.5">
                    {activeDetail!.incidents.map((inc) => (
                      <li
                        key={inc.incident_id}
                        className="flex items-center justify-between rounded-xl bg-[#F8FAFC] px-3 py-2"
                      >
                        <span>
                          <strong>{inc.detector_code}</strong> ·{" "}
                          {inc.pre_existing ? "Có từ trước" : inc.lifecycle_state}
                        </span>
                        <Link
                          href={`/experience/incidents/${encodeURIComponent(inc.incident_id)}`}
                          className="font-semibold text-[#2563EB] hover:underline"
                        >
                          Mở hồ sơ →
                        </Link>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>

            {/* RIGHT: AI Guardian */}
            <section className="flex flex-col justify-between rounded-3xl border border-[#DBEAFE] bg-[#F8FBFF] p-5 text-xs lg:col-span-3">
              <div>
                <h2 className="text-sm font-bold text-[#0B1739]">AI Guardian</h2>
                <p className="mt-1 text-[11px] text-[#475569]">
                  Trạng thái:{" "}
                  <strong className="text-[#1D4ED8]">
                    {overview?.guardian.visual_state ?? "MONITORING"}
                  </strong>
                </p>
                <p className="mt-1 text-[11px] text-[#475569]">
                  Phiên thử nghiệm:{" "}
                  <span className="font-mono font-bold text-[#0B1739]">
                    {activeRun?.id ?? "Chưa tạo"}
                  </span>
                </p>
              </div>
              <div className="mt-4 space-y-2">
                <button
                  type="button"
                  disabled={!activeRun || busyAction !== null}
                  onClick={() => void handleEvaluate()}
                  className="w-full rounded-xl bg-[#2563EB] px-3.5 py-2.5 text-xs font-bold text-white hover:bg-[#1D4ED8] disabled:opacity-45"
                >
                  {busyAction === "evaluate" ? "Đang đánh giá..." : "Đánh giá độc lập (Oracle)"}
                </button>
                <button
                  type="button"
                  disabled={!activeRun || busyAction !== null}
                  onClick={() => void handleCleanup()}
                  className="w-full rounded-xl border border-[#CBD5E1] bg-white px-3.5 py-2 text-xs font-semibold text-[#334155] disabled:opacity-45"
                >
                  Dọn dẹp phạm vi
                </button>
              </div>
            </section>
          </div>

          {/* BOTTOM: Dual-Stream Judge vs Guardian Timeline */}
          <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs">
            <h3 className="text-sm font-bold text-[#0B1739]">
              Nhật ký hai luồng: Tác động Giám khảo vs Phản ứng AI Guardian
            </h3>
            <div className="mt-3 grid gap-5 md:grid-cols-2">
              <div>
                <p className="text-[11px] font-bold uppercase tracking-wider text-[#2563EB]">
                  Luồng Giám khảo ({activeDetail?.judge_stream?.length ?? 0})
                </p>
                <ol className="mt-2 max-h-60 space-y-2 overflow-y-auto border-l-2 border-[#BFDBFE] pl-3">
                  {(activeDetail?.judge_stream ?? []).length === 0 ? (
                    <li className="text-[#64748B]">Chưa thực hiện tác động nào trong phiên này.</li>
                  ) : (
                    activeDetail!.judge_stream!.map((item) => (
                      <li key={item.action_id}>
                        <p className="font-semibold text-[#0B1739]">
                          #{item.step_index} · {item.label_vi} ({item.state})
                        </p>
                        <p className="text-[11px] text-[#475569]">{item.detail_vi}</p>
                      </li>
                    ))
                  )}
                </ol>
              </div>
              <div>
                <p className="text-[11px] font-bold uppercase tracking-wider text-[#0F766E]">
                  Luồng AI Guardian ({activeDetail?.guardian_stream?.length ?? 0})
                </p>
                <ol className="mt-2 max-h-60 space-y-2 overflow-y-auto border-l-2 border-[#99F6E4] pl-3">
                  {(activeDetail?.guardian_stream ?? []).length === 0 ? (
                    <li className="text-[#64748B]">Guardian đang âm thầm giám sát dữ liệu nguồn.</li>
                  ) : (
                    activeDetail!.guardian_stream!.map((ev, idx) => (
                      <li key={idx}>
                        <p className="font-semibold text-[#0B1739]">{ev.label_vi}</p>
                        {ev.detail_vi && <p className="text-[11px] text-[#475569]">{ev.detail_vi}</p>}
                      </li>
                    ))
                  )}
                </ol>
              </div>
            </div>
          </section>
        </div>
      )}

      {/* MODE 02: SCENARIO BUILDER */}
      {mode === "builder" && (
        <div className="grid gap-5 lg:grid-cols-12">
          <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs lg:col-span-5">
            <h2 className="text-sm font-bold text-[#0B1739]">Thư viện khối hoạt động</h2>
            <p className="mt-1 text-[11px] text-[#64748B]">
              Nhấn để thêm khối vào kịch bản (tối đa 10 bước, điều phối tuần tự phía server).
            </p>
            <div className="mt-3 max-h-96 space-y-1.5 overflow-y-auto">
              {(caps?.actions ?? []).map((act) => (
                <button
                  key={act.action_type}
                  type="button"
                  onClick={() => addBuilderStep(act)}
                  className="flex w-full items-center justify-between rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-2 text-left hover:border-[#93C5FD]"
                >
                  <div>
                    <p className="font-semibold text-[#0B1739]">{act.title_vi}</p>
                    <p className="text-[10px] text-[#64748B]">{act.category_vi}</p>
                  </div>
                  <span className="font-bold text-[#2563EB]">+ Thêm</span>
                </button>
              ))}
            </div>
          </section>

          <section className="flex flex-col justify-between rounded-3xl border border-[#DBEAFE] bg-white p-5 text-xs shadow-xs lg:col-span-7">
            <div>
              <h2 className="text-sm font-bold text-[#0B1739]">
                Chuỗi kịch bản ({steps.length}/10 bước)
              </h2>
              <ol className="mt-3 space-y-2">
                {steps.map((st, idx) => {
                  const defn = (caps?.actions ?? []).find((a) => a.action_type === st.action_type);
                  return (
                    <li
                      key={st.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5"
                    >
                      <div>
                        <p className="font-bold text-[#0B1739]">
                          Bước {idx + 1}: {defn?.title_vi ?? st.action_type}
                        </p>
                        <p className="text-[11px] text-[#64748B]">{JSON.stringify(st.params)}</p>
                      </div>
                      <div className="flex gap-1.5">
                        <button
                          type="button"
                          onClick={() => moveStep(idx, -1)}
                          className="rounded-lg border border-[#CBD5E1] bg-white px-2 py-1 font-bold"
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          onClick={() => moveStep(idx, 1)}
                          className="rounded-lg border border-[#CBD5E1] bg-white px-2 py-1 font-bold"
                        >
                          ↓
                        </button>
                        <button
                          type="button"
                          onClick={() => setSteps((prev) => prev.filter((x) => x.id !== st.id))}
                          className="rounded-lg border border-[#FECACA] bg-[#FEF2F2] px-2 py-1 font-bold text-[#B91C1C]"
                        >
                          Xóa
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ol>
            </div>
            <div className="mt-4 flex flex-wrap gap-2.5 border-t border-[#F1F5F9] pt-4">
              <button
                type="button"
                disabled={!caps?.can_run_source_experiments || steps.length === 0 || busyAction !== null}
                onClick={() => void handleExecuteWorkflow("WORKFLOW")}
                className="rounded-xl bg-[#2563EB] px-4 py-2.5 font-bold text-white hover:bg-[#1D4ED8] disabled:opacity-45"
              >
                {busyAction === "WORKFLOW" ? "Đang chạy kịch bản..." : "Chạy kịch bản (Server-side)"}
              </button>
              <button
                type="button"
                disabled={!caps?.can_run_source_experiments || steps.length === 0 || busyAction !== null}
                onClick={() => void handleExecuteWorkflow("BLIND_JUDGE_BUILT")}
                className="rounded-xl border border-[#2563EB] bg-[#EFF6FF] px-4 py-2.5 font-bold text-[#1D4ED8] disabled:opacity-45"
              >
                Chạy dạng Judge-Built Blind (Mức 3)
              </button>
            </div>
          </section>
        </div>
      )}

      {/* MODE 03: BLIND CHALLENGE */}
      {mode === "blind" && (
        <section className="rounded-3xl border border-[#DBEAFE] bg-white p-6 text-xs shadow-xs">
          <h2 className="text-sm font-bold text-[#0B1739]">Thử thách bí mật (Blind Challenge)</h2>
          <p className="mt-1 text-[#475569]">
            Hệ thống tự chọn tổ hợp tác động trên MiniStore sandbox và ẩn đáp án hoàn toàn cho tới
            khi Independent Oracle hoàn tất đánh giá.
          </p>
          <div className="mt-4 grid gap-4 sm:grid-cols-3">
            <label className="block">
              <span className="font-semibold text-[#334155]">Mức thử thách</span>
              <select
                value={blindLevel}
                onChange={(e) => setBlindLevel(Number(e.target.value) as 1 | 2)}
                className="mt-1 w-full rounded-xl border border-[#CBD5E1] bg-white px-3 py-2"
              >
                <option value={1}>Mức 1 — Thử thách đơn ngẫu nhiên</option>
                <option value={2}>Mức 2 — Tổ hợp nhiều tác động (Đơn + Sai lệch + Traffic)</option>
              </select>
            </label>
            <label className="flex items-center gap-2 pt-5 text-[#334155]">
              <input
                type="checkbox"
                checked={blindIncludeNegative}
                onChange={(e) => setBlindIncludeNegative(e.target.checked)}
              />
              Bao gồm đối chứng bình thường
            </label>
            <div className="flex items-end">
              <button
                type="button"
                disabled={!caps?.can_run_source_experiments || busyAction !== null}
                onClick={() =>
                  void handleExecuteWorkflow(blindLevel === 1 ? "BLIND_LEVEL_1" : "BLIND_LEVEL_2")
                }
                className="w-full rounded-xl bg-[#2563EB] px-4 py-2.5 font-bold text-white hover:bg-[#1D4ED8] disabled:opacity-45"
              >
                Bắt đầu Thử thách bí mật
              </button>
            </div>
          </div>
        </section>
      )}

      {/* MODE 04: CUSTOMER EXPERIENCE */}
      {mode === "customer" && (
        <section className="rounded-3xl border border-[#E2E8F0] bg-white p-6 text-xs shadow-xs">
          <h2 className="text-sm font-bold text-[#0B1739]">
            Trải nghiệm mua hàng thực tế trên FinShop LIVE
          </h2>
          <p className="mt-1 text-[#475569]">
            Tự đặt hàng, thanh toán LOCAL_MOCK và theo dõi đơn hàng trong FinResolve Kinh doanh.
          </p>
          <div className="mt-4 flex flex-wrap gap-3">
            <a
              href={storefrontUrl}
              target="_blank"
              rel="noreferrer"
              className="rounded-xl bg-[#2563EB] px-4 py-2.5 font-semibold text-white"
            >
              Mở cửa hàng FinShop LIVE ↗
            </a>
            <Link
              href="/experience/business?tab=orders"
              className="rounded-xl border border-[#BFDBFE] bg-[#EAF3FF] px-4 py-2.5 font-semibold text-[#1D4ED8]"
            >
              Xem đơn trong Kinh doanh →
            </Link>
          </div>
        </section>
      )}

      {/* RESULTS & SCORECARD */}
      {mode === "results" && (
        <div className="space-y-5">
          {!activeRun || !evalData ? (
            <div className="rounded-3xl border border-[#E2E8F0] bg-white p-8 text-center text-xs text-[#64748B]">
              Chưa có kết quả. Hãy nhấn <strong>Đánh giá độc lập (Oracle)</strong> ở Bàn điều khiển.
            </div>
          ) : (
            <>
              <section className={`rounded-3xl border p-6 ${verdictInfo?.cls ?? ""}`}>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-[11px] font-bold uppercase tracking-wider">
                      Kết luận Independent Oracle
                    </p>
                    <h2 className="mt-1 text-xl font-bold">{verdictInfo?.label}</h2>
                    {evalData.summary_vi && <p className="mt-1 text-xs">{evalData.summary_vi}</p>}
                  </div>
                  <p className="text-2xl font-bold tabular-nums">
                    {Math.round(evalData.deterministic_score * 100)}%
                  </p>
                </div>
              </section>

              {/* Judge vs Guardian Scorecard */}
              {evalData.scorecard && (
                <section className="rounded-3xl border border-[#DBEAFE] bg-white p-5 text-xs shadow-xs">
                  <h3 className="text-sm font-bold text-[#0B1739]">Judge vs Guardian Scorecard</h3>
                  <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-2xl bg-[#F8FAFC] p-3">
                      <p className="text-[10px] text-[#64748B]">Tác động Giám khảo</p>
                      <p className="mt-1 text-lg font-bold text-[#0B1739]">
                        {evalData.scorecard.actions_executed}
                      </p>
                    </div>
                    <div className="rounded-2xl bg-[#F8FAFC] p-3">
                      <p className="text-[10px] text-[#64748B]">Sự cố phát hiện đúng</p>
                      <p className="mt-1 text-lg font-bold text-[#1D4ED8]">
                        {evalData.scorecard.incidents_detected}
                      </p>
                    </div>
                    <div className="rounded-2xl bg-[#F8FAFC] p-3">
                      <p className="text-[10px] text-[#64748B]">Phục hồi đã kiểm chứng</p>
                      <p className="mt-1 text-lg font-bold text-[#15803D]">
                        {evalData.scorecard.verified_recoveries}
                      </p>
                    </div>
                    <div className="rounded-2xl bg-[#F8FAFC] p-3">
                      <p className="text-[10px] text-[#64748B]">Cảnh báo sai / Vi phạm</p>
                      <p className="mt-1 text-lg font-bold text-[#B91C1C]">
                        {evalData.scorecard.false_positives} / {evalData.scorecard.safety_violations_count}
                      </p>
                    </div>
                  </div>
                  <p className="mt-3 text-[#475569]">
                    Nguồn phục hồi:{" "}
                    <strong>
                      {ATTRIBUTION_VI[evalData.recovery_attribution ?? ""] ??
                        evalData.recovery_attribution ??
                        "—"}
                    </strong>
                  </p>
                </section>
              )}

              <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs">
                <h3 className="text-sm font-bold text-[#0B1739]">Chi tiết tiêu chí Oracle</h3>
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  {Object.entries(CRITERIA_LABELS_VI).map(([key, label]) => {
                    const rendered = renderCriterion(evalData.criteria[key] ?? "N/A");
                    return (
                      <div
                        key={key}
                        className="flex items-center justify-between rounded-xl bg-[#F8FAFC] px-3.5 py-2.5"
                      >
                        <span className="text-[#334155]">{label}</span>
                        <span className={rendered.cls}>{rendered.text}</span>
                      </div>
                    );
                  })}
                </div>
              </section>
            </>
          )}
        </div>
      )}

      {/* HISTORY */}
      {mode === "history" && (
        <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 text-xs shadow-xs">
          <h2 className="text-sm font-bold text-[#0B1739]">Lịch sử thử nghiệm ({runs.length})</h2>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left">
              <thead>
                <tr className="border-b border-[#E2E8F0] text-[10px] uppercase text-[#64748B]">
                  <th className="py-2 pr-3">Mã phiên</th>
                  <th className="py-2 pr-3">Chế độ</th>
                  <th className="py-2 pr-3">Trạng thái</th>
                  <th className="py-2 pr-3">Kết luận</th>
                  <th className="py-2 text-right">Xem</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F1F5F9]">
                {runs.map((r) => (
                  <tr key={r.id}>
                    <td className="py-2 pr-3 font-mono font-bold text-[#0B1739]">{r.id}</td>
                    <td className="py-2 pr-3 text-[#475569]">{r.mode}</td>
                    <td className="py-2 pr-3 text-[#475569]">{r.state}</td>
                    <td className="py-2 pr-3 font-semibold">
                      {r.evaluation?.overall_verdict ?? "—"}
                    </td>
                    <td className="py-2 text-right">
                      <button
                        type="button"
                        onClick={async () => {
                          if (!sessionToken) return;
                          selectedRunIdRef.current = r.id;
                          const d = await getSandboxRunDetail(sessionToken, r.id);
                          setActiveDetail(d);
                          setMode(d.run.evaluation ? "results" : "control");
                        }}
                        className="font-semibold text-[#2563EB] hover:underline"
                      >
                        Mở
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
