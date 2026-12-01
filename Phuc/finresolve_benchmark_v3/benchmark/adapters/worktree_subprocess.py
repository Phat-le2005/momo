"""Isolated Worktree Subprocess Adapter for A1 (Parallel B1) & B (Finance Agent) (Section 9 & 49)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any


class WorktreeSubprocessProbe:
    """Verifies architecture availability & commit SHA in an isolated subprocess without sharing `app`."""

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
            [sys.executable, "-c", code], capture_output=True, text=True, check=False
        )
        import_ok = proc.returncode == 0
        return {
            "architecture_id": architecture_id,
            "worktree_path": str(worktree_path),
            "observed_commit_sha": sha,
            "matches_expected_prefix": sha.startswith(expected_commit_prefix),
            "dirty_worktree": dirty,
            "import_ok": import_ok,
            "status": "SMOKE_VERIFIED" if import_ok else "BLOCKED_RUNTIME_INTERFACE",
            "error": None if import_ok else proc.stderr.strip()[-300:],
        }
