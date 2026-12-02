"""Real Architecture Adapter Factory & Runtime Identity Verifier (Prompt 17.0.3.1 Sections 3–7).

Hard Invariants:
- ZERO silent fallback to `DeterministicFinResolveAdapter`!
- Verifies actual runtime identity (`architecture_id`, adapter class, live `git rev-parse HEAD`,
  `git rev-parse HEAD^{tree}`, dirty worktree status) BEFORE executing any task.
- Rejects dirty worktrees in official evaluation mode (`allow_dirty=False`).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from ..adapters.base import BenchmarkAdapter
from ..adapters.deterministic import DeterministicFinResolveAdapter
from ..adapters.legacy_single_agent import LegacySingleAgentAdapter
from ..adapters.worktree_subprocess import WorktreeSubprocessAdapter
from ..v3_catalog import V3_ROOT
from .registry import ArchitectureDescriptor, ArchitectureRegistry


class AdapterBlockedError(RuntimeError):
    """Raised when a requested architecture is blocked or not implemented (never silently falls back)."""

    def __init__(self, status_code: str, message: str) -> None:
        super().__init__(f"{status_code}: {message}")
        self.status_code = status_code
        self.message = message


class ArchitectureIdentityMismatchError(RuntimeError):
    """Raised when requested architecture identity mismatches actual resolved runtime."""


def _live_git_state(worktree: Path) -> dict[str, Any]:
    try:
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(worktree), text=True).strip()
        tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=str(worktree), text=True).strip()
        porcelain = subprocess.check_output(["git", "status", "--porcelain"], cwd=str(worktree), text=True).strip()
        return {
            "source_dir": str(worktree),
            "actual_commit_sha": sha,
            "actual_tree_hash": tree,
            "dirty_worktree": bool(porcelain),
            "dirty_files": [line[3:].strip() for line in porcelain.splitlines()[:20]] if porcelain else [],
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "source_dir": str(worktree),
            "actual_commit_sha": "UNKNOWN",
            "actual_tree_hash": "UNKNOWN",
            "dirty_worktree": True,
            "error": str(exc),
        }


def _resolve_worktree_path(env_var: str, fallback: Path) -> Path:
    val = os.environ.get(env_var)
    return Path(val) if val else fallback


class AdapterFactory:
    """Dependency-injected factory mapping Architecture ID -> real BenchmarkAdapter."""

    def __init__(self, *, repo_root: Path | None = None) -> None:
        self.repo_root = repo_root or V3_ROOT.parent.parent
        self.registry = ArchitectureRegistry()

    def resolve(
        self,
        architecture_id: str,
        *,
        allow_dirty: bool = False,
        expected_commit_override: str | None = None,
    ) -> tuple[BenchmarkAdapter, ArchitectureDescriptor, dict[str, Any]]:
        """Resolve adapter, verify live git/runtime identity, and check availability."""
        lookup_id = "B" if architecture_id == "B_FINANCE_ONLY" else architecture_id
        desc = self.registry.get(lookup_id)

        if lookup_id == "C":
            raise AdapterBlockedError(
                "BLOCKED_RUNTIME_INTERFACE",
                "Adaptive Agent (C) teammate branch lacks finalized public benchmark entrypoint.",
            )
        if lookup_id == "D":
            raise AdapterBlockedError(
                "NOT_IMPLEMENTED",
                "Architecture D (Deterministic + Verified Skills) is not implemented.",
            )

        adapter: BenchmarkAdapter
        worktree_path: Path

        if lookup_id == "deterministic":
            adapter = DeterministicFinResolveAdapter()
            worktree_path = self.repo_root
        elif lookup_id == "A0":
            adapter = LegacySingleAgentAdapter()
            worktree_path = self.repo_root
        elif lookup_id == "A1":
            # Default: parent repo root when inside `.worktrees/<name>`, or env override
            default_a1 = self.repo_root.parent.parent if self.repo_root.parent.name == ".worktrees" else self.repo_root
            worktree_path = _resolve_worktree_path("FINRESOLVE_A1_WORKTREE", default_a1)
            adapter = WorktreeSubprocessAdapter(
                architecture_id="A1",
                worktree_path=worktree_path,
                expected_commit_prefix=expected_commit_override or desc.commit_sha[:7],
                runtime_kind="A1_PARALLEL_READ",
            )
        elif lookup_id == "B":
            wt_base = self.repo_root.parent if self.repo_root.parent.name == ".worktrees" else (self.repo_root / ".worktrees")
            worktree_path = _resolve_worktree_path("FINRESOLVE_B_WORKTREE", wt_base / "prompt-17-0")
            adapter = WorktreeSubprocessAdapter(
                architecture_id="B_FINANCE_ONLY",
                worktree_path=worktree_path,
                expected_commit_prefix=expected_commit_override or desc.commit_sha[:7],
                runtime_kind="B_FINANCE_AGENT",
            )
        else:
            raise AdapterBlockedError("NOT_IMPLEMENTED", f"No adapter registered for '{architecture_id}'")

        # 1. Verify architecture identity (Section 4)
        meta = adapter.describe_architecture()
        actual_arch_id = str(meta.get("architecture_id") or "")
        expected_ids = {lookup_id, architecture_id}
        if lookup_id == "B":
            expected_ids.add("B_FINANCE_ONLY")
        if actual_arch_id not in expected_ids:
            raise ArchitectureIdentityMismatchError(
                f"ARCHITECTURE_IDENTITY_MISMATCH: requested='{architecture_id}', adapter reported='{actual_arch_id}'"
            )

        # 2. Verify live git state of the actual worktree (never trust registry metadata alone!)
        git_state = _live_git_state(worktree_path)
        if lookup_id in ("A1", "B"):
            exp_prefix = expected_commit_override or desc.commit_sha[:7]
            if not str(git_state["actual_commit_sha"]).startswith(exp_prefix):
                raise AdapterBlockedError(
                    "BLOCKED_SOURCE_VERSION",
                    f"Worktree '{worktree_path}' is at commit {git_state['actual_commit_sha']}, expected prefix {exp_prefix}.",
                )
            if git_state["dirty_worktree"] and not allow_dirty:
                raise AdapterBlockedError(
                    "BLOCKED_DIRTY_WORKTREE",
                    f"Worktree '{worktree_path}' is dirty ({len(git_state['dirty_files'])} modified files); pass allow_dirty=True for dev smoke only.",
                )

        # 3. Check runtime/provider availability
        avail, reason = adapter.check_availability()
        if not avail:
            code = reason.split(":")[0] if ":" in reason else "BLOCKED_DEPENDENCY"
            raise AdapterBlockedError(code, reason)

        identity_proof = {
            "requested_architecture_id": architecture_id,
            "resolved_architecture_id": actual_arch_id,
            "adapter_class": f"{adapter.__class__.__module__}.{adapter.__class__.__name__}",
            "runtime_class": meta.get("runtime_class"),
            "adapter_version": meta.get("adapter_version"),
            "capabilities": adapter.describe_capabilities(),
            "allow_dirty": allow_dirty,
            **git_state,
        }
        return adapter, desc, identity_proof
