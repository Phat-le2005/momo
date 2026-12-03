/** Typed REST client for FinShop LIVE independent Commerce API (port 8100).
 *
 * Security Invariants (Prompt 10.1):
 * - Bootstrap NEVER returns customer session tokens.
 * - Guest customer sessions are provisioned per-browser via `POST /api/v1/store/customers/guest`
 *   and validated via `GET /api/v1/store/customers/me`.
 * - Merchant Center requires explicit username/password sign-in via `POST /api/v1/merchant/auth/login`
 *   and supports revocable sign-out via `POST /api/v1/merchant/auth/logout`.
 * - Browser NEVER holds payment provider secrets (`X-Mock-Provider-Secret` or `X-Commerce-Service-Key`).
 */

export const COMMERCE_API_BASE =
  process.env.NEXT_PUBLIC_COMMERCE_API_BASE_URL !== undefined
    ? process.env.NEXT_PUBLIC_COMMERCE_API_BASE_URL
    : "http://localhost:8100";
export const VNPAY_SANDBOX_STOREFRONT = process.env.NEXT_PUBLIC_FINSHOP_VNPAY_SANDBOX === "true";
const COOKIE_ONLY = process.env.NEXT_PUBLIC_FINSHOP_COOKIE_ONLY === "true";

const CUSTOMER_TOKEN_STORAGE_KEY = "finshop_customer_token_v2";
const MERCHANT_TOKEN_STORAGE_KEY = "finshop_merchant_token_v2";
export const PRODUCT_MERCHANT_PORTAL = process.env.NEXT_PUBLIC_FINSHOP_PRODUCT_PORTAL === "true";
export const STRIPE_ONLY = process.env.NEXT_PUBLIC_FINSHOP_STRIPE_ONLY === "true";

// Client-side view key for request fencing. The product credential is an HttpOnly cookie.
let productViewKey: string | null = "check-cookie-session";

export interface VariantDTO {
  id: string;
  product_id: string;
  sku: string;
  title: string;
  price_vnd: number;
  compare_at_price_vnd: number | null;
  effective_price_vnd: number;
  is_flash_sale: boolean;
  image_url: string;
  on_hand_qty: number;
  reserved_qty: number;
  available_qty: number;
  low_stock_threshold: number;
  is_active: boolean;
}

export interface ProductDTO {
  id: string;
  merchant_id: string;
  slug: string;
  title: string;
  category: string;
  description: string;
  image_urls: string[];
  is_featured: boolean;
  is_active: boolean;
  is_test_data: boolean;
  min_price_vnd: number;
  max_price_vnd: number;
  total_available_qty: number;
  variants: VariantDTO[];
}

export interface VoucherDTO {
  id: string;
  code: string;
  title: string;
  discount_type: string;
  discount_value: number;
  max_discount_vnd: number | null;
  min_order_vnd: number;
  usage_limit: number;
  used_count: number;
  per_customer_limit: number;
  starts_at: string;
  ends_at: string;
  is_active: boolean;
}

export interface CustomerIdentityDTO {
  id: string;
  merchant_id: string;
  commerce_session_id: string;
  display_name: string;
  phone: string;
  email: string;
  default_address: string;
  session_token: string;
  is_test_identity: boolean;
}

export interface PaymentContextDTO {
  profile: "PRODUCT_TEST" | "SHARED_TEST" | "INTERNAL";
  data_source_mode: "SANDBOX" | "MOCK";
  customer_test_controls: boolean;
  controlled_demo?: boolean;
}

export interface PaymentMethodDTO {
  id: string;
  label_vi: string;
  available: boolean;
  is_mock?: boolean;
  kind?: "INTERNAL" | "CARD" | "HOSTED";
  test_payment?: boolean;
  credential_scope?: string | null;
  supports_redirect?: boolean;
  refund_enabled?: boolean;
}

export interface StoreBootstrapDTO {
  brand: string;
  source_mode: string;
  merchant: { id: string; name: string; description: string };
  commerce_session: { id: string; world_epoch: number };
  categories: string[];
  payment_methods: PaymentMethodDTO[];
  payment_context?: PaymentContextDTO;
}

