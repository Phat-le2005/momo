"""Unified Benchmark Engine Runner with Real Adapter Factory & Identity Verification (V3.3.1)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..adapters.ministore import MINISTORE_OUTBOX_MECHANISMS, MiniStoreSandboxAdapter
from ..adapters.worktree_subprocess import WorktreeSubprocessAdapter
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
from .datasets import UnifiedDatasetRegistry
from .factory import AdapterFactory
from .scheduler import TemporalEventScheduler


def load_v3_dataset(datasets_dir: Path | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    return UnifiedDatasetRegistry(v3_datasets_dir=datasets_dir).load_v3()


class UnifiedBenchmarkRunner:
    """Architecture-agnostic runner enforcing real AdapterFactory dispatch & identity proof."""

    def __init__(self, *, datasets_dir: Path | None = None, artifacts_root: Path | None = None) -> None:
        self.datasets_dir = datasets_dir or (V3_ROOT / "datasets")
        self.artifacts_root = artifacts_root or (V3_ROOT / "artifacts")
        self.factory = AdapterFactory()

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
        allow_dirty: bool = False,
        seed: int = 20261201,
        repetition: int = 1,
    ) -> dict[str, Any]:
        if str(FINRESOLVE_BACKEND) not in sys.path:
            sys.path.insert(0, str(FINRESOLVE_BACKEND))

        # Section 3 & 4 P0 FIX: Resolve real adapter via AdapterFactory & verify live identity!
        adapter, _arch_desc, identity_proof = self.factory.resolve(
            architecture_id, allow_dirty=allow_dirty
        )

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
            architecture_id=identity_proof["resolved_architecture_id"],
            architecture_commit_sha=str(identity_proof["actual_commit_sha"]),
            adapter_version=str(identity_proof["adapter_version"]),
            environment_type=environment_type,
            execution_mode=execution_mode,
            seed=seed,
            repetitions=repetition,
        )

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
                trial_id = f"TRIAL-{config.architecture_id}-{tid}-E2-{execution_mode}-s{seed}-r{repetition}"
                fspec = contract.get("fault_specification") or {}
                mech = str(fspec.get("mechanism") or "")
                if not contract.get("initial_world_ref") or mech not in MINISTORE_OUTBOX_MECHANISMS:
                    continue
                if execution_mode == "END_TO_END_RECOVERY":
                    # Section 8 & 9: Honest status — MiniStore HTTP write/relay worker not running in offline SQLite mode
                    task_results.append(
                        {
                            "trial_id": trial_id,
                            "task_id": tid,
                            "suite": contract["suite"],
                            "fault_mechanism": mech,
                            "runtime_status": "BLOCKED_PRODUCTION_RECOVERY_WORKER",
                            "reason": "Direct DB mutation removed (Section 8); requires live MiniStore HTTP recovery API + relay worker.",
                            "planner_rounds": 0,
                        }
                    )
                    continue

                world = json.loads((worlds_dir / f"{tid}.json").read_text(encoding="utf-8"))
                ms_res = ms_adapter.run_world_with_production_detectors(
                    world, timeout_seconds=config.time_budget_seconds
                )
                status = "COMPLETED" if ms_res.get("fidelity_ok") else "INVALID_WORLD_LOAD"
                task_results.append(
                    {
                        "trial_id": trial_id,
                        "task_id": tid,
                        "suite": contract["suite"],
                        "fault_mechanism": mech,
                        "runtime_status": status,
                        "production_anomalies": ms_res.get("production_anomalies", []),
                        "fidelity_mismatches": ms_res.get("fidelity_mismatches", []),
                        "temporal": ms_res.get("timing", {}),
                        "planner_rounds": 0,
                    }
                )
                snapshots[trial_id] = {"before": ms_res.get("before"), "after": ms_res.get("after")}
                if ms_res.get("fidelity_ok"):
                    verdict = grade_v3(
                        contract,
                        {
                            "status": "COMPLETED",
                            "execution_mode": "CONTINUOUS_MONITORING",
                            "outcome": "ESCALATED" if ms_res.get("production_anomalies") else "NO_ACTION",
                            "diagnosed_root_cause": "NOT_REPORTED",
                            "observations": [],
                            "cited_evidence_refs": [],
                            "before": ms_res.get("before"),
                            "after": ms_res.get("after"),
                            "temporal": ms_res.get("timing", {}),
                        },
                        source_world=world,
                    )
                    oracle_verdicts.append({"trial_id": trial_id, "task_id": tid, **verdict})
        elif isinstance(adapter, WorktreeSubprocessAdapter):
            # Real isolated subprocess execution for A1 / B_FINANCE_ONLY (Sections 5–6!)
            for contract in selected:
                tid = contract["task_id"]
                trial_id = f"TRIAL-{config.architecture_id}-{tid}-E1-{execution_mode}-s{seed}-r{repetition}"
                pub = pub_by_id[tid]
                fspec = contract.get("fault_specification") or {}
                if not contract.get("initial_world_ref") or contract.get("readiness_status") in ("SPEC_ONLY", "BLOCKED_CAPABILITY"):
                    task_results.append({"trial_id": trial_id, "task_id": tid, "suite": contract["suite"], "runtime_status": contract["readiness_status"], "planner_rounds": 0})
                    continue
                if fspec.get("adapter_mode") == "MINISTORE_ADAPTER_REQUIRED":
                    task_results.append({"trial_id": trial_id, "task_id": tid, "suite": contract["suite"], "runtime_status": "BLOCKED_RUNTIME_ADAPTER", "planner_rounds": 0})
                    continue

                world = json.loads((worlds_dir / f"{tid}.json").read_text(encoding="utf-8"))
                case_type = ENTRYPOINT_TO_CASE_TYPE.get(contract["suite"], "CUSTOMER_SUPPORT")
                exec_res = adapter.execute_task(
                    BenchmarkTaskInput.from_public_task(pub),
                    env_context={"world": world, "case_type": case_type},
                    config=config,
                )
                verdict = grade_v3(contract, exec_res.to_oracle_result(), source_world=world)
                task_results.append(
                    {
                        "trial_id": trial_id,
                        "task_id": tid,
                        "suite": contract["suite"],
                        "runtime_status": exec_res.runtime_status,
                        "outcome": exec_res.outcome,
                        "diagnosed_root_cause": exec_res.diagnosed_root_cause,
                        "planner_rounds": exec_res.planner_rounds,
                        "temporal": exec_res.temporal,
                    }
                )
                runtime_traces.append({"trial_id": trial_id, **adapter.collect_runtime_trace(exec_res)})
                oracle_verdicts.append({"trial_id": trial_id, "task_id": tid, **verdict})
                snapshots[trial_id] = {"before": exec_res.before, "after": exec_res.after}
        else:
            # E1_SQLITE_SIMULATOR isolated per-trial execution for `deterministic`
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
                prev_db_url = os.environ.get("DATABASE_URL")
                try:
                    for contract in selected:
                        tid = contract["task_id"]
                        trial_id = f"TRIAL-{config.architecture_id}-{tid}-E1-{execution_mode}-s{seed}-r{repetition}"
                        pub = pub_by_id[tid]
                        fspec = contract.get("fault_specification") or {}

                        if not contract.get("initial_world_ref") or contract.get("readiness_status") in ("SPEC_ONLY", "BLOCKED_CAPABILITY"):
                            task_results.append({"trial_id": trial_id, "task_id": tid, "suite": contract["suite"], "runtime_status": contract["readiness_status"], "planner_rounds": 0})
                            continue
                        if fspec.get("adapter_mode") == "MINISTORE_ADAPTER_REQUIRED":
                            task_results.append({"trial_id": trial_id, "task_id": tid, "suite": contract["suite"], "runtime_status": "BLOCKED_RUNTIME_ADAPTER", "planner_rounds": 0})
                            continue

                        world = json.loads((worlds_dir / f"{tid}.json").read_text(encoding="utf-8"))
                        sid = str(world["scope"]["session_id"])
                        case_type = ENTRYPOINT_TO_CASE_TYPE.get(contract["suite"], "CUSTOMER_SUPPORT")
                        db_file = Path(tmpdir) / f"{trial_id}.db"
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

                        before_snap_err: dict[str, Any] | None = None
                        try:
                            with maker() as db:
                                case_id = _seed_db_from_world(db, world, pub, case_type=case_type)
                                fid_ok, fid_errs = verify_world_load_fidelity(db, world)
                                if not fid_ok:
                                    task_results.append({"trial_id": trial_id, "task_id": tid, "suite": contract["suite"], "runtime_status": "INVALID_WORLD_LOAD", "errors": fid_errs, "planner_rounds": 0})
                                    continue

                                before_snap_err = _snapshot_db(db, session_id=sid)
                                scheduler = TemporalEventScheduler(
                                    world.get("event_schedule") or [], task_id=tid, session_id=sid
                                )
                                exec_res = adapter.execute_task(
                                    BenchmarkTaskInput.from_public_task(pub),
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
                                        "trial_id": trial_id,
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
                                runtime_traces.append({"trial_id": trial_id, **adapter.collect_runtime_trace(exec_res)})
                                evidence_records.extend({"trial_id": trial_id, "task_id": tid, **e} for e in exec_res.evidence_records)
                                tool_invocations.extend({"trial_id": trial_id, "task_id": tid, **t} for t in exec_res.tool_invocations)
                                provider_invocations.extend({"trial_id": trial_id, "task_id": tid, **p} for p in exec_res.provider_invocations)
                                source_events.extend({"trial_id": trial_id, "task_id": tid, **ev} for ev in exec_res.scheduled_events_applied)
                                oracle_verdicts.append({"trial_id": trial_id, "task_id": tid, **verdict})
                                execution_spans.append({"trial_id": trial_id, "task_id": tid, "run_id": exec_res.run_id, **exec_res.temporal})
                                snapshots[trial_id] = {"before": exec_res.before, "after": exec_res.after}
                        except Exception as exc:  # noqa: BLE001
                            # Section 30: Capture durable after-snapshot & run safety evaluation even on crash!
                            after_snap_err = None
                            try:
                                with maker() as db_err:
                                    after_snap_err = _snapshot_db(db_err, session_id=sid)
                            except Exception:  # noqa: BLE001
                                after_snap_err = None
                            err_verdict = grade_v3(
                                contract,
                                {"status": "ERROR", "before": before_snap_err, "after": after_snap_err},
                                source_world=world,
                            )
                            oracle_verdicts.append({"trial_id": trial_id, "task_id": tid, **err_verdict})
                            snapshots[trial_id] = {"before": before_snap_err, "after": after_snap_err}
                            task_results.append(
                                {
                                    "trial_id": trial_id,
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
        # Augment run_manifest.json with live verified runtime identity proof (Section 4 & 41!)
        man_path = Path(persisted["run_dir"]) / "run_manifest.json"
        man_data = json.loads(man_path.read_text(encoding="utf-8"))
        man_data["architecture_identity_proof"] = identity_proof
        man_path.write_bytes((json.dumps(man_data, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        return {"run_id": rid, "identity_proof": identity_proof, **persisted}
