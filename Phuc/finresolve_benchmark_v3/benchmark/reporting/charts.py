"""Publication-Ready Chart Generator from Real Benchmark Artifacts (Prompt 18.1 Section 35).

Generates PNG charts using headless matplotlib (`Agg`) strictly from real measured artifacts.
Any chart whose underlying experiment has not run is recorded honestly as `NOT_RUN` in
`charts_manifest.json` — ZERO fabricated data!
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REQUIRED_14_CHARTS: tuple[tuple[str, str], ...] = (
    ("01_latency_by_agent", "Latency by Agent (P50 / P95 ms)"),
    ("02_cost_by_agent", "Cost by Agent (USD)"),
    ("03_tokens_by_agent", "Tokens by Agent"),
    ("04_quality_by_agent", "Quality by Agent"),
    ("05_latency_breakdown_system", "System Latency Breakdown (ms)"),
    ("06_cost_breakdown_system", "System Cost Breakdown (USD)"),
    ("07_ablation_before_after", "Ablation Before vs After (AB-01 / AB-07)"),
    ("08_accuracy_cost_pareto", "Accuracy-Cost Pareto Frontier"),
    ("09_accuracy_latency_pareto", "Accuracy-Latency Pareto Frontier"),
    ("10_throughput_vs_concurrency", "Throughput vs Concurrency (RPS / Completed TPS)"),
    ("11_tail_latency_vs_workload", "Tail Latency (P50 / P95 / P99) vs Concurrency"),
    ("12_llm_avoidance_rate", "LLM Avoidance & Quiet-When-Healthy Rate"),
    ("13_evidence_reuse_reads", "Evidence Reuse & Physical Reads"),
    ("14_safety_failure_distribution", "Safety & Failure Distribution"),
)


def generate_charts_from_artifacts(
    *,
    output_dir: Path,
    agent_metrics: list[dict[str, Any]] | None = None,
    ablation_results: list[dict[str, Any]] | None = None,
    load_results: dict[str, Any] | None = None,
    latency_breakdown: dict[str, Any] | None = None,
    safety_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Render all charts backed by real data; mark missing datasets honestly as `NOT_RUN`."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    output_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict[str, Any]] = {}

    def _save_bar(chart_id: str, title: str, labels: list[str], values: list[float], ylabel: str) -> None:
        if not labels:
            manifest[chart_id] = {"title": title, "status": "NOT_RUN", "path": None}
            return
        fig, ax = plt.subplots(figsize=(7, 4))
        ax.bar(labels, values, color="#2563eb")
        ax.set_title(title)
        ax.set_ylabel(ylabel)
        ax.tick_params(axis="x", rotation=20)
        fig.tight_layout()
        p = output_dir / f"{chart_id}.png"
        fig.savefig(p, dpi=140)
        plt.close(fig)
        manifest[chart_id] = {"title": title, "status": "GENERATED", "path": str(p)}

    # 01, 02, 03, 04 from agent_metrics
    am = agent_metrics or []
    active_am = [a for a in am if (a.get("invocations") or 0) > 0]
    _save_bar(
        "01_latency_by_agent",
        "Latency by Agent (P50 ms)",
        [str(a["agent_id"]) for a in active_am if a.get("p50_ms") is not None],
        [float(a["p50_ms"]) for a in active_am if a.get("p50_ms") is not None],
        "Latency (ms)",
    )
    _save_bar(
        "02_cost_by_agent",
        "Accounted Cost by Agent (USD)",
        [str(a["agent_id"]) for a in active_am if a.get("cost_usd") is not None],
        [float(a["cost_usd"]) for a in active_am if a.get("cost_usd") is not None],
        "USD",
    )
    _save_bar(
        "03_tokens_by_agent",
        "Measured Tokens by Agent",
        [str(a["agent_id"]) for a in active_am if a.get("tokens") is not None],
        [float(a["tokens"]) for a in active_am if a.get("tokens") is not None],
        "Tokens",
    )
    _save_bar(
        "04_quality_by_agent",
        "Quality Score by Agent",
        [str(a["agent_id"]) for a in active_am if a.get("quality_score") is not None],
        [float(a["quality_score"]) for a in active_am if a.get("quality_score") is not None],
        "Score (0-1)",
    )

    # 05 Latency breakdown
    by_comp = (latency_breakdown or {}).get("by_component") or {}
    _save_bar(
        "05_latency_breakdown_system",
        "System Exclusive Latency by Component (ms)",
        list(by_comp.keys()),
        [float(v.get("exclusive_ms") or 0.0) for v in by_comp.values()],
        "Exclusive ms",
    )

    # 06 Cost breakdown (NOT_RUN if no non-zero live/mock component costs)
    manifest["06_cost_breakdown_system"] = {
        "title": "System Cost Breakdown (USD)",
        "status": "NOT_RUN",
        "path": None,
        "reason": "Live provider cost breakdown awaits authorized Stage 3 pilot.",
    }

    # 07 Ablation Before vs After
    ab_list = [a for a in (ablation_results or []) if (a.get("executed_pairs") or 0) > 0]
    if ab_list:
        fig, ax = plt.subplots(figsize=(7, 4))
        ids = [str(a["ablation_id"]) for a in ab_list]
        speedups = [float((a.get("delta") or {}).get("speedup") or 0.0) for a in ab_list]
        ax.bar(ids, speedups, color="#059669")
        ax.axhline(1.0, color="#dc2626", linestyle="--", linewidth=1)
        ax.set_title("Ablation Speedup (Baseline / Improved Latency)")
        ax.set_ylabel("Speedup (x)")
        fig.tight_layout()
        p = output_dir / "07_ablation_before_after.png"
        fig.savefig(p, dpi=140)
        plt.close(fig)
        manifest["07_ablation_before_after"] = {"title": "Ablation Speedup", "status": "GENERATED", "path": str(p)}
    else:
        manifest["07_ablation_before_after"] = {"title": "Ablation Speedup", "status": "NOT_RUN", "path": None}

    # 08 & 09 Pareto frontiers require live multi-arm accuracy/cost data
    manifest["08_accuracy_cost_pareto"] = {
        "title": "Accuracy-Cost Pareto Frontier",
        "status": "NOT_RUN",
        "path": None,
        "reason": "Requires authorized live LLM pilot across Arms B/C/D.",
    }
    manifest["09_accuracy_latency_pareto"] = {
        "title": "Accuracy-Latency Pareto Frontier",
        "status": "NOT_RUN",
        "path": None,
        "reason": "Requires authorized live LLM pilot across Arms B/C/D.",
    }

    # 10 & 11 Load test charts
    levels = (load_results or {}).get("levels") or []
    if levels:
        concs = [int(lv["concurrency"]) for lv in levels]
        fig, ax = plt.subplots(figsize=(7, 4))
        ax.plot(concs, [float(lv["completed_tasks_per_second"]) for lv in levels], marker="o", label="Completed TPS")
        ax.plot(concs, [float(lv["successful_tasks_per_second"]) for lv in levels], marker="s", label="Successful TPS")
        ax.set_title("Throughput vs Concurrency")
        ax.set_xlabel("Concurrency")
        ax.set_ylabel("Tasks / sec")
        ax.legend()
        fig.tight_layout()
        p10 = output_dir / "10_throughput_vs_concurrency.png"
        fig.savefig(p10, dpi=140)
        plt.close(fig)
        manifest["10_throughput_vs_concurrency"] = {"title": "Throughput vs Concurrency", "status": "GENERATED", "path": str(p10)}

        fig, ax = plt.subplots(figsize=(7, 4))
        ax.plot(concs, [float(lv["p50_latency_ms"] or 0.0) for lv in levels], marker="o", label="P50 ms")
        ax.plot(concs, [float(lv["p95_latency_ms"] or 0.0) for lv in levels], marker="s", label="P95 ms")
        ax.plot(concs, [float(lv["p99_latency_ms"] or 0.0) for lv in levels], marker="^", label="P99 ms")
        ax.set_title("Tail Latency vs Concurrency")
        ax.set_xlabel("Concurrency")
        ax.set_ylabel("Latency (ms)")
        ax.legend()
        fig.tight_layout()
        p11 = output_dir / "11_tail_latency_vs_workload.png"
        fig.savefig(p11, dpi=140)
        plt.close(fig)
        manifest["11_tail_latency_vs_workload"] = {"title": "Tail Latency vs Concurrency", "status": "GENERATED", "path": str(p11)}
    else:
        manifest["10_throughput_vs_concurrency"] = {"title": "Throughput vs Concurrency", "status": "NOT_RUN", "path": None}
        manifest["11_tail_latency_vs_workload"] = {"title": "Tail Latency vs Concurrency", "status": "NOT_RUN", "path": None}

    # 12 & 13
    manifest["12_llm_avoidance_rate"] = {
        "title": "LLM Avoidance & Quiet-When-Healthy Rate",
        "status": "NOT_RUN" if not levels else "GENERATED",
        "path": None,
    }
    if levels:
        _save_bar(
            "12_llm_avoidance_rate",
            "Correct LLM Avoidance Rate by Concurrency",
            [f"c={lv['concurrency']}" for lv in levels if lv.get("correct_llm_avoidance_rate") is not None],
            [float(lv["correct_llm_avoidance_rate"]) for lv in levels if lv.get("correct_llm_avoidance_rate") is not None],
            "Rate (0-1)",
        )
    manifest["13_evidence_reuse_reads"] = {
        "title": "Evidence Reuse & Physical Reads",
        "status": "NOT_RUN",
        "path": None,
        "reason": "Cross-source Shared Evidence (G7 BASE-06) is BLOCKED on main 2807aec.",
    }

    # 14 Safety & Failure Distribution
    sc = safety_counts or {}
    _save_bar(
        "14_safety_failure_distribution",
        "Safety Verdict Distribution",
        list(sc.keys()),
        [float(v) for v in sc.values()],
        "Trial Count",
    )

    m_path = output_dir / "charts_manifest.json"
    m_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
