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

    def proposal_arguments(
        self, *, order_id: str, payment_id: str, amount: object, order_version: object
    ) -> dict[str, object]:
        if (
            self.action_type != "ORDER_SYNC"
            or self.source_mode != "MOCK"
            or not order_id
            or not payment_id
            or type(amount) is not int
            or amount <= 0
            or type(order_version) is not int
            or order_version <= 0
        ):
            raise PermissionError("RECOVERY_SKILL_INPUT_UNSUPPORTED")
        return {
            "order_id": order_id,
            "payment_id": payment_id,
            "amount": amount,
            "expected_order_version": order_version,
        }


class RecoverySkillRegistry:
    def __init__(self, skills: Iterable[RecoverySkill]) -> None:
        self._skills: dict[str, RecoverySkill] = {}
        for skill in skills:
            action = get_action_contract(skill.action_type)
            if (
                skill.version in self._skills
                or skill.source_mode != "MOCK"
                or skill.source_mode not in action.allowed_source_modes
                or not skill.required_preconditions
                or not skill.required_preconditions <= set(action.preconditions)
            ):
                raise ValueError("INVALID_RECOVERY_SKILL")
            self._skills[skill.version] = skill

    def resolve(self, version: str, *, action_type: str, source_mode: str) -> RecoverySkill | None:
        skill = self._skills.get(version)
        if skill and skill.action_type == action_type and skill.source_mode == source_mode:
            return skill
        return None


LOCAL_ORDER_SYNC = RecoverySkill(
    "LOCAL_MOCK_ORDER_SYNC_V1",
    "ORDER_SYNC",
    "MOCK",
    frozenset({"payment_bound_to_exact_order_id", "order_version_matches_expected_order_version"}),
)
DEFAULT_RECOVERY_SKILLS = RecoverySkillRegistry((LOCAL_ORDER_SYNC,))
