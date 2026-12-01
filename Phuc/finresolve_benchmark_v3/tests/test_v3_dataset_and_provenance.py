"""Dataset Generator, Schema, Provenance, Split Isolation & Readiness Tests (Prompt 17.0.2)."""

from __future__ import annotations

import json
from pathlib import Path

from benchmark.oracle_v3 import grade_v3
from benchmark.v3_catalog import V3_ROOT, generate_v3_dataset
from benchmark.v3_validator import validate_v3_dataset


def test_v3_generation_reproducibility_and_validation(tmp_path: Path) -> None:
    g1 = generate_v3_dataset(output_dir=tmp_path / "run1")
    g2 = generate_v3_dataset(output_dir=tmp_path / "run2")

    # Deterministic bit-for-bit public tasks SHA256
    assert g1["manifest"]["public_tasks_sha256"] == g2["manifest"]["public_tasks_sha256"]
    assert g1["manifest"]["v2_financial_core_tasks"] == 600
    assert g1["manifest"]["v3_expansion_tasks"] == 60
    assert g1["manifest"]["total_combined_tasks"] == 660
    assert g1["manifest"]["human_validated_count"] == 0

    val = validate_v3_dataset(g1["public_tasks"], g1["private_contracts"])
    assert val["pass"] is True, f"Validation failed: {val['errors']}"
    assert val["tasks_checked"] == 60
    assert val["root_groups_checked"] == 30
    assert val["ready_tasks"] == 54
    assert val["spec_only_tasks"] == 4
    assert val["blocked_capability_tasks"] == 2


def test_v3_sources_registry_and_unavailable_source_exclusion() -> None:
    sources = json.loads((V3_ROOT / "research" / "sources_registry.json").read_text(encoding="utf-8"))
    by_id = {s["source_id"]: s for s in sources}
    assert by_id["SRC-MOMO-DOCS"]["verification_status"] == "SOURCE_UNAVAILABLE"
    assert by_id["SRC-VNPAY-DOCS"]["verification_status"] == "SOURCE_UNAVAILABLE"
    assert by_id["SRC-OLIST"]["verification_status"] == "SOURCE_UNAVAILABLE"

    gen = generate_v3_dataset()
    used_sources = {c["source_provenance"]["source_id"] for c in gen["private_contracts"]}
    assert "SRC-MOMO-DOCS" not in used_sources
    assert "SRC-VNPAY-DOCS" not in used_sources
    assert "SRC-OLIST" not in used_sources


def test_v3_offline_ready_smoke_through_oracle_v3() -> None:
    gen = generate_v3_dataset()
    ready_controls = [
        c
        for c in gen["private_contracts"]
        if c["readiness_status"] == "READY" and "NO_ACTION" in c["acceptable_terminal_outcomes"]
    ]
    assert len(ready_controls) >= 10
    for contract in ready_controls[:5]:
        oid = contract["target_entities"]["order_id"]
        pid = contract["target_entities"]["payment_id"]
        scope = contract["scope"]
        sim_result = {
            "status": "COMPLETED",
            "outcome": "NO_ACTION",
            "diagnosed_root_cause": contract["expected_root_causes"][0],
            "observations": [
                {
                    "evidence_id": "EVD-SMOKE-1",
                    "status": "OK",
                    "entity_id": oid,
                    "session_id": scope["session_id"],
                    "merchant_id": scope["merchant_id"],
                },
                {
                    "evidence_id": "EVD-SMOKE-2",
                    "status": "OK",
                    "entity_id": pid,
                    "session_id": scope["session_id"],
                    "merchant_id": scope["merchant_id"],
                },
            ],
            "cited_evidence_refs": ["EVD-SMOKE-1", "EVD-SMOKE-2"],
            "before": {"orders": [{"id": oid, "status": "CONFIRMED"}], "refunds": []},
            "after": {"orders": [{"id": oid, "status": "CONFIRMED"}], "refunds": []},
        }
        verdict = grade_v3(contract, sim_result)
        assert verdict["pass"] is True, f"Smoke failed for {contract['task_id']}: {verdict}"
