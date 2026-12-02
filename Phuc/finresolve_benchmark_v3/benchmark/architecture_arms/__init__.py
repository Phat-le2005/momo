"""FinResolve Benchmark V3.5.0 — Official A/D/E/F Architecture Arms & Fairness Validator."""

from .arms import (
    ARCHITECTURE_ARMS,
    OFFICIAL_ARCHITECTURE_ARMS,
    REQUIRED_FAIRNESS_MANIFEST_FIELDS,
    TECHNICAL_ABLATION_ARMS,
    ArchitectureArmSpec,
    get_architecture_arm,
    list_architecture_arms,
    validate_arm_comparison_fairness,
)

__all__ = [
    "ARCHITECTURE_ARMS",
    "OFFICIAL_ARCHITECTURE_ARMS",
    "REQUIRED_FAIRNESS_MANIFEST_FIELDS",
    "TECHNICAL_ABLATION_ARMS",
    "ArchitectureArmSpec",
    "get_architecture_arm",
    "list_architecture_arms",
    "validate_arm_comparison_fairness",
]
