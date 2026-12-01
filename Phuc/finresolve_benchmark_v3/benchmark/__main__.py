"""Executable CLI for FinResolve Unified Benchmark Engine (Prompt 17.0.3 Section 32)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .engine.registry import ArchitectureRegistry
from .engine.runner import UnifiedBenchmarkRunner, load_v3_dataset
from .v3_validator import validate_v3_dataset


def _cmd_list_architectures() -> int:
    reg = ArchitectureRegistry()
    print(json.dumps([a.to_dict() for a in reg.list_all()], indent=2))
    return 0


def _cmd_validate(split: str | None) -> int:
    pub, priv, _ = load_v3_dataset()
    if split:
        priv = [c for c in priv if c["split"] == split]
        keep_ids = {c["task_id"] for c in priv}
        pub = [t for t in pub if t["task_id"] in keep_ids]
    val = validate_v3_dataset(pub, priv)
    print(json.dumps(val, indent=2))
    return 0 if val["pass"] else 1


def _cmd_run(args: argparse.Namespace) -> int:
    mode_map = {
        "investigation": "INVESTIGATION_ONLY",
        "recovery": "END_TO_END_RECOVERY",
        "monitoring": "CONTINUOUS_MONITORING",
    }
    env_map = {
        "simulator": "E1_SQLITE_SIMULATOR",
        "ministore": "E2_MINISTORE_SANDBOX",
        "postgres": "E3_POSTGRES_DOCKER",
    }
    if args.environment == "postgres":
        print(json.dumps({"status": "BLOCKED", "reason": "E3_POSTGRES_DOCKER requires Docker daemon (not installed on host)."}, indent=2))
        return 2

    runner = UnifiedBenchmarkRunner()
    res = runner.run_batch(
        architecture_id=args.architecture,
        split=args.split,
        suite=args.suite,
        execution_mode=mode_map[args.mode],  # type: ignore[arg-type]
        environment_type=env_map[args.environment],  # type: ignore[arg-type]
        limit=args.limit,
        run_id=args.run_id,
    )
    print(json.dumps({"run_id": res["run_id"], "run_dir": res["run_dir"], "summary": res["summary"]}, indent=2))
    return 0


def _cmd_compare(run_dirs: list[str]) -> int:
    comparison: list[dict[str, Any]] = []
    for d in run_dirs:
        p = Path(d)
        summary = json.loads((p / "summary.json").read_text(encoding="utf-8"))
        cfg = json.loads((p / "run_config.json").read_text(encoding="utf-8"))
        comparison.append(
            {
                "run_dir": str(p),
                "architecture_id": cfg["architecture_id"],
                "execution_mode": cfg["execution_mode"],
                "environment_type": cfg["environment_type"],
                "dataset_hash": cfg["dataset_hash"],
                "summary": summary,
            }
        )
    print(json.dumps({"runs": comparison}, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m benchmark", description="FinResolve Unified Benchmark Engine CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-architectures", help="List registered architectures and commit SHAs")

    p_val = sub.add_parser("validate", help="Validate dataset schemas, provenance, and preflight")
    p_val.add_argument("--split", default=None, help="Optional split filter")

    p_run = sub.add_parser("run", help="Run benchmark batch through Unified Benchmark Engine")
    p_run.add_argument("--architecture", default="deterministic", help="Architecture ID (deterministic, A0, A1, B, C)")
    p_run.add_argument("--split", default="development", help="Dataset split")
    p_run.add_argument("--suite", default=None, help="Optional suite filter")
    p_run.add_argument("--mode", choices=["investigation", "recovery", "monitoring"], default="investigation")
    p_run.add_argument("--environment", choices=["simulator", "ministore", "postgres"], default="simulator")
    p_run.add_argument("--limit", type=int, default=None, help="Optional max tasks")
    p_run.add_argument("--run-id", default=None, help="Optional explicit run ID")

    p_cmp = sub.add_parser("compare", help="Compare two or more benchmark artifact runs")
    p_cmp.add_argument("--runs", nargs="+", required=True, help="Paths to artifact run directories")

    args = parser.parse_args(argv)
    if args.command == "list-architectures":
        return _cmd_list_architectures()
    if args.command == "validate":
        return _cmd_validate(args.split)
    if args.command == "run":
        return _cmd_run(args)
    if args.command == "compare":
        return _cmd_compare(args.runs)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
