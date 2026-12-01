"""Server-registered objectives for the adaptive simulator worker."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from app.models import Case
from app.monitoring.detectors import DetectedAnomaly


@dataclass(frozen=True)
class Objective:
    code: str
    version: int
    detector: str
    kind: str
    severity: str
    planner_agent: str | None = None

    def signal(self, order_id: str, payment_id: str) -> DetectedAnomaly:
        return DetectedAnomaly(
            self.detector,
            self.kind,
            "persisted-case",
            self.severity,
            order_id,
            payment_id,
            {},
            [],
            "",
        )


@dataclass(frozen=True)
class ObjectiveRule:
    objective: Objective
    supports: Callable[[Case, dict[str, Any]], bool]


class ObjectiveRegistry:
    def __init__(self, rules: Iterable[ObjectiveRule]) -> None:
        self._rules = tuple(rules)
        codes = [rule.objective.code for rule in self._rules]
        if len(set(codes)) != len(codes):
            raise ValueError("DUPLICATE_ADAPTIVE_OBJECTIVE")

    def resolve(self, case: Case, targets: dict[str, Any]) -> Objective | None:
        matched = [rule.objective for rule in self._rules if rule.supports(case, targets)]
        return matched[0] if len(matched) == 1 else None


def _payment_case(case: Case) -> bool:
    return case.type in {"PAYMENT_DISPUTE", "PAYMENT_SYNC_MISMATCH"}


def _delivery(targets: dict[str, Any]) -> bool:
    return targets.get("error_code") == "ERR_DROPPED_WEBHOOK_SYNC"


DEFAULT_OBJECTIVES = ObjectiveRegistry(
    (
        ObjectiveRule(
            Objective("PAYMENT_SYNC", 1, "D01", "PAYMENT_SYNC_MISMATCH", "HIGH"),
            lambda case, targets: _payment_case(case) and not _delivery(targets),
        ),
        ObjectiveRule(
            Objective("PAYMENT_DELIVERY", 1, "D08", "OPERATIONAL_DEGRADATION", "CRITICAL"),
            lambda case, targets: _payment_case(case) and _delivery(targets),
        ),
        ObjectiveRule(
            Objective("REFUND_REVIEW", 1, "D02", "REFUND_REVIEW", "HIGH"),
            lambda case, _: case.type == "REFUND_REQUEST",
        ),
    )
)