export interface CartLineDTO {
  variant_id: string;
  product_id: string;
  product_title: string;
  variant_title: string;
  sku: string;
  image_url: string;
  quantity: number;
  unit_price_vnd: number;
  original_price_vnd: number;
  is_flash_sale_price: boolean;
  line_total_vnd: number;
  available_qty: number;
}

export interface CartDTO {
  cart_id: string;
  cart_fingerprint?: string | null;
  items: CartLineDTO[];
  subtotal_vnd: number;
  discount_vnd: number;
  shipping_fee_vnd: number;
  total_vnd: number;
  applied_voucher_code: string | null;
  voucher_title: string | null;
  voucher_error: string | null;
}

export interface PaymentDTO {
  id: string;
  order_id: string;
  merchant_id: string;
  provider: string;
  provider_environment: string;
  provider_ref: string;
  provider_txn_no: string | null;
  provider_txn_date: string | null;
  provider_response_code: string | null;
  provider_transaction_status: string | null;
  observation_source: string;
  signature_verified: boolean;
  verification_method?: string | null;
  verified_sources?: string[];
  credential_scope?: string | null;
  authority_verified?: boolean;
  demo_query_verified?: boolean;
  demo_observation_sources?: string[];
  query_next_attempt_at?: string | null;
  hosted_create_state?: string | null;
  last_observed_at: string | null;
  redirect_url: string | null;
  correlation_id: string;
  amount_vnd: number;
  refunded_amount_vnd: number;
  refundable_remaining_vnd: number;
  status: string;
  is_synced_to_order: boolean;
  reconciliation_required: boolean;
  reconciliation_note: string | null;
  confirmed_at: string | null;
  created_at: string;
}

export function paymentCheckoutUrl(payment: PaymentDTO): string | null {
  if (STRIPE_ONLY && payment.provider !== "STRIPE_SANDBOX") return null;
  const value = payment.redirect_url;
  if (payment.credential_scope !== "SHARED_SANDBOX" || !value) return value;
  if (!/^https:\/\/(sbgateway|qcgateway)\.zalopay\.vn\/openinapp\?/u.test(value)) return null;
  if ([...value].some(char => char === "\\" || /\s/u.test(char) || char.charCodeAt(0) < 32 || char.charCodeAt(0) === 127)) return null;
  const url = new URL(value);
  return url.search && !value.includes("#") ? value : null;
}

export function hostedPaymentReturnPath(provider: string, orderId: string): string | null {
  if (STRIPE_ONLY && provider !== "STRIPE_SANDBOX") return null;
  const slug = provider === "STRIPE_SANDBOX" ? "stripe" : provider === "ZALOPAY_SANDBOX" ? "zalopay" : null;
  return slug ? `/payment/${slug}/return?order_id=${encodeURIComponent(orderId)}` : null;
}

export interface PaymentQueryAttemptDTO {
  id: string;
  payment_id: string;
  order_id: string;
  provider: string;
  request_id: string;
  command: string;
  http_status: number | null;
  provider_response_code: string | null;
  provider_transaction_status: string | null;
  signature_verified: boolean;
  mapped_payment_status: string | null;
  observation_provenance: string;
  actor?: string | null;
  credential_scope?: string | null;
  error_message: string | null;
  created_at: string;
}

export interface OrderItemDTO {
  id: string;
  product_id: string;
  variant_id: string;
  sku_snapshot: string;
  product_title_snapshot: string;
  variant_title_snapshot: string;
  image_url_snapshot: string;
  unit_price_vnd: number;
  original_price_vnd: number;
  is_flash_sale_price: boolean;
  quantity: number;
  line_total_vnd: number;
}

export interface OrderDTO {
  id: string;
  order_code: string;
  merchant_id: string;
  commerce_session_id: string;
  customer_id: string;
  status: string;
  payment_status: string;
  reconciliation_status: string;
  reconciliation_reason: string | null;
  subtotal_vnd: number;
  discount_vnd: number;
  shipping_fee_vnd: number;
  total_vnd: number;
  voucher_code: string | null;
  recipient_name: string;
  recipient_phone: string;
  shipping_address: string;
  customer_note: string;
  payment_method: string;
  correlation_id: string;
  version: number;
  items: OrderItemDTO[];
  payment: PaymentDTO | null;
  created_at: string;
  updated_at: string;
}

