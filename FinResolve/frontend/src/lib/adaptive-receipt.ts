import type { CaseEvent, JsonObject } from "./api";

const stopLabels: Readonly<Record<string, string>> = {
  WAITING_EVIDENCE: "Chờ bổ sung bằng chứng",
  REVIEW_REQUIRED: "Cần người có quyền xem xét",
  WAITING_APPROVAL: "Chờ phê duyệt",
  UNKNOWN: "Chưa xác định kết quả",
  UNKNOWN_OUTCOME: "Chưa xác định kết quả",
  DISPATCH_UNKNOWN: "Chưa xác định kết quả gửi yêu cầu suy luận",
  VERIFIED: "Lượt điều tra báo đã kiểm chứng",
  VERIFIED_RECOVERY: "Điều phối ghi nhận phục hồi đã kiểm chứng",
  COMMERCE_RECOVERY_READY: "Đủ bằng chứng để đề xuất khắc phục",
  NO_ACTION: "Không cần hành động",
  NOT_ADMITTED: "Suy luận không được cấp phép",
  PROVIDER_FAILED: "Không đọc được phản hồi từ dịch vụ mô hình",
  INTERRUPTED: "Điều tra gián đoạn",
  BUDGET_EXHAUSTED: "Đã đạt giới hạn sử dụng",
  NO_PROGRESS: "Chưa đủ căn cứ để tiếp tục",
};

const reasoningLabels: Readonly<Record<string, string>> = {
  NOT_ADMITTED: "Không gọi mô hình theo điều kiện tiếp nhận",
  ADMITTED: "Đã cấp phép suy luận",
  PROVIDER_FAILED: "Lượt gọi mô hình gặp lỗi",
  DISPATCHED: "Đã gửi yêu cầu suy luận",
  RESPONSE_CONSUMED: "Kết quả suy luận đã được đưa vào điều tra",
  REASONING_EFFECT_VERIFIED: "Đã kiểm tra đóng góp của suy luận vào bằng chứng",
};

const facts: Readonly<Record<string, string>> = {
  refund_status: "Trạng thái hoàn tiền từ nguồn",
  delivery_callback_logs: "Nhật ký giao sự kiện",
  payment_record: "Bản ghi thanh toán từ nguồn",
  transaction_reference: "Mã tham chiếu giao dịch",
  provider_transaction_reference: "Mã giao dịch của cổng thanh toán",
  order_status: "Trạng thái đơn hàng từ nguồn",
};

const steps: Readonly<Record<string, { label: string; status: string; description: string }>> = {
  PRECONDITION_VERIFY: { label: "Đối chiếu điều kiện trước xử lý", status: "COMPLETED", description: "Đã đối chiếu" },
  PROPOSE_PRIMARY_ACTION: { label: "Đề xuất hành động", status: "WAITING_APPROVAL", description: "Cần phê duyệt trước khi thực thi" },
  POSTCONDITION_VERIFY: { label: "Kiểm chứng hậu điều kiện", status: "PENDING_EXECUTION", description: "Chờ thực thi" },
  FOLLOWUP_DELIVERY_RECONCILIATION: { label: "Đối soát giao sự kiện", status: "ADVISORY", description: "Hướng theo dõi" },
};

function known(dict: Readonly<Record<string, string>>, key: unknown) {
  return typeof key === "string" && Object.hasOwn(dict, key) ? dict[key] : undefined;
}

function isRecord(value: unknown): value is JsonObject {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function count(value: unknown) {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : null;
}

export type AdaptiveHypothesisSummary = {
  code: string;
  description: string;
  status: string;
  statusLabel: string;
  supportingRefs: string[];
  contradictingRefs: string[];
  missingFacts: string[];
};

const hypothesisStatusLabels: Readonly<Record<string, string>> = {
  SUPPORTED: "Được chấp nhận",
  CONTRADICTED: "Bị bác bỏ",
  INCONCLUSIVE: "Chưa đủ kết luận",
  TESTING: "Đang kiểm chứng",
  PROPOSED: "Đã đề xuất",
};

function stringList(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string" && item.trim().length > 0)
    : [];
}

export function describeAdaptiveReceipt(payload: JsonObject) {
  const missingEvidence = payload.stop_reason === "WAITING_EVIDENCE"
    && payload.evidence_gap_reason === "INCONCLUSIVE_HYPOTHESES_MISSING_EVIDENCE";
  const missingFacts = missingEvidence && Array.isArray(payload.missing_facts)
    ? [...new Set(payload.missing_facts.flatMap((key) => known(facts, key) ?? []))]
    : [];
  const plan = Array.isArray(payload.recovery_plan)
    ? payload.recovery_plan.flatMap((entry) => {
      if (!isRecord(entry) || typeof entry.kind !== "string" || !Object.hasOwn(steps, entry.kind)) return [];
      const step = steps[entry.kind];
      return entry.status === step.status ? [{ key: entry.kind, ...step }] : [];
    })
    : [];
  const resources = isRecord(payload.resources) ? payload.resources : {};
  const hypotheses: AdaptiveHypothesisSummary[] = Array.isArray(payload.generalized_hypotheses)
    ? payload.generalized_hypotheses.flatMap((entry, idx) => {
      if (!isRecord(entry)) return [];
      const rawStatus = typeof entry.status === "string" ? entry.status.toUpperCase() : "PROPOSED";
      const code = typeof entry.code === "string" && entry.code.trim() ? entry.code : `HYP-${idx + 1}`;
      const description = typeof entry.description === "string" && entry.description.trim() ? entry.description : code;
      return [{
        code,
        description,
        status: rawStatus,
        statusLabel: known(hypothesisStatusLabels, rawStatus) ?? rawStatus,
        supportingRefs: stringList(entry.supporting_evidence_refs),
        contradictingRefs: stringList(entry.contradicting_evidence_refs),
        missingFacts: stringList(entry.missing_facts).map((key) => known(facts, key) ?? key),
      }];
    })
    : [];
  return {
    admissions: count(resources.logical_admissions),
    charged: count(resources.logical_charged),
    refunded: count(resources.logical_refunded),
    counted: count(resources.count_tokens_attempts),
    generated: count(resources.generate_attempts),
    tokens: count(resources.usage_tokens),
    stop: known(stopLabels, payload.stop_reason) ?? "Chưa xác định lý do dừng",
    reasoning: known(reasoningLabels, payload.reasoning_lifecycle),
    missingEvidence,
    missingFacts,
    logicalReads: count(payload.logical_reads),
    physicalReads: count(payload.physical_reads),
    modelCalls: count(payload.llm_calls),
    replanningRounds: count(payload.replanning_rounds),
    hypothesesResolved: count(payload.hypotheses_resolved),
    hypotheses,
    plan,
  };
}

export function latestAdaptiveCaseReceipt(events: CaseEvent[], caseId: string, worldEpoch: number | undefined) {
  if (worldEpoch === undefined) return undefined;
  return events.findLast((event) =>
    event.case_id === caseId && event.type === "ADAPTIVE_INVESTIGATION_FINISHED"
    && event.payload_json.world_epoch === worldEpoch);
}
