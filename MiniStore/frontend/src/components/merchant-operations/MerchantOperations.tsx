"use client";

import { useEffect, useRef, useState } from "react";
import { CommerceApiError, clearStoredMerchantToken, commerceFetch, type OrderDTO } from "@/lib/commerce-api";
import { formatVnd, orderStatusLabelVi } from "@/lib/commerce-utils";
import { MerchantOrderItems } from "./MerchantOrderItems";

type Item = { id: string; kind: string; state: string; version: number; anomaly_id?: string; can_acknowledge: boolean };
type Incident = {
  id: string; kind: string; state: string; order: string | null; observed_at: string; verification: string | null;
  case?: { id: string; state: string } | null;
  last_verification?: string | null;
  investigation_steps?: { kind: string; occurred_at: string }[];
  evidence?: { id: string; kind: string; observed_at: string }[];
  proposals?: { id: string; state: string; created_at: string }[];
  recovery?: { id: string; state: string; observed_at: string }[];
};
type Work = { counts_by_work_state: Record<string, number>; items: Item[]; has_more: boolean };
type Connection = { status: string; lease_expires_at: string; case_count: number; case_limit: number; can_acknowledge: boolean };
type Data = Work | Connection | Incident | Incident[];
type Snapshot = { data: Data; scope_revision: number; source_status: string; observed_at: string | null };
const root = "/api/v1/merchant";
const style = "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-semibold focus-visible:outline-2";
const labels: Record<string, string> = {
  NEW: "Mới tiếp nhận", OPEN: "Mới", ACKNOWLEDGED: "Đã tiếp nhận", DONE: "Đã xử lý",
  PROPOSED: "Đang chờ phê duyệt", UNKNOWN_OUTCOME: "Chưa xác định kết quả",
  WAITING_EVIDENCE: "Chờ bổ sung bằng chứng", WAITING_APPROVAL: "Chờ phê duyệt",
  STILL_INCONSISTENT: "Vẫn còn sai lệch",
  INSUFFICIENT_EVIDENCE: "Chưa đủ bằng chứng",
  SOURCE_UNAVAILABLE: "Nguồn chưa khả dụng",
  VERIFIED: "Đã kiểm chứng", VERIFIED_RECOVERY: "Đã kiểm chứng phục hồi",
  RECOVERED: "Đã phục hồi", OBSERVED: "Đã ghi nhận", ESCALATED: "Cần xem xét",
  PAYMENT_SUCCESS_ORDER_UNSYNCED: "Thanh toán đã ghi nhận, đơn chưa đồng bộ",
  PAYMENT_SYNC_MISMATCH: "Thanh toán đã ghi nhận, đơn chưa đồng bộ",
  ORDER_STALLED: "Đơn hàng chậm xử lý",
  MISSING_EVENT_DELIVERY: "Sự kiện chưa được chuyển",
  FINANCIAL_EVIDENCE_CONFLICT: "Dữ liệu thanh toán chưa khớp",
  LATE_PAYMENT_ON_CANCELLED_ORDER: "Thanh toán đến sau khi hủy đơn",
  COMMERCE_COHORT_DEGRADATION: "Tỷ lệ lỗi vận hành tăng",
  REFUND_ANOMALY: "Yêu cầu hoàn tiền cần đối chiếu",
  INVENTORY_INCONSISTENCY: "Tồn kho chưa khớp",
  OPERATIONS_REVIEW: "Việc vận hành cần xem xét", FULFILLMENT: "Theo dõi xử lý đơn",
  OBSERVED_FACT: "Dữ kiện từ nguồn", CLAIM: "Lời khai", REJECTED: "Đã từ chối",
  ORDER_SYNC: "Đồng bộ đơn", RESOLVED: "Đã xử lý hồ sơ",
  INVESTIGATION_STARTED: "Bắt đầu điều tra",
  TOOL_READ_COMPLETED: "Đã đọc bằng chứng",
  TOOL_READ_BATCH_COMPLETED: "Đã hoàn tất lượt đọc bằng chứng",
  AI_PLAN_GENERATED: "Đã lập kế hoạch xử lý",
  ADAPTIVE_TOOL_RESULT: "Đã đối chiếu dữ liệu nghiệp vụ",
  ADAPTIVE_INVESTIGATION_FINISHED: "Đã ghi kết quả điều phối",
  AUTONOMOUS_RECOVERY_PLANNED: "Đã lập đề xuất xử lý",
  COMMERCE_RECOVERY_POLICY_DENIED: "Chính sách đã chặn thực thi đề xuất",
  INVESTIGATION_COMPLETED: "Đã kết thúc lượt điều tra",
  INVESTIGATION_INTERRUPTED: "Lượt điều tra bị gián đoạn",
};
const label = (x: string | null | undefined) =>
  x && Object.hasOwn(labels, x) ? labels[x] : "Chưa có kết luận";
