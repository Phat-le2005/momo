/**
 * Centralized Vietnamese Business Language Layer for FinResolve AI (Prompt 15.3 Section 14).
 *
 * Pure, deterministic mapping from technical backend codes to clear, non-technical Vietnamese
 * business language for store owners, operators, and judges. Raw technical codes remain
 * accessible inside collapsible "Chi tiết kỹ thuật" drawers.
 */

const BUSINESS_EVENT_LABELS: Record<string, string> = {
  ORDER_CREATED: "Khách hàng tạo đơn hàng mới",
  ORDER_UPDATED: "Đơn hàng đã được cập nhật",
  ORDER_CONFIRMED: "Đơn hàng đã được xác nhận",
  ORDER_CANCELLED: "Đơn hàng đã bị hủy",
  PAYMENT_INITIATED: "Khách hàng bắt đầu thanh toán",
  PAYMENT_SUCCEEDED: "Khách hàng đã thanh toán thành công",
  PAYMENT_FAILED: "Thanh toán chưa thành công",
  INVENTORY_RESERVED: "Sản phẩm đã được giữ cho đơn hàng",
  INVENTORY_RELEASED: "Đã trả lại tồn kho cho sản phẩm",
  REFUND_REQUESTED: "Khách hàng gửi yêu cầu hoàn tiền",
  REFUND_COMPLETED: "Đã hoàn tiền thành công",
  COMPLAINT_SUBMITTED: "Khách hàng gửi khiếu nại đơn hàng",
  RECEIPT_UPLOADED: "Khách hàng tải lên ảnh biên lai thanh toán",
};

const ANOMALY_TYPE_LABELS: Record<string, string> = {
  PAYMENT_SYNC_MISMATCH: "Thanh toán và đơn hàng chưa khớp",
  PAYMENT_ORDER_DESYNC: "Thanh toán và đơn hàng chưa khớp",
  LATE_PAYMENT_ON_CANCELLED_ORDER: "Thanh toán đến sau khi đơn đã hủy",
  ORDER_STALLED: "Đơn hàng chậm tiến độ xử lý",
  REFUND_ANOMALY: "Bất thường trong yêu cầu hoàn tiền",
  INVENTORY_INCONSISTENCY: "Sai lệch số lượng tồn kho",
  MISSING_EVENT_DELIVERY: "Thông tin chưa được đồng bộ",
  FINANCIAL_EVIDENCE_CONFLICT: "Mâu thuẫn giữa biên lai và giao dịch thanh toán",
  OPERATIONAL_DEGRADATION: "Hoạt động hệ thống có dấu hiệu suy giảm",
};

const LIFECYCLE_LABELS: Record<string, string> = {
  OBSERVED: "Mới phát hiện",
  INVESTIGATING: "AI đang kiểm tra",
  RECOVERY_PENDING: "Đang chờ xử lý",
  RECOVERED: "Đã phục hồi",
  ESCALATED: "Cần nhân viên hỗ trợ",
  WAITING_APPROVAL: "Cần bạn xác nhận",
  CLOSED: "Đã đóng",
};

const SEVERITY_LABELS: Record<string, string> = {
  CRITICAL: "Nghiêm trọng",
  HIGH: "Ưu tiên cao",
  MEDIUM: "Trung bình",
  LOW: "Thấp",
};

const VERIFICATION_LABELS: Record<string, string> = {
  VERIFIED_RECOVERY: "Đã kiểm chứng phục hồi",
  STILL_INCONSISTENT: "Vẫn còn sai lệch sau kiểm tra",
  UNKNOWN_OUTCOME: "Chưa xác định kết quả",
  ESCALATED: "Đã chuyển nhân viên hỗ trợ",
  NOT_VERIFIED: "Chưa có xác minh cuối cùng",
};

const COMMAND_LABELS: Record<string, string> = {
  SYNC_ORDER_PAYMENT_STATUS: "Đồng bộ lại trạng thái đơn hàng đã thanh toán",
  REQUEST_ORDER_SYNC: "Đề xuất đồng bộ lại đơn hàng đã thanh toán",
  REPLAY_OUTBOX_EVENT: "Gửi lại thông tin đang chờ đồng bộ",
  HOLD_ORDER: "Tạm giữ đơn hàng để kiểm tra an toàn",
  REFUND_EXECUTE: "Thực hiện hoàn tiền có kiểm soát",
};

