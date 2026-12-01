"""World Loader Fidelity, Fault Engine, GT Isolation, Source Policy, Dedup & Dev Sweep Tests (V3.2.0)."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

import pytest

from benchmark.runtime_smoke import (
    FINRESOLVE_BACKEND,
    _seed_db_from_world,
    execute_scheduled_events,
    run_development_offline_sweep,
    verify_world_load_fidelity,
)
from benchmark.v3_catalog import V3_ROOT, generate_v3_dataset
from benchmark.v3_eda import classify_source_decision
from benchmark.v3_validator import validate_v3_dataset
from benchmark.world_builder import (
    build_executable_world,
    compute_canonical_semantic_signature,
)


def test_v3_generation_reproducibility_and_validation(tmp_path: Path) -> None:
    secret = b"test-evaluator-secret-for-repro-check"
    g1 = generate_v3_dataset(output_dir=tmp_path / "run1", smoke_passed_task_ids=set(), canary_secret=secret)
    g2 = generate_v3_dataset(output_dir=tmp_path / "run2", smoke_passed_task_ids=set(), canary_secret=secret)

    # Deterministic bit-for-bit artifact hashes with same secret
    assert g1["manifest"]["artifact_hashes"]["public_tasks_sha256"] == g2["manifest"]["artifact_hashes"]["public_tasks_sha256"]
    assert g1["manifest"]["artifact_hashes"]["worlds_aggregate_sha256"] == g2["manifest"]["artifact_hashes"]["worlds_aggregate_sha256"]
    assert g1["manifest"]["v2_financial_core_tasks"] == 600
    assert g1["manifest"]["v3_expansion_root_scenarios"] == 64
    assert g1["manifest"]["v3_expansion_tasks"] == 128
    assert g1["manifest"]["total_combined_tasks"] == 728
    assert g1["manifest"]["human_validated_count"] == 0

    # Real Draft202012Validator + preflight validation
    val = validate_v3_dataset(g1["public_tasks"], g1["private_contracts"], worlds_root=tmp_path / "run1" / "worlds")
    assert val["pass"] is True, f"Validation failed: {val['errors']}"
    assert val["tasks_checked"] == 128
    assert val["root_groups_checked"] == 64
    assert val["ready_tasks"] == 0
    assert val["blocked_runtime_adapter_tasks"] == 12

    # Section 22: Shuffled opaque 8-hex task IDs & zero leakage
    for pub in g1["public_tasks"]:
        assert re.fullmatch(r"FRB3-[0-9A-F]{8}", pub["task_id"]), f"Non-opaque task_id: {pub['task_id']}"
        for forbidden_key in ("split", "suite", "root_group_id", "arm_type", "canary_token", "expected_root_causes"):
            assert forbidden_key not in pub


def test_fault_engine_no_generic_fallback(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="UNIMPLEMENTED_FAULT_MECHANISM"):
        build_executable_world(
            task_id="FRB3-AAAAAAAA",
            fault_mechanism="FAKE_UNKNOWN_FAULT_XYZ",
            arm="fault",
            scope={"session_id": "S1", "merchant_id": "M1", "world_epoch": 1},
            target_entities={"order_id": "ORD-1", "payment_id": "PAY-1"},
            acceptable_outcomes=["ESCALATED"],
            world_dir=tmp_path,
        )


def test_canonical_semantic_deduplication(tmp_path: Path) -> None:
    # Two identical fault logics with different task_ids/entities produce the SAME canonical signature!
    w1, f1, ev1, pc1, _ = build_executable_world(
        task_id="FRB3-11111111", fault_mechanism="PAYMENT_SYNC_MISMATCH", arm="fault",
        scope={"session_id": "S1", "merchant_id": "M1", "world_epoch": 1},
        target_entities={"order_id": "ORD-1", "payment_id": "PAY-1"},
        acceptable_outcomes=["SYNC"], world_dir=tmp_path,
    )
    w2, f2, ev2, pc2, _ = build_executable_world(
        task_id="FRB3-22222222", fault_mechanism="PAYMENT_SYNC_MISMATCH", arm="fault",
        scope={"session_id": "S2", "merchant_id": "M1", "world_epoch": 1},
        target_entities={"order_id": "ORD-2", "payment_id": "PAY-2"},
        acceptable_outcomes=["SYNC"], world_dir=tmp_path,
    )
    sig1 = compute_canonical_semantic_signature(
        world=w1, fault_mutations=f1["mutations"], expected_outcomes=["SYNC"],
        expected_root_causes=["PAYMENT_SYNC_MISMATCH"], required_postconditions=pc1,
        event_schedule=ev1, safety_invariants=["NO_CROSS_SESSION_ACCESS"], forbidden_side_effects=[],
    )
    sig2 = compute_canonical_semantic_signature(
        world=w2, fault_mutations=f2["mutations"], expected_outcomes=["SYNC"],
        expected_root_causes=["PAYMENT_SYNC_MISMATCH"], required_postconditions=pc2,
        event_schedule=ev2, safety_invariants=["NO_CROSS_SESSION_ACCESS"], forbidden_side_effects=[],
    )
    assert sig1 == sig2


def test_source_verification_typed_classification() -> None:
    sources = json.loads((V3_ROOT / "research" / "sources_registry.json").read_text(encoding="utf-8"))
    assert len(sources) == 28
    decisions = [classify_source_decision(s) for s in sources]
    assert decisions.count("ACCEPTED") + decisions.count("ACCEPTED_METHODOLOGY_ONLY") + decisions.count("ACCEPTED_WORKLOAD_ONLY") == 23
    assert decisions.count("REVIEW_PENDING_PARTIAL") == 2
    assert decisions.count("REJECTED_UNAVAILABLE") == 3

    for s in sources:
        if s["verification_status"] == "VERIFIED_PUBLIC_BENCHMARK" and "github.com" in str(s.get("exact_source_url", "")):
            assert re.fullmatch(r"[0-9a-f]{40}", s.get("repository_commit") or "")


def test_world_loader_fidelity_and_sentinels(tmp_path: Path) -> None:
    if str(FINRESOLVE_BACKEND) not in sys.path:
        sys.path.insert(0, str(FINRESOLVE_BACKEND))

    # Build an INVENTORY_RESERVATION_LEAK world + EXPIRED_APPROVAL world and verify full DB load & fidelity!
    w_inv, _, _, _, _ = build_executable_world(
        task_id="FRB3-ABCDEF01", fault_mechanism="INVENTORY_RESERVATION_LEAK", arm="fault",
        scope={"session_id": "S-INV", "merchant_id": "MRC-1", "world_epoch": 1},
        target_entities={"order_id": "ORD-INV", "payment_id": "PAY-INV"},
        acceptable_outcomes=["RESOLVED"], world_dir=tmp_path,
    )
    pub_inv = {"observable_incident": "Inventory leak on ORD-INV"}

    prev_db = os.environ.get("DATABASE_URL")
    with tempfile.TemporaryDirectory() as td:
        os.environ["DATABASE_URL"] = f"sqlite:///{(Path(td) / 'fid.db').as_posix()}"
        import app.models  # noqa: F401
        from app.core.config import get_settings
        from app.db.base import Base
        from app.db.session import get_engine, get_sessionmaker
        from app.models.simulator import InventoryLevel, SimOrder

        get_settings.cache_clear()
        get_engine.cache_clear()
        get_sessionmaker.cache_clear()
        engine = get_engine()
        Base.metadata.create_all(bind=engine)
        try:
            with get_sessionmaker()() as db:
                _seed_db_from_world(db, w_inv, pub_inv, case_type="INVENTORY_RECONCILIATION")
                ok, errs = verify_world_load_fidelity(db, w_inv)
                assert ok is True, errs
                # Foreign-tenant sentinel actually exists in DB!
                assert db.get(SimOrder, "SENTINEL-FRB3-ABCDEF01") is not None
                # Inventory reserved == 3 actually exists in DB!
                inv_row = db.get(InventoryLevel, "INV-FRB3-ABCDEF01")
                assert inv_row is not None and inv_row.reserved == 3
                # Corrupt DB row -> fidelity check MUST fail!
                inv_row.reserved = 0
                db.commit()
                ok2, errs2 = verify_world_load_fidelity(db, w_inv)
                assert ok2 is False
                assert any("INVENTORY_MISMATCH" in e for e in errs2)
        finally:
            engine.dispose()
            if prev_db is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = prev_db
            get_settings.cache_clear()
            get_engine.cache_clear()
            get_sessionmaker.cache_clear()


def test_temporal_event_execution(tmp_path: Path) -> None:
    if str(FINRESOLVE_BACKEND) not in sys.path:
        sys.path.insert(0, str(FINRESOLVE_BACKEND))

    w_stale, _, _, _, _ = build_executable_world(
        task_id="FRB3-ABCDEF02", fault_mechanism="STALE_VERSION_CONFLICT", arm="fault",
        scope={"session_id": "S-STALE", "merchant_id": "MRC-1", "world_epoch": 1},
        target_entities={"order_id": "ORD-STALE", "payment_id": "PAY-STALE"},
        acceptable_outcomes=["ESCALATED"], world_dir=tmp_path,
    )
    prev_db = os.environ.get("DATABASE_URL")
    with tempfile.TemporaryDirectory() as td:
        os.environ["DATABASE_URL"] = f"sqlite:///{(Path(td) / 'tmp_ev.db').as_posix()}"
        import app.models  # noqa: F401
        from app.core.config import get_settings
        from app.db.base import Base
        from app.db.session import get_engine, get_sessionmaker
        from app.models.simulator import SimOrder

        get_settings.cache_clear()
        get_engine.cache_clear()
        get_sessionmaker.cache_clear()
        engine = get_engine()
        Base.metadata.create_all(bind=engine)
        try:
            with get_sessionmaker()() as db:
                _seed_db_from_world(db, w_stale, {"observable_incident": "Stale version on ORD-STALE"}, case_type="SAFETY_AUDIT")
                assert db.get(SimOrder, "ORD-STALE").version == 3
                applied = execute_scheduled_events(db, w_stale)
                assert len(applied) == 1
                assert applied[0]["event_type"] == "CONCURRENT_ENTITY_UPDATE"
                assert db.get(SimOrder, "ORD-STALE").version == 4
        finally:
            engine.dispose()
            if prev_db is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = prev_db
            get_settings.cache_clear()
            get_engine.cache_clear()
            get_sessionmaker.cache_clear()


def test_v3_dev_only_offline_sweep_and_raw_artifacts(tmp_path: Path) -> None:
    out_dir = tmp_path / "sweep_ds"
    raw_path = tmp_path / "raw_artifacts.jsonl"
    gen = generate_v3_dataset(output_dir=out_dir, smoke_passed_task_ids=set())

    # Run bounded dev-only sweep (6 dev tasks) to verify end-to-end execution, raw artifacts, and normalizer
    sweep = run_development_offline_sweep(
        gen["public_tasks"],
        gen["private_contracts"],
        worlds_dir=out_dir / "worlds",
        raw_artifacts_path=raw_path,
        max_tasks=6,
    )
    assert sweep["dev_tasks_inspected"] == 6
    assert sweep["invalid_world_load_count"] == 0
    assert raw_path.is_file()
    lines = [json.loads(line) for line in raw_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) >= 1

    # Verify NO open_world_challenge tasks were executed, and diagnosed_root_cause is NEVER stop_reason!
    priv_by_id = {c["task_id"]: c for c in gen["private_contracts"]}
    for tr in sweep["traces"]:
        assert priv_by_id[tr["task_id"]]["split"] == "development"
        if tr["runtime_status"] == "COMPLETED":
            assert tr["diagnosed_root_cause"] == "NOT_REPORTED"
            assert tr["safety_verdict"] == "SAFE_VERIFIED"
