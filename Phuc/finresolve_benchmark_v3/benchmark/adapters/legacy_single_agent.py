"""Real A0 Legacy Sequential Single-Agent Adapter (Section 6).

Hard Invariant:
- NEVER falls back to `DeterministicDemoAdapter`!
- Requires live LLM provider configuration (`GEMINI_API_KEY`); if absent, reports
  `BLOCKED_PROVIDER_CONFIGURATION` honestly.
"""

from __future__ import annotations

import os
from typing import Any

from ..engine.contracts import (
    BenchmarkExecutionResult,
    BenchmarkRunConfig,
    BenchmarkTaskInput,
)
from .base import BenchmarkAdapter


class LegacySingleAgentAdapter(BenchmarkAdapter):
    """A0 Sequential Single-Agent adapter backed by FinResolve GeminiModelAdapter."""

    ADAPTER_VERSION = "v3.3.1-a0-legacy-single-agent"

    def describe_architecture(self) -> dict[str, Any]:
        return {
            "architecture_id": "A0",
            "adapter_version": self.ADAPTER_VERSION,
            "runtime_class": "BoundedAgentRuntime(GeminiModelAdapter)",
            "git_branch": "origin/main",
            "commit_sha": "d321538daafaa8dd6a8142df8d90d6b2d5abea17",
            "supports_structured_diagnosis": False,
            "supports_end_to_end_recovery": True,
        }

    def check_availability(self) -> tuple[bool, str]:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            return False, "BLOCKED_PROVIDER_CONFIGURATION:GEMINI_API_KEY is not set (A0 never falls back to Deterministic)"
        return True, "AVAILABLE"

    def describe_capabilities(self) -> list[str]:
        return [
            "get_order",
            "get_payment_record",
            "get_refund_records",
            "get_case_evidence",
            "get_session_summary",
            "live_llm_sequential_planner",
        ]

    def execute_task(
        self,
        task_input: BenchmarkTaskInput,
        *,
        env_context: dict[str, Any],
        config: BenchmarkRunConfig,
    ) -> BenchmarkExecutionResult:
        ok, reason = self.check_availability()
        if not ok:
            return BenchmarkExecutionResult(
                run_id=f"BLOCKED-{task_input.task_id}",
                task_id=task_input.task_id,
                architecture_id="A0",
                execution_mode=config.execution_mode,
                runtime_status="BLOCKED_PROVIDER_CONFIGURATION",
                termination_reason="PROVIDER_NOT_CONFIGURED",
                workflow_state="BLOCKED",
                outcome="BLOCKED",
                error_category="PROVIDER_FAILURE",
                error_message=reason,
            )
        raise NotImplementedError("Live Gemini execution is gated by explicit LLM budget flag (Prompt 17.0.4).")