export interface LiveProductItemDTO {
  id: string;
  product_id: string;
  variant_id: string;
  product_title: string;
  variant_title: string;
  sku: string;
  image_url: string;
  original_price_vnd: number;
  effective_price_vnd: number;
  flash_sale_price_vnd: number | null;
  flash_sale_stock_limit: number | null;
  flash_sale_reserved_qty: number;
  flash_sale_sold_qty: number;
  flash_sale_remaining: number | null;
  flash_sale_starts_at: string | null;
  flash_sale_ends_at: string | null;
  available_qty: number;
  is_pinned: boolean;
  sort_order: number;
}

export interface LiveCommentDTO {
  id: string;
  author_name: string;
  message: string;
  created_at: string;
}

export interface LiveSessionDTO {
  id: string;
  merchant_id: string;
  merchant_name: string;
  title: string;
  host_name: string;
  status: string;
  is_simulated_stream: boolean;
  media_label_vi: string;
  starts_at: string;
  ends_at: string;
  active_participants_count: number;
  session_orders_count: number;
  pinned_product: LiveProductItemDTO | null;
  products: LiveProductItemDTO[];
  recent_comments: LiveCommentDTO[];
}

export interface ComplaintDTO {
  id: string;
  order_id: string;
  customer_id: string;
  category: string;
  description: string;
  claimed_receipt_ref: string | null;
  evidence_kind: string;
  status: string;
  merchant_response: string;
  created_at: string;
  updated_at: string;
}

export interface RefundRequestDTO {
  id: string;
  order_id: string;
  payment_id: string;
  customer_id: string;
  requested_amount_vnd: number;
  reason: string;
  status: string;
  merchant_note: string;
  created_at: string;
  updated_at: string;
}

export interface MerchantOverviewDTO {
  merchant_id: string;
  commerce_session_id: string;
  source_mode: string;
  metrics_note_vi: string;
  confirmed_revenue_vnd: number;
  order_count: number;
  pending_payments: number;
  pending_fulfillment: number;
  unsynced_payments: number;
  reconciliation_required_count: number;
  outbox_pending_count: number;
  outbox_dead_letter_count: number;
  refund_requests: number;
  open_complaints: number;
  total_available_inventory: number;
  low_stock_products_count: number;
  live_session_orders_count: number;
}

export interface MerchantLoginDTO {
  session_id: string;
  merchant_id: string;
  commerce_session_id: string;
  role: string;
  operator_id: string;
  merchant_token?: string;
  expires_at: string;
  source_mode: string;
}

export interface CommerceEventDTO {
  id: string;
  event_id: string;
  event_type: string;
  source: string;
  merchant_id: string;
  commerce_session_id: string;
  world_epoch: number;
  order_id: string | null;
  payment_id: string | null;
  correlation_id: string | null;
  occurred_at: string;
  payload_json: Record<string, unknown>;
  outbox_status: string | null;
  failure_category: string | null;
  finresolve_mapped_type: string | null;
}

export function getStoredCustomerToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(CUSTOMER_TOKEN_STORAGE_KEY);
}

export function setStoredCustomerToken(token: string): void {
  if (typeof window !== "undefined" && getStoredCustomerToken() !== token) {
    window.localStorage.setItem(CUSTOMER_TOKEN_STORAGE_KEY, token);
    window.dispatchEvent(new Event("finshop:customer-session"));
  }
}

export function clearStoredCustomerToken(): void {
  if (typeof window !== "undefined" && getStoredCustomerToken()) {
    window.localStorage.removeItem(CUSTOMER_TOKEN_STORAGE_KEY);
    window.dispatchEvent(new Event("finshop:customer-session"));
  }
}

