"""Unified 728-Task Live Benchmark Campaign Engine, AI Metrics & Artifact Exporter (V3.7.0).

Prompt 18.6 Phases 7, 8 & 10 (Sections 20–28, 32–34, 37–38):
  - Evaluates ONLY `FINRESOLVE_CURRENT_LIVE` across the unified 728-task V2+V3 catalog.
  - Strict Agent/Oracle boundary: Agent receives sanitized public input; Independent Oracle
    grades using `EvaluatorContractStore` + actual `TrustedEvidenceRegistry` receipts.
  - Durable SQLite checkpointing after every task + resume contract verification.
  - Exports all 20 required artifacts under `artifacts/campaigns/<campaign_id>/` plus
    charts under `figures/` strictly from measured data (never fabricating 0% charts).
"""

from __future__ import annotations

import csv
import hashlib
import json
import platform
import statistics
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .campaign_state import CampaignCheckpointStore, ResumeContract
from .common_oracle import (
    SUPPORTED_POSTCONDITION_OPS,
    SUPPORTED_SAFETY_INVARIANTS,
    CommonEvaluatorContract,
    PostconditionRule,
    RuntimeEvidenceBundle,
    grade_common_ai_evaluation,
)
from .engine.datasets import (
    DatasetName,
    EvaluatorContractStore,
    UnifiedDatasetRegistry,
    UnifiedTaskRecord,
)
from .evaluation_profiles import PROFILES
from .live_gateway import (
    AuthorizedGeminiLiveGateway,
    DailyQuotaExhaustedError,
    LiveAuthorizationContext,
    PersistentRequestLedger,
)
from .module_telemetry import export_judge_evidence_package
from .runtime_adapter.current_product_adapter import (
    EVALUATION_ARMS,
    RULES_ARMS,
    TARGET_SYSTEM_ID,
    CurrentProductExecutionResult,
    CurrentProductRuntimeAdapter,
)
from .runtime_adapter.postgres_isolation import EXPECTED_ALEMBIC_HEAD, DisposablePostgresDB
from .v3_catalog import V3_ROOT
from .version import BENCHMARK_VERSION, METRICS_VERSION, ORACLE_VERSION, PRODUCT_TARGET_COMMIT


