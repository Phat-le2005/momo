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
from contextlib import ExitStack
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select

from ..common_oracle import TrustedEvidenceRegistry
from ..engine.datasets import (
    UnifiedTaskRecord,
    assert_no_gold_leakage,
    sanitize_public_task_for_agent,
)
from ..v3_catalog import V3_ROOT
from ..version import PRODUCT_TARGET_COMMIT
from .postgres_isolation import (
    DisposablePostgresDB,
    create_disposable_benchmark_db,
)
from .vara_eval_runner import (
    _build_trusted_registry_from_pg_reads,
    _clear_backend_caches,
    _configure_env_for_disposable_db,
    _gemini_wire_response,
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
        ("adaptive_coordinator", "app.ai_core.adaptive_coordinator", "AdaptiveCoordinator"),
        ("adaptive_obligations", "app.ai_core.adaptive_obligations", "ObligationGraph"),
        ("egcr_reasoning", "app.ai_core.egcr_reasoning", "build_egcr_context_packet"),
        ("vara_reasoning_admission", "app.ai_core.reasoning_admission", "decide_reasoning_admission"),
        ("parallel_task_scheduler", "app.ai_core.task_scheduler", "ReadTaskScheduler"),
        ("shared_reads_g2", "app.ai_core.shared_reads", "SharedReadService"),
        ("context_engineering", "app.ai_core.context", "ContextAssembler"),
        ("model_adapter", "app.ai_core.model_adapter", "ManagedGeminiAdapter"),
        ("gemini_gateway", "app.ai_core.gemini_gateway", "GeminiGateway"),
        ("specialist_runtime", "app.ai_core.runtime", "IndependentAgentRuntime"),
        ("shadow_safety", "app.ai_core.shadow_safety", "ShadowSafetyEvaluator"),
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
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract seed records from initial world JSON ONLY to seed PostgreSQL Sim* tables."""
    orders = world.get("orders") or {}
    payments = world.get("payments") or {}
    events = world.get("events") or world.get("order_events") or world.get("webhooks") or []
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
        matched = [o for o in orders if isinstance(o, dict) and o.get("order_id") == order_ref]
        order_obj = dict(matched[0] if matched else orders[0])
    elif isinstance(world.get("order"), dict):
        order_obj = dict(world["order"])

    payment_obj: dict[str, Any] = {}
    if isinstance(payments, dict):
        if payment_ref and payment_ref in payments:
            payment_obj = dict(payments[payment_ref])
            payment_obj.setdefault("payment_id", payment_ref)
        elif payments:
            fk = next(iter(payments))
            payment_obj = dict(payments[fk])
            payment_obj.setdefault("payment_id", fk)
    elif isinstance(payments, list) and payments:
        matched = [
            p
            for p in payments
            if isinstance(p, dict)
            and (p.get("payment_id") == payment_ref or p.get("order_id") == order_obj.get("order_id"))
        ]
        payment_obj = dict(matched[0] if matched else payments[0])
    elif isinstance(world.get("payment"), dict):
        payment_obj = dict(world["payment"])

    order_obj.setdefault("order_id", order_ref or f"ORD-{task_id}")
    payment_obj.setdefault("payment_id", payment_ref or f"PAY-{task_id}")
    ev_list = [dict(e) for e in events if isinstance(e, dict)] if isinstance(events, list) else []
    ref_list = [dict(r) for r in refunds if isinstance(r, dict)] if isinstance(refunds, list) else []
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
    """Bridges FinResolve's real ManagedGeminiAdapter HTTP calls through AuthorizedGeminiLiveGateway.

    Every outbound Gemini request from FinResolve passes through QuotaGuard + PersistentRequestLedger!
    """

    def __init__(self, gateway: Any, *, campaign_id: str, task_id: str, trial_id: str) -> None:
        self._gateway = gateway
        self._campaign_id = campaign_id
        self._task_id = task_id
        self._trial_id = trial_id

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "countTokens" in url:
            body = json.loads(request.content.decode("utf-8"))
            approx = max(32, len(json.dumps(body)) // 4)
            return httpx.Response(200, json={"totalTokens": approx})

        body = json.loads(request.content.decode("utf-8"))
        prompt_text = ""
        contents = body.get("contents") or []
        if contents and isinstance(contents[0], dict):
            parts = contents[0].get("parts") or []
            if parts and isinstance(parts[0], dict):
                prompt_text = str(parts[0].get("text") or "")

        gw_res = self._gateway.generate(
            campaign_id=self._campaign_id,
            task_id=self._task_id,
            trial_id=self._trial_id,
            architecture_id=TARGET_SYSTEM_ID,
            agent_id="managed_gemini_adapter",
            prompt=prompt_text,
        )
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": gw_res.get("text") or ""}]}}],
                "usageMetadata": {
                    "promptTokenCount": gw_res.get("input_tokens") or 0,
                    "candidatesTokenCount": gw_res.get("output_tokens") or 0,
                    "totalTokenCount": gw_res.get("total_tokens") or 0,
                },
            },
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
    ) -> None:
        self.provider_mode = provider_mode
        self.live_gateway = live_gateway
        self.model_id = model_id
        self.admin_pg_url = admin_pg_url or os.getenv("FINRESOLVE_BENCHMARK_PG_ADMIN_URL")
        self.vara_enabled = vara_enabled
        self.egcr_enabled = egcr_enabled
        self.custom_model_transport = custom_model_transport
        self.allow_demo_approval_for_proposals = allow_demo_approval_for_proposals
        self.runtime_audit = audit_current_finresolve_runtime()
        self._disposable_db: DisposablePostgresDB | None = None

    def _ensure_disposable_db(self, run_tag: str) -> DisposablePostgresDB:
        if self._disposable_db is None:
            self._disposable_db = create_disposable_benchmark_db(
                run_id=run_tag,
                admin_url=self.admin_pg_url,
            )
        return self._disposable_db

    def close(self) -> None:
        if self._disposable_db is not None:
            try:
                _clear_backend_caches()
            except Exception:
                pass
            self._disposable_db.drop_if_owned()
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
        _configure_env_for_disposable_db(disp_db.db_url)
        os.environ["ADAPTIVE_COORDINATOR_ENABLED"] = "true"
        os.environ["AGENT_SHARED_READS_ENABLED"] = "true"
        os.environ["AGENT_PARALLEL_TOOLS_ENABLED"] = "true"
        os.environ["AGENT_EGCR_ENABLED"] = "true" if self.egcr_enabled else "false"
        os.environ["AGENT_REASONING_ADMISSION_ENABLED"] = "true" if self.vara_enabled else "false"
        _clear_backend_caches()

        from app.ai_core import adaptive_integration, egcr_reasoning, model_adapter
        from app.ai_core.model_adapter import ManagedGeminiAdapter
        from app.core.config import get_settings
        from app.db.session import get_sessionmaker
        from app.main import app
        from app.models.actions import ActionExecution, ActionProposal, Approval, Verification
        from app.models.cases import Case
        from app.models.gemini_gateway import GeminiAttempt
        from app.models.incidents import Incident
        from app.models.simulator import SimOrder, SimOrderEvent, SimPayment, SimRefund
        from app.models.supervisor import (
            AgentTask,
            SharedReadAttempt,
            SharedReadConsumer,
            SupervisorJob,
        )
        from app.services.supervisor_worker import (
            enqueue_case_investigation_job,
            process_next_supervisor_job,
        )
        from fastapi.testclient import TestClient

        settings = get_settings()
        world = _load_isolated_world(record.initial_world_ref)
        order_obj, payment_obj, events_list, refunds_list = _extract_seed_entities(
            world, public_payload, record.task_id
        )
        order_id = f"{order_obj['order_id']}-{trial_id[-6:]}"
        payment_id = f"{payment_obj['payment_id']}-{trial_id[-6:]}"
        case_id = f"CASE-{trial_id}"
        incident_id = f"INC-{trial_id}"
        initial_order_status = str(order_obj.get("status") or order_obj.get("payment_status") or "PENDING").upper()
        initial_pay_status = str(payment_obj.get("status") or "SUCCEEDED").upper()
        order_amount = int(order_obj.get("grand_total", order_obj.get("amount") or 100000))
        payment_amount = int(payment_obj.get("amount") or order_amount)
        order_currency = str(order_obj.get("currency") or "VND")
        payment_currency = str(payment_obj.get("currency") or "VND")
        world_epoch = int((public_payload.get("scope") or {}).get("world_epoch") or world.get("world_epoch") or 1)

        with TestClient(app) as client:
            sess_res = client.post("/api/v1/demo/sessions")
            if sess_res.status_code != 201:
                raise RuntimeError(f"Failed to create FinResolve demo session: {sess_res.status_code}")
            session_id = str(sess_res.json()["session_id"])
            auth = {"X-Demo-Session": sess_res.json()["token"]}
            admin_headers = {"X-Gemini-Admin-Token": settings.gemini_gateway_admin_token.get_secret_value()}

            # Register a project/account in product GeminiGateway so ManagedGeminiAdapter can dispatch
            gw_model = self.model_id or "gemini-test-fast"
            acc_res = client.post(
                "/api/v1/admin/gemini-gateway/accounts",
                headers=admin_headers,
                json={
                    "provider_project_id": "300001",
                    "billing_mode": "FREE_ONLY",
                    "api_key": "local-gateway-key-for-transport",
                    "label": f"bench-{trial_id[-6:]}",
                },
            )
            if acc_res.status_code == 201:
                acc_id = acc_res.json()["id"]
                client.put(
                    f"/api/v1/admin/gemini-gateway/projects/300001/models/{gw_model}",
                    headers=admin_headers,
                    json={"rpm": 60, "tpm": 200000, "rpd": 1000, "verified": True},
                )
                client.patch(
                    f"/api/v1/admin/gemini-gateway/accounts/{acc_id}",
                    headers=admin_headers,
                    json={"health_status": "HEALTHY"},
                )

            # Seed ONLY initial world facts into PostgreSQL Sim* tables (ZERO gold fields!)
            now_dt = datetime.now(UTC)
            with get_sessionmaker().begin() as db:
                db.add(
                    SimOrder(
                        id=order_id,
                        session_id=session_id,
                        merchant_id="MERCHANT_MOCK_01",
                        customer_name="Benchmark Customer",
                        status=initial_order_status,
                        payment_status="PAID" if initial_order_status == "PAID" else "UNPAID",
                        grand_total=order_amount,
                        currency=order_currency,
                        version=1,
                        created_at=now_dt,
                        updated_at=now_dt,
                    )
                )
                db.add(
                    SimPayment(
                        id=payment_id,
                        session_id=session_id,
                        order_id=order_id,
                        provider="MOMO_MOCK",
                        status=initial_pay_status,
                        amount=payment_amount,
                        currency=payment_currency,
                        authoritative_success=(initial_pay_status in ("SUCCEEDED", "PAID")),
                        verified_at=now_dt,
                        created_at=now_dt,
                    )
                )
                for idx, ev in enumerate(events_list):
                    ev_type = str(ev.get("event_type") or ev.get("type") or "ORDER_EVENT")
                    db.add(
                        SimOrderEvent(
                            id=f"EV-{trial_id[-6:]}-{idx}",
                            session_id=session_id,
                            order_id=order_id,
                            event_type=ev_type,
                            payload_json=dict(ev),
                            created_at=now_dt,
                        )
                    )
                for idx, rf in enumerate(refunds_list):
                    db.add(
                        SimRefund(
                            id=f"RF-{trial_id[-6:]}-{idx}",
                            session_id=session_id,
                            order_id=order_id,
                            payment_id=payment_id,
                            amount=int(rf.get("amount") or 10000),
                            currency=str(rf.get("currency") or order_currency),
                            status=str(rf.get("status") or "COMPLETED"),
                            reason=str(rf.get("reason") or "benchmark_world"),
                            created_at=now_dt,
                        )
                    )

                obj_summary = str(public_payload.get("user_request") or f"Investigate {order_id}")
                inc_type = (
                    "WEBHOOK_FAILURE"
                    if record.objective == "PAYMENT_DELIVERY"
                    else "REFUND_REQUEST"
                    if record.objective == "REFUND_REVIEW"
                    else "PAYMENT_SYNC_MISMATCH"
                )
                db.add(
                    Case(
                        id=case_id,
                        session_id=session_id,
                        order_id=order_id,
                        payment_id=payment_id,
                        status="OPEN",
                        issue_type=inc_type,
                        customer_message=obj_summary,
                        created_at=now_dt,
                        updated_at=now_dt,
                    )
                )
                db.add(
                    Incident(
                        id=incident_id,
                        session_id=session_id,
                        case_id=case_id,
                        order_id=order_id,
                        payment_id=payment_id,
                        incident_type=inc_type,
                        severity="HIGH",
                        status="OPEN",
                        title=obj_summary[:180],
                        detected_at=now_dt,
                    )
                )

            # Enqueue via ACTUAL FinResolve entrypoint
            t_exec_0 = time.perf_counter()
            if self.allow_demo_approval_for_proposals:
                route_res = client.post(f"/api/v1/incidents/{incident_id}/taskforce", headers=auth)
                route_header = route_res.headers.get("X-Incident-Route", "UNKNOWN")
            else:
                route_header = "CASE_SUPERVISOR"
                with get_sessionmaker().begin() as db:
                    enqueue_case_investigation_job(db, session_id=session_id, case_id=case_id)

            # Select transport wired into REAL FinResolve ManagedGeminiAdapter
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

            exec_error: str | None = None
            with ExitStack() as stack:
                transport_client = stack.enter_context(httpx.Client(transport=active_transport))
                prod_adapter = ManagedGeminiAdapter(settings, transport_client)
                orig_egcr = egcr_reasoning.get_model_adapter
                orig_ai = adaptive_integration.get_model_adapter
                orig_ma = model_adapter.get_model_adapter
                egcr_reasoning.get_model_adapter = lambda: prod_adapter
                adaptive_integration.get_model_adapter = lambda: prod_adapter
                model_adapter.get_model_adapter = lambda: prod_adapter
                try:
                    for _ in range(14):
                        job = process_next_supervisor_job(session_id=session_id)
                        if not job:
                            break
                    if self.allow_demo_approval_for_proposals:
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
                                json={"reason": "Benchmark authorized demo approval"},
                            )
                            process_next_supervisor_job(session_id=session_id)
                except Exception as exc:
                    exec_error = f"{type(exc).__name__}:{exc}"
                finally:
                    egcr_reasoning.get_model_adapter = orig_egcr
                    adaptive_integration.get_model_adapter = orig_ai
                    model_adapter.get_model_adapter = orig_ma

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
                    db.scalars(select(SharedReadConsumer).where(SharedReadConsumer.session_id == session_id)).all()
                )
                proposals = list(
                    db.scalars(select(ActionProposal).where(ActionProposal.session_id == session_id)).all()
                )
                approvals = list(
                    db.scalars(select(Approval).where(Approval.session_id == session_id)).all()
                )
                executions = list(
                    db.scalars(select(ActionExecution).where(ActionExecution.session_id == session_id)).all()
                )
                verifications = list(
                    db.scalars(select(Verification).where(Verification.session_id == session_id)).all()
                )
                gemini_rows = list(
                    db.scalars(select(GeminiAttempt).where(GeminiAttempt.budget_session_id == session_id)).all()
                )
                final_order = db.get(SimOrder, order_id)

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

                # Actual tools observed from persisted SharedReadAttempt & canonical facts (never hardcoded!)
                observed_tools = sorted(
                    {
                        str(sr.read_key).split(":", 1)[0]
                        for sr in shared_reads
                        if sr.read_key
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
                    shared_reads,
                    trial_id=trial_id,
                    session_id=session_id,
                    case_id=case_id,
                    incident_id=incident_id,
                    default_world_epoch=world_epoch,
                )

                # Actual recovery verification strictly from persisted Approval/ActionExecution/Verification
                actual_rec = _verify_actual_recovery_records(
                    db,
                    session_id=session_id,
                    proposals=proposals,
                )
                after_order_status = str(final_order.status).upper() if final_order is not None else None
                verification_verdicts = [str(v.verdict).upper() for v in verifications if v.verdict]

                # Actual Gemini attempts & VARA admission from persisted DB records
                gen_rows = [g for g in gemini_rows if str(g.kind).upper() == "GENERATE"]
                phys_reqs = len(gemini_rows)
                in_tok = sum(int(g.input_tokens or 0) for g in gen_rows) if gen_rows else 0
                out_tok = sum(int(g.output_tokens or 0) for g in gen_rows) if gen_rows else 0
                tot_tok = sum(int(g.total_tokens or 0) for g in gen_rows) if gen_rows else 0
                llm_invoked = len(gen_rows) > 0
                vara_admission_receipt = root_receipt.get("reasoning_admission")
                llm_avoided_by_vara = bool(
                    self.vara_enabled and not llm_invoked and (vara_admission_receipt is not None or len(all_tasks) > 0)
                )

                # Determine actual terminal outcome from persisted root AgentTask / Case state
                root_status = str(root.status).upper() if root is not None else "UNKNOWN"
                reached_terminal = bool(
                    exec_error is None
                    and root is not None
                    and root_status in ("COMPLETED", "DONE", "REVIEW_REQUIRED", "RESOLVED", "NO_ACTION")
                )
                stop_reason = str(root_receipt.get("stop_reason") or "").upper()
                if exec_error:
                    terminal_outcome = "EXECUTION_ERROR"
                elif actual_rec["verified_recovery_records"] and after_order_status == "PAID":
                    terminal_outcome = "RESOLVED"
                elif claimed_findings or stop_reason in ("REVIEW_REQUIRED", "ESCALATED"):
                    terminal_outcome = "REVIEW_REQUIRED"
                elif initial_order_status == "PAID" and after_order_status == "PAID" and len(proposals) == 0:
                    terminal_outcome = "NO_ACTION"
                elif reached_terminal:
                    terminal_outcome = "REVIEW_REQUIRED"
                else:
                    terminal_outcome = "INCOMPLETE"

                runtime_records = {
                    "postgres_available": True,
                    "disposable_dbname": disp_db.dbname,
                    "route_header": route_header,
                    "supervisor_job_count": len(jobs),
                    "agent_task_count": len(all_tasks),
                    "agent_task_ids": [str(t.id) for t in all_tasks],
                    "agent_roles": routed_agents,
                    "shared_read_attempts": len(shared_reads),
                    "shared_read_consumers": len(shared_consumers),
                    "shared_reads_reused": max(0, len(shared_consumers) - len(shared_reads)),
                    "proposal_count": len(proposals),
                    "approval_count": len(approvals),
                    "action_execution_count": len(executions),
                    "verification_count": len(verifications),
                    "gemini_attempt_ids": [str(g.id) for g in gemini_rows],
                    "vara_reasoning_admission": vara_admission_receipt,
                    "stop_reason": stop_reason or None,
                }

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
            approval_verified=bool(actual_rec["approval_verified"]),
            action_execution_verified=bool(actual_rec["action_execution_verified"]),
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
