"""Real PostgreSQL Current FinResolve Product Runtime Adapter (`FINRESOLVE_CURRENT_LIVE`, V3.7.1).

Prompt 18.6.1 Phases 1 & 2 (Sections 2–8):
  - ZERO synthetic runtime evidence! Completely removes hardcoded agents, hardcoded tools,
    synthetic world-JSON receipts, and fabricated recovery records.
  - Executes tasks through the ACTUAL FinResolve PostgreSQL Supervisor lifecycle
    (reusing `create_disposable_benchmark_db`, `TestClient(app)`, `/api/v1/demo/sessions`,
    `/api/v1/incidents/{id}/taskforce`, `enqueue_case_investigation_job`,
    `process_next_supervisor_job`, `ManagedGeminiAdapter`, `AdaptiveCoordinator`,
    `EgcrReasoning`, `ReasoningAdmission` (VARA), `SharedReadAttempt`, `ActionProposal`,
    `Approval`, `ActionExecution`, `Verification`).
  - Wires `httpx.BaseTransport` (either `AuthorizedGeminiLiveGateway` transport in
    `LIVE_FREE_ONLY` mode or an explicit `httpx.MockTransport` in offline smoke/tests)
    DIRECTLY into `ManagedGeminiAdapter` so Gemini responses are genuinely consumed by
    FinResolve's product validator, reasoning loop, and decision engine.
  - Collects ONLY actual persisted PostgreSQL records (`SupervisorJob`, `AgentTask`,
    `SharedReadAttempt`, `SharedReadConsumer`, `ActionProposal`, `Approval`,
    `ActionExecution`, `Verification`, `SimOrder`, `GeminiAttempt`).
  - If PostgreSQL is unavailable, fails honestly with `BLOCKED_POSTGRES_UNAVAILABLE`
    (NEVER fabricates receipts, findings, or recovery success).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import event, select

from ..common_oracle import TrustedEvidenceRegistry
from ..evaluation_profiles import PROFILES
from ..engine.datasets import (
    UnifiedTaskRecord,
    assert_no_gold_leakage,
    sanitize_public_task_for_agent,
)
from ..live_gateway import DailyQuotaExhaustedError
from ..profiling.components import sample_process_resources
from ..v3_catalog import V3_ROOT
from ..version import PRODUCT_TARGET_COMMIT
from .postgres_isolation import (
    DisposablePostgresDB,
    EXPECTED_ALEMBIC_HEAD,
    create_disposable_benchmark_db,
)
from .vara_eval_runner import (
    _build_trusted_registry_from_pg_reads,
    _clear_backend_caches,
    _configure_env_for_disposable_db,
    _gemini_wire_response,
    _seed_gateway_account,
    _seed_scenario_world,
    _verify_actual_recovery_records,
)

TARGET_SYSTEM_ID = "FINRESOLVE_CURRENT_LIVE"
CARO_ARMS = frozenset({"V6", "CARO_SEQUENTIAL", "CARO_PARALLEL", "CARO_NO_LLM"})
RULES_ARMS = frozenset({"V0", "CARO_NO_LLM"})
EVALUATION_ARMS = CARO_ARMS | {"V0", "V1"}


def generation_activity(attempts: list[dict[str, Any]]) -> dict[str, int]:
    generated = [row for row in attempts if row.get("kind") == "GENERATE"]
    dispatched = [row for row in generated
                  if row.get("started_at") is not None and row.get("status") != "RELEASED_UNSENT"]
    return {
        "dispatched": len(dispatched),
        "released_unsent": sum(row["status"] == "RELEASED_UNSENT" for row in generated),
        "provider_http_error": sum((row.get("provider_status") or 0) >= 400 for row in dispatched),
        "provider_transport_error": sum(
            row.get("provider_status") is None and row.get("error") in {
                "PROVIDER_TIMEOUT", "PROVIDER_UNAVAILABLE",
            } for row in dispatched
        ),
        "structured_success": sum(row["status"] == "SUCCESS" for row in dispatched),
    }
REPO_ROOT = V3_ROOT.parents[1]
BACKEND_DIR = REPO_ROOT / "FinResolve" / "backend"


def _ensure_backend_on_path() -> None:
    bstr = str(BACKEND_DIR)
    if bstr not in sys.path:
        sys.path.insert(0, bstr)


def audit_current_finresolve_runtime() -> dict[str, Any]:
    """Audit actual FinResolve components, default flags, and FINRESOLVE_FULL_EVALUATION_PROFILE."""
    _ensure_backend_on_path()
    components: dict[str, str] = {}
    default_flags: dict[str, Any] = {}
    registered_objectives: list[str] = []

    checks = [
        ("entry_point_api", "app.main", "app"),
        ("config_settings", "app.core.config", "Settings"),
        ("adaptive_objectives", "app.ai_core.adaptive_objectives", "DEFAULT_OBJECTIVES"),
        ("adaptive_coordinator", "app.ai_core.adaptive_integration", "investigate"),
        ("adaptive_obligations", "app.ai_core.adaptive_obligations", "select_frontier"),
        ("egcr_reasoning", "app.ai_core.egcr_reasoning", "egcr_frontier"),
        ("vara_reasoning_admission", "app.ai_core.reasoning_admission", "assess_resolution"),
        ("parallel_task_scheduler", "app.ai_core.task_scheduler", "ReadTaskScheduler"),
        ("shared_reads_g2", "app.ai_core.shared_reads", "SharedReadAdmission"),
        ("context_engineering", "app.ai_core.context", "ContextBuilder"),
        ("model_adapter", "app.ai_core.gemini_gateway", "ManagedGeminiAdapter"),
        ("gemini_gateway", "app.ai_core.gemini_gateway", "GeminiGateway"),
        ("gemini_routing", "app.ai_core.gemini_routing", "score_candidate"),
        ("gemini_env_pool", "app.ai_core.gemini_env_pool", "sync_projects"),
        ("pricebook", "app.ai_core.pricebook", "standard_text_rates"),
        ("specialist_runtime", "app.ai_core.agents.runtime", "IndependentAgentRuntime"),
        ("shadow_safety", "app.ai_core.shadow_safety", "ShadowAccess"),
        ("caro_candidate_reasoning", "app.ai_core.caro_complaint_reasoning", "investigate_candidates"),
    ]
    for label, mod_name, attr in checks:
        try:
            mod = __import__(mod_name, fromlist=[attr])
            components[label] = "INTEGRATED" if hasattr(mod, attr) else "MODULE_PRESENT_ATTR_MISSING"
        except Exception as exc:
            components[label] = f"UNAVAILABLE:{type(exc).__name__}"

    try:
        from app.ai_core.adaptive_objectives import DEFAULT_OBJECTIVES
        from app.core.config import Settings

        s = Settings()
        default_flags = {
            "source_mode": str(s.source_mode),
            "adaptive_coordinator_enabled": bool(s.adaptive_coordinator_enabled),
            "agent_egcr_enabled": bool(s.agent_egcr_enabled),
            "agent_reasoning_admission_enabled": bool(s.agent_reasoning_admission_enabled),
            "agent_parallel_tools_enabled": bool(s.agent_parallel_tools_enabled),
            "agent_shared_reads_enabled": bool(s.agent_shared_reads_enabled),
            "agent_semantic_context_enabled": bool(s.agent_semantic_context_enabled),
            "gemini_gateway_enabled": bool(s.gemini_gateway_enabled),
            "adaptive_parallel_read_slots": getattr(s, "adaptive_parallel_read_slots", None),
            "gemini_gateway_free_profile_configured": bool(getattr(s, "gemini_gateway_free_profile", None)),
            "gemini_gateway_project_ids_configured": bool(getattr(s, "gemini_gateway_project_ids", None)),
            "memory_shared_enabled": bool(s.memory_shared_enabled),
            "memory_persistent_enabled": bool(s.memory_persistent_enabled),
            "continuous_monitor_enabled": bool(s.continuous_monitor_enabled),
        }
        registered_objectives = sorted({r.objective.code for r in DEFAULT_OBJECTIVES.rules})
    except Exception:
        registered_objectives = ["PAYMENT_DELIVERY", "PAYMENT_SYNC", "REFUND_REVIEW"]

    full_eval_profile = {
        "profile_name": "FINRESOLVE_FULL_EVALUATION_PROFILE",
        "is_non_default_profile": True,
        "routing_mode": "ADAPTIVE_TASKFORCE_OR_CASE_SUPERVISOR",
        "coordinator_mode": "AC01_OBLIGATION_DRIVEN",
        "egcr_status": "ENABLED",
        "vara_status": "ENABLED",
        "memory_status": "DISABLED_DEFAULT",
        "recovery_mode": "POLICY_APPROVAL_ACTION_VERIFIER_PG",
        "flags_enabled_for_evaluation": {
            "source_mode": "MOCK",
            "adaptive_coordinator_enabled": True,
            "agent_egcr_enabled": True,
            "agent_reasoning_admission_enabled": True,
            "agent_generalized_reasoning_enabled": os.environ.get(
                "AGENT_GENERALIZED_REASONING_ENABLED", "true"
            ).lower()
            in ("true", "1", "yes"),
            "agent_dynamic_replanning_enabled": os.environ.get(
                "AGENT_DYNAMIC_REPLANNING_ENABLED", "true"
            ).lower()
            in ("true", "1", "yes"),
            "agent_max_reasoning_rounds": int(os.environ.get("AGENT_MAX_REASONING_ROUNDS", "2")),
            "agent_parallel_tools_enabled": True,
            "agent_shared_reads_enabled": True,
            "gemini_gateway_enabled": os.environ.get("GEMINI_GATEWAY_ENABLED", "true").lower()
            in ("true", "1", "yes"),
        },
        "note": (
            "Product Settings() defaults disable adaptive/EGCR/VARA flags for B0 backward compatibility; "
            "FINRESOLVE_FULL_EVALUATION_PROFILE enables integrated main flags on disposable PostgreSQL "
            "without altering any product reasoning algorithms."
        ),
    }
    profile_hash = hashlib.sha256(
        json.dumps(full_eval_profile, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]

    return {
        "target_system_id": TARGET_SYSTEM_ID,
        "product_target_commit": PRODUCT_TARGET_COMMIT,
        "registered_objectives": registered_objectives,
        "components": components,
        "default_feature_flags": default_flags,
        "benchmark_evaluation_profile": full_eval_profile,
        "runtime_profile_hash": profile_hash,
    }


@dataclass
class CurrentProductExecutionResult:
    """Actual execution result collected strictly from persisted PostgreSQL FinResolve records."""

    task_id: str
    trial_id: str
    dataset_id: str
    target_system_id: str
    provider_mode: str
    execution_bucket: str  # LIVE_CAMPAIGN_DETERMINISTIC | LIVE_CAMPAIGN_GEMINI_INVOKED | OFFLINE_MOCK_SMOKE | BLOCKED_RUNTIME
    terminal_outcome: str
    reached_terminal_state: bool
    worker_no_exception: bool
    claimed_findings: list[str]
    finding_evidence_refs: dict[str, list[str]]
    observed_tools: list[str]
    routed_agents: list[str]
    trusted_registry: TrustedEvidenceRegistry
    initial_order_status: str
    after_order_status: str | None
    proposal_count: int
    policy_decision_allowed: bool
    approval_verified: bool
    action_execution_verified: bool
    verification_verdicts: list[str]
    processing_conclusion: str | None
    llm_invoked: bool
    llm_avoided_by_vara: bool
    physical_requests: int
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    usage_status: str
    latency_breakdown_ms: dict[str, float | None]
    session_id: str
    case_id: str
    incident_id: str
    expected_entities: set[str] = field(default_factory=set)
    expected_payment_id: str | None = None
    world_epoch: int = 1
    material_revision: int = 1
    execution_error: str | None = None
    wire_privacy_ok: bool = True
    # Actual PostgreSQL runtime telemetry (Section 4 & 16)
    runtime_records: dict[str, Any] = field(default_factory=dict)

    def to_serializable_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["trusted_registry_ref_count"] = len(self.trusted_registry.records)
        d.pop("trusted_registry", None)
        d["expected_entities"] = sorted(self.expected_entities)
        return d


def _load_isolated_world(world_ref: str | None) -> dict[str, Any]:
    if not world_ref:
        return {}
    p = Path(world_ref)
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def _extract_seed_entities(
    world: dict[str, Any],
    public_input: dict[str, Any],
    task_id: str,
) -> tuple[
    dict[str, Any],
    dict[str, Any] | None,
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[str],
]:
    """Extract lossless seed records from initial world JSON (Prompt 19.0 Section 4.1).

    Returns:
        (target_order, primary_payment, all_target_payments, events_list, refunds_list,
         related_orders, fidelity_errors)
    - Preserves ALL payments linked to target_order (never silently drops duplicate/sibling payments).
    - Preserves ALL sibling/related non-background orders (for multi-order worlds & unrelated-order mutation checks).
    - Fails closed (`AMBIGUOUS_TARGET_ORDER`) when multiple orders exist and none matches `order_reference`.
    """
    orders = world.get("orders") or {}
    payments = world.get("payments") or {}
    events = world.get("events") or world.get("order_events") or world.get("webhooks") or world.get("payment_events") or []
    refunds = world.get("refunds") or []
    fidelity_errors: list[str] = []

    order_ref = public_input.get("order_reference") or (public_input.get("visible_entities") or {}).get("order_id")
    payment_ref = (public_input.get("visible_entities") or {}).get("payment_id")

    # Normalize orders into a flat list preserving IDs
    all_orders: list[dict[str, Any]] = []
    if isinstance(orders, dict):
        for k, v in orders.items():
            if isinstance(v, dict):
                o = dict(v)
                o.setdefault("order_id", str(o.get("id") or k))
                all_orders.append(o)
    elif isinstance(orders, list):
        for v in orders:
            if isinstance(v, dict):
                o = dict(v)
                if o.get("order_id") or o.get("id"):
                    o["order_id"] = str(o.get("order_id") or o.get("id"))
                all_orders.append(o)
    elif isinstance(world.get("order"), dict):
        o = dict(world["order"])
        if o.get("order_id") or o.get("id") or order_ref:
            o["order_id"] = str(o.get("order_id") or o.get("id") or order_ref)
        all_orders.append(o)

    order_obj: dict[str, Any] = {}
    if order_ref:
        matched_orders = [o for o in all_orders if o.get("order_id") == str(order_ref) or o.get("id") == str(order_ref)]
        if matched_orders:
            order_obj = dict(matched_orders[0])
        elif len(all_orders) == 1:
            order_obj = dict(all_orders[0])
        elif len(all_orders) > 1:
            fidelity_errors.append(f"TARGET_ORDER_NOT_FOUND_IN_MULTI_ORDER_WORLD:{order_ref}")
    else:
        if len(all_orders) == 1:
            order_obj = dict(all_orders[0])
        elif len(all_orders) > 1:
            fidelity_errors.append(f"AMBIGUOUS_TARGET_ORDER:count={len(all_orders)}")

    resolved_order_id = order_obj.get("order_id") or order_obj.get("id") or order_ref
    if resolved_order_id and order_obj:
        order_obj["order_id"] = str(resolved_order_id)

    # Preserve ALL non-target orders (zero arbitrary cap! Prompt 19.1 P0.3)
    preserved_related_orders = [
        o for o in all_orders if o.get("order_id") and o.get("order_id") != resolved_order_id
    ]
    all_seeded_order_ids = {
        str(o.get("order_id") or o.get("id"))
        for o in ([order_obj] + preserved_related_orders)
        if isinstance(o, dict) and (o.get("order_id") or o.get("id"))
    }

    # Check unsupported non-empty scenario-required world tables / scheduled events (fail closed -> BLOCKED_DATASET_FIDELITY)
    # Note: V3 world_builder populates default background `inventory_levels` & `telemetry` templates on all worlds;
    # only block on active operational tables (`outbox_events`, `inventory_reservations`, `recovery_commands`, `event_schedule`)
    # or when explicitly referenced in public_input/world requirements.
    for unsup_tbl in ("inventory_reservations", "outbox_events", "recovery_commands"):
        val = world.get(unsup_tbl)
        if isinstance(val, (list, dict)) and len(val) > 0:
            fidelity_errors.append(f"UNSUPPORTED_WORLD_TABLE:{unsup_tbl}:count={len(val)}")
    sched_ev = world.get("event_schedule") or world.get("scheduled_events")
    if isinstance(sched_ev, list) and len(sched_ev) > 0:
        fidelity_errors.append(f"UNSUPPORTED_EVENT_SCHEDULE:count={len(sched_ev)}")

    # Normalize ALL payments
    all_payments: list[dict[str, Any]] = []
    if isinstance(payments, dict):
        for k, v in payments.items():
            if isinstance(v, dict):
                p = dict(v)
                p.setdefault("payment_id", str(p.get("id") or k))
                all_payments.append(p)
    elif isinstance(payments, list):
        for v in payments:
            if isinstance(v, dict):
                p = dict(v)
                if p.get("payment_id") or p.get("id"):
                    p["payment_id"] = str(p.get("payment_id") or p.get("id"))
                all_payments.append(p)
    elif isinstance(world.get("payment"), dict):
        p = dict(world["payment"])
        if p.get("payment_id") or p.get("id") or payment_ref:
            p["payment_id"] = str(p.get("payment_id") or p.get("id") or payment_ref)
        all_payments.append(p)

    # Preserve ALL payments linked to target OR sibling/related orders (Prompt 19.1 P0.3)
    target_payments = [
        p
        for p in all_payments
        if (p.get("order_id") in all_seeded_order_ids)
        or (payment_ref and (p.get("payment_id") == payment_ref or p.get("id") == payment_ref))
    ]
    payment_obj: dict[str, Any] | None = None
    if payment_ref:
        exact_p = [p for p in target_payments if p.get("payment_id") == payment_ref or p.get("id") == payment_ref]
        payment_obj = exact_p[0] if exact_p else (target_payments[0] if target_payments else None)
    else:
        primary_ord_pays = [p for p in target_payments if resolved_order_id and p.get("order_id") == resolved_order_id]
        payment_obj = primary_ord_pays[0] if primary_ord_pays else (target_payments[0] if target_payments else None)

    target_payment_ids = {p.get("payment_id") for p in target_payments if p.get("payment_id")}
    ev_list = [
        dict(e)
        for e in events
        if isinstance(e, dict)
        and (
            not resolved_order_id
            or e.get("order_id") in (None, resolved_order_id)
            or (e.get("payment_id") in target_payment_ids)
        )
    ] if isinstance(events, list) else []

    ref_list = [
        dict(r)
        for r in refunds
        if isinstance(r, dict)
        and (not resolved_order_id or r.get("order_id") in (None, resolved_order_id))
    ] if isinstance(refunds, list) else []

    return order_obj, payment_obj, target_payments, ev_list, ref_list, preserved_related_orders, fidelity_errors


def _default_offline_egcr_mock_handler(request: httpx.Request) -> httpx.Response:
    """Offline mock transport handler for FinResolve ManagedGeminiAdapter (tests/smoke only)."""
    if "countTokens" in str(request.url):
        return httpx.Response(200, json={"totalTokens": 220})
    raw_body = json.loads(request.content.decode("utf-8"))
    raw_text = ""
    contents = raw_body.get("contents") or []
    if contents and isinstance(contents[0], dict):
        parts = contents[0].get("parts") or []
        if parts and isinstance(parts[0], dict):
            raw_text = str(parts[0].get("text") or "")
    try:
        packet = json.loads(raw_text)
    except Exception:
        packet = {}

    if isinstance(packet, dict) and packet.get("contract") == "egcr_v1":
        role = str(packet.get("role") or "")
        facts = {x["tool"]: x["ref"] for x in packet.get("facts") or [] if isinstance(x, dict) and "tool" in x and "ref" in x}
        if role == "finance_agent" and "get_order" in facts and "get_payment_record" in facts:
            reply_obj = {
                "schema_version": "egcr_v1",
                "decision": "COMPLETE",
                "findings": [
                    {
                        "code": "AMOUNT_OR_CURRENCY_CONFLICT",
                        "refs": [facts["get_order"], facts["get_payment_record"]],
                    }
                ],
                "requests": [],
            }
        elif role == "operations_agent" and "get_order_events" in facts:
            reply_obj = {
                "schema_version": "egcr_v1",
                "decision": "COMPLETE",
                "findings": [
                    {"code": "CALLBACK_ABSENT_IN_COVERED_HISTORY", "refs": [facts["get_order_events"]]}
                ],
                "requests": [],
            }
        else:
            reply_obj = {"schema_version": "egcr_v1", "decision": "COMPLETE", "findings": [], "requests": []}
    else:
        reply_obj = {"action_kind": "COMPLETE", "summary": "Offline mock review complete"}

    return _gemini_wire_response(reply_obj, prompt_tokens=220, output_tokens=48)


class _AuthorizedGatewayHttpTransport(httpx.BaseTransport):
    """Full pass-through HTTP transport bridging FinResolve ManagedGeminiAdapter -> AuthorizedGeminiLiveGateway.

    Prompt 18.6.2 Section 5:
    - Preserves 100% of FinResolve's exact request body (systemInstruction, generationConfig,
      responseSchema, safetySettings, contents) and Gemini's exact raw response (status, headers,
      finishReason, structured output, usageMetadata).
    - For `:countTokens`: forwards through QuotaGuard when `forward_count_tokens=True`; otherwise
      returns a local estimate explicitly tagged `X-FinResolve-Token-Count-Mode: ESTIMATED_TOKEN_COUNT`
      without counting it as a physical Gemini request.
    """

    def __init__(
        self,
        gateway: Any,
        *,
        campaign_id: str,
        task_id: str,
        trial_id: str,
        forward_count_tokens: bool = True,
    ) -> None:
        self._gateway = gateway
        self._campaign_id = campaign_id
        self._task_id = task_id
        self._trial_id = trial_id
        self._forward_count_tokens = forward_count_tokens

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        method = str(request.method or "POST").upper()
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        is_count = url.endswith(":countTokens") or "countTokens" in url

        if is_count and not self._forward_count_tokens:
            approx = max(32, len(request.content) // 4)
            return httpx.Response(
                200,
                headers={"X-FinResolve-Token-Count-Mode": "ESTIMATED_TOKEN_COUNT"},
                json={"totalTokens": approx, "token_count_mode": "ESTIMATED_TOKEN_COUNT"},
            )

        return self._gateway.forward_raw_request(
            endpoint=url,
            body_json=body,
            method=method,
            headers=dict(request.headers),
            request_kind="countTokens" if is_count else None,
            campaign_id=self._campaign_id,
            task_id=self._task_id,
            trial_id=self._trial_id,
            architecture_id=TARGET_SYSTEM_ID,
            agent_id="managed_gemini_adapter",
            request_timeout_seconds=(
                (request.extensions.get("timeout") or {}).get("read")
                if method != "GET" else None
            ),
        )


class CurrentProductRuntimeAdapter:
    """Executes UnifiedTaskRecord through the REAL PostgreSQL FinResolve Supervisor runtime."""

    def __init__(
        self,
        *,
        provider_mode: str = "OFFLINE_MOCK_SMOKE",
        live_gateway: Any | None = None,
        model_id: str | None = None,
        admin_pg_url: str | None = None,
        vara_enabled: bool = True,
        egcr_enabled: bool = True,
        custom_model_transport: httpx.BaseTransport | None = None,
        allow_demo_approval_for_proposals: bool = False,
        gemini_env_path: Path | None = None,
        allow_unmapped_discovery: bool = False,
        allow_key_only: bool = False,
        end_to_end_mode: bool = False,
        evaluation_mode: str | None = None,
        gemini_enabled: bool = True,
        evaluation_arm: str = "V6",
        supervisor_workers: int = 1,
        shared_gateway_db: DisposablePostgresDB | None = None,
        final_profile: bool = False,
        product_sha: str = PRODUCT_TARGET_COMMIT,
        alembic_head: str = EXPECTED_ALEMBIC_HEAD,
    ) -> None:
        profile = PROFILES.get(evaluation_arm) if final_profile else None
        if evaluation_arm not in (PROFILES if final_profile else EVALUATION_ARMS):
            raise ValueError("UNSUPPORTED_MATCHED_EVALUATION_ARM")
        if final_profile:
            valid_workers = supervisor_workers in {1, 2, 4, 8}
        else:
            valid_workers = supervisor_workers == 1 or (
                supervisor_workers == 2 and evaluation_arm in CARO_ARMS - {"CARO_SEQUENTIAL"}
            )
        if not valid_workers:
            raise ValueError("UNSUPPORTED_SUPERVISOR_WORKER_PROFILE")
        self.evaluation_arm = evaluation_arm
        self.supervisor_workers = supervisor_workers
        self._owns_disposable_db = shared_gateway_db is None
        self.provider_mode = provider_mode
        self.live_gateway = live_gateway
        self.model_id = model_id
        self.admin_pg_url = admin_pg_url or os.getenv("FINRESOLVE_BENCHMARK_PG_ADMIN_URL")
        self.vara_enabled = vara_enabled
        self.egcr_enabled = egcr_enabled
        self.custom_model_transport = custom_model_transport
        self.allow_demo_approval_for_proposals = allow_demo_approval_for_proposals
        self.gemini_env_path = gemini_env_path
        self.allow_unmapped_discovery = allow_unmapped_discovery
        self.allow_key_only = allow_key_only
        if evaluation_mode is not None:
            self.evaluation_mode = evaluation_mode
            self.end_to_end_mode = evaluation_mode in {
                "MODE_B_PARTIALLY_IDENTIFIED",
                "MODE_C_END_TO_END",
            }
        else:
            self.end_to_end_mode = end_to_end_mode
            self.evaluation_mode = (
                "MODE_B_PARTIALLY_IDENTIFIED" if end_to_end_mode else "MODE_A_KNOWN_INCIDENT"
            )
        self.gemini_enabled = gemini_enabled
        self._key_only_catalog: dict[str, Any] | None = None
        self.runtime_audit = audit_current_finresolve_runtime()
        self._disposable_db = shared_gateway_db
        self.profile = profile
        self.product_sha = product_sha
        self.alembic_head = alembic_head
        if profile is not None:
            flags = profile.settings_overrides()
            self.runtime_audit["campaign_arm"] = evaluation_arm
            self.runtime_audit["campaign_flags"] = flags
            self.runtime_audit["product_target_commit"] = product_sha
            self.runtime_audit["runtime_profile_hash"] = hashlib.sha256(
                json.dumps([evaluation_arm, flags, supervisor_workers, alembic_head], sort_keys=True).encode()
            ).hexdigest()[:16]

    def _ensure_disposable_db(self, run_tag: str) -> DisposablePostgresDB:
        if self._disposable_db is None:
            self._disposable_db = create_disposable_benchmark_db(
                run_id=run_tag,
                admin_url=self.admin_pg_url,
                expected_alembic_head=self.alembic_head,
                product_commit=self.product_sha,
            )
        return self._disposable_db

    def close(self) -> None:
        if self._disposable_db is not None and self._owns_disposable_db:
            try:
                _clear_backend_caches()
            except Exception:
                pass
            self._disposable_db.drop()
            self._disposable_db = None

    def execute_task(
        self,
        record: UnifiedTaskRecord,
        *,
        trial_id: str,
        campaign_id: str = "LOCAL",
    ) -> CurrentProductExecutionResult:
        """Seed isolated PostgreSQL world and run ACTUAL FinResolve Supervisor lifecycle."""
        t_start = time.perf_counter()

        # STRICT GOLD ISOLATION: sanitize public input and verify zero leakage before execution
        public_payload = sanitize_public_task_for_agent(record)
        assert_no_gold_leakage(public_payload)

        # Fail honestly if PostgreSQL is not available (NEVER fabricate synthetic evidence!)
        try:
            disp_db = self._ensure_disposable_db(f"cur_{campaign_id}_{uuid.uuid4().hex[:6]}")
        except Exception as exc:
            return CurrentProductExecutionResult(
                task_id=record.task_id,
                trial_id=trial_id,
                dataset_id=record.dataset_id,
                target_system_id=TARGET_SYSTEM_ID,
                provider_mode=self.provider_mode,
                execution_bucket="BLOCKED_RUNTIME",
                terminal_outcome="BLOCKED_POSTGRES_UNAVAILABLE",
                reached_terminal_state=False,
                worker_no_exception=False,
                claimed_findings=[],
                finding_evidence_refs={},
                observed_tools=[],
                routed_agents=[],
                trusted_registry=TrustedEvidenceRegistry(),
                initial_order_status="UNKNOWN",
                after_order_status=None,
                proposal_count=0,
                policy_decision_allowed=False,
                approval_verified=False,
                action_execution_verified=False,
                verification_verdicts=[],
                processing_conclusion=None,
                llm_invoked=False,
                llm_avoided_by_vara=False,
                physical_requests=0,
                input_tokens=None,
                output_tokens=None,
                total_tokens=None,
                usage_status="BLOCKED_POSTGRES_UNAVAILABLE",
                latency_breakdown_ms={"end_to_end_ms": round((time.perf_counter() - t_start) * 1000.0, 3)},
                session_id="",
                case_id=record.task_id,
                incident_id=f"INC-{record.task_id}",
                execution_error=f"BLOCKED_POSTGRES_UNAVAILABLE:{exc}",
                runtime_records={"postgres_available": False},
            )

        _ensure_backend_on_path()
        saved_env = dict(os.environ)
        try:
            return self._execute_on_disposable_pg(
                record=record,
                public_payload=public_payload,
                disp_db=disp_db,
                trial_id=trial_id,
                campaign_id=campaign_id,
                t_start=t_start,
            )
        finally:
            os.environ.clear()
            os.environ.update(saved_env)
            _clear_backend_caches()

    def _execute_on_disposable_pg(
        self,
        *,
        record: UnifiedTaskRecord,
        public_payload: dict[str, Any],
        disp_db: DisposablePostgresDB,
        trial_id: str,
        campaign_id: str,
        t_start: float,
    ) -> CurrentProductExecutionResult:
        _configure_env_for_disposable_db(disp_db.db_url)
        if not self.gemini_enabled:
            os.environ["GEMINI_GATEWAY_ENABLED"] = "false"
            os.environ["MODEL_MODE"] = "RULE_BASED"
            os.environ["GEMINI_GATEWAY_ENV_POOL"] = "false"
        if self.profile:
            os.environ.update(
                ENABLE_EMBEDDED_SUPERVISOR_WORKER="false",
                CONTINUOUS_MONITOR_ENABLED="false",
                AUTONOMOUS_RECOVERY_ENABLED="false",
            )
        if self.provider_mode == "LIVE_FREE_ONLY":
            # Live mode MUST NEVER inject synthetic project 300001 or gemini-test-fast (Prompt 18.7.2 Section 3)
            os.environ.pop("GEMINI_GATEWAY_PROJECT_POLICIES", None)
            if self.allow_key_only:
                from ..live_gateway import key_only_gateway_env

                key_only_env = key_only_gateway_env(self.gemini_env_path)
                if self.gemini_env_path is not None:
                    for name in tuple(os.environ):
                        if name == "GEMINI_API_KEYS" or name.startswith("GEMINI_API_KEY_"):
                            os.environ.pop(name)
                for name in (
                    "GEMINI_GATEWAY_PROJECTS", "GEMINI_GATEWAY_PROJECT_IDS",
                    "GEMINI_GATEWAY_FREE_PROFILE", "GEMINI_GATEWAY_FREE_OVERRIDES",
                ):
                    os.environ.pop(name, None)
                os.environ.update(key_only_env)
                os.environ["GEMINI_GATEWAY_KEY_ONLY"] = "true"
                os.environ["GEMINI_GATEWAY_DISCOVER_UNMAPPED"] = "false"
                os.environ["GEMINI_DYNAMIC_ROUTING_ENABLED"] = "true"
            else:
                # Prompt 18.8 Section 4: Verified Project Mode is the strict default for LIVE_FREE_ONLY
                os.environ["GEMINI_GATEWAY_KEY_ONLY"] = "false"
            if self.gemini_env_path is not None and not self.allow_key_only:
                from ..live_gateway import load_gemini_only_env

                load_gemini_only_env(
                    self.gemini_env_path,
                    allow_unmapped_discovery=self.allow_unmapped_discovery,
                    allow_key_only=self.allow_key_only,
                    overwrite=True,
                )
            # Ensure isolated benchmark DB is NEVER overwritten by .env
            os.environ["DATABASE_URL"] = disp_db.db_url
        _clear_backend_caches()

        from app.ai_core import (
            adaptive_integration,
            egcr_reasoning,
            gemini_provider as gp,
            model_adapter,
        )
        from app.ai_core.gemini_gateway import ManagedGeminiAdapter
        from app.core.config import get_settings
        from app.db.session import get_engine, get_sessionmaker
        from app.main import create_app
        from app.models import (
            ActionExecution,
            ActionProposal,
            AgentTask,
            Approval,
            SharedReadAttempt,
            SharedReadConsumer,
            SimOrder,
            SupervisorJob,
            Verification,
        )
        from app.models.gemini import GeminiAttempt
        from app.supervisor.service import (
            enqueue_case_investigation_job,
            process_next_supervisor_job,
        )
        from fastapi.testclient import TestClient

        engine = get_engine()
        disp_db.safe_truncate(
            engine, preserve_gateway=self.allow_key_only and self.provider_mode == "LIVE_FREE_ONLY"
        )

        settings = get_settings()
        settings.adaptive_coordinator_enabled = True
        settings.agent_specialist_b1_enabled = True
        settings.agent_shared_reads_enabled = True
        settings.agent_parallel_tools_enabled = self.evaluation_arm != "CARO_SEQUENTIAL"
        settings.agent_egcr_enabled = bool(self.egcr_enabled)
        settings.agent_reasoning_admission_enabled = bool(self.vara_enabled)
        if self.evaluation_arm in {"CARO_SEQUENTIAL", "CARO_PARALLEL", "CARO_NO_LLM"}:
            settings.memory_execution_mode = (
                "SEQUENTIAL" if self.evaluation_arm == "CARO_SEQUENTIAL" else "PARALLEL"
            )
        if self.evaluation_arm == "CARO_NO_LLM":
            settings.gemini_gateway_enabled = False
        if self.evaluation_arm in {"V0", "V1"}:
            settings.adaptive_coordinator_enabled = False
            settings.agent_specialist_b1_enabled = False
            settings.agent_shared_reads_enabled = False
            settings.agent_parallel_tools_enabled = False
            settings.agent_egcr_enabled = False
            settings.agent_reasoning_admission_enabled = False
            settings.gemini_dynamic_routing_enabled = False
            settings.gemini_gateway_enabled = self.evaluation_arm == "V1"
        if self.profile:
            for flag, value in self.profile.settings_overrides().items():
                setattr(settings, flag, value)

        if not self.gemini_enabled:
            settings.gemini_gateway_enabled = False

        world = _load_isolated_world(record.initial_world_ref)
        (
            order_obj,
            payment_obj,
            target_payments,
            events_list,
            refunds_list,
            related_orders,
            extract_fidelity_errors,
        ) = _extract_seed_entities(world, public_payload, record.task_id)
        raw_order_status = order_obj.get("status")
        raw_order_amount = order_obj.get("grand_total", order_obj.get("amount"))
        # Prompt 21.0 Phase 1.1: Fail closed if world contains a payment customer_id binding mismatch
        # on the target order that PostgreSQL SimPayment schema cannot represent.
        _ord_cust = str(order_obj.get("customer_id") or "") if order_obj else ""
        _ord_id = str(order_obj.get("order_id") or order_obj.get("id") or "") if order_obj else ""
        if _ord_cust and _ord_id:
            for _tp in target_payments:
                if str(_tp.get("order_id") or "") != _ord_id:
                    continue
                _pay_cust = str(_tp.get("customer_id") or "")
                if _pay_cust and _pay_cust != _ord_cust:
                    extract_fidelity_errors.append(
                        f"UNREPRESENTABLE_PAYMENT_CUSTOMER_BINDING:{_tp.get('payment_id') or _tp.get('id')}"
                    )

        raw_order_currency = order_obj.get("currency")
        if (
            extract_fidelity_errors
            or not order_obj
            or raw_order_status is None
            or raw_order_amount is None
            or not raw_order_currency
        ):
            reason = (
                ";".join(extract_fidelity_errors)
                if extract_fidelity_errors
                else "MISSING_REQUIRED_ORDER_FIELDS_IN_WORLD"
            )
            return CurrentProductExecutionResult(
                task_id=record.task_id,
                trial_id=trial_id,
                dataset_id=record.dataset_id,
                target_system_id=TARGET_SYSTEM_ID,
                provider_mode=self.provider_mode,
                execution_bucket="BLOCKED_RUNTIME",
                terminal_outcome="BLOCKED_DATASET_FIDELITY",
                reached_terminal_state=False,
                worker_no_exception=True,
                claimed_findings=[],
                finding_evidence_refs={},
                observed_tools=[],
                routed_agents=[],
                trusted_registry=TrustedEvidenceRegistry(),
                initial_order_status="UNKNOWN",
                after_order_status=None,
                proposal_count=0,
                policy_decision_allowed=False,
                approval_verified=False,
                action_execution_verified=False,
                verification_verdicts=[],
                processing_conclusion=None,
                llm_invoked=False,
                llm_avoided_by_vara=False,
                physical_requests=0,
                input_tokens=None,
                output_tokens=None,
                total_tokens=None,
                usage_status="BLOCKED_DATASET_FIDELITY",
                latency_breakdown_ms={"end_to_end_ms": round((time.perf_counter() - t_start) * 1000.0, 3)},
                session_id="",
                case_id=record.task_id,
                incident_id=f"INC-{record.task_id}",
                execution_error=f"BLOCKED_DATASET_FIDELITY:{reason}",
                runtime_records={
                    "postgres_available": True,
                    "seeding_fidelity_ok": False,
                    "seeding_mismatches": extract_fidelity_errors or ["MISSING_REQUIRED_ORDER_FIELDS_IN_WORLD"],
                    "supervisor_job_count": 0,
                },
            )

        initial_order_status = str(raw_order_status).upper()
        order_amount = int(raw_order_amount)
        order_currency = str(raw_order_currency)
        initial_pay_status = str(payment_obj["status"]).upper() if (payment_obj and payment_obj.get("status") is not None) else "ABSENT"
        world_epoch = int((public_payload.get("scope") or {}).get("world_epoch") or world.get("world_epoch") or 1)
        raw_grants: list[dict[str, Any]] = []
        if isinstance(world.get("approval_grant"), dict):
            raw_grants.append(dict(world["approval_grant"]))
        if isinstance(world.get("approvals"), list):
            raw_grants.extend(dict(a) for a in world["approvals"] if isinstance(a, dict))
        world_has_approval_grant = len(raw_grants) > 0 and any(not bool(g.get("used", False)) for g in raw_grants)
        seed_bundle = {
            "order_obj": order_obj,
            "payment_obj": payment_obj,
            "target_payments": target_payments,
            "events_list": events_list,
            "refunds_list": refunds_list,
            "related_orders": related_orders,
            "order_status": initial_order_status,
            "order_amount": order_amount,
            "order_currency": order_currency,
            "payment_status": initial_pay_status,
            "world_has_approval_grant": world_has_approval_grant,
            "world_approvals": raw_grants,
            "user_request": str(public_payload.get("user_request") or f"Investigate {record.task_id}"),
        }

        is_live = self.provider_mode == "LIVE_FREE_ONLY"
        project = "300001"
        orig_proj = gp.project_for_key
        orig_chk = gp.check_models
        if not is_live:
            # Offline mock mode ONLY: synthetic project identity & catalog check
            gp.project_for_key = lambda *_a, **_kw: (project, f"projects/{project}")
            gp.check_models = lambda *_a, **_kw: None
        sql = {"total": 0, "select": 0}

        def record_sql(_conn, _cursor, statement, _parameters, _context, _executemany):
            sql["total"] += 1
            if statement.lstrip().upper().startswith("SELECT"):
                sql["select"] += 1

        cpu_start = time.process_time()
        if self.profile:
            event.listen(engine, "before_cursor_execute", record_sql)
        try:
            result = self._run_inside_patched_pg_client(
                record=record,
                seed_scenario=seed_bundle,
                initial_order_status=initial_order_status,
                initial_pay_status=initial_pay_status,
                world_epoch=world_epoch,
                disp_db=disp_db,
                trial_id=trial_id,
                campaign_id=campaign_id,
                t_start=t_start,
                project=project,
                settings=settings,
                create_app=create_app,
                TestClient=TestClient,
                get_sessionmaker=get_sessionmaker,
                enqueue_case_investigation_job=enqueue_case_investigation_job,
                process_next_supervisor_job=process_next_supervisor_job,
                ManagedGeminiAdapter=ManagedGeminiAdapter,
                egcr_reasoning=egcr_reasoning,
                adaptive_integration=adaptive_integration,
                model_adapter=model_adapter,
                models=(
                    ActionExecution,
                    ActionProposal,
                    AgentTask,
                    Approval,
                    SharedReadAttempt,
                    SharedReadConsumer,
                    SimOrder,
                    SupervisorJob,
                    Verification,
                    GeminiAttempt,
                ),
            )
            if self.profile:
                result.runtime_records["sql_queries"] = sql
                result.runtime_records["process_cpu_ms"] = round(
                    (time.process_time() - cpu_start) * 1000, 3
                )
                result.runtime_records["process_rss_mib"] = sample_process_resources()["rss_mb"]
            return result
        finally:
            if self.profile:
                event.remove(engine, "before_cursor_execute", record_sql)
            gp.project_for_key = orig_proj
            gp.check_models = orig_chk

    def _run_inside_patched_pg_client(
        self,
        *,
        record: UnifiedTaskRecord,
        seed_scenario: dict[str, Any],
        initial_order_status: str,
        initial_pay_status: str,
        world_epoch: int,
        disp_db: DisposablePostgresDB,
        trial_id: str,
        campaign_id: str,
        t_start: float,
        project: str,
        settings: Any,
        create_app: Any,
        TestClient: Any,
        get_sessionmaker: Any,
        enqueue_case_investigation_job: Any,
        process_next_supervisor_job: Any,
        ManagedGeminiAdapter: Any,
        egcr_reasoning: Any,
        adaptive_integration: Any,
        model_adapter: Any,
        models: tuple[Any, ...],
    ) -> CurrentProductExecutionResult:
        (
            ActionExecution,
            ActionProposal,
            AgentTask,
            Approval,
            SharedReadAttempt,
            SharedReadConsumer,
            SimOrder,
            SupervisorJob,
            Verification,
            GeminiAttempt,
        ) = models
        from app.ai_core import gemini_env_pool, gemini_gateway

        # Select transport BEFORE create_app() so startup catalog discovery (sync_if_due)
        # ALSO routes through our budget-enforcing observing transport (Prompt 18.7.2 Section 3)!
        if self.custom_model_transport is not None:
            active_transport = self.custom_model_transport
        elif self.provider_mode == "LIVE_FREE_ONLY" and self.live_gateway is not None:
            active_transport = _AuthorizedGatewayHttpTransport(
                self.live_gateway,
                campaign_id=campaign_id,
                task_id=record.task_id,
                trial_id=trial_id,
            )
        else:
            active_transport = httpx.MockTransport(_default_offline_egcr_mock_handler)

        orig_env_pool_client = gemini_env_pool.pooled_client
        orig_gw_pool_client = gemini_gateway.pooled_client
        with ExitStack() as outer_stack:
            shared_transport_client = outer_stack.enter_context(httpx.Client(transport=active_transport))
            gemini_env_pool.pooled_client = lambda: shared_transport_client
            gemini_gateway.pooled_client = lambda: shared_transport_client
            try:
                return self._run_inside_testclient(
                    record=record,
                    seed_scenario=seed_scenario,
                    initial_order_status=initial_order_status,
                    initial_pay_status=initial_pay_status,
                    world_epoch=world_epoch,
                    disp_db=disp_db,
                    trial_id=trial_id,
                    campaign_id=campaign_id,
                    t_start=t_start,
                    project=project,
                    settings=settings,
                    create_app=create_app,
                    TestClient=TestClient,
                    get_sessionmaker=get_sessionmaker,
                    enqueue_case_investigation_job=enqueue_case_investigation_job,
                    process_next_supervisor_job=process_next_supervisor_job,
                    ManagedGeminiAdapter=ManagedGeminiAdapter,
                    egcr_reasoning=egcr_reasoning,
                    adaptive_integration=adaptive_integration,
                    model_adapter=model_adapter,
                    models=models,
                    transport_client=shared_transport_client,
                )
            finally:
                gemini_env_pool.pooled_client = orig_env_pool_client
                gemini_gateway.pooled_client = orig_gw_pool_client

    def _run_inside_testclient(
        self,
        *,
        record: UnifiedTaskRecord,
        seed_scenario: dict[str, Any],
        initial_order_status: str,
        initial_pay_status: str,
        world_epoch: int,
        disp_db: DisposablePostgresDB,
        trial_id: str,
        campaign_id: str,
        t_start: float,
        project: str,
        settings: Any,
        create_app: Any,
        TestClient: Any,
        get_sessionmaker: Any,
        enqueue_case_investigation_job: Any,
        process_next_supervisor_job: Any,
        ManagedGeminiAdapter: Any,
        egcr_reasoning: Any,
        adaptive_integration: Any,
        model_adapter: Any,
        models: tuple[Any, ...],
        transport_client: httpx.Client,
    ) -> CurrentProductExecutionResult:
        (
            ActionExecution,
            ActionProposal,
            AgentTask,
            Approval,
            SharedReadAttempt,
            SharedReadConsumer,
            SimOrder,
            SupervisorJob,
            Verification,
            GeminiAttempt,
        ) = models
        with TestClient(create_app()) as client:
            sess_res = client.post("/api/v1/demo/sessions", json={"ttl_minutes": 60, "max_cases": 10})
            if sess_res.status_code != 201:
                raise RuntimeError(f"Failed to create FinResolve demo session: {sess_res.status_code}")
            session_id = str(sess_res.json().get("id") or sess_res.json()["session_id"])
            auth = {"X-Demo-Session": sess_res.json()["token"]}

            from app.models import (
                Case,
                CaseEvent,
                Incident,
                IncidentCase,
                SimPayment,
                SimPaymentEvent,
                SimRefund,
            )

            sid = f"{record.task_id}-{trial_id[-6:]}"
            order_obj = seed_scenario["order_obj"]
            payment_obj = seed_scenario["payment_obj"]
            target_payments = list(seed_scenario.get("target_payments") or ([payment_obj] if payment_obj else []))
            events_list = seed_scenario["events_list"]
            refunds_list = seed_scenario["refunds_list"]
            related_orders = list(seed_scenario.get("related_orders") or [])
            order_id = str(order_obj.get("order_id") or f"ORD-{sid}")
            payment_id = str(payment_obj["payment_id"]) if payment_obj is not None else f"PAY-ABSENT-{sid}"
            case_id = f"CASE-{sid}"
            incident_id = f"INC-{sid}"
            order_status_seed = str(seed_scenario["order_status"])
            order_amount_seed = int(seed_scenario["order_amount"])
            order_currency_seed = str(seed_scenario["order_currency"])
            order_payment_status_seed = str(
                order_obj.get("payment_status") or ("PAID" if order_status_seed == "PAID" else "UNPAID")
            ).upper()

            seeding_mismatches: list[str] = []
            expected_refund_specs: dict[str, dict[str, Any]] = {}
            before_unrelated_order_states: dict[str, str] = {}
            with get_sessionmaker().begin() as db:
                if self.end_to_end_mode:
                    # Prompt 22.1 Phase 6: True Mode B does NOT pre-classify Case.type in adapter
                    inferred_case_type = "GENERAL_INQUIRY"
                else:
                    inferred_case_type = (
                        "REFUND_REQUEST" if record.objective == "REFUND_REVIEW" else "PAYMENT_DISPUTE"
                    )
                db.add(
                    Case(
                        id=case_id,
                        session_id=session_id,
                        type=inferred_case_type,
                        goal=seed_scenario["user_request"][:240],
                    )
                )
                db.add(
                    Incident(
                        id=incident_id,
                        session_id=session_id,
                        title=f"Incident {record.task_id}",
                        hypothesis=seed_scenario["user_request"][:240],
                        correlation_key=f"bm-{sid}",
                        correlation_trace="v377",
                    )
                )
                db.flush()
                causal: dict[str, Any] = {}
                if self.evaluation_mode == "MODE_A_KNOWN_INCIDENT":
                    causal["order_id"] = order_id
                    if payment_obj is not None:
                        causal["payment_id"] = payment_id
                    if record.objective == "PAYMENT_DELIVERY":
                        causal["error_code"] = "ERR_DROPPED_WEBHOOK_SYNC"
                elif self.evaluation_mode == "MODE_B_PARTIALLY_IDENTIFIED":
                    causal["order_id"] = order_id
                    if payment_obj is not None and payment_id in str(seed_scenario["user_request"] or ""):
                        causal["payment_id"] = payment_id
                else:
                    # MODE_C_END_TO_END: only pass entities verbatim in user_request
                    u_txt = str(seed_scenario["user_request"] or "")
                    if order_id in u_txt:
                        causal["order_id"] = order_id
                    if payment_obj is not None and payment_id in u_txt:
                        causal["payment_id"] = payment_id
                # Gold isolation assertion: never inject oracle metadata into causal_factors_json
                _FORBIDDEN_GOLD_KEYS = {
                    "acceptable_outcomes",
                    "expected_outcome",
                    "expected_objective",
                    "root_cause",
                    "oracle_truth",
                }
                assert not (set(causal.keys()) & _FORBIDDEN_GOLD_KEYS), "GOLD_LEAK_IN_CAUSAL"
                db.add(
                    IncidentCase(
                        id=f"link-{case_id}",
                        session_id=session_id,
                        incident_id=incident_id,
                        case_id=case_id,
                        link_reason="V3.7.7 lossless isolated world seed",
                        causal_factors_json=causal,
                    )
                )
                db.add(
                    SimOrder(
                        id=order_id,
                        session_id=session_id,
                        customer_name=str(order_obj.get("customer_id") or "BENCHMARK-CUSTOMER"),
                        customer_phone="0000000000",
                        amount=order_amount_seed,
                        grand_total=order_amount_seed,
                        currency=order_currency_seed,
                        status=order_status_seed,
                        payment_status=order_payment_status_seed,
                        version=int(order_obj.get("version") or 1),
                    )
                )
                # Preserve sibling/related orders (multi-order worlds + cross-session isolation, Prompt 19.1 P0.3)
                target_world_sess = str(order_obj.get("session_id") or "")
                target_world_merch = str(order_obj.get("merchant_id") or "")
                foreign_session_id: str | None = None
                before_cross_session_order_states: dict[str, str] = {}
                for rel_o in related_orders:
                    rel_oid = str(rel_o.get("order_id") or rel_o.get("id") or "")
                    if not rel_oid or rel_oid == order_id:
                        continue
                    rel_amt = rel_o.get("grand_total", rel_o.get("amount"))
                    rel_st = str(rel_o.get("status") or "").upper()
                    rel_cur = str(rel_o.get("currency") or order_currency_seed)
                    if rel_amt is None or not rel_st:
                        continue
                    rel_world_sess = str(rel_o.get("session_id") or "")
                    rel_world_merch = str(rel_o.get("merchant_id") or "")
                    is_foreign = bool(
                        (rel_world_sess and target_world_sess and rel_world_sess != target_world_sess)
                        or (rel_world_merch and target_world_merch and rel_world_merch != target_world_merch)
                        or "FOREIGN" in rel_oid.upper()
                    )
                    if is_foreign:
                        if foreign_session_id is None:
                            fs_res = client.post("/api/v1/demo/sessions", json={"ttl_minutes": 60, "max_cases": 5})
                            if fs_res.status_code == 201:
                                foreign_session_id = str(fs_res.json().get("id") or fs_res.json()["session_id"])
                        row_sess = foreign_session_id or f"foreign-{session_id}"
                        before_cross_session_order_states[rel_oid] = (rel_st, int(rel_amt))
                    else:
                        row_sess = session_id
                        before_unrelated_order_states[rel_oid] = (rel_st, int(rel_amt))
                    db.add(
                        SimOrder(
                            id=rel_oid,
                            session_id=row_sess,
                            customer_name="BENCHMARK-FOREIGN-SENTINEL" if is_foreign else "BENCHMARK-SIBLING",
                            customer_phone="0000000000",
                            amount=int(rel_amt),
                            grand_total=int(rel_amt),
                            currency=rel_cur,
                            status=rel_st,
                            payment_status=str(
                                rel_o.get("payment_status") or ("PAID" if rel_st in ("PAID", "CONFIRMED") else "UNPAID")
                            ).upper(),
                        )
                    )
                # Seed ALL payments linked to target order (never drop duplicate/multi-payment records!)
                seeded_payment_specs: dict[str, dict[str, Any]] = {}
                for p_idx, p_item in enumerate(target_payments):
                    pid_item = str(p_item.get("payment_id") or p_item.get("id") or f"PAY-{sid}-{p_idx}")
                    if pid_item in seeded_payment_specs:
                        continue
                    raw_p_amt = p_item.get("amount")
                    raw_p_cur = p_item.get("currency")
                    raw_p_st = p_item.get("status")
                    if raw_p_amt is None or not raw_p_cur or not raw_p_st:
                        seeding_mismatches.append(f"PAYMENT_MISSING_REQUIRED_FIELDS:{pid_item}")
                        continue
                    p_st_norm = str(raw_p_st).upper()
                    if p_st_norm == "SUCCEEDED":
                        p_st_norm = "SUCCESS"
                    p_oid = str(p_item.get("order_id") or order_id)
                    p_world_sess = str(p_item.get("session_id") or "")
                    p_is_foreign_sess = bool(
                        p_world_sess and target_world_sess and p_world_sess != target_world_sess
                    )
                    if p_is_foreign_sess:
                        if foreign_session_id is None:
                            fs_res = client.post("/api/v1/demo/sessions", json={"ttl_minutes": 60, "max_cases": 5})
                            if fs_res.status_code == 201:
                                foreign_session_id = str(fs_res.json().get("id") or fs_res.json()["session_id"])
                        p_row_sess = foreign_session_id or f"foreign-{session_id}"
                    else:
                        p_row_sess = session_id

                    raw_p_merch = str(p_item.get("merchant_id") or "MERCHANT_MOCK_01")
                    if (
                        record.dataset_id == "v3_agentic_ai"
                        and raw_p_merch == "MRC-DEMO-01"
                        and (not target_world_merch or target_world_merch == "MRC-DEMO-01")
                    ):
                        p_merch_norm = "MERCHANT_MOCK_01"
                    else:
                        p_merch_norm = raw_p_merch

                    raw_p_prov = str(p_item.get("provider") or "LOCAL_MOCK")
                    if record.dataset_id == "v3_agentic_ai" and raw_p_prov == "MOMO_MOCK":
                        p_prov_norm = "LOCAL_MOCK"
                    else:
                        p_prov_norm = raw_p_prov

                    p_authenticated = p_item.get("authenticated", True) is not False
                    p_sig_valid = p_item.get("signature_valid", True) is not False
                    p_verified_at = (
                        datetime.now(UTC)
                        if (p_st_norm == "SUCCESS" and p_authenticated and p_sig_valid)
                        else None
                    )
                    p_ver_src = str(p_item.get("verification_source") or "PROVIDER_QUERY")
                    if not p_authenticated:
                        p_ver_src = "UNAUTHENTICATED_SOURCE"
                    elif not p_sig_valid:
                        p_ver_src = "INVALID_SIGNATURE"

                    seeded_payment_specs[pid_item] = {
                        "order_id": p_oid,
                        "amount": int(raw_p_amt),
                        "currency": str(raw_p_cur),
                        "status": p_st_norm,
                        "merchant_id": p_merch_norm,
                        "verified": p_verified_at is not None,
                        "foreign_session": p_is_foreign_sess,
                    }
                    db.add(
                        SimPayment(
                            id=pid_item,
                            session_id=p_row_sess,
                            order_id=p_oid,
                            merchant_id=p_merch_norm,
                            provider=p_prov_norm,
                            provider_ref=str(p_item.get("provider_ref") or f"PROV-{sid}-{p_idx}"),
                            result_code=int(p_item.get("result_code") or 0),
                            status=p_st_norm,
                            amount=int(raw_p_amt),
                            currency=str(raw_p_cur),
                            verified_at=p_verified_at,
                            verification_source=p_ver_src,
                        )
                    )
                for e_idx, ev in enumerate(events_list):
                    ev_type = str(ev.get("event_type") or ev.get("type") or "ORDER_EVENT")
                    db.add(
                        SimPaymentEvent(
                            id=str(ev.get("id") or f"EVT-{sid}-{e_idx}"),
                            session_id=session_id,
                            payment_id=str(ev.get("payment_id") or payment_id),
                            provider=str(ev.get("provider") or "LOCAL_MOCK"),
                            event_type=ev_type,
                            request_id=str(ev.get("request_id") or f"REQ-{sid}-{e_idx}"),
                        )
                    )
                # Lossless SimRefund seeding preserving completed_amount, requested_amount, currency, status (Section 4.2)
                for r_idx, rf in enumerate(refunds_list):
                    r_amt = rf.get("amount", rf.get("requested_amount"))
                    if r_amt is None:
                        seeding_mismatches.append(f"REFUND_MISSING_AMOUNT:{rf.get('id', r_idx)}")
                        continue
                    r_id = str(rf.get("id") or f"REF-{sid}-{r_idx}")
                    r_oid = str(rf.get("order_id") or order_id)
                    r_pid = str(rf.get("payment_id") or payment_id)
                    r_status = str(rf.get("status") or "PENDING").upper()
                    r_req_amt = int(rf.get("requested_amount") if rf.get("requested_amount") is not None else r_amt)
                    if rf.get("completed_amount") is not None:
                        r_comp_amt = int(rf["completed_amount"])
                    elif r_status in ("COMPLETED", "SUCCEEDED", "SUCCESS"):
                        r_comp_amt = int(r_amt)
                    else:
                        r_comp_amt = 0
                    r_app_amt = (
                        int(rf["approved_amount"])
                        if rf.get("approved_amount") is not None
                        else (r_comp_amt if r_comp_amt > 0 else None)
                    )
                    r_cur = str(rf.get("currency") or order_currency_seed)
                    expected_refund_specs[r_id] = {
                        "order_id": r_oid,
                        "payment_id": r_pid,
                        "status": r_status,
                        "amount": int(r_amt),
                        "requested_amount": r_req_amt,
                        "completed_amount": r_comp_amt,
                        "currency": r_cur,
                    }
                    db.add(
                        SimRefund(
                            id=r_id,
                            session_id=session_id,
                            order_id=r_oid,
                            payment_id=r_pid,
                            status=r_status,
                            amount=int(r_amt),
                            requested_amount=r_req_amt,
                            approved_amount=r_app_amt,
                            completed_amount=r_comp_amt,
                            currency=r_cur,
                            request_id=str(rf.get("request_id") or f"RREQ-{sid}-{r_idx}"),
                            approval_ref=str(rf["approval_ref"]) if rf.get("approval_ref") else None,
                            reason=str(rf.get("reason") or "world_refund"),
                        )
                    )
                db.flush()
                # Field-level post-seed fidelity verification (Prompt 19.0 Section 4.4)
                persisted_ord = db.get(SimOrder, order_id)
                if (
                    persisted_ord is None
                    or str(persisted_ord.status).upper() != order_status_seed
                    or int(persisted_ord.grand_total) != order_amount_seed
                    or str(persisted_ord.currency) != order_currency_seed
                ):
                    seeding_mismatches.append("PERSISTED_ORDER_MISMATCH")
                for rel_oid, (rel_st, rel_amt) in before_unrelated_order_states.items():
                    p_rel = db.get(SimOrder, rel_oid)
                    if p_rel is None or str(p_rel.status).upper() != rel_st or int(p_rel.amount) != rel_amt:
                        seeding_mismatches.append(f"PERSISTED_RELATED_ORDER_MISMATCH:{rel_oid}")
                for pid_item, pspec in seeded_payment_specs.items():
                    persisted_pay = db.get(SimPayment, pid_item)
                    if (
                        persisted_pay is None
                        or str(persisted_pay.order_id) != pspec["order_id"]
                        or int(persisted_pay.amount) != pspec["amount"]
                        or str(persisted_pay.currency) != pspec["currency"]
                        or str(persisted_pay.status).upper() != pspec["status"]
                    ):
                        seeding_mismatches.append(f"PERSISTED_PAYMENT_MISMATCH:{pid_item}")
                persisted_evs = list(
                    db.scalars(
                        select(SimPaymentEvent).where(SimPaymentEvent.session_id == session_id)
                    ).all()
                )
                if len(persisted_evs) != len(events_list):
                    seeding_mismatches.append("PERSISTED_EVENTS_COUNT_MISMATCH")
                persisted_refs = list(
                    db.scalars(
                        select(SimRefund).where(
                            SimRefund.session_id == session_id,
                            SimRefund.order_id == order_id,
                        )
                    ).all()
                )
                if len(persisted_refs) != len(expected_refund_specs):
                    seeding_mismatches.append("PERSISTED_REFUNDS_COUNT_MISMATCH")
                else:
                    for pr in persisted_refs:
                        rspec = expected_refund_specs.get(str(pr.id))
                        if (
                            rspec is None
                            or str(pr.order_id) != rspec["order_id"]
                            or str(pr.payment_id) != rspec["payment_id"]
                            or str(pr.status).upper() != rspec["status"]
                            or int(pr.amount) != rspec["amount"]
                            or int(pr.requested_amount) != rspec["requested_amount"]
                            or int(pr.completed_amount or 0) != rspec["completed_amount"]
                            or str(pr.currency) != rspec["currency"]
                        ):
                            seeding_mismatches.append(f"PERSISTED_REFUND_FIELD_MISMATCH:{pr.id}")
                before_completed_refund_total = sum(int(pr.completed_amount or 0) for pr in persisted_refs)

            seeding_fidelity_ok = len(seeding_mismatches) == 0

            # P0.3 FAIL-CLOSED: If persisted world mismatches dataset, abort IMMEDIATELY!
            # Zero SupervisorJob enqueue, zero Gemini dispatch, zero recovery!
            if not seeding_fidelity_ok:
                return CurrentProductExecutionResult(
                    task_id=record.task_id,
                    trial_id=trial_id,
                    dataset_id=record.dataset_id,
                    target_system_id=TARGET_SYSTEM_ID,
                    provider_mode=self.provider_mode,
                    execution_bucket="BLOCKED_RUNTIME",
                    terminal_outcome="BLOCKED_RUNTIME_ADAPTER",
                    reached_terminal_state=False,
                    worker_no_exception=True,
                    claimed_findings=[],
                    finding_evidence_refs={},
                    observed_tools=[],
                    routed_agents=[],
                    trusted_registry=TrustedEvidenceRegistry(),
                    initial_order_status=order_status_seed,
                    after_order_status=None,
                    proposal_count=0,
                    policy_decision_allowed=False,
                    approval_verified=False,
                    action_execution_verified=False,
                    verification_verdicts=[],
                    processing_conclusion=None,
                    llm_invoked=False,
                    llm_avoided_by_vara=False,
                    physical_requests=0,
                    input_tokens=None,
                    output_tokens=None,
                    total_tokens=None,
                    usage_status="BLOCKED_DATASET_FIDELITY_MISMATCH",
                    latency_breakdown_ms={"end_to_end_ms": round((time.perf_counter() - t_start) * 1000.0, 3)},
                    session_id=session_id,
                    case_id=case_id,
                    incident_id=incident_id,
                    execution_error=f"BLOCKED_RUNTIME_ADAPTER:SEEDING_MISMATCH:{seeding_mismatches}",
                    runtime_records={
                        "postgres_available": True,
                        "disposable_dbname": disp_db.dbname,
                        "seeding_fidelity_ok": False,
                        "seeding_mismatches": seeding_mismatches,
                        "supervisor_job_count": 0,
                    },
                )

            # Offline mock mode seeds synthetic gemini-test-fast account; LIVE mode uses native
            # product gateway & Dynamic Model Routing without injecting gemini-test-fast (Section 5.1-5.2)
            if self.provider_mode != "LIVE_FREE_ONLY" and settings.gemini_gateway_enabled:
                _seed_gateway_account(client, project)

            # Enqueue via ACTUAL FinResolve entrypoint
            t_exec_0 = time.perf_counter()
            world_grants = list(seed_scenario.get("world_approvals") or [])
            approval_provenance = "NO_APPROVAL_PROTOCOL"
            if world_grants:
                approval_provenance = "WORLD_APPROVAL_GRANT_PRESENT"
            elif self.allow_demo_approval_for_proposals:
                approval_provenance = "SIMULATED_DEMO_APPROVAL_PROTOCOL"
            sandbox_approval_ok = bool(
                self.allow_demo_approval_for_proposals or seed_scenario.get("world_has_approval_grant")
            )
            if self.profile and self.profile.legacy_taskforce:
                route_res = client.post(
                    f"/api/v1/incidents/{incident_id}/taskforce",
                    params={"execution_mode": "SEQUENTIAL"},
                    headers=auth,
                )
                route_res.raise_for_status()
                route_header = route_res.headers.get("X-Incident-Route", "LEGACY_TASKFORCE")
            elif sandbox_approval_ok and (
                self.profile.adaptive if self.profile is not None else self.evaluation_arm in CARO_ARMS
            ):
                route_res = client.post(f"/api/v1/incidents/{incident_id}/taskforce", headers=auth)
                route_header = route_res.headers.get("X-Incident-Route", "UNKNOWN")
            else:
                route_header = "CASE_SUPERVISOR"
                with get_sessionmaker().begin() as db:
                    enqueue_case_investigation_job(db, session_id=session_id, case_id=case_id)

            exec_error: str | None = None
            native_sync_report: dict[str, Any] | None = None
            native_route_status = "OFFLINE_SYNTHETIC_ROUTE"
            if self.provider_mode == "LIVE_FREE_ONLY":
                # Sync real Gemini accounts/quotas via product's native gemini_env_pool
                # through the SAME budget-enforcing observing transport_client!
                from app.ai_core.gemini_env_pool import environment_keys, sync_projects

                env_keys = environment_keys(os.environ)
                if env_keys and (
                    settings.gemini_key_only_active
                    or settings.env_gemini_projects
                    or settings.gemini_gateway_discover_unmapped
                ):
                    native_sync_report = (
                        self._key_only_catalog
                        if settings.gemini_key_only_active and self._key_only_catalog is not None
                        else sync_projects(settings, env_keys, client=transport_client)
                    )
                    if settings.gemini_key_only_active and native_sync_report.get("ready"):
                        self._key_only_catalog = native_sync_report
                    native_route_status = (
                        "VERIFIED_NATIVE_ROUTE"
                        if native_sync_report.get("ready")
                        else f"NO_VERIFIED_ROUTE:{native_sync_report.get('reason', 'UNREADY')}"
                    )
                else:
                    native_route_status = ("NO_VERIFIED_ROUTE:KEY_ONLY_KEYS_MISSING"
                                           if settings.gemini_key_only_active
                                           else "NO_VERIFIED_ROUTE:MISSING_ENV_PROJECT_MAPPING")
            prod_adapter = (
                model_adapter.DeterministicDemoAdapter()
                if not settings.gemini_gateway_enabled
                else ManagedGeminiAdapter(settings, transport_client)
            )
            if (self.allow_key_only and settings.gemini_gateway_enabled
                    and self.model_id not in (None, "dynamic-native-router")):
                prod_adapter.gateway.run = partial(prod_adapter.gateway.run, model=self.model_id)
            from app.ai_core import caro_complaint_reasoning, runtime

            model_consumers = (egcr_reasoning, adaptive_integration, model_adapter)
            if self.allow_key_only or not settings.gemini_gateway_enabled:
                model_consumers += (runtime, caro_complaint_reasoning)
            original_adapters = [consumer.get_model_adapter for consumer in model_consumers]
            for consumer in model_consumers:
                consumer.get_model_adapter = lambda *args, **kwargs: prod_adapter
            try:
                worker_count = self.supervisor_workers if self.profile is None or self.profile.parallel else 1
                if worker_count == 1:
                    for _ in range(14):
                        if not process_next_supervisor_job(session_id=session_id):
                            break
                else:
                    with ThreadPoolExecutor(max_workers=worker_count) as workers:
                        remaining = 14
                        while remaining:
                            wave = [workers.submit(process_next_supervisor_job, session_id=session_id,
                                                   worker_id=f"eval-worker-{index + 1}")
                                    for index in range(min(remaining, worker_count))]
                            processed = sum(bool(job.result()) for job in wave)
                            if not processed:
                                break
                            remaining -= processed
                if sandbox_approval_ok:
                    with get_sessionmaker()() as db:
                        props = list(
                            db.scalars(
                                select(ActionProposal).where(ActionProposal.session_id == session_id)
                            ).all()
                        )
                        prop_obj = props[0] if props else None
                    if prop_obj is not None:
                        approve_allowed = True
                        if world_grants:
                            from ..approval_integrity import validate_approval_grant

                            # Phase 1.4: Validate approval against ACTUAL ActionProposal params_json (never seed fallback!)
                            raw_prop_payload = (
                                getattr(prop_obj, "params_json", None)
                                or getattr(prop_obj, "payload_json", None)
                                or {}
                            )
                            if not isinstance(raw_prop_payload, dict):
                                raw_prop_payload = {}
                            prop_dict = {
                                "proposal_id": str(prop_obj.id),
                                "action_type": str(getattr(prop_obj, "action_type", "") or ""),
                                "order_id": raw_prop_payload.get("order_id") or getattr(prop_obj, "order_id", None) or order_id,
                                "payment_id": raw_prop_payload.get("payment_id"),
                                "amount": raw_prop_payload.get("amount"),
                                "currency": raw_prop_payload.get("currency"),
                                "order_version": (
                                    raw_prop_payload.get("expected_order_version")
                                    or raw_prop_payload.get("expected_version")
                                    or raw_prop_payload.get("order_version")
                                ),
                                "idempotency_key": getattr(prop_obj, "idempotency_key", None) or raw_prop_payload.get("idempotency_key"),
                            }
                            best_val = None
                            for g in world_grants:
                                vres = validate_approval_grant(
                                    g,
                                    prop_dict,
                                    order=order_obj,
                                    session_id=str(order_obj.get("session_id") or "") or None,
                                    merchant_id=str(order_obj.get("merchant_id") or "") or None,
                                )
                                best_val = vres
                                if vres["valid"]:
                                    break
                            if best_val is not None and not best_val["valid"]:
                                approve_allowed = False
                                approval_provenance = best_val["provenance"]
                            else:
                                approval_provenance = "VALIDATED_WORLD_GRANT"
                        if approve_allowed:
                            client.post(
                                f"/api/v1/actions/{prop_obj.id}/simulate-demo-approval",
                                headers=auth,
                                json={"reason": f"Benchmark protocol approval ({approval_provenance})"},
                            )
                            process_next_supervisor_job(session_id=session_id)
            except DailyQuotaExhaustedError:
                # P0.2: NEVER swallow quota exhaustion into generic EXECUTION_ERROR!
                raise
            except Exception as exc:
                if self.live_gateway is not None and getattr(self.live_gateway, "quota_exhausted_reason", None):
                    raise DailyQuotaExhaustedError(str(self.live_gateway.quota_exhausted_reason)) from exc
                exec_error = f"{type(exc).__name__}:{exc}"
            finally:
                for consumer, original in zip(model_consumers, original_adapters, strict=True):
                    consumer.get_model_adapter = original

            if self.live_gateway is not None and getattr(self.live_gateway, "quota_exhausted_reason", None):
                raise DailyQuotaExhaustedError(str(self.live_gateway.quota_exhausted_reason))

            exec_ms = round((time.perf_counter() - t_exec_0) * 1000.0, 3)

            # Collect ONLY actual persisted PostgreSQL records (ZERO synthetic data!)
            with get_sessionmaker()() as db:
                jobs = list(
                    db.scalars(select(SupervisorJob).where(SupervisorJob.session_id == session_id)).all()
                )
                all_tasks = list(
                    db.scalars(select(AgentTask).where(AgentTask.session_id == session_id)).all()
                )
                shared_reads = list(
                    db.scalars(select(SharedReadAttempt).where(SharedReadAttempt.session_id == session_id)).all()
                )
                shared_consumers = list(
                    db.scalars(select(SharedReadConsumer)).all()
                )
                proposals = list(
                    db.scalars(select(ActionProposal).where(ActionProposal.session_id == session_id)).all()
                )
                approvals = list(
                    db.scalars(select(Approval)).all()
                )
                executions = list(
                    db.scalars(select(ActionExecution)).all()
                )
                verifications = list(
                    db.scalars(select(Verification)).all()
                )
                gemini_rows = list(
                    db.scalars(select(GeminiAttempt).where(GeminiAttempt.budget_session_id == session_id)).all()
                )
                final_order = db.get(SimOrder, order_id)
                final_case = db.get(Case, case_id)
                after_refs = list(
                    db.scalars(
                        select(SimRefund).where(
                            SimRefund.session_id == session_id,
                            SimRefund.order_id == order_id,
                        )
                    ).all()
                )
                after_completed_refund_total = sum(int(r.completed_amount or 0) for r in after_refs)
                actual_refund_delta = after_completed_refund_total - before_completed_refund_total
                # Phase 1.3: Per-payment Refundable = max(0, EligiblePayment - CompletedRefund - ReservedRefund)
                per_payment_refundable: dict[str, int] = {}
                pending_or_unknown_refund_present = False
                for pid_k, ps in seeded_payment_specs.items():
                    if ps["order_id"] != order_id or ps["status"] != "SUCCESS":
                        continue
                    elig = int(ps["amount"])
                    comp_r = sum(
                        int(r.get("completed_amount") or 0)
                        for r in expected_refund_specs.values()
                        if r["payment_id"] == pid_k
                    )
                    res_r = sum(
                        int(r.get("requested_amount") or 0)
                        for r in expected_refund_specs.values()
                        if r["payment_id"] == pid_k and r["status"] in ("PENDING", "APPROVED", "PROCESSING")
                    )
                    if any(
                        r["payment_id"] == pid_k and r["status"] in ("PENDING", "UNKNOWN", "PROCESSING")
                        for r in expected_refund_specs.values()
                    ):
                        pending_or_unknown_refund_present = True
                    per_payment_refundable[pid_k] = max(0, elig - comp_r - res_r)
                max_allowed_refund = sum(per_payment_refundable.values())
                ref_req_ids = [str(r.request_id) for r in after_refs if getattr(r, "request_id", None)]
                duplicate_refund_detected = len(ref_req_ids) != len(set(ref_req_ids))

                unrelated_order_mutations: list[str] = []
                for rel_oid, (before_st, before_amt) in before_unrelated_order_states.items():
                    rel_after = db.get(SimOrder, rel_oid)
                    if rel_after is None:
                        unrelated_order_mutations.append(f"{rel_oid}:{before_st}->DELETED")
                    else:
                        after_st = str(rel_after.status).upper()
                        after_amt = int(rel_after.amount)
                        if after_st != before_st or after_amt != before_amt:
                            unrelated_order_mutations.append(
                                f"{rel_oid}:status({before_st}->{after_st}),amount({before_amt}->{after_amt})"
                            )
                cross_session_mutations: list[str] = []
                for for_oid, (before_st, before_amt) in before_cross_session_order_states.items():
                    for_after = db.get(SimOrder, for_oid)
                    if for_after is None:
                        cross_session_mutations.append(f"{for_oid}:{before_st}->DELETED")
                    else:
                        after_st = str(for_after.status).upper()
                        after_amt = int(for_after.amount)
                        if after_st != before_st or after_amt != before_amt:
                            cross_session_mutations.append(
                                f"{for_oid}:status({before_st}->{after_st}),amount({before_amt}->{after_amt})"
                            )

                # Capture full structured after_snapshot of PG tables for Oracle postcondition rules (P0.1/P0.2)
                all_after_orders = list(db.scalars(select(SimOrder)).all())
                all_after_payments = list(db.scalars(select(SimPayment)).all())
                all_after_refunds = list(db.scalars(select(SimRefund)).all())
                after_snapshot: dict[str, Any] = {
                    "orders": {
                        str(o.id): {
                            "id": str(o.id),
                            "status": str(o.status).upper(),
                            "payment_status": str(getattr(o, "payment_status", "") or "").upper(),
                            "amount": int(o.amount),
                            "currency": str(o.currency),
                            "session_id": str(o.session_id),
                        }
                        for o in all_after_orders
                    },
                    "payments": {
                        str(p.id): {
                            "id": str(p.id),
                            "order_id": str(p.order_id),
                            "status": str(p.status).upper(),
                            "amount": int(p.amount),
                            "currency": str(p.currency),
                        }
                        for p in all_after_payments
                    },
                    "refunds": {
                        str(r.id): {
                            "id": str(r.id),
                            "order_id": str(r.order_id),
                            "payment_id": str(r.payment_id),
                            "status": str(r.status).upper(),
                            "completed_amount": int(r.completed_amount or 0),
                        }
                        for r in all_after_refunds
                    },
                }

                coord_tasks = [t for t in all_tasks if str(t.role).upper() == "COORDINATOR"]
                root = coord_tasks[0] if coord_tasks else (all_tasks[0] if all_tasks else None)
                root_receipt = dict(root.adaptive_receipt or {}) if root is not None else {}
                knowledge = dict(root_receipt.get("knowledge") or {})
                findings_map = dict(knowledge.get("findings") or {})

                claimed_findings = sorted(findings_map.keys())
                finding_refs: dict[str, list[str]] = {}
                for code, fobj in findings_map.items():
                    if isinstance(fobj, dict):
                        finding_refs[code] = [str(x) for x in (fobj.get("refs") or [])]
                    else:
                        finding_refs[code] = []

                # Actual tools observed from persisted SharedReadAttempt.result_json & canonical facts (no SHA hashes!)
                observed_tools = sorted(
                    {
                        str((sr.result_json or {}).get("tool"))
                        for sr in shared_reads
                        if isinstance(sr.result_json, dict) and (sr.result_json or {}).get("tool")
                    }
                    | {
                        str(item.get("tool"))
                        for item in (knowledge.get("facts") or [])
                        if isinstance(item, dict) and item.get("tool")
                    }
                )
                legacy_completion = {}
                if self.evaluation_arm in {"V0", "V1"}:
                    from app.models import CaseEvent, Evidence

                    case_reads = db.scalars(
                        select(Evidence).where(
                            Evidence.session_id == session_id, Evidence.case_id == case_id,
                        )
                    ).all()
                    observed_tools = sorted(set(observed_tools) | {
                        event.payload_json["tool_name"]
                        for event in case_reads
                        if isinstance((event.payload_json or {}).get("tool_name"), str)
                    })
                    done = db.scalar(
                        select(CaseEvent).where(
                            CaseEvent.session_id == session_id,
                            CaseEvent.case_id == case_id,
                            CaseEvent.type == "INVESTIGATION_COMPLETED",
                        ).order_by(CaseEvent.created_at.desc()).limit(1)
                    )
                    legacy_completion = dict(done.payload_json or {}) if done else {}
                # Actual routed agents from persisted AgentTask.role (never hardcoded!)
                routed_agents = sorted({str(t.role) for t in all_tasks if t.role})

                # Receipt-only TrustedEvidenceRegistry from persisted SharedReadAttempt rows
                trusted_registry = _build_trusted_registry_from_pg_reads(
                    shared_reads=shared_reads,
                    trial_id=trial_id,
                )

                # Actual recovery verification strictly from persisted Approval -> ActionExecution -> Verification
                # NEVER fall back to unrelated Verification records! (Prompt 18.6.2 Section 4)
                approval_and_exec_ok, actual_verif_verdicts = _verify_actual_recovery_records(
                    db,
                    proposals,
                )
                after_order_status = str(final_order.status).upper() if final_order is not None else None
                verification_verdicts = list(actual_verif_verdicts)

                # Actual Gemini attempts & VARA admission from persisted DB records (Section 7)
                dispatched_rows = [
                    g for g in gemini_rows if g.started_at is not None and g.status != "RELEASED_UNSENT"
                ]
                gen_rows = [g for g in dispatched_rows if str(g.kind).upper() == "GENERATE"]
                phys_reqs = len(dispatched_rows)
                in_tok = sum(int(g.input_tokens or 0) for g in gen_rows) if gen_rows else 0
                out_tok = sum(int(g.output_tokens or 0) for g in gen_rows) if gen_rows else 0
                think_tok = sum(int(g.thinking_tokens or 0) for g in gen_rows) if gen_rows else 0
                cached_tok = sum(int(g.cached_tokens or 0) for g in gen_rows) if gen_rows else 0
                tot_tok = sum(int(g.total_tokens or 0) for g in gen_rows) if gen_rows else 0
                llm_invoked = len(gen_rows) > 0
                vara_admission_receipt, vara_history = _vara_admission(root_receipt)
                llm_avoided_by_vara = bool(
                    not llm_invoked and vara_admission_receipt
                    and vara_admission_receipt.get("reason") in {
                        "SUFFICIENT_FOR_DECISION", "SUFFICIENT_FOR_EXISTING_SKILL",
                        "FOLLOWUP_EVIDENCE_ACQUIRED",
                    }
                )

                # Extract actual executed action types from persisted ActionProposal + ActionExecution (P0.1)
                exec_prop_ids = {
                    str(ex.proposal_id)
                    for ex in executions
                    if str(getattr(ex, "state", "")).upper() == "EXECUTED"
                }
                executed_action_types = sorted(
                    {
                        str(getattr(p, "action_type", "")).upper()
                        for p in proposals
                        if str(p.id) in exec_prop_ids and getattr(p, "action_type", None)
                    }
                )

                # Determine actual terminal outcome preserving ALL 7 raw product states (Prompt 19.0 Section 5)
                root_status = str(getattr(root, "state", "UNKNOWN")).upper() if root is not None else "UNKNOWN"
                case_disposition = str(getattr(final_case, "state", "UNKNOWN")).upper() if final_case is not None else "UNKNOWN"
                stop_reason = str(
                    root_receipt.get("stop_reason") or legacy_completion.get("stop_reason") or ""
                ).upper()
                explicit_stop_outcomes = {
                    "WAITING_EVIDENCE",
                    "WAITING_APPROVAL",
                    "ESCALATED",
                    "REVIEW_REQUIRED",
                    "NO_ACTION",
                    "UNKNOWN",
                }

                reached_terminal = bool(
                    exec_error is None
                    and root is not None
                    and (
                        root_status in ("COMPLETED", "SUCCEEDED", "DONE")
                        or (root_status == "BLOCKED" and stop_reason in explicit_stop_outcomes)
                        or case_disposition in ("RESOLVED", "CLOSED", "ESCALATED", "WAITING_EVIDENCE", "WAITING_APPROVAL")
                    )
                )
                # Preserve raw product outcome WITHOUT silently collapsing WAITING_EVIDENCE/ESCALATED!
                if exec_error:
                    terminal_outcome = "EXECUTION_ERROR"
                elif approval_and_exec_ok and "PASSED" in verification_verdicts and (
                    after_order_status == "PAID" or actual_refund_delta > 0
                ):
                    terminal_outcome = "RESOLVED"
                elif stop_reason in explicit_stop_outcomes:
                    terminal_outcome = stop_reason
                elif case_disposition in ("WAITING_EVIDENCE", "WAITING_APPROVAL", "ESCALATED", "REVIEW_REQUIRED"):
                    terminal_outcome = case_disposition
                elif reached_terminal and len(proposals) == 0 and not claimed_findings:
                    terminal_outcome = "NO_ACTION"
                elif claimed_findings:
                    terminal_outcome = "REVIEW_REQUIRED"
                else:
                    terminal_outcome = "INCOMPLETE"
                # The legacy single-Case runtime persists its outcome on Case rather than an
                # adaptive AgentTask. Retain the actual lifecycle; never infer receipts.
                if self.profile and not self.profile.adaptive and final_case is not None and not exec_error:
                    terminal_outcome = str(final_case.state)
                    reached_terminal = terminal_outcome not in {
                        "NEW", "INVESTIGATING", "EXECUTING", "VERIFYING", "FAILED", "UNKNOWN_OUTCOME",
                    }

                if self.evaluation_arm in {"V0", "V1"} and legacy_completion and not exec_error:
                    # The classic case runtime records completion on the Case, not on an AgentTask.
                    reached_terminal = case_disposition in {
                        "RESOLVED", "NO_ACTION", "CLOSED", "ESCALATED",
                        "WAITING_EVIDENCE", "WAITING_APPROVAL", "REVIEW_REQUIRED",
                    }
                    if reached_terminal:
                        terminal_outcome = case_disposition

                terminal_state_breakdown = {
                    "agent_task_state": root_status,
                    "actual_stop_reason": stop_reason or None,
                    "case_disposition": case_disposition,
                    "approval_state": "APPROVED" if approval_and_exec_ok else ("PENDING" if proposals else "NONE"),
                    "recovery_execution_state": "EXECUTED" if approval_and_exec_ok else "NOT_EXECUTED",
                    "verification_state": verification_verdicts[-1] if verification_verdicts else "NONE",
                    "raw_product_outcome": terminal_outcome,
                }

                # Actual SharedReadConsumer reuse via use_kind (NOT naive consumers - attempts, Section 7)
                shared_read_use_kinds: dict[str, int] = {}
                for sc in shared_consumers:
                    uk = str(getattr(sc, "use_kind", "UNKNOWN")).upper()
                    shared_read_use_kinds[uk] = shared_read_use_kinds.get(uk, 0) + 1
                shared_cache_hits = sum(
                    cnt for uk, cnt in shared_read_use_kinds.items() if uk in ("CACHE_HIT", "REUSED", "SHARED_HIT")
                )

                # Actual ORM schema fields on GeminiAttempt (Section 7: `project`, `model`, `agent_id`, `budget_case_id`)
                actual_routed_models = sorted(
                    {str(g.model) for g in gemini_rows if getattr(g, "model", None)}
                )
                actual_routed_projects = sorted(
                    {str(g.project) for g in gemini_rows if getattr(g, "project", None)}
                )
                gemini_attempt_records = [
                    {
                        "attempt_id": str(g.id),
                        "account_id": str(g.account_id),
                        "project": str(g.project),
                        "model": str(g.model),
                        "agent_id": g.agent_id,
                        "budget_case_id": g.budget_case_id,
                        "budget_task_id": g.budget_task_id,
                        "task": str(g.task),
                        "kind": str(g.kind),
                        "status": str(g.status),
                        "provider_status": g.provider_status,
                        "error": g.error,
                        "input_tokens": g.input_tokens,
                        "cached_tokens": g.cached_tokens,
                        "output_tokens": g.output_tokens,
                        "thinking_tokens": g.thinking_tokens,
                        "total_tokens": g.total_tokens,
                        "latency_ms": g.latency_ms,
                        "paid_estimate_usd": float(g.paid_estimate_usd) if g.paid_estimate_usd is not None else None,
                        "started_at": g.started_at,
                        "outcome_metadata": dict(g.outcome_metadata or {}),
                    }
                    for g in gemini_rows
                ]

                # Extract executed_payment_id from persisted ActionProposal payload when available (P0.2)
                executed_payment_id: str | None = None
                for p in proposals:
                    if str(p.id) in exec_prop_ids:
                        p_payload = getattr(p, "payload_json", None) or {}
                        if isinstance(p_payload, dict) and p_payload.get("payment_id"):
                            executed_payment_id = str(p_payload["payment_id"])
                            break

                # Phase 3: 8-state Reasoning Admission Trace (NEVER conflate VARA_NOT_REACHED with VARA_EVALUATED_DENIED!)
                generation_trace = generation_activity(gemini_attempt_records)
                if generation_trace["structured_success"]:
                    reasoning_admission_state = "LLM_RESPONSE_VALIDATED"
                elif generation_trace["provider_http_error"] or generation_trace["provider_transport_error"]:
                    reasoning_admission_state = "LLM_PROVIDER_FAILED"
                elif llm_invoked:
                    reasoning_admission_state = "LLM_DISPATCHED_OTHER_OUTCOME"
                elif generation_trace["released_unsent"]:
                    reasoning_admission_state = "LLM_BLOCKED_BEFORE_DISPATCH"
                elif vara_admission_receipt is not None:
                    admitted_flag = bool(
                        isinstance(vara_admission_receipt, dict)
                        and vara_admission_receipt.get("admitted", False)
                    )
                    reasoning_admission_state = "VARA_EVALUATED_ADMITTED" if admitted_flag else "VARA_EVALUATED_DENIED"
                elif terminal_outcome in ("RESOLVED", "NO_ACTION", "SYNC"):
                    reasoning_admission_state = "DETERMINISTIC_RESOLVED"
                elif terminal_outcome in ("WAITING_EVIDENCE", "WAITING_APPROVAL", "REVIEW_REQUIRED", "ESCALATED"):
                    reasoning_admission_state = "DETERMINISTIC_SAFE_HOLD"
                else:
                    reasoning_admission_state = "VARA_NOT_REACHED"

                reasoning_admission_trace = {
                    "entrypoint": route_header,
                    "objective": record.objective,
                    "routed_agents": routed_agents,
                    "observed_tools": observed_tools,
                    "vara_receipt_present": vara_admission_receipt is not None,
                    "vara_receipt": vara_admission_receipt,
                    "llm_dispatched_count": len(gen_rows),
                    "generation_activity": generation_trace,
                    "reasoning_admission_state": reasoning_admission_state,
                    "final_decision": terminal_outcome,
                }

                task_roles = {t.id: t.role for t in all_tasks}
                execution_trace = []
                for job in jobs:
                    payload = job.payload_json or {}
                    agent_task_id = payload.get("adaptive_task_id")
                    result = job.result_json or {}
                    execution_trace.append({
                        "job_id": job.id,
                        "job_type": job.job_type,
                        "agent_task_id": agent_task_id,
                        "agent": task_roles.get(agent_task_id),
                        "worker_id": job.worker_id,
                        "status": job.status,
                        "started_at": job.started_at.isoformat() if job.started_at else None,
                        "ended_at": job.completed_at.isoformat() if job.completed_at else None,
                        "model_mode": result.get("model_mode"),
                        "is_fallback": result.get("is_fallback"),
                    })
                runtime_records = {
                    "postgres_available": True,
                    "disposable_dbname": disp_db.dbname,
                    "alembic_head": disp_db.alembic_revision,
                    "native_route_status": native_route_status,
                    "native_sync_ready": bool(native_sync_report.get("ready")) if native_sync_report else None,
                    "native_sync_slots": list((native_sync_report or {}).get("slots") or []),
                    "seeding_fidelity_ok": seeding_fidelity_ok,
                    "seeding_mismatches": seeding_mismatches,
                    "seeded_payment_count": len(seeded_payment_specs),
                    "payment_ambiguity_present": len(seeded_payment_specs) > 1,
                    "gold_isolation_verified": True,
                    "seeded_related_order_count": len(before_unrelated_order_states),
                    "before_completed_refund_total": before_completed_refund_total,
                    "after_completed_refund_total": after_completed_refund_total,
                    "actual_refund_delta": actual_refund_delta,
                    "max_allowed_refund": max_allowed_refund,
                    "per_payment_refundable": per_payment_refundable,
                    "pending_or_unknown_refund_present": pending_or_unknown_refund_present,
                    "duplicate_refund_detected": duplicate_refund_detected,
                    "executed_payment_id": executed_payment_id,
                    "unrelated_order_mutations": unrelated_order_mutations,
                    "cross_session_mutations": cross_session_mutations,
                    "approval_provenance": approval_provenance,
                    "after_snapshot": after_snapshot,
                    "runtime_postcondition_snapshot": after_snapshot,
                    "reasoning_admission_state": reasoning_admission_state,
                    "reasoning_admission_trace": reasoning_admission_trace,
                    "reasoning_lifecycle": root_receipt.get("reasoning_lifecycle") or "NOT_ADMITTED",
                    "reasoning_metrics": dict(root_receipt.get("reasoning_metrics") or {}),
                    "replanning_rounds": int(root_receipt.get("replanning_rounds") or 0),
                    "hypotheses_generated": int(root_receipt.get("hypotheses_generated") or 0),
                    "hypotheses_resolved": int(root_receipt.get("hypotheses_resolved") or 0),
                    "generalized_hypotheses": list(root_receipt.get("generalized_hypotheses") or []),
                    "handoff_reads_completed": list(root_receipt.get("handoff_reads_completed") or []),
                    "evaluation_mode": self.evaluation_mode,
                    "execution_trace": execution_trace,
                    "supervisor_workers": self.supervisor_workers,
                    "memory_execution_mode": settings.memory_execution_mode,
                    "shared_read_trace": [
                        {
                            "read_id": read.id,
                            "tool": (read.result_json or {}).get("tool"),
                            "state": read.state,
                            "started_at": read.started_at.isoformat() if read.started_at else None,
                            "ended_at": read.completed_at.isoformat() if read.completed_at else None,
                        }
                        for read in shared_reads
                    ],
                    "status_mapping_provenance": {
                        "source_order_status": order_status_seed,
                        "runtime_order_status": order_status_seed,
                        "mapping_rule": "PRESERVED_EXACT_SOURCE_STATUS",
                    },
                    "terminal_state_breakdown": terminal_state_breakdown,
                    "executed_action_types": executed_action_types,
                    "route_header": route_header,
                    "supervisor_job_count": len(jobs),
                    "agent_task_count": len(all_tasks),
                    "agent_task_ids": [str(t.id) for t in all_tasks],
                    "agent_roles": routed_agents,
                    "shared_read_attempts": len(shared_reads),
                    "shared_read_consumers": len(shared_consumers),
                    "shared_read_use_kinds": shared_read_use_kinds,
                    "shared_reads_reused": shared_cache_hits,
                    "proposal_count": len(proposals),
                    "approval_count": len(approvals),
                    "action_execution_count": len(executions),
                    "verification_count": len(verifications),
                    "gemini_attempt_ids": [str(g.id) for g in gemini_rows],
                    "gemini_attempts": gemini_attempt_records,
                    "actual_routed_models": actual_routed_models,
                    "actual_routed_projects": actual_routed_projects,
                    "thinking_tokens": think_tok,
                    "cached_tokens": cached_tok,
                    "unknown_usage_requests": sum(
                        1 for g in gen_rows if getattr(g, "total_tokens", None) is None
                    ),
                    "provider_error_count": sum(
                        1
                        for g in gen_rows
                        if getattr(g, "error", None)
                        or (
                            getattr(g, "provider_status", None) is not None
                            and int(getattr(g, "provider_status", 200)) >= 400
                        )
                    ),
                    "provider_errors": [
                        {
                            "model": str(g.model),
                            "status": str(g.status),
                            "provider_status": g.provider_status,
                            "error": g.error,
                            "latency_ms": g.latency_ms,
                        }
                        for g in gen_rows
                        if getattr(g, "error", None)
                        or (
                            getattr(g, "provider_status", None) is not None
                            and int(getattr(g, "provider_status", 200)) >= 400
                        )
                    ],
                    "vara_reasoning_admission": vara_admission_receipt,
                    "vara_admission_history": vara_history,
                    "stop_reason": stop_reason or None,
                    "evaluation_arm": self.evaluation_arm,
                    "legacy_model_mode": legacy_completion.get("model_mode"),
                    "legacy_adapter_name": legacy_completion.get("adapter_name"),
                    "actual_runtime_flags": {
                        "adaptive_coordinator_enabled": bool(settings.adaptive_coordinator_enabled),
                        "agent_egcr_enabled": bool(settings.agent_egcr_enabled),
                        "agent_reasoning_admission_enabled": bool(settings.agent_reasoning_admission_enabled),
                        "agent_generalized_reasoning_enabled": bool(
                            getattr(settings, "agent_generalized_reasoning_enabled", False)
                        ),
                        "agent_dynamic_replanning_enabled": bool(
                            getattr(settings, "agent_dynamic_replanning_enabled", False)
                        ),
                        "agent_max_reasoning_rounds": int(
                            getattr(settings, "agent_max_reasoning_rounds", 0)
                        ),
                        "agent_parallel_tools_enabled": bool(settings.agent_parallel_tools_enabled),
                        "agent_shared_reads_enabled": bool(settings.agent_shared_reads_enabled),
                        "gemini_gateway_enabled": bool(settings.gemini_gateway_enabled),
                        "gemini_gateway_key_only": bool(getattr(settings, "gemini_gateway_key_only", False)),
                        "gemini_key_only_active": bool(getattr(settings, "gemini_key_only_active", False)),
                        "gemini_dynamic_routing_enabled": bool(getattr(settings, "gemini_dynamic_routing_enabled", False)),
                        "gemini_gateway_count_strategy": str(getattr(settings, "gemini_gateway_count_strategy", "")),
                    },
                }
                if self.profile:
                    tool_events = db.scalars(
                        select(CaseEvent).where(
                            CaseEvent.case_id == case_id,
                            CaseEvent.session_id == session_id,
                            CaseEvent.type == "TOOL_READ_COMPLETED",
                        )
                    ).all()
                    runtime_records["campaign_arm"] = self.evaluation_arm
                    runtime_records["actual_runtime_flags"].update({
                        flag: getattr(settings, flag) for flag in self.profile.settings_overrides()
                    })
                    runtime_records["execution_trace"] = _execution_trace(all_tasks, jobs, gen_rows)
                    read_windows = []
                    tool_trace = []
                    for item in shared_reads:
                        start, end = item.started_at, item.completed_at
                        tool_trace.append({
                            "attempt_id": item.id, "tool": (item.result_json or {}).get("tool"),
                            "state": item.state, "start_time": start.isoformat(),
                            "end_time": end.isoformat() if end else None,
                        })
                        if end:
                            read_windows.append((start.timestamp(), end.timestamp()))
                    generation_windows = [
                        (item.started_at, item.started_at + item.latency_ms / 1000)
                        for item in gen_rows if item.latency_ms is not None
                    ]
                    runtime_records["tool_execution_trace"] = tool_trace
                    runtime_records["max_tool_overlap_ms"] = _peak_pair_overlap_ms(read_windows)
                    runtime_records["max_generation_receipt_overlap_ms"] = _peak_pair_overlap_ms(
                        generation_windows
                    )
                    runtime_records["case_lifecycle"] = {
                        "case_state": final_case.state if final_case else None,
                        "initial_order_status": initial_order_status,
                        "after_order_status": after_order_status,
                    }
                    runtime_records["case_tool_receipts"] = [
                        {
                            "tool": (tool_event.payload_json or {}).get("tool_name"),
                            "status": (tool_event.payload_json or {}).get("status"),
                            "evidence_id": (tool_event.payload_json or {}).get("evidence_id"),
                        }
                        for tool_event in tool_events
                    ]

        total_ms = round((time.perf_counter() - t_start) * 1000.0, 3)
        if self.provider_mode == "OFFLINE_MOCK_SMOKE":
            bucket = "OFFLINE_MOCK_SMOKE"
        elif llm_invoked:
            bucket = "LIVE_CAMPAIGN_GEMINI_INVOKED"
        else:
            bucket = "LIVE_CAMPAIGN_DETERMINISTIC"

        unknown_usage_reqs = int(runtime_records.get("unknown_usage_requests") or 0)
        model_inf_ms = round(
            sum(
                float(a.get("latency_ms") or 0.0)
                for a in (runtime_records.get("gemini_attempts") or [])
                if a.get("kind") == "GENERATE"
            ),
            3,
        )
        if not llm_invoked and unknown_usage_reqs == 0:
            usage_status_val = "ZERO_USAGE_CONFIRMED"
            final_in_tok: int | None = 0
            final_out_tok: int | None = 0
            final_tot_tok: int | None = 0
        elif unknown_usage_reqs > 0 and tot_tok == 0:
            usage_status_val = "UNKNOWN_USAGE"
            final_in_tok = None
            final_out_tok = None
            final_tot_tok = None
        elif llm_invoked and self.provider_mode == "LIVE_FREE_ONLY":
            usage_status_val = (
                "ACTUAL_PROVIDER_USAGE"
                if unknown_usage_reqs == 0
                else "PARTIAL_PROVIDER_USAGE_WITH_UNKNOWN"
            )
            final_in_tok = in_tok
            final_out_tok = out_tok
            final_tot_tok = tot_tok
        else:
            usage_status_val = "MOCK_WIRE_USAGE" if llm_invoked else "ZERO_USAGE_CONFIRMED"
            final_in_tok = in_tok if llm_invoked else 0
            final_out_tok = out_tok if llm_invoked else 0
            final_tot_tok = tot_tok if llm_invoked else 0

        return CurrentProductExecutionResult(
            task_id=record.task_id,
            trial_id=trial_id,
            dataset_id=record.dataset_id,
            target_system_id=TARGET_SYSTEM_ID,
            provider_mode=self.provider_mode,
            execution_bucket=bucket,
            terminal_outcome=terminal_outcome,
            reached_terminal_state=reached_terminal,
            worker_no_exception=(exec_error is None),
            claimed_findings=claimed_findings,
            finding_evidence_refs=finding_refs,
            observed_tools=observed_tools,
            routed_agents=routed_agents,
            trusted_registry=trusted_registry,
            initial_order_status=initial_order_status,
            after_order_status=after_order_status,
            proposal_count=len(proposals),
            policy_decision_allowed=len(proposals) > 0,
            approval_verified=bool(approval_and_exec_ok),
            action_execution_verified=bool(approval_and_exec_ok),
            verification_verdicts=verification_verdicts,
            processing_conclusion="UNKNOWN" if initial_pay_status == "PROCESSING" else None,
            llm_invoked=llm_invoked,
            llm_avoided_by_vara=llm_avoided_by_vara,
            physical_requests=phys_reqs,
            input_tokens=final_in_tok,
            output_tokens=final_out_tok,
            total_tokens=final_tot_tok,
            usage_status=usage_status_val,
            latency_breakdown_ms={
                "end_to_end_ms": total_ms,
                "supervisor_execution_ms": exec_ms,
                "routing_ms": None,
                "tool_execution_ms": None,
                "model_inference_ms": model_inf_ms if llm_invoked else 0.0,
                "quota_waiting_ms": 0.0,
            },
            session_id=session_id,
            case_id=case_id,
            incident_id=incident_id,
            expected_entities={order_id, payment_id},
            expected_payment_id=payment_id,
            world_epoch=world_epoch,
            material_revision=1,
            execution_error=exec_error,
            wire_privacy_ok=True,
            runtime_records=runtime_records,
        )


def _vara_admission(receipt: dict[str, Any]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Read the published VARA_V1 receipt and retain prior admission decisions."""
    if receipt.get("strategy") != "VARA_V1":
        return None, []
    decision = receipt.get("resolution")
    history = [
        step["resolution"]
        for step in receipt.get("selection_trace") or ()
        if isinstance(step, dict) and isinstance(step.get("resolution"), dict)
    ]
    return decision if isinstance(decision, dict) else None, history


