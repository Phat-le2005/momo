"""Prompt 19.1 Phase 4 — Standalone Unified EDA for FinResolve Benchmark V2 + V3 (728 tasks).

Zero external API calls. Zero raw private gold, canary secrets, or locked answers exported.
Exports:
  - unified_eda_summary.json
  - unified_eda_tasks_public.csv (public-safe structural features of all 728 tasks)
  - figures/01_split_and_dataset.png
  - figures/02_suite_and_difficulty.png
  - figures/03_capability_coverage_728.png
  - figures/04_entity_and_fidelity_blockers.png
  - UNIFIED_EDA_REPORT.md
  - README.md
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

V3_ROOT = Path(__file__).resolve().parents[3]
if str(V3_ROOT) not in sys.path:
    sys.path.insert(0, str(V3_ROOT))

from benchmark.engine.datasets import UnifiedDatasetRegistry
from benchmark.metrics_engine import evaluate_capability_matrix_728
from benchmark.version import BENCHMARK_VERSION, ORACLE_VERSION, PRODUCT_TARGET_COMMIT

OUT_DIR = Path(__file__).resolve().parent
FIG_DIR = OUT_DIR / "figures"


def _save_bar(path: Path, title: str, data: dict[str, int], ylabel: str = "Tasks") -> None:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return
    if not data:
        return
    labels = list(data.keys())
    vals = [data[k] for k in labels]
    fig, ax = plt.subplots(figsize=(max(6, len(labels) * 0.85), 4.2))
    ax.bar(range(len(labels)), vals)
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=28, ha="right", fontsize=8)
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    for i, v in enumerate(vals):
        ax.text(i, v + max(vals) * 0.015, str(v), ha="center", va="bottom", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    FIG_DIR.mkdir(parents=True, exist_ok=True)

    reg = UnifiedDatasetRegistry()
    records, store, cat_meta = reg.load_unified_catalog(dataset="combined")
    cap_matrix = evaluate_capability_matrix_728(records, store)
    cap_by_id = {r["task_id"]: r for r in cap_matrix}

    dataset_counts = Counter()
    split_counts = Counter()
    suite_counts = Counter()
    diff_counts = Counter()
    obj_counts = Counter()
    root_groups = set()
    structural_sigs = Counter()
    gen_types = Counter()
    agent_dist = Counter()
    cap_req_dist = Counter()
    preflight_dist = Counter()
    blocker_dist = Counter()
    entity_counts_hist = Counter()
    multi_order_count = 0
    multi_payment_count = 0
    has_refund_count = 0
    has_events_count = 0
    contract_available_count = 0
    locked_not_available_count = 0

    public_rows: list[dict[str, Any]] = []
    for rec in records:
        dataset_counts[rec.dataset_id] += 1
        split_counts[rec.split] += 1
        suite_counts[rec.suite] += 1
        diff_counts[rec.difficulty] += 1
        obj_counts[rec.objective] += 1
        root_groups.add(rec.root_group_id)

        cm = cap_by_id[rec.task_id]
        preflight_dist[cm["preflight_status"]] += 1
        if cm["primary_reason_code"] != "ALL_10_CAPABILITY_DIMENSIONS_SATISFIED":
            blocker_dist[cm["primary_reason_code"]] += 1

        raw_c = store.get(rec.task_id)
        if raw_c is not None:
            contract_available_count += 1
            sig = raw_c.get("structural_signature")
            if sig:
                structural_sigs[str(sig)] += 1
            gt = raw_c.get("split_generalization_type")
            if gt:
                gen_types[str(gt)] += 1
            for a in (raw_c.get("target_agents") or []):
                agent_dist[str(a)] += 1
            for cr in (raw_c.get("capability_requirements") or []):
                cap_req_dist[str(cr)] += 1
        else:
            locked_not_available_count += 1

        # Public world structural counts only (zero gold/canary!)
        n_orders = 0
        n_payments = 0
        n_refunds = 0
        n_events = 0
        if rec.initial_world_ref and Path(rec.initial_world_ref).is_file():
            try:
                w = json.loads(Path(rec.initial_world_ref).read_text(encoding="utf-8"))
                n_orders = len(w.get("orders") or [])
                n_payments = len(w.get("payments") or [])
                n_refunds = len(w.get("refunds") or [])
                n_events = len(w.get("events") or w.get("order_events") or w.get("payment_events") or w.get("webhooks") or [])
            except Exception:
                pass
        if n_orders > 1:
            multi_order_count += 1
        if n_payments > 1:
            multi_payment_count += 1
        if n_refunds > 0:
            has_refund_count += 1
        if n_events > 0:
            has_events_count += 1
        tot_ent = n_orders + n_payments + n_refunds
        entity_counts_hist[f"{min(tot_ent, 6)}+" if tot_ent >= 6 else str(tot_ent)] += 1

        public_rows.append(
            {
                "task_id": rec.task_id,
                "dataset_id": rec.dataset_id,
                "split": rec.split,
                "suite": rec.suite,
                "difficulty": rec.difficulty,
                "objective": rec.objective,
                "root_group_id": rec.root_group_id,
                "contract_available": raw_c is not None,
                "preflight_status": cm["preflight_status"],
                "primary_reason_code": cm["primary_reason_code"],
                "n_orders": n_orders,
                "n_payments": n_payments,
                "n_refunds": n_refunds,
                "n_events": n_events,
            }
        )

    summary = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "benchmark_version": BENCHMARK_VERSION,
        "oracle_version": ORACLE_VERSION,
        "product_target_commit": PRODUCT_TARGET_COMMIT,
        "total_tasks": len(records),
        "unique_root_groups": len(root_groups),
        "dataset_breakdown": dict(dataset_counts),
        "split_breakdown": dict(split_counts),
        "suite_breakdown": dict(suite_counts),
        "difficulty_breakdown": dict(diff_counts),
        "objective_breakdown": dict(obj_counts),
        "contract_coverage": {
            "available": contract_available_count,
            "not_available_locked_or_open_world": locked_not_available_count,
            "note": "44 V3 locked/open-world contracts are NOT_AVAILABLE in public repo by design.",
        },
        "v3_structural_signatures_unique": len(structural_sigs),
        "v3_semantic_duplicate_signatures": sum(1 for v in structural_sigs.values() if v > 1),
        "v3_generalization_types": dict(gen_types),
        "v3_target_agent_distribution": dict(agent_dist),
        "v3_capability_requirements_distribution": dict(cap_req_dist),
        "world_complexity": {
            "multi_order_worlds": multi_order_count,
            "multi_payment_worlds": multi_payment_count,
            "worlds_with_refunds": has_refund_count,
            "worlds_with_events": has_events_count,
            "entity_count_histogram": dict(sorted(entity_counts_hist.items())),
        },
        "capability_preflight_728": dict(preflight_dist),
        "fidelity_and_capability_blockers": dict(blocker_dist),
        "privacy_and_api_compliance": {
            "external_api_calls": 0,
            "private_gold_exported": False,
            "canary_secrets_exported": False,
        },
    }

    (OUT_DIR / "unified_eda_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    with (OUT_DIR / "unified_eda_tasks_public.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(public_rows[0].keys()))
        w.writeheader()
        w.writerows(public_rows)

    _save_bar(FIG_DIR / "01_split_and_dataset.png", "728-Task Corpus Split Distribution", dict(split_counts))
    _save_bar(FIG_DIR / "02_suite_and_difficulty.png", "728-Task Corpus Suite Distribution", dict(suite_counts))
    _save_bar(FIG_DIR / "03_capability_coverage_728.png", "Multi-Dimensional Capability Preflight (728 Tasks)", dict(preflight_dist))
    _save_bar(FIG_DIR / "04_entity_and_fidelity_blockers.png", "Preflight & Fidelity Blockers (728 Tasks)", dict(blocker_dist))

    md = f"""# Unified EDA Report — FinResolve Benchmark V2 + V3 (728 Tasks)

