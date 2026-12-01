"""FinResolve Benchmark V3.2 — 5 Standardized Architecture Baselines (Arms A–E)."""

from .arms import (
    ARCHITECTURE_ARMS,
    ArchitectureArmSpec,
    get_architecture_arm,
    list_architecture_arms,
    validate_arm_comparison_fairness,
)

__all__ = [
    "ARCHITECTURE_ARMS",
    "ArchitectureArmSpec",
    "get_architecture_arm",
    "list_architecture_arms",
    "validate_arm_comparison_fairness",
]
