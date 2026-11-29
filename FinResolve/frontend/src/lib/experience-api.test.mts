import assert from "node:assert/strict";
import test from "node:test";
import {
  computeAdaptivePollIntervalMs,
  describeVnpayCapability,
  detectOverviewToasts,
  formatMetricOrEmpty,
  formatPercentOrEmpty,
  formatVnd,
  isStaleResponse,
  labelOrderStatusVi,
  labelPaymentStatusVi,
  labelRefundStatusVi,
  translateBusinessEventVi,
  type OverviewToastInput,
} from "./experience-utils.ts";

test("Guardian separates VNPAY configuration, verified evidence, and unavailable QueryDR", () => {
  const capability = {
    vnpay_configured: true,
    vnpay_evidence_sources: ["VNPAY_IPN" as const],
    vnpay_querydr_available: false,
  };
  assert.deepEqual(describeVnpayCapability(capability, false), {
    configuration: "Đã cấu hình Sandbox",
    evidence: "Đã xác minh chữ ký qua IPN",
    querydr: "Không khả dụng trong cấu hình hiện tại",
  });
  assert.equal(describeVnpayCapability(capability, true).configuration, "Chế độ chỉ xem");
});

test("Guardian distinguishes unknown capability from enabled QueryDR without live evidence", () => {
  assert.deepEqual(describeVnpayCapability(undefined, false), {
    configuration: "Chưa rõ cấu hình",
    evidence: "Chưa đọc được bằng chứng",
    querydr: "Chưa rõ cấu hình",
  });
  const configured = {
    vnpay_configured: true,
    vnpay_querydr_available: true,
  };
  assert.equal(
    describeVnpayCapability({ ...configured, vnpay_evidence_sources: [] }, false).querydr,
    "Đã bật trong cấu hình, chưa xác minh live",
  );
  assert.equal(
    describeVnpayCapability({ ...configured, vnpay_evidence_sources: ["VNPAY_QUERYDR"] }, false).querydr,
    "Đã ghi nhận phản hồi có chữ ký hợp lệ",
  );
});

function makeOverview(
  overrides: Partial<OverviewToastInput> = {},
): OverviewToastInput {
  return {
    session_id: "sess_test_1",
    world_epoch: 1,
    updated_at: "2026-11-26T12:00:00Z",
    kpis: {
      total_anomalies_detected: 0,
      verified_recoveries: 0,
    },
    ...overrides,
  };
}

test("Prompt 15: adaptive poll interval speeds up when active and backs off on errors", () => {
  assert.equal(computeAdaptivePollIntervalMs("MONITORING", 0, 0), 10_000);
  assert.equal(computeAdaptivePollIntervalMs("INVESTIGATING", 0, 0), 4_000);
  assert.equal(computeAdaptivePollIntervalMs("RECOVERING", 0, 0), 4_000);
  assert.equal(computeAdaptivePollIntervalMs("MONITORING", 2, 0), 4_000);
  assert.equal(computeAdaptivePollIntervalMs("MONITORING", 0, 1), 8_000);
  assert.equal(computeAdaptivePollIntervalMs("MONITORING", 0, 5), 30_000);
});

test("Prompt 15: stale response guard prevents out-of-order responses from overwriting state", () => {
  assert.equal(isStaleResponse(1, 2), true);
  assert.equal(isStaleResponse(2, 2), false);
  assert.equal(isStaleResponse(3, 2), false);
});

test("Prompt 15: metric formatters never fabricate numbers for null/undefined values", () => {
  assert.equal(formatMetricOrEmpty(null), "Chưa có dữ liệu");
  assert.equal(formatMetricOrEmpty(undefined, " ms"), "Chưa có dữ liệu");
  assert.equal(formatMetricOrEmpty(120, " ms"), "120 ms");
  assert.equal(formatPercentOrEmpty(null), "Chưa có dữ liệu");
  assert.equal(formatPercentOrEmpty(0.125), "12.5%");
});