export function getStoredMerchantToken(): string | null {
  if (typeof window === "undefined") return null;
  return PRODUCT_MERCHANT_PORTAL ? productViewKey : window.localStorage.getItem(MERCHANT_TOKEN_STORAGE_KEY);
}

export function setStoredMerchantToken(token: string): void {
  if (typeof window !== "undefined" && getStoredMerchantToken() !== token) {
    if (PRODUCT_MERCHANT_PORTAL) productViewKey = token;
    else window.localStorage.setItem(MERCHANT_TOKEN_STORAGE_KEY, token);
    window.dispatchEvent(new Event("finshop:merchant-session"));
  }
}

export function clearStoredMerchantToken(): void {
  if (typeof window !== "undefined" && getStoredMerchantToken()) {
    if (PRODUCT_MERCHANT_PORTAL) productViewKey = null;
    else window.localStorage.removeItem(MERCHANT_TOKEN_STORAGE_KEY);
    window.dispatchEvent(new Event("finshop:merchant-session"));
  }
}

function subscribeSession(key: string, name: string, listener: () => void): () => void {
  const onStorage = (event: StorageEvent) => {
    if (event.key === key || event.key === null) listener();
  };
  window.addEventListener("storage", onStorage);
  window.addEventListener(name, listener);
  return () => {
    window.removeEventListener("storage", onStorage);
    window.removeEventListener(name, listener);
  };
}

export const subscribeCustomerSession = (listener: () => void) =>
  subscribeSession(CUSTOMER_TOKEN_STORAGE_KEY, "finshop:customer-session", listener);
export const subscribeMerchantSession = (listener: () => void) =>
  subscribeSession(MERCHANT_TOKEN_STORAGE_KEY, "finshop:merchant-session", listener);

export class CommerceApiError extends Error {
  readonly status: number | null;
  readonly code: string | null;

  constructor(message: string, status: number | null, code: string | null) {
    super(message);
    this.name = "CommerceApiError";
    this.status = status;
    this.code = code;
  }
}

export function mutationOutcomeUnknown(error: unknown): boolean {
  return !(error instanceof CommerceApiError) || error.status === null ||
    error.status === 408 || error.status >= 500;
}

export function customerSessionRequired(): CommerceApiError {
  return new CommerceApiError(
    "Hãy mở bằng phiên mua hàng ban đầu. Bạn có thể quản lý phiên trong Hồ sơ.",
    401,
    "CUSTOMER_SESSION_REQUIRED",
  );
}

type CommerceOptions = RequestInit & { customerToken?: string | null; merchantToken?: string | null };

export async function commerceFetch<T>(path: string, options: CommerceOptions = {}): Promise<T> {
  const { customerToken, merchantToken, ...init } = options;
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const merchantRoute = path.startsWith("/api/v1/merchant/");
  const customer = customerToken === undefined && !merchantRoute ? getStoredCustomerToken() : customerToken;
  const merchant = merchantToken === undefined && merchantRoute ? getStoredMerchantToken() : merchantToken;
  if (COOKIE_ONLY) headers.delete("X-Customer-Token");
  else if (customer && !headers.has("X-Customer-Token")) headers.set("X-Customer-Token", customer);
  if (COOKIE_ONLY || PRODUCT_MERCHANT_PORTAL) headers.delete("X-Merchant-Token");
  else if (merchant && !headers.has("X-Merchant-Token")) headers.set("X-Merchant-Token", merchant);

  const deadline = AbortSignal.timeout(15_000);
  const signal = init.signal ? AbortSignal.any([init.signal, deadline]) : deadline;
  let response: Response;
  try {
    response = await fetch(COMMERCE_API_BASE + path, {
      ...init,
      headers,
      signal,
      credentials: "include",
      cache: "no-store",
    });
  } catch {
    if (init.signal?.aborted) throw new CommerceApiError("Yêu cầu đã dừng.", null, "ABORTED");
    if (deadline.aborted) throw new CommerceApiError("Hết thời gian chờ. Hãy kiểm tra lại trạng thái.", null, "TIMEOUT");
    throw new CommerceApiError("Không kết nối được. Hãy kiểm tra mạng và thử đọc lại.", null, "NETWORK_ERROR");
  }

  if (!response.ok) {
    const status = response.status;
    let message = status >= 500 ? "Dịch vụ tạm thời không phản hồi. Hãy thử đọc lại." : "Lỗi HTTP " + status;
    let code: string | null = null;
    try {
      const body = (await response.json()) as { error?: { code?: unknown; message?: unknown } };
      if (typeof body.error?.code === "string" && /^[A-Z_0-9]{1,80}$/.test(body.error.code)) {
        code = body.error.code;
      }
      if (status < 500 && typeof body.error?.message === "string") {
        message = body.error.message.replace(/[\u0000-\u001f\u007f]/g, " ").slice(0, 260);
      }
    } catch {
      // A proxy or interrupted response may not include an error envelope.
    }
    throw new CommerceApiError(message, status, code);
  }
  if (response.status === 204) return undefined as T;
  try {
    return (await response.json()) as T;
  } catch {
    throw new CommerceApiError("Phản hồi chưa đầy đủ. Hãy kiểm tra lại trạng thái.", null, "RESPONSE_LOST");
  }
}

