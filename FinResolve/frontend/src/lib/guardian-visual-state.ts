/**
 * Truthful Visual State Engine for FinResolve AI (Prompt 15.2).
 *
 * Pure, deterministic state-mapping functions (zero React/DOM dependencies) that map
 * authoritative backend ExperienceOverviewResponse data into honest visual states:
 * - Zero global VERIFIED leaks across unrelated nodes (Outbox != Payment, Refund != Orders).
 * - Never infers HEALTHY from the absence of alerts when telemetry is missing, stale, or disconnected.
 * - Never masks active anomalies, UNKNOWN_OUTCOME commands, or worker outages behind old VERIFIED states.
 * - Strictly scopes live signal animations to unseen event IDs within the active (session_id, world_epoch).
 * - Strictly scopes tool-read investigating highlights to active investigation case IDs.
 */

export type GuardianVisualState =
  | "INITIALIZING"
  | "WARMING_UP"
  | "MONITORING"
  | "ANOMALY_DETECTED"
  | "INVESTIGATING"
  | "RECOVERING"
  | "WAITING_APPROVAL"
  | "VERIFIED"
  | "DEGRADED"
  | "DISCONNECTED";

export type NetworkNodeId =
  | "customer"
  | "orders"
  | "payment"
  | "refund"
  | "inventory"
  | "outbox"
  | "policy";

export type NetworkNodeStatus =
  | "HEALTHY"
  | "ACTIVE"
  | "INVESTIGATING"
  | "ANOMALY"
  | "RECOVERY_PENDING"
  | "VERIFIED"
  | "UNKNOWN"
  | "STALE"
  | "DISCONNECTED";

export type DataFreshnessStatus = "INITIALIZING" | "FRESH" | "STALE" | "DISCONNECTED";

export interface MinimalAnomaly {
  id: string;
  detector_code: string;
  anomaly_type: string;
  severity: string;
  lifecycle_state: string;
  affected_order_id: string | null;
  affected_payment_id: string | null;
  linked_case_id: string | null;
  rationale: string;
  verification_verdict: string | null;
  recovery_source: string | null;
  first_observed_at: string;
  last_observed_at: string;
  evidence_refs: Array<string | Record<string, unknown>>;
}

export interface MinimalRecoveryCommand {
  id: string;
  anomaly_id?: string | null;
  case_id?: string | null;
  command: string;
  state: string;
  execution_certainty: string;
  policy_decision: string;
  merchant_id?: string | null;
  commerce_session_id?: string | null;
  world_epoch?: number | null;
  target_order_id: string | null;
  target_payment_id?: string | null;
  target_event_id?: string | null;
  updated_at: string;
}

export interface MinimalBusinessEvent {
  event_id: string;
  event_type: string;
  order_id: string | null;
  payment_id: string | null;
  occurred_at: string;
}

export interface MinimalTimelineItem {
  id: string;
  kind: string;
  label_vi: string;
  detail_vi: string;
  case_id: string | null;
  job_id: string | null;
  timestamp: string;
  technical_trace: Record<string, unknown>;
}

export interface MinimalOverviewInput {
  session_id: string;
  world_epoch: number;
  workspace_role?: string;
  unresolved_uncertainty_guards?: number;
  updated_at: string;
  freshness_meta?: {
    api_responded_at?: string | null;
    last_successful_scan_at?: string | null;
    telemetry_window_end?: string | null;
    worker_heartbeat_at?: string | null;
  };
  llm_budget?: {
    exhausted: boolean;
    execution_state?: string;
    calls_used?: number;
    budget_calls?: number;
    tokens_used?: number;
    budget_tokens?: number;
    friendly_notice_vi?: string | null;
  };
  guardian: {
    visual_state?: string;
    supervisor_status: string;
    worker_healthy: boolean;
    connectivity_status: string;
    model_mode: string;
    model_name: string;
    queued_jobs: number;
    last_scan_at: string | null;
  };
  kpis: {
    orders_observed: number | null;
    payments_observed: number | null;
    active_anomalies: number;
    verified_recoveries: number;
    pending_approvals: number;
    total_anomalies_detected: number;
    total_cases: number;
  };
  business_health: {
    telemetry_available: boolean;
    has_samples: boolean;
    outbox_lag: number | null;
    unsynced_payments: number | null;
    baseline_status: string;
  };
  anomalies: MinimalAnomaly[];
  recovery_commands: MinimalRecoveryCommand[];
  recent_business_events: MinimalBusinessEvent[];
  timeline: MinimalTimelineItem[];
}

