"""Reviewable skill registration. The registered action remains execution authority."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from app.policy.contracts import get_action_contract


@dataclass(frozen=True)
class RecoverySkill:
    version: str
    action_type: str
    source_mode: str
    required_preconditions: frozenset[str]
    source_system: str = "SIMULATOR"

    def proposal_arguments(
        self,
        *,
        order_id: str,
        payment_id: str,
        amount: object,
        order_version: object,
        currency: str = "VND",
        reason: str | None = None,
        merchant_id: str = "MERCHANT_MOCK_01",
    ) -> dict[str, object]:
        if (
            self.source_mode != "MOCK"
            or not order_id
            or not payment_id
            or not merchant_id
            or type(amount) is not int
            or amount <= 0
        ):
            raise PermissionError("RECOVERY_SKILL_INPUT_UNSUPPORTED")
        if self.action_type == "ORDER_SYNC":
            if type(order_version) is not int or order_version <= 0:
                raise PermissionError("RECOVERY_SKILL_INPUT_UNSUPPORTED")
            return {
                "order_id": order_id,
                "payment_id": payment_id,
                "amount": amount,
                "currency": currency,
                "expected_order_version": order_version,
                "merchant_id": merchant_id,
            }
        if self.action_type == "REFUND_EXECUTE":
            return {
                "order_id": order_id,
                "payment_id": payment_id,
                "amount": amount,
                "currency": currency,
                "reason": reason or "Adaptive refund recovery verified against payment ledger",
                "merchant_id": merchant_id,
            }
        raise PermissionError("RECOVERY_SKILL_INPUT_UNSUPPORTED")


class RecoverySkillRegistry:
    def __init__(self, skills: Iterable[RecoverySkill]) -> None:
        self._skills: dict[str, RecoverySkill] = {}
        for skill in skills:
            action = get_action_contract(skill.action_type)
            if (
                skill.version in self._skills
                or skill.source_mode != "MOCK"
                or skill.source_mode not in action.allowed_source_modes
                or skill.source_system not in {"SIMULATOR", "COMMERCE_HTTP"}
                or not skill.required_preconditions
                or not skill.required_preconditions <= set(action.preconditions)
            ):
                raise ValueError("INVALID_RECOVERY_SKILL")
            self._skills[skill.version] = skill

    def resolve(
        self, version: str, *, action_type: str, source_mode: str, source_system: str = "SIMULATOR"
    ) -> RecoverySkill | None:
        skill = self._skills.get(version)
        if (
            skill
            and skill.action_type == action_type
            and skill.source_mode == source_mode
            and skill.source_system == source_system
        ):
            return skill
        return None


LOCAL_ORDER_SYNC = RecoverySkill(
    "LOCAL_MOCK_ORDER_SYNC_V1",
    "ORDER_SYNC",
    "MOCK",
    frozenset({"payment_bound_to_exact_order_id", "order_version_matches_expected_order_version"}),
)
COMMERCE_ORDER_SYNC = RecoverySkill(
    "COMMERCE_ORDER_SYNC_V1",
    "ORDER_SYNC",
    "MOCK",
    LOCAL_ORDER_SYNC.required_preconditions,
    source_system="COMMERCE_HTTP",
)
COMMERCE_REDELIVERY = RecoverySkill(
    "COMMERCE_EVENT_REDELIVERY_V1",
    "REQUEST_EVENT_REDELIVERY",
    "MOCK",
    frozenset({"exact_failed_outbox_revision", "scoped_inbox_event_missing"}),
    source_system="COMMERCE_HTTP",
)
LOCAL_REFUND_EXECUTE = RecoverySkill(
    "LOCAL_MOCK_REFUND_EXECUTE_V1",
    "REFUND_EXECUTE",
    "MOCK",
    frozenset(
        {
            "payment_status_is_verified_success",
            "refund_amount_within_remaining_eligible_balance_across_completed_pending_unknown",
        }
    ),
)
DEFAULT_RECOVERY_SKILLS = RecoverySkillRegistry(
    (LOCAL_ORDER_SYNC, LOCAL_REFUND_EXECUTE, COMMERCE_ORDER_SYNC, COMMERCE_REDELIVERY)
)
