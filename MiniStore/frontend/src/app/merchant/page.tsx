"use client";

import Link from "next/link";
import { MerchantOperations } from "@/components/merchant-operations/MerchantOperations";
import { MerchantOrderItems } from "@/components/merchant-operations/MerchantOrderItems";
import { ProductThumbnail } from "@/components/merchant-operations/ProductThumbnail";
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  CommerceApiError,
  PRODUCT_MERCHANT_PORTAL,
  STRIPE_ONLY,
  type CommerceEventDTO,
  type ComplaintDTO,
  type LiveSessionDTO,
  type MerchantOverviewDTO,
  type OrderDTO,
  type PaymentDTO,
  type ProductDTO,
  type RefundRequestDTO,
  type VoucherDTO,
  clearStoredMerchantToken,
  commerceFetch,
  getStoredMerchantToken,
  loginMerchant,
  logoutMerchant,
  mutationOutcomeUnknown,
  subscribeMerchantSession,
} from "@/lib/commerce-api";
import {
  formatVnd,
  orderStatusLabelVi,
  paymentProviderLabelVi, paymentStatusLabelVi,
  reconciliationLabelVi,
} from "@/lib/commerce-utils";
import { DEFAULT_LIVE_POSTER_URL } from "@/lib/live-helpers";

type TabKey =
  | "overview"
  | "products"
  | "orders"
  | "inventory"
  | "payments"
  | "refunds"
  | "vouchers"
  | "live"
  | "events"
  | "operations";

const SIDEBAR_TABS: Array<{ key: TabKey; label: string }> = [
  { key: "overview", label: "Tổng quan" },
  { key: "products", label: "Sản phẩm" },
  { key: "orders", label: "Đơn hàng & Đối soát" },
  { key: "inventory", label: "Kho hàng" },
  { key: "payments", label: "Thanh toán" },
  { key: "refunds", label: "Hoàn tiền & Khiếu nại" },
  { key: "vouchers", label: "Voucher" },
  { key: "live", label: "Phiên LIVE" },
  { key: "events", label: PRODUCT_MERCHANT_PORTAL ? "Nhật ký nghiệp vụ" : "Nhật ký & Outbox" },
  { key: "operations", label: "Vận hành FinResolve" },
];
const MERCHANT_GROUPS: { label: string; tabs: TabKey[] }[] = [
  { label: "Theo dõi", tabs: ["overview"] },
  { label: "Bán hàng", tabs: ["orders", "products", "inventory"] },
  { label: "LIVE và ưu đãi", tabs: ["live", "vouchers"] },
  { label: "Tài chính và hỗ trợ", tabs: ["payments", "refunds"] },
  ...(PRODUCT_MERCHANT_PORTAL
    ? [{ label: "Vận hành", tabs: ["operations" as const, "events" as const] }]
    : [{ label: "Hệ thống", tabs: ["events" as const] }]),
];


type DataKey = Exclude<TabKey, "inventory" | "operations"> | "complaints";
type DataStatus = "loading" | "refreshing" | "ready" | "stale" | "error";
const sectionKeys: Record<TabKey, DataKey[]> = {
  overview: ["overview"], products: ["products"], inventory: ["products"],
  orders: ["orders"], payments: ["payments"], refunds: ["refunds", "complaints"],
  vouchers: ["vouchers"], live: ["live"], events: ["events"], operations: [],
};
const writeReads: Record<TabKey, DataKey[]> = {
  ...sectionKeys, orders: ["orders", "overview"], payments: ["payments", "orders", "overview"],
  refunds: ["refunds", "payments", "overview"],
};

const visible = (status?: DataStatus) => status === "ready" || status === "stale" || status === "refreshing";
const liveStatusLabels: Record<string, string> = { LIVE: "Đang phát", SCHEDULED: "Sắp phát", ENDED: "Đã kết thúc" };

function paymentCheckError(error: unknown) {
  if (error instanceof CommerceApiError) {
    if (error.status === 409) return "Giao dịch chưa thể kiểm tra lúc này. Hãy xem lại trạng thái và lịch kiểm tra.";
    if (error.status === 429) return "Đang có nhiều yêu cầu kiểm tra. Vui lòng thử lại sau.";
    if (error.status === 404) return "Giao dịch không còn trong phiên đang quản lý.";
  }
  return "Chưa kiểm tra được giao dịch. Vui lòng thử lại sau.";
}

export default function MerchantCenterPage() {
  const token = useSyncExternalStore(subscribeMerchantSession, getStoredMerchantToken, () => null);
  const [signOutNotice, setSignOutNotice] = useState("");
  return <MerchantCenter key={token ?? "anonymous"} storedToken={token}
    signOutNotice={signOutNotice} setSignOutNotice={setSignOutNotice} />;
}