type CustomerBootstrap = { bootstrap: StoreBootstrapDTO; activeCustomer: CustomerIdentityDTO };
let bootstrapFlight: { token: string | null; promise: Promise<CustomerBootstrap> } | undefined;

export function ensureCustomerBootstrap({ existingOnly = false } = {}): Promise<CustomerBootstrap> {
  const token = getStoredCustomerToken();
  if (!token && existingOnly) return Promise.reject(customerSessionRequired());
  if (bootstrapFlight?.token === token) return bootstrapFlight.promise;
  async function load(): Promise<CustomerBootstrap> {
    const bootstrap = await commerceFetch<StoreBootstrapDTO>("/api/v1/store/bootstrap", { customerToken: null });
    if (getStoredCustomerToken() !== token) throw customerSessionRequired();
    if (token) {
      try {
        const activeCustomer = await commerceFetch<CustomerIdentityDTO>("/api/v1/store/customers/me", {
          customerToken: token,
        });
        if (getStoredCustomerToken() !== token) throw customerSessionRequired();
        return { bootstrap, activeCustomer };
      } catch (err) {
        if (existingOnly || !(err instanceof CommerceApiError) || err.status !== 401) {
          throw err;
        }
        if (getStoredCustomerToken() === token) clearStoredCustomerToken();
      }
    }

    const activeCustomer = await commerceFetch<CustomerIdentityDTO>("/api/v1/store/customers/guest", {
      method: "POST",
      customerToken: null,
      body: JSON.stringify({ display_name: "Khách FinShop" }),
    });
    const currentAfter = getStoredCustomerToken();
    if (currentAfter !== null && currentAfter !== token) throw customerSessionRequired();
    setStoredCustomerToken(activeCustomer.session_token);
    return { bootstrap, activeCustomer };
  }
  const promise = load().finally(() => {
    if (bootstrapFlight?.promise === promise) bootstrapFlight = undefined;
  });
  bootstrapFlight = { token, promise };
  return promise;
}

export async function loginMerchant(
  username: string,
  password: string,
): Promise<MerchantLoginDTO> {
  const res = await commerceFetch<MerchantLoginDTO>("/api/v1/merchant/auth/login", {
    method: "POST",
    merchantToken: null,
    body: JSON.stringify({ username, password }),
  });
  if (PRODUCT_MERCHANT_PORTAL) setStoredMerchantToken(res.session_id);
  else if (res.merchant_token) setStoredMerchantToken(res.merchant_token);
  return res;
}

export async function logoutMerchant(): Promise<boolean> {
  const tok = getStoredMerchantToken();
  let confirmed = false;
  if (tok) {
    try {
      await commerceFetch("/api/v1/merchant/auth/logout", {
        method: "POST",
        merchantToken: tok,
      });
      confirmed = true;
    } catch {
      // Local sign-out can finish even when server revocation is unconfirmed.
    }
  }
  if (getStoredMerchantToken() === tok) clearStoredMerchantToken();
  return confirmed;
}
