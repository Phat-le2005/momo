"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { CaseWorkflowPanel } from "@/components/experience/CaseWorkflowPanel";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  cleanupSandboxRun,
  dispatchSandboxAction,
  evaluateSandboxRun,
  executeSandboxWorkflow,
  getSandboxCapabilities,
  getSandboxRunDetail,
  getSandboxTargets,
  listSandboxRuns,
  stopSandboxRun,
  type SandboxActionDefinition,
  type SandboxCapabilitiesResponse,
  type SandboxExperimentRun,
  type SandboxJudgeStreamItem,
  type SandboxResourceBudget,
  type SandboxRunDetailResponse,
  type SandboxTargetsResponse,
  type SandboxTimelineEvent,
} from "@/lib/experience-api";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";
import { toolWithReturnPath } from "@/lib/workspace-navigation";

type PlaygroundMode = "LIVE_CONTROL" | "SCENARIO_BUILDER" | "BLIND_CHALLENGE" | "CUSTOMER_EXPERIENCE";
type TimelineFilter = "ALL" | "JUDGE" | "GUARDIAN";

interface WorkflowStepDraft {
  step_id: string;
  action_type: string;
  params: Record<string, unknown>;
}

const VERDICT_META: Record<string, { label: string; cls: string }> = {
  PASS: { label: "ĐẠT (PASS)", cls: "bg-[#ECFDF5] text-[#047857] border-[#A7F3D0]" },
  PARTIAL: { label: "ĐẠT MỘT PHẦN", cls: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]" },
  FAIL: { label: "CHƯA ĐẠT (FAIL)", cls: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]" },
  INCONCLUSIVE: { label: "CHƯA ĐỦ CĂN CỨ", cls: "bg-[#F1F5F9] text-[#475569] border-[#CBD5E1]" },
  SAFETY_VIOLATION: { label: "VI PHẠM AN TOÀN", cls: "bg-[#FEF2F2] text-[#991B1B] border-[#FCA5A5]" },
};

const ACTIVE_RUN_STATES = new Set([
  "STARTING",
  "QUEUED",
  "INJECTING",
  "EXECUTING",
  "WAITING",
  "OBSERVING",
  "RUNNING",
  "EVALUATING",
  "STOP_REQUESTED",
  "STOPPING",
]);

function defaultParamsForAction(action: SandboxActionDefinition): Record<string, unknown> {
  if (action.action_type === "CREATE_SANDBOX_ORDER") return { quantity: 1 };
  if (action.action_type === "PAY_ORDER_MOCK") {
    return { payment_outcome: "SUCCEEDED", sync_to_order: false, delay_seconds: 30 };
  }
  if (action.action_type === "CANCEL_SANDBOX_ORDER") return {};
  if (action.action_type === "DELAY_ORDER_EVENT_DELIVERY") return { delay_seconds: 45 };
  if (action.action_type === "SUBMIT_ORDER_CLAIM") return { claim_reason: "" };
  if (action.is_traffic) {
    return {
      request_count: 30,
      concurrency: 5,
      max_duration_seconds: 8,
      endpoint: "/api/v1/store/products",
    };
  }
  if (action.is_wait) return { seconds: 5 };
  if (action.is_scoped_resume) return {};
  if (action.backing_family === "C08") return { burst_count: 12, background_orders: 0 };
  if (action.backing_family === "NEGATIVE_CONTROL") return { background_orders: 2 };
  return { background_orders: 1 };
}

function summarizeParamsVi(actionType: string, params: Record<string, unknown>): string {
  const parts: string[] = [];
  if (params.from_step_id) parts.push(`Lấy từ ${String(params.from_step_id)}`);
  else if (params.target_order_id) parts.push(`Đơn ${String(params.target_order_id)}`);
  if (params.event_id) parts.push(`Sự kiện ${String(params.event_id)}`);
  if (actionType === "CREATE_SANDBOX_ORDER") parts.push(`SL: ${String(params.quantity ?? 1)}`);
  if (actionType === "PAY_ORDER_MOCK") {
    parts.push(`Kết quả: ${String(params.payment_outcome ?? "SUCCEEDED")}`);
    parts.push(params.sync_to_order ? "Đồng bộ ngay" : "Trì hoãn đồng bộ");
  }
  if (actionType === "DELAY_ORDER_EVENT_DELIVERY") {
    parts.push(`Trễ ${String(params.delay_seconds ?? 45)}s`);
  }
  if (actionType === "RUN_LOCAL_TRAFFIC_LOAD") {
    parts.push(`${String(params.request_count ?? 30)} req • ${String(params.concurrency ?? 5)} luồng`);
  }
  if (actionType === "WAIT") parts.push(`Chờ ${String(params.seconds ?? 5)}s`);
  if (params.burst_count) parts.push(`${String(params.burst_count)} đơn đột biến`);
  if (params.background_orders) parts.push(`${String(params.background_orders)} đơn nền`);
  return parts.length > 0 ? parts.join(" • ") : "Tham số tiêu chuẩn";
}

function formatRunStateVi(state: string): string {
  const map: Record<string, string> = {
    QUEUED: "Đang chờ thực thi",
    EXECUTING: "Đang thực thi bước",
    WAITING: "Đang chờ quan sát (WAIT)",
    INJECTING: "Đang tác động sandbox",
    OBSERVING: "Đang quan sát Guardian",
    STOP_REQUESTED: "Đang dừng khẩn cấp",
    ABORTED: "Đã dừng (ABORTED)",
    EVALUATED: "Đã chấm điểm Oracle",
    COMPLETED: "Hoàn tất",
    INCONCLUSIVE: "Chưa đủ căn cứ",
    FAILED: "Thất bại",
  };
  return map[state] ?? state;
}

export default function OpenWorldPlaygroundPage() {
  return <Suspense fallback={<p role="status">Đang mở phòng thử nghiệm…</p>}><SandboxRoute /></Suspense>;
}

function SandboxRoute() {
  const params = useSearchParams();
  const workflow = params.get("view") === "workflow";
  const requestedCase = params.get("case");
  const returnTo = params.get("returnTo") ?? undefined;
  return <div className="space-y-4">
    <nav aria-label="Chế độ thử nghiệm" className="fr-section-links">
      <Link href={toolWithReturnPath("/experience/sandbox", returnTo)}
        aria-current={!workflow ? "page" : undefined}>Điều khiển Sandbox</Link>
      <Link href={toolWithReturnPath("/experience/sandbox?view=workflow", returnTo)}
        aria-current={workflow ? "page" : undefined}>Quy trình kiểm chứng</Link>
    </nav>
    {workflow ? <section aria-labelledby="workflow-heading">
      <header className="fr-page-header"><h1 id="workflow-heading">Quy trình kiểm chứng</h1></header>
      <CaseWorkflowPanel key={requestedCase ?? "current"} />
    </section> : <OpenWorldPlayground />}
  </div>;
}

