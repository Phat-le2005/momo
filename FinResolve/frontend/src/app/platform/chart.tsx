"use client";

import { useId, useState } from "react";
import styles from "./platform.module.css";

type Series = { label: string; color: string; values: Array<number | null> };
const number = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 1 });

export function Trend({ title, labels, series, unit = "", maximum }: {
  title: string;
  labels: string[];
  series: Series[];
  unit?: string;
  maximum?: number;
}) {
  const id = useId();
  const [selected, setSelected] = useState<number | null>(null);
  if (!labels.length || !series.some(({ values }) => values.some((v) => v !== null))) {
    return <section className={styles.panel}><h2>{title}</h2><p className={styles.empty}>Chưa có mẫu cho khoảng thời gian này.</p></section>;
  }
  const max = maximum ?? Math.max(1, ...series.flatMap(({ values }) => values.map((v) => v ?? 0)));
  const x = (i: number) => labels.length === 1 ? 321 : 48 + i * 547 / (labels.length - 1);
  const y = (value: number) => 158 - 130 * Math.min(value / max, 1);
  const index = Math.min(selected ?? labels.length - 1, labels.length - 1);
  return <section className={styles.panel}>
    <div className={styles.chartHead}><h2>{title}</h2><output aria-live="off">{labels[index]} · {series.map(({label, values}) => {
      const v = values[index];
      return label + " " + (v == null ? "N/A" : number.format(v) + unit);
    }).join(" · ")}</output></div>
    <svg viewBox="0 0 620 183" role="img" aria-labelledby={id} className={styles.chart}
      onPointerMove={(event) => {
        const bounds = event.currentTarget.getBoundingClientRect();
        const offset = ((event.clientX - bounds.left) * 620 / bounds.width - 48) / 547;
        setSelected(Math.min(labels.length - 1, Math.max(0, Math.round(offset * (labels.length - 1)))));
      }}>
      <title id={id}>{title}</title>
      {[1, .75, .5, .25, 0].map((fraction) => <g key={fraction}>
        <line x1="48" x2="595" y1={y(max * fraction)} y2={y(max * fraction)} stroke="#eee6ed" />
        <text x="39" y={y(max * fraction) + 4} textAnchor="end" fill="#6e5b6c" fontSize="9">{number.format(max * fraction)}</text>
      </g>)}
      <line x1={x(index)} x2={x(index)} y1="28" y2="158" stroke="#ccb9cb" strokeDasharray="4 4" />
      {series.map(({ label, color, values }) => <g key={label} fill={color}>
        <path d={values.map((value, i) => value == null ? "" : (values[i - 1] == null ? "M" : "L") + x(i) + " " + y(value)).join(" ")} fill="none" stroke={color} strokeWidth="2.6" strokeLinejoin="round" />
        {values.map((value, i) => value != null && (values.length <= 30 || i === index) && <circle key={i} cx={x(i)} cy={y(value)} r={i === index ? 4 : 2} />)}
      </g>)}
      {[...new Set([0, Math.floor((labels.length - 1) / 2), labels.length - 1])].map((i) =>
        <text key={i} x={x(i)} y="178" textAnchor="middle" fill="#6e5b6c" fontSize="10">{labels[i]}</text>)}
    </svg>
    <div className={styles.chartFoot}>
      <div className={styles.legend}>{series.map(({ label, color }) => <span key={label}><i style={{ background: color }} />{label}</span>)}</div>
      {labels.length > 1 && <input type="range" min="0" max={labels.length - 1} value={index} onChange={(event) => setSelected(Number(event.target.value))} aria-label={"Chọn điểm dữ liệu — " + title} />}
    </div>
  </section>;
}
