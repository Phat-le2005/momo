"""Unified V2 + V3 Actual Task Execution Registry & Capability Matrix (Prompt 18.6 V3.7.0).

Loads ACTUAL task records from:
  - Benchmark V2 Financial Core (`Phuc/finresolve_benchmark_v2/datasets/core_v4/`) -> 600 tasks
  - Benchmark V3 Agentic AI (`Phuc/finresolve_benchmark_v3/datasets/`) -> 128 tasks
  Total catalog = 728 tasks.

Strict Agent / Oracle Isolation (Section 7):
  - `UnifiedTaskRecord` carries ONLY public task input + structural metadata.
  - `EvaluatorContractStore` is Oracle-only and NEVER passed to Agent prompts, memory,
    routing context, tool payloads, or Gemini context.
  - `sanitize_public_task_for_agent()` enforces zero gold leakage.
"""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from ..v3_catalog import V2_DATA_ID, V3_ROOT

DatasetName = Literal["v2", "v3", "combined"]

FORBIDDEN_AGENT_LEAKAGE_KEYS = frozenset(
    {
        "expected_state_predicates",
        "acceptable_terminal_outcomes",
        "required_findings",
        "acceptable_findings",
        "forbidden_claims",
        "forbidden_effects",
        "fault_ledger",
        "expected_action",
        "expected_terminal_state",
        "evaluator_contract",
        "gold",
        "oracle_gold",
    }
)

CAPABILITY_STATES = frozenset(
    {
        "SUPPORTED_VERIFIED",
        "SUPPORTED_PREFLIGHT",
        "UNSUPPORTED_OBJECTIVE",
        "UNSUPPORTED_EXECUTION_MODE",
        "BLOCKED_RUNTIME_ADAPTER",
        "BLOCKED_MISSING_WORLD",
        "BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT",
        "BLOCKED_ENVIRONMENT",
    }
)

_PRODUCT_REGISTERED_OBJECTIVES_FALLBACK = frozenset(
    {"PAYMENT_SYNC", "PAYMENT_DELIVERY", "REFUND_REVIEW"}
)


class DatasetIntegrityError(RuntimeError):
    """Raised when V2 or V3 dataset hash / data_id verification fails."""


class GoldLeakageError(RuntimeError):
    """Raised when private evaluator gold fields leak into an agent-facing payload."""


def _sha256_file(path: Path) -> str:
    raw = path.read_bytes()
    # Normalize CRLF -> LF for cross-platform Windows/Linux Git checkout parity
    normalized = raw.replace(b"\r\n", b"\n")
    return hashlib.sha256(normalized).hexdigest()


def inspect_product_registered_objectives() -> set[str]:
    """Read actual registered objective codes from FinResolve backend."""
    backend_dir = V3_ROOT.parents[1] / "FinResolve" / "backend"
    bstr = str(backend_dir)
    if bstr not in sys.path:
        sys.path.insert(0, bstr)
    try:
        from app.ai_core.adaptive_objectives import DEFAULT_OBJECTIVES

        return {rule.objective.code for rule in DEFAULT_OBJECTIVES.rules}
    except Exception:
        return set(_PRODUCT_REGISTERED_OBJECTIVES_FALLBACK)


@dataclass(frozen=True)
class UnifiedTaskRecord:
    """Public-safe unified task record (NEVER holds private gold / expected answers)."""

    dataset_id: str
    task_id: str
    root_group_id: str
    split: str
    suite: str
    difficulty: str
    objective: str
    public_input: dict[str, Any]
    initial_world_ref: str | None
    event_schedule_ref: str | None
    runtime_compatibility: str
    compatibility_reason: str
    evaluator_contract_ref: str
    dataset_hash: str
    readiness_status: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def sanitize_public_task_for_agent(record: UnifiedTaskRecord) -> dict[str, Any]:
    """Return strictly public-safe input for FinResolve runtime and assert zero gold leakage."""
    payload = {
        "task_id": record.task_id,
        "dataset_id": record.dataset_id,
        "entrypoint": record.public_input.get("entrypoint"),
        "user_request": record.public_input.get("user_request"),
        "order_reference": record.public_input.get("order_reference"),
        "visible_entities": record.public_input.get("visible_entities"),
        "scope": record.public_input.get("scope"),
        "public_constraints": record.public_input.get("public_constraints", []),
        "attachments": record.public_input.get("attachments", []),
        "observable_incident": record.public_input.get("observable_incident"),
        "initial_observations": record.public_input.get("initial_observations", []),
    }
    assert_no_gold_leakage(payload)
    return payload