const date = (x: string | null | undefined) => x ? new Date(x).toLocaleString("vi-VN") : "Chưa có";
const segment = encodeURIComponent;

export function MerchantOperations({ summary = false, order, orderDetails, onOrder, onClose }: {
  summary?: boolean; order?: string; orderDetails?: OrderDTO; onOrder?: (id: string) => void; onClose?: () => void;
}) {
  const [view, setView] = useState<"work" | "incident" | "connection">("work");
  const [id, setId] = useState("");
  const [page, setPage] = useState(0);
  const [generation, setGeneration] = useState(0);
  const [result, setResult] = useState<{ path: string; generation: number; value: Snapshot } | null>(null);
  const [failure, setFailure] = useState<{ path: string; generation: number; text: string } | null>(null);
  const [pending, setPending] = useState<{ code: string; notice: string } | null>(null);
  const busy = useRef(false);
  const action = useRef<AbortController | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const path = id ? root + "/operations/incident/" + segment(id)
    : order ? root + "/orders/" + segment(order) + "/operations"
      : root + "/operations/" + (summary ? "summary" : view + (view === "work" ? "?offset=" + page * 20 : ""));
  const snapshot = result?.path === path ? result.value : null;
  const error = failure?.path === path && failure.generation === generation ? failure.text : null;
  const loading = !error && (result?.path !== path || result.generation !== generation);

  useEffect(() => {
    const controller = new AbortController();
    void commerceFetch<Snapshot>(path, { signal: controller.signal }).then((value) => {
      if (!controller.signal.aborted) {
        setResult({ path, generation, value });
        setFailure(null);
      }
    }).catch((err: unknown) => {
      if (controller.signal.aborted) return;
      if (err instanceof CommerceApiError && err.status === 401) clearStoredMerchantToken();
      else setFailure({ path, generation, text: err instanceof CommerceApiError && err.status === 409
        ? "Phạm vi kết nối đã thay đổi. Liên hệ quản trị để kiểm tra kết nối."
        : err instanceof CommerceApiError && err.status === 404
          ? "Chưa có kết nối hoặc hồ sơ khả dụng trong phạm vi cửa hàng."
          : "Chưa đọc được dữ liệu FinResolve. Bạn vẫn có thể tiếp tục công việc bán hàng." });
    });
    return () => controller.abort();
  }, [path, generation]);
  useEffect(() => () => action.current?.abort(), []);
  useEffect(() => { if (id || order) heading.current?.focus(); }, [id, order]);

  async function acknowledge(item: Item) {
    if (busy.current || !snapshot || loading || error || !item.can_acknowledge) return;
    busy.current = true;
    const controller = new AbortController();
    action.current = controller;
    setPending({ code: item.id, notice: "Đang tiếp nhận…" });
    try {
      await commerceFetch(root + "/operations/work/" + segment(item.id) + "/acknowledge", {
        method: "POST", signal: controller.signal,
        body: JSON.stringify({ expected_version: item.version, scope_revision: snapshot.scope_revision, idempotency_key: crypto.randomUUID() }),
      });
      if (!controller.signal.aborted) setPending({ code: "", notice: "Đã ghi nhận tiếp nhận công việc." });
    } catch (err) {
      if (controller.signal.aborted) return;
      if (err instanceof CommerceApiError && err.status === 401) clearStoredMerchantToken();
      setPending({ code: "", notice: "Hãy kiểm tra lại trạng thái công việc trước khi thao tác tiếp." });
    } finally {
      busy.current = false;
      if (!controller.signal.aborted) setGeneration(n => n + 1);
    }
  }

  const data = snapshot?.data;
  const work = data && "items" in data ? data : null;
  const incident = data && "verification" in data ? data : null;
  const connection = data && "lease_expires_at" in data ? data : null;
  const itemList = Array.isArray(data) ? data : null;

  return <section id={order ? "merchant-order-incident" : undefined} aria-label={order ? "Sự cố đơn hàng" : "Vận hành FinResolve"}
    className="fs-card space-y-4 p-4 sm:p-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 ref={heading} tabIndex={-1} className="text-lg font-bold">
        {id ? "Chi tiết sự cố" : order ? "Sự cố của đơn " + (orderDetails?.order_code ?? order) : summary ? "Vận hành FinResolve" : "Bàn làm việc FinResolve"}
      </h2>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={style} disabled={loading} onClick={() => setGeneration(n => n + 1)}>
          {loading ? "Đang cập nhật…" : "Cập nhật dữ liệu"}
        </button>
        {onClose && <button type="button" className="fs-quiet-link" onClick={onClose}>Đóng bảng sự cố</button>}
      </div>
    </div>
    {orderDetails && <section aria-label="Thông tin đơn hàng" className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-3 sm:p-4">
      <dl className="grid gap-3 text-sm sm:grid-cols-3">
        <div><dt className="fs-caption">Đơn hàng</dt><dd className="font-semibold">{orderDetails.order_code}</dd>
          <dd className="text-xs text-slate-600">{orderStatusLabelVi(orderDetails.status)} · {formatVnd(orderDetails.total_vnd)}</dd></div>
        <div><dt className="fs-caption">Người nhận</dt><dd className="break-words font-semibold">{orderDetails.recipient_name}</dd>
          <dd className="text-xs text-slate-600">{orderDetails.recipient_phone}</dd></div>
        <div><dt className="fs-caption">Mã khách hàng</dt><dd className="break-all font-semibold">{orderDetails.customer_id}</dd></div>
      </dl>
      <MerchantOrderItems items={orderDetails.items} />
    </section>}
    {!summary && !order && !id && <nav className="flex flex-wrap gap-2" aria-label="Phạm vi vận hành">
      {([["work", "Việc cần làm"], ["incident", "Sự cố"], ["connection", "Kết nối"]] as const).map(([key, text]) =>
        <button type="button" className={style} key={key} aria-current={view === key ? "page" : undefined}
          onClick={() => { setView(key); setPage(0); }}>{text}</button>)}
    </nav>}
    {id && <button type="button" className={style} onClick={() => setId("")}>Quay lại danh sách</button>}
    {error && <p role="alert" className="text-sm text-amber-900">{error}{snapshot && " Đang hiển thị lần đọc trước."}</p>}
    <p role="status" className="text-sm text-slate-600">
      {loading ? "Đang lấy dữ liệu mới nhất…" : snapshot ? <>
        {generation > 0 && !error && snapshot.source_status === "CURRENT" ? "Đã cập nhật. " : ""}
        Nguồn cập nhật {date(snapshot.observed_at)}{snapshot.source_status !== "CURRENT" && " · Nguồn chưa cập nhật"}
      </> : null}
    </p>
    {pending?.notice && <p role="status" className="text-sm">{pending.notice}</p>}
    {work && <>
      <p className="text-sm">Việc đang mở · {work.counts_by_work_state.OPEN ?? (snapshot?.source_status === "CURRENT" ? 0 : "—")}</p>
      {work.items.length === 0 && <p className="text-sm">{snapshot?.source_status === "CURRENT" ? "Chưa có việc trong danh sách này." : "Chưa có dữ liệu nguồn để kết luận."}</p>}
      {!summary && <ul className="divide-y divide-slate-200">{work.items.map(item =>
        <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
          <span>{label(item.kind)} · {label(item.state)}</span>
          <div className="flex flex-wrap gap-2">
            {item.anomaly_id && <button type="button" className={style} onClick={() => setId(item.anomaly_id ?? "")}>Xem sự cố</button>}
            {!error && item.can_acknowledge && <button type="button" className={style} disabled={loading || !!pending?.code} onClick={() => void acknowledge(item)}>Tiếp nhận</button>}
          </div>
        </li>)}</ul>}
      {!summary && <div className="flex gap-2">
        {page > 0 && <button type="button" className={style} onClick={() => setPage(n => n - 1)}>Trang trước</button>}
        {work.has_more && <button type="button" className={style} onClick={() => setPage(n => n + 1)}>Trang sau</button>}
      </div>}
    </>}
    {itemList && (itemList.length ? <ul className="divide-y divide-slate-200">{itemList.map(item =>
      <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
        <div><p className="font-semibold">{label(item.kind)}</p>
          <p className="fs-caption">{!order && item.order ? "Đơn " + item.order + " · " : ""}{date(item.observed_at)}</p></div>
        <button type="button" className={style} onClick={() => setId(item.id)}>Xem chi tiết</button>
      </li>)}</ul>
      : <p className="text-sm">{snapshot?.source_status === "CURRENT" ? "Chưa ghi nhận sự cố trong phạm vi này." : "Chưa có dữ liệu nguồn để kết luận."}</p>)}
    {incident && <div className="space-y-2 text-sm">
      <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
        <h3 className="text-base font-bold text-amber-950">{label(incident.kind)}</h3>
        <p className="mt-1 text-sm text-amber-950">{label(incident.state)} · {date(incident.observed_at)}</p>
      </div>
      {incident.order && onOrder && <button type="button" className={style} onClick={() => onOrder(incident.order!)}>Mở đơn {incident.order}</button>}
      <dl className="grid gap-2 rounded-xl bg-slate-50 p-3 sm:grid-cols-2">
        <div><dt className="fs-caption">Hồ sơ xử lý</dt><dd className="font-semibold">{incident.case ? label(incident.case.state) : "Chưa mở hồ sơ"}</dd></div>
        <div><dt className="fs-caption">Kết quả kiểm chứng</dt><dd className="font-semibold">{label(incident.verification)}</dd></div>
      </dl>
      {snapshot?.source_status !== "CURRENT" && incident.last_verification && (
        <p>Kết quả lần đọc trước · {label(incident.last_verification)}</p>
      )}
      {!!incident.investigation_steps?.length && <section aria-label="Diễn biến điều tra">
        <h4 className="font-semibold">Diễn biến điều tra</h4>
        <ol className="ml-4 list-disc space-y-1">
          {incident.investigation_steps.map((step, index) => (
            <li key={index}>{label(step.kind)} · {date(step.occurred_at)}</li>
          ))}
        </ol>
      </section>}
      <dl className="grid gap-3 pt-2 md:grid-cols-3">
        <div className="rounded-lg border border-slate-200 p-3"><dt className="font-semibold">Bằng chứng</dt>
          <dd className="mt-1 text-slate-600">{incident.evidence?.length ? incident.evidence.map(x => <p key={x.id}>{label(x.kind)} · {date(x.observed_at)}</p>) : "Chưa ghi nhận bằng chứng."}</dd></div>
        <div className="rounded-lg border border-slate-200 p-3"><dt className="font-semibold">Đề xuất</dt>
          <dd className="mt-1 text-slate-600">{incident.proposals?.length ? incident.proposals.map(x => <p key={x.id}>{label(x.state)} · {date(x.created_at)}</p>) : "Chưa có đề xuất xử lý."}</dd></div>
        <div className="rounded-lg border border-slate-200 p-3"><dt className="font-semibold">Theo dõi xử lý</dt>
          <dd className="mt-1 text-slate-600">{incident.recovery?.length ? incident.recovery.map(x => <p key={x.id}>{label(x.state)} · {date(x.observed_at)}</p>) : "Chưa ghi nhận bước xử lý."}</dd></div>
      </dl>
    </div>}
    {connection && <div className="space-y-1 text-sm">
      <p>Kết nối đã cấp · Đến {date(connection.lease_expires_at)}</p>
      <p>Hồ sơ · {connection.case_count}/{connection.case_limit}</p>
      <p>{connection.can_acknowledge ? "Có thể tiếp nhận việc đủ điều kiện." : "Chỉ xem hồ sơ đã ghi nhận."}</p>
      <p>Liên hệ quản trị để gia hạn hoặc ngắt kết nối.</p>
    </div>}
  </section>;
}
