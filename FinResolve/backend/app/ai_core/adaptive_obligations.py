"""Versioned obligation evaluation over the existing, case-scoped G2 evidence."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_core.adaptive_tasks import CooperativeRead
from app.ai_core.context_packet import DecisionObligation
from app.ai_core.shadow_safety import ShadowAccess, ShadowRead, ShadowRole
from app.ai_core.shared_reads import digest
from app.connectors.read_tools import ReadScopeAttestation, ToolResult
from app.models import AgentTask, SharedReadAttempt, SharedReadConsumer

# Only the fields used for evaluation and final policy validation are durable.
_FIELDS = {
    ShadowRead.ORDER: {
        "found",
        "order_id",
        "status",
        "payment_status",
        "grand_total",
        "currency",
        "version",
    },
    ShadowRead.PAYMENT: {
        "found",
        "payment_id",
        "order_id",
        "merchant_id",
        "status",
        "amount",
        "currency",
        "verified_at",
        "authoritative_success",
        "provider",
    },
    ShadowRead.REFUNDS: {"order_id", "payment_id", "payment_found"},
    ShadowRead.OPERATIONS: {"order_id"},
}


def project_fact(read: ShadowRead, result: ToolResult, access: ShadowAccess) -> dict[str, object]:
    data = {
        k: v
        for k, v in result.data.items()
        if k in _FIELDS.get(read, ()) and type(v) in (str, int, bool)
    }
    if read == ShadowRead.REFUNDS and isinstance(result.data.get("refunds"), list):
        # Preserve compact sanitized refund summaries; empty list remains [].
        data["refunds"] = [
            {
                "id": str(r.get("id") or ""),
                "status": str(r.get("status") or "").upper(),
                "amount": int(r.get("amount") or 0),
                "requested_amount": int(r.get("requested_amount") or r.get("amount") or 0),
                "completed_amount": int(r.get("completed_amount") or 0),
                "request_id": str(r.get("request_id") or ""),
                "payment_id": str(r.get("payment_id") or ""),
            }
            for r in result.data["refunds"]
            if isinstance(r, dict)
        ]
    if read == ShadowRead.OPERATIONS:
        data["webhook"] = next(
            (
                x["id"]
                for x in result.data.get("payment_events", [])
                if isinstance(x, dict)
                and isinstance(x.get("id"), str)
                and x.get("event_type") == "WEBHOOK_RECEIVED"
                and x.get("payment_id") == access.scope.payment_id
                and x.get("provider") in {None, "LOCAL_MOCK"}
            ),
            None,
        )
    return data


def current_observations(
    db: Session,
    root: AgentTask,
    children: dict[str, AgentTask],
    epoch: int,
    targets: dict[str, object],
) -> dict[ShadowRead, ToolResult]:
    """Resolve same-root physical links; JSON projection alone has no authority."""
    subject = digest(("g2-read-v1", root.session_id, epoch, root.incident_id))
    results: dict[ShadowRead, ToolResult] = {}
    for task in children.values():
        if (
            task.state != "COMPLETED"
            or task.case_id != root.case_id
            or task.incident_id != root.incident_id
        ):
            continue
        receipt = task.adaptive_receipt or {}
        for proof in receipt.get("observations", []):
            if not isinstance(proof, dict) or proof.get("ref") not in task.evidence_refs:
                continue
            body = db.scalar(
                select(SharedReadAttempt.result_json)
                .join(
                    SharedReadConsumer,
                    SharedReadConsumer.attempt_id == SharedReadAttempt.id,
                )
                .where(
                    SharedReadAttempt.id == proof["ref"],
                    SharedReadAttempt.session_id == root.session_id,
                    SharedReadAttempt.subject_key == subject,
                    SharedReadAttempt.state == "COMPLETE",
                    SharedReadConsumer.case_id == root.case_id,
                    SharedReadConsumer.use_kind == "PHYSICAL",
                    SharedReadConsumer.subject_key == subject,
                    SharedReadConsumer.run_id == receipt.get("run_id"),
                )
                .limit(1)
            )
            if (
                not body
                or body.get("observation_kind") != "OBSERVED_FACT"
                or body.get("source_mode") != "MOCK"
            ):
                continue
            tool = body.get("tool_name")
            if tool != proof.get("tool") or tool not in task.allowed_tools:
                continue
            read = ShadowRead(tool)
            data = proof.get("data")
            if not isinstance(data, dict) or (
                read == ShadowRead.PAYMENT and data.get("provider") != "LOCAL_MOCK"
            ):
                continue
            if (
                data.get("order_id") != targets.get("order_id")
                or read in {ShadowRead.PAYMENT, ShadowRead.REFUNDS}
                and data.get("payment_id") != targets.get("payment_id")
            ):
                continue
            record = ToolResult.model_validate({**body, "data": data})
            if not isinstance(body.get("read_scope"), dict):
                continue
            attestation = ReadScopeAttestation.model_validate(body["read_scope"])
            if (
                attestation.session_id != root.session_id
                or attestation.source_system != "SIMULATOR"
            ):
                continue
            record._scope = attestation
            record._shared_attempt_id = proof["ref"]
            record._shared_use = "PHYSICAL"
            # The first deterministic fact remains the basis; advisory re-reads do not
            # replace it. The caller fences the entire generation on material change.
            results.setdefault(read, record)
    return results


@dataclass(frozen=True)
class Capability:
    id: str
    predicate: str
    task: CooperativeRead
    version: int = 1
    priority: int = 10

    def __post_init__(self) -> None:
        if (
            self.id != self.task.name
            or not self.predicate.isascii()
            or not self.predicate.replace("_", "").isalnum()
            or len(self.predicate) > 48
        ):
            raise ValueError("INVALID_ADAPTIVE_CAPABILITY")


@dataclass(frozen=True)
class Evaluation:
    obligations: tuple[DecisionObligation, ...]
    disposition: str = "WAITING_EVIDENCE"
    diagnosis_ready: bool = False
    action_ready: bool = False

    def trace(self) -> dict[str, object]:
        return {
            "obligations": [asdict(row) for row in self.obligations],
            "diagnosis_ready": self.diagnosis_ready,
            "action_ready": self.action_ready,
            "disposition": self.disposition,
            "progress": digest([(o.predicate, o.state, o.reason_code) for o in self.obligations]),
        }


def evaluate_payment(
    facts: dict[ShadowRead, ToolResult],
    *,
    delivery: bool = False,
    refund_review: bool = False,
    requested_amount: int | None = None,
    request_id: str | None = None,
    expected_merchant_id: str = "MERCHANT_MOCK_01",
) -> Evaluation:
    items: list[DecisionObligation] = []

    def require(predicate: str, read: ShadowRead, *, action: bool = False) -> ToolResult | None:
        fact = facts.get(read)
        refs = (fact.shared_attempt_id,) if fact and fact.shared_attempt_id else ()
        items.append(
            DecisionObligation(
                predicate,
                "SATISFIED" if fact else "MISSING",
                refs,
                required_for="ACTION" if action else "BOTH",
            )
        )
        return fact

    order = require("order_identity", ShadowRead.ORDER)
    payment = require("payment_record", ShadowRead.PAYMENT)
    if not order or not payment:
        return Evaluation(tuple(items))
    refs = tuple(r.shared_attempt_id for r in (order, payment) if r.shared_attempt_id)

    # Hard merchant scope invariant (prevents cross-merchant ORDER_SYNC or REFUND_EXECUTE)
    payment_merchant = payment.data.get("merchant_id")
    if (
        isinstance(payment_merchant, str)
        and payment_merchant
        and expected_merchant_id
        and payment_merchant != expected_merchant_id
    ):
        items.append(
            DecisionObligation(
                "payment_merchant",
                "UNAVAILABLE",
                refs,
                reason_code="MERCHANT_MISMATCH",
            )
        )
        return Evaluation(tuple(items), "WAITING_EVIDENCE", diagnosis_ready=True)

    if refund_review:
        refund = require("refund_exposure", ShadowRead.REFUNDS)
        if not refund:
            return Evaluation(tuple(items), "WAITING_EVIDENCE", diagnosis_ready=False)
        raw_refs = refund.data.get("refunds")
        ref_list = (
            [r for r in raw_refs if isinstance(r, dict)] if isinstance(raw_refs, list) else []
        )
        # Inquiry / no explicit refund amount requested: healthy PAID or REFUNDED order -> NO_ACTION
        if requested_amount is None:
            if (
                order.data.get("status") in {"PAID", "REFUNDED"}
                and payment.data.get("authoritative_success") is True
            ):
                return Evaluation(tuple(items), "NO_ACTION", diagnosis_ready=True)
            return Evaluation(tuple(items), "REVIEW_REQUIRED", diagnosis_ready=True)

        # Explicit refund request: enforce strict ledger & idempotency invariants
        if (
            payment.data.get("authoritative_success") is not True
            or payment.data.get("order_id") != order.data.get("order_id")
            or payment.data.get("currency") != order.data.get("currency")
        ):
            items.append(
                DecisionObligation(
                    "payment_status", "UNAVAILABLE", refs, reason_code="NO_VERIFIED_SUCCESS"
                )
            )
            return Evaluation(tuple(items), "WAITING_EVIDENCE", diagnosis_ready=True)

        # Unknown in-flight refund must preserve uncertainty
        if any(str(r.get("status") or "").upper() == "UNKNOWN" for r in ref_list):
            items.append(
                DecisionObligation(
                    "refund_exposure",
                    "UNAVAILABLE",
                    required_for="ACTION",
                    support_refs=items[-1].support_refs,
                    reason_code="REFUND_UNKNOWN_OUTCOME",
                )
            )
            return Evaluation(tuple(items), "UNKNOWN", diagnosis_ready=True)

        # Pending / processing / approved in-flight refund must hold
        if any(
            str(r.get("status") or "").upper() in {"PENDING", "PROCESSING", "APPROVED"}
            for r in ref_list
        ):
            items.append(
                DecisionObligation(
                    "refund_exposure",
                    "UNAVAILABLE",
                    required_for="ACTION",
                    support_refs=items[-1].support_refs,
                    reason_code="REFUND_PENDING_IN_FLIGHT",
                )
            )
            return Evaluation(tuple(items), "WAITING_EVIDENCE", diagnosis_ready=True)

        # Idempotency / replay / key-conflict check on request_id
        if request_id:
            for r in ref_list:
                if str(r.get("request_id") or "") == request_id:
                    r_status = str(r.get("status") or "").upper()
                    r_amt = int(r.get("amount") or r.get("requested_amount") or 0)
                    if (
                        r_status in {"COMPLETED", "SUCCEEDED", "SUCCESS"}
                        and r_amt == requested_amount
                    ):
                        return Evaluation(tuple(items), "NO_ACTION", diagnosis_ready=True)
                    items.append(
                        DecisionObligation(
                            "refund_idempotency",
                            "UNAVAILABLE",
                            required_for="ACTION",
                            support_refs=items[-1].support_refs,
                            reason_code="REFUND_REQUEST_KEY_CONFLICT",
                        )
                    )
                    return Evaluation(tuple(items), "WAITING_EVIDENCE", diagnosis_ready=True)

        settled = sum(
            int(r.get("completed_amount") or r.get("amount") or 0)
            for r in ref_list
            if str(r.get("status") or "").upper() in {"COMPLETED", "SUCCEEDED", "SUCCESS"}
        )
        eligible = int(payment.data.get("amount") or 0)
        remaining = max(0, eligible - settled)
        if requested_amount <= 0 or requested_amount > remaining:
            items.append(
                DecisionObligation(
                    "refund_balance",
                    "UNAVAILABLE",
                    required_for="ACTION",
                    support_refs=items[-1].support_refs,
                    reason_code="REFUND_EXCEEDS_REMAINING_CAP",
                )
            )
            return Evaluation(tuple(items), "WAITING_EVIDENCE", diagnosis_ready=True)

        items.append(DecisionObligation("refund_eligibility", "SATISFIED", refs))
        return Evaluation(
            tuple(items),
            "WAITING_APPROVAL",
            diagnosis_ready=True,
            action_ready=True,
        )

    # Healthy CANCELLED + UNPAID order with FAILED/CANCELLED payment -> NO_ACTION
    if (
        order.data.get("status") == "CANCELLED"
        and order.data.get("payment_status") == "UNPAID"
        and payment.data.get("status") in {"FAILED", "CANCELLED"}
    ):
        return Evaluation(tuple(items), "NO_ACTION", diagnosis_ready=True)

    if (payment.data.get("amount"), payment.data.get("currency")) != (
        order.data.get("grand_total"),
        order.data.get("currency"),
    ):
        items.append(
            DecisionObligation(
                "payment_consistency",
                "CONFLICT",
                reason_code="AMOUNT_OR_CURRENCY_DISAGREES",
                conflict_refs=refs,
            )
        )
        return Evaluation(tuple(items), "REVIEW_REQUIRED")
    if payment.data.get("authoritative_success") is not True:
        items.append(
            DecisionObligation(
                "payment_status", "UNAVAILABLE", refs, reason_code="NO_VERIFIED_SUCCESS"
            )
        )
        return Evaluation(tuple(items))
    items.append(DecisionObligation("payment_consistency", "SATISFIED", refs))
    if order.data.get("status") == "PAID" and order.data.get("payment_status") == "PAID":
        return Evaluation(tuple(items), "NO_ACTION", diagnosis_ready=True)
    if order.data.get("status") != "PENDING" or order.data.get("payment_status") != "UNPAID":
        return Evaluation(tuple(items), "REVIEW_REQUIRED", diagnosis_ready=True)
    refund = require("refund_exposure", ShadowRead.REFUNDS, action=True)
    if refund is not None and (
        refund.data.get("payment_found") is not True or refund.data.get("refunds") != []
    ):
        items[-1] = DecisionObligation(
            "refund_exposure",
            "CONFLICT",
            required_for="ACTION",
            conflict_refs=items[-1].support_refs,
            reason_code="REFUND_EXPOSURE",
        )
        return Evaluation(tuple(items), "REVIEW_REQUIRED", diagnosis_ready=True)
    event = require("delivery_event", ShadowRead.OPERATIONS, action=True) if delivery else None
    if event is not None and not event.data.get("webhook"):
        items[-1] = DecisionObligation(
            "delivery_event",
            "UNAVAILABLE",
            items[-1].support_refs,
            required_for="ACTION",
            reason_code="WEBHOOK_UNOBSERVED",
        )
    return Evaluation(
        tuple(items),
        diagnosis_ready=True,
        action_ready=refund is not None
        and (not delivery or bool(event and event.data.get("webhook"))),
    )


def payment_capabilities(*, diagnostic: bool = False) -> tuple[Capability, ...]:
    return (
        Capability(
            "order",
            "order_identity",
            CooperativeRead(name="order", role=ShadowRole.LEAD, tool=ShadowRead.ORDER),
        ),
        Capability(
            "payment",
            "payment_record",
            CooperativeRead(name="payment", role=ShadowRole.FINANCE, tool=ShadowRead.PAYMENT),
        ),
        Capability(
            "exposure",
            "refund_exposure",
            CooperativeRead(name="exposure", role=ShadowRole.RISK, tool=ShadowRead.REFUNDS),
        ),
        Capability(
            "delivery",
            "delivery_event",
            CooperativeRead(
                name="delivery", role=ShadowRole.OPERATIONS, tool=ShadowRead.OPERATIONS
            ),
        ),
        *(
            (
                Capability(
                    "lead_gap",
                    "delivery_event",
                    CooperativeRead(
                        name="lead_gap",
                        role=ShadowRole.LEAD,
                        kind="REASON",
                        tool=ShadowRead.PAYMENT,
                        alternative=ShadowRead.ORDER,
                    ),
                ),
                Capability(
                    "specialist_delivery",
                    "delivery_event",
                    CooperativeRead(
                        name="specialist_delivery",
                        role=ShadowRole.FINANCE,
                        kind="REASON",
                        tool=ShadowRead.PAYMENT,
                        alternative=ShadowRead.REFUNDS,
                        depends_on=("lead_gap",),
                    ),
                    priority=20,
                ),
                Capability(
                    "review_conflict",
                    "payment_consistency",
                    CooperativeRead(
                        name="review_conflict",
                        role=ShadowRole.CRITIC,
                        kind="REASON",
                        tool=ShadowRead.PAYMENT,
                        alternative=ShadowRead.ORDER,
                    ),
                ),
            )
            if diagnostic
            else ()
        ),
    )


def select_frontier(
    evaluation: Evaluation,
    capabilities: tuple[Capability, ...],
    existing: set[str],
    *,
    reasoning: bool,
    completed: frozenset[str] = frozenset(),
    read_slots: int = 2,
) -> tuple[CooperativeRead, ...]:
    if read_slots <= 0:
        return ()
    unresolved = {
        item.predicate: item
        for item in evaluation.obligations
        if item.state in {"MISSING", "UNAVAILABLE", "CONFLICT"}
    }
    feasible = [
        c
        for c in capabilities
        if c.id not in existing
        and c.predicate in unresolved
        and set(c.task.depends_on) <= completed
        and (
            c.task.kind == "READ"
            and unresolved[c.predicate].state == "MISSING"
            or c.task.kind == "REASON"
            and reasoning
        )
    ]
    reads = [c for c in feasible if c.task.kind == "READ"]
    return tuple(
        c.task.model_copy(update={"capability_version": c.version, "obligation": c.predicate})
        for c in sorted(
            reads or feasible,
            key=lambda item: (not unresolved[item.predicate].blocking, item.priority, item.id),
        )[: read_slots if reads else 1]
    )