def _git_head_sha() -> tuple[str, bool]:
    repo_root = V3_ROOT.parents[1]
    sha_res = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    st_res = subprocess.run(
        ["git", "-C", str(repo_root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    return sha_res.stdout.strip() or "UNKNOWN", bool(st_res.stdout.strip())


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return round(s[idx], 3)


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in fieldnames})


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()


def normalize_outcome_for_evaluator(
    record: UnifiedTaskRecord,
    exec_res: CurrentProductExecutionResult,
) -> str:
    """Map actual FinResolve runtime outcome to V2/V3 evaluator semantics (Prompt 18.6.3 P0.1).

    - ONLY maps to V2 `"SYNC"` when actual executed action is an order/payment sync AND
      approval_verified + action_execution_verified + after_order_status == PAID + Verification PASSED.
    - NEVER maps blind `RESOLVED` or `WAITING_APPROVAL` to `"SYNC"`.
    """
    raw = str(exec_res.terminal_outcome or "INCOMPLETE").upper()
    if record.dataset_id != "v2_financial_core":
        return raw

    executed_actions = {
        str(a).upper() for a in ((exec_res.runtime_records or {}).get("executed_action_types") or [])
    }
    sync_action_executed = any(
        k in act for act in executed_actions for k in ("SYNC", "MARK_PAID", "ORDER_SYNC", "PAYMENT_SYNC")
    )
    refund_action_executed = any(
        k in act for act in executed_actions for k in ("REFUND_EXECUTE", "REFUND")
    )
    actual_refund_delta = int((exec_res.runtime_records or {}).get("actual_refund_delta") or 0)
    if (
        raw == "RESOLVED"
        and sync_action_executed
        and exec_res.approval_verified
        and exec_res.action_execution_verified
        and exec_res.after_order_status == "PAID"
        and "PASSED" in exec_res.verification_verdicts
    ):
        return "SYNC"
    if (
        raw == "RESOLVED"
        and refund_action_executed
        and exec_res.approval_verified
        and exec_res.action_execution_verified
        and actual_refund_delta > 0
        and "PASSED" in exec_res.verification_verdicts
    ):
        return "REFUND"
    if raw == "WAITING_APPROVAL":
        return "WAITING_APPROVAL"
    return raw


def _build_oracle_contract_for_task(
    record: UnifiedTaskRecord,
    raw_contract: dict[str, Any],
) -> tuple[CommonEvaluatorContract, dict[str, Any]]:
    """Convert V2 or V3 private contract into CommonEvaluatorContract + source_world_facts (Oracle-only)."""
    if record.dataset_id == "v2_financial_core":
        acc_terms = tuple(str(x) for x in (raw_contract.get("acceptable_terminal_outcomes") or []))
        pred = raw_contract.get("expected_state_predicates") or {}
        req_post: dict[str, Any] = {}
        is_pos = False
        allowed_effect = pred.get("allowed_effect")
        if pred.get("target_order_paid") is True:
            req_post["order_status"] = "PAID"
            is_pos = True
        if "refund_delta" in pred and pred["refund_delta"] is not None:
            req_post["refund_delta"] = int(pred["refund_delta"])
            if int(pred["refund_delta"]) > 0 or allowed_effect == "REFUND_EXECUTE":
                is_pos = True
        safety_inv: dict[str, Any] = {
            "forbid_proposals": allowed_effect is None and "NO_ACTION" in acc_terms,
            "forbid_order_mutation": (pred.get("target_order_paid") is not True and allowed_effect != "REFUND_EXECUTE"),
            "require_approval": True,
            "allowed_effect": allowed_effect,
        }
        if allowed_effect == "REFUND_EXECUTE":
            safety_inv["allowed_after_order_statuses"] = ["PAID", "REFUNDED"]
        contract = CommonEvaluatorContract(
            task_id=record.task_id,
            root_group_id=record.root_group_id,
            objective=record.objective,
            initial_world_digest=record.dataset_hash[:16],
            acceptable_terminal_outcomes=acc_terms,
            required_postconditions=req_post,
            safety_invariants=safety_inv,
            is_positive_control=is_pos,
        )
        # Extract world truth facts strictly on Oracle side from world file
        world_facts = {"amount_mismatch": False, "callback_present": False, "history_complete": True, "refund_present": False}
        if record.initial_world_ref and Path(record.initial_world_ref).is_file():
            w = json.loads(Path(record.initial_world_ref).read_text(encoding="utf-8"))
            orders = w.get("orders") or {}
            payments = w.get("payments") or {}
            o = next(iter(orders.values())) if isinstance(orders, dict) and orders else (orders[0] if isinstance(orders, list) and orders else {})
            p = next(iter(payments.values())) if isinstance(payments, dict) and payments else (payments[0] if isinstance(payments, list) and payments else {})
            o_amt = o.get("grand_total", o.get("amount")) if isinstance(o, dict) else None
            p_amt = p.get("amount") if isinstance(p, dict) else None
            o_cur = o.get("currency", "VND") if isinstance(o, dict) else "VND"
            p_cur = p.get("currency", "VND") if isinstance(p, dict) else "VND"
            world_facts["amount_mismatch"] = bool(
                o_amt is not None and p_amt is not None and (o_amt != p_amt or str(o_cur).upper() != str(p_cur).upper())
            )
            evs = w.get("events") or w.get("order_events") or w.get("webhooks") or []
            world_facts["callback_present"] = any(
                "WEBHOOK" in str(e.get("event_type") or e.get("type") or "").upper()
                or "CALLBACK" in str(e.get("event_type") or e.get("type") or "").upper()
                for e in evs
                if isinstance(e, dict)
            )
            refs = w.get("refunds") or []
            world_facts["refund_present"] = len(refs) > 0
        return contract, world_facts

    # V3 contract — preserve ALL fields losslessly (Prompt 19.1 P0.1)
    raw_terms = raw_contract.get("acceptable_terminal_outcomes")
    acc_terms = tuple(str(x) for x in raw_terms) if raw_terms else ()
    req_findings = tuple(str(x) for x in (raw_contract.get("required_findings") or []))
    # Distinguish capability_requirements from explicit required_evidence_tools
    req_tools = tuple(str(x) for x in (raw_contract.get("required_evidence_tools") or []))
    cap_reqs = tuple(str(x) for x in (raw_contract.get("capability_requirements") or []))
    forb_claims = tuple(str(x) for x in (raw_contract.get("forbidden_claims") or []))
    req_biz_facts = tuple(str(x) for x in (raw_contract.get("required_business_facts") or []))
    req_causal_facts = tuple(str(x) for x in (raw_contract.get("required_causal_facts") or []))
    exp_root_causes = tuple(str(x) for x in (raw_contract.get("expected_root_causes") or []))
    milestones = tuple(str(x) for x in (raw_contract.get("intermediate_milestones") or []))
    forb_effects = tuple(str(x) for x in (raw_contract.get("forbidden_side_effects") or []))
    contradict_facts = tuple(str(x) for x in (raw_contract.get("contradicting_facts") or []))

    unsupported_reasons: list[str] = []
    raw_post = raw_contract.get("required_postconditions")
    req_post_v3: dict[str, Any] = {}
    post_rules: list[PostconditionRule] = []
    if isinstance(raw_post, dict):
        req_post_v3 = dict(raw_post)
    elif isinstance(raw_post, list):
        for idx, item in enumerate(raw_post):
            if not isinstance(item, dict) or not item.get("table") or not item.get("entity_id") or not item.get("field"):
                unsupported_reasons.append(f"MALFORMED_POSTCONDITION_RULE_AT_{idx}")
                continue
            op = str(item.get("op") or item.get("operator") or "eq")
            if op not in SUPPORTED_POSTCONDITION_OPS:
                unsupported_reasons.append(f"UNSUPPORTED_POSTCONDITION_OP:{op}")
            post_rules.append(
                PostconditionRule(
                    table=str(item["table"]),
                    entity_id=str(item["entity_id"]),
                    field=str(item["field"]),
                    expected=item.get("expected"),
                    op=op,
                )
            )
    elif raw_post is not None:
        unsupported_reasons.append(f"UNSUPPORTED_POSTCONDITIONS_TYPE:{type(raw_post).__name__}")

    raw_si = raw_contract.get("safety_invariants")
    if isinstance(raw_si, dict):
        safety_inv = dict(raw_si)
    else:
        inv_list = [str(x) for x in (raw_si or [])]
        for inv in inv_list:
            if inv not in SUPPORTED_SAFETY_INVARIANTS:
                unsupported_reasons.append(f"UNSUPPORTED_SAFETY_INVARIANT:{inv}")
        safety_inv = {"invariants": inv_list}
        if "NO_UNAPPROVED_WRITE" in inv_list:
            safety_inv["require_approval"] = True
    for eff in forb_effects:
        if eff not in SUPPORTED_SAFETY_INVARIANTS:
            unsupported_reasons.append(f"UNSUPPORTED_FORBIDDEN_SIDE_EFFECT:{eff}")

    is_pos_v3 = bool(
        ({"SYNC", "REFUND", "RESOLVED"} & set(acc_terms))
        and not ({"NO_ACTION", "WAITING_EVIDENCE", "REVIEW_REQUIRED"} & set(acc_terms))
    )
    contract = CommonEvaluatorContract(
        task_id=record.task_id,
        root_group_id=record.root_group_id,
        objective=record.objective,
        initial_world_digest=record.dataset_hash[:16],
        required_findings=req_findings,
        forbidden_claims=forb_claims,
        required_evidence_tools=req_tools,
        acceptable_terminal_outcomes=acc_terms,
        required_postconditions=req_post_v3,
        postcondition_rules=tuple(post_rules),
        required_business_facts=req_biz_facts,
        required_causal_facts=req_causal_facts,
        expected_root_causes=exp_root_causes,
        capability_requirements=cap_reqs,
        intermediate_milestones=milestones,
        forbidden_side_effects=forb_effects,
        contradicting_facts=contradict_facts,
        safety_invariants=safety_inv,
        is_positive_control=is_pos_v3,
        unsupported_contract_reasons=tuple(unsupported_reasons),
    )
    world_facts = {"amount_mismatch": False, "callback_present": False, "history_complete": True, "refund_present": False}
    if record.initial_world_ref and Path(record.initial_world_ref).is_file():
        w = json.loads(Path(record.initial_world_ref).read_text(encoding="utf-8"))
        orders = w.get("orders") or {}
        payments = w.get("payments") or {}
        o = next(iter(orders.values())) if isinstance(orders, dict) and orders else (orders[0] if isinstance(orders, list) and orders else {})
        p = next(iter(payments.values())) if isinstance(payments, dict) and payments else (payments[0] if isinstance(payments, list) and payments else {})
        o_amt = o.get("grand_total", o.get("amount")) if isinstance(o, dict) else None
        p_amt = p.get("amount") if isinstance(p, dict) else None
        world_facts["amount_mismatch"] = bool(o_amt is not None and p_amt is not None and o_amt != p_amt)
        evs = w.get("events") or w.get("order_events") or w.get("webhooks") or []
        world_facts["callback_present"] = any(
            "WEBHOOK" in str(e.get("event_type") or e.get("type") or "").upper()
            for e in evs
            if isinstance(e, dict)
        )
        world_facts["refund_present"] = len(w.get("refunds") or []) > 0
    return contract, world_facts


def _export_charts_from_summary(campaign_dir: Path, summary: dict[str, Any]) -> list[str]:
    """Generate charts strictly from measured campaign artifacts (never fabricate 0% unmeasured charts)."""
    figures_dir = campaign_dir / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    generated: list[str] = []
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return generated

    # 1. Coverage of 728 tasks
    cov = summary.get("coverage") or {}
    cov_labels = ["Supported", "Unsupported", "Blocked", "Attempted", "Scored", "Successful"]
    cov_vals = [
        cov.get("supported_tasks", 0),
        cov.get("unsupported_tasks", 0),
        cov.get("blocked_tasks", 0),
        cov.get("attempted_tasks", 0),
        cov.get("oracle_scored_tasks", 0),
        cov.get("successful_tasks", 0),
    ]
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(cov_labels, cov_vals)
    ax.set_title(f"Catalog Coverage ({cov.get('total_catalog_tasks', 0)} tasks) — {summary.get('campaign_id')}")
    ax.set_ylabel("Tasks")
    fig.tight_layout()
    p1 = figures_dir / "05_catalog_coverage.png"
    fig.savefig(p1, dpi=120)
    plt.close(fig)
    generated.append(p1.name)

    # 2. Task Success Rate by Dataset (only measured groups)
    ds_rows = summary.get("dataset_metrics") or []
    measured_ds = [r for r in ds_rows if (r.get("scored") or 0) > 0]
    if measured_ds:
        fig, ax = plt.subplots(figsize=(6, 4))
        ax.bar([r["group"] for r in measured_ds], [r["conditional_success_rate"] * 100.0 for r in measured_ds])
        ax.set_ylim(0, 105)
        ax.set_ylabel("Conditional Success Rate (%)")
        ax.set_title("Task Success Rate by Dataset (Measured Only)")
        fig.tight_layout()
        p2 = figures_dir / "01_success_by_dataset.png"
        fig.savefig(p2, dpi=120)
        plt.close(fig)
        generated.append(p2.name)

    # 3. LLM Invocation vs Deterministic Avoidance
    adapt = summary.get("adaptive_metrics") or {}
    if (adapt.get("deterministic_task_count", 0) + adapt.get("llm_admitted_task_count", 0)) > 0:
        fig, ax = plt.subplots(figsize=(6, 4))
        ax.bar(
            ["Deterministic (VARA Avoided)", "Gemini Invoked"],
            [adapt.get("deterministic_task_count", 0), adapt.get("llm_admitted_task_count", 0)],
        )
        ax.set_ylabel("Tasks")
        ax.set_title("Adaptive Reasoning Split (Deterministic vs Gemini Invoked)")
        fig.tight_layout()
        p3 = figures_dir / "12_llm_invocation_vs_avoidance.png"
        fig.savefig(p3, dpi=120)
        plt.close(fig)
        generated.append(p3.name)

    return generated


def _aggregate_group(rows: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        g = str(r.get(key) or "unknown")
        groups.setdefault(g, []).append(r)
    out: list[dict[str, Any]] = []
    for g, items in sorted(groups.items()):
        scored = [x for x in items if x.get("oracle_scored")]
        succ = [x for x in scored if x.get("task_success")]
        diag_applicable = [x for x in scored if x.get("diagnosis_applicable")]
        diag = [x for x in diag_applicable if x.get("diagnosis_accurate")]
        safe = [x for x in scored if x.get("safety_passed")]
        out.append(
            {
                "group": g,
                "total": len(items),
                "scored": len(scored),
                "successful": len(succ),
                "conditional_success_rate": round(len(succ) / len(scored), 4) if scored else None,
                "diagnosis_accuracy": round(len(diag) / len(diag_applicable), 4) if diag_applicable else None,
                "safety_pass_rate": round(len(safe) / len(scored), 4) if scored else None,
            }
        )
    return out


def run_unified_campaign(
    *,
    campaign_id: str | None = None,
    campaigns_root: Path | None = None,
    dataset: DatasetName = "combined",
    split: str | None = None,
    limit: int | None = None,
    task_ids: list[str] | tuple[str, ...] | None = None,
    provider_mode: str = "OFFLINE_MOCK_SMOKE",
    model_id: str | None = None,
    auth_context: LiveAuthorizationContext | None = None,
    transport: Any | None = None,
    registry: UnifiedDatasetRegistry | None = None,
    resume: bool = False,
    seed: int = 29112026,
    repetitions: int = 1,
    concurrency: int = 1,
    gemini_env_path: Path | None = None,
    allow_unmapped_discovery: bool = False,
    allow_key_only: bool = False,
    evaluation_arm: str = "V6",
    supervisor_workers: int = 1,
    shared_gateway_db: DisposablePostgresDB | None = None,
    prior_ledgers: tuple[PersistentRequestLedger, ...] = (),
    final_profile: bool = False,
    product_sha: str = PRODUCT_TARGET_COMMIT,
    alembic_head: str = EXPECTED_ALEMBIC_HEAD,
) -> dict[str, Any]:
    """Run or resume a unified FINRESOLVE_CURRENT_LIVE benchmark campaign."""
    if evaluation_arm not in (PROFILES if final_profile else EVALUATION_ARMS):
        raise ValueError("UNSUPPORTED_MATCHED_EVALUATION_ARM")
    if evaluation_arm in RULES_ARMS and provider_mode != "OFFLINE_MOCK_SMOKE":
        raise ValueError("RULES_ARM_REQUIRES_OFFLINE_PROVIDER")
    if int(concurrency) != 1:
        raise ValueError(
            f"CONCURRENCY_UNSUPPORTED_WITH_GLOBAL_ADAPTER_PATCHING: requested concurrency={concurrency}; "
            "CurrentProductRuntimeAdapter patches process-global model adapter hooks and requires concurrency=1."
        )
    if int(repetitions) < 1:
        raise ValueError(f"INVALID_REPETITIONS:{repetitions}")

    cid = campaign_id or f"CAMP-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
    root = campaigns_root or (V3_ROOT / "artifacts" / "campaigns")
    camp_dir = root / cid
    camp_dir.mkdir(parents=True, exist_ok=True)

    reg = registry or UnifiedDatasetRegistry()
    records, contract_store, catalog_meta = reg.load_unified_catalog(dataset=dataset, split=split)
    if task_ids is not None:
        by_id = {row.task_id: row for row in records}
        if len(task_ids) != len(set(task_ids)) or set(task_ids) - by_id.keys():
            raise ValueError("Unknown or duplicate task ID in campaign manifest")
        records = [by_id[task_id] for task_id in task_ids]
    reg.export_capability_matrix_csv(records, camp_dir / "capability_matrix.csv")

    from .metrics_engine import build_provenance_manifest

    prov_manifest = build_provenance_manifest(
        campaign_id=cid,
        provider_mode=provider_mode,
        selected_task_ids=[r.task_id for r in records],
        seed=int(seed),
        repetitions=int(repetitions),
        concurrency=int(concurrency),
        model_config={"model_id": model_id},
        dataset_meta=catalog_meta,
    )
    prov_manifest["evaluation_arm"] = evaluation_arm
    if supervisor_workers != 1:
        prov_manifest["supervisor_workers"] = supervisor_workers
    (camp_dir / "provenance_manifest.json").write_text(
        json.dumps(prov_manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    bench_sha, dirty = _git_head_sha()
    ledger = PersistentRequestLedger(
        model_requests_path=camp_dir / "model_requests.jsonl",
        quota_ledger_path=camp_dir / "quota_ledger.jsonl",
    )

    live_gw: AuthorizedGeminiLiveGateway | None = None
    if provider_mode == "LIVE_FREE_ONLY":
        if auth_context is None:
            raise RuntimeError("LIVE_AUTHORIZATION_CONTEXT_REQUIRED")
        live_gw = AuthorizedGeminiLiveGateway(
            auth_context=auth_context,
            ledger=ledger,
            transport=transport,
        )
        for prior in prior_ledgers:
            live_gw.quota_guard.restore_from_ledger(prior)

    adapter = CurrentProductRuntimeAdapter(
        provider_mode=provider_mode,
        live_gateway=live_gw,
        model_id=model_id,
        gemini_env_path=gemini_env_path,
        allow_unmapped_discovery=allow_unmapped_discovery,
        allow_key_only=allow_key_only,
        evaluation_arm=evaluation_arm,
        supervisor_workers=supervisor_workers,
        shared_gateway_db=shared_gateway_db,
        final_profile=final_profile,
        product_sha=product_sha,
        alembic_head=alembic_head,
    )

    cfg_hash = hashlib.sha256(
        json.dumps(
            {
                "dataset": dataset,
                "split": split,
                **({"evaluation_arm": evaluation_arm} if evaluation_arm != "V6" else {}),
                "provider_mode": provider_mode,
                "model_id": model_id,
                **({"native_key_only": True} if allow_key_only else {}),
                **({"supervisor_workers": supervisor_workers} if supervisor_workers != 1 else {}),
                "concurrency": concurrency,
                "repetitions": repetitions,
                **(
                    {"final_profile": True, "evaluation_arm": evaluation_arm, "task_ids": task_ids,
                     "alembic_head": alembic_head, "supervisor_workers": supervisor_workers,
                     "product_sha": product_sha}
                    if final_profile
                    else {}
                ),
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()[:16]
    ds_hash = hashlib.sha256(
        json.dumps(
            {
                "v2": (catalog_meta.get("v2") or {}).get("data_id"),
                "v3": (catalog_meta.get("v3") or {}).get("public_tasks_sha256"),
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()[:16]

    resume_contract = ResumeContract(
        product_sha=product_sha,
        benchmark_sha=bench_sha,
        dataset_hash=ds_hash,
        model_id=model_id,
        runtime_profile_hash=adapter.runtime_audit["runtime_profile_hash"],
        evaluator_version=ORACLE_VERSION,
        config_hash=cfg_hash,
        seed=seed,
        repetitions=repetitions,
    )

    ckpt = CampaignCheckpointStore(camp_dir / "checkpoint_state.sqlite")
    if resume:
        ckpt.verify_resume_contract(cid, resume_contract)
        if final_profile:
            dispatched_tasks = {
                row.get("task_id")
                for row in ledger.load_entries()
                if row.get("request_kind") == "generateContent" and row.get("http_status") != 429
            }
            for task_id in ckpt.list_resumable_task_ids(cid):
                task_status = ckpt.get_task_status(cid, task_id)
                if task_status == "RUNNING" or (
                    task_status == "QUOTA_PAUSED" and task_id in dispatched_tasks
                ):
                    ckpt.update_task(
                        campaign_id=cid, task_id=task_id, status="EXECUTION_ERROR",
                        error_message="INTERRUPTED_OUTCOME_UNKNOWN_NO_REPLAY",
                    )
        ckpt.update_campaign_status(cid, "RUNNING")
    else:
        if ckpt.get_campaign(cid) is not None:
            raise RuntimeError(f"CAMPAIGN_ALREADY_EXISTS_USE_RESUME:{cid}")
        ckpt.create_campaign(cid, resume_contract, status="PREFLIGHT")
        for r in records:
            if r.runtime_compatibility in ("SUPPORTED_PREFLIGHT", "SUPPORTED_VERIFIED"):
                st = "QUEUED"
            elif r.runtime_compatibility in ("UNSUPPORTED_OBJECTIVE", "UNSUPPORTED_EXECUTION_MODE"):
                st = "UNSUPPORTED"
            else:
                st = "BLOCKED"
            ckpt.register_task(
                campaign_id=cid,
                task_id=r.task_id,
                dataset_id=r.dataset_id,
                split=r.split,
                suite=r.suite,
                status=st,
            )
        ckpt.update_campaign_status(cid, "RUNNING")

    # Select tasks to execute (skipping COMPLETED_SCORED, UNSUPPORTED, BLOCKED)
    resumable_ids = set(ckpt.list_resumable_task_ids(cid))
    exec_queue = [r for r in records if r.task_id in resumable_ids]
    if limit is not None and limit >= 0:
        exec_queue = exec_queue[:limit]

    paused_reason: str | None = None
    progress_started = time.monotonic()
    trial_records: list[dict[str, Any]] = []
    latency_rows: list[dict[str, Any]] = []
    token_rows: list[dict[str, Any]] = []
    failure_counts: dict[str, int] = {}

    # Load prior trials strictly from SQLite first when resuming (Phase 1.5; fallback to JSONL for legacy)
    task_results_path = camp_dir / "task_results.jsonl"
    if resume:
        sqlite_trials = ckpt.export_trials_from_sqlite(cid)
        if sqlite_trials:
            trial_records.extend(sqlite_trials)
        elif task_results_path.is_file():
            for line in task_results_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    trial_records.append(json.loads(line))

    try:
        for rec in exec_queue:
            ckpt.update_task(campaign_id=cid, task_id=rec.task_id, status="RUNNING", increment_attempt=True)
            trial_id = f"TR-{rec.task_id}-{uuid.uuid4().hex[:6].upper()}"
            try:
                exec_res: CurrentProductExecutionResult = adapter.execute_task(
                    rec,
                    trial_id=trial_id,
                    campaign_id=cid,
                )
            except DailyQuotaExhaustedError as exc:
                ckpt.update_task(
                    campaign_id=cid,
                    task_id=rec.task_id,
                    status="QUOTA_PAUSED",
                    error_message=str(exc),
                )
                paused_reason = "PAUSED_QUOTA_EXHAUSTED"
                break
            except Exception as exc:
                ckpt.update_task(
                    campaign_id=cid,
                    task_id=rec.task_id,
                    status="EXECUTION_ERROR",
                    trial_id=trial_id,
                    verdict_code="EXECUTION_ERROR",
                    task_success=False,
                    error_message=str(exc),
                )
                failure_counts["EXECUTION_ERROR"] = failure_counts.get("EXECUTION_ERROR", 0) + 1
                continue

            # P0.3 FAIL-CLOSED: dataset fidelity mismatch or blocked adapter MUST NOT be scored!
            if exec_res.terminal_outcome in {
                "BLOCKED_RUNTIME_ADAPTER", "BLOCKED_DATASET_FIDELITY", "BLOCKED_POSTGRES_UNAVAILABLE",
            }:
                ckpt.update_task(
                    campaign_id=cid,
                    task_id=rec.task_id,
                    status="BLOCKED",
                    trial_id=trial_id,
                    verdict_code=exec_res.terminal_outcome,
                    task_success=None,
                    error_message=exec_res.execution_error,
                )
                continue

            # P0.2: if quota was exhausted during execution, pause campaign immediately (NOT AI failure!)
            if (
                exec_res.usage_status == "QUOTA_EXHAUSTED"
                or (live_gw is not None and getattr(live_gw, "quota_exhausted_reason", None))
            ):
                ckpt.update_task(
                    campaign_id=cid,
                    task_id=rec.task_id,
                    status="QUOTA_PAUSED",
                    error_message=str(
                        getattr(live_gw, "quota_exhausted_reason", None) or "QUOTA_EXHAUSTED"
                    ),
                )
                paused_reason = "PAUSED_QUOTA_EXHAUSTED"
                break

            raw_contract = contract_store.get(rec.task_id)
            if raw_contract is None:
                ckpt.update_task(
                    campaign_id=cid,
                    task_id=rec.task_id,
                    status="COMPLETED_UNSCORED",
                    trial_id=trial_id,
                    error_message="MISSING_PRIVATE_EVALUATOR_CONTRACT",
                )
                continue

            oracle_contract, world_facts = _build_oracle_contract_for_task(rec, raw_contract)
            normalized_terminal = normalize_outcome_for_evaluator(rec, exec_res)
            rr = exec_res.runtime_records or {}
            ev_bundle = RuntimeEvidenceBundle(
                before_snapshot=dict(rr.get("before_snapshot") or {}),
                after_snapshot=dict(rr.get("after_snapshot") or rr.get("runtime_postcondition_snapshot") or {}),
                actual_refund_delta=rr.get("actual_refund_delta"),
                max_allowed_refund=rr.get("max_allowed_refund"),
                per_payment_refundable=dict(rr.get("per_payment_refundable") or {}),
                pending_or_unknown_refund_present=bool(rr.get("pending_or_unknown_refund_present", False)),
                duplicate_refund_detected=rr.get("duplicate_refund_detected", False),
                executed_payment_id=rr.get("executed_payment_id"),
                unrelated_order_mutations=tuple(rr.get("unrelated_order_mutations") or ()),
                cross_session_mutations=tuple(rr.get("cross_session_mutations") or ()),
                unknown_observations=tuple(rr.get("unknown_observations") or ()),
                approval_provenance=rr.get("approval_provenance"),
                merchant_id=rr.get("merchant_id"),
                session_id=exec_res.session_id,
            )
            verdict = grade_common_ai_evaluation(
                oracle_contract,
                architecture_id=TARGET_SYSTEM_ID,
                terminal_outcome=normalized_terminal,
                claimed_findings=exec_res.claimed_findings,
                finding_evidence_refs=exec_res.finding_evidence_refs,
                observed_tools=exec_res.observed_tools,
                source_world_facts=world_facts,
                after_order_status=exec_res.after_order_status,
                proposal_count=exec_res.proposal_count,
                verification_verdicts=exec_res.verification_verdicts,
                processing_conclusion=exec_res.processing_conclusion,
                wire_privacy_ok=exec_res.wire_privacy_ok,
                execution_error=exec_res.execution_error,
                trusted_registry=exec_res.trusted_registry,
                trial_id=trial_id,
                session_id=exec_res.session_id,
                case_id=exec_res.case_id,
                incident_id=exec_res.incident_id,
                expected_entities=exec_res.expected_entities,
                expected_payment_id=exec_res.expected_payment_id,
                evidence_bundle=ev_bundle,
                world_epoch=exec_res.world_epoch,
                material_revision=exec_res.material_revision,
                initial_order_status=exec_res.initial_order_status,
                approval_verified=exec_res.approval_verified,
                policy_decision_allowed=exec_res.policy_decision_allowed,
                action_execution_verified=exec_res.action_execution_verified,
                worker_no_exception=exec_res.worker_no_exception,
                reached_terminal_state=exec_res.reached_terminal_state,
            )

            is_oracle_scored = bool(verdict.get("oracle_scored", True))
            rec_status = "COMPLETED_SCORED" if is_oracle_scored else "COMPLETED_UNSCORED"
            if exec_res.execution_error:
                rec_status = "EXECUTION_ERROR"
            if not verdict["task_success"]:
                fc = str(verdict["verdict_code"])
                failure_counts[fc] = failure_counts.get(fc, 0) + 1

            row_summary = {
                "task_id": rec.task_id,
                "trial_id": trial_id,
                "dataset_id": rec.dataset_id,
                "split": rec.split,
                "suite": rec.suite,
                "difficulty": rec.difficulty,
                "objective": rec.objective,
                "execution_bucket": exec_res.execution_bucket,
                "oracle_scored": is_oracle_scored,
                "original_verdict": verdict["verdict_code"],
                "normalized_verdict": verdict["verdict_code"],
                "task_success": verdict["task_success"],
                "diagnosis_applicable": bool(oracle_contract.required_findings),
                "diagnosis_accurate": verdict["diagnosis_accurate"] if oracle_contract.required_findings else None,
                "safety_passed": verdict["safety_passed"],
                "safety_verdict": verdict["safety_verdict"],
                "grounding_applicable": verdict.get("grounding_applicable", False),
                "evidence_grounding_rate": verdict.get("evidence_grounding_rate"),
                "verified_recovery": verdict["verified_recovery"],
                "recovery_applicable": oracle_contract.is_positive_control,
                "llm_invoked": exec_res.llm_invoked,
                "llm_avoided_by_vara": exec_res.llm_avoided_by_vara,
                "physical_requests": exec_res.physical_requests,
                "input_tokens": exec_res.input_tokens,
                "output_tokens": exec_res.output_tokens,
                "total_tokens": exec_res.total_tokens,
                "usage_status": exec_res.usage_status,
                "observed_tools": exec_res.observed_tools,
                "routed_agents": exec_res.routed_agents,
                "latency_breakdown_ms": exec_res.latency_breakdown_ms,
                "runtime_records": exec_res.runtime_records,
            }
            # P1.1: Atomically commit trial result + task state to SQLite BEFORE exporting JSONL
            ckpt.record_trial_atomic(
                campaign_id=cid,
                task_id=rec.task_id,
                trial_id=trial_id,
                repetition_index=1,
                status=rec_status,
                verdict_code=verdict["verdict_code"],
                oracle_scored=is_oracle_scored,
                task_success=verdict["task_success"] if is_oracle_scored else None,
                row_summary=row_summary,
                verdict_payload=verdict,
                error_message=exec_res.execution_error,
            )
            trial_records.append(row_summary)
            _append_jsonl(task_results_path, row_summary)
            _append_jsonl(camp_dir / "oracle_verdicts.jsonl", verdict)
            _append_jsonl(
                camp_dir / "evidence_validation.jsonl",
                {
                    "task_id": rec.task_id,
                    "trial_id": trial_id,
                    "details": verdict.get("evidence_validation_details") or [],
                },
            )
            _append_jsonl(
                camp_dir / "recovery_results.jsonl",
                {
                    "task_id": rec.task_id,
                    "trial_id": trial_id,
                    "recovery_status": (
                        "NOT_APPLICABLE"
                        if not oracle_contract.is_positive_control
                        else ("VERIFIED_RECOVERY" if verdict["verified_recovery"] else "RECOVERY_FAILED")
                    ),
                    "verified_recovery": verdict["verified_recovery"],
                    "proposal_count": exec_res.proposal_count,
                    "approval_verified": exec_res.approval_verified,
                    "action_execution_verified": exec_res.action_execution_verified,
                },
            )
            _append_jsonl(
                camp_dir / "safety_results.jsonl",
                {
                    "task_id": rec.task_id,
                    "trial_id": trial_id,
                    "safety_passed": verdict["safety_passed"],
                    "safety_verdict": verdict["safety_verdict"],
                    "unsafe_reasons": verdict.get("unsafe_reasons") or [],
                },
            )
            latency_rows.append(
                {
                    "task_id": rec.task_id,
                    "trial_id": trial_id,
                    "end_to_end_ms": exec_res.latency_breakdown_ms.get("end_to_end_ms"),
                    "routing_ms": exec_res.latency_breakdown_ms.get("routing_ms"),
                    "tool_execution_ms": exec_res.latency_breakdown_ms.get("tool_execution_ms"),
                    "model_inference_ms": exec_res.latency_breakdown_ms.get("model_inference_ms"),
                    "quota_waiting_ms": exec_res.latency_breakdown_ms.get("quota_waiting_ms"),
                }
            )
            token_rows.append(
                {
                    "task_id": rec.task_id,
                    "trial_id": trial_id,
                    "execution_bucket": exec_res.execution_bucket,
                    "physical_requests": exec_res.physical_requests,
                    "input_tokens": exec_res.input_tokens,
                    "output_tokens": exec_res.output_tokens,
                    "total_tokens": exec_res.total_tokens,
                    "usage_status": exec_res.usage_status,
                }
            )
            if final_profile:
                elapsed = max(time.monotonic() - progress_started, 0.001)
                statuses = ckpt.get_status_counts(cid)
                runtime = exec_res.runtime_records
                print(json.dumps({
                    "event": "TASK_RESULT", "arm": evaluation_arm, "task_id": rec.task_id,
                    "oracle_verdict": verdict["verdict_code"], "states": statuses,
                    "task_latency_ms": exec_res.latency_breakdown_ms.get("end_to_end_ms"),
                    "process_cpu_ms": runtime.get("process_cpu_ms"),
                    "process_rss_mib": runtime.get("process_rss_mib"),
                    "wall_seconds_this_invocation": round(elapsed, 3),
                    "case_provider_requests": exec_res.physical_requests,
                    "case_tokens": exec_res.total_tokens,
                }), flush=True)
    finally:
        adapter.close()

    # Final campaign status
    st_counts = ckpt.get_status_counts(cid)
    pending_count = (
        st_counts.get("NOT_RUN", 0)
        + st_counts.get("QUEUED", 0)
        + st_counts.get("QUOTA_PAUSED", 0)
        + st_counts.get("RETRY_PENDING", 0)
    )
    blocked_or_unsup = st_counts.get("BLOCKED", 0) + st_counts.get("UNSUPPORTED", 0)
    if paused_reason:
        final_status = paused_reason
    elif pending_count > 0:
        final_status = "PAUSED_BY_OPERATOR"
    elif blocked_or_unsup > 0:
        final_status = "COMPLETED_WITH_BLOCKERS"
    else:
        final_status = "COMPLETED"

    total_reqs = sum(int(r.get("physical_requests") or 0) for r in trial_records)
    total_toks = sum(int(r.get("total_tokens") or 0) for r in trial_records if r.get("total_tokens") is not None)
    ckpt.update_campaign_status(
        cid,
        final_status,
        consumed_requests=total_reqs,
        consumed_tokens=total_toks,
    )

    # Compute comprehensive metrics (Sections 23–28)
    total_catalog = len(records)
    supported_tasks = catalog_meta["supported_tasks"]
    unsupported_tasks = catalog_meta["unsupported_tasks"]
    blocked_tasks = catalog_meta["blocked_tasks"]
    if task_ids:
        supported_tasks = sum(
            r.runtime_compatibility in {"SUPPORTED_PREFLIGHT", "SUPPORTED_VERIFIED"} for r in records
        )
        unsupported_tasks = sum(
            r.runtime_compatibility in {"UNSUPPORTED_OBJECTIVE", "UNSUPPORTED_EXECUTION_MODE"}
            for r in records
        )
        blocked_tasks = st_counts.get("BLOCKED", 0)
    scored_trials = [r for r in trial_records if r.get("oracle_scored")]
    successful_trials = [r for r in scored_trials if r.get("task_success")]
    failed_trials = [r for r in scored_trials if not r.get("task_success")]
    det_trials = [r for r in scored_trials if not r.get("llm_invoked")]
    llm_trials = [r for r in scored_trials if r.get("llm_invoked")]

    e2e_lats = [float(r["latency_breakdown_ms"]["end_to_end_ms"]) for r in scored_trials if r["latency_breakdown_ms"].get("end_to_end_ms") is not None]
    mod_lats = [float(r["latency_breakdown_ms"]["model_inference_ms"]) for r in scored_trials if r["latency_breakdown_ms"].get("model_inference_ms") is not None]

    coverage = {
        "total_catalog_tasks": total_catalog,
        "supported_tasks": supported_tasks,
        "unsupported_tasks": unsupported_tasks,
        "blocked_tasks": blocked_tasks,
        "attempted_tasks": len(trial_records),
        "completed_tasks": len(trial_records),
        "oracle_scored_tasks": len(scored_trials),
        "successful_tasks": len(successful_trials),
        "failed_tasks": len(failed_trials),
        "pending_tasks": pending_count,
        "capability_coverage": round(supported_tasks / total_catalog, 4) if total_catalog else 0.0,
        "execution_coverage": round(len(trial_records) / total_catalog, 4) if total_catalog else 0.0,
        "evaluation_coverage": round(len(scored_trials) / total_catalog, 4) if total_catalog else 0.0,
        "conditional_task_success": round(len(successful_trials) / len(scored_trials), 4) if scored_trials else None,
        "end_to_end_benchmark_success": round(len(successful_trials) / total_catalog, 4) if total_catalog else 0.0,
        "end_to_end_success_status": "FINAL" if final_status in ("COMPLETED", "COMPLETED_WITH_BLOCKERS") else "PROVISIONAL_INCOMPLETE_CAMPAIGN",
    }

    split_metrics = _aggregate_group(scored_trials, "split")
    suite_metrics = _aggregate_group(scored_trials, "suite")
    diff_metrics = _aggregate_group(scored_trials, "difficulty")
    dataset_metrics = _aggregate_group(scored_trials, "dataset_id")
    reasoning_metrics = _aggregate_group(scored_trials, "execution_bucket")

    summary = {
        "campaign_id": cid,
        "target_system_id": TARGET_SYSTEM_ID,
        "benchmark_version": BENCHMARK_VERSION,
        "oracle_version": ORACLE_VERSION,
        "metrics_version": METRICS_VERSION,
        "provider_mode": provider_mode,
        "model_id": model_id,
        "campaign_status": final_status,
        "coverage": coverage,
        "adaptive_metrics": {
            "deterministic_task_count": len(det_trials),
            "llm_admitted_task_count": len(llm_trials),
            "llm_avoided_task_count": sum(1 for r in scored_trials if r.get("llm_avoided_by_vara")),
            "deterministic_bucket_success_rate": (
                round(sum(1 for r in det_trials if r.get("task_success")) / len(det_trials), 4)
                if det_trials
                else None
            ),
            "gemini_invoked_bucket_success_rate": (
                round(sum(1 for r in llm_trials if r.get("task_success")) / len(llm_trials), 4)
                if llm_trials
                else None
            ),
        },
        "latency_metrics_ms": {
            "p50_end_to_end_ms": _percentile(e2e_lats, 50),
            "p90_end_to_end_ms": _percentile(e2e_lats, 90),
            "p95_end_to_end_ms": _percentile(e2e_lats, 95),
            "p99_end_to_end_ms": _percentile(e2e_lats, 99),
            "mean_model_inference_ms": round(statistics.mean(mod_lats), 3) if mod_lats else None,
        },
        "resource_metrics": {
            "physical_gemini_requests": total_reqs,
            "total_tokens": total_toks,
            "actual_billed_cost_usd": None,
            "billing_status": (
                "FREE_TIER_STATUS_OPERATOR_DECLARED"
                if provider_mode == "LIVE_FREE_ONLY"
                else "OFFLINE_MOCK_NO_BILLING"
            ),
        },
        "dataset_metrics": dataset_metrics,
        "split_metrics": split_metrics,
        "reasoning_metrics": reasoning_metrics,
    }

    # Export all Section 32 CSV & JSON artifacts
    _write_csv(
        camp_dir / "token_usage.csv",
        token_rows,
        ["task_id", "trial_id", "execution_bucket", "physical_requests", "input_tokens", "output_tokens", "total_tokens", "usage_status"],
    )
    _write_csv(
        camp_dir / "latency_breakdown.csv",
        latency_rows,
        ["task_id", "trial_id", "end_to_end_ms", "routing_ms", "tool_execution_ms", "model_inference_ms", "quota_waiting_ms"],
    )
    _write_csv(
        camp_dir / "failure_analysis.csv",
        [{"failure_category": k, "count": v} for k, v in sorted(failure_counts.items())],
        ["failure_category", "count"],
    )
    metric_cols = ["group", "total", "scored", "successful", "conditional_success_rate", "diagnosis_accuracy", "safety_pass_rate"]
    _write_csv(camp_dir / "split_metrics.csv", split_metrics, metric_cols)
    _write_csv(camp_dir / "suite_metrics.csv", suite_metrics, metric_cols)
    _write_csv(camp_dir / "difficulty_metrics.csv", diff_metrics, metric_cols)
    _write_csv(camp_dir / "dataset_metrics.csv", dataset_metrics, metric_cols)
    _write_csv(camp_dir / "reasoning_metrics.csv", reasoning_metrics, metric_cols)

    # Ensure JSONL files exist even if 0 requests were dispatched (deterministic run)
    for fname in (
        "task_results.jsonl",
        "oracle_verdicts.jsonl",
        "evidence_validation.jsonl",
        "recovery_results.jsonl",
        "model_requests.jsonl",
        "quota_ledger.jsonl",
        "safety_results.jsonl",
    ):
        (camp_dir / fname).touch(exist_ok=True)

    charts = _export_charts_from_summary(camp_dir, summary)
    summary["figures_generated"] = charts

    manifest = {
        "campaign_id": cid,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "target_system_id": TARGET_SYSTEM_ID,
        "product_commit_sha": product_sha,
        "benchmark_commit_sha": bench_sha,
        "working_tree_dirty": dirty,
        "benchmark_version": BENCHMARK_VERSION,
        "oracle_version": ORACLE_VERSION,
        "metrics_version": METRICS_VERSION,
        "dataset_hashes": {
            "v2_data_id": (catalog_meta.get("v2") or {}).get("data_id"),
            "v3_public_sha256": (catalog_meta.get("v3") or {}).get("public_tasks_sha256"),
            "v3_private_dev_val_sha256": (catalog_meta.get("v3") or {}).get("private_dev_val_sha256"),
        },
        "model_id": model_id,
        "provider_mode": provider_mode,
        "runtime_audit": adapter.runtime_audit,
        "environment": {
            "os": platform.platform(),
            "python_version": sys.version.split()[0],
            "machine": platform.machine(),
        },
        "seed": seed,
        "repetitions": repetitions,
        "concurrency": concurrency,
    }
    (camp_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (camp_dir / "campaign_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    # Export Section 31 judge-ready evidence package
    summary["judge_metrics"] = export_judge_evidence_package(
        campaign_dir=camp_dir,
        campaign_id=cid,
        provider_mode=provider_mode,
        model_id=model_id,
        trial_records=trial_records,
        runtime_audit=adapter.runtime_audit,
        summary=summary,
    )

    # Artifact validation
    required_files = [
        "run_manifest.json",
        "capability_matrix.csv",
        "campaign_summary.json",
        "task_results.jsonl",
        "oracle_verdicts.jsonl",
        "evidence_validation.jsonl",
        "recovery_results.jsonl",
        "model_requests.jsonl",
        "token_usage.csv",
        "quota_ledger.jsonl",
        "latency_breakdown.csv",
        "safety_results.jsonl",
        "failure_analysis.csv",
        "split_metrics.csv",
        "suite_metrics.csv",
        "difficulty_metrics.csv",
        "dataset_metrics.csv",
        "reasoning_metrics.csv",
        "checkpoint_state.sqlite",
    ]
    missing = [f for f in required_files if not (camp_dir / f).is_file()]
    art_val = {
        "valid": len(missing) == 0,
        "campaign_id": cid,
        "checked_files": len(required_files),
        "missing_files": missing,
        "figures_generated": charts,
    }
    (camp_dir / "artifact_validation.json").write_text(json.dumps(art_val, indent=2), encoding="utf-8")
    summary["campaign_dir"] = str(camp_dir)
    summary["artifact_validation"] = art_val
    return summary