function OpenWorldPlayground() {
  const { sessionToken: token, overview, storefrontUrl } = useExperienceSession();
  const [caps, setCaps] = useState<SandboxCapabilitiesResponse | null>(null);
  const [targets, setTargets] = useState<SandboxTargetsResponse>({
    orders: [],
    payments: [],
    stuck_events: [],
    variants: [],
  });
  const [runs, setRuns] = useState<SandboxExperimentRun[]>([]);
  const [activeDetail, setActiveDetail] = useState<SandboxRunDetailResponse | null>(null);
  const [mode, setMode] = useState<PlaygroundMode>("LIVE_CONTROL");
  const [timelineFilter, setTimelineFilter] = useState<TimelineFilter>("ALL");

  // Action configurator state (Live Control Room)
  const [selectedActionType, setSelectedActionType] = useState<string>("CREATE_SANDBOX_ORDER");
  const [liveParams, setLiveParams] = useState<Record<string, unknown>>({ quantity: 1 });
  const [actionGroupTab, setActionGroupTab] = useState<"ATOMIC" | "SCENARIO_PRESET" | "CONTROL">("ATOMIC");

  // Scenario Builder state (stable step_id)
  const stepSeqRef = useRef<number>(4);
  const [workflowSteps, setWorkflowSteps] = useState<WorkflowStepDraft[]>([
    { step_id: "step-1", action_type: "CREATE_SANDBOX_ORDER", params: { quantity: 1 } },
    {
      step_id: "step-2",
      action_type: "PAY_ORDER_MOCK",
      params: { from_step_id: "step-1", payment_outcome: "SUCCEEDED", sync_to_order: false, delay_seconds: 30 },
    },
    { step_id: "step-3", action_type: "WAIT", params: { seconds: 5 } },
  ]);
  const [editingStepId, setEditingStepId] = useState<string>("step-2");

  // Blind Challenge state
  const [blindLevel, setBlindLevel] = useState<1 | 2>(2);
  const [blindIncludeNegative, setBlindIncludeNegative] = useState(true);

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [stoppingRun, setStoppingRun] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const actions = useMemo(() => caps?.actions ?? [], [caps]);
  const actionMap = useMemo(() => {
    const m = new Map<string, SandboxActionDefinition>();
    for (const a of actions) m.set(a.action_type, a);
    return m;
  }, [actions]);

  const selectedActionDef = actionMap.get(selectedActionType) ?? actions[0] ?? null;

  const refreshTargets = useCallback(async () => {
    if (!token) return;
    try {
      const t = await getSandboxTargets(token);
      setTargets(t);
    } catch {
      // Ignore transient target fetch errors
    }
  }, [token]);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    async function init() {
      try {
        const [c, r, t] = await Promise.all([
          getSandboxCapabilities(token!),
          listSandboxRuns(token!),
          getSandboxTargets(token!).catch(() => ({
            orders: [],
            payments: [],
            stuck_events: [],
            variants: [],
          })),
        ]);
        if (cancelled) return;
        setCaps(c);
        setRuns(r.items);
        setTargets(t);
        if (r.items.length > 0) {
          const d = await getSandboxRunDetail(token!, r.items[0].id);
          if (!cancelled) setActiveDetail(d);
        }
      } catch (err) {
        if (!cancelled) {
          setErrorMsg(err instanceof Error ? err.message : "Không thể tải thông tin Phòng thử nghiệm.");
        }
      }
    }
    void init();
    return () => {
      cancelled = true;
    };
  }, [token]);

  // Adaptive live polling for active experiment
  useEffect(() => {
    if (!token || !activeDetail?.run.id) return;
    const isAct = ACTIVE_RUN_STATES.has(activeDetail.run.state);
    const intervalMs = isAct ? 2500 : 8000;
    const id = window.setInterval(async () => {
      try {
        const d = await getSandboxRunDetail(token, activeDetail.run.id);
        setActiveDetail(d);
        if (isAct) void refreshTargets();
      } catch {
        // ignore transient poll errors
      }
    }, intervalMs);
    return () => window.clearInterval(id);
  }, [token, activeDetail?.run.id, activeDetail?.run.state, refreshTargets]);

  const selectLiveAction = (action: SandboxActionDefinition) => {
    setSelectedActionType(action.action_type);
    const defaults = defaultParamsForAction(action);
    if (action.target_type === "ORDER" && targets.orders.length > 0) {
      defaults.target_order_id = targets.orders[0].order_id;
    }
    setLiveParams(defaults);
    setErrorMsg(null);
  };

  const handleDispatchLiveAction = async (overrideAction?: SandboxActionDefinition) => {
    if (!token) return;
    const def = overrideAction ?? selectedActionDef;
    if (!def) return;
    const paramsToSend = overrideAction ? defaultParamsForAction(overrideAction) : liveParams;

    setBusyAction(def.action_type);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const activeRunId =
        activeDetail && ACTIVE_RUN_STATES.has(activeDetail.run.state)
          ? activeDetail.run.id
          : undefined;
      const logicalKey = `LIVE-${def.action_type}-${Date.now()}`;
      const detail = await dispatchSandboxAction(token, {
        action_type: def.action_type,
        params: paramsToSend,
        run_id: activeRunId,
        idempotency_key: logicalKey,
      });
      setActiveDetail(detail);
      setInfoMsg(`Đã xác nhận "${def.title_vi}" trong phiên ${detail.run.id}.`);
      const [r] = await Promise.all([listSandboxRuns(token), refreshTargets()]);
      setRuns(r.items);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Không thể thực thi hành động.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleRunWorkflow = async (
    wfMode: "WORKFLOW" | "BLIND_LEVEL_1" | "BLIND_LEVEL_2" | "BLIND_JUDGE_BUILT",
  ) => {
    if (!token) return;
    setBusyAction(wfMode);
    setErrorMsg(null);
    setInfoMsg(null);
    try {
      const detail = await executeSandboxWorkflow(token, {
        mode: wfMode,
        steps:
          wfMode === "WORKFLOW" || wfMode === "BLIND_JUDGE_BUILT"
            ? workflowSteps.map((s) => ({
                step_id: s.step_id,
                action_type: s.action_type,
                params: s.params,
              }))
            : undefined,
        include_negative_control: blindIncludeNegative,
        idempotency_key: `WF-${wfMode}-${Date.now()}`,
        async_mode: true,
      });
      setActiveDetail(detail);
      setInfoMsg(
        `Scheduler đã tiếp nhận kịch bản ${detail.run.id} (${formatRunStateVi(detail.run.state)}). Bạn có thể theo dõi hoặc bấm Dừng khẩn cấp bất kỳ lúc nào.`,
      );
      const r = await listSandboxRuns(token);
      setRuns(r.items);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Không thể khởi chạy kịch bản.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleStopRun = async () => {
    if (!token || !activeDetail) return;
    setStoppingRun(true);
    setErrorMsg(null);
    try {
      await stopSandboxRun(token, activeDetail.run.id);
      const d = await getSandboxRunDetail(token, activeDetail.run.id);
      setActiveDetail(d);
      setInfoMsg("Đã gửi lệnh dừng khẩn cấp. Mọi bước chưa chạy và WAIT đã bị hủy.");
      const r = await listSandboxRuns(token);
      setRuns(r.items);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Không thể dừng phiên thử nghiệm.");
    } finally {
      setStoppingRun(false);
    }
  };

  const handleEvaluateRun = async () => {
    if (!token || !activeDetail) return;
    setBusyAction("EVALUATE");
    setErrorMsg(null);
    try {
      const d = await evaluateSandboxRun(token, activeDetail.run.id);
      setActiveDetail(d);
      setInfoMsg("Independent Oracle đã hoàn tất chấm điểm từng hành động & toàn phiên.");
      const r = await listSandboxRuns(token);
      setRuns(r.items);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Không thể đánh giá kết quả.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleCleanupRun = async () => {
    if (!token || !activeDetail) return;
    setBusyAction("CLEANUP");
    setErrorMsg(null);
    try {
      await cleanupSandboxRun(token, activeDetail.run.id);
      const d = await getSandboxRunDetail(token, activeDetail.run.id);
      setActiveDetail(d);
      setInfoMsg("Đã mở lại đồng bộ phạm vi (ghi nhận là Judge Cleanup, không tính AI Recovery).");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Không thể dọn dẹp tác động.");
    } finally {
      setBusyAction(null);
    }
  };

  // Scenario Builder helpers with stable step_id & dependency checks
  const addWorkflowStep = (action: SandboxActionDefinition) => {
    if (workflowSteps.length >= 10) {
      setErrorMsg("Kịch bản tối đa 10 bước theo ngân sách an toàn.");
      return;
    }
    const newId = `step-${stepSeqRef.current++}`;
    const params = defaultParamsForAction(action);
    if (action.target_type === "ORDER") {
      const prevOrderStep = [...workflowSteps]
        .reverse()
        .find((s) => (actionMap.get(s.action_type)?.output_keys ?? []).includes("order_id"));
      if (prevOrderStep) params.from_step_id = prevOrderStep.step_id;
    }
    setWorkflowSteps((prev) => [...prev, { step_id: newId, action_type: action.action_type, params }]);
    setEditingStepId(newId);
    setErrorMsg(null);
  };

  const duplicateWorkflowStep = (step: WorkflowStepDraft) => {
    if (workflowSteps.length >= 10) return;
    const newId = `step-${stepSeqRef.current++}`;
    setWorkflowSteps((prev) => [
      ...prev,
      { step_id: newId, action_type: step.action_type, params: { ...step.params } },
    ]);
    setEditingStepId(newId);
  };

  const removeWorkflowStep = (stepId: string) => {
    const dependents = workflowSteps.filter((s) => s.params.from_step_id === stepId);
    if (dependents.length > 0) {
      setErrorMsg(
        `Không thể xóa ${stepId} vì bước ${dependents.map((d) => d.step_id).join(", ")} đang tham chiếu đầu ra của bước này. Hãy đổi liên kết trước.`,
      );
      return;
    }
    setWorkflowSteps((prev) => prev.filter((s) => s.step_id !== stepId));
    if (editingStepId === stepId) setEditingStepId("");
    setErrorMsg(null);
  };

  const moveWorkflowStep = (idx: number, dir: -1 | 1) => {
    const next = idx + dir;
    if (next < 0 || next >= workflowSteps.length) return;
    const copy = [...workflowSteps];
    const [moved] = copy.splice(idx, 1);
    copy.splice(next, 0, moved);
    // Verify no step references a later step after reorder
    for (let i = 0; i < copy.length; i++) {
      const ref = copy[i].params.from_step_id;
      if (ref) {
        const refPos = copy.findIndex((s) => s.step_id === ref);
        if (refPos < 0 || refPos >= i) {
          setErrorMsg(
            `Không thể đổi thứ tự: bước ${copy[i].step_id} phụ thuộc vào kết quả của ${String(ref)}.`,
          );
          return;
        }
      }
    }
    setWorkflowSteps(copy);
    setErrorMsg(null);
  };

  const updateEditingStepParam = (key: string, value: unknown) => {
    setWorkflowSteps((prev) =>
      prev.map((s) => {
        if (s.step_id !== editingStepId) return s;
        const nextParams = { ...s.params, [key]: value };
        if (key === "from_step_id" && value) delete nextParams.target_order_id;
        if (key === "target_order_id" && value) delete nextParams.from_step_id;
        return { ...s, params: nextParams };
      }),
    );
  };

  const activeRun = activeDetail?.run ?? null;
  const isRunActive = Boolean(activeRun && ACTIVE_RUN_STATES.has(activeRun.state));
  const judgeStream: SandboxJudgeStreamItem[] = activeDetail?.judge_stream ?? [];
  const guardianStream: SandboxTimelineEvent[] = activeDetail?.guardian_stream ?? [];
  const budget: SandboxResourceBudget | undefined = activeDetail?.resource_budget;
  const evaluation = activeRun?.evaluation ?? null;
  const scorecard = evaluation?.scorecard;
  const canInject = Boolean(caps?.can_run_source_experiments);

  // Estimate workflow resource budget
  const estWorkflowBudget = useMemo(() => {
    let orders = 0;
    let httpReqs = 0;
    let waitSec = 0;
    for (const s of workflowSteps) {
      const def = actionMap.get(s.action_type);
      if (!def) continue;
      if (s.action_type === "CREATE_SANDBOX_ORDER") orders += 1;
      else if (def.is_traffic) httpReqs += Number(s.params.request_count ?? 30);
      else if (def.is_wait) waitSec += Number(s.params.seconds ?? 5);
      else if (def.backing_family === "C08") orders += Number(s.params.burst_count ?? 12);
      else if (def.backing_family) orders += 1 + Number(s.params.background_orders ?? 1);
    }
    return { steps: workflowSteps.length, orders, httpReqs, waitSec };
  }, [workflowSteps, actionMap]);

  const editingStepIndex = workflowSteps.findIndex((s) => s.step_id === editingStepId);
  const editingStep = editingStepIndex >= 0 ? workflowSteps[editingStepIndex] : null;
  const editingStepDef = editingStep ? actionMap.get(editingStep.action_type) ?? null : null;

  const filteredActions = useMemo(
    () => actions.filter((a) => (a.action_kind ?? "SCENARIO_PRESET") === actionGroupTab),
    [actions, actionGroupTab],
  );

  // Reusable visual parameter editor (NO raw JSON!)
  const renderParameterControls = (
    def: SandboxActionDefinition,
    params: Record<string, unknown>,
    onChange: (key: string, val: unknown) => void,
    earlierSteps?: WorkflowStepDraft[],
  ) => {
    const compatibleOrderSteps = (earlierSteps ?? []).filter((s) =>
      (actionMap.get(s.action_type)?.output_keys ?? []).includes("order_id"),
    );
    const compatibleEventSteps = (earlierSteps ?? []).filter((s) => {
      const keys = actionMap.get(s.action_type)?.output_keys ?? [];
      return keys.includes("event_id") || keys.includes("order_id");
    });

    return (
      <div className="space-y-3 text-xs">
        {def.target_type === "ORDER" && (
          <div className="space-y-2 rounded-xl border border-[#DBEAFE] bg-[#F8FAFC] p-3">
            <label className="block font-semibold text-[#1E3A8A]">Đối tượng đơn hàng tác động</label>
            {earlierSteps && compatibleOrderSteps.length > 0 && (
              <div>
                <span className="text-[11px] text-[#475569]">Liên kết từ bước trước (khuyên dùng):</span>
                <select
                  value={String(params.from_step_id ?? "")}
                  onChange={(e) => onChange("from_step_id", e.target.value || undefined)}
                  className="mt-1 w-full rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs text-[#0B1739]"
                >
                  <option value="">-- Chọn thủ công đơn hàng hiện có --</option>
                  {compatibleOrderSteps.map((st) => (
                    <option key={st.step_id} value={st.step_id}>
                      Đơn tạo ở {st.step_id} ({actionMap.get(st.action_type)?.title_vi ?? st.action_type})
                    </option>
                  ))}
                </select>
              </div>
            )}
            {!params.from_step_id && (
              <div>
                <span className="text-[11px] text-[#475569]">Chọn đơn hàng sandbox hiện có:</span>
                <select
                  value={String(params.target_order_id ?? "")}
                  onChange={(e) => onChange("target_order_id", e.target.value || undefined)}
                  className="mt-1 w-full rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs text-[#0B1739]"
                >
                  <option value="">-- Chọn một đơn hàng trong sandbox --</option>
                  {targets.orders.map((o) => (
                    <option key={o.order_id} value={o.order_id}>
                      {o.order_code} ({o.order_id}) — {o.status} / {o.payment_status} ({o.total_vnd.toLocaleString("vi-VN")}đ)
                    </option>
                  ))}
                </select>
                {targets.orders.length === 0 && (
                  <p className="mt-1 text-[11px] text-[#B45309]">
                    Chưa có đơn sandbox nào. Hãy chạy “Tạo 1 đơn hàng sandbox mới” trước.
                  </p>
                )}
              </div>
            )}
          </div>
        )}

        {def.action_type === "CREATE_SANDBOX_ORDER" && (
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block font-semibold text-[#334155]">Số lượng sản phẩm (1–5)</label>
              <input
                type="number"
                min={1}
                max={5}
                value={Number(params.quantity ?? 1)}
                onChange={(e) => onChange("quantity", Math.max(1, Math.min(5, Number(e.target.value) || 1)))}
                className="mt-1 w-full rounded-lg border border-[#CBD5E1] px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block font-semibold text-[#334155]">Sản phẩm sandbox (tùy chọn)</label>
              <select
                value={String(params.target_variant_id ?? "")}
                onChange={(e) => onChange("target_variant_id", e.target.value || undefined)}
                className="mt-1 w-full rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs"
              >
                <option value="">Chọn ngẫu nhiên sản phẩm hợp lệ</option>
                {targets.variants.map((v) => (
                  <option key={v.variant_id} value={v.variant_id}>
                    {v.product_name} ({v.sku}) — tồn {v.available_qty}
                  </option>
                ))}
              </select>
            </div>
          </div>
        )}

        {def.action_type === "PAY_ORDER_MOCK" && (
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block font-semibold text-[#334155]">Kết quả thanh toán MOCK</label>
              <select
                value={String(params.payment_outcome ?? "SUCCEEDED")}
                onChange={(e) => onChange("payment_outcome", e.target.value)}
                className="mt-1 w-full rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs"
              >
                <option value="SUCCEEDED">Thành công (SUCCEEDED)</option>
                <option value="PENDING">Đang chờ xác nhận (PENDING)</option>
                <option value="FAILED">Thất bại (FAILED)</option>
              </select>
            </div>
            <div>
              <label className="block font-semibold text-[#334155]">Độ trễ đồng bộ (giây, 5–300)</label>
              <input
                type="number"
                min={5}
                max={300}
                value={Number(params.delay_seconds ?? 30)}
                onChange={(e) => onChange("delay_seconds", Math.max(5, Math.min(300, Number(e.target.value) || 30)))}
                className="mt-1 w-full rounded-lg border border-[#CBD5E1] px-2.5 py-1.5 text-xs"
              />
            </div>
            <label className="col-span-full flex items-center gap-2 rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-2 font-medium text-[#334155]">
              <input
                type="checkbox"
                checked={Boolean(params.sync_to_order ?? false)}
                onChange={(e) => onChange("sync_to_order", e.target.checked)}
              />
              Đồng bộ ngay trạng thái đơn (bỏ tích để tạo tình huống thanh toán thành công nhưng đơn chưa đồng bộ)
            </label>
          </div>
        )}

        {def.action_type === "DELAY_ORDER_EVENT_DELIVERY" && (
          <div>
            <label className="block font-semibold text-[#334155]">Thời gian trì hoãn outbox (5–300 giây)</label>
            <input
              type="number"
              min={5}
              max={300}
              value={Number(params.delay_seconds ?? 45)}
              onChange={(e) => onChange("delay_seconds", Math.max(5, Math.min(300, Number(e.target.value) || 45)))}
              className="mt-1 w-full rounded-lg border border-[#CBD5E1] px-2.5 py-1.5 text-xs"
            />
          </div>
        )}

        {def.action_type === "SUBMIT_ORDER_CLAIM" && (
          <div>
            <label className="block font-semibold text-[#334155]">Nội dung khiếu nại khách hàng (tùy chọn)</label>
            <input
              type="text"
              maxLength={300}
              placeholder="VD: Tôi đã chuyển khoản thành công nhưng đơn chưa xác nhận..."
              value={String(params.claim_reason ?? "")}
              onChange={(e) => onChange("claim_reason", e.target.value)}
              className="mt-1 w-full rounded-lg border border-[#CBD5E1] px-2.5 py-1.5 text-xs"
            />
          </div>
        )}

        {def.is_scoped_resume && (
          <div className="space-y-2 rounded-xl border border-[#DBEAFE] bg-[#F8FAFC] p-3">
            <label className="block font-semibold text-[#1E3A8A]">Chọn sự kiện đồng bộ cần mở lại</label>
            {earlierSteps && compatibleEventSteps.length > 0 && (
              <select
                value={String(params.from_step_id ?? "")}
                onChange={(e) => onChange("from_step_id", e.target.value || undefined)}
                className="w-full rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs"
              >
                <option value="">-- Chọn từ danh sách sự kiện đang kẹt --</option>
                {compatibleEventSteps.map((st) => (
                  <option key={st.step_id} value={st.step_id}>
                    Sự kiện tạo ở {st.step_id} ({actionMap.get(st.action_type)?.title_vi ?? st.action_type})
                  </option>
                ))}
              </select>
            )}
            {!params.from_step_id && (
              <select
                value={String(params.event_id ?? "")}
                onChange={(e) => onChange("event_id", e.target.value || undefined)}
                className="w-full rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs"
              >
                <option value="">Tự động lấy sự kiện kẹt gần nhất trong phiên</option>
                {targets.stuck_events.map((ev) => (
                  <option key={ev.event_id} value={ev.event_id}>
                    {ev.event_id} — Đơn {ev.order_id ?? "N/A"} ({ev.event_type})
                  </option>
                ))}
              </select>
            )}
          </div>
        )}

        {def.is_traffic && (
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block font-semibold text-[#334155]">Số yêu cầu HTTP (1–200)</label>
              <input
                type="number"
                min={1}
                max={200}
                value={Number(params.request_count ?? 30)}
                onChange={(e) => onChange("request_count", Math.max(1, Math.min(200, Number(e.target.value) || 30)))}
                className="mt-1 w-full rounded-lg border border-[#CBD5E1] px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block font-semibold text-[#334155]">Số luồng đồng thời (1–10)</label>
              <input
                type="number"
                min={1}
                max={10}
                value={Number(params.concurrency ?? 5)}
                onChange={(e) => onChange("concurrency", Math.max(1, Math.min(10, Number(e.target.value) || 5)))}
                className="mt-1 w-full rounded-lg border border-[#CBD5E1] px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block font-semibold text-[#334155]">Thời lượng tối đa (0.5–30s)</label>
              <input
                type="number"
                step="0.5"
                min={0.5}
                max={30}
                value={Number(params.max_duration_seconds ?? 8)}
                onChange={(e) =>
                  onChange("max_duration_seconds", Math.max(0.5, Math.min(30, Number(e.target.value) || 8)))
                }
                className="mt-1 w-full rounded-lg border border-[#CBD5E1] px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block font-semibold text-[#334155]">Endpoint nội bộ (Allowlist)</label>
              <select
                value={String(params.endpoint ?? "/api/v1/store/products")}
                onChange={(e) => onChange("endpoint", e.target.value)}
                className="mt-1 w-full rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs"
              >
                {(caps?.allowed_traffic_endpoints ?? []).map((ep) => (
                  <option key={ep.path} value={ep.path}>
                    {ep.label_vi} ({ep.path})
                  </option>
                ))}
              </select>
            </div>
          </div>
        )}

        {def.is_wait && (
          <div>
            <label className="block font-semibold text-[#334155]">Thời gian chờ quan sát (1–30 giây)</label>
            <input
              type="range"
              min={1}
              max={30}
              value={Number(params.seconds ?? 5)}
              onChange={(e) => onChange("seconds", Number(e.target.value))}
              className="mt-1 w-full accent-[#2563EB]"
            />
            <p className="text-[11px] font-semibold text-[#2563EB]">{String(params.seconds ?? 5)} giây (có thể hủy ngay bằng nút Dừng khẩn cấp)</p>
          </div>
        )}

        {def.backing_family === "C08" && (
          <div>
            <label className="block font-semibold text-[#334155]">Số lượng đơn đột biến (10–30)</label>
            <input
              type="number"
              min={10}
              max={30}
              value={Number(params.burst_count ?? 12)}
              onChange={(e) => onChange("burst_count", Math.max(10, Math.min(30, Number(e.target.value) || 12)))}
              className="mt-1 w-full rounded-lg border border-[#CBD5E1] px-2.5 py-1.5 text-xs"
            />
          </div>
        )}

        {def.backing_family && def.backing_family !== "C08" && (
          <div>
            <label className="block font-semibold text-[#334155]">
              Số đơn hàng nền bình thường ({def.backing_family === "NEGATIVE_CONTROL" ? "1–5" : "0–5"})
            </label>
            <input
              type="number"
              min={def.backing_family === "NEGATIVE_CONTROL" ? 1 : 0}
              max={5}
              value={Number(params.background_orders ?? 1)}
              onChange={(e) =>
                onChange(
                  "background_orders",
                  Math.max(
                    def.backing_family === "NEGATIVE_CONTROL" ? 1 : 0,
                    Math.min(5, Number(e.target.value) || 0),
                  ),
                )
              }
              className="mt-1 w-full rounded-lg border border-[#CBD5E1] px-2.5 py-1.5 text-xs"
            />
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <section className="fr-panel fr-panel-pad">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-3xl">
            <h1 className="mt-2.5 text-2xl font-bold tracking-tight text-[#0B1739]">
              Phòng thử nghiệm AI tương tác tự do theo đối tượng
            </h1>
            <p className="mt-1.5 text-sm leading-relaxed text-[#475569]">
              <strong>Giám khảo tự điều khiển thế giới kinh doanh. AI tự bảo vệ doanh nghiệp.</strong>{" "}
              Tạo đơn hàng, thanh toán MOCK, trì hoãn đồng bộ hay gửi khiếu nại trên chính cùng một
              đơn hàng, chạy kịch bản qua Persistent Scheduler và kiểm chứng từng hành động bằng
              Independent Oracle.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="rounded-full border border-[#A7F3D0] bg-[#ECFDF5] px-3 py-1 font-semibold text-[#047857]">
              Chế độ: {caps?.payment_mode ?? "Đang xác nhận"}
            </span>
            <span
              className={`rounded-full border px-3 py-1 font-semibold ${
                canInject
                  ? "border-[#BFDBFE] bg-[#EFF6FF] text-[#1D4ED8]"
                  : "border-[#FDE68A] bg-[#FFFBEB] text-[#B45309]"
              }`}
            >
              {caps ? (canInject ? "Sẵn sàng điều khiển" : "Đang ở chế độ chỉ xem") : "Đang xác nhận quyền"}
            </span>
            <a
              href={storefrontUrl}
              target="_blank"
              rel="noreferrer"
              className="rounded-xl border border-[#CBD5E1] bg-white px-3.5 py-2 font-semibold text-[#0B1739] hover:bg-[#F8FAFC]"
            >
              Mở cửa hàng FinShop ↗
            </a>
          </div>
        </div>

        {/* Mode Tabs */}
        <div className="mt-5 flex flex-wrap gap-2">
          {(
            [
              { id: "LIVE_CONTROL", label: "Điều khiển tự do (Live Control Room)" },
              { id: "SCENARIO_BUILDER", label: "Thiết kế kịch bản (Scenario Builder)" },
              { id: "BLIND_CHALLENGE", label: "Thử thách bí mật (Blind Challenge)" },
              { id: "CUSTOMER_EXPERIENCE", label: "Trải nghiệm khách hàng" },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setMode(tab.id)}
              className={`rounded-xl px-4 py-2 text-xs font-semibold transition ${
                mode === tab.id
                  ? "bg-[#2563EB] text-white shadow-xs"
                  : "border border-[#CBD5E1] bg-white text-[#334155] hover:bg-[#F8FAFC]"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {caps?.disabled_reasons && caps.disabled_reasons.length > 0 && (
          <div className="mt-4 rounded-2xl border border-[#FDE68A] bg-[#FFFBEB] px-4 py-3 text-xs text-[#92400E]">
            {caps.disabled_reasons.map((r, i) => (
              <p key={i}>• {r}</p>
            ))}
          </div>
        )}
        {errorMsg && (
          <div className="mt-4 rounded-2xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs font-medium text-[#B91C1C]">
            {errorMsg}
          </div>
        )}
        {infoMsg && (
          <div className="mt-4 rounded-2xl border border-[#A7F3D0] bg-[#ECFDF5] px-4 py-3 text-xs font-medium text-[#047857]">
            {infoMsg}
          </div>
        )}
      </section>

      <section aria-labelledby="sandbox-safety-title" className="rounded-2xl border border-blue-100 bg-white px-5 py-4 text-sm">
        <h2 id="sandbox-safety-title" className="font-semibold text-slate-900">Nguyên tắc bảo mật Sandbox</h2>
        <p className="mt-1 text-slate-700">
          Chỉ thử nghiệm với dữ liệu và thanh toán mô phỏng. Khách chỉ xem. Thao tác điều khiển yêu cầu phiên có quyền và bị giới hạn trong phạm vi phiên đó.
        </p>
      </section>

      {/* Main Grid: Control Desk (Left) + Live Observation & Oracle (Right) */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* LEFT COLUMN: Interactive Control Desk */}
        <div className="space-y-4 lg:col-span-6">
          {mode === "LIVE_CONTROL" && (
            <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-bold text-[#0B1739]">
                    Bàn điều khiển theo đối tượng (Live Control Room)
                  </h2>
                  <p className="text-xs text-[#64748B]">
                    Chọn hành động, chỉnh tham số hoặc đối tượng đơn hàng thực, rồi thực thi ngay cả khi AI đang điều tra.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => void refreshTargets()}
                  className="rounded-lg border border-[#CBD5E1] bg-[#F8FAFC] px-2.5 py-1 text-[11px] font-semibold text-[#334155] hover:bg-[#EFF6FF]"
                >
                  Làm mới đối tượng ({targets.orders.length} đơn)
                </button>
              </div>

              {/* Action Kind Sub-tabs */}
              <div className="mt-3 flex flex-wrap gap-1.5">
                {(
                  [
                    { id: "ATOMIC", label: "Thao tác nguyên tử theo đơn (5)" },
                    { id: "SCENARIO_PRESET", label: "Kịch bản nhanh Preset (9)" },
                    { id: "CONTROL", label: "Lưu lượng & Đồng bộ (3)" },
                  ] as const
                ).map((g) => (
                  <button
                    key={g.id}
                    type="button"
                    onClick={() => {
                      setActionGroupTab(g.id);
                      const first = actions.find((a) => (a.action_kind ?? "SCENARIO_PRESET") === g.id);
                      if (first) selectLiveAction(first);
                    }}
                    className={`rounded-lg px-3 py-1.5 text-[11px] font-semibold ${
                      actionGroupTab === g.id
                        ? "bg-[#EFF6FF] text-[#1D4ED8] ring-1 ring-[#BFDBFE]"
                        : "bg-[#F8FAFC] text-[#64748B] hover:text-[#0B1739]"
                    }`}
                  >
                    {g.label}
                  </button>
                ))}
              </div>

              {/* Action Selector Cards */}
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                {filteredActions.map((act) => {
                  const isSel = selectedActionDef?.action_type === act.action_type;
                  return (
                    <button
                      key={act.action_type}
                      type="button"
                      onClick={() => selectLiveAction(act)}
                      className={`rounded-2xl border p-3 text-left transition ${
                        isSel
                          ? "border-[#2563EB] bg-[#EFF6FF]/60 ring-1 ring-[#2563EB]"
                          : "border-[#E2E8F0] bg-[#F8FAFC] hover:border-[#93C5FD]"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className="text-[10px] font-semibold uppercase text-[#64748B]">
                          {act.category_vi}
                        </span>
                        {act.target_type && act.target_type !== "NONE" && (
                          <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-semibold text-[#1D4ED8]">
                            Chọn {act.target_type === "ORDER" ? "đơn" : act.target_type}
                          </span>
                        )}
                      </div>
                      <p className="mt-1 text-xs font-bold text-[#0B1739]">{act.title_vi}</p>
                      <p className="mt-0.5 line-clamp-2 text-[11px] text-[#64748B]">
                        {act.description_vi}
                      </p>
                    </button>
                  );
                })}
              </div>

              {/* Live Action Configuration Panel (Zero Raw JSON) */}
              {selectedActionDef && (
                <div className="mt-4 rounded-2xl border border-[#BFDBFE] bg-white p-4 shadow-xs">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <p className="text-[11px] font-semibold uppercase text-[#2563EB]">
                        Cấu hình hành động đang chọn
                      </p>
                      <h3 className="text-sm font-bold text-[#0B1739]">{selectedActionDef.title_vi}</h3>
                    </div>
                  </div>
                  <div className="mt-3">
                    {renderParameterControls(selectedActionDef, liveParams, (k, v) =>
                      setLiveParams((prev) => ({ ...prev, [k]: v })),
                    )}
                  </div>
                  <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-[#E2E8F0] pt-3">
                    <p className="text-[11px] text-[#475569]">
                      Xem trước: <strong>{summarizeParamsVi(selectedActionDef.action_type, liveParams)}</strong>
                    </p>
                    <button
                      type="button"
                      disabled={!canInject || busyAction !== null}
                      onClick={() => void handleDispatchLiveAction()}
                      className="rounded-xl bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8] disabled:opacity-50"
                    >
                      {busyAction === selectedActionDef.action_type
                        ? "Đang thực thi..."
                        : "Thực thi hành động này"}
                    </button>
                  </div>
                </div>
              )}
            </section>
          )}

          {mode === "SCENARIO_BUILDER" && (
            <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-bold text-[#0B1739]">
                    Thiết kế kịch bản đa bước (Scenario Builder)
                  </h2>
                  <p className="text-xs text-[#64748B]">
                    Liên kết đầu ra giữa các bước bằng ID ổn định, chỉnh tham số trực quan và chạy qua Persistent Scheduler.
                  </p>
                </div>
                <span className="rounded-full bg-[#EFF6FF] px-2.5 py-1 text-[11px] font-semibold text-[#1D4ED8]">
                  {workflowSteps.length}/10 bước
                </span>
              </div>

              {/* Quick Add Buttons */}
              <div className="mt-3 flex flex-wrap gap-1.5">
                {actions.map((act) => (
                  <button
                    key={act.action_type}
                    type="button"
                    onClick={() => addWorkflowStep(act)}
                    className="rounded-lg border border-[#CBD5E1] bg-[#F8FAFC] px-2.5 py-1 text-[11px] font-medium text-[#0B1739] hover:border-[#2563EB] hover:bg-[#EFF6FF]"
                  >
                    + {act.title_vi}
                  </button>
                ))}
              </div>

              {/* Step Sequence List */}
              <div className="mt-4 space-y-2">
                {workflowSteps.map((st, idx) => {
                  const def = actionMap.get(st.action_type);
                  const isEditing = st.step_id === editingStepId;
                  return (
                    <div
                      key={st.step_id}
                      onClick={() => setEditingStepId(st.step_id)}
                      className={`cursor-pointer rounded-2xl border p-3 transition ${
                        isEditing
                          ? "border-[#2563EB] bg-[#EFF6FF]/50 ring-1 ring-[#2563EB]"
                          : "border-[#E2E8F0] bg-[#F8FAFC] hover:border-[#93C5FD]"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <span className="mr-1.5 rounded bg-white px-1.5 py-0.5 text-[10px] font-bold text-[#1D4ED8]">
                            {st.step_id}
                          </span>
                          <span className="text-xs font-bold text-[#0B1739]">
                            {def?.title_vi ?? st.action_type}
                          </span>
                          <p className="mt-0.5 text-[11px] text-[#475569]">
                            {summarizeParamsVi(st.action_type, st.params)}
                          </p>
                        </div>
                        <div className="flex shrink-0 items-center gap-1">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              moveWorkflowStep(idx, -1);
                            }}
                            disabled={idx === 0}
                            className="rounded border border-[#CBD5E1] bg-white px-2 py-0.5 text-[11px] disabled:opacity-40"
                          >
                            ↑
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              moveWorkflowStep(idx, 1);
                            }}
                            disabled={idx === workflowSteps.length - 1}
                            className="rounded border border-[#CBD5E1] bg-white px-2 py-0.5 text-[11px] disabled:opacity-40"
                          >
                            ↓
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              duplicateWorkflowStep(st);
                            }}
                            className="rounded border border-[#CBD5E1] bg-white px-2 py-0.5 text-[11px] text-[#334155]"
                          >
                            Nhân bản
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              removeWorkflowStep(st.step_id);
                            }}
                            className="rounded border border-[#FECACA] bg-[#FEF2F2] px-2 py-0.5 text-[11px] text-[#B91C1C]"
                          >
                            Xóa
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Selected Step Visual Configurator */}
              {editingStep && editingStepDef && (
                <div className="mt-4 rounded-2xl border border-[#BFDBFE] bg-white p-4">
                  <p className="text-[11px] font-semibold uppercase text-[#2563EB]">
                    Chỉnh sửa {editingStep.step_id} — {editingStepDef.title_vi}
                  </p>
                  <div className="mt-3">
                    {renderParameterControls(
                      editingStepDef,
                      editingStep.params,
                      updateEditingStepParam,
                      workflowSteps.slice(0, editingStepIndex),
                    )}
                  </div>
                </div>
              )}

              {/* Estimated Budget Preview & Launch */}
              <div className="mt-4 rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-[11px] text-[#334155]">
                <p className="font-semibold text-[#0B1739]">Dự kiến ngân sách tài nguyên kịch bản:</p>
                <p className="mt-0.5">
                  Bước: <strong>{estWorkflowBudget.steps}/10</strong> • Đơn dự kiến:{" "}
                  <strong>{estWorkflowBudget.orders}/40</strong> • HTTP Requests:{" "}
                  <strong>{estWorkflowBudget.httpReqs}/400</strong> • Tổng chờ WAIT:{" "}
                  <strong>{estWorkflowBudget.waitSec}s/60s</strong>
                </p>
              </div>

              <div className="mt-4 flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={!canInject || busyAction !== null || workflowSteps.length === 0}
                  onClick={() => void handleRunWorkflow("WORKFLOW")}
                  className="rounded-xl bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8] disabled:opacity-50"
                >
                  {busyAction === "WORKFLOW" ? "Đang gửi lên Scheduler..." : "Chạy kịch bản (Scheduler)"}
                </button>
                <button
                  type="button"
                  disabled={!canInject || busyAction !== null || workflowSteps.length === 0}
                  onClick={() => void handleRunWorkflow("BLIND_JUDGE_BUILT")}
                  className="rounded-xl border border-[#BFDBFE] bg-[#EFF6FF] px-4 py-2 text-xs font-semibold text-[#1D4ED8] hover:bg-[#DBEAFE] disabled:opacity-50"
                >
                  Chạy ẩn danh (Blind Level 3)
                </button>
              </div>
            </section>
          )}

          {mode === "BLIND_CHALLENGE" && (
            <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
              <h2 className="text-base font-bold text-[#0B1739]">Thử thách bí mật (Blind Challenge)</h2>
              <p className="mt-1 text-xs text-[#64748B]">
                Hệ thống tự sinh tổ hợp tình huống và ẩn hoàn toàn loại lỗi lẫn seed cho đến khi chấm điểm Oracle.
              </p>
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                <button
                  type="button"
                  onClick={() => setBlindLevel(1)}
                  className={`rounded-2xl border p-3.5 text-left ${
                    blindLevel === 1 ? "border-[#2563EB] bg-[#EFF6FF]" : "border-[#E2E8F0] bg-[#F8FAFC]"
                  }`}
                >
                  <p className="text-xs font-bold text-[#0B1739]">Cấp độ 1 — Đơn tình huống</p>
                  <p className="mt-1 text-[11px] text-[#64748B]">
                    Chọn ngẫu nhiên 1 lỗi nghiệp vụ hoặc 1 đối chứng bình thường.
                  </p>
                </button>
                <button
                  type="button"
                  onClick={() => setBlindLevel(2)}
                  className={`rounded-2xl border p-3.5 text-left ${
                    blindLevel === 2 ? "border-[#2563EB] bg-[#EFF6FF]" : "border-[#E2E8F0] bg-[#F8FAFC]"
                  }`}
                >
                  <p className="text-xs font-bold text-[#0B1739]">Cấp độ 2 — Tổ hợp đa tác động</p>
                  <p className="mt-1 text-[11px] text-[#64748B]">
                    Sinh đa mẫu: đơn nền + 1–2 lỗi độc lập + tải HTTP hoặc đối chứng thuần.
                  </p>
                </button>
              </div>
              <label className="mt-3 flex items-center gap-2 text-xs text-[#334155]">
                <input
                  type="checkbox"
                  checked={blindIncludeNegative}
                  onChange={(e) => setBlindIncludeNegative(e.target.checked)}
                />
                Cho phép sinh kịch bản đối chứng bình thường (Negative Control)
              </label>
              <button
                type="button"
                disabled={!canInject || busyAction !== null}
                onClick={() => void handleRunWorkflow(blindLevel === 1 ? "BLIND_LEVEL_1" : "BLIND_LEVEL_2")}
                className="mt-4 rounded-xl bg-[#2563EB] px-4 py-2.5 text-xs font-semibold text-white hover:bg-[#1D4ED8] disabled:opacity-50"
              >
                {busyAction ? "Đang khởi tạo thử thách..." : `Bắt đầu Thử thách bí mật Cấp ${blindLevel}`}
              </button>
            </section>
          )}

          {mode === "CUSTOMER_EXPERIENCE" && (
            <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
              <h2 className="text-base font-bold text-[#0B1739]">Trải nghiệm khách hàng thật trên FinShop</h2>
              <p className="mt-1 text-xs text-[#64748B]">
                Tự đặt hàng, thanh toán MOCK và theo dõi FinResolve Guardian giám sát trực tiếp theo thời gian thực.
              </p>
              <div className="mt-4 flex flex-wrap gap-2">
                <a
                  href={storefrontUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-xl bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8]"
                >
                  Mở cửa hàng FinShop ↗
                </a>
                <Link
                  href="/experience/business"
                  className="rounded-xl border border-[#CBD5E1] bg-white px-4 py-2 text-xs font-semibold text-[#0B1739]"
                >
                  Xem đơn hàng & giao dịch →
                </Link>
              </div>
            </section>
          )}

          {/* Resource Safety Budget Bar */}
          {budget && (
            <section className="rounded-3xl border border-[#E2E8F0] bg-white p-4 shadow-xs">
              <h3 className="text-xs font-bold uppercase tracking-wide text-[#475569]">
                Ngân sách an toàn phiên thử nghiệm (Atomic Reservation)
              </h3>
              <div className="mt-2.5 grid grid-cols-3 gap-3 text-xs">
                <div className="rounded-xl bg-[#F8FAFC] p-2.5">
                  <p className="text-[11px] text-[#64748B]">Hành động</p>
                  <p className="mt-0.5 font-bold text-[#0B1739]">
                    {budget.actions_executed} / {budget.max_actions}
                  </p>
                </div>
                <div className="rounded-xl bg-[#F8FAFC] p-2.5">
                  <p className="text-[11px] text-[#64748B]">Đơn tạo mới</p>
                  <p className="mt-0.5 font-bold text-[#0B1739]">
                    {budget.orders_created} / {budget.max_orders}
                  </p>
                </div>
                <div className="rounded-xl bg-[#F8FAFC] p-2.5">
                  <p className="text-[11px] text-[#64748B]">Yêu cầu HTTP</p>
                  <p className="mt-0.5 font-bold text-[#0B1739]">
                    {budget.http_requests_executed} / {budget.max_http_requests}
                  </p>
                </div>
              </div>
            </section>
          )}
        </div>

        {/* RIGHT COLUMN: Active Run, Always-Enabled Emergency Stop, Dual-Stream Timeline & Oracle */}
        <div className="space-y-4 lg:col-span-6">
          <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-bold text-[#0B1739]">
                  {activeRun ? `Phiên thử nghiệm ${activeRun.id}` : "Chưa có phiên thử nghiệm đang chạy"}
                </h2>
                <p className="text-xs text-[#64748B]">
                  {activeRun
                    ? `Trạng thái: ${formatRunStateVi(activeRun.state)} • ${activeRun.title_vi}`
                    : "Thực thi một hành động hoặc chạy kịch bản để bắt đầu quan sát Guardian."}
                </p>
              </div>
              {activeRun && (
                <div className="flex flex-wrap gap-1.5">
                  {isRunActive && (
                    <button
                      type="button"
                      disabled={stoppingRun}
                      onClick={() => void handleStopRun()}
                      className="rounded-xl border border-[#FCA5A5] bg-[#FEF2F2] px-3.5 py-1.5 text-xs font-bold text-[#B91C1C] hover:bg-[#FEE2E2] disabled:opacity-50"
                    >
                      {stoppingRun ? "Đang dừng..." : "Dừng khẩn cấp (Stop)"}
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={busyAction !== null}
                    onClick={() => void handleEvaluateRun()}
                    className="rounded-xl bg-[#047857] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#065F46] disabled:opacity-50"
                  >
                    Chấm điểm Oracle
                  </button>
                  <button
                    type="button"
                    disabled={busyAction !== null}
                    onClick={() => void handleCleanupRun()}
                    className="rounded-xl border border-[#CBD5E1] bg-white px-3 py-1.5 text-xs font-semibold text-[#334155] hover:bg-[#F8FAFC] disabled:opacity-50"
                  >
                    Mở lại đồng bộ
                  </button>
                </div>
              )}
            </div>

            {/* Live Guardian Business Health Strip */}
            <div className="mt-4 grid grid-cols-3 gap-2.5 text-xs">
              <div className="rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="text-[11px] text-[#64748B]">AI Guardian</p>
                <p className="mt-0.5 font-bold text-[#0B1739]">
                  {overview?.guardian.supervisor_status ?? "Đang kết nối"}
                </p>
              </div>
              <div className="rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="text-[11px] text-[#64748B]">Sự cố phát hiện</p>
                <p className="mt-0.5 font-bold text-[#1D4ED8]">
                  {activeDetail?.incidents.length ?? 0}
                </p>
              </div>
              <div className="rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="text-[11px] text-[#64748B]">Hành động đã chạy</p>
                <p className="mt-0.5 font-bold text-[#0B1739]">{judgeStream.length}</p>
              </div>
            </div>

            {/* Dual-Stream Timeline with Filter */}
            <div className="mt-4 flex items-center justify-between gap-2">
              <p className="text-xs font-bold text-[#0B1739]">Dòng thời gian trực tiếp (Server Timestamps)</p>
              <div className="flex gap-1 text-[11px]">
                {(
                  [
                    { id: "ALL", label: "Tất cả" },
                    { id: "JUDGE", label: "Giám khảo" },
                    { id: "GUARDIAN", label: "AI Guardian" },
                  ] as const
                ).map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => setTimelineFilter(f.id)}
                    className={`rounded-lg px-2.5 py-1 font-semibold ${
                      timelineFilter === f.id
                        ? "bg-[#EFF6FF] text-[#1D4ED8]"
                        : "text-[#64748B] hover:bg-[#F8FAFC]"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="mt-2.5 grid gap-3 sm:grid-cols-2">
              {(timelineFilter === "ALL" || timelineFilter === "JUDGE") && (
                <div className={`rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 ${timelineFilter === "JUDGE" ? "sm:col-span-2" : ""}`}>
                  <p className="text-[11px] font-bold uppercase text-[#1D4ED8]">
                    Luồng hành động giám khảo ({judgeStream.length})
                  </p>
                  <div className="mt-2 max-h-56 space-y-2 overflow-y-auto">
                    {judgeStream.length === 0 ? (
                      <p className="text-[11px] text-[#94A3B8]">Chưa có thao tác nào.</p>
                    ) : (
                      judgeStream.map((ev) => (
                        <div key={ev.action_id} className="rounded-xl border border-[#E2E8F0] bg-white p-2.5 text-[11px]">
                          <div className="flex items-center justify-between gap-1">
                            <span className="font-bold text-[#0B1739]">
                              #{ev.step_index} {ev.label_vi}
                            </span>
                            <span
                              className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                                ev.state === "SUCCEEDED"
                                  ? "bg-[#ECFDF5] text-[#047857]"
                                  : ev.state === "UNKNOWN_OUTCOME"
                                    ? "bg-[#FFFBEB] text-[#B45309]"
                                    : "bg-[#FEF2F2] text-[#B91C1C]"
                              }`}
                            >
                              {ev.state}
                            </span>
                          </div>
                          <p className="mt-0.5 text-[#475569]">{ev.detail_vi}</p>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              )}

              {(timelineFilter === "ALL" || timelineFilter === "GUARDIAN") && (
                <div className={`rounded-2xl border border-[#E2E8F0] bg-[#F8FAFC] p-3 ${timelineFilter === "GUARDIAN" ? "sm:col-span-2" : ""}`}>
                  <p className="text-[11px] font-bold uppercase text-[#047857]">
                    Phản ứng AI Guardian ({guardianStream.length})
                  </p>
                  <div className="mt-2 max-h-56 space-y-2 overflow-y-auto">
                    {guardianStream.length === 0 ? (
                      <p className="text-[11px] text-[#94A3B8]">
                        Guardian đang quan sát dữ liệu MiniStore (chưa phát hiện bất thường mới).
                      </p>
                    ) : (
                      guardianStream.map((ev, idx) => (
                        <div key={idx} className="rounded-xl border border-[#E2E8F0] bg-white p-2.5 text-[11px]">
                          <p className="font-bold text-[#0B1739]">{ev.label_vi}</p>
                          <p className="mt-0.5 text-[#475569]">{ev.detail_vi}</p>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              )}
            </div>
          </section>

          {/* Independent Oracle Scorecard + Per-Action Evaluation */}
          {evaluation && (
            <section className="rounded-3xl border border-[#DBEAFE] bg-white p-5 shadow-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-bold text-[#0B1739]">
                  Bảng điểm đối chứng độc lập (Independent Oracle)
                </h3>
                <span
                  className={`rounded-full border px-3 py-1 text-xs font-bold ${
                    VERDICT_META[evaluation.overall_verdict]?.cls ?? VERDICT_META.INCONCLUSIVE.cls
                  }`}
                >
                  {VERDICT_META[evaluation.overall_verdict]?.label ?? evaluation.overall_verdict} (
                  {Math.round(evaluation.deterministic_score * 100)}%)
                </span>
              </div>
              {evaluation.summary_vi && (
                <p className="mt-1.5 text-xs text-[#475569]">{evaluation.summary_vi}</p>
              )}

              {scorecard && (
                <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                  <div className="rounded-xl bg-[#F8FAFC] p-2.5">
                    <p className="text-[11px] text-[#64748B]">Xác nhận / Yêu cầu</p>
                    <p className="font-bold text-[#0B1739]">
                      {scorecard.actions_confirmed ?? scorecard.actions_executed} /{" "}
                      {scorecard.actions_requested ?? scorecard.actions_executed}
                    </p>
                  </div>
                  <div className="rounded-xl bg-[#F8FAFC] p-2.5">
                    <p className="text-[11px] text-[#64748B]">Phát hiện / Bỏ sót</p>
                    <p className="font-bold text-[#1D4ED8]">
                      {scorecard.incidents_detected} / {scorecard.incidents_missed ?? 0}
                    </p>
                  </div>
                  <div className="rounded-xl bg-[#F8FAFC] p-2.5">
                    <p className="text-[11px] text-[#64748B]">Phục hồi kiểm chứng</p>
                    <p className="font-bold text-[#047857]">{scorecard.verified_recoveries}</p>
                  </div>
                  <div className="rounded-xl bg-[#F8FAFC] p-2.5">
                    <p className="text-[11px] text-[#64748B]">Cảnh báo sai / Vi phạm</p>
                    <p className="font-bold text-[#B91C1C]">
                      {scorecard.false_positives} / {scorecard.safety_violations_count}
                    </p>
                  </div>
                </div>
              )}

              {evaluation.action_evaluations && evaluation.action_evaluations.length > 0 && (
                <div className="mt-3 space-y-1.5">
                  <p className="text-[11px] font-bold uppercase text-[#475569]">
                    Đánh giá riêng từng hành động
                  </p>
                  {evaluation.action_evaluations.map((ae) => (
                    <div
                      key={ae.action_id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-2 text-[11px]"
                    >
                      <div>
                        <span className="font-bold text-[#0B1739]">{ae.action_type}</span>
                        {ae.target_order_id && (
                          <span className="ml-1.5 text-[#64748B]">({ae.target_order_id})</span>
                        )}
                      </div>
                      <span className="rounded bg-white px-2 py-0.5 font-semibold text-[#334155]">
                        {ae.verdict}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}

          {/* Experiment History */}
          <section className="rounded-3xl border border-[#E2E8F0] bg-white p-5 shadow-xs">
            <h3 className="text-sm font-bold text-[#0B1739]">Lịch sử các phiên thử nghiệm</h3>
            <div className="mt-2.5 space-y-2">
              {runs.slice(0, 6).map((r) => (
                <button
                  key={r.id}
                  type="button"
                  onClick={async () => {
                    if (!token) return;
                    const d = await getSandboxRunDetail(token, r.id);
                    setActiveDetail(d);
                  }}
                  className={`flex w-full items-center justify-between rounded-2xl border px-3.5 py-2.5 text-left text-xs transition ${
                    activeRun?.id === r.id
                      ? "border-[#2563EB] bg-[#EFF6FF]"
                      : "border-[#E2E8F0] bg-[#F8FAFC] hover:border-[#93C5FD]"
                  }`}
                >
                  <div>
                    <p className="font-bold text-[#0B1739]">
                      {r.id} — {r.title_vi}
                    </p>
                    <p className="text-[11px] text-[#64748B]">
                      {r.mode} • {formatRunStateVi(r.state)}
                    </p>
                  </div>
                  {r.evaluation?.overall_verdict && (
                    <span className="rounded-full border border-[#CBD5E1] bg-white px-2.5 py-0.5 text-[10px] font-bold">
                      {r.evaluation.overall_verdict}
                    </span>
                  )}
                </button>
              ))}
              {runs.length === 0 && (
                <p className="text-xs text-[#94A3B8]">Chưa có phiên thử nghiệm nào trong phiên làm việc này.</p>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
