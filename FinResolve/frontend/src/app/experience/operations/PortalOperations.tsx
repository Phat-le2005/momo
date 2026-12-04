"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { OverviewPanel, type Overview } from "./views";
import css from "./platform.module.css";

type Readiness = "READY" | "UNAVAILABLE";
type Services = {
  observed_at: string;
  frontend: Readiness;
  backend: Readiness;
  commerce_readiness: Readiness;
  supervisor_healthy: boolean | null;
};
type Summary = { overview: Overview; services: Services };

export function PortalOperations() {
  const [days, setDays] = useState("7");
  const [refresh, setRefresh] = useState(0);
  const key = days + ":" + refresh;
  const [result, setResult] = useState<{ key: string; summary?: Summary }>();
  const current = result?.key === key ? result : undefined;

  useEffect(() => {
    const controller = new AbortController();

    async function load() {
      try {
        const response = await fetch("/api/v1/platform/summary?days=" + days, {
          cache: "no-store",
          signal: controller.signal,
        });
        if (response.status === 401) {
          const { pathname, search, hash } = window.location;
          window.location.replace("/login?" + new URLSearchParams({ next: pathname + search + hash }));
          return;
        }
        if (!response.ok) throw new Error("Summary unavailable");
        const summary: Summary = await response.json();
        if (!controller.signal.aborted) setResult({ key, summary });
      } catch {
        if (!controller.signal.aborted) setResult({ key });
      }
    }

    void load();
    return () => controller.abort();
  }, [days, key]);

  return (
    <div className={css.workspace}>
      <header className={css.pageHead}>
        <div>
          <h1>Quản trị hệ thống</h1>
          <p>Theo dõi hiệu quả xử lý hồ sơ và trạng thái dịch vụ.</p>
        </div>
        <Link className="fr-button" href="/experience">Về không gian vận hành</Link>
      </header>
      <div className={css.contentHead}>
        <h2>Tổng quan vận hành</h2>
        <label className={css.filter}>
          Khoảng thời gian
          <select value={days} onChange={(event) => setDays(event.target.value)}>
            <option value="1">Hôm nay</option>
            <option value="7">7 ngày gần nhất</option>
            <option value="30">30 ngày gần nhất</option>
          </select>
        </label>
      </div>
      {!current && <p role="status" className={css.empty}>Đang đọc dữ liệu…</p>}
      {current && !current.summary && (
        <div role="alert" className={css.notice}>
          <span>Chưa tải được số liệu vận hành.</span>
          <button className="fr-button" type="button" onClick={() => setRefresh(value => value + 1)}>
            Thử lại
          </button>
        </div>
      )}
      {current?.summary && (
        <OverviewPanel
          data={current.summary.overview}
          servicePanel={<PortalServices data={current.summary.services} />}
        />
      )}
    </div>
  );
}

function PortalServices({ data }: { data: Services }) {
  const checks = [
    ["Cổng FinResolve", data.frontend === "READY"],
    ["API FinResolve", data.backend === "READY"],
    ["FinShop", data.commerce_readiness === "READY"],
    ["Điều phối xử lý hồ sơ", data.supervisor_healthy],
  ] as const;

  return (
    <section className={css.panel} id="health">
      <h2>Sức khỏe hệ thống</h2>
      <dl className={css.statusList}>
        {checks.map(([name, ready]) => {
          const state = ready === null ? "Chưa xác định" : ready ? "Sẵn sàng" : "Chưa sẵn sàng";
          return <div key={name}><dt>{name}</dt><dd data-state={state}>{state}</dd></div>;
        })}
      </dl>
      <p className={css.note}>Kiểm tra lúc {new Date(data.observed_at).toLocaleString("vi-VN")}.</p>
    </section>
  );
}
