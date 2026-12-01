"""Abstract Benchmark Adapter Interface (Prompt 17.0.3 Section 7)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from ..engine.contracts import (
    BenchmarkExecutionResult,
    BenchmarkRunConfig,
    BenchmarkTaskInput,
)


class BenchmarkAdapter(ABC):
    """Architecture-agnostic adapter contract.

    Adapters ONLY connect, execute, and normalize results. They NEVER read private contracts,
    never synthesize answers from ground truth, and never compute Oracle pass verdicts.
    """

    @abstractmethod
    def describe_architecture(self) -> dict[str, Any]:
        """Return architecture ID, branch, commit SHA, and version metadata."""

    @abstractmethod
    def check_availability(self) -> tuple[bool, str]:
        """Return `(available, reason)` verifying dependencies/worktree/runtime exist."""

    @abstractmethod
    def describe_capabilities(self) -> list[str]:
        """Return list of runtime capabilities supported by this adapter."""

    def initialize(self, config: BenchmarkRunConfig) -> None:
        """Optional one-time initialization before a benchmark batch."""

    @abstractmethod
    def execute_task(
        self,
        task_input: BenchmarkTaskInput,
        *,
        env_context: dict[str, Any],
        config: BenchmarkRunConfig,
    ) -> BenchmarkExecutionResult:
        """Execute a single task strictly from public `task_input` in `env_context`."""

    def collect_runtime_trace(self, result: BenchmarkExecutionResult) -> dict[str, Any]:
        return {
            "run_id": result.run_id,
            "task_id": result.task_id,
            "architecture_id": result.architecture_id,
            "runtime_status": result.runtime_status,
            "termination_reason": result.termination_reason,
            "workflow_state": result.workflow_state,
            "planner_rounds": result.planner_rounds,
            "actual_provider_requests": result.actual_provider_requests,
        }

    def normalize_result(self, result: BenchmarkExecutionResult) -> dict[str, Any]:
        return result.to_oracle_result()

    def cancel(self, run_id: str) -> bool:
        return False

    def shutdown(self) -> None:
        """Optional cleanup after a benchmark batch."""
