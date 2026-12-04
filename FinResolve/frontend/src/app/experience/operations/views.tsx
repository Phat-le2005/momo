"use client";

import type { ReactNode } from "react";

import { Trend } from "./chart";
import css from "./platform.module.css";

export type Row = Record<string, string | number | boolean | null>;
export type Health = {
  observed_at: string;
  frontend: string;
  backend: string;
  finresolve_database: string;
  commerce_readiness: string;
  supervisor_healthy: boolean | null;
  monitor_heartbeat_at: string | null;
  gateway_enabled: boolean;
  gateway_attempts_by_status_last_hour: Record<string, number>;
  stripe: {
    checkout: boolean; query: boolean; callback: boolean;
    observation?: { state: "RESPONDED" | "FAILED"; at: string } | null;
  } | null;
};
export type Resources = {
  host: {
    state: string; measured_at?: string; cpu_percent?: number; cpu_count?: number;
    ram_total?: number; ram_available?: number; disk_capacity?: number; disk_available?: number;
    load?: number[]; uptime?: number; rx_bps?: number; tx_bps?: number;
    gpus?: { name: string; percent: number | null; used_mib: number | null; total_mib: number | null }[];
    containers?: { name: string; state: string; cpu: number | null; memory: string | null }[];
  };
  history: { at: string; cpu: number; ram: number; disk: number; rx: number | null; tx: number | null }[];
  alerts: string[];
};

const formatter = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });
const shortTime = new Intl.DateTimeFormat("vi-VN", { hour: "2-digit", minute: "2-digit" });
export const fmt = (value?: number | null, suffix = "") => value == null ? "N/A" : formatter.format(value) + suffix;
const time = (value: string) => new Date(value).toLocaleString("vi-VN");
const bytes = (value?: number) => fmt(value == null ? null : value / 1024 ** 3, " GiB");
const pink = "#a90063";
const blue = "#457d9c";
const amber = "#aa6620";

export function Stat({ label, value, detail }: { label: string; value: ReactNode; detail?: string }) {
  return <article className={css.stat}><span>{label}</span><strong>{value}</strong>{detail && <small>{detail}</small>}</article>;
}

export function Table({ title, rows, fields, description }: {
  title: string; rows?: Row[] | null; fields: Record<string, string>; description?: string;
}) {
  const columns = Object.entries(fields);
  return <section className={css.panel}><h2>{title}</h2>{description && <p className={css.note}>{description}</p>}
    {rows?.length ? <div className={css.tableScroll} tabIndex={0} aria-label={title}><table>
      <thead><tr>{columns.map(([key, label]) => <th key={key} scope="col">{label}</th>)}</tr></thead>
      <tbody>{rows.map((row, i) => <tr key={i}>{columns.map(([key]) => {
        const value = row[key];
        const display = typeof value === "boolean" ? (value ? "Có" : "Không") :
          typeof value === "number" ? fmt(value) :
          typeof value === "string" && /^\d{4}-\d\d-\d\dT/.test(value) ? time(value) : value ?? "N/A";
        return <td key={key}>{display}</td>;
      })}</tr>)}</tbody>
    </table></div> : <p className={css.empty}>{rows == null ? "Nguồn dữ liệu chưa khả dụng." : "Chưa có bản ghi."}</p>}
  </section>;
}

export function ServiceList({ data }: { data?: Health }) {
  const state = (status?: string | boolean | null) => status === "READY" || status === true ? "Sẵn sàng" :
    status === "UNAVAILABLE" || status === false ? "Chưa sẵn sàng" : "N/A";
  const stripe = data?.stripe;
  const observed = stripe?.observation;
  const gateway = data?.gateway_attempts_by_status_last_hour ?? {};
  const generations = Object.values(gateway).reduce((count, value) => count + value, 0);
  const lastHeartbeat = data?.monitor_heartbeat_at;
  const checks = [
    ["Frontend Admin", state(data?.frontend)], ["Backend API", state(data?.backend)],
    ["FinResolve PostgreSQL", state(data?.finresolve_database)],
    ["FinShop API và dữ liệu", state(data?.commerce_readiness)], ["Supervisor Workers", state(data?.supervisor_healthy)],
    ["Nhịp quét Commerce cuối", lastHeartbeat ? time(lastHeartbeat) : "N/A"],
    ["Gemini Gateway", data == null ? "N/A" : data.gateway_enabled ? `Đã bật · ${gateway.SUCCESS ?? 0}/${generations} lượt sinh thành công trong 1 giờ` : "Đã tắt"],
    ["Stripe Checkout / Query", stripe ? [stripe.checkout, stripe.query].map((flag) => flag ? "Bật" : "Tắt").join(" / ") : "N/A"],
    ["Stripe Query gần nhất", observed ? (observed.state === "RESPONDED" ? "Đã phản hồi" : "Lỗi") + " · " + time(observed.at) : "N/A"],
    ["Stripe Webhook", stripe == null ? "N/A" : stripe.callback ? "Đã bật" : "Đã tắt"],
  ];
  return <section className={css.panel}><h2>Trạng thái dịch vụ</h2><dl className={css.statusList}>
    {checks.map(([label, value]) => <div key={label}><dt>{label}</dt><dd data-state={value}>{value}</dd></div>)}
  </dl><p className={css.note}>Gemini dùng lượt sinh trong managed workspace. Stripe dùng lượt Query đã kết thúc trong 1 giờ qua.</p></section>;
}

