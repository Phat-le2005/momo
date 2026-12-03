import assert from "node:assert/strict";
import test from "node:test";
import { describeAdaptiveReceipt, latestAdaptiveCaseReceipt } from "./adaptive-receipt.ts";

test("maps a scoped evidence gap without rendering arbitrary hypothesis text", () => {
  const result = describeAdaptiveReceipt({
    stop_reason: "WAITING_EVIDENCE", evidence_gap_reason: "INCONCLUSIVE_HYPOTHESES_MISSING_EVIDENCE",
    missing_facts: ["refund_status", "refund_status", "untrusted raw model content"], logical_reads: 3,
    physical_reads: 1, llm_calls: 0
  });
  assert.equal(result.stop, "Chờ bổ sung bằng chứng");
  assert.deepEqual(result.missingFacts, ["Trạng thái hoàn tiền từ nguồn"]);
  assert.deepEqual([result.logicalReads, result.physicalReads, result.modelCalls], [3, 1, 0]);
});

test("review and provider error do not become an evidence gap or success", () => {
  const review = describeAdaptiveReceipt({ stop_reason: "REVIEW_REQUIRED", reasoning_lifecycle: "PROVIDER_FAILED", missing_facts: ["refund_status"] });
  assert.equal(review.stop, "Cần người có quyền xem xét");
  assert.equal(review.reasoning, "Lượt gọi mô hình gặp lỗi");
  assert.equal(review.missingEvidence, false);
  assert.deepEqual(review.missingFacts, []);
  assert.equal(review.logicalReads, null);
  const dispatched = describeAdaptiveReceipt({ stop_reason: "DISPATCH_UNKNOWN", reasoning_lifecycle: "PROVIDER_FAILED" });
  assert.equal(dispatched.stop, "Chưa xác định kết quả gửi yêu cầu suy luận");
  assert.equal(dispatched.missingEvidence, false);
});

test("plan projects only descriptor stages and leaves postcondition pending", () => {
  const { plan } = describeAdaptiveReceipt({ recovery_plan: [
    { kind: "PRECONDITION_VERIFY", status: "COMPLETED" },
    { kind: "POSTCONDITION_VERIFY", status: "PENDING_EXECUTION" },
    { kind: "PROPOSE_PRIMARY_ACTION", status: "VERIFIED" },
  ] });
  assert.deepEqual(plan.map((step) => step.status), ["COMPLETED", "PENDING_EXECUTION"]);
  assert.deepEqual(describeAdaptiveReceipt({ recovery_plan: { steps: [] } }).plan, []);
  const ready = describeAdaptiveReceipt({ stop_reason: "COMMERCE_RECOVERY_READY" });
  assert.equal(ready.stop, "Đủ bằng chứng để đề xuất khắc phục");
});

test("ignores completion events from a different case or world", () => {
  const event = (id: string, caseId: string, epoch: number) => ({
    id, case_id: caseId, created_at: "2026-12-03T02:00:00Z", type: "ADAPTIVE_INVESTIGATION_FINISHED",
    payload_json: { world_epoch: epoch },
  });
  const history = [event("first", "CASE-1", 2), event("stale", "CASE-1", 1), event("foreign", "CASE-2", 2)];
  assert.equal(latestAdaptiveCaseReceipt(history, "CASE-1", 2)?.id, "first");
  assert.equal(latestAdaptiveCaseReceipt(history, "CASE-1", undefined), undefined);
});

test("extracts generalized_hypotheses and replanning_rounds from adaptive receipt", () => {
  const result = describeAdaptiveReceipt({
    stop_reason: "COMMERCE_RECOVERY_READY",
    replanning_rounds: 2,
    hypotheses_resolved: 2,
    logical_reads: 3,
    physical_reads: 2,
    llm_calls: 1,
    resources: {
      logical_admissions: 3,
      logical_charged: 3,
      logical_refunded: 0,
      count_tokens_attempts: 1,
      generate_attempts: 1,
      usage_tokens: 250,
    },
    generalized_hypotheses: [
      {
        code: "H1",
        description: "Đơn chưa đồng bộ PAID",
        status: "SUPPORTED",
        supporting_evidence_refs: ["EV-1"],
        contradicting_evidence_refs: [],
        missing_facts: [],
      },
      {
        code: "H2",
        description: "Hoàn tiền lặp",
        status: "CONTRADICTED",
        supporting_evidence_refs: [],
        contradicting_evidence_refs: ["EV-2"],
        missing_facts: [],
      },
    ],
  });
  assert.deepEqual(
    [result.logicalReads, result.physicalReads, result.modelCalls, result.replanningRounds],
    [3, 2, 1, 2],
  );
  assert.deepEqual(
    [result.admissions, result.charged, result.refunded, result.counted, result.generated, result.tokens],
    [3, 3, 0, 1, 1, 250],
  );
  const legacy = describeAdaptiveReceipt({ stop_reason: "WAITING_EVIDENCE" });
  assert.deepEqual([legacy.admissions, legacy.tokens, legacy.replanningRounds, legacy.hypotheses], [null, null, null, []]);
  assert.equal(result.hypothesesResolved, 2);
  assert.equal(result.hypotheses.length, 2);
  assert.equal(result.hypotheses[0]?.statusLabel, "Được chấp nhận");
  assert.deepEqual(result.hypotheses[0]?.supportingRefs, ["EV-1"]);
  assert.equal(result.hypotheses[1]?.statusLabel, "Bị bác bỏ");
  assert.deepEqual(result.hypotheses[1]?.contradictingRefs, ["EV-2"]);
});
