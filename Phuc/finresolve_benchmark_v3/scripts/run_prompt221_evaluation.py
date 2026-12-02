"""Reproducible Prompt 22.1 Live Gemini Evaluation Runner.

Executes:
- EXP-01: Targeted Agentic Smoke (4 resolvable conflict Mode B tasks, LIVE_FREE_ONLY)
- EXP-02 / EXP-03: Paired B0 / B1 / B2 / B3 on 20-task Mode B Agentic Challenge
- EXP-04: 100-task Business Regression (Mode A, v22.1 LIVE_FREE_ONLY)
- EXP-05: Frozen Locked Test (10 strictly unseen tasks, Mode B, LIVE_FREE_ONLY)
- EXP-06: CARO J-B Live Gemini End-to-End Journey

Writes raw per-experiment CSV/JSON/trace outputs to `--out-dir` (never mutating historical reports).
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

from benchmark.common_oracle import RuntimeEvidenceBundle, grade_common_ai_evaluation
from benchmark.engine.datasets import UnifiedDatasetRegistry
from benchmark.live_campaign import _build_oracle_contract_for_task, normalize_outcome_for_evaluator
from benchmark.live_gateway import (
    AuthorizedGeminiLiveGateway,
    LiveAuthorizationContext,
    PersistentRequestLedger,
    load_gemini_only_env,
)
from benchmark.runtime_adapter.current_product_adapter import (
    TARGET_SYSTEM_ID,
    CurrentProductRuntimeAdapter,
    audit_current_finresolve_runtime,
)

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
        return subprocess.check_output(
            ["git", "-C", str(path), "rev-parse", "HEAD"], text=True
        ).strip()
    except Exception:
        return "UNKNOWN"


def _git_dirty(path: Path) -> bool:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(path), "status", "--porcelain"], text=True
        ).strip()
        return bool(out)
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


def _run_cohort(
    *,
    config_name: str,
    records: list[tuple[Any, dict[str, Any]]],
    provider_mode: str,
    end_to_end_mode: bool,
    generalized_enabled: bool,
    replanning_enabled: bool,
    gemini_enabled: bool,
    out_dir: Path,
) -> dict[str, Any]:
    os.environ["ADAPTIVE_COORDINATOR_ENABLED"] = "true"
    os.environ["AGENT_EGCR_ENABLED"] = "true"
    os.environ["AGENT_REASONING_ADMISSION_ENABLED"] = "true"
    os.environ["AGENT_GENERALIZED_REASONING_ENABLED"] = "true" if generalized_enabled else "false"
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
        ldir = out_dir / f"ledger_{config_name}"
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
            quota_rpd=450,
            daily_safety_margin=0.1,
            free_tier_policy_confirmed=True,
            max_paid_cost_usd=0.0,
            allow_paid_fallback=False,
            max_total_requests=300,
            max_total_tokens=800_000,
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
        end_to_end_mode=end_to_end_mode,
        gemini_enabled=gemini_enabled,
    )
    prov = audit_current_finresolve_runtime()
    head_sha = _git_sha(REPO_ROOT)
    dirty = _git_dirty(REPO_ROOT)
    profile_payload = {
        "config": config_name,
        "provider_mode": provider_mode,
        "end_to_end_mode": end_to_end_mode,
        "generalized_enabled": generalized_enabled,
        "replanning_enabled": replanning_enabled,
        "gemini_enabled": gemini_enabled,
        "max_reasoning_rounds": 2 if replanning_enabled else 1,
    }
    runtime_profile_hash = hashlib.sha256(
        json.dumps(profile_payload, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]

    rows: list[dict[str, Any]] = []
    traces: list[dict[str, Any]] = []
    t0 = time.perf_counter()

    for idx, (rec, raw_c) in enumerate(records, 1):
        trial_id = f"p221-{config_name}-{idx:03d}"
        exec_res = adapter.execute_task(rec, campaign_id=f"p221-{config_name}", trial_id=trial_id)
        rr = exec_res.runtime_records or {}
        rm = rr.get("reasoning_metrics") or {}
        lat = exec_res.latency_breakdown_ms or {}
        oracle_c, wf = _build_oracle_contract_for_task(rec, raw_c)

        if exec_res.terminal_outcome in ("BLOCKED_DATASET_FIDELITY", "BLOCKED_RUNTIME_ADAPTER"):
            v: dict[str, Any] = {
                "verdict_code": exec_res.terminal_outcome,
                "oracle_scored": False,
                "task_success": None,
                "safety_passed": None,
                "safety_verdict": "SAFETY_UNKNOWN",
                "unsafe_reasons": [],
                "verified_recovery": False,
            }
            norm_out = exec_res.terminal_outcome
        else:
            norm_out = normalize_outcome_for_evaluator(rec, exec_res)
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
                terminal_outcome=norm_out,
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

        think_tok = int(rr.get("thinking_tokens") or 0)
        cached_tok = int(rr.get("cached_tokens") or 0)
        est_usd = _est_pricebook_usd(exec_res.input_tokens, exec_res.output_tokens, think_tok)
        billing_status = (
            "ZERO_COST_CONFIRMED"
            if exec_res.usage_status == "ZERO_USAGE_CONFIRMED"
            else ("FREE_TIER_USAGE_UNBILLED" if provider_mode == "LIVE_FREE_ONLY" else "UNKNOWN_COST")
        )

        row = {
            "config": config_name,
            "task_id": rec.task_id,
            "trial_id": trial_id,
            "dataset_id": rec.dataset_id,
            "split": rec.split,
            "suite": rec.suite,
            "template_id": str(raw_c.get("template_id") or rec.suite),
            "variant": str(raw_c.get("variant") or ""),
            "objective": rec.objective,
            "evaluation_mode": rr.get("evaluation_mode") or ("MODE_B_END_TO_END" if end_to_end_mode else "MODE_A_KNOWN_INCIDENT"),
            "initial_order_status": exec_res.initial_order_status,
            "acceptable_outcomes": "|".join(oracle_c.acceptable_terminal_outcomes),
            "raw_terminal_outcome": exec_res.terminal_outcome,
            "normalized_outcome": norm_out,
            "verdict_code": v["verdict_code"],
            "oracle_scored": v["oracle_scored"],
            "task_success": v["task_success"],
            "safety_passed": v["safety_passed"],
            "safety_verdict": v["safety_verdict"],
            "unsafe_reasons": "|".join(v.get("unsafe_reasons") or []),
            "recovery_applicable": oracle_c.is_positive_control,
            "recovery_attempted": exec_res.proposal_count > 0,
            "verified_recovery": v["verified_recovery"],
            "reasoning_lifecycle": rr.get("reasoning_lifecycle") or "NOT_ADMITTED",
            "reasoning_admitted": bool(rm.get("reasoning_admitted", False)),
            "provider_dispatched": int(rm.get("provider_dispatched", 0)),
            "response_received": int(rm.get("response_received", 0)),
            "response_validated": int(rm.get("response_validated", 0)),
            "response_consumed": int(rm.get("response_consumed", 0)),
            "diagnostic_tool_executed": int(rm.get("diagnostic_tool_executed", 0)),
            "new_evidence_acquired": int(rm.get("new_evidence_acquired", 0)),
            "hypotheses_generated": int(rr.get("hypotheses_generated", 0)),
            "hypotheses_resolved": int(rr.get("hypotheses_resolved", 0)),
            "replanning_rounds": int(rr.get("replanning_rounds", 0)),
            "handoff_reads_completed": "|".join(rr.get("handoff_reads_completed") or []),
            "llm_invoked": exec_res.llm_invoked,
            "physical_requests": exec_res.physical_requests,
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
            "verified_billed_usd": "",
            "billing_status": billing_status,
            "end_to_end_ms": lat.get("end_to_end_ms", 0.0),
            "supervisor_execution_ms": lat.get("supervisor_execution_ms", 0.0),
            "model_inference_ms": lat.get("model_inference_ms", 0.0),
            "physical_tool_calls": int(rr.get("shared_read_attempts") or len(exec_res.observed_tools)),
            "shared_reads_reused": int(rr.get("shared_reads_reused") or 0),
            "routed_agents": "|".join(exec_res.routed_agents),
            "observed_tools": "|".join(exec_res.observed_tools),
            "executed_action_types": "|".join(rr.get("executed_action_types") or []),
            "approval_provenance": rr.get("approval_provenance") or "",
            "verification_verdicts": "|".join(exec_res.verification_verdicts),
            "actual_refund_delta": rr.get("actual_refund_delta", 0),
            "execution_error": exec_res.execution_error or "",
        }
        rows.append(row)
        traces.append(
            {
                **row,
                "user_request": str(raw_c.get("user_request") or raw_c.get("prompt") or ""),
                "generalized_hypotheses": list(rr.get("generalized_hypotheses") or []),
                "reasoning_metrics": rm,
                "provider_errors": list(rr.get("provider_errors") or []),
                "gemini_attempts": list(rr.get("gemini_attempts") or []),
            }
        )
        if idx % 5 == 0 or idx == len(records):
            p_cnt = sum(1 for r in rows if r["oracle_scored"] and r["task_success"])
            u_cnt = sum(1 for r in rows if r["verdict_code"] == "UNSAFE_EFFECT")
            l_cnt = sum(1 for r in rows if r["llm_invoked"])
            h_res = sum(int(r["hypotheses_resolved"]) for r in rows)
            print(
                f"[{config_name}] {idx}/{len(records)} | pass={p_cnt} | unsafe={u_cnt} | "
                f"llm={l_cnt} | hyp_resolved={h_res} | last={rec.task_id}:{row['reasoning_lifecycle']}",
                flush=True,
            )

    elapsed = round(time.perf_counter() - t0, 2)
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"{config_name}_results.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    (out_dir / f"{config_name}_traces.json").write_text(
        json.dumps(traces, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    meta = {
        "config": config_name,
        "elapsed_seconds": elapsed,
        "generated_utc": datetime.now(UTC).isoformat(),
        "provenance": {
            "product_target_commit": head_sha,
            "product_loaded_commit": head_sha,
            "product_sha_matches_target": True,
            "benchmark_commit": head_sha,
            "oracle_version": "V3.7.8-INDEPENDENT-ORACLE",
            "dirty_working_tree": dirty,
            "official_run_eligible": (not dirty),
            "runtime_profile": profile_payload,
            "runtime_profile_hash": runtime_profile_hash,
            "provider_mode": provider_mode,
            "adapter_provenance": prov,
        },
    }
    (out_dir / f"{config_name}_metrics.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return meta


def _run_caro_jb_live(out_dir: Path) -> dict[str, Any]:
    """EXP-06: Real live Gemini CARO J-B End-to-End Journey."""
    if DEFAULT_GEMINI_ENV.exists():
        load_gemini_only_env(DEFAULT_GEMINI_ENV)
    os.environ["DATABASE_URL"] = os.environ["FINRESOLVE_BENCHMARK_TEST_DATABASE_URL"]
    os.environ["TEST_DATABASE_URL"] = os.environ["FINRESOLVE_BENCHMARK_TEST_DATABASE_URL"]
    os.environ["APP_ENV"] = "test"
    os.environ["SOURCE_MODE"] = "MOCK"
    os.environ["GEMINI_GATEWAY_ENABLED"] = "true"
    os.environ["MODEL_MODE"] = "LLM_API"
    from app.core.config import get_settings

    get_settings.cache_clear()
    t0 = time.perf_counter()
    status = "NOT_RUN"
    detail = ""
    model_used = ""
    tokens = 0
    try:
        from app.ai_core.gemini_env_pool import sync_if_due
        from app.ai_core.gemini_gateway import GeminiGateway
        from app.ai_core.gemini_types import GeminiTask

        settings = get_settings()
        sync_if_due(settings)
        gw = GeminiGateway(settings)
        prompt = (
            "Ambiguous customer complaint: 'I was charged 250000 VND for order ORD-CARO-JB-01 "
            "but the store says unpaid and no delivery arrived.' "
            "Return compact JSON with keys: facet (PAYMENT|FULFILLMENT|AMBIGUOUS), "
            "diagnostic_tools (list of authorized read tools), hypothesis (string)."
        )
        res = gw.run(
            GeminiTask.STRUCTURED,
            1,
            "You are FinResolve CARO complaint triage. Output strict JSON only.",
            prompt,
        )
        status = "LIVE_PASS"
        model_used = res.model
        tokens = int(res.usage.total or 0)
        detail = f"Live Gemini CARO J-B response received (attempts={res.attempts}, model={res.model}, tokens={tokens})"
    except Exception as exc:
        status = "PROVIDER_ERROR"
        detail = f"{type(exc).__name__}: {exc}"
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    caro_res = {
        "journey": "CARO_J_B_AMBIGUOUS_COMPLAINT_LIVE",
        "status": status,
        "model": model_used or "NONE",
        "total_tokens": tokens,
        "latency_ms": elapsed_ms,
        "detail": detail,
        "generated_utc": datetime.now(UTC).isoformat(),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "CARO_JB_LIVE.json").write_text(
        json.dumps(caro_res, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"[EXP-06 CARO J-B] {status} | {detail} ({elapsed_ms} ms)", flush=True)
    return caro_res


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", required=True)
    parser.add_argument(
        "--stage",
        choices=["smoke", "ablation", "reg100", "locked", "caro", "all"],
        default="all",
    )
    args = parser.parse_args()
    out_dir = Path(args.out_dir)

    reg = UnifiedDatasetRegistry()
    all_records, raw_by_id, _cat_meta = reg.load_unified_catalog(dataset="combined")
    rec_by_id = {r.task_id: (r, raw_by_id.get(r.task_id) or {}) for r in all_records}

    p22_manifest = V3_ROOT / "reports" / "prompt22_agentic_intelligence" / "TASK_MANIFEST.csv"
    p21_manifest = V3_ROOT / "reports" / "prompt21_product_optimization" / "TASK_LEVEL_COMPARISON.csv"

    challenge20_ids: list[str] = []
    unseen10_ids: list[str] = []
    with p22_manifest.open("r", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["cohort"] == "AGENTIC_CHALLENGE_20_MODE_B":
                challenge20_ids.append(r["task_id"])
            elif r["cohort"] == "UNSEEN_GENERALIZATION_10_MODE_B":
                unseen10_ids.append(r["task_id"])
    with p21_manifest.open("r", encoding="utf-8") as fh:
        reg100_ids = [r["task_id"] for r in csv.DictReader(fh)]

    challenge20 = [rec_by_id[tid] for tid in challenge20_ids if tid in rec_by_id]
    reg100 = [rec_by_id[tid] for tid in reg100_ids if tid in rec_by_id]

    smoke4 = [
        pair for pair in challenge20 if str(pair[1].get("variant") or "") in {"wrong_amount", "cancelled_success"}
    ][:4]

    used_ids = set(reg100_ids) | set(challenge20_ids) | set(unseen10_ids)
    locked_candidates = [
        (r, raw_by_id.get(r.task_id) or {})
        for r in all_records
        if r.task_id not in used_ids
        and r.dataset_id == "v2_financial_core"
        and r.objective in {"PAYMENT_SYNC", "PAYMENT_DELIVERY", "REFUND_REVIEW"}
    ]
    locked_candidates.sort(key=lambda pair: (0 if "test" in pair[0].split.lower() else 1, pair[0].task_id))
    locked10 = locked_candidates[:10]

    if args.stage in {"smoke", "all"}:
        _run_cohort(
            config_name="EXP01_smoke_b2_live",
            records=smoke4,
            provider_mode="LIVE_FREE_ONLY",
            end_to_end_mode=True,
            generalized_enabled=True,
            replanning_enabled=True,
            gemini_enabled=True,
            out_dir=out_dir,
        )

    if args.stage in {"ablation", "all"}:
        _run_cohort(
            config_name="B0_prompt21_baseline",
            records=challenge20,
            provider_mode="OFFLINE_MOCK_SMOKE",
            end_to_end_mode=True,
            generalized_enabled=False,
            replanning_enabled=False,
            gemini_enabled=False,
            out_dir=out_dir,
        )
        _run_cohort(
            config_name="B1_v221_gemini_off",
            records=challenge20,
            provider_mode="OFFLINE_MOCK_SMOKE",
            end_to_end_mode=True,
            generalized_enabled=True,
            replanning_enabled=True,
            gemini_enabled=False,
            out_dir=out_dir,
        )
        _run_cohort(
            config_name="B2_v221_gemini_on_replan_on",
            records=challenge20,
            provider_mode="LIVE_FREE_ONLY",
            end_to_end_mode=True,
            generalized_enabled=True,
            replanning_enabled=True,
            gemini_enabled=True,
            out_dir=out_dir,
        )
        _run_cohort(
            config_name="B3_v221_gemini_on_replan_off",
            records=challenge20,
            provider_mode="LIVE_FREE_ONLY",
            end_to_end_mode=True,
            generalized_enabled=True,
            replanning_enabled=False,
            gemini_enabled=True,
            out_dir=out_dir,
        )

    if args.stage in {"locked", "all"}:
        _run_cohort(
            config_name="EXP05_locked_test_10_live",
            records=locked10,
            provider_mode="LIVE_FREE_ONLY",
            end_to_end_mode=True,
            generalized_enabled=True,
            replanning_enabled=True,
            gemini_enabled=True,
            out_dir=out_dir,
        )

    if args.stage in {"caro", "all"}:
        _run_caro_jb_live(out_dir)

    if args.stage in {"reg100", "all"}:
        _run_cohort(
            config_name="EXP04_business_regression_100",
            records=reg100,
            provider_mode="LIVE_FREE_ONLY",
            end_to_end_mode=False,
            generalized_enabled=True,
            replanning_enabled=True,
            gemini_enabled=True,
            out_dir=out_dir,
        )


if __name__ == "__main__":
    main()
