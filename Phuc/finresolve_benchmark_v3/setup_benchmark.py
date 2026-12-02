#!/usr/bin/env python3
"""Cross-Platform Setup & Readiness Checker for FinResolve Unified Benchmark V3.7.0.

Prompt 18.6 Section 29 (Windows & Linux):
  - Checks Python version, Git repo, virtual environment, dependencies, Docker/PostgreSQL.
  - Generates & validates V2 core_v4 dataset if absent (never overwrites existing corpus).
  - Validates V2 & V3 dataset integrity hashes and checks for local hidden locked contracts.
  - Creates `configs/live_benchmark.local.json` from template if absent (never overwrites).
  - Checks GEMINI_API_KEY presence without logging its value or making any Gemini API calls.
  - Runs offline smoke test and writes `setup_readiness_report.json`.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BENCHMARK_V3_DIR = Path(__file__).resolve().parent
if str(BENCHMARK_V3_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARK_V3_DIR))

from benchmark.engine.datasets import UnifiedDatasetRegistry
from benchmark.live_campaign import run_unified_campaign
from benchmark.version import BENCHMARK_VERSION, PRODUCT_TARGET_COMMIT


def _check_dependencies() -> dict[str, bool]:
    pkgs = ("pytest", "httpx", "pydantic", "matplotlib", "jsonschema")
    out: dict[str, bool] = {}
    for p in pkgs:
        try:
            importlib.import_module(p)
            out[p] = True
        except Exception:
            out[p] = False
    return out


def _check_git_repo() -> dict[str, Any]:
    repo_root = BENCHMARK_V3_DIR.parents[1]
    res = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "git_available": shutil.which("git") is not None,
        "in_git_repo": res.returncode == 0,
        "head_short_sha": res.stdout.strip() if res.returncode == 0 else None,
    }


def run_setup(*, auto_generate_v2: bool = True, run_smoke: bool = True) -> dict[str, Any]:
    py_ver = sys.version_info
    py_ok = py_ver >= (3, 12)
    deps = _check_dependencies()
    git_info = _check_git_repo()
    docker_ok = shutil.which("docker") is not None
    psql_ok = shutil.which("psql") is not None or shutil.which("pg_isready") is not None

    reg = UnifiedDatasetRegistry()
    v2_info = reg.ensure_v2_dataset(auto_generate=auto_generate_v2)
    records, store, catalog_meta = reg.load_unified_catalog(dataset="combined")

    # Create local config from template without overwriting existing config
    example_cfg = BENCHMARK_V3_DIR / "configs" / "live_benchmark.example.json"
    local_cfg = BENCHMARK_V3_DIR / "configs" / "live_benchmark.local.json"
    config_created = False
    if example_cfg.is_file() and not local_cfg.is_file():
        shutil.copy2(example_cfg, local_cfg)
        config_created = True

    api_key_present = bool(os.getenv("GEMINI_API_KEY", "").strip())

    smoke_summary: dict[str, Any] | None = None
    if run_smoke and catalog_meta["supported_tasks"] > 0:
        smoke_dir = BENCHMARK_V3_DIR / "artifacts" / "campaigns"
        smoke_summary = run_unified_campaign(
            campaign_id="SETUP-OFFLINE-SMOKE",
            campaigns_root=smoke_dir,
            dataset="combined",
            split="development",
            limit=3,
            provider_mode="OFFLINE_MOCK_SMOKE",
            registry=reg,
            resume=(smoke_dir / "SETUP-OFFLINE-SMOKE" / "checkpoint_state.sqlite").is_file(),
        )

    locked_present = bool((catalog_meta.get("v3") or {}).get("locked_contracts_loaded", False))
    offline_ready = bool(
        py_ok
        and all(deps.values())
        and v2_info.get("hash_verified")
        and (catalog_meta.get("v3") or {}).get("hash_verified")
        and (smoke_summary is None or smoke_summary["artifact_validation"]["valid"])
    )

    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "benchmark_version": BENCHMARK_VERSION,
        "product_target_commit": PRODUCT_TARGET_COMMIT,
        "platform": platform.platform(),
        "python_version": f"{py_ver.major}.{py_ver.minor}.{py_ver.micro}",
        "python_supported": py_ok,
        "in_virtualenv": sys.prefix != sys.base_prefix,
        "git": git_info,
        "dependencies": deps,
        "environment_tools": {
            "docker_cli_found": docker_ok,
            "postgres_cli_found": psql_ok,
        },
        "v2_dataset": v2_info,
        "unified_catalog": {
            "total_catalog_tasks": catalog_meta["total_catalog_tasks"],
            "supported_tasks": catalog_meta["supported_tasks"],
            "unsupported_tasks": catalog_meta["unsupported_tasks"],
            "blocked_tasks": catalog_meta["blocked_tasks"],
            "contracts_loaded": store.count(),
            "v3_locked_contracts_loaded": locked_present,
        },
        "local_config": {
            "path": str(local_cfg),
            "exists": local_cfg.is_file(),
            "created_from_template": config_created,
        },
        "gemini_api_key_configured": api_key_present,
        "actual_gemini_requests_made": 0,
        "offline_smoke_passed": bool(smoke_summary and smoke_summary["artifact_validation"]["valid"])
        if run_smoke
        else None,
        "readiness_status": (
            "UNIFIED_BENCHMARK_DEV_READY" if offline_ready else "SETUP_INCOMPLETE"
        ),
        "live_pilot_status": "LIVE_PILOT_READY_PENDING_OPERATOR_AUTHORIZATION"
        if offline_ready
        else "LIVE_PILOT_BLOCKED",
    }

    report_path = BENCHMARK_V3_DIR / "setup_readiness_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FinResolve Unified Benchmark V3.7.0 Cross-Platform Setup")
    parser.add_argument("--no-generate-v2", action="store_true", help="Do not auto-generate V2 core_v4 dataset")
    parser.add_argument("--skip-smoke", action="store_true", help="Skip offline smoke test")
    args = parser.parse_args(argv)
    report = run_setup(auto_generate_v2=not args.no_generate_v2, run_smoke=not args.skip_smoke)
    print(json.dumps(report, indent=2))
    return 0 if report["readiness_status"] == "UNIFIED_BENCHMARK_DEV_READY" else 1


if __name__ == "__main__":
    raise SystemExit(main())
