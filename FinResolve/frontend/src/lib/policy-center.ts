export type PolicySnapshot = "active" | "candidate";

export type PolicySource = {
  source_id: string;
  title: string;
  issuer: string;
  locator: string;
  url: string | null;
  source_type?: string;
  access_status?: string;
  observed_as_of?: string;
  reported_version?: string | null;
  supported_claim?: string;
  limitations?: string;
  policy_count?: number;
  legal_clause_review?: string;
};

export type PolicyRow = {
  advisory_state: "ACTIVE_ADVISORY" | "QUARANTINED" | "CANDIDATE";
  ref: string;
  policy_id: string;
  version: string;
  pack: string;
  title: string;
  topic: string;
  source_summary: string;
  review_status: string;
  owner_review_state: "PENDING";
  validity: string;
  revision: string;
  snapshot: PolicySnapshot;
  sources: PolicySource[];
  scope: {
    payment_provider: string | null;
    commerce_platform: string | null;
    operations: string[];
    environment: string;
    product: string | null;
    actor: string | null;
    payment_methods: string[];
  } | null;
};

export type PolicyDetail = PolicyRow & {
  finresolve_guidance: string | null;
  required_context: string[];
  parameters: Record<string, string | number | boolean | (string | number)[]>;
  conflict_group: string | null;
  history: PolicyRow[];
  comparison: PolicyRow[];
  review_finding: string;
  review_limits: string;
  review_date: string;
  temporal: {
    observed_as_of: string;
    observed_version_labels: string[];
    effective_from: string | null;
    effective_to_exclusive: string | null;
    anchor: string;
  };
};

export type SnapshotMeta = {
  advisory_records: number;
  revision: string;
  records: number;
  unique_ids: number;
  sources: number;
  packs: Record<string, number>;
  topics: string[];
  source_types: string[];
  review_statuses: Record<string, number>;
  owner_approved: number;
};

export type PolicyMeta = {
  activation_revision: string;
  active: SnapshotMeta;
  candidate: SnapshotMeta;
  review_revision: string;
  candidate_changes: number;
  scenarios: string[];
};

export type PlaygroundResult = {
  activation_revision: string;
  input: { operation: string; profile: string; facts: Record<string, string | number | boolean> };
  recommendation: string | null;
  status: string;
  revision: string;
  missing_context: string[];
  items: (PolicyRow & {lane: string; missing_context: string[]})[];
};

export const policyLabels: Record<string, string> = {
  MOMO: "MoMo",
  VNPAY: "VNPAY",
  ZALOPAY: "ZaloPay",
  SHOPIFY: "Shopify",
  TIKTOK_SHOP: "TikTok Shop",
  STRIPE: "Stripe",
  SHOPEE: "Shopee",
  INTERNAL: "Nội bộ FinResolve",
  FINSHOP_DEMO: "FinShop mô phỏng",
  API_SPEC: "Đặc tả API",
  COMMERCE_POLICY: "Chính sách thương mại",
  INTERNAL_OBSERVATION: "Ghi nhận nội bộ",
  INTERNAL_POLICY: "Thiết kế nội bộ",
  LAW_METADATA: "Chỉ mục văn bản pháp lý",
  OFFICIAL_FAQ: "Hỏi đáp của đơn vị phát hành",
  PUBLIC_USER_TERMS: "Điều khoản người dùng",
  SYNTHETIC_FIXTURE: "Tình huống mô phỏng",
  SUPPORTED_SNAPSHOT: "Có căn cứ trong bản đối chiếu",
  SUPPORTED_CONDITIONAL: "Có căn cứ theo điều kiện",
  VERSION_OR_SCOPE_UNRESOLVED: "Chưa rõ phiên bản hoặc phạm vi",
  CORRECTION_REQUIRED: "Cần hiệu chỉnh",
  CORRECTION_CANDIDATE_PENDING: "Hiệu chỉnh chờ duyệt",
  NEW_CANDIDATE_CONDITIONAL: "Ứng viên có điều kiện",
  NEW_CANDIDATE_VERSION_UNRESOLVED: "Ứng viên chưa rõ phiên bản",
  HISTORICAL_OBSERVATION: "Ghi nhận lịch sử",
  INDEX_ONLY: "Chỉ có dữ liệu từ chỉ mục",
  SYNTHETIC_FIXTURE_REVIEWED: "Dữ liệu mô phỏng",
  INTERNAL_REFERENCE_REVIEWED: "Tham chiếu nội bộ",
  DOCUMENTED_SNAPSHOT: "Theo bản tài liệu ghi nhận",
  VERSION_UNCERTAIN: "Chưa xác nhận hiệu lực",
  EXISTING_CONTRACT: "Quy tắc nội bộ hiện có",
  EXPLICIT_FIXTURE: "Phiên bản mô phỏng",
  OBSERVATION_ONLY: "Chỉ ghi nhận",
  AUTHORITY: "Thẩm quyền",
  CANCELLATION: "Hủy giao dịch",
  CAPABILITY: "Quyền tích hợp",
  COMPLAINT: "Khiếu nại",
  IDEMPOTENCY: "Chống xử lý trùng",
  INVENTORY: "Tồn kho",
  OPERATIONAL_SLA: "Thời gian xử lý",
  PAYMENT_VERIFICATION: "Xác minh thanh toán",
  PRIVACY: "Quyền riêng tư",
  PROMOTION: "Ưu đãi",
  RECONCILIATION: "Đối soát",
  REFUND_ELIGIBILITY: "Điều kiện hoàn tiền",
  RETURN_FULFILLMENT: "Đổi trả và giao nhận",
  RISK: "Rủi ro",
  OPENED_CRAWL: "Đã đối chiếu bản thu thập",
  OPENED_OLDER_CRAWL: "Đã đối chiếu bản thu thập cũ",
  VERSION_CONFLICT_CRAWL: "Các bản ghi nhận khác nhau",
  INDEX_ONLY_CACHE_MISS: "Chỉ có chỉ mục, chưa mở được nguồn",
  P0_METADATA_NOT_REAUDITED: "Chưa rà soát lại toàn văn",
  APPLICABLE: "Phù hợp phạm vi mô phỏng",
  NEEDS_CONTEXT: "Cần thêm ngữ cảnh",
  CONFLICT: "Nguồn khác nhau",
  REFERENCE_ONLY: "Tham chiếu mô phỏng",
  GUIDANCE_ONLY: "Chỉ hướng dẫn tham khảo",
  WAIT_CAPTURE_EVIDENCE: "Chờ bằng chứng thu tiền",
  WAIT_OBSERVATION: "Chờ trạng thái xác thực cuối cùng",
  REVIEW_CONFLICT: "Đối chiếu hai nguồn và xác minh tình huống",
  WITHIN_SYNTHETIC_WINDOW: "Trong hạn đổi trả mô phỏng",
  REVIEW_SYNTHETIC_WINDOW: "Cần xem xét ngoại lệ",
};

export const policyLabel = (code: string) => policyLabels[code] ?? code;

export function policyHref(ref: string, revision: string | undefined): string | null {
  const parts = /^([A-Z0-9][A-Z0-9-]{1,79})@([a-z0-9][a-z0-9.-]{1,39})$/.exec(ref);
  if (!parts || !revision || !/^[a-f0-9]{64}$/.test(revision)) return null;
  return `/policies/${parts[1]}/${parts[2]}?revision=${revision}`;
}
