"""FinResolve Benchmark V3.4.0 — 5 Standardized Architecture Baselines & Fairness Validator."""

from .arms import (
    ARCHITECTURE_ARMS,
    REQUIRED_FAIRNESS_MANIFEST_FIELDS,
    ArchitectureArmSpec,
    get_architecture_arm,
    list_architecture_arms,
    validate_arm_comparison_fairness,
)

__all__ = [
    "ARCHITECTURE_ARMS",
    "REQUIRED_FAIRNESS_MANIFEST_FIELDS",
    "ArchitectureArmSpec",
    "get_architecture_arm",
    "list_architecture_arms",
    "validate_arm_comparison_fairness",
]
