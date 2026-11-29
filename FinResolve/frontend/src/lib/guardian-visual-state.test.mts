import assert from "node:assert/strict";
import test from "node:test";
import {
  evaluateGuardianVisualState,
  findLinkedRecoveryCommand,
  mapAnomalyToNodes,
  type MinimalAnomaly,
  type MinimalOverviewInput,
} from "./guardian-visual-state.ts";
import {
  humanizeAnomalyRationale,
  labelAnomalyType,
  labelBusinessEvent,
  labelTelemetryWindow,
  recommendUserAction,
} from "./business-language.ts";

const NOW_MS = Date.parse("2026-11-29T06:00:00.000Z");

function baseOverview(overrides: Partial<MinimalOverviewInput> = {}): MinimalOverviewInput {
  return {
    session_id: "sess_test_152",
    world_epoch: 1,
    workspace_role: "CONTROLLER",
    unresolved_uncertainty_guards: 0,
    updated_at: "2026-11-29T05:59:50.000Z",
    guardian: {
      visual_state: "MONITORING",
      supervisor_status: "MONITORING",
      worker_healthy: true,
      connectivity_status: "CONNECTED",
      model_mode: "LLM_API",
      model_name: "gemini-3.5-flash-lite",
      queued_jobs: 0,
      last_scan_at: "2026-11-29T05:59:48.000Z",
    },
    kpis: {
      orders_observed: 5,
      payments_observed: 5,
      active_anomalies: 0,
      verified_recoveries: 0,
      pending_approvals: 0,
      total_anomalies_detected: 0,
      total_cases: 0,
    },
    business_health: {
      telemetry_available: true,
      has_samples: true,
      outbox_lag: 0,
      unsynced_payments: 0,
      baseline_status: "ESTABLISHED",
    },
    anomalies: [],
    recovery_commands: [],
    recent_business_events: [],
    timeline: [],
    ...overrides,
  };
}

function makeAnomaly(overrides: Partial<MinimalAnomaly> = {}): MinimalAnomaly {
  return {
    id: "ANOM-001",
    detector_code: "D01",
    anomaly_type: "PAYMENT_SYNC_MISMATCH",
    severity: "HIGH",
    lifecycle_state: "OBSERVED",
    affected_order_id: "ORD-100",
    affected_payment_id: "PAY-100",
    linked_case_id: "CASE-100",
    rationale: "Payment succeeded while order remained PENDING.",
    verification_verdict: null,
    recovery_source: null,
    first_observed_at: "2026-11-29T05:59:00.000Z",
    last_observed_at: "2026-11-29T05:59:45.000Z",
    evidence_refs: ["EVD-1"],
    ...overrides,
  };
}

test("1. Outbox recovered MUST NOT mark Payment or Orders node VERIFIED", () => {
  const ov = baseOverview({
    anomalies: [
      makeAnomaly({
        id: "ANOM-OUTBOX-1",
        detector_code: "D06",
        anomaly_type: "MISSING_EVENT_DELIVERY",
        lifecycle_state: "RECOVERED",
        verification_verdict: "VERIFIED_RECOVERY",
        affected_order_id: null,
        affected_payment_id: null,
      }),
    ],
  });
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS });
  const outbox = snap.nodes.find((n) => n.id === "outbox")!;
  const payment = snap.nodes.find((n) => n.id === "payment")!;
  const orders = snap.nodes.find((n) => n.id === "orders")!;
  assert.equal(outbox.status, "VERIFIED");
  assert.notEqual(payment.status, "VERIFIED");
  assert.notEqual(orders.status, "VERIFIED");
});

test("2. Refund recovered MUST NOT mark Orders node VERIFIED", () => {
  const ov = baseOverview({
    anomalies: [
      makeAnomaly({
        id: "ANOM-REF-1",
        detector_code: "D04",
        anomaly_type: "REFUND_DUPLICATE_RISK",
        lifecycle_state: "RECOVERED",
        verification_verdict: "VERIFIED_RECOVERY",
        affected_order_id: "ORD-REF-1",
        affected_payment_id: null,
      }),
    ],
  });
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS });
  const refund = snap.nodes.find((n) => n.id === "refund")!;
  const orders = snap.nodes.find((n) => n.id === "orders")!;
  assert.equal(refund.status, "VERIFIED");
  assert.notEqual(orders.status, "VERIFIED");
});

