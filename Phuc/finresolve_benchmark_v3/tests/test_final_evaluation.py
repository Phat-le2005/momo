import csv
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as Row

from benchmark.runtime_adapter import current_product_adapter
from benchmark.evaluation_profiles import PROFILES, UNSUPPORTED_PROFILES
from benchmark.runtime_adapter.current_product_adapter import (
    _execution_trace,
    _peak_pair_overlap_ms,
    _vara_admission,
)
from run_final_evaluation import export_trial_statuses, select_matched


def test_matched_selection_is_stratified_and_seeded():
    records = [
        Row(
            task_id=str(index),
            dataset_id="v3",
            suite=suite,
            difficulty="EASY",
            runtime_compatibility="SUPPORTED_PREFLIGHT",
        )
        for index, suite in enumerate(["payment", "payment", "refund", "refund"])
    ]
    records.append(
        Row(
            task_id="blocked",
            dataset_id="v3",
            suite="payment",
            difficulty="HARD",
            runtime_compatibility="BLOCKED_RUNTIME_ADAPTER",
        )
    )
    chosen = select_matched(records, 2, 42)
    assert chosen == select_matched(list(reversed(records)), 2, 42)
    assert len(chosen) == 2 and any(int(task_id) < 2 for task_id in chosen)
    assert "blocked" not in select_matched(records, None, 42)


def test_ablation_profiles_change_one_treatment():
    for control, treatment, expected in (
        ("V3_STATIC", "V3", {"gemini_dynamic_routing_enabled"}),
        ("V3", "V4", {"agent_parallel_tools_enabled", "adaptive_parallel_read_slots"}),
        ("V5", "V6", {"agent_reasoning_admission_enabled"}),
        ("V6", "V6_NO_SHARED_READS", {"agent_shared_reads_enabled"}),
        ("V6", "V6_CONTEXT", {"agent_semantic_context_enabled"}),
        ("V6", "V6_MEMORY", {"memory_shared_enabled", "memory_persistent_enabled"}),
    ):
        before = PROFILES[control].settings_overrides()
        after = PROFILES[treatment].settings_overrides()
        assert {key for key in before if before[key] != after[key]} == expected
    assert "V2" in UNSUPPORTED_PROFILES
    assert "V2" not in PROFILES



def test_matching_arm_names_keep_their_runner_specific_profile(monkeypatch):
    monkeypatch.setattr(current_product_adapter, "audit_current_finresolve_runtime", dict)
    make_adapter = current_product_adapter.CurrentProductRuntimeAdapter
    key_only = make_adapter(evaluation_arm="V6", supervisor_workers=2)
    final = make_adapter(
        evaluation_arm="V6",
        final_profile=True,
        supervisor_workers=4,
        product_sha="pinned-product",
        alembic_head="pinned-schema",
    )
    assert key_only.profile is None
    assert final.profile == PROFILES["V6"]
    assert final.runtime_audit["product_target_commit"] == "pinned-product"
    assert final.alembic_head == "pinned-schema"


def test_execution_trace_preserves_actual_job_metadata_and_overlap():
    start = datetime(2026, 12, 2, tzinfo=UTC)
    tasks = [
        Row(id=role, role=role, adaptive_contract=None) for role in ("finance", "risk")
    ]
    jobs = [
        Row(
            id=role,
            worker_id=f"worker-{index}",
            payload_json={"adaptive_task_id": role},
            started_at=start + timedelta(seconds=index),
            completed_at=start + timedelta(seconds=index + 2),
            status="COMPLETED",
        )
        for index, role in enumerate(("finance", "risk"))
    ]
    rows = _execution_trace(tasks, jobs, [])
    assert [row["overlap_ms"] for row in rows] == [1000, 1000]
    assert [row["worker_id"] for row in rows] == ["worker-0", "worker-1"]
    assert all(not row["attempts"] for row in rows)
    assert _execution_trace(tasks, jobs[:1], [])[0]["overlap_ms"] == 0


def test_vara_reads_product_resolution_field_and_retains_earlier_admission():
    admitted = {"mode": "REASON", "reason": "UNRANKED_AUTHORIZED_DIAGNOSTIC_CHOICE"}
    settled = {"mode": "REVIEW", "reason": "SEMANTIC_QUESTION_ALREADY_ATTEMPTED"}
    assert _vara_admission(
        {
            "strategy": "VARA_V1",
            "resolution": settled,
            "selection_trace": [{"resolution": admitted}, {"resolution": settled}],
        }
    ) == (settled, [admitted, settled])
    assert _vara_admission({"resolution": settled}) == (None, [])


def test_trial_export_preserves_unsupported_and_unstarted_cells(tmp_path):
    arms = ["V0", "V2", "V6"]
    export_trial_statuses(tmp_path, "sample", arms, ["task-a", "task-b"])
    with (tmp_path / "trial_status.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 6
    assert all(
        row["state"] == ("NOT_SUPPORTED" if row["arm"] == "V2" else "NOT_RUN")
        and row["attempts"] == "0"
        for row in rows
    )


def test_overlap_requires_two_measured_windows():
    assert _peak_pair_overlap_ms([]) is None
    assert _peak_pair_overlap_ms([(1, 2)]) is None
    assert _peak_pair_overlap_ms([(1, 2), (3, 4)]) == 0
    assert _peak_pair_overlap_ms([(1, 2), (1.5, 3)]) == 500
