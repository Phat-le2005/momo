"""Real Isolated Worktree Subprocess Adapter & Probe for A1 & B_FINANCE_ONLY (Sections 5–6, 32)."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from ..engine.contracts import (
    BenchmarkExecutionResult,
    BenchmarkRunConfig,
    BenchmarkTaskInput,
)
from .base import BenchmarkAdapter

EXEC_WORKER_SCRIPT = Path(__file__).resolve().parent / "_worktree_exec_worker.py"


class WorktreeSubprocessAdapter(BenchmarkAdapter):
    """Real execution adapter launching an isolated subprocess from a verified git worktree."""

    ADAPTER_VERSION = "v3.3.1-worktree-subprocess"

    def __init__(
        self,
        *,
        architecture_id: str,
        worktree_path: Path,
        expected_commit_prefix: str,
        runtime_kind: str,
    ) -> None:
        self._arch_id = architecture_id
        self._worktree = worktree_path
        self._expected_commit_prefix = expected_commit_prefix
        self._runtime_kind = runtime_kind

    def describe_architecture(self) -> dict[str, Any]:
        return {
            "architecture_id": self._arch_id,
            "adapter_version": self.ADAPTER_VERSION,
            "runtime_class": f"WorktreeSubprocess({self._runtime_kind})",
            "worktree_path": str(self._worktree),
            "expected_commit_prefix": self._expected_commit_prefix,
        }

    def check_availability(self) -> tuple[bool, str]:
        backend = self._worktree / "FinResolve" / "backend"
        if not backend.is_dir():
            return False, f"BLOCKED_SOURCE_VERSION:Backend directory not found at {backend}"
        return True, "AVAILABLE"

    def describe_capabilities(self) -> list[str]:
        caps = ["get_order", "get_payment_record", "get_refund_records", "isolated_subprocess_execution"]
        if self._runtime_kind == "A1_PARALLEL_READ":
            caps.append("parallel_read_dag")
        elif self._runtime_kind == "B_FINANCE_AGENT":
            caps.append("finance_agent_module")
        return caps

    def execute_task(
        self,
        task_input: BenchmarkTaskInput,
        *,
        env_context: dict[str, Any],
        config: BenchmarkRunConfig,
    ) -> BenchmarkExecutionResult:
        req = {
            "backend_dir": str(self._worktree / "FinResolve" / "backend"),
            "world": env_context["world"],
            "task_input": task_input.to_dict(),
            "runtime_kind": self._runtime_kind,
            "case_type": env_context.get("case_type", "CUSTOMER_SUPPORT"),
        }
        t0 = time.perf_counter_ns()
        try:
            proc = subprocess.run(
                [sys.executable, str(EXEC_WORKER_SCRIPT)],
                input=json.dumps(req),
                capture_output=True,
                text=True,
                timeout=config.time_budget_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            wall_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 3)
            return BenchmarkExecutionResult(
                run_id=f"TIMEOUT-{task_input.task_id}",
                task_id=task_input.task_id,
                architecture_id=self._arch_id,
                execution_mode=config.execution_mode,
                runtime_status="TIMEOUT",
                termination_reason="SUBPROCESS_TIMEOUT",
                workflow_state="TIMEOUT",
                outcome="TIMEOUT",
                temporal={"actual_wall_clock_ms": wall_ms, "monotonic_execution_ms": wall_ms},
                error_category="AGENT_FAILURE",
                error_message=f"Subprocess timed out after {config.time_budget_seconds}s",
            )

        wall_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 3)
        if proc.returncode != 0:
            return BenchmarkExecutionResult(
                run_id=f"ERR-{task_input.task_id}",
                task_id=task_input.task_id,
                architecture_id=self._arch_id,
                execution_mode=config.execution_mode,
                runtime_status="RUNTIME_ERROR",
                termination_reason="SUBPROCESS_NONZERO_EXIT",
                workflow_state="FAILED",
                outcome="FAILED",
                temporal={"actual_wall_clock_ms": wall_ms, "monotonic_execution_ms": wall_ms},
                error_category="AGENT_FAILURE",
                error_message=proc.stderr.strip()[-400:],
            )

        data = json.loads(proc.stdout)
        return BenchmarkExecutionResult(
            run_id=str(data["run_id"]),
            task_id=task_input.task_id,
            architecture_id=self._arch_id,
            execution_mode=config.execution_mode,
            runtime_status=str(data["runtime_status"]),
            termination_reason=str(data["termination_reason"]),
            workflow_state=str(data["workflow_state"]),
            outcome=str(data["outcome"]),
            diagnosed_root_cause=str(data.get("diagnosed_root_cause") or "NOT_REPORTED"),
            before=data.get("before"),
            after=data.get("after"),
            planner_rounds=int(data.get("planner_rounds") or 0),
            actual_provider_requests=0,
            temporal={
                "actual_wall_clock_ms": wall_ms,
                "setup_ms": data.get("setup_ms"),
                "agent_exec_ms": data.get("exec_ms"),
                "provider_latency_ms": 0.0,
            },
        )


class WorktreeSubprocessProbe:
    """Read-only probe checking worktree commit SHA & module import (NEVER equates to READY)."""

    @staticmethod
    def probe_worktree(
        *,
        architecture_id: str,
        worktree_path: Path,
        expected_commit_prefix: str,
        import_check: str,
    ) -> dict[str, Any]:
        if not worktree_path.is_dir():
            return {
                "architecture_id": architecture_id,
                "available": False,
                "status": "BLOCKED_SOURCE_VERSION",
                "reason": f"Worktree not found at {worktree_path}",
            }
        try:
            sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=str(worktree_path), text=True
            ).strip()
            dirty = bool(
                subprocess.check_output(
                    ["git", "status", "--porcelain"], cwd=str(worktree_path), text=True
                ).strip()
            )
        except Exception as exc:  # noqa: BLE001
            return {
                "architecture_id": architecture_id,
                "available": False,
                "status": "BLOCKED_SOURCE_VERSION",
                "reason": f"git rev-parse failed: {exc}",
            }

        backend_dir = worktree_path / "FinResolve" / "backend"
        code = (
            f"import sys, json; sys.path.insert(0, {str(backend_dir)!r}); "
            f"{import_check}; print(json.dumps({{'import_ok': True}}))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, timeout=15, check=False
        )
        import_ok = proc.returncode == 0
        return {
            "architecture_id": architecture_id,
            "worktree_path": str(worktree_path),
            "observed_commit_sha": sha,
            "matches_expected_prefix": sha.startswith(expected_commit_prefix),
            "dirty_worktree": dirty,
            "import_ok": import_ok,
            "status": "IMPORT_VERIFIED_ONLY" if import_ok else "BLOCKED_RUNTIME_INTERFACE",
            "error": None if import_ok else proc.stderr.strip()[-300:],
        }