test("3. UNKNOWN_OUTCOME command MUST NEVER display VERIFIED or success", () => {
  const ov = baseOverview({
    unresolved_uncertainty_guards: 1,
    anomalies: [
      makeAnomaly({
        id: "ANOM-UNK-1",
        lifecycle_state: "RECOVERED",
        verification_verdict: "VERIFIED_RECOVERY",
        affected_order_id: "ORD-UNK-1",
      }),
    ],
    recovery_commands: [
      {
        id: "RCMD-UNK-1",
        command: "SYNC_ORDER_PAYMENT_STATUS",
        state: "UNKNOWN_OUTCOME",
        execution_certainty: "COMMAND_EXECUTION_UNKNOWN",
        policy_decision: "ALLOW_POLICY_ENGINE",
        target_order_id: "ORD-UNK-1",
        updated_at: "2026-11-29T05:59:45.000Z",
      },
    ],
  });
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS });
  assert.equal(snap.hasUncertainOutcome, true);
  assert.notEqual(snap.guardianState, "VERIFIED");
  assert.equal(snap.beforeAfter?.outcome, "UNKNOWN_OUTCOME");
  assert.notEqual(snap.nodes.find((n) => n.id === "orders")?.status, "VERIFIED");
});

test("4. Stale data MUST NOT display HEALTHY", () => {
  const ov = baseOverview({
    updated_at: "2026-11-29T05:50:00.000Z", // 10 minutes old!
  });
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS, staleThresholdMs: 60_000 });
  assert.equal(snap.freshness, "STALE");
  assert.equal(snap.guardianState, "DEGRADED");
  for (const node of snap.nodes) {
    assert.equal(node.status, "STALE");
  }
});

test("5. Worker disconnected MUST surface DEGRADED/warning clearly", () => {
  const ov = baseOverview({
    guardian: {
      ...baseOverview().guardian,
      worker_healthy: false,
    },
  });
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS });
  assert.equal(snap.isWorkerHealthy, false);
  assert.equal(snap.guardianState, "DEGRADED");
});

test("6. New active anomaly MUST NOT be masked by historical VERIFIED state", () => {
  const ov = baseOverview({
    anomalies: [
      makeAnomaly({
        id: "ANOM-OLD-VERIFIED",
        lifecycle_state: "RECOVERED",
        verification_verdict: "VERIFIED_RECOVERY",
        affected_order_id: "ORD-OLD",
        affected_payment_id: "PAY-OLD",
      }),
      makeAnomaly({
        id: "ANOM-NEW-ACTIVE",
        lifecycle_state: "OBSERVED",
        verification_verdict: null,
        affected_order_id: "ORD-NEW",
        affected_payment_id: "PAY-NEW",
      }),
    ],
  });
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS });
  assert.equal(snap.guardianState, "ANOMALY_DETECTED");
  assert.equal(snap.nodes.find((n) => n.id === "orders")?.status, "ANOMALY");
  assert.equal(snap.nodes.find((n) => n.id === "payment")?.status, "ANOMALY");
});

test("7. Old tool call from closed case MUST NOT trigger investigation animation", () => {
  const ov = baseOverview({
    anomalies: [
      makeAnomaly({
        id: "ANOM-CLOSED",
        linked_case_id: "CASE-OLD",
        lifecycle_state: "RECOVERED",
        verification_verdict: "VERIFIED_RECOVERY",
      }),
    ],
    timeline: [
      {
        id: "TL-OLD",
        kind: "TOOL_READ_COMPLETED",
        label_vi: "Tool",
        detail_vi: "",
        case_id: "CASE-OLD",
        job_id: "JOB-OLD",
        timestamp: "2026-11-29T05:58:00.000Z",
        technical_trace: { tool_name: "get_payment_record" },
      },
    ],
  });
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS });
  assert.deepEqual(snap.activeToolNames, []);
  assert.notEqual(snap.nodes.find((n) => n.id === "payment")?.status, "INVESTIGATING");
});

test("8. Duplicate event IDs MUST NOT replay signal animations", () => {
  const ov = baseOverview({
    recent_business_events: [
      {
        event_id: "EV-1",
        event_type: "ORDER_CREATED",
        order_id: "ORD-1",
        payment_id: null,
        occurred_at: "2026-11-29T05:59:40.000Z",
      },
    ],
  });
  const first = evaluateGuardianVisualState(ov, { nowMs: NOW_MS });
  assert.deepEqual(first.freshEventIds, []);

  // Same event again -> still 0 fresh signals
  const second = evaluateGuardianVisualState(ov, {
    nowMs: NOW_MS,
    prevTracker: first.nextTracker,
  });
  assert.deepEqual(second.freshEventIds, []);
  assert.equal(second.nodes.find((n) => n.id === "orders")?.hasFreshSignal, false);

  // Genuine new event arrives -> triggers fresh signal once
  const ovWithNew = baseOverview({
    recent_business_events: [
      ...ov.recent_business_events,
      {
        event_id: "EV-2",
        event_type: "PAYMENT_SUCCEEDED",
        order_id: "ORD-1",
        payment_id: "PAY-1",
        occurred_at: "2026-11-29T05:59:55.000Z",
      },
    ],
  });
  const third = evaluateGuardianVisualState(ovWithNew, {
    nowMs: NOW_MS,
    prevTracker: second.nextTracker,
  });
  assert.deepEqual(third.freshEventIds, ["EV-2"]);
  assert.equal(third.nodes.find((n) => n.id === "payment")?.hasFreshSignal, true);
});

