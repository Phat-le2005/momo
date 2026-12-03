"""Regression test for Phase 2.2: Unseen Generalization disjointness across manifests."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

V3_ROOT = Path(__file__).resolve().parents[1]
if str(V3_ROOT) not in sys.path:
    sys.path.insert(0, str(V3_ROOT))
if str(V3_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(V3_ROOT / "scripts"))

from benchmark.engine.datasets import UnifiedDatasetRegistry
from benchmark.metrics_engine import evaluate_capability_matrix_728
from run_final_release_evaluation import load_opened_task_ids, select_unseen_locked_test_tasks


def test_p230_eval_suite_locked_tasks_are_excluded_from_new_unseen_selection() -> None:
    p230_manifest = V3_ROOT / "reports" / "final_live_llm_evaluation" / "TASK_MANIFEST.csv"
    assert p230_manifest.exists()
    with p230_manifest.open(encoding="utf-8") as fh:
        p230_suite_e = {
            r["task_id"]
            for r in csv.DictReader(fh)
            if "SuiteE" in str(r.get("eval_suite") or "")
        }
    assert len(p230_suite_e) >= 16

    opened = load_opened_task_ids(V3_ROOT)
    assert p230_suite_e.issubset(opened)

    reg = UnifiedDatasetRegistry()
    all_records, raw_by_id, _ = reg.load_unified_catalog(dataset="combined")
    cap_rows = evaluate_capability_matrix_728(all_records, raw_by_id)
    supported_ids = {c["task_id"] for c in cap_rows if c["preflight_status"] == "SUPPORTED_PREFLIGHT"}
    rec_by_id = {r.task_id: (r, raw_by_id.get(r.task_id) or {}) for r in all_records}

    selected = select_unseen_locked_test_tasks(
        all_records,
        raw_by_id,
        supported_ids,
        rec_by_id,
        opened,
        per_suite_limit=5,
    )
    selected_ids = {p[0].task_id for p in selected}
    assert len(selected_ids) == 20
    assert selected_ids.isdisjoint(opened)
    assert selected_ids.isdisjoint(p230_suite_e)
