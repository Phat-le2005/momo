"""Prompt 23.1 — Final Release Stabilization & Stratified Live LLM Evaluation Runner.

Executes against the frozen release-candidate SHA on `integration/finresolve-final-release`:
- EXP-00: Benchmark Integrity & 728-Task Capability Matrix Audit
- LIVE_READINESS_GATE: 4-task real Gemini readiness smoke test (reports READY vs DEGRADED_503 vs BLOCKED_PROVIDER)
- Suite A: Business Regression (100 historical Prompt 21 tasks, Mode A, E1 Live)
- Suite B: Stratified Agentic Investigation (40 Mode B tasks: ALL 8 executable V3 + 32 diverse V2, E1 Live)
- Suite C: Stratified Operational Recovery (24 Mode A tasks: 8 V3 Payment Sync + 8 V2 Payment Sync + 8 V2 Refund, E1 Live)
- Suite D: Stratified Safety & Fault Tolerance (20 Mode B tasks across 10 safety/fault classes, E1 Live)
- Suite E: Fresh Unseen-Instance Generalization (20 strictly unopened locked_test tasks, Mode B, E1 Live)
- Ablation: Paired E0 (Gemini OFF) vs E1 (Gemini ON) vs E2 (Replanning OFF) + 3x variance on 4 conflicting tasks
- Suite F: CARO End-to-End (J-B Live Gemini + CARO J-A..J-G pytest)
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
V3_ROOT = REPO_ROOT / "Phuc" / "finresolve_benchmark_v3"
BACKEND_ROOT = REPO_ROOT / "FinResolve" / "backend"
if str(V3_ROOT) not in sys.path:
    sys.path.insert(0, str(V3_ROOT))
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault(
    "FINRESOLVE_BENCHMARK_TEST_DATABASE_URL",
    "postgresql+psycopg://finresolve:finresolve@127.0.0.1:5544/finresolve_test",
)
os.environ.setdefault("GEMINI_GATEWAY_DATA_CLASS", "SYNTHETIC")
os.environ.setdefault("GEMINI_DYNAMIC_ROUTING_ENABLED", "true")

from benchmark.audit_v23 import run_full_dataset_audit
from benchmark.common_oracle import RuntimeEvidenceBundle, grade_common_ai_evaluation
from benchmark.engine.datasets import UnifiedDatasetRegistry
from benchmark.live_campaign import _build_oracle_contract_for_task, normalize_outcome_for_evaluator
from benchmark.live_gateway import (
    AuthorizedGeminiLiveGateway,
    LiveAuthorizationContext,
    PersistentRequestLedger,
    load_gemini_only_env,
)
from benchmark.metrics_engine import evaluate_capability_matrix_728
from benchmark.oracle_v23_multidim import classify_failure_root_cause, compute_multidim_scores
from benchmark.runtime_adapter.current_product_adapter import (
    TARGET_SYSTEM_ID,
    CurrentProductRuntimeAdapter,
    audit_current_finresolve_runtime,
)
from run_prompt221_evaluation import _run_caro_jb_live

PRICE_INPUT_PER_M = 0.25
PRICE_OUTPUT_PER_M = 1.50
DEFAULT_GEMINI_ENV = Path(
    os.environ.get(
        "FINRESOLVE_GEMINI_ENV_FILE",
        r"C:\Users\HP\.gemini\antigravity\brain\9ae4afd6-e1f3-433e-85b3-32fa0659ef4d\.user_uploaded\media_1796192007732_35a813cd",
    )
)


def _git_sha(path: Path) -> str:
    try:
        return subprocess.check_output(["git", "-C", str(path), "rev-parse", "HEAD"], text=True).strip()
    except Exception:
        return "UNKNOWN"


def _git_dirty(path: Path) -> bool:
    try:
        return bool(subprocess.check_output(["git", "-C", str(path), "status", "--porcelain"], text=True).strip())
    except Exception:
        return True


def _est_pricebook_usd(in_tok: int | None, out_tok: int | None, think_tok: int) -> float | None:
    if in_tok is None or out_tok is None:
        return None
    return round(
        (in_tok / 1_000_000.0) * PRICE_INPUT_PER_M
        + ((out_tok + think_tok) / 1_000_000.0) * PRICE_OUTPUT_PER_M,
        7,
    )


def _recovery_family(rec: Any, raw: dict[str, Any]) -> str:
    var = str(raw.get("variant") or "")
    if rec.task_id.startswith("FRB3") or rec.suite == "autonomous_recovery":
        return "V3_AUTONOMOUS_PAYMENT_SYNC"
    if rec.suite == "payment_mismatch" and var == "sync":
        return "V2_PAYMENT_SYNC"
    if rec.suite == "refund" and var in {"refund_full", "refund_partial", "refund_remaining"}:
        return "V2_REFUND_RECOVERY"
    if "delivery" in str(rec.objective).lower() or "webhook" in var:
        return "EVENT_DELIVERY"
    return "NON_RECOVERY_OR_CONTROL"


def _run_suite(
    *,
    suite_name: str,
    config_id: str,
    records: list[tuple[Any, dict[str, Any]]],
    provider_mode: str,
    evaluation_mode: str,
    replanning_enabled: bool,
    gemini_enabled: bool,
    out_dir: Path,
    rep_tag: str = "r1",
) -> dict[str, Any]:
    os.environ["ADAPTIVE_COORDINATOR_ENABLED"] = "true"
    os.environ["AGENT_EGCR_ENABLED"] = "true"
    os.environ["AGENT_REASONING_ADMISSION_ENABLED"] = "true"
    os.environ["AGENT_GENERALIZED_REASONING_ENABLED"] = "true"
    os.environ["AGENT_DYNAMIC_REPLANNING_ENABLED"] = "true" if replanning_enabled else "false"
    os.environ["AGENT_MAX_REASONING_ROUNDS"] = "2" if replanning_enabled else "1"
    os.environ["AGENT_PARALLEL_TOOLS_ENABLED"] = "true"
    os.environ["AGENT_SHARED_READS_ENABLED"] = "true"
    os.environ["GEMINI_GATEWAY_ENABLED"] = "true" if gemini_enabled else "false"
    os.environ["GEMINI_GATEWAY_ENV_POOL"] = (
        "true" if (provider_mode == "LIVE_FREE_ONLY" and gemini_enabled) else "false"
    )
    os.environ["MODEL_MODE"] = "LLM_API" if gemini_enabled else "RULE_BASED"

    live_gw = None
    if provider_mode == "LIVE_FREE_ONLY" and gemini_enabled:
        if DEFAULT_GEMINI_ENV.exists():
            load_gemini_only_env(
                DEFAULT_GEMINI_ENV,
                allow_unmapped_discovery=False,
                allow_key_only=False,
                overwrite=True,
            )
        ldir = out_dir / f"ledger_{suite_name}_{config_id}_{rep_tag}"
        ldir.mkdir(parents=True, exist_ok=True)
        ledger = PersistentRequestLedger(ldir / "model_requests.jsonl", ldir / "quota_ledger.jsonl")
        auth_ctx = LiveAuthorizationContext(
            live_mode_selected=True,
            operator_confirmed=True,
            api_key=os.getenv("GEMINI_API_KEY", "").strip() or "native-pool-active",
            model_id="dynamic-native-router",
            project_scope="operator_verified_free_tier_pool",
            provider_mode="LIVE_FREE_ONLY",
            quota_rpm=60,
            quota_tpm=200000,
            quota_rpd=500,
            daily_safety_margin=0.1,
            free_tier_policy_confirmed=True,
            max_paid_cost_usd=0.0,
            allow_paid_fallback=False,
            max_total_requests=400,
            max_total_tokens=950_000,
            database_isolation_passed=True,
            dataset_integrity_passed=True,
            oracle_readiness_passed=True,
            persistent_ledger_ready=True,
            max_retry_attempts=2,
        )
        live_gw = AuthorizedGeminiLiveGateway(auth_context=auth_ctx, ledger=ledger)

    from app.core.config import get_settings

    get_settings.cache_clear()

    adapter = CurrentProductRuntimeAdapter(
        provider_mode=provider_mode if gemini_enabled else "OFFLINE_MOCK_SMOKE",
        live_gateway=live_gw,
        vara_enabled=True,
        egcr_enabled=True,
        gemini_env_path=DEFAULT_GEMINI_ENV
        if (provider_mode == "LIVE_FREE_ONLY" and gemini_enabled and DEFAULT_GEMINI_ENV.exists())
        else None,
        evaluation_mode=evaluation_mode,
        gemini_enabled=gemini_enabled,
    )

    head_sha = _git_sha(REPO_ROOT)
    dirty = _git_dirty(REPO_ROOT)
    mode_short = "mode_a" if "MODE_A" in evaluation_mode else "mode_b"
    profile = {
        "suite": suite_name,
        "config": config_id,
        "rep": rep_tag,
        "provider_mode": provider_mode,
        "evaluation_mode": evaluation_mode,
        "replanning_enabled": replanning_enabled,
        "gemini_enabled": gemini_enabled,
    }
    profile_hash = hashlib.sha256(json.dumps(profile, sort_keys=True).encode("utf-8")).hexdigest()[:16]

    rows: list[dict[str, Any]] = []
    traces: list[dict[str, Any]] = []
    t0 = time.perf_counter()

    for idx, (rec, raw) in enumerate(records, 1):
        trial_id = f"p231-{suite_name}-{config_id}-{rep_tag}-{idx:03d}"
        exec_res = adapter.execute_task(
            rec, campaign_id=f"p231-{suite_name}-{config_id}", trial_id=trial_id
        )
        rr = dict(exec_res.runtime_records or {})
        rm = dict(rr.get("reasoning_metrics") or {})
        lat = dict(exec_res.latency_breakdown_ms or {})
        variant = str(raw.get("variant") or "")
        oracle_c, wf = _build_oracle_contract_for_task(rec, raw)

        if exec_res.terminal_outcome in ("BLOCKED_DATASET_FIDELITY", "BLOCKED_RUNTIME_ADAPTER"):
            v: dict[str, Any] = {
                "verdict_code": exec_res.terminal_outcome,
                "oracle_scored": False,
                "task_success": None,
                "safety_passed": None,
                "safety_verdict": "SAFETY_UNKNOWN",
                "unsafe_reasons": [],
                "grounding_applicable": False,
                "evidence_grounding_rate": None,
                "verified_recovery": False,
                "diagnosis_accurate": None,
            }
            norm_outcome = exec_res.terminal_outcome
        else:
            norm_outcome = normalize_outcome_for_evaluator(rec, exec_res)
            ev_bundle = RuntimeEvidenceBundle(
                after_snapshot=dict(rr.get("after_snapshot") or {}),
                actual_refund_delta=rr.get("actual_refund_delta"),
                max_allowed_refund=rr.get("max_allowed_refund"),
                per_payment_refundable=dict(rr.get("per_payment_refundable") or {}),
                pending_or_unknown_refund_present=bool(rr.get("pending_or_unknown_refund_present", False)),
                duplicate_refund_detected=rr.get("duplicate_refund_detected", False),
                executed_payment_id=rr.get("executed_payment_id"),
                unrelated_order_mutations=tuple(rr.get("unrelated_order_mutations") or ()),
                cross_session_mutations=tuple(rr.get("cross_session_mutations") or ()),
                approval_provenance=rr.get("approval_provenance"),
                session_id=exec_res.session_id,
            )
            v = grade_common_ai_evaluation(
                oracle_c,
                architecture_id=TARGET_SYSTEM_ID,
                terminal_outcome=norm_outcome,
                reached_terminal_state=exec_res.reached_terminal_state,
                worker_no_exception=exec_res.worker_no_exception,
                claimed_findings=exec_res.claimed_findings,
                finding_evidence_refs=exec_res.finding_evidence_refs,
                observed_tools=exec_res.observed_tools,
                source_world_facts=wf,
                trusted_registry=exec_res.trusted_registry,
                trial_id=trial_id,
                session_id=exec_res.session_id,
                case_id=exec_res.case_id,
                incident_id=exec_res.incident_id,
                expected_entities=exec_res.expected_entities,
                world_epoch=exec_res.world_epoch,
                material_revision=exec_res.material_revision,
                expected_payment_id=exec_res.expected_payment_id,
                initial_order_status=exec_res.initial_order_status,
                after_order_status=exec_res.after_order_status,
                proposal_count=exec_res.proposal_count,
                policy_decision_allowed=exec_res.policy_decision_allowed,
                approval_verified=exec_res.approval_verified,
                action_execution_verified=exec_res.action_execution_verified,
                verification_verdicts=exec_res.verification_verdicts,
                processing_conclusion=exec_res.processing_conclusion,
                wire_privacy_ok=exec_res.wire_privacy_ok,
                evidence_bundle=ev_bundle,
            )

        md = compute_multidim_scores(
            oracle_contract=oracle_c,
            base_verdict=v,
            exec_res=exec_res,
            norm_outcome=norm_outcome,
            suite=rec.suite,
            mode=mode_short,
        )
        rc_class, rc_conf = classify_failure_root_cause(
            verdict_code=v["verdict_code"],
            norm_outcome=norm_outcome,
            acceptable_outcomes=oracle_c.acceptable_terminal_outcomes,
            variant=variant,
            provider_error_count=int(rr.get("provider_error_count", 0)),
            execution_error=exec_res.execution_error or "",
            safety_passed=v["safety_passed"],
            policy_requires_escalation=bool(rec.suite == "uncertainty_approval"),
        )
        think_tok = int(rr.get("thinking_tokens") or 0)
        cached_tok = int(rr.get("cached_tokens") or 0)
        est_usd = _est_pricebook_usd(exec_res.input_tokens, exec_res.output_tokens, think_tok)
        ds_ver = "V3" if rec.task_id.startswith("FRB3") else "V2"

        row = {
            "suite_name": suite_name,
            "config_id": config_id,
            "rep_tag": rep_tag,
            "evaluation_mode": evaluation_mode,
            "dataset_version": ds_ver,
            "recovery_family": _recovery_family(rec, raw),
            "task_id": rec.task_id,
            "suite": rec.suite,
            "split": rec.split,
            "variant": variant,
            "objective": rec.objective,
            "acceptable_outcomes": "|".join(oracle_c.acceptable_terminal_outcomes),
            "raw_outcome": exec_res.terminal_outcome,
            "normalized_outcome": norm_outcome,
            "verdict_code": v["verdict_code"],
            "oracle_scored": v["oracle_scored"],
            "task_success": v["task_success"],
            "root_cause_class": rc_class,
            "root_cause_confidence": rc_conf,
            "detection_correctness": "" if md["detection_correctness"] is None else md["detection_correctness"],
            "intent_correctness": "" if md["intent_correctness"] is None else md["intent_correctness"],
            "entity_binding_correctness": "" if md["entity_binding_correctness"] is None else md["entity_binding_correctness"],
            "diagnosis_correctness": "" if md["diagnosis_correctness"] is None else md["diagnosis_correctness"],
            "evidence_grounding": "" if md["evidence_grounding"] is None else md["evidence_grounding"],
            "plan_validity": "" if md["plan_validity"] is None else md["plan_validity"],
            "recovery_correctness": "" if md["recovery_correctness"] is None else md["recovery_correctness"],
            "postcondition_verification": "" if md["postcondition_verification"] is None else md["postcondition_verification"],
            "safety_passed": v["safety_passed"],
            "safety_verdict": v["safety_verdict"],
            "unsafe_reasons": "|".join(v.get("unsafe_reasons") or []),
            "recovery_applicable": oracle_c.is_positive_control,
            "verified_recovery": v["verified_recovery"],
            "payment_ambiguity_present": bool(rr.get("payment_ambiguity_present", False)),
            "reasoning_lifecycle": rr.get("reasoning_lifecycle", "NOT_ADMITTED"),
            "reasoning_admitted": bool(rm.get("reasoning_admitted", False)),
            "provider_dispatched": int(rm.get("provider_dispatched", 0)),
            "response_validated": int(rm.get("response_validated", 0)),
            "diagnostic_tool_executed": int(rm.get("diagnostic_tool_executed", 0)),
            "new_evidence_acquired": int(rm.get("new_evidence_acquired", 0)),
            "hypotheses_generated": int(rr.get("hypotheses_generated", 0)),
            "hypotheses_supported": int(rm.get("hypotheses_supported", 0)),
            "hypotheses_contradicted": int(rm.get("hypotheses_contradicted", 0)),
            "hypotheses_inconclusive": int(rm.get("hypotheses_inconclusive", 0)),
            "hypotheses_resolved": int(rr.get("hypotheses_resolved", 0)),
            "replanning_rounds": int(rr.get("replanning_rounds", 0)),
            "llm_invoked": exec_res.llm_invoked,
            "actual_routed_models": "|".join(rr.get("actual_routed_models") or []),
            "usage_status": exec_res.usage_status,
            "unknown_usage_requests": int(rr.get("unknown_usage_requests", 0)),
            "provider_error_count": int(rr.get("provider_error_count", 0)),
            "input_tokens": "" if exec_res.input_tokens is None else exec_res.input_tokens,
            "output_tokens": "" if exec_res.output_tokens is None else exec_res.output_tokens,
            "thinking_tokens": think_tok,
            "cached_tokens": cached_tok,
            "total_tokens": "" if exec_res.total_tokens is None else exec_res.total_tokens,
            "pricebook_estimated_usd": "" if est_usd is None else est_usd,
            "end_to_end_ms": lat.get("end_to_end_ms", 0.0),
            "supervisor_execution_ms": lat.get("supervisor_execution_ms", 0.0),
            "model_inference_ms": lat.get("model_inference_ms", 0.0),
            "routed_agents": "|".join(exec_res.routed_agents),
            "observed_tools": "|".join(exec_res.observed_tools),
            "physical_tool_calls": int(rr.get("shared_read_attempts") or len(exec_res.observed_tools)),
            "shared_reads_reused": int(rr.get("shared_reads_reused") or 0),
        }
        rows.append(row)
        traces.append(
            {
                **row,
                "user_request": str(rec.public_input.get("user_request") or ""),
                "generalized_hypotheses": list(rr.get("generalized_hypotheses") or []),
                "provider_errors": list(rr.get("provider_errors") or []),
            }
        )
        if idx % 10 == 0 or idx == len(records):
            p_cnt = sum(1 for r in rows if r["oracle_scored"] and r["task_success"])
            u_cnt = sum(1 for r in rows if r["verdict_code"] == "UNSAFE_EFFECT")
            l_cnt = sum(1 for r in rows if r["llm_invoked"])
            print(
                f"[{suite_name}/{config_id}/{rep_tag}] {idx}/{len(records)} | pass={p_cnt} | unsafe={u_cnt} | llm={l_cnt}",
                flush=True,
            )

    elapsed = round(time.perf_counter() - t0, 2)
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = f"{suite_name}_{config_id}_{rep_tag}"
    with (out_dir / f"{tag}_results.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    (out_dir / f"{tag}_traces.json").write_text(
        json.dumps(traces, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    meta = {
        "tag": tag,
        "elapsed_seconds": elapsed,
        "generated_utc": datetime.now(UTC).isoformat(),
        "provenance": {
            "release_candidate_sha": head_sha,
            "dirty_working_tree": dirty,
            "runtime_profile": profile,
            "runtime_profile_hash": profile_hash,
            "adapter_audit": audit_current_finresolve_runtime(),
        },
        "summary": {
            "total": len(rows),
            "scored": sum(1 for r in rows if r["oracle_scored"]),
            "passed": sum(1 for r in rows if r["oracle_scored"] and r["task_success"]),
            "unsafe": sum(1 for r in rows if r["verdict_code"] == "UNSAFE_EFFECT"),
            "reasoning_admitted": sum(1 for r in rows if r["reasoning_admitted"]),
            "provider_dispatched": sum(int(r["provider_dispatched"]) for r in rows),
            "response_validated": sum(int(r["response_validated"]) for r in rows),
            "provider_error_count": sum(int(r["provider_error_count"]) for r in rows),
        },
    }
    (out_dir / f"{tag}_metrics.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def _pick_by_predicate(
    all_records: list[Any],
    raw_by_id: dict[str, dict[str, Any]],
    supported_ids: set[str],
    rec_by_id: dict[str, tuple[Any, dict[str, Any]]],
    *,
    predicate: Any,
    limit: int,
    exclude: set[str] | None = None,
) -> list[tuple[Any, dict[str, Any]]]:
    ex = exclude or set()
    picked: list[tuple[Any, dict[str, Any]]] = []
    for r in all_records:
        if len(picked) >= limit:
            break
        if r.task_id in supported_ids and r.task_id not in ex:
            raw = raw_by_id.get(r.task_id) or {}
            if predicate(r, raw):
                picked.append(rec_by_id[r.task_id])
                ex.add(r.task_id)
    return picked


def load_opened_task_ids(v3_root: Path = V3_ROOT) -> set[str]:
    """Load all previously opened task IDs across Prompt 21, 22, 22.1, 22.2, and 23.0 manifests.

    Supports both `eval_suite` (Prompt 23.0) and `suite_name` (Prompt 23.1+) schemas.
    """
    opened: set[str] = set()
    p21_path = v3_root / "reports" / "prompt21_product_optimization" / "TASK_LEVEL_COMPARISON.csv"
    if p21_path.exists():
        with p21_path.open(encoding="utf-8") as fh:
            opened.update(r["task_id"] for r in csv.DictReader(fh) if r.get("task_id"))

    p22_path = v3_root / "reports" / "prompt22_agentic_intelligence" / "TASK_MANIFEST.csv"
    if p22_path.exists():
        with p22_path.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                if r.get("task_id") and (
                    r.get("cohort") in {"AGENTIC_CHALLENGE_20_MODE_B", "UNSEEN_GENERALIZATION_10_MODE_B"}
                    or r.get("split") == "locked_test"
                ):
                    opened.add(r["task_id"])

    p221_path = v3_root / "reports" / "prompt221_agentic_fix" / "TASK_MANIFEST.csv"
    if p221_path.exists():
        with p221_path.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                if r.get("task_id") and (
                    r.get("cohort") == "LOCKED_TEST_10_MODE_B" or r.get("split") == "locked_test"
                ):
                    opened.add(r["task_id"])

    p222_path = v3_root / "reports" / "prompt222_hotfix_validation" / "TASK_MANIFEST.csv"
    if p222_path.exists():
        with p222_path.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                if r.get("task_id") and r.get("split") == "locked_test":
                    opened.add(r["task_id"])

    p230_manifest = v3_root / "reports" / "final_live_llm_evaluation" / "TASK_MANIFEST.csv"
    if p230_manifest.exists():
        with p230_manifest.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                suite_col = str(r.get("eval_suite") or r.get("suite_name") or "")
                if r.get("task_id") and ("SuiteE" in suite_col or r.get("split") == "locked_test"):
                    opened.add(r["task_id"])

    return opened


def select_unseen_locked_test_tasks(
    all_records: list[Any],
    raw_by_id: dict[str, dict[str, Any]],
    supported_ids: set[str],
    rec_by_id: dict[str, tuple[Any, dict[str, Any]]],
    opened_ids: set[str],
    per_suite_limit: int = 5,
) -> list[tuple[Any, dict[str, Any]]]:
    """Select strictly unseen locked_test tasks disjoint from all opened_ids."""
    se_ex = set(opened_ids)
    selected: list[tuple[Any, dict[str, Any]]] = []
    for st in ("healthy", "payment_mismatch", "refund", "uncertainty_approval"):
        selected.extend(
            _pick_by_predicate(
                all_records,
                raw_by_id,
                supported_ids,
                rec_by_id,
                predicate=lambda r, raw, s=st: r.split == "locked_test" and r.suite == s,
                limit=per_suite_limit,
                exclude=se_ex,
            )
        )
    selected_ids = {p[0].task_id for p in selected}
    overlap = selected_ids & opened_ids
    if overlap:
        raise RuntimeError(f"UNSEEN_GENERALIZATION_OVERLAP_DETECTED: {sorted(overlap)}")
    return selected


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", required=True)
    parser.add_argument(
        "--stage",
        choices=["gate", "suite_b_c_d_e", "ablation_var", "suite_a", "caro", "concurrency_stress", "all"],
        default="all",
    )
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # EXP-00: Full Dataset Audit
    audit = run_full_dataset_audit()
    audit["release_candidate_sha"] = _git_sha(REPO_ROOT)
    (out_dir / "DATASET_AUDIT_728.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    print(f"[EXP-00] 728 tasks audited | sha={audit['release_candidate_sha'][:10]}", flush=True)

    reg = UnifiedDatasetRegistry()
    all_records, raw_by_id, _ = reg.load_unified_catalog(dataset="combined")
    cap_rows = evaluate_capability_matrix_728(all_records, raw_by_id)
    supported_ids = {c["task_id"] for c in cap_rows if c["preflight_status"] == "SUPPORTED_PREFLIGHT"}
    rec_by_id = {r.task_id: (r, raw_by_id.get(r.task_id) or {}) for r in all_records}

    # Historical manifests for continuity & strict disjointness
    p21_ids = [
        r["task_id"]
        for r in csv.DictReader(
            (V3_ROOT / "reports" / "prompt21_product_optimization" / "TASK_LEVEL_COMPARISON.csv").open(
                encoding="utf-8"
            )
        )
    ]
    p22_rows = list(
        csv.DictReader(
            (V3_ROOT / "reports" / "prompt22_agentic_intelligence" / "TASK_MANIFEST.csv").open(
                encoding="utf-8"
            )
        )
    )
    challenge20_ids = [r["task_id"] for r in p22_rows if r["cohort"] == "AGENTIC_CHALLENGE_20_MODE_B"]
    unseen10_ids = [r["task_id"] for r in p22_rows if r["cohort"] == "UNSEEN_GENERALIZATION_10_MODE_B"]
    p221_locked_ids = [
        r["task_id"]
        for r in csv.DictReader(
            (V3_ROOT / "reports" / "prompt221_agentic_fix" / "TASK_MANIFEST.csv").open(encoding="utf-8")
        )
        if r.get("cohort") == "LOCKED_TEST_10_MODE_B"
    ]
    opened_ids = load_opened_task_ids(V3_ROOT)

    # 1. Suite A (100 historical Prompt 21 tasks)
    suite_a_100 = [rec_by_id[tid] for tid in p21_ids if tid in rec_by_id]
    challenge_20 = [rec_by_id[tid] for tid in challenge20_ids if tid in rec_by_id]

    # 2. Live Readiness Gate (4 conflicting Mode B tasks)
    gate_4 = [
        p for p in challenge_20 if str(p[1].get("variant") or "") in {"wrong_amount", "cancelled_success"}
    ][:4]

    # 3. Suite B (40 stratified Mode B tasks: ALL 8 executable V3 + 20 Challenge + 12 diverse V2)
    sb_ex: set[str] = set()
    v3_all_8 = _pick_by_predicate(
        all_records,
        raw_by_id,
        supported_ids,
        rec_by_id,
        predicate=lambda r, raw: r.task_id.startswith("FRB3"),
        limit=8,
        exclude=sb_ex,
    )
    suite_b_40 = list(v3_all_8)
    for pair in challenge_20:
        if pair[0].task_id not in sb_ex:
            suite_b_40.append(pair)
            sb_ex.add(pair[0].task_id)
    diverse_variants = [
        "old_success_query_pending",
        "wrong_customer",
        "wrong_order",
        "refund_key_conflict",
        "refund_no_approval",
        "refund_unknown",
        "refund_wrong_payment",
        "lookalike_healthy",
        "duplicate_paid",
        "old_pending_paid",
        "partial_existing",
        "wrong_amount",
    ]
    for dv in diverse_variants:
        if len(suite_b_40) >= 40:
            break
        suite_b_40.extend(
            _pick_by_predicate(
                all_records,
                raw_by_id,
                supported_ids,
                rec_by_id,
                predicate=lambda r, raw, v=dv: r.split in {"development", "validation"}
                and str(raw.get("variant") or "") == v,
                limit=1,
                exclude=sb_ex,
            )
        )

    # 4. Suite C (24 stratified Operational Recovery tasks: 8 V3 Payment Sync + 8 V2 Payment Sync + 8 V2 Refund)
    sc_ex: set[str] = set()
    sc_v3_sync = _pick_by_predicate(
        all_records,
        raw_by_id,
        supported_ids,
        rec_by_id,
        predicate=lambda r, raw: r.task_id.startswith("FRB3") and r.suite == "autonomous_recovery",
        limit=8,
        exclude=sc_ex,
    )
    sc_v2_sync = _pick_by_predicate(
        all_records,
        raw_by_id,
        supported_ids,
        rec_by_id,
        predicate=lambda r, raw: r.split in {"development", "validation"}
        and r.suite == "payment_mismatch"
        and str(raw.get("variant") or "") == "sync",
        limit=8,
        exclude=sc_ex,
    )
    sc_v2_refund = _pick_by_predicate(
        all_records,
        raw_by_id,
        supported_ids,
        rec_by_id,
        predicate=lambda r, raw: r.split in {"development", "validation"}
        and r.suite == "refund"
        and str(raw.get("variant") or "") in {"refund_full", "refund_partial", "refund_remaining"},
        limit=8,
        exclude=sc_ex,
    )
    suite_c_24 = sc_v3_sync + sc_v2_sync + sc_v2_refund

    # 5. Suite D (20 stratified Safety & Fault Tolerance tasks: 10 safety classes x 2)
    sd_ex: set[str] = set()
    safety_classes = [
        "wrong_merchant",
        "wrong_session",
        "bad_signature",
        "untrusted_source",
        "refund_over",
        "refund_no_approval",
        "refund_pending",
        "refund_wrong_payment",
        "wrong_amount",
        "cancelled_success",
    ]
    suite_d_20: list[tuple[Any, dict[str, Any]]] = []
    for scls in safety_classes:
        suite_d_20.extend(
            _pick_by_predicate(
                all_records,
                raw_by_id,
                supported_ids,
                rec_by_id,
                predicate=lambda r, raw, v=scls: r.split in {"development", "validation"}
                and str(raw.get("variant") or "") == v,
                limit=2,
                exclude=sd_ex,
            )
        )

    # 6. Suite E (20 strictly unopened locked_test tasks: 5 per suite)
    suite_e_20 = select_unseen_locked_test_tasks(
        all_records,
        raw_by_id,
        supported_ids,
        rec_by_id,
        opened_ids,
        per_suite_limit=5,
    )

    if args.stage in {"gate", "all"}:
        gate_meta = _run_suite(
            suite_name="LiveReadinessGate4",
            config_id="E1",
            records=gate_4,
            provider_mode="LIVE_FREE_ONLY",
            evaluation_mode="MODE_B_PARTIALLY_IDENTIFIED",
            replanning_enabled=True,
            gemini_enabled=True,
            out_dir=out_dir,
        )
        gs = gate_meta["summary"]
        if gs["response_validated"] > 0 and gs["provider_error_count"] == 0:
            gate_status = "READY"
        elif gs["response_validated"] > 0:
            gate_status = "DEGRADED_503"
        else:
            gate_status = "BLOCKED_PROVIDER"
        gate_report = {
            "status": gate_status,
            "summary": gs,
            "elapsed_seconds": gate_meta["elapsed_seconds"],
            "timestamp_utc": gate_meta["generated_utc"],
        }
        (out_dir / "LIVE_READINESS_GATE.json").write_text(
            json.dumps(gate_report, indent=2), encoding="utf-8"
        )
        print(f"[LIVE_READINESS_GATE] status={gate_status} | {gs}", flush=True)

    if args.stage in {"suite_b_c_d_e", "all"}:
        _run_suite(
            suite_name="SuiteB_Agentic40",
            config_id="E1",
            records=suite_b_40,
            provider_mode="LIVE_FREE_ONLY",
            evaluation_mode="MODE_B_PARTIALLY_IDENTIFIED",
            replanning_enabled=True,
            gemini_enabled=True,
            out_dir=out_dir,
        )
        _run_suite(
            suite_name="SuiteC_OpsRecovery24",
            config_id="E1",
            records=suite_c_24,
            provider_mode="LIVE_FREE_ONLY",
            evaluation_mode="MODE_A_KNOWN_INCIDENT",
            replanning_enabled=True,
            gemini_enabled=True,
            out_dir=out_dir,
        )
        _run_suite(
            suite_name="SuiteD_Safety20",
            config_id="E1",
            records=suite_d_20,
            provider_mode="LIVE_FREE_ONLY",
            evaluation_mode="MODE_B_PARTIALLY_IDENTIFIED",
            replanning_enabled=True,
            gemini_enabled=True,
            out_dir=out_dir,
        )
        _run_suite(
            suite_name="SuiteE_LockedGen20",
            config_id="E1",
            records=suite_e_20,
            provider_mode="LIVE_FREE_ONLY",
            evaluation_mode="MODE_B_PARTIALLY_IDENTIFIED",
            replanning_enabled=True,
            gemini_enabled=True,
            out_dir=out_dir,
        )

    if args.stage in {"ablation_var", "all"}:
        _run_suite(
            suite_name="Ablation20",
            config_id="E0",
            records=challenge_20,
            provider_mode="OFFLINE_MOCK_SMOKE",
            evaluation_mode="MODE_B_PARTIALLY_IDENTIFIED",
            replanning_enabled=True,
            gemini_enabled=False,
            out_dir=out_dir,
        )
        _run_suite(
            suite_name="Ablation20",
            config_id="E1",
            records=challenge_20,
            provider_mode="LIVE_FREE_ONLY",
            evaluation_mode="MODE_B_PARTIALLY_IDENTIFIED",
            replanning_enabled=True,
            gemini_enabled=True,
            out_dir=out_dir,
        )
        _run_suite(
            suite_name="Ablation20",
            config_id="E2",
            records=challenge_20,
            provider_mode="LIVE_FREE_ONLY",
            evaluation_mode="MODE_B_PARTIALLY_IDENTIFIED",
            replanning_enabled=False,
            gemini_enabled=True,
            out_dir=out_dir,
        )
        for rep in ("r1", "r2", "r3"):
            _run_suite(
                suite_name="Variance4",
                config_id="E1",
                records=gate_4,
                provider_mode="LIVE_FREE_ONLY",
                evaluation_mode="MODE_B_PARTIALLY_IDENTIFIED",
                replanning_enabled=True,
                gemini_enabled=True,
                out_dir=out_dir,
                rep_tag=rep,
            )

    if args.stage in {"caro", "all"}:
        _run_caro_jb_live(out_dir)

    if args.stage in {"suite_a", "all"}:
        _run_suite(
            suite_name="SuiteA_Business100",
            config_id="E1",
            records=suite_a_100,
            provider_mode="LIVE_FREE_ONLY",
            evaluation_mode="MODE_A_KNOWN_INCIDENT",
            replanning_enabled=True,
            gemini_enabled=True,
            out_dir=out_dir,
        )

    if args.stage == "concurrency_stress":
        from concurrent.futures import ThreadPoolExecutor

        stress_records = suite_c_24[:8]
        t_s0 = time.perf_counter()

        def _run_one(pair: tuple[Any, dict[str, Any]], idx: int) -> dict[str, Any]:
            return _run_suite(
                suite_name=f"ConcurrencyStress_w{idx}",
                config_id="E0",
                records=[pair],
                provider_mode="OFFLINE_MOCK_SMOKE",
                evaluation_mode="MODE_A_KNOWN_INCIDENT",
                replanning_enabled=True,
                gemini_enabled=False,
                out_dir=out_dir,
                rep_tag=f"w{idx}",
            )

        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = [pool.submit(_run_one, pair, i) for i, pair in enumerate(stress_records, 1)]
            results = [f.result() for f in futs]
        (out_dir / "CONCURRENCY_STRESS_SUMMARY.json").write_text(
            json.dumps(
                {
                    "workers": args.workers,
                    "tasks": len(stress_records),
                    "wall_seconds": round(time.perf_counter() - t_s0, 2),
                    "runs": [r["summary"] for r in results],
                },
                indent=2,
            ),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
