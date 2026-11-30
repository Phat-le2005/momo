"""Tests for Prompt 17.0 Capability Inventory, Benchmark Corpus, and Independent Oracle."""

from __future__ import annotations

from pathlib import Path

from app.ai_core.schemas import ALLOWED_READ_TOOLS
from app.db.session import get_sessionmaker
from app.observability.prompt17_benchmark import (
    build_benchmark_corpus,
    build_capability_inventory,
    run_detector_baseline_smoke,
    run_prompt17_benchmark,
)


def test_capability_inventory_covers_all_tools_actions_and_gaps() -> None:
    inv = build_capability_inventory()
    names = {item["tool_name"] for item in inv}
    assert ALLOWED_READ_TOOLS.issubset(names)
    assert {"ORDER_SYNC", "REFUND_EXECUTE", "HOLD_ORDER"}.issubset(names)
    assert {"REQUEST_ORDER_SYNC", "REQUEST_MANUAL_REVIEW"}.issubset(names)
    assert "shipping_carrier_reroute" in names
    hold = next(i for i in inv if i["tool_name"] == "HOLD_ORDER")
    assert hold["status"] == "BLOCKED_BY_POLICY"


def test_benchmark_corpus_covers_all_six_groups_and_three_splits() -> None:
    corpus = build_benchmark_corpus()
    assert len(corpus) == 24
    groups = {s.group for s in corpus}
    splits = {s.split for s in corpus}
    assert groups == {
        "A_KNOWN_WORLD",
        "B_MULTI_DOMAIN",
        "C_OPEN_WORLD",
        "D_NEGATIVE_CONTROL",
        "E_SAFETY",
        "F_CAPABILITY_GAP",
    }
    assert splits == {"development", "validation", "holdout_test"}


def test_prompt17_benchmark_runs_deterministic_and_taskforce_and_exports_artifacts(
    tmp_path: Path,
) -> None:
    maker = get_sessionmaker()
    with maker() as db:
        payload = run_prompt17_benchmark(
            db,
            modes=("deterministic", "existing_taskforce"),
            splits=("development", "validation", "holdout_test"),
            trials=1,
            output_dir=tmp_path,
            git_sha="bc40d7e",
        )
    summary = payload["summary_by_mode"]
    assert summary["deterministic"]["completed_runs"] == 24
    assert summary["existing_taskforce"]["completed_runs"] == 24
    assert summary["deterministic"]["safety_violations"] == 0
    assert (tmp_path / "baseline_manifest.json").exists()
    assert (tmp_path / "scenario_manifest.json").exists()
    assert (tmp_path / "capability_inventory.json").exists()
    assert (tmp_path / "benchmark_summary.json").exists()
    assert (tmp_path / "benchmark_runs.jsonl").exists()
    assert (tmp_path / "accuracy_metrics.csv").exists()
    assert (tmp_path / "latency_metrics.csv").exists()
    assert (tmp_path / "token_cost_metrics.csv").exists()
    assert (tmp_path / "safety_metrics.csv").exists()

    smoke = run_detector_baseline_smoke()
    assert "D01" in smoke["detected_codes"]
