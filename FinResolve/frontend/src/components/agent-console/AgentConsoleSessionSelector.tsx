"use client";

import type { ConsoleSessionSource } from "@/lib/agent-console-session";
import s from "./AgentConsoleSessionSelector.module.css";

export function AgentConsoleSessionSelector({ source, onChange, empty }: {
  source: ConsoleSessionSource;
  onChange: (source: ConsoleSessionSource) => void;
  empty: boolean;
}) {
  return <section className={s.panel} aria-label="Phiên đang quan sát">
    <label>Nguồn nhật ký
      <select aria-label="Nguồn nhật ký" value={source}
        onChange={event => onChange(event.target.value as ConsoleSessionSource)}>
        <option value="mission-control">Mission Control / Cases</option>
        <option value="guardian">Guardian / Experience</option>
      </select>
    </label>
    <p>{empty
      ? "Chưa có lượt chạy trong nguồn này. Mở đúng không gian, chạy một tình huống rồi quay lại trong cùng tab. "
      : "Nhật ký được đọc từ phiên tương ứng với nguồn đã chọn. "}
      {source === "guardian"
        ? <a href="/experience/guardian">Mở Guardian</a>
        : <a href="/demo">Mở Mission Control</a>}
    </p>
  </section>;
}