function MerchantCenter({ storedToken, signOutNotice, setSignOutNotice }: {
  storedToken: string | null;
  signOutNotice: string;
  setSignOutNotice: (text: string) => void;
}) {
  const [tab, setTab] = useState<TabKey>("overview");
  const [merchantToken, setMerchantToken] = useState<string | null>(null);
  const [operatorId, setOperatorId] = useState<string>("");
  const [authChecking, setAuthChecking] = useState(true);
  const [loginUsername, setLoginUsername] = useState(PRODUCT_MERCHANT_PORTAL ? "" : "merchant_owner");
  const [loginPassword, setLoginPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loginError, setLoginError] = useState<string | null>(null);
  const [loggingIn, setLoggingIn] = useState(false);

  const [overview, setOverview] = useState<MerchantOverviewDTO | null>(null);
  const [products, setProducts] = useState<ProductDTO[]>([]);
  const [orders, setOrders] = useState<OrderDTO[]>([]);
  const [orderSearch, setOrderSearch] = useState("");
  const [operationsOrder, setOperationsOrder] = useState("");
  const incidentTrigger = useRef<HTMLButtonElement | null>(null);
  const [payments, setPayments] = useState<PaymentDTO[]>([]);
  const [sharedHistory, setSharedHistory] = useState<{
    id: string;
    rows: { id: string; actor?: string | null; provider_response_code: string | null }[];
  } | null>(null);
  const [providerFilter, setProviderFilter] = useState<string>("ALL");
  const [paymentFeedback, setPaymentFeedback] = useState<Record<string, string | null>>({});
  const [refunds, setRefunds] = useState<RefundRequestDTO[]>([]);
  const [complaints, setComplaints] = useState<ComplaintDTO[]>([]);
  const [vouchers, setVouchers] = useState<VoucherDTO[]>([]);
  const [live, setLive] = useState<LiveSessionDTO | null>(null);
  const [events, setEvents] = useState<CommerceEventDTO[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [statuses, setStatuses] = useState<Partial<Record<DataKey, DataStatus>>>({});
  const [authRevision, setAuthRevision] = useState(0);
  const [busyWrites, setBusyWrites] = useState<string[]>([]);
  const [complaintDraft, setComplaintDraft] = useState<Record<string, string>>({});
  const [refundDraft, setRefundDraft] = useState<Record<string, string>>({});
  const orderQuery = useRef("");
  const requests = useRef(new Map<DataKey, AbortController>());
  const writes = useRef(new Set<string>());
  const uncertainWrites = useRef(new Set<string>());
  const authWrite = useRef(false);

  // Create product form
  const [pTitle, setPTitle] = useState("");
  const pCategory = "Thời trang";
  const [pSku, setPSku] = useState("");
  const [pPrice, setPPrice] = useState("199000");
  const pStock = "20";

  // Create voucher form
  const [vCode, setVCode] = useState("");
  const [vTitle, setVTitle] = useState("");
  const [vValue, setVValue] = useState("20000");

  const loadSection = useCallback(async (part: DataKey, token: string): Promise<boolean> => {
    if (getStoredMerchantToken() !== token) return false;
    requests.current.get(part)?.abort();
    const controller = new AbortController();
    requests.current.set(part, controller);
    const current = () => !controller.signal.aborted && getStoredMerchantToken() === token;
    const get = <T,>(path: string) => commerceFetch<T>(path, {
      merchantToken: path.startsWith("/api/v1/merchant/") ? token : null,
      customerToken: null,
      signal: controller.signal,
    });
    const read = async <T,>(path: string, apply: (value: T) => void) => {
      const value = await get<T>(path);
      if (current()) apply(value);
    };
    setStatuses((previous) => ({
      ...previous, [part]: visible(previous[part]) ? "refreshing" : "loading",
    }));
    try {
      switch (part) {
        case "overview": await read<MerchantOverviewDTO>("/api/v1/merchant/overview", setOverview); break;
        case "products": await read<ProductDTO[]>("/api/v1/merchant/products", setProducts); break;
        case "orders": {
          const query = orderQuery.current;
          const path = "/api/v1/merchant/orders" + (query ? "?q=" + encodeURIComponent(query) : "");
          await read<OrderDTO[]>(path, setOrders);
          break;
        }
        case "payments": await read<PaymentDTO[]>("/api/v1/merchant/payments", setPayments); break;
        case "refunds": await read<RefundRequestDTO[]>("/api/v1/merchant/refunds", setRefunds); break;
        case "complaints": await read<ComplaintDTO[]>("/api/v1/merchant/complaints", setComplaints); break;
        case "vouchers": await read<VoucherDTO[]>("/api/v1/merchant/vouchers", setVouchers); break;
        case "live": await read<LiveSessionDTO>("/api/v1/store/live", setLive); break;
        case "events": await read<CommerceEventDTO[]>("/api/v1/merchant/events", setEvents); break;
      }
      if (!current()) return false;
      setStatuses((previous) => ({ ...previous, [part]: "ready" }));
      return true;
    } catch (err) {
      if (!current()) return false;
      if (err instanceof CommerceApiError && err.status === 401) {
        clearStoredMerchantToken();
      } else {
        setStatuses((previous) => ({
          ...previous, [part]: visible(previous[part]) ? "stale" : "error",
        }));
      }
      return false;
    }
  }, []);

  useEffect(() => {
    const active = requests.current;
    return () => { active.forEach((request) => request.abort()); };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    async function checkExistingSession() {
      if (!storedToken) {
        setAuthChecking(false);
        return;
      }
      setAuthChecking(true);
      setLoginError(null);
      try {
        const me = await commerceFetch<{ operator_id: string }>("/api/v1/merchant/auth/me", {
          merchantToken: storedToken, signal: controller.signal,
        });
        if (controller.signal.aborted || getStoredMerchantToken() !== storedToken) return;
        setMerchantToken(storedToken);
        setOperatorId(me.operator_id);
      } catch (err) {
        if (controller.signal.aborted || getStoredMerchantToken() !== storedToken) return;
        if (err instanceof CommerceApiError && err.status === 401) clearStoredMerchantToken();
        else setLoginError(err instanceof Error ? err.message : "Chưa đọc được phiên người bán.");
      } finally {
        if (!controller.signal.aborted) setAuthChecking(false);
      }
    }
    void checkExistingSession();
    return () => controller.abort();
  }, [storedToken, authRevision]);

  useEffect(() => {
    if (!merchantToken) return;
    const start = window.setTimeout(() => void loadSection("overview", merchantToken), 0);
    return () => window.clearTimeout(start);
  }, [merchantToken, loadSection]);

  useEffect(() => {
    if (!merchantToken || tab === "overview") return;
    const start = window.setTimeout(() => {
      void Promise.all(sectionKeys[tab].map((part) => loadSection(part, merchantToken)));
    }, 0);
    return () => window.clearTimeout(start);
  }, [merchantToken, tab, loadSection]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    if (authWrite.current || storedToken) return;
    authWrite.current = true;
    setLoginError(null);
    setSignOutNotice("");
    setLoggingIn(true);
    try {
      await loginMerchant(loginUsername.trim(), loginPassword);
      setLoginPassword("");
    } catch (err) {
      const status = err instanceof CommerceApiError ? err.status : null;
      setLoginError(status === 401 || status === 422
        ? "Tên đăng nhập hoặc mật khẩu chưa đúng."
        : status === 429
          ? "Bạn đã thử nhiều lần. Vui lòng đợi một phút rồi thử lại."
          : "Chưa đăng nhập được vào Kênh Người Bán. Vui lòng thử lại.");
    } finally {
      authWrite.current = false;
      setLoggingIn(false);
    }
  }

  async function handleLogout() {
    if (authWrite.current) return;
    authWrite.current = true;
    try {
      const revoked = await logoutMerchant();
      setSignOutNotice(revoked ? "Đã đăng xuất." : "Đã đăng xuất trên trình duyệt; chưa xác nhận thu hồi phiên trên máy chủ.");
    } finally {
      authWrite.current = false;
    }
  }

  async function runAction<T>(fn: () => Promise<T>, message: string | ((value: T) => string),
    resource: string = tab, parts: DataKey[] = writeReads[tab], report: (text: string | null) => void = setNotice,
    describeError?: (error: unknown) => string) {
    const token = merchantToken;
    if (!token || getStoredMerchantToken() !== token || writes.current.has(resource)) return;
    if (uncertainWrites.current.has(resource) && !window.confirm(
      "Kết quả thao tác trước chưa xác định. Chỉ tiếp tục nếu đã đọc lại và muốn gửi một thao tác mới.",
    )) return;
    writes.current.add(resource);
    setBusyWrites(Array.from(writes.current));
    report(null);
    let result: T;
    try {
      result = await fn();
      if (getStoredMerchantToken() !== token) return;
      uncertainWrites.current.delete(resource);
    } catch (err) {
      if (getStoredMerchantToken() !== token) return;
      if (mutationOutcomeUnknown(err)) {
        uncertainWrites.current.add(resource);
        report("Chưa xác định kết quả thao tác. Đang tải lại dữ liệu…");
        const refreshed = await Promise.all(parts.map((key) => loadSection(key, token)));
        if (getStoredMerchantToken() === token) report(refreshed.every(Boolean)
          ? "Chưa xác định kết quả thao tác. Bảng đã được cập nhật từ nguồn."
          : "Chưa xác định kết quả thao tác. Vui lòng tải lại dữ liệu trước khi thử lại.");
      } else {
        report(describeError?.(err) ?? (err instanceof Error ? err.message : "Thao tác bị từ chối."));
        if (err instanceof CommerceApiError && err.status === 409) {
          await Promise.all(parts.map((key) => loadSection(key, token)));
        }
      }
      writes.current.delete(resource);
      setBusyWrites(Array.from(writes.current));
      return;
    }
    if (getStoredMerchantToken() !== token) return;
    try {
      const successMsg = typeof message === "function" ? message(result) : message;
      report(successMsg);
      const refreshed = await Promise.all(parts.map((key) => loadSection(key, token)));
      if (getStoredMerchantToken() === token && refreshed.some((ok) => !ok)) {
        report(successMsg + " Chưa cập nhật được bảng. Hãy tải lại mục này.");
      }
    } finally {
      writes.current.delete(resource);
      setBusyWrites(Array.from(writes.current));
    }
  }

  const activeSections = sectionKeys[tab];
  const sectionBusy = activeSections.some((key) => statuses[key] === "loading" || statuses[key] === "refreshing");
  const selectedOrder = orders.find((order) => order.id === operationsOrder);
  const partialRead = activeSections.some((key) => statuses[key] === "stale" || statuses[key] === "error");
  const showPanel = tab === "operations" || activeSections.some((key) => visible(statuses[key]));

  function openMerchantOrder(id: string) {
    incidentTrigger.current = null;
    setOperationsOrder(id);
    orderQuery.current = id;
    setOrderSearch(id);
    setNotice(null);
    setTab("orders");
  }

  if (authChecking) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#f4f5f7] text-sm text-slate-600">
        Đang kiểm tra phiên đăng nhập Kênh Người Bán...
      </div>
    );
  }

  if (!merchantToken) {
    return (
      <main className="grid min-h-dvh place-items-center bg-[radial-gradient(ellipse_at_top_left,#ffe4ec,transparent_55%),#faf8fb] px-4 py-10 text-[#251924]">
        <section aria-labelledby="merchant-sign-in" className="w-full max-w-md rounded-3xl border border-[#f0dce5] bg-white p-6 shadow-[0_24px_65px_#86234c20] sm:p-9">
          <div className="flex items-center gap-3">
            <span aria-hidden="true" className="grid size-11 place-items-center rounded-xl bg-[#a51447] text-sm font-bold text-white">
              FS
            </span>
            <span className="text-sm font-bold text-[#7e2144]">FinShop LIVE</span>
          </div>
          <h1 id="merchant-sign-in" className="mt-6 text-2xl leading-tight font-bold">Đăng nhập Kênh Người Bán</h1>
          <p className="mt-2 text-sm leading-relaxed text-[#665962]">Quản lý cửa hàng, theo dõi đơn hàng và đối soát giao dịch.</p>
          {loginError && (
            <div id="merchant-sign-in-error" role="alert" className="mt-4 rounded-xl bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
              {loginError}
            </div>
          )}

          {signOutNotice && <p role="status" className="mt-3 text-sm text-slate-600">{signOutNotice}</p>}
          {storedToken ? (
            <div className="mt-4 flex gap-3 text-sm">
              <button className="underline" onClick={() => setAuthRevision(value => value + 1)}>Kiểm tra lại phiên</button>
              <button className="underline" onClick={() => void handleLogout()}>Đăng xuất</button>
            </div>
          ) : <form method="post" onSubmit={handleLogin} aria-busy={loggingIn} className="mt-6 space-y-4">
            <label className="block text-sm font-bold" htmlFor="merchant-username">
              Tên đăng nhập
              <input id="merchant-username" name="username" required value={loginUsername}
                onChange={(e) => setLoginUsername(e.target.value)} autoComplete="username"
                autoCapitalize="none" spellCheck={false}
                className="mt-1.5 min-h-12 w-full rounded-xl border border-[#bcafb8] px-3.5 text-base font-normal focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#a51447]" />
            </label>
            <div>
              <label className="block text-sm font-bold" htmlFor="merchant-password">Mật khẩu</label>
              <div className="relative mt-1.5">
                <input id="merchant-password" name="password" required
                  type={showPassword ? "text" : "password"} value={loginPassword}
                  onChange={(e) => setLoginPassword(e.target.value)} autoComplete="current-password"
                  aria-describedby={loginError ? "merchant-sign-in-error" : undefined}
                  className="min-h-12 w-full rounded-xl border border-[#bcafb8] pr-[4.25rem] pl-3.5 text-base focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#a51447]" />
                <button type="button" aria-controls="merchant-password" onClick={() => setShowPassword(!showPassword)}
                  aria-label={showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
                  className="absolute inset-y-0 right-1 min-w-13 rounded-lg text-sm font-bold text-[#a51447] focus-visible:outline-2">
                  {showPassword ? "Ẩn" : "Hiện"}
                </button>
              </div>
            </div>
            <button
              type="submit"
              disabled={loggingIn}
              className="min-h-12 w-full rounded-xl bg-[#a51447] px-4 text-sm font-bold text-white hover:bg-[#851138] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#a51447] disabled:opacity-70"
            >
              {loggingIn ? "Đang đăng nhập…" : "Đăng nhập"}
            </button>
          </form>}

          <Link href={process.env.NEXT_PUBLIC_FINSHOP_URL || "/"}
            className="mt-3 inline-flex min-h-11 items-center text-sm font-semibold text-[#a51447] hover:underline">
            ← Về cửa hàng FinShop LIVE
          </Link>
        </section>
      </main>
    );
  }

  return (
    <div className="fs-merchant">
      <header className="fs-merchant-header">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[#161823] text-xs font-black text-white">
              MC
            </span>
            <div>
              <p className="fs-merchant-brand">FinShop · Kênh Người Bán</p>
              <p className="text-[11px] text-slate-500">
                Quản trị viên: <strong>{operatorId || "merchant_owner"}</strong> ·{" "}
                {overview?.source_mode === "SHARED_SANDBOX"
                  ? "ZaloPay · thử nghiệm dùng chung"
                  : "Dữ liệu thử nghiệm"}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {process.env.NEXT_PUBLIC_FINRESOLVE_WORKSPACE_URL && (
              <Link href={process.env.NEXT_PUBLIC_FINRESOLVE_WORKSPACE_URL} className="fs-quiet-link">
                FinResolve
              </Link>
            )}
            <Link
              href={process.env.NEXT_PUBLIC_FINSHOP_URL || "/"}
              className="rounded-xl border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-bold text-slate-800 hover:border-[#fe2c55] hover:text-[#fe2c55]"
            >
              ← Về cửa hàng khách
            </Link>
            <button
              type="button"
              onClick={() => void handleLogout()}
              className="rounded-xl bg-slate-900 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-slate-700"
            >
              Đăng xuất
            </button>
          </div>
        </div>
      </header>

      <div className="fs-merchant-frame">
        <aside className="fs-merchant-rail">
          <nav aria-label="Điều hướng kênh người bán" className="fs-merchant-nav">
            {MERCHANT_GROUPS.map(group => <section key={group.label} className="fs-merchant-nav-group">
              <h2>{group.label}</h2>
              {group.tabs.map(key => {
                const item = SIDEBAR_TABS.find(entry => entry.key === key)!;
                return <button key={key} type="button" onClick={() => { setNotice(null); setTab(key); }} aria-current={tab === key ? "page" : undefined}>
                  <span>{item.label}</span>
                  {key === "orders" && !!overview?.reconciliation_required_count &&
                    <span className="fs-order-count">{overview.reconciliation_required_count}</span>}
                </button>;
              })}
            </section>)}
          </nav>
        </aside>

        <main className="fs-merchant-content space-y-4">
          <header className="fs-merchant-page-heading">
            <h1 className="fs-heading">{SIDEBAR_TABS.find(item => item.key === tab)?.label}</h1>
            {tab !== "operations" && <button type="button" className="fs-quiet-link" disabled={sectionBusy}
              onClick={async () => {
                if ((await Promise.all(activeSections.map((key) => loadSection(key, merchantToken)))).every(Boolean)) {
                  setNotice("Đã cập nhật dữ liệu mục này.");
                }
              }}>
              {sectionBusy ? "Đang tải…" : "Tải lại mục này"}
            </button>}
          </header>
          {partialRead && <p role="alert" className="text-xs text-rose-700">
            Chưa tải lại được một phần dữ liệu. Nếu thấy dữ liệu cũ, hãy tải lại trước khi thao tác.
          </p>}
          {!partialRead && !showPanel && <p role="status" className="text-xs text-slate-600">Đang tải dữ liệu…</p>}
          {notice && (
            <div role="status" className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-semibold text-slate-800 shadow-2xs">
              {notice}
            </div>
          )}

          {PRODUCT_MERCHANT_PORTAL && tab === "overview" && <MerchantOperations summary />}
          {PRODUCT_MERCHANT_PORTAL && tab === "operations" && <MerchantOperations onOrder={openMerchantOrder} />}
          {tab === "overview" && overview && (
            <div className="space-y-4">
              <p className="fs-caption">{overview.metrics_note_vi}</p>
              <dl className="fs-merchant-facts">
                {[
                  ["Doanh thu test đã xác nhận", formatVnd(overview.confirmed_revenue_vnd)],
                  ["Tổng số đơn hàng", overview.order_count],
                  ["Thanh toán đang chờ", overview.pending_payments],
                  ["Outbox chờ / Dead-letter", String(overview.outbox_pending_count) + " / " + overview.outbox_dead_letter_count],
                ].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
              </dl>
              <section className="fs-merchant-queue">
                <h2>Việc cần xử lý</h2>
                <ul>{([
                  ["Đơn chờ đóng gói / giao", overview.pending_fulfillment, "orders"],
                  ["Đơn cần đối soát", overview.reconciliation_required_count, "orders"],
                  ["Yêu cầu hoàn tiền chờ duyệt", overview.refund_requests, "refunds"],
                  ["Khiếu nại đang mở", overview.open_complaints, "refunds"],
                ] as const).map(([label, count, target]) => <li key={label}>
                  <button type="button" onClick={() => setTab(target)}>
                    <span>{label}</span><strong>{count}</strong><span aria-hidden="true">→</span>
                  </button>
                </li>)}</ul>
              </section>
            </div>
          )}

          {showPanel && tab === "products" && (
            <div className="space-y-4">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void runAction(async () => {
                    await commerceFetch("/api/v1/merchant/products", {
                      method: "POST",
                      merchantToken,
                      body: JSON.stringify({
                        title: pTitle,
                        category: pCategory,
                        sku: pSku,
                        price_vnd: Number(pPrice),
                        initial_stock: Number(pStock),
                      }),
                    });
                    setPTitle("");
                    setPSku("");
                  }, "Đã tạo sản phẩm mới!");
                }}
                className="grid gap-2.5 rounded-2xl border border-slate-200 bg-white p-4 sm:grid-cols-5"
              >
                <input
                  required
                  value={pTitle}
                  onChange={(e) => setPTitle(e.target.value)}
                  placeholder="Tên sản phẩm mới"
                  className="rounded-xl border border-slate-300 px-3 py-2 text-xs sm:col-span-2"
                />
                <input
                  required
                  value={pSku}
                  onChange={(e) => setPSku(e.target.value)}
                  placeholder="SKU (VD: FS-NEW-01)"
                  className="rounded-xl border border-slate-300 px-3 py-2 text-xs"
                />
                <input
                  type="number"
                  required
                  value={pPrice}
                  onChange={(e) => setPPrice(e.target.value)}
                  placeholder="Giá VND"
                  className="rounded-xl border border-slate-300 px-3 py-2 text-xs"
                />
                <button
                  type="submit"
                  className="rounded-xl bg-[#fe2c55] px-4 py-2 text-xs font-bold text-white"
                >
                  + Thêm sản phẩm
                </button>
              </form>

              {!products.length && <p className="fs-card p-4 text-sm text-slate-600">Chưa có sản phẩm. Bạn có thể thêm sản phẩm ở trên.</p>}
              <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4" aria-label="Danh sách sản phẩm">
                {products.map((product) => <li key={product.id} className="fs-card overflow-hidden">
                  <ProductThumbnail src={product.image_urls.find(Boolean) || product.variants.find(variant => variant.image_url)?.image_url}
                    className="aspect-[4/3] w-full" />
                  <div className="space-y-2 p-3.5">
                    <p className="text-xs font-medium text-slate-600">{product.category}</p>
                    <h2 className="text-sm font-bold text-slate-900">{product.title}</h2>
                    <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                      <p className="font-bold text-[var(--fs-action)]">
                        {product.min_price_vnd !== product.max_price_vnd ? "Từ " : ""}{formatVnd(product.min_price_vnd)}
                      </p>
                      <p className={`text-xs font-semibold ${product.total_available_qty ? "text-slate-600" : "text-amber-800"}`}>
                        {product.total_available_qty ? `${product.total_available_qty} có sẵn` : "Hết hàng"}
                      </p>
                    </div>
                  </div>
                </li>)}
              </ul>
            </div>
          )}

          {PRODUCT_MERCHANT_PORTAL && tab === "orders" && operationsOrder && (
            <MerchantOperations key={operationsOrder} order={operationsOrder} orderDetails={selectedOrder} onClose={() => {
              setOperationsOrder("");
              if (incidentTrigger.current?.isConnected) incidentTrigger.current.focus();
              else {
                orderQuery.current = "";
                setOrderSearch("");
                void loadSection("orders", merchantToken);
              }
            }} />
          )}
          {showPanel && tab === "orders" && (
            <div className="space-y-3">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  orderQuery.current = orderSearch.trim();
                  setOrders([]);
                  void loadSection("orders", merchantToken);
                }}
                className="flex gap-2 rounded-2xl border border-slate-200 bg-white p-3"
              >
                <input
                  value={orderSearch}
                  onChange={(e) => setOrderSearch(e.target.value)}
                  placeholder="Tìm theo mã đơn, tên khách hoặc số điện thoại..."
                  className="w-full rounded-xl border border-slate-300 px-3 py-1.5 text-xs outline-none focus:border-[#fe2c55]"
                />
                <button
                  type="submit"
                  className="shrink-0 rounded-xl bg-[#161823] px-4 py-1.5 text-xs font-bold text-white"
                >
                  Tìm kiếm
                </button>
              </form>

              {statuses.orders === "ready" && orders.length === 0 ? (
                <div className="rounded-2xl bg-white p-6 text-center text-xs text-slate-500">
                  Không có đơn trong kết quả hiện tại. Nếu đang tìm kiếm, hãy thử mã đơn khác hoặc bỏ từ khóa.
                </div>
              ) : (
                orders.map((o) => (
                  <div
                    key={o.id}
                    className={`flex flex-wrap items-center justify-between gap-3 rounded-2xl border bg-white p-4 text-xs ${
                      o.reconciliation_status === "RECONCILIATION_REQUIRED"
                        ? "border-amber-400 bg-amber-50/40"
                        : "border-slate-200"
                    }`}
                  >
                    <div className="min-w-0 flex-1 basis-56 space-y-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="font-black text-slate-900">
                          {o.order_code} · {formatVnd(o.total_vnd)}
                        </p>
                        {reconciliationLabelVi(o.reconciliation_status) && (
                          <span className="rounded-full bg-amber-200 px-2 py-0.5 text-[10px] font-bold text-amber-950">
                            {reconciliationLabelVi(o.reconciliation_status)}
                          </span>
                        )}
                      </div>
                      <MerchantOrderItems items={o.items} compact />
                      <p className="break-words text-slate-600">
                        Người nhận <strong className="text-slate-800">{o.recipient_name}</strong> · {o.recipient_phone} · {o.shipping_address}
                      </p>
                      <p>
                        Đơn: <strong>{orderStatusLabelVi(o.status)}</strong> · Thanh toán:{" "}
                        <strong>{paymentStatusLabelVi(o.payment_status, o.payment?.provider, o.payment?.credential_scope)}</strong>
                      </p>
                      {o.reconciliation_reason && (
                        <p className="mt-1 text-[11px] font-medium text-amber-900">
                          Ghi chú đối soát: {o.reconciliation_reason}
                        </p>
                      )}
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {PRODUCT_MERCHANT_PORTAL && <button type="button" className="fs-quiet-link"
                        aria-expanded={operationsOrder === o.id} aria-controls={operationsOrder === o.id ? "merchant-order-incident" : undefined}
                        onClick={(event) => {
                          incidentTrigger.current = event.currentTarget;
                          setOperationsOrder(operationsOrder === o.id ? "" : o.id);
                        }}>{operationsOrder === o.id ? "Đóng chi tiết sự cố" : "Xem sự cố của đơn"}</button>}
                      {!PRODUCT_MERCHANT_PORTAL && o.reconciliation_status === "RECONCILIATION_REQUIRED" && (
                        <button
                          type="button"
                          onClick={() =>
                            void runAction(
                              () =>
                                commerceFetch(
                                  `/api/v1/merchant/orders/${o.id}/reconciliation/resolve`,
                                  {
                                    method: "POST",
                                    merchantToken,
                                    body: JSON.stringify({
                                      resolution_note:
                                        "Người bán đã đối soát giao dịch và xác nhận xử lý thủ công.",
                                    }),
                                  },
                                ),
                              `Đã đánh dấu hoàn tất đối soát cho đơn ${o.order_code}`,
                              o.id,
                            )
                          }
                          className="rounded-lg bg-amber-600 px-3 py-1.5 font-bold text-white"
                        >
                          Xác nhận đã đối soát
                        </button>
                      )}
                      {o.status === "CONFIRMED" && (
                        <button
                          type="button"
                          disabled={busyWrites.includes(o.id)}
                          onClick={() =>
                            void runAction(
                              () =>
                                commerceFetch(`/api/v1/merchant/orders/${o.id}/status`, {
                                  method: "PATCH",
                                  merchantToken,
                                  body: JSON.stringify({ status: "PROCESSING" }),
                                }),
                              `Đơn ${o.order_code} -> Đang đóng gói`,
                              o.id,
                            )
                          }
                          className="rounded-lg bg-[#161823] px-3 py-1.5 font-bold text-white"
                        >
                          Đóng gói
                        </button>
                      )}
                      {o.status === "PROCESSING" && (
                        <button
                          type="button"
                          disabled={busyWrites.includes(o.id)}
                          onClick={() =>
                            void runAction(
                              () =>
                                commerceFetch(`/api/v1/merchant/orders/${o.id}/status`, {
                                  method: "PATCH",
                                  merchantToken,
                                  body: JSON.stringify({ status: "SHIPPED" }),
                                }),
                              `Đơn ${o.order_code} -> Đang giao hàng`,
                              o.id,
                            )
                          }
                          className="rounded-lg bg-[#fe2c55] px-3 py-1.5 font-bold text-white"
                        >
                          Giao vận chuyển
                        </button>
                      )}
                      {o.status === "SHIPPED" && (
                        <button
                          type="button"
                          disabled={busyWrites.includes(o.id)}
                          onClick={() =>
                            void runAction(
                              () =>
                                commerceFetch(`/api/v1/merchant/orders/${o.id}/status`, {
                                  method: "PATCH",
                                  merchantToken,
                                  body: JSON.stringify({ status: "DELIVERED" }),
                                }),
                              `Đơn ${o.order_code} -> Đã giao thành công`,
                              o.id,
                            )
                          }
                          className="rounded-lg bg-emerald-600 px-3 py-1.5 font-bold text-white"
                        >
                          Xác nhận đã giao
                        </button>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {showPanel && tab === "inventory" && (
            <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
              <table className="fs-merchant-table w-full text-left">
                <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
                  <tr>
                    <th className="p-3">SKU</th>
                    <th className="p-3">Phân loại</th>
                    <th className="p-3">Tồn vật lý</th>
                    <th className="p-3">Đang giữ chỗ</th>
                    <th className="p-3">Khả dụng</th>
                    <th className="p-3">Điều chỉnh nhanh</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {products.flatMap((p) =>
                    p.variants.map((v) => (
                      <tr key={v.id}>
                        <td className="p-3 font-mono">{v.sku}</td>
                        <td className="p-3 font-semibold">{v.title}</td>
                        <td className="p-3">{v.on_hand_qty}</td>
                        <td className="p-3">{v.reserved_qty}</td>
                        <td className="p-3 font-bold">{v.available_qty}</td>
                        <td className="p-3">
                          <button
                            type="button"
                            onClick={() =>
                              void runAction(
                                () =>
                                  commerceFetch(`/api/v1/merchant/inventory/${v.id}`, {
                                    method: "PATCH",
                                    merchantToken,
                                    body: JSON.stringify({ on_hand_qty: v.on_hand_qty + 5 }),
                                  }),
                                `Đã nhập thêm +5 cho ${v.sku}`,
                              )
                            }
                            className="rounded-lg border border-slate-300 px-2.5 py-1 font-bold hover:border-[#fe2c55]"
                          >
                            +5 tồn kho
                          </button>
                        </td>
                      </tr>
                    )),
                  )}
                </tbody>
              </table>
            </div>
          )}

          {showPanel && tab === "payments" && (
            <div className="space-y-3">
              <p className="fs-caption">Kiểm tra tình trạng giao dịch với cổng thanh toán. Cột cuối cho biết kết quả và tình trạng cập nhật vào đơn hàng.</p>
              <div className="flex flex-wrap items-center justify-between gap-2">
                {!STRIPE_ONLY && <div className="flex flex-wrap gap-1.5" aria-label="Lọc theo cổng thanh toán">
                  {(["ALL", "LOCAL_MOCK", "VNPAY_SANDBOX", "STRIPE_SANDBOX", "ZALOPAY_SANDBOX"] as const)
                    .map((prov) => (
                    <button
                      key={prov}
                      type="button"
                      aria-pressed={providerFilter === prov}
                      onClick={() => setProviderFilter(prov)}
                      className={`rounded-xl px-3 py-1.5 text-xs font-bold ${
                        providerFilter === prov
                          ? "bg-[#fe2c55] text-white"
                          : "border border-slate-300 bg-white text-slate-700"
                      }`}
                    >
                      {prov === "ALL" ? "Tất cả cổng" : paymentProviderLabelVi(prov)}
                    </button>
                  ))}
                </div>}
                {!PRODUCT_MERCHANT_PORTAL && <button
                  type="button"
                  onClick={() =>
                    void runAction(
                      () =>
                        commerceFetch("/api/v1/merchant/payments/sync-now", {
                          method: "POST",
                          merchantToken,
                        }),
                      "Đã chạy đồng bộ thanh toán -> đơn hàng!",
                    )
                  }
                  className="rounded-xl bg-[#161823] px-4 py-2 text-xs font-bold text-white"
                >
                  Đồng bộ thanh toán chưa khớp ngay
                </button>}
              </div>
              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
                <table className="fs-merchant-table w-full text-left">
                  <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
                    <tr>
                      <th className="p-3">Cổng thanh toán</th>
                      <th className="p-3">Mã giao dịch</th>
                      <th className="p-3">Số tiền</th>
                      <th className="p-3">Trạng thái giao dịch</th>
                      <th className="p-3">Cập nhật đơn hàng</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {payments
                      .filter((p) => providerFilter === "ALL" || p.provider === providerFilter)
                      .map((p) => (
                        <tr key={p.id}>
                          <td className="p-3">
                            <span className="font-bold">{paymentProviderLabelVi(p.provider)}</span>
                            <p className="text-xs text-slate-600">Thử nghiệm</p>
                          </td>
                          <td className="p-3 font-mono text-[11px]">
                            <p>{p.provider_ref}</p>
                            {p.provider_txn_no && <p className="text-xs text-slate-600">Mã từ cổng: {p.provider_txn_no}</p>}
                          </td>
                          <td className="p-3">
                            <p className="font-bold">{formatVnd(p.amount_vnd)}</p>
                            {p.refunded_amount_vnd > 0 && (
                              <p className="text-[10px] text-amber-800">
                                Đã hoàn: {formatVnd(p.refunded_amount_vnd)}
                              </p>
                            )}
                          </td>
                          <td className="p-3">
                            <p className="font-semibold">{paymentStatusLabelVi(p.status, p.provider, p.credential_scope)}</p>
                            <p className="text-xs text-slate-600">
                              {p.verification_method === "AUTHENTICATED_PROVIDER_API"
                                ? "Đã đối chiếu trực tiếp với cổng thanh toán"
                                : p.signature_verified ? "Đã xác thực thông báo từ cổng" : "Chờ dữ liệu xác thực từ cổng"}
                            </p>
                            {p.credential_scope === "SHARED_SANDBOX" && (
                              <p className="text-[11px] text-amber-900">
                                ZaloPay thử nghiệm dùng chung. Chỉ đối soát đơn thử nghiệm. Không hỗ trợ hoàn tiền.
                              </p>
                            )}
                            {!!p.verified_sources?.length && (
                              <p className="text-[10px] text-slate-500">
                                Nguồn đã xác minh · {p.verified_sources.join(", ")}
                              </p>
                            )}
                          </td>
                          <td className="p-3 space-y-1">
                            <div>
                              {p.reconciliation_required ? (
                                <div className="space-y-1">
                                  <p className="font-bold text-amber-900">Cần đối soát</p>
                                  {PRODUCT_MERCHANT_PORTAL && <button type="button" className="font-semibold text-blue-700 underline"
                                    onClick={() => openMerchantOrder(p.order_id)}>Xem đơn cần đối soát</button>}
                                </div>
                              ) : p.is_synced_to_order ? (
                                "Đã đồng bộ"
                              ) : (
                                "Chưa đồng bộ"
                              )}
                            </div>
                            {!PRODUCT_MERCHANT_PORTAL && p.provider === "VNPAY_SANDBOX" && (
                              <button
                                type="button"
                                onClick={() =>
                                  void runAction(
                                    () =>
                                      commerceFetch(`/api/v1/merchant/payments/${p.id}/querydr`, {
                                        method: "POST",
                                        merchantToken,
                                      }),
                                    `Đã gửi truy vấn QueryDr cho ${p.provider_ref}`,
                                  )
                                }
                                className="rounded-lg border border-blue-300 bg-blue-50 px-2 py-1 text-[10px] font-bold text-blue-800 hover:bg-blue-100"
                              >
                                Truy vấn QueryDr
                              </button>
                            )}
                            {p.credential_scope === "SHARED_SANDBOX" && (
                              <>
                                {p.query_next_attempt_at && (
                                  <p>Truy vấn từ {new Date(p.query_next_attempt_at).toLocaleString("vi-VN")}</p>
                                )}
                                <button type="button" className="text-blue-800 underline"
                                  onClick={() => void runAction(async () => {
                                    const rows = await commerceFetch<NonNullable<typeof sharedHistory>["rows"]>(
                                      `/api/v1/merchant/payments/${p.id}/query-history`, { merchantToken },
                                    );
                                    setSharedHistory({ id: p.id, rows });
                                  }, "Đã tải lịch sử Query (demo)", p.id, [])}>
                                  Lịch sử Query
                                </button>
                                {sharedHistory?.id === p.id && (
                                  <ul>
                                    {sharedHistory.rows.map(row => (
                                      <li key={row.id}>{row.actor ?? "Chưa rõ"} · {row.provider_response_code ?? "Chưa có mã"}</li>
                                    ))}
                                    {!sharedHistory.rows.length && <li>Chưa có lượt truy vấn</li>}
                                  </ul>
                                )}
                              </>
                            )}
                            {(p.provider === "STRIPE_SANDBOX" || (!STRIPE_ONLY && p.provider === "ZALOPAY_SANDBOX")) &&
                              ["INITIATED", "UNKNOWN", "PENDING"].includes(p.status) && (
                              <button
                                type="button"
                                disabled={busyWrites.includes(p.id)}
                                onClick={() => void runAction(
                                  () => commerceFetch<{ status: string }>(`/api/v1/merchant/payments/${encodeURIComponent(p.id)}/observe`, {
                                    method: "POST", merchantToken,
                                  }),
                                  (result) => `Kết quả từ ${paymentProviderLabelVi(p.provider)}: ${paymentStatusLabelVi(result.status, p.provider, p.credential_scope)}.`,
                                  p.id, writeReads.payments,
                                  (message) => setPaymentFeedback(previous => ({ ...previous, [p.id]: message })),
                                  paymentCheckError,
                                )}
                                className="fs-quiet-link bg-white disabled:opacity-60"
                              >
                                {busyWrites.includes(p.id) ? "Đang kiểm tra…" : `Kiểm tra với ${paymentProviderLabelVi(p.provider)}`}
                              </button>
                            )}
                            <p role="status" className="max-w-60 text-xs text-slate-700">{paymentFeedback[p.id]}</p>
                          </td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {showPanel && tab === "refunds" && (
            <div className="space-y-4">
              <section className="space-y-2">
                <h2 className="text-sm font-extrabold">Yêu cầu hoàn tiền ({visible(statuses.refunds) ? refunds.length : "chưa rõ"})</h2>
                {statuses.refunds === "ready" && refunds.length === 0 &&
                  <p className="rounded-xl bg-white p-4 text-sm text-slate-600">Nguồn cửa hàng chưa ghi nhận yêu cầu hoàn tiền.</p>}
                {refunds.map((r) => (
                  <div
                    key={r.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-200 bg-white p-4 text-xs"
                  >
                    <div>
                      <p className="font-bold">
                        {r.id} · Yêu cầu hoàn {formatVnd(r.requested_amount_vnd)} ({r.status})
                      </p>
                      <p className="text-slate-600">Đơn {r.order_id} · Thanh toán {r.payment_id}</p>
                      <p className="text-slate-600">Lý do: {r.reason}</p>
                      {r.merchant_note && <p>Phản hồi: {r.merchant_note}</p>}
                      {!PRODUCT_MERCHANT_PORTAL && r.status === "REQUESTED" && <textarea
                        aria-label={"Phản hồi yêu cầu " + r.id} maxLength={500}
                        className="mt-2 w-full rounded-lg border p-2"
                        value={refundDraft[r.id] ?? r.merchant_note}
                        onChange={(event) => setRefundDraft((draft) => ({ ...draft, [r.id]: event.target.value }))}
                      />}
                    </div>
                    {!PRODUCT_MERCHANT_PORTAL && r.status === "REQUESTED" && (
                      <div className="flex gap-2">
                        <button
                          type="button"
                          disabled={busyWrites.includes(r.id)}
                          onClick={() =>
                            void runAction(
                              () =>
                                commerceFetch(`/api/v1/merchant/refunds/${r.id}/decision`, {
                                  method: "POST",
                                  merchantToken,
                                  body: JSON.stringify({ decision: "APPROVE", merchant_note: refundDraft[r.id]?.trim() || "" }),
                                }),
                              `Đã ghi nhận quyết định duyệt yêu cầu ${r.id}; xem kết quả trong thanh toán.`,
                              r.id,
                            )
                          }
                          className="rounded-lg bg-[#fe2c55] px-3 py-1.5 font-bold text-white"
                        >
                          Duyệt hoàn tiền
                        </button>
                        <button
                          type="button"
                          disabled={busyWrites.includes(r.id)}
                          onClick={() =>
                            void runAction(
                              () =>
                                commerceFetch(`/api/v1/merchant/refunds/${r.id}/decision`, {
                                  method: "POST",
                                  merchantToken,
                                  body: JSON.stringify({ decision: "REJECT", merchant_note: refundDraft[r.id]?.trim() || "" }),
                                }),
                              `Đã từ chối yêu cầu ${r.id}`,
                              r.id,
                            )
                          }
                          className="rounded-lg border border-slate-300 px-3 py-1.5 font-bold"
                        >
                          Từ chối
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </section>

              <section className="space-y-2">
                <h2 className="text-sm font-extrabold">Khiếu nại khách hàng ({visible(statuses.complaints) ? complaints.length : "chưa rõ"})</h2>
                {statuses.complaints === "ready" && complaints.length === 0 &&
                  <p className="rounded-xl bg-white p-4 text-sm text-slate-600">Nguồn cửa hàng chưa ghi nhận khiếu nại.</p>}
                {complaints.map((c) => (
                  <div
                    key={c.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-200 bg-white p-4 text-xs"
                  >
                    <div>
                      <p className="font-bold">
                        {c.id} · {c.category} · [{c.evidence_kind}] · {c.status}
                      </p>
                      <p className="text-slate-700">{c.description}</p>
                      {c.claimed_receipt_ref && (
                        <p className="text-[11px] text-amber-800">
                          Mã biên lai khách khai (chưa xác thực): {c.claimed_receipt_ref}
                        </p>
                      )}
                    </div>
                    <div className="space-y-2">
                      <p>Đơn {c.order_id}</p>
                      {c.merchant_response && <p>Phản hồi đã lưu: {c.merchant_response}</p>}
                      {c.status !== "RESOLVED" && c.status !== "CLOSED" && (
                        <form className="space-y-2" onSubmit={(event) => {
                          event.preventDefault();
                          const response = complaintDraft[c.id]?.trim();
                          if (!response) return;
                          const close = new FormData(event.currentTarget).has("resolve");
                          void runAction(() => commerceFetch("/api/v1/merchant/complaints/" + encodeURIComponent(c.id), {
                            method: "PATCH", merchantToken,
                            body: JSON.stringify({ status: close ? "RESOLVED" : c.status, merchant_response: response }),
                          }), "Đã lưu phản hồi cho " + c.id + ".", c.id, ["complaints", "overview"]);
                        }}>
                          <textarea required maxLength={2000} aria-label={"Phản hồi khiếu nại " + c.id}
                            className="w-full rounded-lg border p-2"
                            value={complaintDraft[c.id] ?? c.merchant_response}
                            onChange={(event) => setComplaintDraft((draft) => ({ ...draft, [c.id]: event.target.value }))} />
                          <label className="block"><input type="checkbox" name="resolve" /> Đánh dấu khiếu nại đã xử lý sau khi phản hồi</label>
                          <button type="submit" disabled={busyWrites.includes(c.id)}
                            className="rounded-lg bg-emerald-600 px-3 py-1.5 font-bold text-white disabled:opacity-50">
                            Lưu phản hồi
                          </button>
                        </form>
                      )}
                    </div>
                  </div>
                ))}
              </section>
            </div>
          )}

          {showPanel && tab === "vouchers" && (
            <div className="space-y-4">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void runAction(async () => {
                    await commerceFetch("/api/v1/merchant/vouchers", {
                      method: "POST",
                      merchantToken,
                      body: JSON.stringify({
                        code: vCode,
                        title: vTitle,
                        discount_type: "FIXED_VND",
                        discount_value: Number(vValue),
                        min_order_vnd: 100000,
                        usage_limit: 50,
                      }),
                    });
                    setVCode("");
                    setVTitle("");
                  }, "Đã tạo voucher mới!");
                }}
                className="grid gap-2.5 rounded-2xl border border-slate-200 bg-white p-4 sm:grid-cols-4"
              >
                <input
                  required
                  value={vCode}
                  onChange={(e) => setVCode(e.target.value)}
                  placeholder="Mã (VD: DEAL20K)"
                  className="rounded-xl border border-slate-300 px-3 py-2 text-xs"
                />
                <input
                  required
                  value={vTitle}
                  onChange={(e) => setVTitle(e.target.value)}
                  placeholder="Mô tả voucher"
                  className="rounded-xl border border-slate-300 px-3 py-2 text-xs"
                />
                <input
                  type="number"
                  required
                  value={vValue}
                  onChange={(e) => setVValue(e.target.value)}
                  placeholder="Giảm VND"
                  className="rounded-xl border border-slate-300 px-3 py-2 text-xs"
                />
                <button
                  type="submit"
                  className="rounded-xl bg-[#fe2c55] px-4 py-2 text-xs font-bold text-white"
                >
                  + Tạo Voucher
                </button>
              </form>

              <div className="space-y-2">
                {vouchers.map((v) => (
                  <div
                    key={v.id}
                    className="flex items-center justify-between rounded-2xl border border-slate-200 bg-white p-4 text-xs"
                  >
                    <div>
                      <p className="font-black text-slate-900">
                        {v.code} — {v.title}
                      </p>
                      <p className="text-slate-500">
                        Đơn tối thiểu: {formatVnd(v.min_order_vnd)} · Đã dùng: {v.used_count}/
                        {v.usage_limit}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {showPanel && tab === "live" && live && (
            <div className="space-y-4">
              <section className="fs-card grid gap-4 p-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)] sm:p-5" aria-label="Tổng quan phiên LIVE">
                <ProductThumbnail src={DEFAULT_LIVE_POSTER_URL} className="aspect-video w-full" />
                <div className="space-y-2 self-center">
                  <p className="text-sm font-bold text-[var(--fs-action)]">{liveStatusLabels[live.status] ?? "Phiên LIVE"}</p>
                  <h2 className="text-xl font-bold text-slate-900">{live.title}</h2>
                  <p className="fs-caption">{live.media_label_vi}</p>
                  <p className="text-sm text-slate-700">{live.products.length} sản phẩm · {live.session_orders_count} đơn trong phiên</p>
                  <Link href={`${process.env.NEXT_PUBLIC_FINSHOP_URL || ""}/live`} className="fs-quiet-link">Xem trang LIVE của khách</Link>
                </div>
              </section>
              <section aria-label="Sản phẩm trong phiên LIVE" className="fs-card space-y-3 p-4 sm:p-5">
                <h2 className="text-lg font-bold">Sản phẩm trong phiên</h2>
                {live.products.length === 0 && <p className="fs-caption">Phiên này chưa có sản phẩm.</p>}
                {live.products.map((lp) => (
                  <div
                    key={lp.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 p-3 text-xs"
                  >
                    <div className="flex min-w-0 flex-1 basis-52 items-center gap-3">
                      <ProductThumbnail src={lp.image_url} className="size-16 sm:size-20" />
                      <div className="space-y-0.5">
                        <h3 className="break-words text-sm font-bold">{lp.product_title}</h3>
                        <p className="text-slate-600">{lp.variant_title}</p>
                        <p className="text-slate-600"><strong className="text-[var(--fs-action)]">{formatVnd(lp.effective_price_vnd)}</strong>
                          {` · Giữ chỗ ${lp.flash_sale_reserved_qty} · Đã bán ${lp.flash_sale_sold_qty}`}
                          {lp.flash_sale_stock_limit !== null && `/${lp.flash_sale_stock_limit}`}</p>
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={lp.is_pinned || busyWrites.includes("live")}
                      onClick={() =>
                        void runAction(
                          () =>
                            commerceFetch(
                              `/api/v1/merchant/live/${live.id}/products/${lp.id}`,
                              {
                                method: "PATCH",
                                merchantToken,
                                body: JSON.stringify({ is_pinned: true }),
                              },
                            ),
                          `Đã ghim ${lp.product_title} lên phiên LIVE!`,
                        )
                      }
                      className="rounded-lg bg-[#fe2c55] px-3 py-1.5 font-bold text-white disabled:bg-slate-300"
                    >
                      {lp.is_pinned ? "Đang ghim" : busyWrites.includes("live") ? "Đang cập nhật…" : "Ghim lên LIVE"}
                    </button>
                  </div>
                ))}
              </section>
            </div>
          )}

          {showPanel && tab === "events" && (
            <div className="space-y-2 rounded-2xl border border-slate-200 bg-white p-4">
              <h2 className="text-sm font-extrabold">
                {PRODUCT_MERCHANT_PORTAL ? "Nhật ký nghiệp vụ" : "Nhật ký sự kiện nghiệp vụ & Outbox"} ({events.length})
              </h2>
              <div className="space-y-2">
                {events.map((ev) => (
                  <div key={ev.id} className="rounded-xl border border-slate-100 bg-slate-50 p-3 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-black text-slate-900">{ev.event_type}</span>
                      <div className="flex items-center gap-1.5">
                        {ev.failure_category && (
                          <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                            {ev.failure_category}
                          </span>
                        )}
                        <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-bold text-slate-600">
                          Outbox: {ev.outbox_status || "—"}
                        </span>
                      </div>
                    </div>
                    <p className="mt-1 font-mono text-[11px] text-slate-500">
                      event_id={ev.event_id} · order_id={ev.order_id || "—"} ·{" "}
                      {new Date(ev.occurred_at).toLocaleString("vi-VN")}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
