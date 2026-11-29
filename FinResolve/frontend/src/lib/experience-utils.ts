/** Pure, dependency-free helpers for Unified Demo Experience polling, formatting, and notifications. */

export type GuardianVisualStateValue =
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

export type OverviewToastAnomaly = {
  id: string;
  detector_code?: string;
  severity?: string;
  lifecycle_state?: string;
  occurrence_count?: number;
  title_vi?: string;
  affected_order_id?: string | null;
};

export type OverviewToastInput = {
  session_id: string;
  world_epoch: number;
  updated_at: string;
  kpis: {
    total_anomalies_detected: number;
    verified_recoveries: number;
  };
  anomalies?: OverviewToastAnomaly[];
  pending_approvals?: Array<{ id: string; action_type?: string }>;
  llm_budget_exhausted?: boolean;
  source_available?: boolean;
  monitor_healthy?: boolean | null;
};

export type ExperienceToast = {
  id: string;
  dedupFingerprint?: string;
  reasonCode?: string;
  severity?: "INFO" | "MEDIUM" | "HIGH" | "CRITICAL";
  actionability?: "ACTION_REQUIRED" | "AWARENESS";
  href?: string;
  tone: "info" | "success" | "warning";
  title: string;
  detail: string;
  timestamp?: string;
};

export type VnpayCapability = {
  vnpay_configured?: boolean | null;
  vnpay_querydr_available?: boolean | null;
  vnpay_evidence_sources?: Array<"VNPAY_IPN" | "VNPAY_QUERYDR"> | null;
};

export function describeVnpayCapability(
  capability: VnpayCapability | undefined,
  preview: boolean,
) {
  if (preview) {
    return {
      configuration: "Chế độ chỉ xem",
      evidence: "Chưa đọc bằng chứng trong chế độ này",
      querydr: "Chưa đọc cấu hình trong chế độ này",
    };
  }
  const configured = capability?.vnpay_configured;
  const sources = capability?.vnpay_evidence_sources;
  const querydrAvailable = capability?.vnpay_querydr_available;
  const unavailable = "Không khả dụng trong cấu hình hiện tại";
  let configuration = "Chưa rõ cấu hình";
  if (configured === true) configuration = "Đã cấu hình Sandbox";
  if (configured === false) configuration = unavailable;

  let evidence = "Chưa đọc được bằng chứng";
  if (sources) {
    const labels = sources.map((source) => source === "VNPAY_IPN" ? "IPN" : "QueryDR");
    evidence = labels.length
      ? `Đã xác minh chữ ký qua ${labels.join(", ")}`
      : "Chưa có bằng chứng đã xác minh trong phạm vi này";
  }

  let querydr = "Chưa rõ cấu hình";
  if (querydrAvailable === false) querydr = unavailable;
  if (querydrAvailable === true) {
    querydr = sources?.includes("VNPAY_QUERYDR")
      ? "Đã ghi nhận phản hồi có chữ ký hợp lệ"
      : "Đã bật trong cấu hình, chưa xác minh live";
  }
  return { configuration, evidence, querydr };
}

/** Adaptive poll interval:
 * - Active investigation / recovery: 4s
 * - Calm monitoring: 10s
 * - Consecutive network errors: exponential backoff capped at 30s
 */
export function computeAdaptivePollIntervalMs(
  visualState: GuardianVisualStateValue | null,
  queuedJobs: number,
  consecutiveErrors: number,
): number {
  if (consecutiveErrors > 0) {
    return Math.min(30_000, 4_000 * 2 ** Math.min(consecutiveErrors, 4));
  }
  if (
    queuedJobs > 0 ||
    visualState === "INVESTIGATING" ||
    visualState === "RECOVERING"
  ) {
    return 4_000;
  }
  return 10_000;
}

/** Monotonic request sequence guard to prevent out-of-order stale responses from overwriting UI state. */
export function isStaleResponse(requestSeq: number, latestAppliedSeq: number): boolean {
  return requestSeq < latestAppliedSeq;
}

