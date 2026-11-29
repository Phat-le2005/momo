import assert from "node:assert/strict";
import test from "node:test";
import {
  deduplicateTraceEvents,
  filterTraceEvents,
  formatRunDuration,
  resolveRunStatusBadge,
  resolveStepNodeColor,
} from "./agent-console-utils.ts";
import type { TraceEventEnvelope } from "./agent-console-api";

test("Prompt 27: resolveRunStatusBadge honors truthfulness - never green for unverified", () => {
  // Hard Invariant: VERIFIED is green
  const verifiedBadge = resolveRunStatusBadge("VERIFIED");
  assert.ok(verifiedBadge.badgeCls.includes("text-[#047857]"), "VERIFIED must be green text");
  assert.ok(verifiedBadge.badgeCls.includes("border-[#A7F3D0]"), "VERIFIED must have green border");

  // Hard Invariant: UNKNOWN is NEVER green
  const unknownBadge = resolveRunStatusBadge("UNKNOWN");
  assert.strictEqual(unknownBadge.badgeCls.includes("#047857"), false, "UNKNOWN must NEVER be green");
  assert.strictEqual(unknownBadge.label.includes("Chưa xác minh"), true);

  // Hard Invariant: STILL_INCONSISTENT is NEVER green
  const stillInconsistentBadge = resolveRunStatusBadge("STILL_INCONSISTENT");
  assert.strictEqual(
    stillInconsistentBadge.badgeCls.includes("#047857"),
    false,
    "STILL_INCONSISTENT must NEVER be green",
  );
  assert.ok(stillInconsistentBadge.badgeCls.includes("text-[#C2410C]"), "STILL_INCONSISTENT must be orange");

  // Other statuses
  const runningBadge = resolveRunStatusBadge("RUNNING");
  assert.ok(runningBadge.badgeCls.includes("text-[#1D4ED8]"));

  const waitingApprovalBadge = resolveRunStatusBadge("WAITING_APPROVAL");
  assert.ok(waitingApprovalBadge.badgeCls.includes("text-[#B45309]"));

  const blockedBadge = resolveRunStatusBadge("BLOCKED");
  assert.ok(blockedBadge.badgeCls.includes("text-[#B91C1C]"));

  const failedBadge = resolveRunStatusBadge("FAILED");
  assert.ok(failedBadge.badgeCls.includes("text-[#BE123C]"));
});

test("Prompt 27: resolveStepNodeColor highlights halt steps correctly", () => {
  const haltApproval = resolveStepNodeColor("WAITING_APPROVAL", true);
  assert.ok(haltApproval.borderCls.includes("border-[#F59E0B]"));
  assert.strictEqual(haltApproval.icon, "⏸");

  const haltBlocked = resolveStepNodeColor("BLOCKED", true);
  assert.ok(haltBlocked.borderCls.includes("border-[#EF4444]"));
  assert.strictEqual(haltBlocked.icon, "🛑");

  const haltInconsistent = resolveStepNodeColor("STILL_INCONSISTENT", true);
  assert.ok(haltInconsistent.borderCls.includes("border-[#F97316]"));
  assert.strictEqual(haltInconsistent.icon, "⚠️");

  const normalPassed = resolveStepNodeColor("PASSED", false);
  assert.ok(normalPassed.borderCls.includes("border-[#10B981]"));
  assert.strictEqual(normalPassed.icon, "✓");

  const notReached = resolveStepNodeColor("NOT_REACHED", false);
  assert.ok(notReached.borderCls.includes("border-dashed"));
  assert.strictEqual(notReached.icon, "○");
});