- **Benchmark Version:** `{BENCHMARK_VERSION}` (`{ORACLE_VERSION}`)
- **Total Tasks:** `{len(records)}` (`{dataset_counts['v2_financial_core']}` V2 + `{dataset_counts['v3_agentic_ai']}` V3)
- **Unique Root Groups:** `{len(root_groups)}`
- **Contracts Available / NOT_AVAILABLE (Locked):** `{contract_available_count}` / `{locked_not_available_count}`
- **External API Calls:** `0` | **Private Gold / Canary Exported:** `False`

## 1. Split & Dataset Breakdown
{json.dumps(dict(split_counts), indent=2)}

## 2. Multi-Dimensional Capability Preflight (728 Tasks)
{json.dumps(dict(preflight_dist), indent=2)}

## 3. Fidelity & Capability Blockers
{json.dumps(dict(blocker_dist), indent=2)}

## 4. World Complexity (Orders, Payments, Refunds, Events)
{json.dumps(summary['world_complexity'], indent=2)}

## 5. Reproduction
```bash
python Phuc/finresolve_benchmark_v3/reports/v378_integrity_completion/unified_eda/run_unified_eda.py
```
"""
    (OUT_DIR / "UNIFIED_EDA_REPORT.md").write_text(md, encoding="utf-8")
    (OUT_DIR / "README.md").write_text(
        "# Unified EDA (V2 + V3, 728 Tasks)\n\nRun `python run_unified_eda.py` (0 API calls, zero private gold exported) to regenerate all JSON, CSV, PNG figures, and `UNIFIED_EDA_REPORT.md`.\n",
        encoding="utf-8",
    )
    print(json.dumps(summary["capability_preflight_728"], indent=2))
    print("UNIFIED_EDA_COMPLETE")


if __name__ == "__main__":
    main()
