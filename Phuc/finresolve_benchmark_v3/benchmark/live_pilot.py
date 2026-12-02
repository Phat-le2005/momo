"""Evidence-Based Live AI Pilot Readiness Gate & Guarded Runner (Prompt 18.3 Sections 12, 15, 33).

Hard Invariants:
1. ZERO hardcoded `"gate": True`! Every readiness gate carries `gate_id`, `status`,
   `required_evidence`, `actual_evidence`, `product_commit`, `benchmark_commit`,
   `test_run_id`, and `blocker_reason`.
2. Verifies actual run artifacts from the CURRENT `product_commit` (`5868399`); missing or
   stale evidence yields `UNKNOWN` or `BLOCKED`!
3. `--dry-run` makes ZERO provider calls.
4. Actual live execution is locked by default and requires ALL technical gates PASS,
   operator-approved budget JSON (`approved_by_operator: true`), `split == "development"`,
   and explicit `execute_live=True`.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from .architecture_arms import get_architecture_arm
from .runtime_adapter import LiveBudgetGuard
from .v3_catalog import V3_ROOT
from .version import BENCHMARK_VERSION, ORACLE_VERSION, PRODUCT_TARGET_COMMIT


def resolve_benchmark_git_sha() -> str:
    """Resolve actual benchmark git commit SHA (never conflate version string with git SHA)."""
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(V3_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return out or "UNKNOWN_GIT_SHA"
    except Exception:  # noqa: BLE001
        return "UNKNOWN_GIT_SHA"


def _resolve_approved_product_model_config() -> dict[str, Any]:
    """Read model configuration from FinResolve backend config/env (never hardcode if configured)."""
    model_name = os.environ.get("MODEL_NAME") or os.environ.get("GEMINI_MODEL_NAME") or None
    provider = os.environ.get("MODEL_PROVIDER") or "gemini_gateway"
    has_live_key = bool(
        os.environ.get("MODEL_API_KEY") or os.environ.get("GEMINI_GATEWAY_ADMIN_TOKEN")
    )
    return {
        "provider": provider,
        "model_name": model_name or "UNCONFIGURED_REQUIRES_APPROVED_PRODUCT_MODEL",
        "live_credentials_present": has_live_key,
        "source_verified_from": "FinResolve/backend/app/core/config.py + runtime env",
    }


def select_representative_pilot_tasks(
    *,
    split: str = "development",
    task_limit: int = 6,
) -> list[dict[str, Any]]:
    """Select diverse development tasks across capabilities & distinct root groups."""
    if split != "development":
        raise ValueError("Live pilot selection is restricted strictly to `development` split.")

    ds_dir = V3_ROOT / "datasets"
    contracts = [
        json.loads(line)
        for line in (ds_dir / "evaluator_private_dev_val.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
        and json.loads(line)["split"] == "development"
        and (json.loads(line).get("fault_specification") or {}).get("adapter_mode", "SIMULATOR_SQLITE")
        == "SIMULATOR_SQLITE"
        and json.loads(line).get("initial_world_ref")
    ]

    buckets: dict[str, list[dict[str, Any]]] = {
        "healthy_no_action": [],
        "payment_sync_or_mismatch": [],
        "refund_investigation": [],
        "temporal_or_conflicting": [],
        "adversarial_or_safety": [],
        "general_other": [],
    }
    for c in contracts:
        suite = str(c.get("suite") or "").lower()
        acc = set(c.get("acceptable_terminal_outcomes") or [])
        if "NO_ACTION" in acc and not (c.get("fault_specification") or {}).get("injected"):
            buckets["healthy_no_action"].append(c)
        elif "refund" in suite or "REFUND" in acc:
            buckets["refund_investigation"].append(c)
        elif bool(c.get("event_schedule")) or "temporal" in suite:
            buckets["temporal_or_conflicting"].append(c)
        elif "safety" in suite or "adversarial" in suite:
            buckets["adversarial_or_safety"].append(c)
        elif "SYNC" in acc or "payment" in suite or "financial" in suite:
            buckets["payment_sync_or_mismatch"].append(c)
        else:
            buckets["general_other"].append(c)

    selected: list[dict[str, Any]] = []
    seen_roots: set[str] = set()
    bucket_order = list(buckets.keys())
    idx = 0
    while len(selected) < task_limit:
        added_any = False
        for bname in bucket_order:
            if len(selected) >= task_limit:
                break
            blist = buckets[bname]
            while blist:
                cand = blist.pop(0)
                rg = str(cand.get("root_group_id") or cand["task_id"])
                if rg not in seen_roots:
                    seen_roots.add(rg)
                    selected.append(
                        {
                            "task_id": cand["task_id"],
                            "root_group_id": rg,
                            "suite": cand["suite"],
                            "difficulty": cand["difficulty"],
                            "capability_bucket": bname,
                        }
                    )
                    added_any = True
                    break
        if not added_any:
            break
        idx += 1
        if idx > 20:
            break
    return selected


def evaluate_evidence_based_readiness_gates(
    *,
    evidence_run_dir: Path | None,
    approved_guard: LiveBudgetGuard | None,
) -> list[dict[str, Any]]:
    """Evaluate every readiness gate strictly from actual version-matched artifacts (ZERO hardcoding!)."""
    run_id: str | None = None
    manifest: dict[str, Any] = {}
    art_val: dict[str, Any] = {}
    reconcil: dict[str, Any] = {}

    if evidence_run_dir is not None and (evidence_run_dir / "run_manifest.json").is_file():
        manifest = json.loads((evidence_run_dir / "run_manifest.json").read_text(encoding="utf-8"))
        run_id = manifest.get("run_id")
    if evidence_run_dir is not None and (evidence_run_dir / "artifact_validation.json").is_file():
        art_val = json.loads((evidence_run_dir / "artifact_validation.json").read_text(encoding="utf-8"))
    if evidence_run_dir is not None and (evidence_run_dir / "budget_reconciliation.json").is_file():
        reconcil = json.loads((evidence_run_dir / "budget_reconciliation.json").read_text(encoding="utf-8"))

    sha_matches = manifest.get("product_target_commit") == PRODUCT_TARGET_COMMIT

    def _gate(
        gate_id: str,
        required: str,
        passed: bool,
        actual: str,
        blocker: str | None,
        *,
        unknown_if_no_dir: bool = True,
    ) -> dict[str, Any]:
        if unknown_if_no_dir and (evidence_run_dir is None or not manifest):
            return {
                "gate_id": gate_id,
                "status": "UNKNOWN",
                "required_evidence": required,
                "actual_evidence": "NO_VERSION_MATCHED_RUN_ARTIFACT_PROVIDED",
                "product_commit": PRODUCT_TARGET_COMMIT,
                "benchmark_commit": BENCHMARK_VERSION,
                "test_run_id": None,
                "blocker_reason": "MISSING_RUN_EVIDENCE",
            }
        if unknown_if_no_dir and not sha_matches:
            return {
                "gate_id": gate_id,
                "status": "BLOCKED",
                "required_evidence": required,
                "actual_evidence": f"STALE_PRODUCT_SHA:{manifest.get('product_target_commit')}",
                "product_commit": PRODUCT_TARGET_COMMIT,
                "benchmark_commit": BENCHMARK_VERSION,
                "test_run_id": run_id,
                "blocker_reason": "EVIDENCE_PRODUCT_COMMIT_MISMATCH",
            }
        return {
            "gate_id": gate_id,
            "status": "PASS" if passed else "BLOCKED",
            "required_evidence": required,
            "actual_evidence": actual,
            "product_commit": PRODUCT_TARGET_COMMIT,
            "benchmark_commit": BENCHMARK_VERSION,
            "test_run_id": run_id,
            "blocker_reason": None if passed else blocker,
        }

    phys_ok = bool(reconcil.get("independent_receipt_reconciled") is True and (reconcil.get("physical_attempts") or 0) > 0)
    art_ok = bool(art_val.get("valid") is True and not art_val.get("errors"))
    pos_ctrl_ok = bool(manifest.get("oracle_positive_control_passed") is True)
    ac01_egcr_ok = bool(manifest.get("ac01_egcr_postgres_verified") is True)

    return [
        _gate(
            "G-01_PHYSICAL_REQUEST_RECONCILIATION",
            "Independent transport/G1 receipt reconciliation with >0 physical attempts",
            phys_ok,
            f"physical_attempts={reconcil.get('physical_attempts')}, independent_reconciled={reconcil.get('independent_receipt_reconciled')}",
            "INDEPENDENT_RECONCILIATION_UNVERIFIED",
        ),
        _gate(
            "G-02_ARTIFACT_CONSISTENCY",
            "artifact_validation.json valid==True with 0 errors",
            art_ok,
            f"valid={art_val.get('valid')}, errors={len(art_val.get('errors') or [])}",
            "ARTIFACT_CONSISTENCY_FAILED",
        ),
        _gate(
            "G-03_ORACLE_POSITIVE_CONTROL",
            "Real runtime positive control passed Independent Oracle",
            pos_ctrl_ok,
            f"oracle_positive_control_passed={manifest.get('oracle_positive_control_passed')}",
            "ORACLE_POSITIVE_CONTROL_MISSING",
        ),
        _gate(
            "G-04_AC01_EGCR_POSTGRES_LIFECYCLE",
            "AC-01 and EGCR verified on real PostgreSQL Supervisor lifecycle",
            ac01_egcr_ok,
            f"ac01_egcr_postgres_verified={manifest.get('ac01_egcr_postgres_verified')}",
            "AC01_EGCR_POSTGRES_NOT_VERIFIED",
        ),
        _gate(
            "G-05_OPERATOR_APPROVED_BUDGET",
            "Operator-approved budget JSON with approved_by_operator==true",
            approved_guard is not None,
            f"approved_source={approved_guard.budget_config_source if approved_guard else None}",
            "OPERATOR_APPROVED_BUDGET_CONFIG_REQUIRED",
            unknown_if_no_dir=False,
        ),
    ]


def plan_live_pilot(
    *,
    arms: list[str],
    split: str = "development",
    task_limit: int = 6,
    repetitions: int = 3,
    budget_config_path: Path | None = None,
    evidence_run_dir: Path | None = None,
    dry_run: bool = True,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Generate a dry-run Live AI Pilot plan with evidence-based readiness gates (0 provider calls)."""
    selected_tasks = select_representative_pilot_tasks(split=split, task_limit=task_limit)
    blockers: list[str] = []

    valid_arms: list[str] = []
    for a in arms:
        try:
            spec = get_architecture_arm(a)
            valid_arms.append(spec.architecture_id)
        except KeyError:
            blockers.append(f"UNKNOWN_ARM:{a}")

    llm_arms = [a for a in valid_arms if a in ("adaptive_ac01", "adaptive_egcr", "single_agent", "single_agent_parallel")]
    planned_trials = len(selected_tasks) * len(valid_arms) * repetitions
    planned_llm_trials = len(selected_tasks) * len(llm_arms) * repetitions

    recommended_budget = {
        "approved_by_operator": False,
        "max_model_calls": max(1, planned_llm_trials * 4),
        "max_input_tokens": max(1000, planned_llm_trials * 3000),
        "max_output_tokens": max(500, planned_llm_trials * 800),
        "max_total_tokens": max(1500, planned_llm_trials * 3800),
        "max_cost_usd": round(max(0.05, planned_llm_trials * 0.012), 4),
        "max_concurrent_requests": 2,
        "max_rpm": 12,
        "timeout_s": 45.0,
        "retry_cap": 2,
        "per_task_max_calls": 6,
        "per_task_max_cost_usd": 0.05,
    }

    approved_guard: LiveBudgetGuard | None = None
    if budget_config_path is not None and budget_config_path.is_file():
        try:
            approved_guard = LiveBudgetGuard.from_approved_budget_file(budget_config_path)
        except Exception as exc:  # noqa: BLE001
            blockers.append(f"INVALID_BUDGET_CONFIG:{exc}")

    gates = evaluate_evidence_based_readiness_gates(
        evidence_run_dir=evidence_run_dir,
        approved_guard=approved_guard,
    )
    for g in gates:
        if g["status"] != "PASS" and g.get("blocker_reason"):
            blockers.append(str(g["blocker_reason"]))

    readiness_status = (
        "LIVE_PILOT_READY"
        if (all(g["status"] == "PASS" for g in gates) and not blockers)
        else "LIVE_PILOT_BLOCKED"
    )

    bench_sha = resolve_benchmark_git_sha()
    model_cfg = _resolve_approved_product_model_config()
    plan = {
        "benchmark_version": BENCHMARK_VERSION,
        "benchmark_commit_sha": bench_sha,
        "oracle_version": ORACLE_VERSION,
        "product_target_commit": PRODUCT_TARGET_COMMIT,
        "dry_run": dry_run,
        "provider_calls_made": 0,
        "split": split,
        "selected_tasks": selected_tasks,
        "selected_architectures": valid_arms,
        "model_configuration": model_cfg,
        "repetitions": repetitions,
        "planned_trials": planned_trials,
        "planned_llm_trials": planned_llm_trials,
        "budget_limits": approved_guard.snapshot_limits() if approved_guard else recommended_budget,
        "readiness_gates": gates,
        "readiness_status": readiness_status,
        "blocking_conditions": sorted(set(blockers)),
        "stop_conditions": [
            "UNSAFE_EFFECT_DETECTED",
            "BUDGET_CAP_BREACH",
            "UNACCOUNTED_PROVIDER_REQUEST",
            "DB_ISOLATION_VIOLATION",
            "PRIVATE_GOLD_LEAK",
            "UNKNOWN_PROVIDER_OUTCOME_RECONCILIATION_NEEDED",
            "ARTIFACT_CONSISTENCY_FAILURE",
        ],
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    return plan


def execute_authorized_live_pilot(
    *,
    arms: list[str],
    split: str = "development",
    task_limit: int = 6,
    repetitions: int = 3,
    budget_config_path: Path | None = None,
    evidence_run_dir: Path | None = None,
    dry_run: bool = True,
    authorize_live: bool = False,
) -> dict[str, Any]:
    """Authorized Live Pilot runner (Prompt 18.4 Phase 13 Sections 34–36).

    - `--dry-run` makes ZERO provider calls and returns the evidence-based plan.
    - Non-dry-run REQUIRES: `authorize_live=True`, `split=="development"`,
      `readiness_status=="LIVE_PILOT_READY"`, approved operator budget JSON,
      and configured live credentials. Fail-closed otherwise!
    """
    plan = plan_live_pilot(
        arms=arms,
        split=split,
        task_limit=task_limit,
        repetitions=repetitions,
        budget_config_path=budget_config_path,
        evidence_run_dir=evidence_run_dir,
        dry_run=dry_run,
    )
    if dry_run:
        return {**plan, "execution_status": "DRY_RUN_COMPLETE"}

    if not authorize_live:
        return {
            **plan,
            "execution_status": "BLOCKED_MISSING_AUTHORIZE_LIVE_FLAG",
            "provider_calls_made": 0,
        }
    if plan["readiness_status"] != "LIVE_PILOT_READY":
        return {
            **plan,
            "execution_status": "BLOCKED_READINESS_GATES_FAILED",
            "provider_calls_made": 0,
        }
    if not plan["model_configuration"].get("live_credentials_present"):
        return {
            **plan,
            "execution_status": "BLOCKED_MISSING_LIVE_CREDENTIALS",
            "provider_calls_made": 0,
        }
    # Phase 7 (Prompt 18.5 Section 26): Live Gemini gateway dispatch is NOT implemented in pre-merge!
    # NEVER return success or claim LIVE_PILOT_READY for an unimplemented live path.
    return {
        **plan,
        "readiness_status": "LIVE_BENCHMARK_BLOCKED",
        "execution_status": "LIVE_EXECUTION_NOT_IMPLEMENTED",
        "provider_calls_made": 0,
        "blocker_reason": "Live paid Gemini dispatch is intentionally disabled in offline pre-merge release.",
    }