export function formatMetricOrEmpty(
  value: number | null | undefined,
  suffix = "",
  decimals = 0,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "Chưa có dữ liệu";
  }
  const formatted =
    decimals > 0 ? value.toFixed(decimals) : Math.round(value).toLocaleString("vi-VN");
  return suffix ? `${formatted}${suffix}` : formatted;
}

export function formatPercentOrEmpty(rate: number | null | undefined): string {
  if (rate === null || rate === undefined || Number.isNaN(rate)) {
    return "Chưa có dữ liệu";
  }
  return `${(rate * 100).toFixed(1)}%`;
}

const BUSINESS_EVENT_LABELS_VI: Record<string, string> = {
  ORDER_CREATED: "Khách tạo đơn hàng mới",
  ORDER_UPDATED: "Đã cập nhật đơn hàng",
  ORDER_CONFIRMED: "Đơn hàng đã được xác nhận",
  ORDER_CANCELLED: "Đơn hàng đã bị hủy",
  PAYMENT_INITIATED: "Bắt đầu thanh toán",
  PAYMENT_CAPTURED: "Thanh toán đã được ghi nhận",
  PAYMENT_PAID: "Thanh toán thành công",
  PAYMENT_SUCCEEDED: "Thanh toán thành công",
  PAYMENT_FAILED: "Thanh toán thất bại",
  PAYMENT_SYNCED_TO_ORDER: "Đã đồng bộ thanh toán vào đơn hàng",
  PAYMENT_SYNC_DELAYED: "Độ trễ đồng bộ thanh toán",
  PAYMENT_RECEIPT_CLAIM_SUBMITTED: "Khách gửi ảnh biên lai thanh toán",
  REFUND_REQUESTED: "Khách gửi yêu cầu hoàn tiền",
  REFUND_SUCCEEDED: "Đã hoàn tiền thành công",
  REFUND_COMPLETED: "Đã hoàn tiền thành công",
  REFUND_FAILED: "Hoàn tiền chưa thành công",
  DISPUTE_SUBMITTED: "Khách gửi khiếu nại giao dịch",
  INVENTORY_RESERVED: "Đã giữ hàng cho đơn",
  INVENTORY_RELEASED: "Đã trả lại tồn kho",
  INVENTORY_UPDATED: "Cập nhật tồn kho sản phẩm",
  INVENTORY_INCONSISTENCY_DETECTED: "Phát hiện sai lệch tồn kho",
};

const ORDER_STATUS_VI: Record<string, string> = {
  PENDING_PAYMENT: "Chờ thanh toán",
  CONFIRMED: "Đã xác nhận đơn",
  PROCESSING: "Đang chuẩn bị hàng",
  SHIPPED: "Đang giao hàng",
  DELIVERED: "Đã giao hàng",
  CANCELLED: "Đã hủy",
};

const PAYMENT_STATUS_VI: Record<string, string> = {
  PENDING: "Đang chờ thanh toán",
  INITIATED: "Đã khởi tạo",
  SUCCEEDED: "Thanh toán thành công",
  PAID: "Đã thanh toán",
  UNDERPAID: "Thanh toán thiếu",
  OVERPAID: "Thanh toán vượt mức",
  UNPAID: "Chưa thanh toán",
  FAILED: "Thanh toán thất bại",
  CANCELLED: "Đã hủy thanh toán",
  EXPIRED: "Hết hạn thanh toán",
  UNKNOWN: "Chưa rõ kết quả",
  UNKNOWN_OUTCOME: "Chưa rõ kết quả",
  PARTIALLY_REFUNDED: "Hoàn tiền một phần",
  REFUNDED: "Đã hoàn tiền",
  DUPLICATE_PAYMENT_CONFLICT: "Trùng thanh toán cần đối soát",
  PAYMENT_CONFLICT: "Mâu thuẫn thanh toán",
  CONFLICT: "Mâu thuẫn thanh toán",
};

const REFUND_STATUS_VI: Record<string, string> = {
  PENDING: "Đang xử lý hoàn tiền",
  SUCCEEDED: "Đã hoàn tiền",
  FAILED: "Hoàn tiền thất bại",
  REJECTED: "Bị từ chối",
  UNKNOWN: "Chưa rõ kết quả",
};