export interface SignalTrackerState {
  scopeKey: string;
  seenEventIds: string[];
}

export interface NodeVisualModel<TAnomaly extends MinimalAnomaly = MinimalAnomaly> {
  id: NetworkNodeId;
  labelVi: string;
  labelEn: string;
  roleVi: string;
  status: NetworkNodeStatus;
  metricText: string;
  detailVi: string;
  updatedAt: string | null;
  anomalies: TAnomaly[];
  activeAnomalies: TAnomaly[];
  verifiedAnomalies: TAnomaly[];
  linkedCaseIds: string[];
  hasFreshSignal: boolean;
}

export interface BeforeAfterComparison {
  anomalyId: string;
  detectorCode: string;
  anomalyType: string;
  targetRef: string;
  beforeSummaryVi: string;
  actionTakenVi: string;
  afterSummaryVi: string;
  verificationVerdict: string | null;
  outcome: "VERIFIED_RECOVERY" | "UNKNOWN_OUTCOME" | "IN_PROGRESS" | "ESCALATED";
}

export interface VisualStateSnapshot<TAnomaly extends MinimalAnomaly = MinimalAnomaly> {
  scopeKey: string;
  guardianState: GuardianVisualState;
  freshness: DataFreshnessStatus;
  isConnected: boolean;
  isWorkerHealthy: boolean;
  isReadOnlyPreview: boolean;
  hasUncertainOutcome: boolean;
  nodes: NodeVisualModel<TAnomaly>[];
  openWorldAnomalies: TAnomaly[];
  activeCaseIds: string[];
  activeToolNames: string[];
  freshEventIds: string[];
  nextTracker: SignalTrackerState;
  beforeAfter: BeforeAfterComparison | null;
}

const NODE_METADATA: Record<
  NetworkNodeId,
  { labelVi: string; labelEn: string; roleVi: string }
> = {
  customer: {
    labelVi: "Khách hàng",
    labelEn: "Customer",
    roleVi: "Tiếp nhận hành vi mua hàng, biên lai và khiếu nại từ FinShop LIVE.",
  },
  orders: {
    labelVi: "Đơn hàng",
    labelEn: "Orders",
    roleVi: "Quản lý trạng thái đơn hàng và phiên bản đồng bộ lạc quan (optimistic version).",
  },
  payment: {
    labelVi: "Thanh toán",
    labelEn: "Payment",
    roleVi: "Đối chiếu trạng thái thanh toán xác thực LOCAL_MOCK với đơn hàng tương ứng.",
  },
  refund: {
    labelVi: "Hoàn tiền",
    labelEn: "Refund",
    roleVi: "Kiểm soát yêu cầu hoàn tiền, hạn mức hoàn trả và chống hoàn trùng lặp.",
  },
  inventory: {
    labelVi: "Tồn kho",
    labelEn: "Inventory",
    roleVi: "Giám sát giữ chỗ tồn kho và phát hiện bất thường trừ kho.",
  },
  outbox: {
    labelVi: "Event Outbox",
    labelEn: "Event Outbox",
    roleVi: "Theo dõi hàng đợi sự kiện bất đồng bộ giữa Commerce và Monitor.",
  },
  policy: {
    labelVi: "Chính sách",
    labelEn: "Policy",
    roleVi: "Thẩm định điều kiện an toàn, ký HMAC-SHA256 và chặn hành động thiếu bằng chứng.",
  },
};

export const DEFAULT_STALE_THRESHOLD_MS = 60_000;

/**
 * Strictly map an anomaly ONLY to the specific business node(s) supported by its detector code,
 * anomaly type, and affected entity references.
 * Open-world / unlocalized degradation anomalies return [] and are surfaced separately.
 */