export function labelBusinessEvent(code: string | null | undefined): string {
  if (!code) return "Hoạt động kinh doanh mới";
  const norm = code.trim().toUpperCase();
  return BUSINESS_EVENT_LABELS[norm] ?? "Hoạt động nghiệp vụ mới từ cửa hàng";
}

export function labelAnomalyType(code: string | null | undefined): string {
  if (!code) return "Bất thường vận hành cần chú ý";
  const norm = code.trim().toUpperCase();
  return ANOMALY_TYPE_LABELS[norm] ?? "Bất thường nghiệp vụ đang được theo dõi";
}

export function labelLifecycleState(state: string | null | undefined): string {
  if (!state) return "Đang theo dõi";
  const norm = state.trim().toUpperCase();
  return LIFECYCLE_LABELS[norm] ?? "Đang cập nhật";
}

export function labelSeverity(severity: string | null | undefined): string {
  if (!severity) return "Trung bình";
  const norm = severity.trim().toUpperCase();
  return SEVERITY_LABELS[norm] ?? "Cần chú ý";
}

export function labelVerificationVerdict(verdict: string | null | undefined): string {
  if (!verdict) return "Chưa có xác minh cuối cùng";
  const norm = verdict.trim().toUpperCase();
  return VERIFICATION_LABELS[norm] ?? "Đang chờ kết quả kiểm chứng";
}

export function labelRecoveryCommand(command: string | null | undefined): string {
  if (!command) return "Hành động hỗ trợ xử lý";
  const norm = command.trim().toUpperCase();
  return COMMAND_LABELS[norm] ?? "Hành động khắc phục có kiểm soát";
}

export function recommendUserAction(
  lifecycleState: string | null | undefined,
  verificationVerdict: string | null | undefined,
  hasPendingApproval: boolean,
): { title: string; tone: "urgent" | "info" | "success" } {
  const ls = (lifecycleState || "").toUpperCase();
  const vv = (verificationVerdict || "").toUpperCase();

  if (hasPendingApproval || ls === "WAITING_APPROVAL") {
    return { title: "Cần bạn xác nhận hành động", tone: "urgent" };
  }
  if (vv === "UNKNOWN_OUTCOME") {
    return { title: "Cần kiểm tra thủ công (kết quả chưa xác định)", tone: "urgent" };
  }
  if (ls === "ESCALATED") {
    return { title: "Cần nhân viên hỗ trợ xem xét", tone: "urgent" };
  }
  if (ls === "RECOVERED" && vv === "VERIFIED_RECOVERY") {
    return { title: "Chưa cần thao tác — đã kiểm chứng phục hồi", tone: "success" };
  }
  if (ls === "INVESTIGATING" || ls === "RECOVERY_PENDING") {
    return { title: "AI đang kiểm tra — chưa cần thao tác", tone: "info" };
  }
  return { title: "Đang theo dõi — hãy xem chi tiết bằng chứng", tone: "info" };
}

export function labelTelemetryWindow(windowId: string | null | undefined): string {
  if (!windowId) return "Chưa có khung đo";
  const norm = windowId.trim().toUpperCase();
  if (norm.startsWith("FIXED")) {
    const secs = Number(norm.replace("FIXED", ""));
    if (Number.isFinite(secs) && secs > 0) {
      return `Cửa sổ đo ${secs} giây`;
    }
  }
  return `Khung quan sát (${windowId})`;
}

/**
 * Translate raw backend technical anomaly rationale into clear Vietnamese business language
 * without fabricating unverified causes. Raw technical rationale stays available in the
 * collapsible "Chi tiết kỹ thuật" section.
 */
