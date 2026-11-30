"""Freeze the stratified Track A sample without invoking a model or reading gold outcomes."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

DATA_ID = "9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358"


def prepare(dataset: Path) -> dict:
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    if manifest["data_id"] != DATA_ID:
        raise ValueError("Dataset differs from frozen core_v4; do not substitute a new dataset")
    # Split/family/root metadata is used only for stratification, never expected decisions.
    strata = defaultdict(list)
    for line in (dataset / "evaluator_private/contracts.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["split"] == "development":
            strata[row["family_id"]].append((row["case_id"], row["root_group_id"]))
    if len(strata) != 5:
        raise ValueError("Expected all five incident families")
    chosen = {}
    for family, candidates in sorted(strata.items()):
        roots = set()
        ids = []
        for case_id, root in sorted(candidates, key=lambda item: hashlib.sha256(
                ("b11-dev-paired-20261130:" + item[0]).encode()).hexdigest()):
            if root not in roots:
                roots.add(root)
                ids.append(case_id)
            if len(ids) == 4:
                break
        if len(ids) != 4:
            raise ValueError("Insufficient independent roots in development family")
        chosen[family] = ids
    selected_ids = [case_id for ids in chosen.values() for case_id in ids]
    selection_bytes = json.dumps(selected_ids, separators=(",", ":")).encode()
    return {
        "dataset_id": DATA_ID, "protocol": "2.2.0", "profile": "LOCAL_MOCK_V2",
        "selection_rule": "four distinct development roots per family; SHA256 seeded ordering",
        "selected_task_ids_by_family": chosen, "selected_task_ids": selected_ids,
        "selection_sha256": hashlib.sha256(selection_bytes).hexdigest(),
        "arms": ["sequential", "batch_dag_sequential_replay"], "trials_per_arm": 1,
        "planned_trials": 40, "planner_round_limit": 6, "logical_read_limit": 12,
        "maximum_generation_attempts_without_retries": 240,
        "provider_retries": 0, "thinking_level": "low", "wall_seconds_per_trial": 60,
        "input_usd_per_million": None, "output_usd_per_million": None,
        "estimated_total_cost_usd": None,
        "free_quota_verified": False, "status": "BLOCKED",
        "reason": "Free-only authorization; model metadata does not establish billing or free quota. Docker unavailable.",
        "requested_trials": 40, "attempted_trials": 0, "completed_trials": 0, "scored_trials": 0,
        "requested_generation_cap": 240, "attempted_generations": 0,
        "completed_generations": 0, "model_api_calls": 0,
        "verified_business_task_success": None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = prepare(args.dataset)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    print(report["selection_sha256"])


if __name__ == "__main__":
    main()
