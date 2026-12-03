"use client";

import { useEffect, useState } from "react";

type Status = {
  observed_at: string;
  host: { state: string; measured_at?: string; cpu_percent?: number; ram_total?: number; ram_available?: number; disk_capacity?: number; disk_available?: number };
  finresolve_database: string;
  commerce_readiness: string;
  supervisor_healthy: boolean;
  supervisor_queue: number;
  supervisor_heartbeat_at: string | null;
  monitor_heartbeat_at: string | null;
  gateway_attempts_by_status_last_hour: Record<string, number>;
};

const date = (v?: string | null) => v ? new Date(v).toLocaleString("vi-VN") : "Chưa ghi nhận";
const gib = (v?: number) => v == null ? "—" : (v / 1024 ** 3).toFixed(1) + " GiB";

export default function PlatformOperations() {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const ctrl = new AbortController();
    void fetch("/api/v1/platform/status", { signal: ctrl.signal, cache: "no-store" })
      .then((response) => {
        if (!response.ok) throw new Error("Status unavailable");
        return response.json() as Promise<Status>;
      }).then((value) => {
        if (!ctrl.signal.aborted) { setStatus(value); setError(false); }
      }).catch(() => { if (!ctrl.signal.aborted) setError(true); });
    return () => ctrl.abort();
  }, [refresh]);

  return <main className="mx-auto min-h-screen max-w-5xl space-y-6 px-4 py-8 sm:px-8">
    <header className="flex flex-wrap items-end justify-between gap-3 border-b border-slate-200 pb-4">
      <div>
        <h1 className="text-2xl font-bold text-slate-950">Vận hành hệ thống</h1>
        <p className="text-sm text-slate-600">Dành cho quản trị nền tảng · Chỉ đọc</p>
      </div>
      <button type="button" className="rounded-lg border bg-white px-4 py-2 text-sm font-semibold" onClick={() => setRefresh(n => n + 1)}>Đọc lại trạng thái</button>
    </header>
    {error && <p role="alert" className="text-rose-800">Chưa đọc được trạng thái hệ thống.{status && " Đang hiển thị lần đọc trước."}</p>}
    {!error && !status && <p role="status">Đang đọc trạng thái…</p>}
    {status && <div className="grid gap-4 md:grid-cols-2">
      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <h2 className="font-semibold">Tài nguyên máy chủ</h2>
        <p className="my-2 text-sm text-slate-600">{status.host.state === "UNAVAILABLE" ? "Chưa có số liệu máy chủ." : "Linux host · " + date(status.host.measured_at)}
          {status.host.state === "STALE" && " · Dữ liệu đã cũ"}</p>
        <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-2 text-sm">
          <dt>CPU đã dùng</dt><dd>{status.host.cpu_percent == null ? "—" : status.host.cpu_percent + "%"}</dd>
          <dt>RAM khả dụng / tổng</dt><dd>{gib(status.host.ram_available)} / {gib(status.host.ram_total)}</dd>
          <dt>Ổ đĩa khả dụng / tổng</dt><dd>{gib(status.host.disk_available)} / {gib(status.host.disk_capacity)}</dd>
          <dt>GPU</dt><dd>Chưa xác minh</dd>
        </dl>
      </section>
      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <h2 className="font-semibold">Dịch vụ và hàng đợi</h2>
        <dl className="mt-3 grid grid-cols-[minmax(0,1fr)_auto] gap-2 text-sm">
          <dt>FinResolve PostgreSQL</dt><dd>{status.finresolve_database === "READY" ? "Sẵn sàng" : "Chưa sẵn sàng"}</dd>
          <dt>Commerce API và dữ liệu</dt><dd>{status.commerce_readiness === "READY" ? "Sẵn sàng" : "Chưa khả dụng"}</dd>
          <dt>Supervisor</dt><dd>{status.supervisor_healthy ? "Đang hoạt động" : "Chưa sẵn sàng"}</dd>
          <dt>Việc đang chờ</dt><dd>{status.supervisor_queue ?? "—"}</dd>
          <dt>Nhịp Supervisor</dt><dd>{date(status.supervisor_heartbeat_at)}</dd>
          <dt>Nhịp Monitor</dt><dd>{date(status.monitor_heartbeat_at)}</dd>
        </dl>
      </section>
      <section className="rounded-xl border border-slate-200 bg-white p-4 md:col-span-2">
        <h2 className="font-semibold">Cổng mô hình trong một giờ qua</h2>
        <p className="mt-2 text-sm">Lượt gọi đã ghi nhận · {Object.values(status.gateway_attempts_by_status_last_hour).reduce((a, b) => a + b, 0)}</p>
        {Object.entries(status.gateway_attempts_by_status_last_hour).length > 0 && (
          <dl className="my-2 grid grid-cols-[minmax(0,1fr)_auto] gap-2 text-sm">
            {Object.entries(status.gateway_attempts_by_status_last_hour).map(([kind, count]) => (
              <div key={kind} className="contents"><dt>Trạng thái {kind}</dt><dd>{count}</dd></div>
            ))}
          </dl>
        )}
        <p className="text-sm text-slate-600">Chưa có số liệu chi phí kiểm chứng cho thời gian này.</p>
      </section>
    </div>}
  </main>;
}
