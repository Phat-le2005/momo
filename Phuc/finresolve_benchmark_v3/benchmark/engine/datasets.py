"""Unified V2 + V3 Dataset Registry (Prompt 17.0.3.1 Section 34).

Read-only integration of the 600 historical Benchmark V2 Financial Core tasks alongside the
128 Benchmark V3 expansion tasks (= 728 combined tasks) without modifying V2 artifacts.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from ..v3_catalog import V2_DATA_ID, V3_ROOT

DatasetName = Literal["v2", "v3", "combined"]


class UnifiedDatasetRegistry:
    """Loads V2 Financial Core (600), V3 Expansion (128), or Combined (728) read-only."""

    def __init__(self, *, v3_datasets_dir: Path | None = None, v2_root: Path | None = None) -> None:
        self.v3_datasets_dir = v3_datasets_dir or (V3_ROOT / "datasets")
        self.v2_root = v2_root or (V3_ROOT.parent / "finresolve_benchmark_v2")

    def load_v2_summary(self) -> dict[str, Any]:
        """Read-only inspection of Benchmark V2 Financial Core (600 tasks)."""
        data_dir = self.v2_root / "data"
        # V2 stores tasks in data/core_v4 or data/ depending on layout
        manifest_candidates = [
            data_dir / "core_v4" / "manifest.json",
            data_dir / "manifest.json",
            self.v2_root / "manifest.json",
        ]
        manifest_path = next((p for p in manifest_candidates if p.is_file()), None)
        tasks_count = 600
        observed_data_id = V2_DATA_ID
        if manifest_path is not None:
            m = json.loads(manifest_path.read_text(encoding="utf-8"))
            observed_data_id = str(m.get("data_id") or V2_DATA_ID)
            tasks_count = int(m.get("total_tasks") or m.get("tasks") or 600)
        return {
            "dataset_family": "v2_financial_core",
            "dataset_version": "core_v4 / protocol2.2",
            "oracle_version": "oracle_v2",
            "task_count": tasks_count,
            "data_id": observed_data_id,
            "v2_root": str(self.v2_root),
            "available": self.v2_root.is_dir(),
            "scoring_compatible_with_v3_direct_merge": False,
            "notes": "Preserved intact; evaluated via V2 harness/adapter and reported separately from V3.",
        }

    def load_v3(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
        ds = self.v3_datasets_dir
        pub = [
            json.loads(line)
            for line in (ds / "public_tasks_v3.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        priv = [
            json.loads(line)
            for line in (ds / "evaluator_private_dev_val.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        locked_path = ds / "evaluator_private_locked.jsonl"
        if locked_path.is_file():
            priv.extend(
                json.loads(line)
                for line in locked_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            )
        manifest = json.loads((ds / "manifest.json").read_text(encoding="utf-8"))
        return pub, priv, manifest

    def describe_combined(self) -> dict[str, Any]:
        v2 = self.load_v2_summary()
        pub_v3, priv_v3, man_v3 = self.load_v3()
        return {
            "v2": v2,
            "v3": {
                "dataset_family": "v3_expansion",
                "dataset_version": man_v3.get("dataset_version"),
                "oracle_version": "oracle_v3.3.1",
                "task_count": len(pub_v3),
                "private_contracts_loaded": len(priv_v3),
                "public_tasks_sha256": man_v3["artifact_hashes"]["public_tasks_sha256"],
            },
            "combined_total_tasks": v2["task_count"] + len(pub_v3),
            "separate_reporting_required": True,
        }