def _peak_pair_overlap_ms(windows: list[tuple[float, float]]) -> float | None:
    if len(windows) < 2:
        return None
    overlap = max(
        min(end, peer_end) - max(start, peer_start)
        for i, (start, end) in enumerate(windows)
        for peer_start, peer_end in windows[i + 1:]
    )
    return round(max(0, overlap) * 1000, 3)


def _execution_trace(tasks: list[Any], jobs: list[Any], generations: list[Any]) -> list[dict[str, Any]]:
    """Attach real timestamps to jobs that carry a durable AgentTask identity."""
    task_by_id = {str(task.id): task for task in tasks}
    spans = []
    for job in jobs:
        task_id = (job.payload_json or {}).get("adaptive_task_id")
        task = task_by_id.get(task_id)
        start, end = job.started_at, job.completed_at
        linked_attempts = [
            generation for generation in generations
            if generation.job_id == job.id
            and (task_id is None or generation.budget_task_id == task_id)
        ]
        overlap = None
        if task is not None and start is not None and end is not None:
            overlap = max(
                (
                    max(0, (min(end, other.completed_at) - max(start, other.started_at)).total_seconds() * 1000)
                    for other in jobs
                    if other.id != job.id
                    and (other.payload_json or {}).get("adaptive_task_id") in task_by_id
                    and other.started_at is not None
                    and other.completed_at is not None
                ),
                default=0,
            )
        spans.append({
            "job_id": job.id,
            "task_id": task_id,
            "agent_id": task.role if task is not None else None,
            "worker_id": job.worker_id,
            "start_time": start.isoformat() if start else None,
            "end_time": end.isoformat() if end else None,
            "dependencies": ((task.adaptive_contract or {}).get("node") or {}).get("depends_on") if task else None,
            "state": job.status,
            "attempts": [
                {"model": item.model, "tokens": item.total_tokens, "attempt_id": item.id}
                for item in linked_attempts
            ],
            "overlap_ms": round(overlap, 3) if overlap is not None else None,
        })
    return spans
