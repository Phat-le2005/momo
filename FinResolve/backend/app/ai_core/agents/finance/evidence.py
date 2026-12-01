"""Structured extraction of verified financial facts from AgentRunState observations.

Hard Invariants:
- Ignores `TOOL_ERROR` and `TIMEOUT` records completely (never treats errors as facts).
- Deduplicates refund records by `refund_id` so repeated entries are never double-counted.
- Uses integer minor units (`int`) exclusively for monetary values (never `float`).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from app.ai_core.agents.state import AgentEvidenceKind, AgentRunState


def _to_minor_int(val: Any) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, str) and val.strip().isdigit():
        return int(val.strip())
    return None


@dataclass(frozen=True)
class ExtractedOrderFact:
    order_id: str
    status: str
    payment_status: str | None
    amount_minor: int | None
    currency: str | None
    merchant_id: str | None
    version: int | None
    evidence_id: str
    source: str


@dataclass(frozen=True)
class ExtractedPaymentFact:
    payment_id: str
    order_id: str | None
    status: str
    amount_minor: int | None
    currency: str | None
    merchant_id: str | None
    is_synced_to_order: bool | None
    verified_at: str | None
    evidence_id: str
    source: str
    payment_confirmation: bool | None = None


@dataclass(frozen=True)
class ExtractedRefundFact:
    refund_id: str
    payment_id: str | None
    order_id: str | None
    status: str
    amount_minor: int | None
    currency: str | None
    evidence_id: str
    source: str


@dataclass
class ExtractedFinancialBundle:
    orders: dict[str, ExtractedOrderFact] = field(default_factory=dict)
    payments: dict[str, ExtractedPaymentFact] = field(default_factory=dict)
    refunds: dict[str, ExtractedRefundFact] = field(default_factory=dict)
    payment_candidates: list[ExtractedPaymentFact] = field(default_factory=list)
    ambiguous_candidate_count: int = 0
    policy_refs: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    has_refund_history_observation: bool = False
    has_order_observation: bool = False
    has_payment_observation: bool = False
    payment_conflicts: dict[str, set[str]] = field(default_factory=dict)

    def record_refund(self, fact: ExtractedRefundFact) -> None:
        prior = self.refunds.get(fact.refund_id)
        if prior is None:
            self.refunds[fact.refund_id] = fact
            return
        prior_identity = (prior.order_id, prior.payment_id, prior.currency, prior.amount_minor)
        fact_identity = (fact.order_id, fact.payment_id, fact.currency, fact.amount_minor)
        if prior.status != fact.status or prior_identity != fact_identity:
            # These sources do not supply an authoritative revision for refund rows.
            # Preserve exposure on contradiction until an independent current read.
            amount = (
                max(prior.amount_minor, fact.amount_minor)
                if prior.amount_minor is not None and fact.amount_minor is not None
                else None
            )
            self.refunds[fact.refund_id] = replace(prior, status="UNKNOWN", amount_minor=amount)

    def record_payment(self, fact: ExtractedPaymentFact) -> None:
        prior = self.payments.get(fact.payment_id)
        if prior is None:
            self.payments[fact.payment_id] = fact
            return
        comparable = (
            "order_id",
            "amount_minor",
            "currency",
            "merchant_id",
        )
        identity_conflict = any(
            getattr(prior, key) is not None
            and getattr(fact, key) is not None
            and getattr(prior, key) != getattr(fact, key)
            for key in comparable
        )
        if identity_conflict or (
            prior.payment_confirmation is True
            and fact.payment_confirmation is True
            and prior.status != fact.status
        ):
            self.payment_conflicts.setdefault(fact.payment_id, set()).update(
                (prior.evidence_id, fact.evidence_id)
            )
            return
        if prior.payment_confirmation is not True and fact.payment_confirmation is not False:
            self.payments[fact.payment_id] = fact


def _confirmation(record: dict[str, Any], *, scope_attested: bool) -> bool | None:
    if record.get("credential_scope") == "SHARED_SANDBOX":
        return False
    flag = record.get("authoritative_success")
    if type(flag) is bool:
        return flag
    # Historical offline adapters have descriptive fixtures without this
    # marker. Real registry records require explicit source confirmation.
    return False if scope_attested else None


def extract_financial_bundle(state: AgentRunState) -> ExtractedFinancialBundle:
    """Deterministically parse all valid factual observations in `AgentRunState`."""
    bundle = ExtractedFinancialBundle()

    for obs in state.authoritative_observations:
        if obs.evidence_kind in (AgentEvidenceKind.TOOL_ERROR, AgentEvidenceKind.TIMEOUT):
            continue
        payload = obs.payload_copy()
        if obs.evidence_id not in bundle.evidence_ids:
            bundle.evidence_ids.append(obs.evidence_id)

        if obs.tool_name == "get_policy" or obs.evidence_kind == AgentEvidenceKind.POLICY_REFERENCE:
            lookup = (
                payload.get("policy_lookup")
                if isinstance(payload.get("policy_lookup"), dict)
                else payload
            )
            hits = lookup.get("hits") if isinstance(lookup, dict) else None
            if isinstance(hits, list):
                for h in hits:
                    if isinstance(h, dict) and h.get("ref"):
                        ref = str(h["ref"])
                        if ref not in bundle.policy_refs:
                            bundle.policy_refs.append(ref)
            continue

        if (
            obs.tool_name == "find_payment_candidates"
            and obs.evidence_kind == AgentEvidenceKind.UNKNOWN
        ):
            candidates = payload.get("candidates")
            if isinstance(candidates, list):
                count = len(
                    {
                        row.get("payment_id") or row.get("id")
                        for row in candidates
                        if isinstance(row, dict)
                        and isinstance(row.get("payment_id") or row.get("id"), str)
                    }
                )
                bundle.ambiguous_candidate_count = max(bundle.ambiguous_candidate_count, count)
            continue

        if obs.tool_name == "get_order" and obs.evidence_kind == AgentEvidenceKind.OBSERVED_FACT:
            bundle.has_order_observation = True
            raw_ord_obj = payload.get("order")
            raw_ord: dict[str, Any] = raw_ord_obj if isinstance(raw_ord_obj, dict) else payload
            oid = str(raw_ord.get("order_id") or raw_ord.get("id") or "").strip()
            if oid:
                amt = _to_minor_int(
                    raw_ord.get("grand_total")
                    if raw_ord.get("grand_total") is not None
                    else raw_ord.get("total_vnd", raw_ord.get("amount"))
                )
                bundle.orders[oid] = ExtractedOrderFact(
                    order_id=oid,
                    status=str(raw_ord.get("status") or "UNKNOWN").upper(),
                    payment_status=(
                        str(raw_ord["payment_status"]).upper()
                        if raw_ord.get("payment_status")
                        else None
                    ),
                    amount_minor=amt,
                    currency=str(raw_ord.get("currency") or "VND").upper(),
                    merchant_id=str(raw_ord["merchant_id"]) if raw_ord.get("merchant_id") else None,
                    version=(
                        int(raw_ord["version"])
                        if isinstance(raw_ord.get("version"), int)
                        and not isinstance(raw_ord.get("version"), bool)
                        else obs.data_version
                    ),
                    evidence_id=obs.evidence_id,
                    source=obs.source,
                )

        elif (
            obs.tool_name == "get_payment_record"
            and obs.evidence_kind == AgentEvidenceKind.OBSERVED_FACT
        ):
            bundle.has_payment_observation = True
            raw_pay_obj = payload.get("payment")
            raw_pay: dict[str, Any] = raw_pay_obj if isinstance(raw_pay_obj, dict) else payload
            pid = str(raw_pay.get("payment_id") or raw_pay.get("id") or "").strip()
            if pid:
                amt = _to_minor_int(
                    raw_pay.get("amount_vnd")
                    if raw_pay.get("amount_vnd") is not None
                    else raw_pay.get("amount")
                )
                bundle.record_payment(
                    ExtractedPaymentFact(
                        payment_id=pid,
                        order_id=str(raw_pay["order_id"]) if raw_pay.get("order_id") else None,
                        status=str(raw_pay.get("status") or "UNKNOWN").upper(),
                        amount_minor=amt,
                        currency=str(raw_pay.get("currency") or "VND").upper(),
                        merchant_id=str(raw_pay["merchant_id"])
                        if raw_pay.get("merchant_id")
                        else None,
                        is_synced_to_order=(
                            bool(raw_pay["is_synced_to_order"])
                            if "is_synced_to_order" in raw_pay
                            and raw_pay["is_synced_to_order"] is not None
                            else None
                        ),
                        verified_at=str(raw_pay["verified_at"])
                        if raw_pay.get("verified_at")
                        else None,
                        payment_confirmation=_confirmation(
                            raw_pay, scope_attested=obs.scope_attested
                        ),
                        evidence_id=obs.evidence_id,
                        source=obs.source,
                    )
                )

        elif (
            obs.tool_name == "find_payment_candidates"
            and obs.evidence_kind == AgentEvidenceKind.OBSERVED_FACT
        ):
            bundle.has_payment_observation = True
            cands = payload.get("candidates") or payload.get("payments") or []
            if isinstance(cands, list):
                for item in cands:
                    if not isinstance(item, dict):
                        continue
                    pid = str(item.get("payment_id") or item.get("id") or "").strip()
                    if not pid:
                        continue
                    amt = _to_minor_int(
                        item.get("amount_vnd")
                        if item.get("amount_vnd") is not None
                        else item.get("amount")
                    )
                    fact = ExtractedPaymentFact(
                        payment_id=pid,
                        order_id=str(item["order_id"]) if item.get("order_id") else None,
                        status=str(item.get("status") or "UNKNOWN").upper(),
                        amount_minor=amt,
                        currency=str(item.get("currency") or "VND").upper(),
                        merchant_id=str(item["merchant_id"]) if item.get("merchant_id") else None,
                        is_synced_to_order=(
                            bool(item["is_synced_to_order"])
                            if "is_synced_to_order" in item
                            and item["is_synced_to_order"] is not None
                            else None
                        ),
                        verified_at=str(item["verified_at"]) if item.get("verified_at") else None,
                        payment_confirmation=_confirmation(item, scope_attested=obs.scope_attested),
                        evidence_id=obs.evidence_id,
                        source=obs.source,
                    )
                    bundle.payment_candidates.append(fact)
                    bundle.record_payment(fact)

        elif obs.tool_name == "get_refund_history" and obs.evidence_kind in (
            AgentEvidenceKind.OBSERVED_FACT,
            AgentEvidenceKind.OBSERVED_ABSENCE,
        ):
            items = payload.get("refunds")
            complete = (
                isinstance(items, list)
                and (not obs.scope_attested or payload.get("payment_found") is True)
                and obs.status == "OK"
            )
            bundle.has_refund_history_observation |= complete
            # Compute limits only from complete history. Even incomplete history
            # may contain exposure that must be retained, never promoted to absence.
            if isinstance(items, list):
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    rid = str(item.get("refund_id") or item.get("id") or "").strip()
                    if not rid:
                        continue
                    amt = _to_minor_int(
                        item.get("amount_vnd")
                        if item.get("amount_vnd") is not None
                        else item.get("amount")
                    )
                    bundle.record_refund(
                        ExtractedRefundFact(
                            refund_id=rid,
                            payment_id=str(item["payment_id"]) if item.get("payment_id") else None,
                            order_id=str(item["order_id"]) if item.get("order_id") else None,
                            status=str(item.get("status") or "UNKNOWN").upper(),
                            amount_minor=amt,
                            currency=str(item.get("currency") or "VND").upper(),
                            evidence_id=obs.evidence_id,
                            source=obs.source,
                        )
                    )

    return bundle
