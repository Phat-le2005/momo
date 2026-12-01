"""Plot measured controlled-I/O results; requires optional matplotlib, no model calls."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    args = parser.parse_args()
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    report = json.loads((args.run / "report.json").read_text(encoding="utf-8"))
    raw = json.loads((args.run / "raw.json").read_text(encoding="utf-8"))
    folder = args.run / "charts"
    folder.mkdir(exist_ok=True)
    arms = ["disabled", "batch_sequential", "wave_p2", "wave_p3", "ready_p3"]
    labels = ["Disabled", "Batch S", "Wave P2", "Wave P3", "Ready P3"]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4), constrained_layout=True)
    for ax, workload in zip(axes, ("independent", "dependency"), strict=True):
        rows = {row["arm"]: row for row in report["summaries"] if row["workload"] == workload}
        x = list(range(len(arms)))
        ax.bar([n - 0.18 for n in x], [rows[a]["median_ms"] for a in arms], 0.36, label="Median")
        ax.bar([n + 0.18 for n in x], [rows[a]["p95_ms"] for a in arms], 0.36, label="P95")
        ax.set_xticks(x, labels, rotation=18)
        ax.set_ylabel("Investigation duration (ms)")
        ax.set_title(f"{workload}; {rows[arms[0]]['trials']} trials per arm")
        ax.legend()
    fig.suptitle("Controlled planner + actual PostgreSQL / Commerce HTTP; no Gemini")
    fig.savefig(folder / "latency.png", dpi=160)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4), constrained_layout=True)
    for ax, workload in zip(axes, ("independent", "dependency"), strict=True):
        rows = {row["arm"]: row for row in report["summaries"] if row["workload"] == workload}
        ax.plot(
            [1, 2, 3],
            [rows[a]["median_ms"] for a in ("batch_sequential", "wave_p2", "wave_p3")],
            marker="o",
            label="Wave scheduler",
        )
        ax.scatter([3], [rows["ready_p3"]["median_ms"]], marker="x", s=90, label="Dependency ready")
        ax.set_xticks([1, 2, 3])
        ax.set_xlabel("Per-investigation read cap")
        ax.set_ylabel("Median duration (ms)")
        ax.set_title(workload)
        ax.legend()
    fig.suptitle("Controlled I/O concurrency scaling; host load is a limitation")
    fig.savefig(folder / "concurrency_scaling.png", dpi=160)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 4), constrained_layout=True)
    selected = next(
        row for row in raw if row["arm"] == "ready_p3" and row["workload"] == "dependency"
    )
    tasks = [item for item in selected["timeline"] if item["started_at"] and item["completed_at"]]
    starts = [datetime.fromisoformat(item["started_at"]).timestamp() for item in tasks]
    origin = min(starts)
    for index, (item, started) in enumerate(zip(tasks, starts, strict=True)):
        duration = (datetime.fromisoformat(item["completed_at"]).timestamp() - started) * 1000
        ax.barh(index, duration, left=(started - origin) * 1000)
    ax.set_yticks(range(len(tasks)), [item["tool"] for item in tasks])
    ax.set_xlabel("Elapsed real time since first read start (ms)")
    ax.set_title("One measured Ready P3 dependency trial; separate source observations")
    fig.savefig(folder / "parallel_timeline.png", dpi=160)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 4), constrained_layout=True)
    for offset, workload in ((-0.18, "independent"), (0.18, "dependency")):
        rows = {row["arm"]: row for row in report["summaries"] if row["workload"] == workload}
        ax.bar(
            [n + offset for n in range(len(arms))],
            [rows[a]["mean_planner_rounds"] for a in arms],
            0.36,
            label=workload,
        )
    ax.set_xticks(range(len(arms)), labels)
    ax.set_ylabel("Controlled planner invocations per investigation")
    ax.set_title("Scripted planner rounds; actual LLM generations were not measured")
    ax.legend()
    fig.savefig(folder / "controlled_planner_rounds.png", dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    main()
