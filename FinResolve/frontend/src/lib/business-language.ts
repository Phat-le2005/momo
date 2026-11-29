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
