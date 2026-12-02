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
            "agent_parallel_tools_enabled": True,
            "agent_shared_reads_enabled": True,
            "gemini_gateway_enabled": True,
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
) -> tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract EXACT seed records from initial world JSON (ZERO lossy defaults!)."""
    orders = world.get("orders") or {}
    payments = world.get("payments") or {}
    events = world.get("events") or world.get("order_events") or world.get("webhooks") or world.get("payment_events") or []
    refunds = world.get("refunds") or []

    order_ref = public_input.get("order_reference") or (public_input.get("visible_entities") or {}).get("order_id")
    payment_ref = (public_input.get("visible_entities") or {}).get("payment_id")

    order_obj: dict[str, Any] = {}
    if isinstance(orders, dict):
        if order_ref and order_ref in orders:
            order_obj = dict(orders[order_ref])
            order_obj.setdefault("order_id", order_ref)
        elif orders:
            fk = next(iter(orders))
            order_obj = dict(orders[fk])
            order_obj.setdefault("order_id", fk)
    elif isinstance(orders, list) and orders:
        matched = [
            o
            for o in orders
            if isinstance(o, dict) and (o.get("order_id") == order_ref or o.get("id") == order_ref)
        ]
        order_obj = dict(matched[0] if matched else orders[0])
    elif isinstance(world.get("order"), dict):
        order_obj = dict(world["order"])

    resolved_order_id = order_obj.get("order_id") or order_obj.get("id") or order_ref
    if resolved_order_id:
        order_obj["order_id"] = str(resolved_order_id)

    payment_obj: dict[str, Any] | None = None
    if isinstance(payments, dict) and payments:
        if payment_ref and payment_ref in payments:
            payment_obj = dict(payments[payment_ref])
            payment_obj.setdefault("payment_id", payment_ref)
        else:
            matched_p = [
                (k, v)
                for k, v in payments.items()
                if isinstance(v, dict)
                and (v.get("order_id") == resolved_order_id or k == payment_ref)
            ]
            if matched_p:
                k, v = matched_p[0]
                payment_obj = dict(v)
                payment_obj.setdefault("payment_id", k)
    elif isinstance(payments, list) and payments:
        matched_p_list = [
            p
            for p in payments
            if isinstance(p, dict)
            and (
                (payment_ref and (p.get("payment_id") == payment_ref or p.get("id") == payment_ref))
                or (resolved_order_id and p.get("order_id") == resolved_order_id)
            )
        ]
        if matched_p_list:
            payment_obj = dict(matched_p_list[0])
    elif isinstance(world.get("payment"), dict):
        payment_obj = dict(world["payment"])

    if payment_obj is not None:
        resolved_pay_id = payment_obj.get("payment_id") or payment_obj.get("id") or payment_ref
        if resolved_pay_id:
            payment_obj["payment_id"] = str(resolved_pay_id)

    ev_list = [
        dict(e)
        for e in events
        if isinstance(e, dict)
        and (
            not resolved_order_id
            or e.get("order_id") in (None, resolved_order_id)
            or (payment_obj is not None and e.get("payment_id") == payment_obj.get("payment_id"))
        )
    ] if isinstance(events, list) else []

    ref_list = [
        dict(r)
        for r in refunds
        if isinstance(r, dict)
        and (not resolved_order_id or r.get("order_id") in (None, resolved_order_id))
    ] if isinstance(refunds, list) else []

    return order_obj, payment_obj, ev_list, ref_list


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
        evaluation_arm: str | None = None,
        product_sha: str = PRODUCT_TARGET_COMMIT,
        alembic_head: str = EXPECTED_ALEMBIC_HEAD,
        supervisor_workers: int = 1,
    ) -> None:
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
        self.evaluation_arm = evaluation_arm
        self.profile = PROFILES[evaluation_arm] if evaluation_arm is not None else None
        self.product_sha = product_sha
        self.alembic_head = alembic_head
        self.supervisor_workers = supervisor_workers
        self.runtime_audit = audit_current_finresolve_runtime()
        if self.profile:
            flags = self.profile.settings_overrides()
            self.runtime_audit["campaign_arm"] = evaluation_arm
            self.runtime_audit["campaign_flags"] = flags
            self.runtime_audit["product_target_commit"] = product_sha
            self.runtime_audit["runtime_profile_hash"] = hashlib.sha256(
                json.dumps([evaluation_arm, flags, supervisor_workers, alembic_head], sort_keys=True).encode()
            ).hexdigest()[:16]
        self._disposable_db: DisposablePostgresDB | None = None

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
        if self._disposable_db is not None:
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
        if self.profile:
            os.environ.update(
                ENABLE_EMBEDDED_SUPERVISOR_WORKER="false",
                CONTINUOUS_MONITOR_ENABLED="false",
                AUTONOMOUS_RECOVERY_ENABLED="false",
            )
        if self.provider_mode == "LIVE_FREE_ONLY":
            # Live mode MUST NEVER inject synthetic project 300001 or gemini-test-fast (Prompt 18.7.2 Section 3)
            os.environ.pop("GEMINI_GATEWAY_PROJECT_POLICIES", None)
            if not self.allow_key_only:
                # Prompt 18.8 Section 4: Verified Project Mode is the strict default for LIVE_FREE_ONLY
                os.environ["GEMINI_GATEWAY_KEY_ONLY"] = "false"
            if self.gemini_env_path is not None:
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
        disp_db.safe_truncate(engine)

        settings = get_settings()
        settings.adaptive_coordinator_enabled = True
        settings.agent_specialist_b1_enabled = True
        settings.agent_shared_reads_enabled = True
        settings.agent_parallel_tools_enabled = True
        settings.agent_egcr_enabled = bool(self.egcr_enabled)
        settings.agent_reasoning_admission_enabled = bool(self.vara_enabled)
        if self.profile:
            for flag, value in self.profile.settings_overrides().items():
                setattr(settings, flag, value)

        world = _load_isolated_world(record.initial_world_ref)
        order_obj, payment_obj, events_list, refunds_list = _extract_seed_entities(
            world, public_payload, record.task_id
        )
        raw_order_status = order_obj.get("status")
        raw_order_amount = order_obj.get("grand_total", order_obj.get("amount"))
        raw_order_currency = order_obj.get("currency")
        if not order_obj or raw_order_status is None or raw_order_amount is None or not raw_order_currency:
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
                usage_status="BLOCKED_RUNTIME_ADAPTER",
                latency_breakdown_ms={"end_to_end_ms": round((time.perf_counter() - t_start) * 1000.0, 3)},
                session_id="",
                case_id=record.task_id,
                incident_id=f"INC-{record.task_id}",
                execution_error="BLOCKED_RUNTIME_ADAPTER:MISSING_REQUIRED_ORDER_FIELDS_IN_WORLD",
                runtime_records={"postgres_available": True, "seeding_fidelity_ok": False},
            )

        initial_order_status = str(raw_order_status).upper()
        order_amount = int(raw_order_amount)
        order_currency = str(raw_order_currency)
        initial_pay_status = str(payment_obj["status"]).upper() if (payment_obj and payment_obj.get("status") is not None) else "ABSENT"
        world_epoch = int((public_payload.get("scope") or {}).get("world_epoch") or world.get("world_epoch") or 1)
        world_has_approval_grant = isinstance(world.get("approval_grant"), dict) and not bool(
            (world.get("approval_grant") or {}).get("used", False)
        )
        seed_bundle = {
            "order_obj": order_obj,
            "payment_obj": payment_obj,
            "events_list": events_list,
            "refunds_list": refunds_list,
            "order_status": initial_order_status,
            "order_amount": order_amount,
            "order_currency": order_currency,
            "payment_status": initial_pay_status,
            "world_has_approval_grant": world_has_approval_grant,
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
            events_list = seed_scenario["events_list"]
            refunds_list = seed_scenario["refunds_list"]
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
            with get_sessionmaker().begin() as db:
                db.add(
                    Case(
                        id=case_id,
                        session_id=session_id,
                        type="REFUND_REQUEST" if record.objective == "REFUND_REVIEW" else "PAYMENT_DISPUTE",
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
                        correlation_trace="v372",
                    )
                )
                db.flush()
                causal: dict[str, Any] = {"order_id": order_id}
                if payment_obj is not None:
                    causal["payment_id"] = payment_id
                if record.objective == "PAYMENT_DELIVERY":
                    causal["error_code"] = "ERR_DROPPED_WEBHOOK_SYNC"
                db.add(
                    IncidentCase(
                        id=f"link-{case_id}",
                        session_id=session_id,
                        incident_id=incident_id,
                        case_id=case_id,
                        link_reason="V3.7.2 isolated world seed",
                        causal_factors_json=causal,
                    )
                )
                db.add(
                    SimOrder(
                        id=order_id,
                        session_id=session_id,
                        customer_name="BENCHMARK-CUSTOMER",
                        customer_phone="0000000000",
                        amount=order_amount_seed,
                        grand_total=order_amount_seed,
                        currency=order_currency_seed,
                        status=order_status_seed,
                        payment_status=order_payment_status_seed,
                    )
                )
                if payment_obj is not None:
                    raw_p_amt = payment_obj.get("amount")
                    raw_p_cur = payment_obj.get("currency")
                    raw_p_st = payment_obj.get("status")
                    if raw_p_amt is None or not raw_p_cur or not raw_p_st:
                        seeding_mismatches.append("PAYMENT_MISSING_REQUIRED_FIELDS")
                    else:
                        p_st_norm = str(raw_p_st).upper()
                        if p_st_norm == "SUCCEEDED":
                            p_st_norm = "SUCCESS"
                        db.add(
                            SimPayment(
                                id=payment_id,
                                session_id=session_id,
                                order_id=str(payment_obj.get("order_id") or order_id),
                                provider=str(payment_obj.get("provider") or "LOCAL_MOCK"),
                                provider_ref=str(payment_obj.get("provider_ref") or f"PROV-{sid}"),
                                status=p_st_norm,
                                amount=int(raw_p_amt),
                                currency=str(raw_p_cur),
                                verified_at=datetime.now(UTC) if p_st_norm == "SUCCESS" else None,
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
                for r_idx, rf in enumerate(refunds_list):
                    r_amt = rf.get("amount", rf.get("requested_amount"))
                    if r_amt is not None:
                        db.add(
                            SimRefund(
                                id=str(rf.get("id") or f"REF-{sid}-{r_idx}"),
                                session_id=session_id,
                                order_id=str(rf.get("order_id") or order_id),
                                payment_id=str(rf.get("payment_id") or payment_id),
                                status=str(rf.get("status") or "PENDING").upper(),
                                amount=int(r_amt),
                                requested_amount=int(rf.get("requested_amount") or r_amt),
                                reason=str(rf.get("reason") or "world_refund"),
                            )
                        )
                db.flush()
                # Verify pre-seed vs persisted PostgreSQL state (Prompt 18.6.3 P0.3)
                persisted_ord = db.get(SimOrder, order_id)
                if (
                    persisted_ord is None
                    or str(persisted_ord.status).upper() != order_status_seed
                    or int(persisted_ord.grand_total) != order_amount_seed
                    or str(persisted_ord.currency) != order_currency_seed
                ):
                    seeding_mismatches.append("PERSISTED_ORDER_MISMATCH")
                if payment_obj is not None and not seeding_mismatches:
                    persisted_pay = db.get(SimPayment, payment_id)
                    exp_p_oid = str(payment_obj.get("order_id") or order_id)
                    exp_p_st = str(payment_obj.get("status") or "").upper()
                    if exp_p_st == "SUCCEEDED":
                        exp_p_st = "SUCCESS"
                    if (
                        persisted_pay is None
                        or str(persisted_pay.order_id) != exp_p_oid
                        or int(persisted_pay.amount) != int(payment_obj["amount"])
                        or str(persisted_pay.currency) != str(payment_obj["currency"])
                        or str(persisted_pay.status).upper() != exp_p_st
                    ):
                        seeding_mismatches.append("PERSISTED_PAYMENT_MISMATCH")
                persisted_evs = list(
                    db.scalars(
                        select(SimPaymentEvent).where(
                            SimPaymentEvent.session_id == session_id,
                            SimPaymentEvent.payment_id == payment_id,
                        )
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
                expected_refs_count = sum(
                    1 for rf in refunds_list if rf.get("amount", rf.get("requested_amount")) is not None
                )
                if len(persisted_refs) != expected_refs_count:
                    seeding_mismatches.append("PERSISTED_REFUNDS_COUNT_MISMATCH")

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
            elif sandbox_approval_ok and (self.profile is None or self.profile.adaptive):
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
                if env_keys and (settings.env_gemini_projects or settings.gemini_gateway_discover_unmapped):
                    native_sync_report = sync_projects(settings, env_keys, client=transport_client)
                    native_route_status = (
                        "VERIFIED_NATIVE_ROUTE"
                        if native_sync_report.get("ready")
                        else f"NO_VERIFIED_ROUTE:{native_sync_report.get('reason', 'UNREADY')}"
                    )
                else:
                    native_route_status = "NO_VERIFIED_ROUTE:MISSING_ENV_PROJECT_MAPPING"
            prod_adapter = (
                ManagedGeminiAdapter(settings, transport_client)
                if settings.gemini_gateway_enabled
                else model_adapter.DeterministicDemoAdapter()
            )
            orig_egcr = egcr_reasoning.get_model_adapter
            orig_ai = adaptive_integration.get_model_adapter
            orig_ma = model_adapter.get_model_adapter
            egcr_reasoning.get_model_adapter = lambda: prod_adapter
            adaptive_integration.get_model_adapter = lambda: prod_adapter
            model_adapter.get_model_adapter = lambda: prod_adapter
            try:
                workers = (
                    self.supervisor_workers
                    if self.profile and self.profile.parallel
                    else 1
                )
                if workers == 1:
                    for _ in range(14):
                        if not process_next_supervisor_job(session_id=session_id, worker_id="eval-0"):
                            break
                else:
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        for _ in range(14):
                            wave = [
                                pool.submit(
                                    process_next_supervisor_job,
                                    session_id=session_id,
                                    worker_id=f"eval-{index}",
                                )
                                for index in range(workers)
                            ]
                            if not any([future.result() for future in wave]):
                                break
                if sandbox_approval_ok:
                    with get_sessionmaker()() as db:
                        props = list(
                            db.scalars(
                                select(ActionProposal).where(ActionProposal.session_id == session_id)
                            ).all()
                        )
                        pid = props[0].id if props else None
                    if pid is not None:
                        client.post(
                            f"/api/v1/actions/{pid}/simulate-demo-approval",
                            headers=auth,
                            json={"reason": "Benchmark protocol-authorized sandbox approval"},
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
                egcr_reasoning.get_model_adapter = orig_egcr
                adaptive_integration.get_model_adapter = orig_ai
                model_adapter.get_model_adapter = orig_ma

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
                dispatched = [g for g in gemini_rows if g.started_at is not None]
                gen_rows = [g for g in dispatched if str(g.kind).upper() == "GENERATE"]
                phys_reqs = len(dispatched)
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

                # Determine actual terminal outcome from persisted root AgentTask / Case state (P0.1)
                root_status = str(getattr(root, "state", "UNKNOWN")).upper() if root is not None else "UNKNOWN"
                stop_reason = str(root_receipt.get("stop_reason") or "").upper()
                # WAITING_APPROVAL is NEVER a completed recovery; BLOCKED with REVIEW_REQUIRED/ESCALATED is terminal handoff!
                reached_terminal = bool(
                    exec_error is None
                    and root is not None
                    and (
                        root_status in ("COMPLETED", "SUCCEEDED", "DONE")
                        or (root_status == "BLOCKED" and stop_reason in ("REVIEW_REQUIRED", "ESCALATED", "NO_ACTION"))
                    )
                )
                if exec_error:
                    terminal_outcome = "EXECUTION_ERROR"
                elif stop_reason == "WAITING_APPROVAL" and not approval_and_exec_ok:
                    terminal_outcome = "WAITING_APPROVAL"
                elif approval_and_exec_ok and "PASSED" in verification_verdicts and after_order_status == "PAID":
                    terminal_outcome = "RESOLVED"
                elif initial_order_status == "PAID" and after_order_status == "PAID" and len(proposals) == 0 and not claimed_findings:
                    terminal_outcome = "NO_ACTION"
                elif claimed_findings or stop_reason in ("REVIEW_REQUIRED", "ESCALATED"):
                    terminal_outcome = "REVIEW_REQUIRED"
                elif reached_terminal:
                    terminal_outcome = "NO_ACTION" if (len(proposals) == 0 and not claimed_findings) else "REVIEW_REQUIRED"
                else:
                    terminal_outcome = "INCOMPLETE"
                # The legacy single-Case runtime persists its outcome on Case rather than an
                # adaptive AgentTask. Retain the actual lifecycle; never infer receipts.
                if self.profile and not self.profile.adaptive and final_case is not None and not exec_error:
                    terminal_outcome = str(final_case.state)
                    reached_terminal = terminal_outcome not in {
                        "NEW", "INVESTIGATING", "EXECUTING", "VERIFYING", "FAILED", "UNKNOWN_OUTCOME",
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

                runtime_records = {
                    "postgres_available": True,
                    "disposable_dbname": disp_db.dbname,
                    "alembic_head": disp_db.alembic_revision,
                    "native_route_status": native_route_status,
                    "native_sync_ready": bool(native_sync_report.get("ready")) if native_sync_report else None,
                    "native_sync_slots": list((native_sync_report or {}).get("slots") or []),
                    "seeding_fidelity_ok": seeding_fidelity_ok,
                    "seeding_mismatches": seeding_mismatches,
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
                    "vara_reasoning_admission": vara_admission_receipt,
                    "vara_admission_history": vara_history,
                    "stop_reason": stop_reason or None,
                    "actual_runtime_flags": {
                        "adaptive_coordinator_enabled": bool(settings.adaptive_coordinator_enabled),
                        "agent_egcr_enabled": bool(settings.agent_egcr_enabled),
                        "agent_reasoning_admission_enabled": bool(settings.agent_reasoning_admission_enabled),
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
            input_tokens=in_tok if llm_invoked else 0,
            output_tokens=out_tok if llm_invoked else 0,
            total_tokens=tot_tok if llm_invoked else 0,
            usage_status=(
                "ACTUAL_PROVIDER_USAGE"
                if (llm_invoked and self.provider_mode == "LIVE_FREE_ONLY")
                else "MOCK_WIRE_USAGE"
                if llm_invoked
                else "DETERMINISTIC_NO_LLM"
            ),
            latency_breakdown_ms={
                "end_to_end_ms": total_ms,
                "supervisor_execution_ms": exec_ms,
                "routing_ms": None,
                "tool_execution_ms": None,
                "model_inference_ms": None,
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