test("Prompt 27: deduplicateTraceEvents correctly merges without duplicates", () => {
  const ev1: TraceEventEnvelope = {
    event_id: "ACT-01",
    schema_version: "1.0",
    session_id: "sess_01",
    world_epoch: 1,
    merchant_scope: "MERCHANT_FINSHOP_01",
    trace_id: "RUN-01",
    run_id: "RUN-01",
    job_id: "JOB-01",
    case_id: "CASE-01",
    incident_id: null,
    span_id: "SPAN-1",
    parent_span_id: null,
    seq: 1,
    timestamp: "2026-11-28T10:00:00Z",
    occurred_at: null,
    recorded_at: "2026-11-28T10:00:00Z",
    started_at: null,
    completed_at: null,
    duration_ms: 15,
    actor_role: "SUPERVISOR",
    component: "supervisor",
    kind: "JOB_CLAIMED",
    status: "PASSED",
    title_vi: "Worker nhận tác vụ",
    decision_summary: "Bắt đầu điều tra",
    input_summary: null,
    output_summary: null,
    tool_name: null,
    sanitized_arguments: null,
    sanitized_result: null,
    evidence_refs: [],
    proposal_id: null,
    approval_id: null,
    command_id: null,
    verification_id: null,
    attempt: 1,
    error_code: null,
    error_summary: null,
    model_mode: "DEMO_RULES",
    provider: null,
    model_name: null,
    token_usage: null,
    recovery_origin: null,
    payload_redacted: true,
    trace_completeness: "COMPLETE",
    metadata: {},
  };

  const ev2: TraceEventEnvelope = {
    ...ev1,
    event_id: "ACT-02",
    seq: 2,
    timestamp: "2026-11-28T10:00:01Z",
    actor_role: "TOOL_EXECUTOR",
    kind: "TOOL_INVOKED",
    title_vi: "AI gọi công cụ đọc get_order",
    tool_name: "get_order",
  };

  const ev3: TraceEventEnvelope = {
    ...ev1,
    event_id: "ACT-03",
    seq: 3,
    timestamp: "2026-11-28T10:00:02Z",
    actor_role: "VERIFIER",
    kind: "VERIFICATION_COMPLETED",
    title_vi: "Đã kiểm chứng hậu điều kiện",
  };

  // Initial list: [ev1, ev2]
  const existing = [ev1, ev2];
  // Incoming cursor polling result: [ev2, ev3] (contains duplicate ev2)
  const incoming = [ev2, ev3];

  const merged = deduplicateTraceEvents(existing, incoming);
  assert.strictEqual(merged.length, 3, "Merged list should contain exactly 3 unique events");
  assert.deepStrictEqual(
    merged.map((e) => e.seq),
    [1, 2, 3],
    "Events must maintain ascending sequential order",
  );
});

test("Prompt 27: filterTraceEvents supports filtering by actor and Vietnamese text", () => {
  const ev1: TraceEventEnvelope = {
    event_id: "ACT-01",
    schema_version: "1.0",
    session_id: "sess_01",
    world_epoch: 1,
    merchant_scope: "MERCHANT_FINSHOP_01",
    trace_id: "RUN-01",
    run_id: "RUN-01",
    job_id: "JOB-01",
    case_id: "CASE-01",
    incident_id: null,
    span_id: "SPAN-1",
    parent_span_id: null,
    seq: 1,
    timestamp: "2026-11-28T10:00:00Z",
    occurred_at: null,
    recorded_at: "2026-11-28T10:00:00Z",
    started_at: null,
    completed_at: null,
    duration_ms: null,
    actor_role: "SUPERVISOR",
    component: "supervisor",
    kind: "JOB_CLAIMED",
    status: "INFO",
    title_vi: "Tiếp nhận hồ sơ",
    decision_summary: "Khởi tạo tác vụ",
    input_summary: null,
    output_summary: null,
    tool_name: null,
    sanitized_arguments: null,
    sanitized_result: null,
    evidence_refs: [],
    proposal_id: null,
    approval_id: null,
    command_id: null,
    verification_id: null,
    attempt: null,
    error_code: null,
    error_summary: null,
    model_mode: null,
    provider: null,
    model_name: null,
    token_usage: null,
    recovery_origin: null,
    payload_redacted: true,
    trace_completeness: "COMPLETE",
    metadata: {},
  };

  const ev2: TraceEventEnvelope = {
    ...ev1,
    event_id: "ACT-02",
    seq: 2,
    actor_role: "TOOL_EXECUTOR",
    title_vi: "Kiểm tra giao dịch thanh toán",
    tool_name: "get_payment_record",
  };

  const events = [ev1, ev2];

  // Actor filter
  const toolEvents = filterTraceEvents(events, "", "TOOL_EXECUTOR");
  assert.strictEqual(toolEvents.length, 1);
  assert.strictEqual(toolEvents[0].actor_role, "TOOL_EXECUTOR");

  // Vietnamese text search
  const textEvents = filterTraceEvents(events, "thanh toán", "ALL");
  assert.strictEqual(textEvents.length, 1);
  assert.strictEqual(textEvents[0].event_id, "ACT-02");
});

test("Prompt 27: formatRunDuration accurately formats milliseconds", () => {
  assert.strictEqual(formatRunDuration(null), "Đang chạy / Chưa đo");
  assert.strictEqual(formatRunDuration(undefined), "Đang chạy / Chưa đo");
  assert.strictEqual(formatRunDuration(450), "450ms");
  assert.strictEqual(formatRunDuration(2340), "2.3s");
});