test("9. World epoch change resets visual tracker and drops prior scope signals", () => {
  const ov1 = baseOverview({
    world_epoch: 1,
    recent_business_events: [
      {
        event_id: "EV-E1",
        event_type: "ORDER_CREATED",
        order_id: "ORD-E1",
        payment_id: null,
        occurred_at: "2026-11-29T05:59:40.000Z",
      },
    ],
  });
  const snap1 = evaluateGuardianVisualState(ov1, { nowMs: NOW_MS });

  const ov2 = baseOverview({ world_epoch: 2, recent_business_events: [] });
  const snap2 = evaluateGuardianVisualState(ov2, {
    nowMs: NOW_MS,
    prevTracker: snap1.nextTracker,
  });
  assert.equal(snap2.scopeKey, "sess_test_152:epoch:2");
  assert.deepEqual(snap2.nextTracker.seenEventIds, []);
});

test("10. Session change drops prior session state cleanly", () => {
  const ovA = baseOverview({ session_id: "sess_A" });
  const snapA = evaluateGuardianVisualState(ovA, { nowMs: NOW_MS });
  const ovB = baseOverview({ session_id: "sess_B" });
  const snapB = evaluateGuardianVisualState(ovB, {
    nowMs: NOW_MS,
    prevTracker: snapA.nextTracker,
  });
  assert.notEqual(snapA.scopeKey, snapB.scopeKey);
  assert.equal(snapB.scopeKey, "sess_B:epoch:1");
});

test("11. Missing telemetry for Refund & Inventory reports UNKNOWN, never fabricated HEALTHY", () => {
  const ov = baseOverview();
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS });
  assert.equal(snap.nodes.find((n) => n.id === "refund")?.status, "UNKNOWN");
  assert.equal(snap.nodes.find((n) => n.id === "inventory")?.status, "UNKNOWN");
});

test("12. Multiple anomalies on a single node are ALL preserved for selection", () => {
  const ov = baseOverview({
    anomalies: [
      makeAnomaly({ id: "ANOM-O1", affected_order_id: "ORD-1", affected_payment_id: "PAY-1" }),
      makeAnomaly({ id: "ANOM-O2", affected_order_id: "ORD-2", affected_payment_id: "PAY-2" }),
    ],
  });
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS });
  const orders = snap.nodes.find((n) => n.id === "orders")!;
  assert.equal(orders.anomalies.length, 2);
  assert.deepEqual(
    orders.anomalies.map((a) => a.id),
    ["ANOM-O1", "ANOM-O2"],
  );
});

test("13. Open-world degradation anomaly is NOT falsely attributed to Payment/Orders without evidence", () => {
  const ov = baseOverview({
    anomalies: [
      makeAnomaly({
        id: "ANOM-OW-1",
        detector_code: "D08",
        anomaly_type: "OPERATIONAL_DEGRADATION",
        affected_order_id: null,
        affected_payment_id: null,
      }),
    ],
  });
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS });
  assert.equal(snap.openWorldAnomalies.length, 1);
  assert.equal(snap.nodes.find((n) => n.id === "orders")?.anomalies.length, 0);
  assert.equal(snap.nodes.find((n) => n.id === "payment")?.anomalies.length, 0);
});

test("14. Before/After comparison uses the exact same anomaly occurrence ID", () => {
  const ov = baseOverview({
    anomalies: [
      makeAnomaly({
        id: "ANOM-BA-42",
        lifecycle_state: "RECOVERED",
        verification_verdict: "VERIFIED_RECOVERY",
        affected_order_id: "ORD-BA-42",
      }),
    ],
    recovery_commands: [
      {
        id: "RCMD-BA-42",
        command: "SYNC_ORDER_PAYMENT_STATUS",
        state: "VERIFIED",
        execution_certainty: "COMMAND_EXECUTION_VERIFIED",
        policy_decision: "ALLOW_POLICY_ENGINE_LOCAL_MOCK_L",
        target_order_id: "ORD-BA-42",
        updated_at: "2026-11-29T05:59:50.000Z",
      },
    ],
  });
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS });
  assert.equal(snap.beforeAfter?.anomalyId, "ANOM-BA-42");
  assert.equal(snap.beforeAfter?.targetRef, "ORD-BA-42");
  assert.equal(snap.beforeAfter?.outcome, "VERIFIED_RECOVERY");
});

