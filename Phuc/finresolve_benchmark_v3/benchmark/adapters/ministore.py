"""Real MiniStore Sandbox Adapter + Production FinResolve Detectors D01..D08 (Sections 8–14, 31–32).

Hard Invariants:
- ZERO fake recovery mutations (`EventOutbox.status = DELIVERED` completely removed!).
- ZERO benchmark-local detectors — invokes FinResolve's REAL production
  `app.monitoring.detectors.run_all_detectors(CommerceSnapshot)`!
- Enforces real subprocess `timeout` and measures real monotonic `perf_counter_ns()` latency.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..v3_catalog import V3_ROOT

MINISTORE_BACKEND = V3_ROOT.parent.parent / "MiniStore" / "backend"
FINRESOLVE_BACKEND = V3_ROOT.parent.parent / "FinResolve" / "backend"
WORKER_SCRIPT = Path(__file__).resolve().parent / "_ministore_worker.py"

MINISTORE_OUTBOX_MECHANISMS: frozenset[str] = frozenset(
    {"OUTBOX_RELAY_STALL", "QUEUE_BACKLOG", "CONFIG_WEBHOOK_DROP", "DEPENDENCY_CASCADE"}
)


class MiniStoreSandboxAdapter:
    """Environment E2 manager invoking real MiniStore SQLAlchemy + real FinResolve D01..D08 detectors."""

    ADAPTER_VERSION = "v3.3.1-ministore-production-detectors"

    def check_availability(self) -> tuple[bool, str]:
        entities = MINISTORE_BACKEND / "app" / "models" / "entities.py"
        if not entities.is_file():
            return False, f"MINISTORE_NOT_FOUND:{entities}"
        return True, "AVAILABLE"

    def run_world_with_production_detectors(
        self,
        world: dict[str, Any],
        *,
        timeout_seconds: float = 30.0,
    ) -> dict[str, Any]:
        """Seed real MiniStore DB in isolated subprocess, verify fidelity, & run real D01..D08 detectors."""
        t0 = time.perf_counter_ns()
        payload = {"ministore_backend": str(MINISTORE_BACKEND), "world": world}
        try:
            proc = subprocess.run(
                [sys.executable, str(WORKER_SCRIPT)],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            wall_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 3)
            return {
                "fidelity_ok": False,
                "fidelity_mismatches": [f"MINISTORE_SUBPROCESS_TIMEOUT:{timeout_seconds}s"],
                "production_anomalies": [],
                "timing": {"actual_wall_clock_ms": wall_ms, "detection_ms": None},
                "before": None,
                "after": None,
            }

        if proc.returncode != 0:
            wall_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 3)
            return {
                "fidelity_ok": False,
                "fidelity_mismatches": [f"MINISTORE_SUBPROCESS_ERROR:{proc.stderr.strip()[-300:]}"],
                "production_anomalies": [],
                "timing": {"actual_wall_clock_ms": wall_ms, "detection_ms": None},
                "before": None,
                "after": None,
            }

        ms_out = json.loads(proc.stdout)
        snap = ms_out["snapshot"]

        # Run FinResolve's REAL production `detectors.py:run_all_detectors(CommerceSnapshot)` (Section 12–13!)
        # Pre-register lightweight `app.monitoring` package namespace + real `fulfillment_sla.py`
        # so `detectors.py` runs all 8 real detectors without triggering `monitoring/__init__.py` -> `google.auth`.
        import importlib.util
        import types

        if str(FINRESOLVE_BACKEND) not in sys.path:
            sys.path.insert(0, str(FINRESOLVE_BACKEND))
        if "app.monitoring" not in sys.modules:
            pkg = types.ModuleType("app.monitoring")
            pkg.__path__ = [str(FINRESOLVE_BACKEND / "app" / "monitoring")]  # type: ignore[attr-defined]
            sys.modules["app.monitoring"] = pkg
        if "app.monitoring.fulfillment_sla" not in sys.modules:
            sla_spec = importlib.util.spec_from_file_location(
                "app.monitoring.fulfillment_sla",
                FINRESOLVE_BACKEND / "app" / "monitoring" / "fulfillment_sla.py",
            )
            assert sla_spec is not None and sla_spec.loader is not None
            sla_mod = importlib.util.module_from_spec(sla_spec)
            sys.modules["app.monitoring.fulfillment_sla"] = sla_mod
            sla_spec.loader.exec_module(sla_mod)

        det_path = FINRESOLVE_BACKEND / "app" / "monitoring" / "detectors.py"
        spec = importlib.util.spec_from_file_location("app.monitoring.detectors", det_path)
        assert spec is not None and spec.loader is not None
        det_mod = importlib.util.module_from_spec(spec)
        sys.modules["app.monitoring.detectors"] = det_mod
        spec.loader.exec_module(det_mod)
        CommerceSnapshot = det_mod.CommerceSnapshot
        run_all_detectors = det_mod.run_all_detectors

        scope = world["scope"]
        sid = str(scope["session_id"])
        mid = str(scope["merchant_id"])
        t_det0 = time.perf_counter_ns()
        c_snap = CommerceSnapshot(
            merchant_id=mid,
            commerce_session_id=sid,
            observed_at=datetime.now(UTC),
            orders=[o for o in snap["orders"] if o.get("session_id") == sid],
            payments=[p for p in snap["payments"] if p.get("session_id") == sid],
            refunds=[],
            inventory=snap["inventory_levels"],
            ingested_event_ids=set(),  # Un-ingested outbox events -> triggers real D06!
            remote_events=snap.get("remote_events", []),
        )
        detected = run_all_detectors(c_snap, include_missing_events=True)
        detection_ms = round((time.perf_counter_ns() - t_det0) / 1_000_000.0, 3)
        total_wall_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 3)

        anomalies_out = [
            {
                "detector_code": a.detector_code,
                "anomaly_type": a.anomaly_type,
                "severity": a.severity,
                "affected_order_id": a.affected_order_id,
                "affected_payment_id": a.affected_payment_id,
                "rationale": a.rationale,
            }
            for a in detected
        ]

        return {
            "fidelity_ok": ms_out["fidelity_ok"],
            "fidelity_mismatches": ms_out["fidelity_mismatches"],
            "production_anomalies": anomalies_out,
            "timing": {
                "setup_ms": ms_out["timing"]["setup_ms"],
                "fidelity_ms": ms_out["timing"]["fidelity_ms"],
                "detection_ms": detection_ms,
                "actual_wall_clock_ms": total_wall_ms,
                "monotonic_execution_ms": total_wall_ms,
            },
            "before": snap,
            "after": snap,  # Read-only monitoring does not mutate MiniStore DB!
        }
