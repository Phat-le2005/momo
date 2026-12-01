"""Unified Benchmark Engine package (FinResolve Benchmark V3.3.0)."""

from .artifacts import ArtifactStore, aggregate_run_metrics
from .contracts import (
    CONTRACT_VERSION,
    BenchmarkExecutionResult,
    BenchmarkRunConfig,
    BenchmarkTaskInput,
    EvidenceRecord,
    ProviderInvocationRecord,
    ScenarioPluginSpec,
    ToolInvocationRecord,
)
from .registry import ArchitectureRegistry, ScenarioPluginRegistry
from .scheduler import TemporalEventScheduler

__all__ = [
    "CONTRACT_VERSION",
    "ArchitectureRegistry",
    "ArtifactStore",
    "BenchmarkExecutionResult",
    "BenchmarkRunConfig",
    "BenchmarkTaskInput",
    "EvidenceRecord",
    "ProviderInvocationRecord",
    "ScenarioPluginRegistry",
    "ScenarioPluginSpec",
    "TemporalEventScheduler",
    "ToolInvocationRecord",
    "aggregate_run_metrics",
]