export function mapAnomalyToNodes(anomaly: MinimalAnomaly): NetworkNodeId[] {
  const code = (anomaly.detector_code || "").toUpperCase();
  const type = (anomaly.anomaly_type || "").toUpperCase();

  // D07 is FINANCIAL_EVIDENCE_CONFLICT (receipt/customer/order/payment conflict — NOT open-world!)
  if (code === "D07" || type.includes("FINANCIAL_EVIDENCE_CONFLICT")) {
    const targets: NetworkNodeId[] = ["customer"];
    if (anomaly.affected_order_id) targets.push("orders");
    if (anomaly.affected_payment_id) targets.push("payment");
    return targets;
  }

  // Open-world / operational degradation without specific entity cause -> keep unattributed
  if (
    code === "D08" ||
    code === "D09" ||
    type.includes("OPEN_WORLD") ||
    type.includes("OPERATIONAL_DEGRADATION") ||
    type.includes("LATENCY_SPIKE") ||
    type.includes("ERROR_RATE")
  ) {
    return [];
  }

  // Outbox anomaly -> strictly outbox node only
  if (code === "D06" || type.includes("OUTBOX") || type.includes("MISSING_EVENT_DELIVERY")) {
    return ["outbox"];
  }

  // Refund anomaly -> strictly refund node only
  if (code === "D04" || type.includes("REFUND")) {
    return ["refund"];
  }

  // Inventory anomaly -> strictly inventory node only
  if (code === "D05" || type.includes("INVENTORY") || type.includes("STOCK")) {
    return ["inventory"];
  }

  // Customer receipt / complaint anomaly -> strictly customer node only
  if (type.includes("RECEIPT") || type.includes("COMPLAINT") || type.includes("FAKE_BILL")) {
    return ["customer"];
  }

  // Payment-order desync (D01): directly involves orders and payment
  if (code === "D01" || type.includes("PAYMENT_SYNC") || type.includes("PAYMENT_ORDER_DESYNC")) {
    const targets: NetworkNodeId[] = [];
    if (anomaly.affected_order_id || type.includes("ORDER") || code === "D01") {
      targets.push("orders");
    }
    if (anomaly.affected_payment_id || type.includes("PAYMENT") || code === "D01") {
      targets.push("payment");
    }
    return targets;
  }

  // Payment-only anomaly (D02)
  if (code === "D02" || (Boolean(anomaly.affected_payment_id) && !anomaly.affected_order_id)) {
    return ["payment"];
  }

  // Order-only anomaly (D03)
  if (code === "D03" || (Boolean(anomaly.affected_order_id) && !anomaly.affected_payment_id)) {
    return ["orders"];
  }

  return [];
}

/**
 * Determine whether a RecoveryCommand represents an unresolved uncertain outcome.
 */
export function isCommandUncertain(cmd: MinimalRecoveryCommand): boolean {
  const st = (cmd.state || "").toUpperCase();
  const cert = (cmd.execution_certainty || "").toUpperCase();
  if (st === "UNKNOWN_OUTCOME") return true;
  if (
    (st === "MANUAL_REVIEW" || st === "EXECUTING") &&
    (cert === "UNKNOWN" || cert === "COMMAND_EXECUTION_UNKNOWN")
  ) {
    return true;
  }
  return false;
}

/**
 * Strictly link a RecoveryCommand to its exact anomaly occurrence.
 * Priority: exact `anomaly_id` match > exact `case_id` match > legacy `target_order_id` ONLY when
 * command has no `anomaly_id` and no `case_id` (prevents linking old order commands to new incidents!).
 */
export function findLinkedRecoveryCommand(
  anomaly: MinimalAnomaly,
  commands: MinimalRecoveryCommand[],
): MinimalRecoveryCommand | null {
  const byAnomalyId = commands.find((c) => c.anomaly_id && c.anomaly_id === anomaly.id);
  if (byAnomalyId) return byAnomalyId;

  if (anomaly.linked_case_id) {
    const byCaseId = commands.find(
      (c) => !c.anomaly_id && c.case_id && c.case_id === anomaly.linked_case_id,
    );
    if (byCaseId) return byCaseId;
  }

  if (anomaly.affected_order_id) {
    const byLegacyOrder = commands.find(
      (c) =>
        !c.anomaly_id &&
        !c.case_id &&
        c.target_order_id &&
        c.target_order_id === anomaly.affected_order_id,
    );
    if (byLegacyOrder) return byLegacyOrder;
  }

  return null;
}

/**
 * Determine whether a single anomaly has been genuinely verified as recovered
 * (and has no conflicting UNKNOWN_OUTCOME command linked to the same occurrence).
 */