test("Prompt 15.6.1: exception-driven notification engine stays quiet on routine changes and fires on actionable exceptions", () => {
  const prev = makeOverview({ anomalies: [], pending_approvals: [], source_available: true });

  // Routine counter bump without actionable HIGH/CRITICAL anomaly must NOT spam user
  const routineNext = makeOverview({
    updated_at: "2026-11-26T12:00:10Z",
    kpis: { total_anomalies_detected: 1, verified_recoveries: 1 },
    anomalies: [
      { id: "ANOM-LOW-1", detector_code: "D08", severity: "LOW", lifecycle_state: "OBSERVED" },
    ],
    source_available: true,
  });
  assert.equal(detectOverviewToasts(prev, routineNext).length, 0);

  // Actionable HIGH anomaly + pending approval + budget exhaustion fire deduped toasts
  const actionableNext = makeOverview({
    updated_at: "2026-11-26T12:00:20Z",
    anomalies: [
      {
        id: "ANOM-D02-1",
        detector_code: "D02",
        severity: "CRITICAL",
        lifecycle_state: "INVESTIGATING",
        title_vi: "Thanh toán trên đơn đã hủy",
        affected_order_id: "ORD-99",
      },
    ],
    pending_approvals: [{ id: "PROP-1", action_type: "REFUND" }],
    llm_budget_exhausted: true,
    source_available: true,
  });
  const toasts = detectOverviewToasts(prev, actionableNext);
  assert.equal(toasts.length, 3);
  assert.equal(toasts[0].dedupFingerprint, "anom:sess_test_1:e1:ANOM-D02-1:occ1:CRITICAL:INVESTIGATING");
  assert.equal(toasts[0].href, "/experience/incidents/ANOM-D02-1");
  assert.equal(toasts[1].reasonCode, "HUMAN_APPROVAL_REQUIRED");
  assert.equal(toasts[2].reasonCode, "LLM_BUDGET_EXHAUSTED");

  // Cross-epoch reset must NEVER fire misleading toasts
  const nextEpoch = makeOverview({
    world_epoch: 2,
    anomalies: actionableNext.anomalies,
  });
  assert.equal(detectOverviewToasts(prev, nextEpoch).length, 0);
});

test("Prompt 15.6.2: severity escalation, persistent dedup history, and truthful monitor+budget status", () => {
  const baseMed = makeOverview({
    anomalies: [
      {
        id: "ANOM-ESC-1",
        detector_code: "D08",
        severity: "MEDIUM",
        lifecycle_state: "OBSERVED",
        occurrence_count: 1,
      },
    ],
    source_available: true,
    monitor_healthy: true,
  });
  const escalatedHigh = makeOverview({
    updated_at: "2026-11-26T12:01:00Z",
    anomalies: [
      {
        id: "ANOM-ESC-1",
        detector_code: "D08",
        severity: "HIGH",
        lifecycle_state: "OBSERVED",
        occurrence_count: 1,
      },
    ],
    source_available: true,
    monitor_healthy: true,
  });
  const seen = new Set<string>();
  const t1 = detectOverviewToasts(baseMed, escalatedHigh, seen);
  assert.equal(t1.length, 1);
  assert.equal(t1[0].reasonCode, "SEVERITY_ESCALATED");
  seen.add(t1[0].dedupFingerprint!);

  // Same escalation already seen/dismissed must NOT reappear
  assert.equal(detectOverviewToasts(baseMed, escalatedHigh, seen).length, 0);

  // Truthful budget + monitor disconnected message (never claims monitoring is healthy!)
  const budgetDown = makeOverview({
    updated_at: "2026-11-26T12:02:00Z",
    llm_budget_exhausted: true,
    source_available: false,
    monitor_healthy: false,
  });
  const tBudget = detectOverviewToasts(
    makeOverview({ llm_budget_exhausted: false, source_available: false, monitor_healthy: false }),
    budgetDown,
  );
  assert.equal(tBudget.length, 1);
  assert.ok(tBudget[0].detail.includes("nguồn dữ liệu giám sát chưa khả dụng"));
});

test("Prompt 15.6.1: Vietnamese status contract never fabricates defaults for unknown or missing statuses", () => {
  assert.equal(labelOrderStatusVi(null), "Chưa có dữ liệu");
  assert.equal(labelOrderStatusVi("WEIRD_UNKNOWN_STATUS"), "Chưa xác định");
  assert.equal(labelPaymentStatusVi(null), "Chưa có dữ liệu");
  assert.equal(labelPaymentStatusVi("PAID"), "Đã thanh toán");
  assert.equal(labelPaymentStatusVi("DUPLICATE_PAYMENT_CONFLICT"), "Trùng thanh toán cần đối soát");
  assert.equal(labelPaymentStatusVi("UNKNOWN_NEW_CODE"), "Chưa xác định");
  assert.equal(labelRefundStatusVi(undefined), "Chưa có dữ liệu");
  assert.equal(formatVnd(null), "Chưa có dữ liệu");
});

test("Prompt 15: business event translation returns Vietnamese labels with safe fallback", () => {
  assert.equal(translateBusinessEventVi("ORDER_CREATED"), "Khách tạo đơn hàng mới");
  assert.equal(translateBusinessEventVi("CUSTOM_RAW_EVENT"), "CUSTOM_RAW_EVENT");
});
