"""Fair Comparison Validator (Prompt 17.0.3.1 Section 37).

Rejects invalid cross-run comparisons as `INCOMPARABLE_RUNS` whenever dataset hash, Oracle hash,
environment, execution mode, selected task IDs, model config, or budgets differ outside registered
experimental variables.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def validate_run_comparison(
    run_dirs: list[Path],
    *,
    registered_experimental_vars: set[str] | None = None,
) -> dict[str, Any]:
    """Verify two or more artifact run directories are validly comparable."""
    allowed_diffs = registered_experimental_vars or {"architecture_id", "adapter_version", "architecture_commit_sha"}
    loaded: list[dict[str, Any]] = []

    for d in run_dirs:
        cfg = json.loads((d / "run_config.json").read_text(encoding="utf-8"))
        manifest = json.loads((d / "run_manifest.json").read_text(encoding="utf-8"))
        summary = json.loads((d / "summary.json").read_text(encoding="utf-8"))
        task_ids = sorted(
            json.loads(line)["task_id"]
            for line in (d / "task_results.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
        loaded.append(
            {
                "run_dir": str(d),
                "run_id": manifest.get("run_id"),
                "config": cfg,
                "oracle_sha256": (manifest.get("file_hashes") or {}).get("oracle_v3_sha256"),
                "task_ids": task_ids,
                "summary": summary,
            }
        )

    mismatches: list[str] = []
    if len(loaded) >= 2:
        ref = loaded[0]
        check_fields = (
            "dataset_hash",
            "environment_type",
            "execution_mode",
            "model_name",
            "token_budget",
            "cost_budget_usd",
            "time_budget_seconds",
            "repetitions",
        )
        for other in loaded[1:]:
            for f in check_fields:
                if f in allowed_diffs:
                    continue
                if ref["config"].get(f) != other["config"].get(f):
                    mismatches.append(f"MISMATCH:{f} ({ref['config'].get(f)} != {other['config'].get(f)})")
            if ref["oracle_sha256"] != other["oracle_sha256"]:
                mismatches.append("MISMATCH:oracle_v3_sha256")
            if ref["task_ids"] != other["task_ids"]:
                mismatches.append(f"MISMATCH:selected_task_ids ({len(ref['task_ids'])} vs {len(other['task_ids'])})")

    comparable = len(mismatches) == 0
    return {
        "status": "COMPARABLE" if comparable else "INCOMPARABLE_RUNS",
        "comparable": comparable,
        "mismatches": mismatches,
        "runs": [
            {
                "run_dir": r["run_dir"],
                "run_id": r["run_id"],
                "architecture_id": r["config"]["architecture_id"],
                "environment_type": r["config"]["environment_type"],
                "execution_mode": r["config"]["execution_mode"],
                "task_count": len(r["task_ids"]),
                "summary": r["summary"],
            }
            for r in loaded
        ],
    }
