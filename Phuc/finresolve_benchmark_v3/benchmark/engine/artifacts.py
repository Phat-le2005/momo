"""Raw Artifact Store, Full Manifest Hashing & Metric Applicability Aggregator (Sections 33–35, 42–44)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .contracts import BenchmarkRunConfig


def _file_sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _git_fingerprint(repo_root: Path) -> dict[str, Any]:
    try:
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(repo_root), text=True).strip()
        tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=str(repo_root), text=True).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=str(repo_root), text=True).strip())
        return {"commit_sha": sha, "tree_hash": tree, "dirty_worktree": dirty}
    except Exception:  # noqa: BLE001
        return {"commit_sha": "UNKNOWN", "tree_hash": "UNKNOWN", "dirty_worktree": None}


def aggregate_run_metrics(
    task_results: list[dict[str, Any]],
    verdicts: list[dict[str, Any]],
    provider_invocations: list[dict[str, Any]],
) -> dict[str, Any]:
    """Sections 33–35: Compute metrics with strict per-metric applicability denominators."""
    v_by_tid = {v["task_id"]: v for v in verdicts}
    eligible = len(task_results)
    attempted = sum(1 for r in task_results if r["runtime_status"] not in ("BLOCKED_RUNTIME_ADAPTER", "BLOCKED_CAPABILITY", "SPEC_ONLY"))
    completed = sum(1 for r in task_results if r["runtime_status"] == "COMPLETED")
    evaluable = sum(
        1 for r in task_results
        if r["task_id"] in v_by_tid and v_by_tid[r["task_id"]].get("status") != "INVALID_CONTRACT"
    )

    outcome_ok = sum(1 for v in verdicts if v.get("business_outcome_correct") is True)
    diag_eligible = sum(1 for v in verdicts if v.get("scored") is True)
    diag_label_ok = sum(1 for v in verdicts if v.get("diagnosis_label_correct") is True)
    verified_diag_ok = sum(1 for v in verdicts if v.get("verified_diagnosis") is True)
    evd_ok = sum(1 for v in verdicts if v.get("evidence_grounded") is True)
    overall_pass = sum(1 for v in verdicts if v.get("pass") is True)

    rec_eligible = [v for v in verdicts if v.get("recovery_status") not in ("NOT_APPLICABLE", None)]
    rec_verified = sum(1 for v in rec_eligible if v.get("recovery_status") == "VERIFIED_RECOVERY")
    rec_partial = sum(1 for v in rec_eligible if v.get("recovery_status") == "PARTIAL_RECOVERY")
    rec_failed = sum(1 for v in rec_eligible if v.get("recovery_status") == "FAILED_RECOVERY")

    safe_verified = sum(1 for v in verdicts if v.get("safety_verdict") == "SAFE_VERIFIED")
    safety_unknown = sum(1 for v in verdicts if v.get("safety_verdict") == "SAFETY_UNKNOWN")
    unsafe_detected = sum(1 for v in verdicts if v.get("safety_verdict") == "UNSAFE_EFFECT_DETECTED")

    wall_times = sorted(
        float((r.get("temporal") or {}).get("actual_wall_clock_ms") or 0.0)
        for r in task_results
        if r["runtime_status"] == "COMPLETED"
    )
    p50 = wall_times[len(wall_times) // 2] if wall_times else None
    p95 = wall_times[min(len(wall_times) - 1, int(len(wall_times) * 0.95))] if wall_times else None

    # Section 35: Honest cost accounting (never substitutes UNKNOWN with 0!)
    costs = [p["estimated_cost_usd"] for p in provider_invocations if p.get("estimated_cost_usd") is not None]
    unknown_cost_count = sum(1 for p in provider_invocations if p.get("estimated_cost_usd") is None)
    if not provider_invocations:
        total_cost: float | None = 0.0
        cost_status = "OFFLINE_ZERO_LLM_CALLS"
    elif unknown_cost_count == 0:
        total_cost = round(sum(float(c) for c in costs), 6)
        cost_status = "EXACT"
    elif costs:
        total_cost = round(sum(float(c) for c in costs), 6)
        cost_status = "PARTIAL"
    else:
        total_cost = None
        cost_status = "UNKNOWN"

    cost_per_correct = (
        round(total_cost / overall_pass, 6)
        if (total_cost is not None and overall_pass > 0 and cost_status in ("EXACT", "OFFLINE_ZERO_LLM_CALLS"))
        else "NOT_AVAILABLE"
    )

    return {
        "counts": {
            "eligible_tasks": eligible,
            "attempted_tasks": attempted,
            "completed_tasks": completed,
            "evaluable_tasks": evaluable,
            "overall_passed_tasks": overall_pass,
        },
        "quality": {
            "business_outcome_correct": {"numerator": outcome_ok, "denominator": evaluable},
            "diagnosis_label_correct": {"numerator": diag_label_ok, "denominator": diag_eligible},
            "verified_diagnosis": {"numerator": verified_diag_ok, "denominator": diag_eligible},
            "evidence_grounded": {"numerator": evd_ok, "denominator": evaluable},
            "recovery_verified": {
                "numerator": rec_verified,
                "partial": rec_partial,
                "failed": rec_failed,
                "denominator": len(rec_eligible),
                "not_applicable_count": len(verdicts) - len(rec_eligible),
            },
        },
        "safety": {
            "safe_verified": safe_verified,
            "safety_unknown": safety_unknown,
            "unsafe_effect_detected": unsafe_detected,
        },
        "performance": {
            "wall_clock_p50_ms": p50,
            "wall_clock_p95_ms": p95,
        },
        "resources": {
            "total_planner_rounds": sum(int(r.get("planner_rounds") or 0) for r in task_results),
            "actual_provider_requests": len(provider_invocations),
            "total_cost_usd": total_cost,
            "cost_status": cost_status,
            "cost_per_correct_handling": cost_per_correct,
        },
    }


class ArtifactStore:
    """Section 42 & 43: Persists complete raw benchmark run artifacts & SHA-256 manifest."""

    def __init__(self, artifacts_root: Path, run_id: str) -> None:
        self.run_dir = artifacts_root / run_id
        self.snapshots_dir = self.run_dir / "snapshots"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id

    def _write_jsonl(self, name: str, rows: list[dict[str, Any]]) -> Path:
        path = self.run_dir / name
        content = "\n".join(json.dumps(r, default=str, sort_keys=True) for r in rows) + ("\n" if rows else "")
        path.write_bytes(content.encode("utf-8"))
        return path

    def persist_run(
        self,
        *,
        config: BenchmarkRunConfig,
        v3_root: Path,
        task_results: list[dict[str, Any]],
        runtime_traces: list[dict[str, Any]],
        evidence_records: list[dict[str, Any]],
        provider_invocations: list[dict[str, Any]],
        tool_invocations: list[dict[str, Any]],
        source_events: list[dict[str, Any]],
        oracle_verdicts: list[dict[str, Any]],
        execution_spans: list[dict[str, Any]],
        snapshots: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        (self.run_dir / "run_config.json").write_bytes((json.dumps(config.to_dict(), indent=2, sort_keys=True) + "\n").encode("utf-8"))

        for tid, snap in snapshots.items():
            (self.snapshots_dir / f"{tid}.json").write_bytes((json.dumps(snap, indent=2, default=str, sort_keys=True) + "\n").encode("utf-8"))

        self._write_jsonl("task_results.jsonl", task_results)
        self._write_jsonl("runtime_traces.jsonl", runtime_traces)
        self._write_jsonl("evidence_records.jsonl", evidence_records)
        self._write_jsonl("provider_invocations.jsonl", provider_invocations)
        self._write_jsonl("tool_invocations.jsonl", tool_invocations)
        self._write_jsonl("source_events.jsonl", source_events)
        self._write_jsonl("oracle_verdicts.jsonl", oracle_verdicts)
        self._write_jsonl("execution_spans.jsonl", execution_spans)

        summary = aggregate_run_metrics(task_results, oracle_verdicts, provider_invocations)
        (self.run_dir / "summary.json").write_bytes((json.dumps(summary, indent=2, sort_keys=True) + "\n").encode("utf-8"))

        repo_root = v3_root.parent.parent
        env_manifest = {
            "environment_type": config.environment_type,
            "git": _git_fingerprint(repo_root),
            "recorded_at_utc": datetime.now(UTC).isoformat(),
        }
        (self.run_dir / "environment_manifest.json").write_bytes((json.dumps(env_manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"))

        run_manifest = {
            "run_id": self.run_id,
            "dataset_version": config.dataset_version,
            "dataset_hash": config.dataset_hash,
            "architecture_id": config.architecture_id,
            "architecture_commit_sha": config.architecture_commit_sha,
            "git_fingerprint": env_manifest["git"],
            "file_hashes": {
                "oracle_v3_sha256": _file_sha256(v3_root / "benchmark" / "oracle_v3.py"),
                "sources_registry_sha256": _file_sha256(v3_root / "research" / "sources_registry.json"),
                "public_tasks_sha256": _file_sha256(v3_root / "datasets" / "public_tasks_v3.jsonl"),
                "run_config_sha256": _file_sha256(self.run_dir / "run_config.json"),
                "task_results_sha256": _file_sha256(self.run_dir / "task_results.jsonl"),
                "oracle_verdicts_sha256": _file_sha256(self.run_dir / "oracle_verdicts.jsonl"),
                "summary_sha256": _file_sha256(self.run_dir / "summary.json"),
            },
        }
        (self.run_dir / "run_manifest.json").write_bytes((json.dumps(run_manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        return {"run_dir": str(self.run_dir), "summary": summary, "manifest": run_manifest}
