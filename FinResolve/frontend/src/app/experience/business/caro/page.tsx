"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { type FormEvent, Suspense, useEffect, useRef, useState } from "react";
import {
  acknowledgeMerchantWork,
  getMerchantOperations,
  importSettlement,
  type MerchantWork,
} from "@/lib/experience-api";
import { ApiError } from "@/lib/api";
import { useExperienceSession } from "@/providers/ExperienceSessionProvider";

const labels: Record<string, string> = {
  OPEN: "Cần xử lý",
  ACKNOWLEDGED: "Đã tiếp nhận",
  DONE: "Đã hoàn thành",
  DISCREPANCY: "Có chênh lệch",
  MATCHED_WITHIN_IMPORTED_SCOPE: "Khớp trong phạm vi chứng từ nhập",
  UNKNOWN: "Chưa đủ bằng chứng",
  OBSERVED: "Đã quan sát",
  MONITORING_LOW_VOLUME: "Đang theo dõi · mẫu nhỏ",
};
const currency = new Intl.NumberFormat("vi-VN", { style: "currency", currency: "VND" });
const percent = new Intl.NumberFormat("vi-VN", { style: "percent", maximumFractionDigits: 2 });
const display = (number: number | null | undefined, format: Intl.NumberFormat) =>
  number == null ? "Chưa xác định" : format.format(number);
const fieldStyle = "block w-full rounded border p-2";

const sections = [
  ["work", "Việc cần xử lý"],
  ["health", "Tình hình vận hành"],
  ["settlements", "Đối soát quyết toán"],
] as const;

export default function MerchantOperationsPage() {
  return <Suspense fallback={<p role="status">Đang mở dữ liệu MiniStore…</p>}><ScopedMerchantOperations /></Suspense>;
}

function ScopedMerchantOperations() {
  const { sessionToken, worldEpoch, isReadOnlyPreview } = useExperienceSession();
  const view = useSearchParams().get("view");
  return <MerchantOperations key={JSON.stringify([sessionToken, worldEpoch, isReadOnlyPreview])}
    sessionToken={sessionToken} isReadOnlyPreview={isReadOnlyPreview} view={view} />;
}

