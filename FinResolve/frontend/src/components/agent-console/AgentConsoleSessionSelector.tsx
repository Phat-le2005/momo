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
      ? "Phiên này chưa có lượt chạy. Mở Mission Control, chạy một thử thách rồi quay lại Console trong cùng tab. "
      : "Chọn phiên đã chạy tình huống. Mỗi tab hoặc trình duyệt có thể có phiên riêng. "}
      <a href="/demo">Mở Mission Control</a>
    </p>
  </section>;
}