export function translateBusinessEventVi(eventType: string): string {
  const norm = (eventType || "").trim().toUpperCase();
  return BUSINESS_EVENT_LABELS_VI[norm] ?? eventType;
}

export function labelOrderStatusVi(status: string | null | undefined): string {
  if (!status || !status.trim()) return "Chưa có dữ liệu";
  const norm = status.trim().toUpperCase();
  return ORDER_STATUS_VI[norm] ?? "Chưa xác định";
}

export function labelPaymentStatusVi(status: string | null | undefined): string {
  if (!status || !status.trim()) return "Chưa có dữ liệu";
  const norm = status.trim().toUpperCase();
  return PAYMENT_STATUS_VI[norm] ?? "Chưa xác định";
}

export function labelRefundStatusVi(status: string | null | undefined): string {
  if (!status || !status.trim()) return "Chưa có dữ liệu";
  const norm = status.trim().toUpperCase();
  return REFUND_STATUS_VI[norm] ?? "Chưa xác định";
}

export function formatVnd(amount: number | null | undefined): string {
  if (amount === null || amount === undefined || !Number.isFinite(amount)) {
    return "Chưa có dữ liệu";
  }
  return `${Math.round(amount).toLocaleString("vi-VN")} ₫`;
}

const SEVERITY_RANK: Record<string, number> = {
  LOW: 1,
  MEDIUM: 2,
  HIGH: 3,
  CRITICAL: 4,
};

/**
 * Exception-Driven Notification Policy (Prompt 15.6.2 Sections 10 & 11):
 * - Quiet during normal orders, payments, and silent minor auto-recoveries.
 * - Notifies on actionable new anomalies (HIGH/CRITICAL/ESCALATED), severity escalation
 *   (e.g. MEDIUM -> HIGH -> CRITICAL even when lifecycle is unchanged), serious recurrence,
 *   pending human approvals, truthful budget+monitor status, or source disconnection.
 * - Respects caller's persistent `seenFingerprints` set so dismissed toasts never reappear.
 */
