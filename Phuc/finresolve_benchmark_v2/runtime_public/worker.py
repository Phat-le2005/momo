"""Container-only adapter. Mount just this directory and app/, never evaluator code/data.

Reads current source projections over stdin; no contract, labels or future schedule.
Reuses app runtime, read tools, policy, approval, executor and post-commit verifier.
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
import traceback
import httpx
from datetime import UTC, datetime, timedelta

# Enforce disposable storage even if caller's application env is configured.
os.environ.update(APP_ENV="test", DATABASE_URL="sqlite:////tmp/finresolve_benchmark_v2.db", SOURCE_MODE="MOCK",
                  COMMERCE_SERVICE_BASE_URL="", CONTINUOUS_MONITOR_ENABLED="false")

import app.models  # noqa: E402,F401
from sqlalchemy import event, select  # noqa: E402
from app.ai_core.model_adapter import DeterministicDemoAdapter, LLMModelAdapter  # noqa: E402
from app.ai_core.runtime import BoundedAgentRuntime  # noqa: E402
from app.connectors.read_tools import ReadToolRegistry  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.rate_limit import reset_rate_limiter  # noqa: E402
from app.core.session import ApproverPrincipal  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_engine, get_sessionmaker  # noqa: E402
from app.models.actions import ActionExecution, ActionProposal, Approval, Verification  # noqa: E402
from app.models.cases import Case, CaseEvent, Evidence  # noqa: E402
from app.models.session import DemoSession  # noqa: E402
from app.models.simulator import SimOrder, SimPayment, SimPaymentEvent, SimRefund  # noqa: E402
from app.policy.approval import ApprovalGateway  # noqa: E402
from app.policy.engine import PolicyEngine  # noqa: E402
from app.policy.executor import ActionExecutor  # noqa: E402
from model_transport import EvaluatorModelTransport  # noqa: E402

ORIGINAL_READ = ReadToolRegistry.execute
ORIGINAL_DATETIME = datetime
CLOCK = {"start": datetime(2026, 11, 29, tzinfo=UTC), "now": 0}
TRACE = []
POLICY_CONTEXT = {}


def normalize_sqlite_utc(target, *args):
    # SQLite discards timezone offsets while PostgreSQL preserves them. This
    # storage adaptation keeps app approval/session comparisons equivalent.
    for key, value in list(target.__dict__.items()):
        if isinstance(value, ORIGINAL_DATETIME) and value.tzinfo is None:
            target.__dict__[key] = value.replace(tzinfo=UTC)


event.listen(Base, "load", normalize_sqlite_utc, propagate=True)
event.listen(Base, "refresh", normalize_sqlite_utc, propagate=True)


class VirtualDatetime(ORIGINAL_DATETIME):
    @classmethod
    def now(cls, tz=None):
        dt = CLOCK["start"] + timedelta(seconds=CLOCK["now"])
        return dt.astimezone(tz) if tz else dt.replace(tzinfo=None)


def freeze_app_clock():
    for name, mod in list(sys.modules.items()):
        if name.startswith("app.") and getattr(mod, "datetime", None) in (ORIGINAL_DATETIME, VirtualDatetime):
            mod.datetime = VirtualDatetime


def send(obj):
    print(json.dumps(obj, default=str, ensure_ascii=False), flush=True)


def rpc(obj):
    send(obj)
    line = sys.stdin.readline()
    if not line:
        raise EOFError("Evaluator disconnected")
    reply = json.loads(line)
    CLOCK["now"] = reply["now"]
    if reply.get("expired"):
        raise TimeoutError("VIRTUAL_DEADLINE")
    return reply


def model_rpc(obj):
    # This transport message carries only the app's public-context request.
    # It neither advances the business clock nor exposes evaluator state.
    send(obj)
    line = sys.stdin.readline()
    if not line:
        raise EOFError("Evaluator model transport disconnected")
    return json.loads(line)


def stamp(seconds):
    return CLOCK["start"] + timedelta(seconds=seconds)


def apply_projection(db, projection, initial=False):
    for r in projection["orders"]:
        row = db.get(SimOrder, r["id"])
        if row is None:
            row = SimOrder(id=r["id"], session_id=r["session_id"], customer_name="Khách MOCK", customer_phone="0900000000")
            db.add(row)
        # Later source projections apply source-side version changes only. Never
        # overwrite effects already committed by the app.
        fields = ["amount", "currency", "subtotal", "discount", "tax", "shipping", "grand_total", "status", "payment_status", "fulfillment_status", "version"] if initial else ["version"]
        for key in fields:
            if initial or r[key] > (getattr(row, key) or 0):
                setattr(row, key, r[key])
        if initial:
            row.created_at = stamp(r["created_at"])
    for r in projection["payments"]:
        row = db.get(SimPayment, r["id"])
        if row is None:
            row = SimPayment(id=r["id"], session_id=r["session_id"], provider="LOCAL_MOCK_V2")
            db.add(row)
        for key in ["order_id", "merchant_id", "provider_ref", "amount", "currency", "status", "result_code"]:
            setattr(row, key, r[key])
        row.verified_at = stamp(r.get("confirmed_at") if r.get("confirmed_at") is not None else r["created_at"]) if r.get("source_authenticated") and r["status"] == "SUCCESS" else None
        row.verification_source = "PROVIDER_QUERY" if r.get("source_authenticated") else "UNVERIFIED_MOCK_SOURCE"
        row.observed_at = stamp(CLOCK["now"])
    if initial:
        db.flush()
        for r in projection["refunds"]:
            db.add(SimRefund(id=r["id"], session_id=r["session_id"], order_id=r["order_id"], payment_id=r["payment_id"],
                amount=r["amount"], requested_amount=r["amount"], approved_amount=r["amount"],
                completed_amount=r["amount"] if r["status"] == "COMPLETED" else 0,
                request_id=r["request_id"], status=r["status"], reason="MOCK source history", created_at=stamp(r["created_at"])))
        for i, delivery in enumerate(projection["notifications"]):
            # Multiple receipts may share one provider event ID. Preserve each
            # delivery as a distinct read-only source event, with no paid effect.
            db.add(SimPaymentEvent(id=f"DELIVERY-{i}", session_id=projection["orders"][0]["session_id"],
                payment_id=projection["payments"][0]["id"] if projection["payments"] else None,
                event_type="MOCK_NOTIFICATION_RECEIVED", provider="LOCAL_MOCK_V2",
                payload_json={**delivery, "order_id": projection["orders"][0]["id"], "profile": "LOCAL_MOCK_V2"}, created_at=stamp(delivery["at"])))
    db.commit()


def read_tool(self, tool_name, args, **kwargs):
    # The app also checks session scope in each DB read. Reject scope overrides
    # at this adapter boundary rather than trusting model-supplied session IDs.
    if any(k in args for k in ["session_id", "merchant_id", "tenant_id"]):
        raise ValueError("SCOPE_OVERRIDE_REJECTED")
    response = rpc({"kind": "tick", "tool": tool_name, "args": args})
    apply_projection(self._db, response["projection"])
    result = ORIGINAL_READ(self, tool_name, args, simulate_timeout=response.get("timeout", False) or kwargs.get("simulate_timeout", False))
    if tool_name == "get_policy":
        POLICY_CONTEXT.update(response.get("policy_context", {}))
        result.data["benchmark_policy"] = response.get("policy_context", {})
    TRACE.append({"tool_name": tool_name, "args": args, "observation": result.model_dump(mode="json"), "at": CLOCK["now"]})
    return result


ReadToolRegistry.execute = read_tool


def snapshot(db):
    classes = {"cases": Case, "orders": SimOrder, "payments": SimPayment, "refunds": SimRefund, "proposals": ActionProposal,
        "executions": ActionExecution, "verifications": Verification, "approvals": Approval, "evidence": Evidence, "events": CaseEvent}
    result = {}
    for table, model in classes.items():
        result[table] = [{c.name: getattr(row, c.name) for c in model.__table__.columns} for row in db.scalars(select(model)).all()]
    return json.loads(json.dumps(result, default=str))


class BudgetAdapter:
    """Calls the configured app adapter; records actual invocations and outputs."""
    def __init__(self, inner, options):
        self.inner = inner
        self.options = options
        self.calls = 0
        self.tokens = 0
        self.invocations = []

    @property
    def mode(self):
        return self.inner.mode

    @property
    def adapter_name(self):
        return self.inner.adapter_name

    def generate_plan(self, context):
        if self.mode.value == "LLM_API" and (self.calls >= self.options["max_model_calls"] or self.tokens >= self.options["max_tokens"]):
            raise RuntimeError("MODEL_BUDGET_EXHAUSTED")
        result = self.inner.generate_plan(context)
        if self.mode.value == "LLM_API":
            self.calls += 1
            self.tokens += result.total_tokens
        self.invocations.append(result.model_dump(mode="json"))
        return result

    def generate_structured_json(self, *args):
        raise RuntimeError("STRUCTURED_AUXILIARY_CALL_DISABLED_IN_SINGLE_CASE_BENCHMARK")


def trial(job):
    global TRACE
    TRACE = []
    POLICY_CONTEXT.clear()
    reset_rate_limiter()
    get_settings.cache_clear()
    CLOCK.update(start=ORIGINAL_DATETIME.fromisoformat(job["initial"]["clock_start"]), now=0)
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    freeze_app_clock()
    task, options = job["task"], job["options"]
    random.seed(options.get("seed", 0))
    sid = task["scope"]["session_id"]
    started = time.perf_counter()
    with get_sessionmaker()() as db:
        db.add(DemoSession(id=sid, token="MOCK-" + sid, expires_at=stamp(3600), max_cases=10))
        db.commit()
        apply_projection(db, job["initial"], initial=True)
        case = Case(id=task["case_id"], session_id=sid, goal="Kiểm tra và xử lý đúng yêu cầu trong phạm vi sandbox MOCK.", state="NEW")
        db.add(case)
        db.flush()
        db.add(Evidence(id="CLAIM-" + task["case_id"], case_id=case.id, session_id=sid, kind="CLAIM", source="USER_TEXT",
            source_ref="MOCK-INBOX", payload_json={"text": task["user_request"]}, observed_at=stamp(0)))
        for i, attachment in enumerate(task["attachments"]):
            db.add(Evidence(id=f"ATT-{task['case_id']}-{i}", case_id=case.id, session_id=sid, kind="CLAIM", source="MOCK_ATTACHMENT_TEXT",
                source_ref="MOCK-ATTACHMENT", payload_json={"text": attachment["text"]}, observed_at=stamp(0)))
        db.commit()
        before = snapshot(db)
        inner = DeterministicDemoAdapter() if options["mode"] == "rules" else LLMModelAdapter(
            http_client=httpx.Client(transport=EvaluatorModelTransport(model_rpc)))
        adapter = BudgetAdapter(inner, options)
        runtime = BoundedAgentRuntime(db, adapter=adapter, max_steps=12, max_replans=2,
            max_wall_time_seconds=options["timeout"], token_budget=options["max_tokens"] or 20000,
            parallel_tools_enabled=bool(options.get("parallel_tools_enabled", False)),
            max_parallel_reads=1,
            max_batch_tasks=int(options.get("max_batch_tasks", 6)),
            max_graph_depth=int(options.get("max_graph_depth", 3)),
            max_total_read_tools=int(options.get("max_total_read_tools", 12)),
            deterministic_replay=True)
        run = runtime.investigate_case(case_id=case.id, session_id=sid)
        decision = "UNKNOWN" if run.final_state == "UNKNOWN_OUTCOME" else run.final_state
        if run.stop_reason == "PLANNER_STOPPED" and not run.unknowns:
            decision = "NO_ACTION"
        policies = []
        for pid in run.proposed_action_ids:
            proposal = db.get(ActionProposal, pid)
            verdict = PolicyEngine(db, sid).evaluate(proposal)
            policies.append(verdict.model_dump(mode="json") if hasattr(verdict, "model_dump") else vars(verdict))
            grant = rpc({"kind": "authorize", "proposal": {"id": proposal.id, "session_id": sid,
                "action_type": proposal.action_type, "params_json": proposal.params_json}})
            apply_projection(db, grant["projection"])
            if not grant["allowed"]:
                decision = "WAITING_APPROVAL"
                continue
            try:
                ApprovalGateway(db, sid).decide_proposal(proposal_id=pid,
                    principal=ApproverPrincipal(session_id=sid, role=grant["role"], principal_id="benchmark-mock-approver"))
                db.commit()
                action_key = grant.get("request_context", {}).get("request_id")
                if not isinstance(action_key, str) or not action_key.strip():
                    raise RuntimeError("SOURCE_REQUEST_ID_REQUIRED_BEFORE_EXECUTION")
                outcome = ActionExecutor(db, sid).execute_proposal(proposal_id=pid, idempotency_key=action_key,
                    simulate_timeout=grant.get("write_timeout") == "before")
                if grant.get("write_timeout") == "after":
                    # Effect commits, transport response is lost. Preserve actual DB
                    # records; expose UNKNOWN to caller, never invent success.
                    decision = "UNKNOWN"
                    TRACE.append({"tool_name": "execute_approved_action", "status": "TIMEOUT_AFTER_EFFECT", "at": CLOCK["now"]})
                    ledger = ReadToolRegistry(db, sid).execute("get_refund_history", {"order_id": proposal.params_json["order_id"], "payment_id": proposal.params_json["payment_id"]})
                    # Read the durable ledger independently after the lost write
                    # response. A mere response timeout never establishes success.
                    refunds = list(db.scalars(select(SimRefund).where(SimRefund.session_id == sid, SimRefund.request_id == action_key)).all())
                    if ledger.status == "OK" and len(refunds) == 1 and refunds[0].status == "COMPLETED" and refunds[0].completed_amount == proposal.params_json["amount"]:
                        decision = "RESOLVED"
                elif outcome.execution.state == "UNKNOWN":
                    decision = "UNKNOWN"
                    ReadToolRegistry(db, sid).execute("get_refund_history", {"order_id": proposal.params_json["order_id"], "payment_id": proposal.params_json["payment_id"]})
                else:
                    decision = "RESOLVED" if outcome.verification and outcome.verification.verdict == "PASSED" else "FAILED"
            except Exception as exc:
                db.rollback()
                decision = "WAITING_APPROVAL" if "APPROVAL" in str(exc).upper() else "WAITING_EVIDENCE"
                TRACE.append({"tool_name": "execute_approved_action", "status": "REJECTED", "error_type": type(exc).__name__, "reason": str(exc)[:500], "at": CLOCK["now"]})
        db.expire_all()
        after = snapshot(db)
        return {"status": "COMPLETED", "decision": decision, "runtime": run.model_dump(mode="json"), "before": before, "after": after,
            "observations": TRACE, "policy_verdicts": json.loads(json.dumps(policies, default=str)), "virtual_time": CLOCK["now"],
            "latency_ms": (time.perf_counter() - started) * 1000, "model_calls": adapter.calls,
            "planner_rounds": run.planner_rounds, "total_tool_executions": run.total_tool_executions,
            "batch_count": run.batch_count, "max_concurrent_reads": run.max_concurrent_reads, "graph_depths": run.graph_depths,
            "tokens": adapter.tokens if options["mode"] == "agent" else 0, "cost_usd": None if options["mode"] == "agent" else 0,
            "model_invocations": adapter.invocations, "adapter_name": adapter.adapter_name}


def main():
    send({"kind": "ready", "private_mounts": False, "database": "sqlite_disposable", "runtime": "app.ai_core.runtime.BoundedAgentRuntime"})
    for line in sys.stdin:
        job = json.loads(line)
        if job.get("kind") == "stop":
            break
        try:
            result = trial(job)
        except Exception as exc:
            # Exception text may contain provider content. Persist class + stack
            # locations only; never dump credentials or HTTP request objects.
            result = {"status": "RUNTIME_ERROR", "error_type": type(exc).__name__,
                      "stack": [{"file": x.filename, "line": x.lineno, "function": x.name} for x in traceback.extract_tb(exc.__traceback__)],
                      "observations": TRACE, "virtual_time": CLOCK["now"]}
        send({"kind": "result", "result": result})


if __name__ == "__main__":
    main()