export function humanizeAnomalyRationale(
  rationale: string | null | undefined,
  anomalyType?: string | null,
): string {
  const raw = (rationale || "").trim();
  const typeNorm = (anomalyType || "").trim().toUpperCase();

  if (!raw) {
    return `${labelAnomalyType(anomalyType)}. AI Guardian đang tiếp tục theo dõi dữ liệu xác thực từ cửa hàng.`;
  }

  // Pattern 1: outbox_lag_count=X >= Y
  const outboxMatch = raw.match(/outbox_lag_count\s*=\s*(\d+)\s*>=\s*(\d+)/i);
  if (outboxMatch) {
    return `Có ${outboxMatch[1]} thông tin đang chờ đồng bộ từ cửa hàng, vượt ngưỡng cảnh báo là ${outboxMatch[2]}. AI Guardian đang theo dõi tình trạng tồn đọng này.`;
  }

  // Pattern 2: unsynced_payments=X >= Y
  const unsyncedMatch = raw.match(/unsynced_payments\s*=\s*(\d+)\s*>=\s*(\d+)/i);
  if (unsyncedMatch) {
    return `Có ${unsyncedMatch[1]} giao dịch thanh toán chưa được đồng bộ vào đơn hàng (ngưỡng cảnh báo: ${unsyncedMatch[2]}).`;
  }

  // Pattern 3: Receipt claim verification verdicts
  if (/CLAIM_CONTRADICTED/i.test(raw)) {
    return "Thông tin trên biên lai khách hàng gửi lên có điểm mâu thuẫn với dữ liệu giao dịch ghi nhận tại hệ thống. Cần nhân viên kiểm tra đối chiếu trước khi xử lý.";
  }
  if (/CLAIM_UNVERIFIABLE|UNREADABLE/i.test(raw)) {
    return "Chưa đủ cơ sở để xác thực ảnh biên lai khách hàng gửi lên (ảnh mờ hoặc thiếu thông tin đối chiếu). Cần kiểm tra thủ công.";
  }

  // Pattern 4: Payment/order sync mismatch
  if (
    typeNorm === "PAYMENT_SYNC_MISMATCH" ||
    typeNorm === "PAYMENT_ORDER_DESYNC" ||
    /payment.*succeeded.*order.*pending|payment_sync|desync/i.test(raw)
  ) {
    return "Hệ thống ghi nhận giao dịch thanh toán đã thành công nhưng trạng thái đơn hàng vẫn chưa được cập nhật tương ứng.";
  }

  // Pattern 5: Late payment on cancelled order
  if (typeNorm === "LATE_PAYMENT_ON_CANCELLED_ORDER" || /cancelled.*payment|late payment/i.test(raw)) {
    return "Giao dịch thanh toán được ghi nhận sau khi đơn hàng đã chuyển sang trạng thái hủy. Cần kiểm tra để tránh thất thoát hoặc xử lý hoàn tiền phù hợp.";
  }

  // Pattern 6: Missing event delivery (D06)
  if (typeNorm === "MISSING_EVENT_DELIVERY" || /missing.*event|not delivered/i.test(raw)) {
    return "Một số sự kiện cập nhật từ cửa hàng chưa được gửi về hệ thống giám sát đúng hạn. AI Guardian đang tự động kiểm tra và thu hồi bản ghi bị trễ.";
  }

  // Pattern 7: Order stalled
  if (typeNorm === "ORDER_STALLED" || /stalled|stuck/i.test(raw)) {
    return "Đơn hàng đã nằm ở trạng thái chờ xử lý lâu hơn bình thường. AI Guardian đang rà soát nguyên nhân từ dữ liệu thực tế.";
  }

  // Pattern 8: Operational degradation / statistical anomaly
  if (typeNorm === "OPERATIONAL_DEGRADATION" || /robust_z|z-score|latency|error_rate/i.test(raw)) {
    return "Chỉ số hoạt động của cửa hàng (tốc độ phản hồi, tỷ lệ lỗi hoặc lưu lượng) biến động bất thường so với mức nền bình thường.";
  }

  // Pattern 9: Inventory inconsistency
  if (typeNorm === "INVENTORY_INCONSISTENCY" || /inventory|stock/i.test(raw)) {
    return "Số lượng tồn kho ghi nhận có dấu hiệu chưa khớp với lịch sử đặt giữ hàng. AI Guardian đang đối chiếu lại.";
  }

  // Pattern 10: Refund anomaly
  if (typeNorm === "REFUND_ANOMALY" || /refund/i.test(raw)) {
    return "Phát hiện điểm bất thường trong quy trình hoàn tiền của đơn hàng. Hệ thống yêu cầu kiểm tra kỹ trước khi phê duyệt.";
  }

  return `${labelAnomalyType(anomalyType)}. Hệ thống phát hiện sai lệch dữ liệu và đang theo dõi chi tiết trong hồ sơ điều tra.`;
}