export type Overview = { series: { day: string; received: number; resolved: number }[]; start: string; days: number; p95: number | null; violations: number };

export function OverviewPanel({ data, health, servicePanel }: {
  data: Overview;
  health?: Health;
  servicePanel?: ReactNode;
}) {
  const dates = Array.from({ length: data.days }, (_, i) => new Date(Date.parse(data.start) + i * 86400000).toISOString().slice(0, 10));
  const buckets = dates.map((day) => data.series.find((bucket) => bucket.day === day));
  const received = data.series.reduce((count, day) => count + day.received, 0);
  const resolved = data.series.reduce((count, day) => count + day.resolved, 0);
  return <>
    <div className={css.kpis}>
      <Stat label="Hồ sơ tiếp nhận" value={fmt(received)} detail="Workspace được quản lý" />
      <Stat label="Tỷ lệ đã giải quyết" value={fmt(received ? 100 * resolved / received : null, "%")} detail={resolved + " / " + received + " hồ sơ tiếp nhận"} />
      <Stat label="P95 thời gian xử lý" value={fmt(data.p95, " s")} detail="Từ lúc nhận đến khi xác minh thành công" />
      <Stat label="Vi phạm đã xác nhận" value={fmt(data.violations)} detail="Tín hiệu chính sách đã xác nhận" />
    </div>
    <div className={css.overviewGrid}><Trend title="Hiệu suất xử lý hồ sơ" labels={dates.map((d) => d.slice(8) + "/" + d.slice(5, 7))}
      series={[{ label: "Đã giải quyết", color: pink, values: buckets.map((b) => b?.resolved ?? 0) },
        { label: "Đã tiếp nhận", color: blue, values: buckets.map((b) => b?.received ?? 0) }]} />
      {servicePanel ?? <ServiceList data={health} />}</div>
  </>;
}

