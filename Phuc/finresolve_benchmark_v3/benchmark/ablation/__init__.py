"""FinResolve Benchmark V3.4.0 — Ablation Study Framework (AB-01..AB-10)."""

from .framework import (
    ABLATION_REGISTRY,
    AblationSpec,
    compute_ablation_delta,
    compute_paired_bootstrap_ci,
    list_ablations,
    run_ablation_experiment,
)

__all__ = [
    "ABLATION_REGISTRY",
    "AblationSpec",
    "compute_ablation_delta",
    "compute_paired_bootstrap_ci",
    "list_ablations",
    "run_ablation_experiment",
]
