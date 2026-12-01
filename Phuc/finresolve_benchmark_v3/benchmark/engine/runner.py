"""Unified Benchmark Engine Runner (Sections 4, 30, 31, 36, 42)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..adapters.deterministic import DeterministicFinResolveAdapter
from ..adapters.ministore import MINISTORE_OUTBOX_MECHANISMS, MiniStoreSandboxAdapter
from ..oracle_v3 import grade_v3
from ..runtime_smoke import (
    ENTRYPOINT_TO_CASE_TYPE,
    FINRESOLVE_BACKEND,
    _seed_db_from_world,
    _snapshot_db,
    verify_world_load_fidelity,
)
from ..v3_catalog import V3_DATASET_VERSION, V3_ROOT
from .artifacts import ArtifactStore
from .contracts import (
    BenchmarkRunConfig,
    BenchmarkTaskInput,
    EnvironmentType,
    ExecutionMode,
)
from .registry import ArchitectureRegistry
from .scheduler import TemporalEventScheduler


def load_v3_dataset(datasets_dir: Path | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    ds = datasets_dir or (V3_ROOT / "datasets")
    pub = [json.loads(line) for line in (ds / "public_tasks_v3.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    priv = [json.loads(line) for line in (ds / "evaluator_private_dev_val.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    locked_path = ds / "evaluator_private_locked.jsonl"
    if locked_path.is_file():
        priv.extend(json.loads(line) for line in locked_path.read_text(encoding="utf-8").splitlines() if line.strip())
    manifest = json.loads((ds / "manifest.json").read_text(encoding="utf-8"))
    return pub, priv, manifest


class UnifiedBenchmarkRunner:
    """Architecture-agnostic 14-step trial lifecycle runner with full raw artifact persistence."""

    def __init__(self, *, datasets_dir: Path | None = None, artifacts_root: Path | None = None) -> None:
        self.datasets_dir = datasets_dir or (V3_ROOT / "datasets")
        self.artifacts_root = artifacts_root or (V3_ROOT / "artifacts")
        self.arch_registry = ArchitectureRegistry()

    def run_batch(
        self,
        *,
        architecture_id: str = "deterministic",
        split: str = "development",
        suite: str | None = None,
        execution_mode: ExecutionMode = "INVESTIGATION_ONLY",
        environment_type: EnvironmentType = "E1_SQLITE_SIMULATOR",
        limit: int | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        if str(FINRESOLVE_BACKEND) not in sys.path:
            sys.path.insert(0, str(FINRESOLVE_BACKEND))

        arch_desc = self.arch_registry.get(architecture_id)
        pub_tasks, priv_contracts, manifest = load_v3_dataset(self.datasets_dir)
        pub_by_id = {t["task_id"]: t for t in pub_tasks}

        selected = [
            c for c in priv_contracts
            if c["split"] == split and (suite is None or c["suite"] == suite)
        ]
        if limit is not None:
            selected = selected[:limit]

        rid = run_id or f"run_{architecture_id}_{split}_{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"
        config = BenchmarkRunConfig(
            dataset_version=manifest.get("dataset_version", V3_DATASET_VERSION),
            dataset_hash=manifest["artifact_hashes"]["public_tasks_sha256"],
            selected_split=split,
            selected_suite=suite,
            architecture_id=architecture_id,
            architecture_commit_sha=arch_desc.commit_sha,
            adapter_version=DeterministicFinResolveAdapter.ADAPTER_VERSION
            if environment_type == "E1_SQLITE_SIMULATOR"
            else MiniStoreSandboxAdapter.ADAPTER_VERSION,
            environment_type=environment_type,
            execution_mode=execution_mode,
        )

        adapter = DeterministicFinResolveAdapter()
        ms_adapter = MiniStoreSandboxAdapter()
        worlds_dir = self.datasets_dir / "worlds"

        task_results: list[dict[str, Any]] = []
        runtime_traces: list[dict[str, Any]] = []
        evidence_records: list[dict[str, Any]] = []
        provider_invocations: list[dict[str, Any]] = []
        tool_invocations: list[dict[str, Any]] = []
        source_events: list[dict[str, Any]] = []
        oracle_verdicts: list[dict[str, Any]] = []
        execution_spans: list[dict[str, Any]] = []
        snapshots: dict[str, dict[str, Any]] = {}

        if environment_type == "E2_MINISTORE_SANDBOX":
            for contract in selected:
                tid = contract["task_id"]
                fspec = contract.get("fault_specification") or {}
                mech = str(fspec.get("mechanism") or "")
                if not contract.get("initial_world_ref") or mech not in MINISTORE_OUTBOX_MECHANISMS:
                    continue
                world = json.loads((worlds_dir / f"{tid}.json").read_text(encoding="utf-8"))
                ms_res = ms_adapter.run_world_in_sandbox(
                    world,
                    execution_mode=execution_mode,
                    run_recovery_control=(execution_mode == "END_TO_END_RECOVERY"),
                )
                status = "COMPLETED" if ms_res.get("fidelity_ok") else "INVALID_WORLD_LOAD"
                task_results.append(
                    {
                        "task_id": tid,
                        "suite": contract["suite"],
                        "fault_mechanism": mech,
                        "runtime_status": status,
                        "detected_anomalies": ms_res.get("detected_anomalies", []),
                        "recovery_executed": ms_res.get("recovery_executed", False),
                        "fidelity_mismatches": ms_res.get("fidelity_mismatches", []),
                        "temporal": {"actual_wall_clock_ms": 0.0},
                        "planner_rounds": 0,
                    }
                )
                snapshots[tid] = {"before": ms_res.get("before"), "after": ms_res.get("after")}
                if ms_res.get("fidelity_ok"):
                    outcome = "EVENT_REDELIVERED" if ms_res.get("recovery_executed") else "ESCALATED"
                    verdict = grade_v3(
                        contract,
                        {
                            "status": "COMPLETED",
                            "outcome": outcome,
                            "diagnosed_root_cause": "NOT_REPORTED",
                            "observations": [],
                            "cited_evidence_refs": [],
                            "before": ms_res.get("before"),
                            "after": ms_res.get("after"),
                        },
                        source_world=world,
                    )
                    oracle_verdicts.append({"task_id": tid, **verdict})
        else:
            # E1_SQLITE_SIMULATOR isolated per-trial execution
            with tempfile.TemporaryDirectory() as tmpdir:
                prev_db_url = os.environ.get("DATABASE_URL")
                try:
                    for contract in selected:
                        tid = contract["task_id"]
                        pub = pub_by_id[tid]
                        fspec = contract.get("fault_specification") or {}

                        if not contract.get("initial_world_ref") or contract.get("readiness_status") in ("SPEC_ONLY", "BLOCKED_CAPABILITY"):
                            task_results.append({"task_id": tid, "suite": contract["suite"], "runtime_status": contract["readiness_status"], "planner_rounds": 0})
                            continue
                        if fspec.get("adapter_mode") == "MINISTORE_ADAPTER_REQUIRED":
                            task_results.append({"task_id": tid, "suite": contract["suite"], "runtime_status": "BLOCKED_RUNTIME_ADAPTER", "planner_rounds": 0})
                            continue

                        world = json.loads((worlds_dir / f"{tid}.json").read_text(encoding="utf-8"))
                        sid = str(world["scope"]["session_id"])
                        case_type = ENTRYPOINT_TO_CASE_TYPE.get(contract["suite"], "CUSTOMER_SUPPORT")
                        db_file = Path(tmpdir) / f"{tid}.db"
                        os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"

                        import app.models  # noqa: F401
                        from app.core.config import get_settings
                        from app.db.base import Base
                        from app.db.session import get_engine, get_sessionmaker

                        get_settings.cache_clear()
                        get_engine.cache_clear()
                        get_sessionmaker.cache_clear()
                        engine = get_engine()
                        Base.metadata.create_all(bind=engine)
                        maker = get_sessionmaker()

                        try:
                            with maker() as db:
                                case_id = _seed_db_from_world(db, world, pub, case_type=case_type)
                                fid_ok, fid_errs = verify_world_load_fidelity(db, world)
                                if not fid_ok:
                                    task_results.append({"task_id": tid, "suite": contract["suite"], "runtime_status": "INVALID_WORLD_LOAD", "errors": fid_errs, "planner_rounds": 0})
                                    continue

                                scheduler = TemporalEventScheduler(
                                    world.get("event_schedule") or [], task_id=tid, session_id=sid
                                )
                                task_input = BenchmarkTaskInput.from_public_task(pub)
                                exec_res = adapter.execute_task(
                                    task_input,
                                    env_context={
                                        "db": db,
                                        "case_id": case_id,
                                        "scheduler": scheduler,
                                        "snapshot_fn": _snapshot_db,
                                    },
                                    config=config,
                                )
                                verdict = grade_v3(contract, exec_res.to_oracle_result(), source_world=world)

                                task_results.append(
                                    {
                                        "task_id": tid,
                                        "suite": contract["suite"],
                                        "runtime_status": exec_res.runtime_status,
                                        "outcome": exec_res.outcome,
                                        "diagnosed_root_cause": exec_res.diagnosed_root_cause,
                                        "planner_rounds": exec_res.planner_rounds,
                                        "actual_provider_requests": exec_res.actual_provider_requests,
                                        "temporal": exec_res.temporal,
                                        "unreached_events": scheduler.unreached_events(),
                                    }
                                )
                                runtime_traces.append(adapter.collect_runtime_trace(exec_res))
                                evidence_records.extend({"task_id": tid, **e} for e in exec_res.evidence_records)
                                tool_invocations.extend({"task_id": tid, **t} for t in exec_res.tool_invocations)
                                provider_invocations.extend({"task_id": tid, **p} for p in exec_res.provider_invocations)
                                source_events.extend({"task_id": tid, **ev} for ev in exec_res.scheduled_events_applied)
                                oracle_verdicts.append({"task_id": tid, **verdict})
                                execution_spans.append({"task_id": tid, "run_id": exec_res.run_id, **exec_res.temporal})
                                snapshots[tid] = {"before": exec_res.before, "after": exec_res.after}
                        except Exception as exc:  # noqa: BLE001
                            # Section 30: Single trial exception NEVER aborts the batch!
                            task_results.append(
                                {
                                    "task_id": tid,
                                    "suite": contract["suite"],
                                    "runtime_status": "RUNTIME_ERROR",
                                    "error_category": "AGENT_FAILURE",
                                    "error_message": str(exc),
                                    "planner_rounds": 0,
                                }
                            )
                        finally:
                            engine.dispose()
                finally:
                    if prev_db_url is None:
                        os.environ.pop("DATABASE_URL", None)
                    else:
                        os.environ["DATABASE_URL"] = prev_db_url
                    get_settings.cache_clear()
                    get_engine.cache_clear()
                    get_sessionmaker.cache_clear()

        store = ArtifactStore(self.artifacts_root, rid)
        persisted = store.persist_run(
            config=config,
            v3_root=V3_ROOT,
            task_results=task_results,
            runtime_traces=runtime_traces,
            evidence_records=evidence_records,
            provider_invocations=provider_invocations,
            tool_invocations=tool_invocations,
            source_events=source_events,
            oracle_verdicts=oracle_verdicts,
            execution_spans=execution_spans,
            snapshots=snapshots,
        )
        return {"run_id": rid, **persisted}