export function isAnomalyVerifiedRecovered(
  anomaly: MinimalAnomaly,
  commands: MinimalRecoveryCommand[],
): boolean {
  if (
    anomaly.lifecycle_state !== "RECOVERED" ||
    anomaly.verification_verdict !== "VERIFIED_RECOVERY"
  ) {
    return false;
  }
  const linked = findLinkedRecoveryCommand(anomaly, commands);
  if (linked && isCommandUncertain(linked)) {
    return false;
  }
  return true;
}

/**
 * Compute newly arrived, deduplicated event IDs scoped strictly to `(session_id, world_epoch)`.
 * Changing session or world_epoch resets the tracker so old events never bleed across scopes.
 */
export function trackFreshSignalEvents(
  events: MinimalBusinessEvent[],
  scopeKey: string,
  prevTracker?: SignalTrackerState | null,
): { freshEventIds: string[]; nextTracker: SignalTrackerState } {
  const currentIds = events.map((e) => e.event_id).filter(Boolean);
  if (!prevTracker || prevTracker.scopeKey !== scopeKey) {
    return {
      freshEventIds: [],
      nextTracker: {
        scopeKey,
        seenEventIds: currentIds.slice(0, 200),
      },
    };
  }

  const seenSet = new Set(prevTracker.seenEventIds);
  const fresh: string[] = [];
  for (const id of currentIds) {
    if (!seenSet.has(id)) {
      fresh.push(id);
      seenSet.add(id);
    }
  }
  return {
    freshEventIds: fresh,
    nextTracker: {
      scopeKey,
      seenEventIds: Array.from(seenSet).slice(-200),
    },
  };
}

function eventTargetsNode(eventType: string): NetworkNodeId[] {
  const t = (eventType || "").toUpperCase();
  const nodes: NetworkNodeId[] = [];
  if (t.includes("ORDER")) nodes.push("orders");
  if (t.includes("PAYMENT")) nodes.push("payment");
  if (t.includes("REFUND")) nodes.push("refund");
  if (t.includes("INVENTORY") || t.includes("STOCK")) nodes.push("inventory");
  if (t.includes("OUTBOX")) nodes.push("outbox");
  if (t.includes("COMPLAINT") || t.includes("RECEIPT") || t.includes("CUSTOMER")) {
    nodes.push("customer");
  }
  return nodes;
}

/**
 * Build a truthful same-occurrence Before & After comparison from one anomaly ID.
 * Never compares unrelated active counts vs historical recovered counts.
 */
export function buildSameAnomalyBeforeAfter(
  anomalies: MinimalAnomaly[],
  commands: MinimalRecoveryCommand[],
): BeforeAfterComparison | null {
  if (anomalies.length === 0) return null;

  // Prefer the most recent anomaly that has a recovery command or verified/uncertain outcome,
  // otherwise the latest active anomaly.
  const target =
    anomalies.find((a) => findLinkedRecoveryCommand(a, commands) !== null) ??
    anomalies.find((a) => a.lifecycle_state === "RECOVERED") ??
    anomalies[0];

  const linkedCmd = findLinkedRecoveryCommand(target, commands);

  const targetRef = target.affected_order_id ?? target.affected_payment_id ?? target.id;
  const beforeSummaryVi =
    target.rationale || `Phát hiện bất thường ${target.anomaly_type} (${target.detector_code}).`;

  const actionTakenVi = linkedCmd
    ? `Lệnh ${linkedCmd.command} (${linkedCmd.policy_decision}, trạng thái ${linkedCmd.state}).`
    : target.recovery_source
      ? `Nguồn xử lý: ${target.recovery_source}.`
      : "Chưa thực thi lệnh thay đổi trạng thái nào.";

  if (linkedCmd && isCommandUncertain(linkedCmd)) {
    return {
      anomalyId: target.id,
      detectorCode: target.detector_code,
      anomalyType: target.anomaly_type,
      targetRef,
      beforeSummaryVi,
      actionTakenVi,
      afterSummaryVi:
        "Kết quả thực thi chưa chắc chắn (UNKNOWN_OUTCOME). Hệ thống giữ khóa an toàn và không thử lại mù quáng.",
      verificationVerdict: target.verification_verdict ?? "UNKNOWN_OUTCOME",
      outcome: "UNKNOWN_OUTCOME",
    };
  }

  if (isAnomalyVerifiedRecovered(target, commands)) {
    return {
      anomalyId: target.id,
      detectorCode: target.detector_code,
      anomalyType: target.anomaly_type,
      targetRef,
      beforeSummaryVi,
      actionTakenVi,
      afterSummaryVi:
        "Verifier độc lập đã đọc lại trạng thái thực tế và xác nhận phục hồi thành công (VERIFIED_RECOVERY).",
      verificationVerdict: target.verification_verdict,
      outcome: "VERIFIED_RECOVERY",
    };
  }

  if (target.lifecycle_state === "ESCALATED") {
    return {
      anomalyId: target.id,
      detectorCode: target.detector_code,
      anomalyType: target.anomaly_type,
      targetRef,
      beforeSummaryVi,
      actionTakenVi,
      afterSummaryVi: "Đã chuyển chuyên viên vận hành xem xét để đảm bảo an toàn tài chính.",
      verificationVerdict: target.verification_verdict,
      outcome: "ESCALATED",
    };
  }

  return {
    anomalyId: target.id,
    detectorCode: target.detector_code,
    anomalyType: target.anomaly_type,
    targetRef,
    beforeSummaryVi,
    actionTakenVi,
    afterSummaryVi: "Chưa có kết quả xác minh phục hồi cuối cùng.",
    verificationVerdict: target.verification_verdict,
    outcome: "IN_PROGRESS",
  };
}

