"""Real MiniStore Sandbox Adapter (Environment E2 — Sections 10, 11, 12, 22).

Executes against REAL `MiniStore/backend/app/models/entities.py` inside an isolated subprocess
(`_ministore_worker.py`) so MiniStore's `app` package never collides with FinResolve's `app`.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from ..v3_catalog import V3_ROOT

MINISTORE_BACKEND = V3_ROOT.parent.parent / "MiniStore" / "backend"
WORKER_SCRIPT = Path(__file__).resolve().parent / "_ministore_worker.py"

# Outbox/queue fault mechanisms directly observable via MiniStore `EventOutbox` table
MINISTORE_OUTBOX_MECHANISMS: frozenset[str] = frozenset(
    {"OUTBOX_RELAY_STALL", "QUEUE_BACKLOG", "CONFIG_WEBHOOK_DROP", "DEPENDENCY_CASCADE"}
)


class MiniStoreSandboxAdapter:
    """Environment E2 manager for MiniStore commerce seeding, detection, and event redelivery."""

    ADAPTER_VERSION = "v3.3.0-ministore-sandbox"

    def check_availability(self) -> tuple[bool, str]:
        entities = MINISTORE_BACKEND / "app" / "models" / "entities.py"
        if not entities.is_file():
            return False, f"MINISTORE_NOT_FOUND:{entities}"
        return True, "AVAILABLE"

    def run_world_in_sandbox(
        self,
        world: dict[str, Any],
        *,
        execution_mode: str = "CONTINUOUS_MONITORING",
        run_recovery_control: bool = False,
    ) -> dict[str, Any]:
        payload = {
            "ministore_backend": str(MINISTORE_BACKEND),
            "world": world,
            "execution_mode": execution_mode,
            "run_recovery_control": run_recovery_control,
        }
        proc = subprocess.run(
            [sys.executable, str(WORKER_SCRIPT)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return {
                "fidelity_ok": False,
                "fidelity_mismatches": [f"MINISTORE_SUBPROCESS_ERROR:{proc.stderr.strip()[-300:]}"],
                "detected_anomalies": [],
                "recovery_executed": False,
                "before": None,
                "after": None,
            }
        return json.loads(proc.stdout)