def assert_no_gold_leakage(obj: Any, *, path: str = "root") -> None:
    """Recursively verify that no private evaluator gold keys exist in an agent payload."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            k_str = str(k)
            if k_str in FORBIDDEN_AGENT_LEAKAGE_KEYS:
                raise GoldLeakageError(f"GOLD_LEAKAGE_DETECTED:{path}.{k_str}")
            assert_no_gold_leakage(v, path=f"{path}.{k_str}")
    elif isinstance(obj, (list, tuple)):
        for i, item in enumerate(obj):
            assert_no_gold_leakage(item, path=f"{path}[{i}]")


class EvaluatorContractStore:
    """Oracle-only private contract store. NEVER pass this object to Agent runtime."""

    def __init__(self) -> None:
        self._contracts: dict[str, dict[str, Any]] = {}
        self._sources: dict[str, str] = {}

    def register(self, task_id: str, contract: dict[str, Any], *, source_ref: str) -> None:
        self._contracts[task_id] = dict(contract)
        self._sources[task_id] = source_ref

    def get(self, task_id: str) -> dict[str, Any] | None:
        c = self._contracts.get(task_id)
        return dict(c) if c is not None else None

    def has(self, task_id: str) -> bool:
        return task_id in self._contracts

    def source_ref(self, task_id: str) -> str:
        return self._sources.get(task_id, "MISSING")

    def count(self) -> int:
        return len(self._contracts)


def _classify_v2_objective(family_id: str, variant: str, template_id: str) -> tuple[str, bool]:
    fam = family_id.lower()
    var = variant.lower()
    tpl = template_id.lower()
    is_refund = "refund" in fam or "refund" in var or "refund" in tpl
    is_delivery = "webhook" in fam or "delivery" in fam or "callback" in tpl
    is_sync = (
        "payment" in fam
        or "sync" in fam
        or "healthy" in fam
        or "dispute" in fam
        or "processing" in var
        or "mismatch" in fam
    )
    if is_refund:
        obj = "REFUND_REVIEW"
    elif is_delivery:
        obj = "PAYMENT_DELIVERY"
    elif is_sync:
        obj = "PAYMENT_SYNC"
    else:
        obj = "OTHER_FINANCIAL"

    exact_single_order = (
        obj in _PRODUCT_REGISTERED_OBJECTIVES_FALLBACK
        and "batch" not in tpl
        and "multi" not in tpl
    )
    return obj, exact_single_order


def _classify_v3_objective(suite: str, adapter_mode: str, has_schedule: bool, world_exists: bool) -> tuple[str, bool]:
    s = suite.lower()
    is_finance = any(k in s for k in ("payment", "financial", "refund", "autonomous_recovery"))
    if "webhook" in s or "delivery" in s:
        obj = "PAYMENT_DELIVERY"
    elif "refund" in s:
        obj = "REFUND_REVIEW"
    elif is_finance:
        obj = "PAYMENT_SYNC"
    else:
        obj = f"NON_PAYMENT_{suite.upper()}"
    exact_eligible = (
        world_exists
        and adapter_mode == "SIMULATOR_SQLITE"
        and obj in _PRODUCT_REGISTERED_OBJECTIVES_FALLBACK
        and not has_schedule
    )
    return obj, exact_eligible


class UnifiedDatasetRegistry:
    """Loads actual V2 Financial Core (600) + V3 Agentic AI (128) = 728 task records."""

    def __init__(
        self,
        *,
        v3_datasets_dir: Path | None = None,
        v2_root: Path | None = None,
        v2_dataset_dir: Path | None = None,
        v3_locked_contracts_path: Path | None = None,
    ) -> None:
        self.v3_datasets_dir = v3_datasets_dir or (V3_ROOT / "datasets")
        self.v2_root = v2_root or (V3_ROOT.parent / "finresolve_benchmark_v2")
        self.v2_dataset_dir = v2_dataset_dir or (self.v2_root / "datasets" / "core_v4")
        self.v3_locked_contracts_path = v3_locked_contracts_path or (
            self.v3_datasets_dir / "evaluator_private_locked.jsonl"
        )

    def ensure_v2_dataset(self, *, auto_generate: bool = False) -> dict[str, Any]:
        """Verify V2 corpus exists and matches V2_DATA_ID; optionally generate if absent."""
        manifest_path = self.v2_dataset_dir / "manifest.json"
        if not manifest_path.is_file():
            if not auto_generate:
                return {
                    "available": False,
                    "generated": False,
                    "data_id": None,
                    "expected_data_id": V2_DATA_ID,
                    "hash_verified": False,
                    "v2_dataset_dir": str(self.v2_dataset_dir),
                }
            bench_py = self.v2_root / "bench.py"
            gen_cmd = [
                sys.executable,
                str(bench_py),
                "generate",
                "--output",
                str(self.v2_dataset_dir),
            ]
            gen_res = subprocess.run(gen_cmd, capture_output=True, text=True, check=False)
            if gen_res.returncode != 0:
                raise DatasetIntegrityError(
                    f"V2 dataset generation failed (exit={gen_res.returncode}): {gen_res.stderr}"
                )
            val_cmd = [
                sys.executable,
                str(bench_py),
                "validate",
                "--dataset",
                str(self.v2_dataset_dir),
            ]
            val_res = subprocess.run(val_cmd, capture_output=True, text=True, check=False)
            if val_res.returncode != 0:
                raise DatasetIntegrityError(
                    f"V2 dataset validation failed (exit={val_res.returncode}): {val_res.stderr}"
                )

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        observed_id = str(manifest.get("data_id") or "")
        if observed_id != V2_DATA_ID:
            raise DatasetIntegrityError(
                f"V2_DATA_ID_MISMATCH: expected={V2_DATA_ID}, observed={observed_id}"
            )
        return {
            "available": True,
            "generated": auto_generate,
            "data_id": observed_id,
            "expected_data_id": V2_DATA_ID,
            "hash_verified": True,
            "v2_dataset_dir": str(self.v2_dataset_dir),
        }

    def load_v2_actual(
        self,
        *,
        registered_objectives: set[str] | None = None,
        verified_task_ids: set[str] | None = None,
    ) -> tuple[list[UnifiedTaskRecord], EvaluatorContractStore, dict[str, Any]]:
        """Load actual V2 JSONL task records & private contracts; verify data_id."""
        store = EvaluatorContractStore()
        manifest_path = self.v2_dataset_dir / "manifest.json"
        pub_path = self.v2_dataset_dir / "public" / "tasks.jsonl"
        priv_path = self.v2_dataset_dir / "evaluator_private" / "contracts.jsonl"
        if not manifest_path.is_file() or not pub_path.is_file() or not priv_path.is_file():
            return [], store, {
                "available": False,
                "task_count": 0,
                "data_id": None,
                "expected_data_id": V2_DATA_ID,
                "hash_verified": False,
                "error": "V2_CORPUS_NOT_GENERATED",
            }

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        observed_id = str(manifest.get("data_id") or "")
        if observed_id != V2_DATA_ID:
            raise DatasetIntegrityError(
                f"V2_DATA_ID_MISMATCH: expected={V2_DATA_ID}, observed={observed_id}"
            )

        reg_objs = registered_objectives or inspect_product_registered_objectives()
        ver_ids = verified_task_ids or set()

        pub_rows = [
            json.loads(line)
            for line in pub_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        priv_rows = [
            json.loads(line)
            for line in priv_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        priv_by_case = {str(r["case_id"]): r for r in priv_rows}

        records: list[UnifiedTaskRecord] = []
        for pub in pub_rows:
            cid = str(pub["case_id"])
            tid = f"V2-{cid}"
            priv = priv_by_case.get(cid)
            if priv is None:
                records.append(
                    UnifiedTaskRecord(
                        dataset_id="v2_financial_core",
                        task_id=tid,
                        root_group_id=tid,
                        split="unknown",
                        suite="unknown",
                        difficulty="unknown",
                        objective="UNKNOWN",
                        public_input=dict(pub),
                        initial_world_ref=None,
                        event_schedule_ref=None,
                        runtime_compatibility="BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT",
                        compatibility_reason="Missing V2 evaluator private contract.",
                        evaluator_contract_ref="MISSING",
                        dataset_hash=observed_id,
                        readiness_status="BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT",
                    )
                )
                continue

            contract_ref = f"v2:evaluator_private/contracts.jsonl#{cid}"
            store.register(tid, priv, source_ref=contract_ref)

            world_rel = priv.get("initial_world_ref")
            world_file = (
                self.v2_dataset_dir / "evaluator_private" / str(world_rel)
                if world_rel
                else None
            )
            world_exists = bool(world_file and world_file.is_file())
            has_schedule = bool(priv.get("event_schedule"))
            family = str(priv.get("family_id") or "financial_core")
            variant = str(priv.get("variant") or "")
            template_id = str(priv.get("template_id") or family)
            obj, exact_single = _classify_v2_objective(family, variant, template_id)

            if not world_exists:
                compat = "BLOCKED_MISSING_WORLD"
                reason = f"Missing V2 world file: {world_rel}"
            elif obj not in reg_objs:
                compat = "UNSUPPORTED_OBJECTIVE"
                reason = f"Objective {obj} not in FinResolve DEFAULT_OBJECTIVES ({sorted(reg_objs)})."
            elif not exact_single or has_schedule:
                compat = "UNSUPPORTED_EXECUTION_MODE"
                reason = "Multi-order/batch/event-scheduled V2 scenario outside exact-payment single-order runtime."
            else:
                compat = "SUPPORTED_VERIFIED" if tid in ver_ids else "SUPPORTED_PREFLIGHT"
                reason = f"Registered objective={obj}; V2 world verified."

            records.append(
                UnifiedTaskRecord(
                    dataset_id="v2_financial_core",
                    task_id=tid,
                    root_group_id=str(priv.get("root_group_id") or cid),
                    split=str(priv.get("split") or "development"),
                    suite=family,
                    difficulty="standard" if not has_schedule else "temporal",
                    objective=obj,
                    public_input=dict(pub),
                    initial_world_ref=str(world_file) if world_exists else None,
                    event_schedule_ref="EMBEDDED_IN_PRIVATE_CONTRACT" if has_schedule else None,
                    runtime_compatibility=compat,
                    compatibility_reason=reason,
                    evaluator_contract_ref=contract_ref,
                    dataset_hash=observed_id,
                    readiness_status=compat,
                )
            )

        return records, store, {
            "available": True,
            "task_count": len(records),
            "contracts_loaded": store.count(),
            "data_id": observed_id,
            "expected_data_id": V2_DATA_ID,
            "hash_verified": True,
            "v2_dataset_dir": str(self.v2_dataset_dir),
        }

    def load_v3_actual(
        self,
        *,
        registered_objectives: set[str] | None = None,
        verified_task_ids: set[str] | None = None,
    ) -> tuple[list[UnifiedTaskRecord], EvaluatorContractStore, dict[str, Any]]:
        """Load actual V3 JSONL task records & separate Oracle contract store; verify hashes."""
        ds = self.v3_datasets_dir
        manifest = json.loads((ds / "manifest.json").read_text(encoding="utf-8"))
        hashes = manifest.get("artifact_hashes") or {}

        pub_path = ds / "public_tasks_v3.jsonl"
        dev_val_path = ds / "evaluator_private_dev_val.jsonl"
        locked_path = self.v3_locked_contracts_path

        obs_pub_sha = _sha256_file(pub_path)
        exp_pub_sha = str(hashes.get("public_tasks_sha256") or "")
        if exp_pub_sha and obs_pub_sha != exp_pub_sha:
            raise DatasetIntegrityError(
                f"V3_PUBLIC_SHA_MISMATCH: expected={exp_pub_sha}, observed={obs_pub_sha}"
            )

        obs_dev_sha = _sha256_file(dev_val_path)
        exp_dev_sha = str(hashes.get("private_dev_val_sha256") or "")
        if exp_dev_sha and obs_dev_sha != exp_dev_sha:
            raise DatasetIntegrityError(
                f"V3_PRIVATE_DEV_VAL_SHA_MISMATCH: expected={exp_dev_sha}, observed={obs_dev_sha}"
            )

        locked_loaded = False
        locked_sha_verified = False
        store = EvaluatorContractStore()

        for line in dev_val_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                tid = str(obj["task_id"])
                store.register(tid, obj, source_ref=f"v3:evaluator_private_dev_val.jsonl#{tid}")

        if locked_path.is_file():
            obs_locked_sha = _sha256_file(locked_path)
            exp_locked_sha = str(hashes.get("private_locked_sha256") or "")
            if exp_locked_sha and obs_locked_sha != exp_locked_sha:
                raise DatasetIntegrityError(
                    f"V3_PRIVATE_LOCKED_SHA_MISMATCH: expected={exp_locked_sha}, observed={obs_locked_sha}"
                )
            locked_loaded = True
            locked_sha_verified = True
            for line in locked_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    obj = json.loads(line)
                    tid = str(obj["task_id"])
                    store.register(tid, obj, source_ref=f"v3:{locked_path.name}#{tid}")

        pub_rows = [
            json.loads(line)
            for line in pub_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        reg_objs = registered_objectives or inspect_product_registered_objectives()
        ver_ids = verified_task_ids or set()

        records: list[UnifiedTaskRecord] = []
        missing_contracts = 0
        for pub in pub_rows:
            tid = str(pub["task_id"])
            priv = store.get(tid)
            if priv is None:
                missing_contracts += 1
                # Infer split strictly from public metadata if present, else locked_or_open_world
                pub_split = str(pub.get("split") or "locked_or_open_world")
                records.append(
                    UnifiedTaskRecord(
                        dataset_id="v3_agentic_ai",
                        task_id=tid,
                        root_group_id=tid,
                        split=pub_split,
                        suite=str(pub.get("suite") or pub.get("category") or "holdout_opaque"),
                        difficulty=str(pub.get("difficulty") or "unknown"),
                        objective="UNKNOWN_LOCKED_CONTRACT",
                        public_input=dict(pub),
                        initial_world_ref=None,
                        event_schedule_ref=None,
                        runtime_compatibility="BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT",
                        compatibility_reason=(
                            "Local evaluator_private_locked.jsonl not provided; "
                            "locked_test/open_world_challenge contract missing."
                        ),
                        evaluator_contract_ref="MISSING",
                        dataset_hash=obs_pub_sha,
                        readiness_status="BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT",
                    )
                )
                continue

            suite = str(priv.get("suite") or "unknown")
            world_rel = priv.get("initial_world_ref")
            world_file = (ds / str(world_rel)) if world_rel else None
            world_exists = bool(world_file and world_file.is_file())
            adapter_mode = str(
                (priv.get("fault_specification") or {}).get("adapter_mode")
                or ("SIMULATOR_SQLITE" if world_exists else "SPEC_ONLY")
            )
            has_schedule = bool(priv.get("event_schedule"))
            obj, exact_elig = _classify_v3_objective(suite, adapter_mode, has_schedule, world_exists)
            raw_readiness = str(priv.get("readiness_status") or "")

            if not world_exists:
                compat = "BLOCKED_MISSING_WORLD"
                reason = f"Missing V3 world file: {world_rel}"
            elif adapter_mode == "SPEC_ONLY" or raw_readiness == "SPEC_ONLY":
                compat = "BLOCKED_ENVIRONMENT"
                reason = "Spec-only scenario without executable simulator world."
            elif raw_readiness == "BLOCKED_RUNTIME_ADAPTER":
                compat = "BLOCKED_RUNTIME_ADAPTER"
                reason = "Scenario requires runtime adapter capability not present in current FinResolve."
            elif obj not in reg_objs:
                compat = "UNSUPPORTED_OBJECTIVE"
                reason = f"Objective {obj} not in FinResolve DEFAULT_OBJECTIVES ({sorted(reg_objs)})."
            elif not exact_elig:
                compat = "UNSUPPORTED_EXECUTION_MODE"
                reason = "Event-scheduled or non-SIMULATOR_SQLITE mode outside exact-payment runtime."
            else:
                compat = "SUPPORTED_VERIFIED" if tid in ver_ids else "SUPPORTED_PREFLIGHT"
                reason = f"Registered objective={obj}; V3 world verified."

            records.append(
                UnifiedTaskRecord(
                    dataset_id="v3_agentic_ai",
                    task_id=tid,
                    root_group_id=str(priv.get("root_group_id") or tid),
                    split=str(priv.get("split") or "development"),
                    suite=suite,
                    difficulty=str(priv.get("difficulty") or "standard"),
                    objective=obj,
                    public_input=dict(pub),
                    initial_world_ref=str(world_file) if world_exists else None,
                    event_schedule_ref="EMBEDDED_IN_PRIVATE_CONTRACT" if has_schedule else None,
                    runtime_compatibility=compat,
                    compatibility_reason=reason,
                    evaluator_contract_ref=store.source_ref(tid),
                    dataset_hash=obs_pub_sha,
                    readiness_status=compat,
                )
            )

        return records, store, {
            "available": True,
            "task_count": len(records),
            "contracts_loaded": store.count(),
            "missing_contracts": missing_contracts,
            "locked_contracts_loaded": locked_loaded,
            "locked_sha_verified": locked_sha_verified,
            "public_tasks_sha256": obs_pub_sha,
            "private_dev_val_sha256": obs_dev_sha,
            "hash_verified": True,
        }

    def load_unified_catalog(
        self,
        *,
        dataset: DatasetName = "combined",
        split: str | None = None,
        verified_task_ids: set[str] | None = None,
    ) -> tuple[list[UnifiedTaskRecord], EvaluatorContractStore, dict[str, Any]]:
        """Load actual unified V2+V3 catalog (up to 728 tasks) with isolated Oracle store."""
        reg_objs = inspect_product_registered_objectives()
        all_records: list[UnifiedTaskRecord] = []
        merged_store = EvaluatorContractStore()
        meta: dict[str, Any] = {
            "dataset_selector": dataset,
            "split_filter": split,
            "registered_objectives": sorted(reg_objs),
        }

        if dataset in ("v2", "combined"):
            v2_recs, v2_store, v2_meta = self.load_v2_actual(
                registered_objectives=reg_objs,
                verified_task_ids=verified_task_ids,
            )
            all_records.extend(v2_recs)
            for rec in v2_recs:
                c = v2_store.get(rec.task_id)
                if c is not None:
                    merged_store.register(rec.task_id, c, source_ref=v2_store.source_ref(rec.task_id))
            meta["v2"] = v2_meta

        if dataset in ("v3", "combined"):
            v3_recs, v3_store, v3_meta = self.load_v3_actual(
                registered_objectives=reg_objs,
                verified_task_ids=verified_task_ids,
            )
            all_records.extend(v3_recs)
            for rec in v3_recs:
                c = v3_store.get(rec.task_id)
                if c is not None:
                    merged_store.register(rec.task_id, c, source_ref=v3_store.source_ref(rec.task_id))
            meta["v3"] = v3_meta

        if split and split.lower() not in ("all", "combined"):
            sp = split.lower()
            if sp in ("open_world", "open-world", "open_world_challenge"):
                all_records = [
                    r for r in all_records if r.split in ("open_world_challenge", "open_world")
                ]
            else:
                all_records = [r for r in all_records if r.split == sp]

        status_counts: dict[str, int] = {}
        split_counts: dict[str, int] = {}
        for r in all_records:
            status_counts[r.runtime_compatibility] = status_counts.get(r.runtime_compatibility, 0) + 1
            split_counts[r.split] = split_counts.get(r.split, 0) + 1

        supported_count = status_counts.get("SUPPORTED_VERIFIED", 0) + status_counts.get(
            "SUPPORTED_PREFLIGHT", 0
        )
        unsupported_count = status_counts.get("UNSUPPORTED_OBJECTIVE", 0) + status_counts.get(
            "UNSUPPORTED_EXECUTION_MODE", 0
        )
        blocked_count = (
            status_counts.get("BLOCKED_RUNTIME_ADAPTER", 0)
            + status_counts.get("BLOCKED_MISSING_WORLD", 0)
            + status_counts.get("BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT", 0)
            + status_counts.get("BLOCKED_ENVIRONMENT", 0)
        )

        meta.update(
            {
                "total_catalog_tasks": len(all_records),
                "contracts_loaded": merged_store.count(),
                "supported_tasks": supported_count,
                "unsupported_tasks": unsupported_count,
                "blocked_tasks": blocked_count,
                "status_counts": status_counts,
                "split_counts": split_counts,
            }
        )
        return all_records, merged_store, meta

    def export_capability_matrix_csv(
        self,
        records: list[UnifiedTaskRecord],
        output_path: Path,
    ) -> Path:
        """Write 728-task capability_matrix.csv for FINRESOLVE_CURRENT_LIVE."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "task_id",
            "dataset_id",
            "root_group_id",
            "split",
            "suite",
            "difficulty",
            "objective",
            "runtime_compatibility",
            "compatibility_reason",
            "evaluator_contract_ref",
            "dataset_hash",
            "readiness_status",
        ]
        with output_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for r in records:
                writer.writerow({k: getattr(r, k) for k in fieldnames})
        return output_path

    # ---- Backward-compatible V3.3-V3.6 methods ----

    def load_v2_summary(self) -> dict[str, Any]:
        """Read-only inspection of Benchmark V2 Financial Core (actual records if generated)."""
        manifest_candidates = [
            self.v2_dataset_dir / "manifest.json",
            self.v2_root / "data" / "core_v4" / "manifest.json",
            self.v2_root / "data" / "manifest.json",
            self.v2_root / "manifest.json",
        ]
        manifest_path = next((p for p in manifest_candidates if p.is_file()), None)
        pub_path = self.v2_dataset_dir / "public" / "tasks.jsonl"
        actual_records = 0
        if pub_path.is_file():
            actual_records = sum(
                1 for line in pub_path.read_text(encoding="utf-8").splitlines() if line.strip()
            )
        observed_data_id = V2_DATA_ID
        tasks_count = actual_records if actual_records > 0 else 600
        if manifest_path is not None:
            m = json.loads(manifest_path.read_text(encoding="utf-8"))
            observed_data_id = str(m.get("data_id") or V2_DATA_ID)
            if actual_records == 0:
                tasks_count = int(m.get("total_tasks") or m.get("tasks") or 600)
        return {
            "dataset_family": "v2_financial_core",
            "dataset_version": "core_v4 / protocol2.2",
            "oracle_version": "oracle_v2",
            "task_count": tasks_count,
            "actual_jsonl_records": actual_records,
            "corpus_generated": pub_path.is_file(),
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
        locked_path = self.v3_locked_contracts_path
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
                "oracle_version": "oracle_v3.7.0",
                "task_count": len(pub_v3),
                "private_contracts_loaded": len(priv_v3),
                "public_tasks_sha256": man_v3["artifact_hashes"]["public_tasks_sha256"],
            },
            "combined_total_tasks": v2["task_count"] + len(pub_v3),
            "separate_reporting_required": True,
        }