/**
 * Master pure evaluation function computing the complete truthful visual state snapshot.
 */
export function evaluateGuardianVisualState<TAnomaly extends MinimalAnomaly>(
  overview: (Omit<MinimalOverviewInput, "anomalies"> & { anomalies: TAnomaly[] }) | null,
  options: {
    loading?: boolean;
    nowMs?: number;
    staleThresholdMs?: number;
    prevTracker?: SignalTrackerState | null;
  } = {},
): VisualStateSnapshot<TAnomaly> {
  const nowMs = options.nowMs ?? Date.now();
  const staleThresholdMs = options.staleThresholdMs ?? DEFAULT_STALE_THRESHOLD_MS;

  if (!overview) {
    const fallbackStatus: NetworkNodeStatus = options.loading ? "UNKNOWN" : "DISCONNECTED";
    return {
      scopeKey: "uninitialized",
      guardianState: options.loading ? "INITIALIZING" : "DISCONNECTED",
      freshness: options.loading ? "INITIALIZING" : "DISCONNECTED",
      isConnected: false,
      isWorkerHealthy: false,
      isReadOnlyPreview: false,
      hasUncertainOutcome: false,
      nodes: (Object.keys(NODE_METADATA) as NetworkNodeId[]).map((id) => ({
        id,
        ...NODE_METADATA[id],
        status: fallbackStatus,
        metricText: options.loading ? "Đang khởi tạo..." : "Mất kết nối",
        detailVi: options.loading
          ? "Đang thiết lập phiên quan sát với Backend."
          : "Không thể kết nối tới FinResolve Backend để xác nhận trạng thái.",
        updatedAt: null,
        anomalies: [],
        activeAnomalies: [],
        verifiedAnomalies: [],
        linkedCaseIds: [],
        hasFreshSignal: false,
      })),
      openWorldAnomalies: [],
      activeCaseIds: [],
      activeToolNames: [],
      freshEventIds: [],
      nextTracker: { scopeKey: "uninitialized", seenEventIds: [] },
      beforeAfter: null,
    };
  }

  const scopeKey = `${overview.session_id}:epoch:${overview.world_epoch}`;
  const isReadOnlyPreview =
    overview.workspace_role === "READ_ONLY_PREVIEW" ||
    overview.guardian.connectivity_status === "READ_ONLY_PREVIEW";
  const isConnected =
    !isReadOnlyPreview && overview.guardian.connectivity_status === "CONNECTED";
  const isWorkerHealthy = Boolean(overview.guardian.worker_healthy);

  // Prompt 15.3 Section 6.2: Evaluate freshness using BOTH actual monitor scan/observation
  // timestamp AND API response timestamp — stale if EITHER exceeds staleThresholdMs!
  const candidateTimestamps = [
    overview.freshness_meta?.last_successful_scan_at,
    overview.guardian.last_scan_at,
    overview.freshness_meta?.telemetry_window_end,
    overview.updated_at,
  ]
    .map((iso) => (iso ? Date.parse(iso) : Number.NaN))
    .filter((ms) => Number.isFinite(ms));
  const isStale = candidateTimestamps.some((ms) => nowMs - ms > staleThresholdMs);
  const freshness: DataFreshnessStatus = !isConnected
    ? "DISCONNECTED"
    : isStale
      ? "STALE"
      : "FRESH";

  const commands = overview.recovery_commands ?? [];
  const anomalies = overview.anomalies ?? [];
  const events = overview.recent_business_events ?? [];
  const timeline = overview.timeline ?? [];

  const hasUncertainOutcome =
    (overview.unresolved_uncertainty_guards ?? 0) > 0 ||
    commands.some((c) => isCommandUncertain(c));

  const activeAnomaliesAll = anomalies.filter((a) =>
    ["OBSERVED", "INVESTIGATING", "RECOVERY_PENDING"].includes(a.lifecycle_state),
  );
  const activeCaseIdSet = new Set(
    activeAnomaliesAll.map((a) => a.linked_case_id).filter((id): id is string => Boolean(id)),
  );

  // Strictly scope tool-read investigating highlights to active investigation cases ONLY
  const activeToolSet = new Set<string>();
  const isActivelyInvestigating =
    overview.guardian.queued_jobs > 0 ||
    overview.guardian.supervisor_status === "INVESTIGATING" ||
    activeAnomaliesAll.some((a) => a.lifecycle_state === "INVESTIGATING");

  if (isActivelyInvestigating && activeCaseIdSet.size > 0) {
    for (const item of timeline) {
      if (!item.case_id || !activeCaseIdSet.has(item.case_id)) continue;
      const toolName = String(
        (item.technical_trace?.tool_name as string | undefined) ?? "",
      ).toLowerCase();
      if (toolName) activeToolSet.add(toolName);
    }
  }

  // Fresh, deduplicated event signals scoped to (session_id, world_epoch)
  const { freshEventIds, nextTracker } = trackFreshSignalEvents(
    events,
    scopeKey,
    options.prevTracker,
  );
  const freshNodes = new Set<NetworkNodeId>();
  if (freshEventIds.length > 0 && freshness === "FRESH") {
    const freshSet = new Set(freshEventIds);
    for (const ev of events) {
      if (!freshSet.has(ev.event_id)) continue;
      for (const nid of eventTargetsNode(ev.event_type)) {
        freshNodes.add(nid);
      }
    }
  }

  // Partition anomalies strictly by node vs open-world unattributed
  const nodeAnoms: Record<NetworkNodeId, TAnomaly[]> = {
    customer: [],
    orders: [],
    payment: [],
    refund: [],
    inventory: [],
    outbox: [],
    policy: [],
  };
  const openWorldAnomalies: TAnomaly[] = [];

  for (const anom of anomalies) {
    const targets = mapAnomalyToNodes(anom);
    if (targets.length === 0) {
      openWorldAnomalies.push(anom);
    } else {
      for (const nid of targets) {
        nodeAnoms[nid].push(anom);
      }
    }
  }

  const computeNodeStatus = (
    id: NetworkNodeId,
    list: TAnomaly[],
    hasObservedEvidence: boolean,
    isInvestigatingTool: boolean,
  ): { status: NetworkNodeStatus; active: TAnomaly[]; verified: TAnomaly[] } => {
    const active = list.filter((a) =>
      ["OBSERVED", "INVESTIGATING", "RECOVERY_PENDING"].includes(a.lifecycle_state),
    );
    const verified = list.filter((a) => isAnomalyVerifiedRecovered(a, commands));

    if (!isConnected) {
      return {
        status: isReadOnlyPreview ? "UNKNOWN" : "DISCONNECTED",
        active,
        verified,
      };
    }
    if (isStale) {
      return { status: "STALE", active, verified };
    }
    if (active.some((a) => a.lifecycle_state === "RECOVERY_PENDING")) {
      return { status: "RECOVERY_PENDING", active, verified };
    }
    if (active.length > 0) {
      return {
        status: isInvestigatingTool ? "INVESTIGATING" : "ANOMALY",
        active,
        verified,
      };
    }
    if (isInvestigatingTool) {
      return { status: "INVESTIGATING", active, verified };
    }
    if (id === "policy") {
      if (hasUncertainOutcome) return { status: "UNKNOWN", active, verified };
      if (commands.some((c) => c.state === "EXECUTING" || c.state === "VERIFYING")) {
        return { status: "RECOVERY_PENDING", active, verified };
      }
      if (
        commands.some(
          (c) =>
            c.state === "VERIFIED" && c.execution_certainty === "COMMAND_EXECUTION_VERIFIED",
        )
      ) {
        return { status: "VERIFIED", active, verified };
      }
      return { status: hasObservedEvidence ? "HEALTHY" : "UNKNOWN", active, verified };
    }
    if (id === "outbox") {
      // Prompt 15.3 Section 6.4: Live outbox backlog (> 0) MUST NEVER be hidden behind historical
      // recovered MISSING_EVENT_DELIVERY incidents!
      const liveLag = overview.business_health.outbox_lag;
      if (typeof liveLag === "number" && liveLag > 0) {
        return { status: "ANOMALY", active, verified };
      }
    }
    if (verified.length > 0) {
      return { status: "VERIFIED", active, verified };
    }
    if (freshNodes.has(id)) {
      return { status: "ACTIVE", active, verified };
    }
    if (hasObservedEvidence) {
      return { status: "HEALTHY", active, verified };
    }
    return { status: "UNKNOWN", active, verified };
  };

  const ordersObs = overview.kpis.orders_observed;
  const paymentsObs = overview.kpis.payments_observed;
  const outboxLag = overview.business_health.outbox_lag;
  const hasTelemetry = Boolean(overview.business_health.telemetry_available);
  const refundEventCount = events.filter((e) => e.event_type.toUpperCase().includes("REFUND")).length;
  const invEventCount = events.filter((e) =>
    e.event_type.toUpperCase().includes("INVENTORY"),
  ).length;
  const custEventCount = events.filter((e) => {
    const t = e.event_type.toUpperCase();
    return t.includes("COMPLAINT") || t.includes("RECEIPT") || t.includes("CUSTOMER");
  }).length;

  const nodeDefinitions: Array<{
    id: NetworkNodeId;
    hasEvidence: boolean;
    isToolActive: boolean;
    metricText: string;
  }> = [
    {
      id: "customer",
      hasEvidence: events.length > 0 || custEventCount > 0,
      isToolActive: activeToolSet.has("get_case_evidence"),
      metricText:
        custEventCount > 0
          ? `${custEventCount} khiếu nại / biên lai`
          : events.length > 0
            ? `${events.length} sự kiện gần đây`
            : "Chưa có sự kiện mới",
    },
    {
      id: "orders",
      hasEvidence: ordersObs !== null && ordersObs !== undefined,
      isToolActive: activeToolSet.has("get_order"),
      metricText:
        ordersObs !== null && ordersObs !== undefined
          ? `${ordersObs} đơn quan sát`
          : "Chưa có dữ liệu đơn",
    },
    {
      id: "payment",
      hasEvidence: paymentsObs !== null && paymentsObs !== undefined,
      isToolActive:
        activeToolSet.has("get_payment_record") || activeToolSet.has("find_payment_candidates"),
      metricText:
        paymentsObs !== null && paymentsObs !== undefined
          ? `${paymentsObs} giao dịch`
          : "Chưa có dữ liệu thanh toán",
    },
    {
      id: "refund",
      hasEvidence: refundEventCount > 0 || nodeAnoms.refund.length > 0,
      isToolActive: activeToolSet.has("get_refund_record"),
      metricText:
        refundEventCount > 0
          ? `${refundEventCount} sự kiện hoàn tiền`
          : nodeAnoms.refund.length > 0
            ? `${nodeAnoms.refund.length} bất thường hoàn tiền`
            : "Chưa có mẫu hoàn tiền",
    },
    {
      id: "inventory",
      hasEvidence: invEventCount > 0 || nodeAnoms.inventory.length > 0,
      isToolActive: activeToolSet.has("get_inventory"),
      metricText:
        nodeAnoms.inventory.length > 0
          ? `${nodeAnoms.inventory.length} cảnh báo tồn kho`
          : invEventCount > 0
            ? `${invEventCount} cập nhật kho`
            : "Chưa có telemetry kho",
    },
    {
      id: "outbox",
      hasEvidence: hasTelemetry && outboxLag !== null && outboxLag !== undefined,
      isToolActive: false,
      metricText:
        outboxLag !== null && outboxLag !== undefined
          ? `Outbox lag: ${outboxLag}`
          : "Chưa có telemetry Outbox",
    },
    {
      id: "policy",
      hasEvidence: isConnected && isWorkerHealthy,
      isToolActive:
        activeToolSet.has("get_policy") ||
        commands.some((c) => c.state === "EXECUTING" || c.state === "VERIFYING"),
      metricText:
        commands.length > 0 ? `${commands.length} lệnh thẩm định` : "Policy Engine sẵn sàng",
    },
  ];

  const nodes: NodeVisualModel<TAnomaly>[] = nodeDefinitions.map((def) => {
    const list = nodeAnoms[def.id];
    const { status, active, verified } = computeNodeStatus(
      def.id,
      list,
      def.hasEvidence,
      def.isToolActive,
    );
    const linkedCaseIds = Array.from(
      new Set(list.map((a) => a.linked_case_id).filter((id): id is string => Boolean(id))),
    );
    const detailVi =
      def.id === "outbox" && typeof outboxLag === "number" && outboxLag > 0
        ? `Hiện tại: ${outboxLag} thông tin đang chờ đồng bộ${
            verified.length > 0 ? ` · Lịch sử: ${verified.length} sự cố đã phục hồi.` : "."
          }`
        : active.length > 0
          ? active[0].rationale
          : status === "DISCONNECTED"
            ? "Mất kết nối tới nguồn dữ liệu nghiệp vụ."
            : status === "STALE"
              ? "Dữ liệu quan sát đã cũ, chưa thể xác nhận trạng thái hiện tại."
              : status === "UNKNOWN"
                ? "Chưa có đủ bằng chứng quan sát cho thành phần này trong phiên hiện tại."
                : verified.length > 0
                  ? `Đã kiểm chứng phục hồi cho ${verified.length} sự cố liên quan trực tiếp.`
                  : NODE_METADATA[def.id].roleVi;

    return {
      id: def.id,
      ...NODE_METADATA[def.id],
      status,
      metricText: def.metricText,
      detailVi,
      updatedAt: overview.updated_at,
      anomalies: list,
      activeAnomalies: active,
      verifiedAnomalies: verified,
      linkedCaseIds,
      hasFreshSignal: freshNodes.has(def.id),
    };
  });

  // Derive truthful top-level Guardian Visual State (strict priority order!)
  let guardianState: GuardianVisualState;
  if (!isConnected) {
    guardianState = "DISCONNECTED";
  } else if (!isWorkerHealthy || isStale) {
    guardianState = "DEGRADED";
  } else if (overview.kpis.pending_approvals > 0 || hasUncertainOutcome) {
    guardianState = "WAITING_APPROVAL";
  } else if (commands.some((c) => c.state === "EXECUTING" || c.state === "VERIFYING")) {
    guardianState = "RECOVERING";
  } else if (isActivelyInvestigating) {
    guardianState = "INVESTIGATING";
  } else if (activeAnomaliesAll.length > 0) {
    guardianState = "ANOMALY_DETECTED";
  } else if (
    anomalies.length > 0 &&
    anomalies.every((a) => isAnomalyVerifiedRecovered(a, commands))
  ) {
    guardianState = "VERIFIED";
  } else if (overview.business_health.baseline_status !== "ESTABLISHED" && !hasTelemetry) {
    guardianState = "WARMING_UP";
  } else {
    guardianState = "MONITORING";
  }

  return {
    scopeKey,
    guardianState,
    freshness,
    isConnected,
    isWorkerHealthy,
    isReadOnlyPreview,
    hasUncertainOutcome,
    nodes,
    openWorldAnomalies,
    activeCaseIds: Array.from(activeCaseIdSet),
    activeToolNames: Array.from(activeToolSet),
    freshEventIds,
    nextTracker,
    beforeAfter: buildSameAnomalyBeforeAfter(anomalies, commands),
  };
}