export function detectOverviewToasts(
  prev: OverviewToastInput | null,
  next: OverviewToastInput,
  seenFingerprints?: ReadonlySet<string>,
): ExperienceToast[] {
  if (!prev || prev.session_id !== next.session_id || prev.world_epoch !== next.world_epoch) {
    return [];
  }
  const toasts: ExperienceToast[] = [];
  const scopePrefix = `${next.session_id}:e${next.world_epoch}`;
  const isSeen = (fp: string) => Boolean(seenFingerprints?.has(fp));

  // 1. New actionable anomalies, severity escalation, or serious recurrence
  if (Array.isArray(next.anomalies)) {
    const prevMap = new Map((prev.anomalies ?? []).map((a) => [a.id, a]));
    for (const anom of next.anomalies) {
      const lc = (anom.lifecycle_state ?? "").toUpperCase();
      if (lc === "RECOVERED" || lc === "CLOSED") continue;
      const sev = (anom.severity ?? "MEDIUM").toUpperCase();
      const occ = anom.occurrence_count ?? 1;
      const prevAnom = prevMap.get(anom.id);
      const prevSev = (prevAnom?.severity ?? "LOW").toUpperCase();
      const prevOcc = prevAnom?.occurrence_count ?? 1;

      const isNew = !prevAnom;
      const severityEscalated =
        Boolean(prevAnom) && (SEVERITY_RANK[sev] ?? 0) > (SEVERITY_RANK[prevSev] ?? 0);
      const becameEscalated =
        Boolean(prevAnom) && prevAnom?.lifecycle_state !== "ESCALATED" && lc === "ESCALATED";
      const recurred = Boolean(prevAnom) && occ > prevOcc;
      const isActionable = sev === "CRITICAL" || sev === "HIGH" || lc === "ESCALATED";

      if ((isNew || severityEscalated || becameEscalated || recurred) && isActionable) {
        const reason = severityEscalated
          ? "SEVERITY_ESCALATED"
          : becameEscalated
            ? "INCIDENT_ESCALATED"
            : recurred
              ? "INCIDENT_RECURRED"
              : (anom.detector_code ?? "NEW_INCIDENT");
        const fp = `anom:${scopePrefix}:${anom.id}:occ${occ}:${sev}:${lc}`;
        if (!isSeen(fp)) {
          toasts.push({
            id: fp,
            dedupFingerprint: fp,
            reasonCode: reason,
            severity: sev === "CRITICAL" ? "CRITICAL" : "HIGH",
            actionability: "ACTION_REQUIRED",
            href: `/experience/incidents/${encodeURIComponent(anom.id)}`,
            tone: "warning",
            title: severityEscalated
              ? `Mức độ sự cố tăng lên ${sev === "CRITICAL" ? "Khẩn cấp" : "Cao"}`
              : anom.title_vi || `Sự cố mới cần chú ý (${anom.detector_code ?? anom.id})`,
            detail: anom.affected_order_id
              ? `Ảnh hưởng đơn ${anom.affected_order_id}. Mở hồ sơ sự cố để kiểm tra chi tiết.`
              : "Mở hồ sơ sự cố để xem bằng chứng và hành động cần thực hiện.",
            timestamp: next.updated_at,
          });
        }
      }
    }
  }

  // 2. New pending human approval
  if (Array.isArray(next.pending_approvals)) {
    const prevIds = new Set((prev.pending_approvals ?? []).map((p) => p.id));
    for (const prop of next.pending_approvals) {
      const fp = `appr:${scopePrefix}:${prop.id}`;
      if (!prevIds.has(prop.id) && !isSeen(fp)) {
        toasts.push({
          id: fp,
          dedupFingerprint: fp,
          reasonCode: "HUMAN_APPROVAL_REQUIRED",
          severity: "HIGH",
          actionability: "ACTION_REQUIRED",
          href: "/experience/approvals",
          tone: "warning",
          title: "Cần xác nhận phê duyệt hành động khắc phục",
          detail: `Đề xuất ${prop.id} đang chờ quyết định từ người vận hành.`,
          timestamp: next.updated_at,
        });
      }
    }
  }

  // 3. Truthful single aggregate notice when LLM budget becomes exhausted (Section 11)
  if (next.llm_budget_exhausted && !prev.llm_budget_exhausted) {
    const fp = `budget:${scopePrefix}:${String(next.monitor_healthy ?? "unknown")}:${String(next.source_available ?? "unknown")}`;
    if (!isSeen(fp)) {
      let detail =
        "Phân tích chuyên sâu đang tạm dừng. Chưa thể xác nhận tình trạng giám sát hiện tại.";
      if (next.source_available === false) {
        detail =
          "Phân tích chuyên sâu đang tạm dừng và nguồn dữ liệu giám sát chưa khả dụng.";
      } else if (next.monitor_healthy === true) {
        detail =
          "Phân tích chuyên sâu đang tạm dừng. Hệ thống vẫn tiếp tục giám sát và kiểm tra tự động.";
      }
      toasts.push({
        id: fp,
        dedupFingerprint: fp,
        reasonCode: "LLM_BUDGET_EXHAUSTED",
        severity: next.source_available === false ? "CRITICAL" : "MEDIUM",
        actionability: next.source_available === false ? "ACTION_REQUIRED" : "AWARENESS",
        href: "/experience/guardian",
        tone: "warning",
        title: "Phân tích AI chuyên sâu tạm dừng do hết ngân sách phiên",
        detail,
        timestamp: next.updated_at,
      });
    }
  }

  // 4. Monitoring source disconnected
  if (next.source_available === false && prev.source_available !== false) {
    const fp = `source_down:${scopePrefix}`;
    if (!isSeen(fp)) {
      toasts.push({
        id: fp,
        dedupFingerprint: fp,
        reasonCode: "MONITORING_SOURCE_UNAVAILABLE",
        severity: "CRITICAL",
        actionability: "ACTION_REQUIRED",
        href: "/experience/monitoring",
        tone: "warning",
        title: "Mất kết nối nguồn dữ liệu cửa hàng",
        detail: "Dữ liệu hiển thị có thể đã cũ cho đến khi kết nối được khôi phục.",
        timestamp: next.updated_at,
      });
    }
  }

  return toasts;
}