test("15. Prompt 15.3: D07 FINANCIAL_EVIDENCE_CONFLICT maps to customer/orders/payment, NOT open-world", () => {
  const anom = makeAnomaly({
    id: "ANOM-D07-1",
    detector_code: "D07",
    anomaly_type: "FINANCIAL_EVIDENCE_CONFLICT",
    affected_order_id: "ORD-D07",
    affected_payment_id: "PAY-D07",
  });
  const nodes = mapAnomalyToNodes(anom);
  assert.deepEqual(nodes, ["customer", "orders", "payment"]);
});

test("16. Prompt 15.3: Live outbox_lag > 0 MUST NOT display VERIFIED even with 12 historical recoveries", () => {
  const ov = baseOverview({
    business_health: {
      telemetry_available: true,
      has_samples: true,
      outbox_lag: 12,
      unsynced_payments: 0,
      baseline_status: "ESTABLISHED",
    },
    anomalies: [
      makeAnomaly({
        id: "ANOM-OB-OLD",
        detector_code: "D06",
        anomaly_type: "MISSING_EVENT_DELIVERY",
        lifecycle_state: "RECOVERED",
        verification_verdict: "VERIFIED_RECOVERY",
        affected_order_id: null,
        affected_payment_id: null,
      }),
    ],
  });
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS });
  const outbox = snap.nodes.find((n) => n.id === "outbox")!;
  assert.equal(outbox.status, "ANOMALY");
  assert.match(outbox.detailVi, /12 thông tin đang chờ đồng bộ/);
});

test("17. Prompt 15.3: Command linkage prioritizes anomaly_id over shared target_order_id", () => {
  const newAnom = makeAnomaly({ id: "ANOM-NEW-2", affected_order_id: "ORD-SAME" });
  const oldCmd = {
    id: "RCMD-OLD",
    anomaly_id: "ANOM-OLD-1",
    command: "SYNC_ORDER_PAYMENT_STATUS",
    state: "VERIFIED",
    execution_certainty: "COMMAND_EXECUTION_VERIFIED",
    policy_decision: "ALLOW",
    target_order_id: "ORD-SAME",
    updated_at: "2026-11-29T05:50:00.000Z",
  };
  assert.equal(findLinkedRecoveryCommand(newAnom, [oldCmd]), null);
});

test("18. Prompt 15.3: Freshness uses last_successful_scan_at rather than API response updated_at", () => {
  const ov = baseOverview({
    updated_at: "2026-11-29T05:59:59.000Z", // API responded 1s ago
    freshness_meta: {
      api_responded_at: "2026-11-29T05:59:59.000Z",
      last_successful_scan_at: "2026-11-29T05:50:00.000Z", // Monitor scan is 10m stale!
    },
  });
  const snap = evaluateGuardianVisualState(ov, { nowMs: NOW_MS, staleThresholdMs: 60_000 });
  assert.equal(snap.freshness, "STALE");
  assert.equal(snap.guardianState, "DEGRADED");
});

test("19. Prompt 15.3: Business Language Layer translates codes and provides safe unknown fallback", () => {
  assert.equal(labelBusinessEvent("PAYMENT_SUCCEEDED"), "Khách hàng đã thanh toán thành công");
  assert.equal(labelAnomalyType("PAYMENT_SYNC_MISMATCH"), "Thanh toán và đơn hàng chưa khớp");
  assert.equal(labelTelemetryWindow("FIXED60"), "Cửa sổ đo 60 giây");
  assert.equal(labelBusinessEvent("BRAND_NEW_CODE"), "Hoạt động nghiệp vụ mới từ cửa hàng");
  assert.equal(recommendUserAction("ESCALATED", null, false).tone, "urgent");
});

test("20. Prompt 15.3.1: humanizeAnomalyRationale translates raw backend rationales cleanly", () => {
  assert.match(
    humanizeAnomalyRationale("outbox_lag_count=12 >= 10", "MISSING_EVENT_DELIVERY"),
    /12 thông tin đang chờ đồng bộ.*10/,
  );
  assert.match(
    humanizeAnomalyRationale("Receipt claim CMP-1 -> CLAIM_CONTRADICTED", "FINANCIAL_EVIDENCE_CONFLICT"),
    /mâu thuẫn với dữ liệu giao dịch/,
  );
  assert.match(
    humanizeAnomalyRationale("payment succeeded while order pending", "PAYMENT_SYNC_MISMATCH"),
    /thanh toán đã thành công nhưng trạng thái đơn hàng/,
  );
  assert.match(
    humanizeAnomalyRationale("", null),
    /AI Guardian đang tiếp tục theo dõi/,
  );
});
