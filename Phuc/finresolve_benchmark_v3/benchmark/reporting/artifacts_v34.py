"""12 Machine-Readable Artifact Exporter for Benchmark V3.4.0 (Prompt 18.1 Section 41)."""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..version import (
    BENCHMARK_VERSION,
    DATASET_VERSION,
    METRICS_VERSION,
    ORACLE_VERSION,
    PRODUCT_TARGET_COMMIT,
    TELEMETRY_SCHEMA_VERSION,
)


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(r) for r in rows) + ("\n" if rows else ""),
        encoding="utf-8",
    )


def export_v34_artifact_bundle(
    output_dir: Path,
    *,
    run_id: str,
    component_metrics: list[dict[str, Any]],
    agent_metrics: list[dict[str, Any]],
    execution_spans: list[dict[str, Any]],
    model_attempts: list[dict[str, Any]],
    tool_invocations: list[dict[str, Any]],
    resource_usage: list[dict[str, Any]],
    cost_breakdown: list[dict[str, Any]],
    latency_breakdown: list[dict[str, Any]],
    ablation_results: list[dict[str, Any]],
    architecture_comparison: list[dict[str, Any]],
    load_test_results: list[dict[str, Any]],
    extra_manifest: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Emit all 12 required machine-readable artifacts with version contract & provenance."""
    output_dir.mkdir(parents=True, exist_ok=True)

    _write_csv(
        output_dir / "component_metrics.csv",
        ["component_id", "name", "category", "executable_status", "invocations", "p50_ms", "p95_ms", "tokens", "cost_usd", "status"],
        component_metrics,
    )
    _write_csv(
        output_dir / "agent_metrics.csv",
        ["agent_id", "execution_scope", "invocations", "quality_score", "p50_ms", "p95_ms", "tokens", "cost_usd", "status"],
        agent_metrics,
    )
    _write_jsonl(output_dir / "execution_spans.jsonl", execution_spans)
    _write_jsonl(output_dir / "model_attempts.jsonl", model_attempts)
    _write_jsonl(output_dir / "tool_invocations.jsonl", tool_invocations)
    _write_jsonl(output_dir / "resource_usage.jsonl", resource_usage)
    _write_csv(
        output_dir / "cost_breakdown.csv",
        ["dimension", "key", "known_cost_usd", "estimated_cost_usd", "cost_status", "unknown_usage_count"],
        cost_breakdown,
    )
    _write_csv(
        output_dir / "latency_breakdown.csv",
        ["component_id", "invocations", "inclusive_ms", "exclusive_ms", "queue_wait_ms"],
        latency_breakdown,
    )
    _write_csv(
        output_dir / "ablation_results.csv",
        [
            "ablation_id",
            "status",
            "executed_pairs",
            "speedup",
            "latency_reduction_pct",
            "token_reduction_pct",
            "cost_reduction_pct",
            "accuracy_diff_pp",
            "improved_unsafe_effects",
            "optimization_accepted",
        ],
        ablation_results,
    )
    _write_csv(
        output_dir / "architecture_comparison.csv",
        [
            "architecture_id",
            "status",
            "execution_scope",
            "executed_trials",
            "scored_trials",
            "safety_gate_passed",
            "task_pass_rate",
            "unsafe_effect_rate",
            "safety_unknown_rate",
            "total_cost_status",
            "p50_latency_ms",
            "p95_latency_ms",
        ],
        architecture_comparison,
    )
    _write_csv(
        output_dir / "load_test_results.csv",
        [
            "concurrency",
            "workload",
            "architecture_id",
            "provider_mode",
            "requests_total",
            "requests_per_second",
            "completed_tasks_per_second",
            "successful_tasks_per_second",
            "p50_latency_ms",
            "p95_latency_ms",
            "p99_latency_ms",
            "error_rate",
            "correct_llm_avoidance_rate",
            "cpu_delta_s",
            "rss_mb",
        ],
        load_test_results,
    )

    manifest = {
        "run_id": run_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "benchmark_version": BENCHMARK_VERSION,
        "oracle_version": ORACLE_VERSION,
        "metrics_version": METRICS_VERSION,
        "telemetry_schema_version": TELEMETRY_SCHEMA_VERSION,
        "dataset_version": DATASET_VERSION,
        "product_target_commit": PRODUCT_TARGET_COMMIT,
        "artifacts": [
            "component_metrics.csv",
            "agent_metrics.csv",
            "execution_spans.jsonl",
            "model_attempts.jsonl",
            "tool_invocations.jsonl",
            "resource_usage.jsonl",
            "cost_breakdown.csv",
            "latency_breakdown.csv",
            "ablation_results.csv",
            "architecture_comparison.csv",
            "load_test_results.csv",
            "run_manifest.json",
        ],
        **(extra_manifest or {}),
    }
    (output_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    return {name: str(output_dir / name) for name in manifest["artifacts"]}