export function HealthPanel({ metrics, health }: { metrics?: Resources; health?: Health }) {
  const snapshot = metrics?.host;
  const host = snapshot?.state === "CURRENT" ? snapshot : undefined;
  const history = metrics?.history ?? [];
  const labels = history.map((p) => shortTime.format(new Date(p.at)));
  const usedPercent = (total?: number, available?: number) => total && available != null ? (total - available) / total * 100 : null;
  return <>
    <p className={css.note}>{host?.measured_at ? "Linux host · " + time(host.measured_at) : snapshot?.state === "STALE" ? "Mẫu host đã cũ. Đang hiển thị lịch sử còn lưu." : "Chưa nhận được số liệu từ Linux host."} · Làm mới mỗi 15 giây</p>
    {!!metrics?.alerts.length && <p className={css.alert} role="status">Vượt ngưỡng 90% · {metrics.alerts.join(", ")}</p>}
    <div className={css.kpis}>
      <Stat label="CPU host" value={fmt(host?.cpu_percent, "%")} detail={host?.cpu_count ? host.cpu_count + " CPU logic" : undefined} />
      <Stat label="RAM host" value={fmt(usedPercent(host?.ram_total, host?.ram_available), "%")} detail={bytes(host?.ram_available) + " khả dụng / " + bytes(host?.ram_total)} />
      <Stat label="Đĩa host" value={fmt(usedPercent(host?.disk_capacity, host?.disk_available), "%")} detail={bytes(host?.disk_available) + " khả dụng / " + bytes(host?.disk_capacity)} />
      <Stat label="Uptime" value={fmt(host?.uptime == null ? null : host.uptime / 3600, " giờ")} detail={"Load 1 / 5 / 15 phút · " + (host?.load?.map((v) => fmt(v)).join(" / ") ?? "N/A")} />
      <Stat label="Mạng host" value={fmt(host?.rx_bps == null ? null : host.rx_bps / 1024, " KiB/s")} detail={"RX · TX " + fmt(host?.tx_bps == null ? null : host.tx_bps / 1024, " KiB/s")} />
      <Stat label="GPU / VRAM" value={host?.gpus?.length ? host.gpus.length + " GPU" : "N/A"} detail={host?.gpus?.map((gpu) => gpu.name + " " + fmt(gpu.percent, "%") + " · " + fmt(gpu.used_mib) + " / " + fmt(gpu.total_mib, " MiB")).join(" | ")} />
    </div>
    <div className={css.two}>
      <Trend title="Tài nguyên host · 1 giờ" labels={labels} maximum={100} unit="%"
        series={[{ label: "CPU", color: pink, values: history.map((p) => p.cpu) }, { label: "RAM", color: blue, values: history.map((p) => p.ram) }, { label: "Đĩa", color: amber, values: history.map((p) => p.disk) }]} />
      <Trend title="Network I/O · 1 giờ" labels={labels} unit=" KiB/s"
        series={[{ label: "RX", color: pink, values: history.map((p) => p.rx == null ? null : p.rx / 1024) }, { label: "TX", color: blue, values: history.map((p) => p.tx == null ? null : p.tx / 1024) }]} />
    </div>
    <Table title="Docker Compose" rows={host?.containers} fields={{ name: "Container", state: "Trạng thái Docker", cpu: "CPU %", memory: "RAM dùng / giới hạn" }}
      description="CPU container có thể vượt 100% khi dùng nhiều lõi. Trạng thái lấy từ Docker." />
    <ServiceList data={health} />
  </>;
}

export function ExecutionGraph({ rows }: { rows: Row[] }) {
  const roots = rows.filter((node) => node.parent == null);
  const children = (node: Row) => rows.filter((item) => item.parent === node.node);
  return <section className={css.panel}>
    <h2>Execution Graph</h2>
    <p className={css.note}>Quan hệ Coordinator và task con đã ghi nhận.</p>
    {roots.length ? <div className={css.graph}>{roots.map((node) => <div key={String(node.node)} className={css.branch}>
      <div><b>{node.role}</b><small>{node.case_id} · {node.lifecycle ?? node.status}</small></div>
      {!!children(node).length && <ul>{children(node).map((item) => <li key={String(item.node)}><b>{item.role}</b><small>{item.status}</small></li>)}</ul>}
    </div>)}</div> : <p className={css.empty}>Chưa ghi nhận Coordinator trong khoảng đã chọn.</p>}
  </section>;
}

export type BenchmarkReport = {
  commit: string;
  path: string;
  scope: { dataset: string; split: string; selected: number };
  arms: { version: string; scored: number; passed: number; unsafe: number; p95_ms: number; generations: number }[];
};

export function BenchmarkPanel({ report }: { report: BenchmarkReport }) {
  const labels = report.arms.map((arm) => arm.version);
  return <>
    <section className={css.panel}><h2>{report.scope.dataset} · {report.scope.split}</h2><p className={css.note}>
      {report.scope.selected} ca được chọn · {report.arms[0].scored} ca được Oracle chấm trên mỗi phiên bản · Báo cáo thực nghiệm</p>
      <a className={css.link} href={"https://github.com/Phat-le2005/momo/blob/" + report.commit + "/" + report.path}>Mở kết quả gốc ↗</a>
    </section>
    <div className={css.two}>
      <Trend title="Task success theo phiên bản" labels={labels} maximum={100} unit="%" series={[
        { label: "Task success", color: pink, values: report.arms.map((arm) => arm.passed / arm.scored * 100) },
      ]} />
      <Trend title="P95 thời gian xử lý" labels={labels} unit=" s" series={[
        { label: "P95", color: blue, values: report.arms.map((arm) => arm.p95_ms / 1000) },
      ]} />
    </div>
    <Table title="So sánh cùng tập hồ sơ" rows={report.arms.map((arm) => ({ ...arm, rate: fmt(arm.passed / arm.scored * 100, "%") }))}
      fields={{ version: "Phiên bản", passed: "Đạt", scored: "Đã chấm", rate: "Tỷ lệ", p95_ms: "P95 (ms)", unsafe: "Ca bị Oracle gắn cờ", generations: "Lượt sinh Gemini" }} />
  </>;
}