function MerchantOperations({ sessionToken, isReadOnlyPreview, view }: {
  sessionToken: string | null; isReadOnlyPreview: boolean; view: string | null;
}) {
  const isSingle = sections.some(([key]) => key === view);
  const [data, setData] = useState<Awaited<ReturnType<typeof getMerchantOperations>>>();
  const [readError, setReadError] = useState("");
  const [notice, setNotice] = useState("");
  const [canRefresh, setCanRefresh] = useState(true);
  const pendingRef = useRef(false);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const [pending, setPending] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    if (!sessionToken) return;
    const controller = new AbortController();
    getMerchantOperations(sessionToken, controller.signal, offset).then((value) => {
      if (!controller.signal.aborted) { setData(value); setReadError(""); }
    }).catch((err: unknown) => {
      if (controller.signal.aborted) return;
      const code = err instanceof ApiError ? err.status : null;
      if (code === 401 || code === 403 || code === 404) setData(undefined);
      setCanRefresh(code !== 403 && code !== 404);
      setReadError(code === 404 ? "CARO chưa được bật cho phiên này. Quay lại Quản lý kinh doanh."
        : code === 403 ? "Cần phiên điều khiển MiniStore được cấp quyền để xem công việc."
        : code === 401 ? "Phiên đã hết hạn. Mở lại phiên làm việc hợp lệ."
        : "Chưa đọc lại được dữ liệu vận hành. Hãy thử tải lại.");
    });
    return () => controller.abort();
  }, [sessionToken, refresh, offset]);

  async function acknowledge(item: MerchantWork) {
    if (!sessionToken || isReadOnlyPreview || pendingRef.current || item.state !== "OPEN") return;
    pendingRef.current = true;
    setPending(true);
    setNotice("");
    try {
      await acknowledgeMerchantWork(sessionToken, item);
      if (mounted.current) {
        setNotice("Đã tiếp nhận công việc. Kết quả nghiệp vụ sẽ cập nhật khi có bằng chứng.");
        setRefresh((value) => value + 1);
      }
    } catch (err) {
      if (!mounted.current) return;
      setNotice(err instanceof ApiError && err.status === 409
        ? "Công việc đã thay đổi. Đang tải trạng thái mới để bạn kiểm tra."
        : "Chưa xác nhận được kết quả tiếp nhận. Đang đọc lại từ nguồn.");
      setRefresh((value) => value + 1);
    } finally {
      pendingRef.current = false;
      if (mounted.current) setPending(false);
    }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!sessionToken || isReadOnlyPreview || pendingRef.current) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const file = fields.get("file");
    if (!(file instanceof File) || file.size === 0 || file.size > 65536) {
      setNotice("Chọn tệp CSV có dung lượng từ 1 đến 65.536 byte.");
      return;
    }
    const start = String(fields.get("period_start") ?? "");
    const end = String(fields.get("period_end") ?? "");
    if (!start || !end || start > end) {
      setNotice("Kiểm tra ngày bắt đầu và ngày kết thúc kỳ đối soát.");
      return;
    }
    pendingRef.current = true;
    setPending(true);
    try {
      await importSettlement(sessionToken, {
        statement_ref: fields.get("statement_ref"), batch_ref: fields.get("batch_ref"),
        source_kind: fields.get("source_kind"), declared_complete: fields.has("declared_complete"),
        period_start: fields.get("period_start"), period_end: fields.get("period_end"),
        replaces: fields.get("replaces") || null, csv_text: await file.text(),
      });
      if (mounted.current) {
        form.reset();
        setNotice("Đã tiếp nhận chứng từ để đối chiếu trong phạm vi nhập.");
        setRefresh((value) => value + 1);
      }
    } catch (err) {
      if (mounted.current) {
        setNotice(err instanceof ApiError && err.status < 500
          ? "Chứng từ bị từ chối. Kiểm tra định dạng, kỳ đối soát và quyền điều khiển."
          : "Chưa xác định kết quả nhập. Đọc lại danh sách chứng từ trước khi gửi lại.");
        setRefresh((value) => value + 1);
      }
    } finally {
      pendingRef.current = false;
      if (mounted.current) setPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <Link href="/experience/business" className="fr-link text-sm">← Giao dịch &amp; đối soát</Link>
      <header className="fr-page-header"><h1>Công việc và đối soát</h1></header>
      <nav aria-label="Khung nhìn MiniStore" className="fr-section-links">
        <Link href="/experience/business/caro" aria-current={!isSingle ? "page" : undefined}>Tất cả</Link>
        {sections.map(([key,label]) => <Link key={key} href={"/experience/business/caro?view=" + key}
          aria-current={view === key ? "page" : undefined}>{label}</Link>)}
      </nav>
      {notice && <p role="status" className="rounded-lg bg-slate-100 p-3">{notice}</p>}
      {readError && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">
        {readError} {data && "Đang hiển thị dữ liệu của lần đọc trước."}
      </p>}
      {canRefresh && sessionToken && <button type="button" disabled={pending}
        className="text-sm font-semibold text-[#A50064]" onClick={() => setRefresh((value) => value + 1)}>
        Tải lại công việc và đối soát
      </button>}
      {!data && !readError && <p role="status">Đang tải dữ liệu vận hành</p>}
      {data && (
        <>
          <section hidden={isSingle && view !== "work"} className="fr-panel fr-panel-pad space-y-3" aria-labelledby="caro-work">
            <h2 id="caro-work" className="text-lg font-semibold">Việc cần xử lý</h2>
            {!data.work.items.length && <p>Chưa có công việc trong phạm vi đang xem.</p>}
            {data.work.items.map((item) => (
              <article key={item.id} className="flex flex-wrap items-center justify-between gap-3 border-t pt-3">
                <div>
                  <p className="font-medium">{item.instruction}</p>
                  <p className="text-sm text-slate-600">{item.target_ref} · {labels[item.state] ?? item.state}</p>
                  <p className="text-sm text-slate-600">Kết quả nghiệp vụ {item.business_outcome ?? "chưa được kiểm chứng"}</p>
                </div>
                <div className="flex gap-3">
                  {item.anomaly_id && <Link href={"/experience/incidents/" + encodeURIComponent(item.anomaly_id)} className="text-sm text-[#A50064]">Xem sự cố</Link>}
                  {!isReadOnlyPreview && item.state === "OPEN" && <button disabled={pending || !!readError} onClick={() => void acknowledge(item)} className="rounded-lg border px-3 py-1 text-sm">Tiếp nhận</button>}
                </div>
              </article>
            ))}
            <div className="flex gap-3">
              {offset > 0 && <button onClick={() => setOffset(offset - 25)} className="text-sm text-[#A50064]">Trang trước</button>}
              {data.work.has_more && <button onClick={() => setOffset(offset + 25)} className="text-sm text-[#A50064]">Trang sau</button>}
            </div>
          </section>
          <section hidden={isSingle && view !== "health"} className="fr-panel fr-panel-pad space-y-3" aria-labelledby="caro-health">
            <h2 id="caro-health" className="text-lg font-semibold">Tình hình vận hành</h2>
            <p>{labels[data.health.status] ?? data.health.status} · {data.health.coverage === "COMPLETE" ? "Đã quét toàn phạm vi" : "Nguồn chưa đủ độ phủ"}</p>
            <dl className="grid gap-3 sm:grid-cols-3">
              <div><dt>Tỷ lệ thanh toán thất bại</dt><dd>{display(data.health.payment_failure_rate, percent)}</dd></div>
              <div><dt>Tỷ lệ thanh toán đã hoàn</dt><dd>{display(data.health.refund_payment_rate, percent)}</dd></div>
              <div><dt>Đơn chậm đồng bộ</dt><dd>{data.health.aged_unsynced_orders_or_payments ?? "Chưa xác định"}</dd></div>
            </dl>
            {data.health.window && (
              <dl className="grid gap-3 rounded border p-3 sm:grid-cols-3" aria-label="Cửa sổ nghiệp vụ">
                <div><dt>Khung quan sát</dt><dd>{data.health.window.end ? new Date(data.health.window.end).toLocaleString("vi-VN") : "Chưa xác định"}</dd></div>
                <div><dt>Tỷ lệ thất bại trong khung</dt><dd>{display(data.health.window.payment_failure_rate, percent)}</dd></div>
                <div><dt>Tỷ lệ hoàn của nhóm thanh toán</dt><dd>{display(data.health.window.refund_payment_rate, percent)}</dd></div>
              </dl>
            )}
            {data.health.impact && (
              <dl className="grid gap-3 sm:grid-cols-3" aria-label="Ảnh hưởng đã ghi nhận">
                <div><dt>Đơn bị ảnh hưởng</dt><dd>{data.health.impact.unique_affected_orders}</dd></div>
                <div><dt>Thanh toán bị ảnh hưởng</dt><dd>{data.health.impact.unique_affected_payments}</dd></div>
                <div><dt>Đơn đã xác minh đồng bộ qua lệnh</dt><dd>{data.health.impact.unique_command_verified_orders}</dd></div>
              </dl>
            )}
            {data.health.correlation_candidates?.map((group) => (
              <div key={group.batch_id ?? `${group.level}:${group.order_refs.join(",")}`} className="rounded border p-3">
                <p className="font-medium">{group.member_count} đơn {group.level === "OBSERVED_SHARED_DELIVERY_FAILURE" ? "cùng gặp lỗi chuyển sự kiện" : "có dấu vết chung"}</p>
                {group.members ? (
                  <>
                    <p className="text-sm text-slate-600">
                      {group.delivery_status === "CONFIRMED" ? "Đã xác minh lỗi chuyển sự kiện" : "Đang đối chiếu lỗi chuyển sự kiện"}
                      {" · "}{group.status === "RESOLVED" ? "Đã xác minh từng đơn" : `Còn ${group.unresolved_count} đơn cần kiểm tra`}
                    </p>
                    <ul className="mt-2 text-sm">{group.members.map((member) => (
                      <li key={member.order_ref}>{member.order_ref} · {({ VERIFIED: "Đã xác minh", REVIEW: "Cần xem xét", UNKNOWN: "Chưa có kết quả" })[member.state]}</li>
                    ))}</ul>
                  </>
                ) : <p className="text-sm text-slate-600">Cần xác minh nguyên nhân · {group.order_refs.join(", ")}</p>}
              </div>
            ))}
          </section>
          <section hidden={isSingle && view !== "settlements"} className="fr-panel fr-panel-pad space-y-3" aria-labelledby="caro-settlements">
            <h2 id="caro-settlements" className="text-lg font-semibold">Đối soát quyết toán</h2>
            <details className="rounded-lg border border-slate-300 p-3">
              <summary className="cursor-pointer text-sm font-semibold">Nhập chứng từ CSV</summary>
              <form onSubmit={(event) => void upload(event)} className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
              <label>Mã chứng từ <input required name="statement_ref" maxLength={64} className={fieldStyle} /></label>
              <label>Mã đợt <input required name="batch_ref" maxLength={64} className={fieldStyle} /></label>
              <label>Bắt đầu kỳ <input required name="period_start" placeholder="2026-12-01T00:00:00+07:00" className={fieldStyle} /></label>
              <label>Kết thúc kỳ <input required name="period_end" placeholder="2026-12-02T00:00:00+07:00" className={fieldStyle} /></label>
              <label>Nguồn <select name="source_kind" className={fieldStyle}>
                <option value="MERCHANT_IMPORTED_PROVIDER_REPORT">Chứng từ đối tác nhập thủ công</option>
                <option value="MERCHANT_IMPORTED_BANK_STATEMENT">Khoản ghi có nhập thủ công</option>
                <option value="SYNTHETIC_FIXTURE">Dữ liệu kiểm thử</option>
              </select></label>
              <label>Mã chứng từ được thay thế <input name="replaces" maxLength={64} className={fieldStyle} /></label>
              <label>Tệp CSV <input required type="file" name="file" accept=".csv,text/csv" /></label>
              <label><input name="declared_complete" type="checkbox" /> Chứng từ khai báo đủ dữ liệu</label>
              <button disabled={pending} className="rounded-lg bg-[#A50064] px-4 py-2 font-medium text-white" type="submit">Nhập chứng từ</button>
              </form>
            </details>
            {data.settlements.items.map((statement) => (
              <article key={statement.ref} className="space-y-1 border-t pt-3 text-sm">
                <p className="font-medium">{statement.batch} · {statement.ref} · {labels[statement.comparison.status] ?? statement.comparison.status}</p>
                <p>Nguồn {statement.trust === "SYNTHETIC" ? "dữ liệu kiểm thử" : "chứng từ do người bán nhập"}</p>
                <p>Dự kiến {display(statement.comparison.expected_net_minor, currency)} · Đối tác báo {display(statement.comparison.reported_payout_minor, currency)} · Ghi có {display(statement.comparison.imported_credit_minor, currency)}</p>
                <p>Chênh lệch đối tác {display(statement.comparison.provider_delta_minor, currency)} · Chênh lệch ghi có {display(statement.comparison.bank_delta_minor, currency)}</p>
              </article>
            ))}
          </section>
        </>
      )}
    </div>
  );
}
