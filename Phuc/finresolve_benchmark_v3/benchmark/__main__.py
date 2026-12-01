"""Executable CLI for FinResolve Unified Benchmark Engine (V3.3.1)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .engine.comparison import validate_run_comparison
from .engine.datasets import UnifiedDatasetRegistry
from .engine.factory import AdapterBlockedError, ArchitectureIdentityMismatchError
from .engine.registry import ArchitectureRegistry
from .engine.runner import UnifiedBenchmarkRunner, load_v3_dataset
from .v3_validator import validate_v3_dataset


def _cmd_list_architectures() -> int:
    reg = ArchitectureRegistry()
    print(json.dumps([a.to_dict() for a in reg.list_all()], indent=2))
    return 0


def _cmd_datasets() -> int:
    print(json.dumps(UnifiedDatasetRegistry().describe_combined(), indent=2))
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
    try:
        res = runner.run_batch(
            architecture_id=args.architecture,
            split=args.split,
            suite=args.suite,
            execution_mode=mode_map[args.mode],  # type: ignore[arg-type]
            environment_type=env_map[args.environment],  # type: ignore[arg-type]
            limit=args.limit,
            run_id=args.run_id,
            allow_dirty=args.allow_dirty,
        )
    except (AdapterBlockedError, ArchitectureIdentityMismatchError) as exc:
        print(json.dumps({"status": "BLOCKED_OR_REJECTED", "error": str(exc)}, indent=2))
        return 2

    print(
        json.dumps(
            {
                "run_id": res["run_id"],
                "run_dir": res["run_dir"],
                "identity_proof": res["identity_proof"],
                "summary": res["summary"],
            },
            indent=2,
        )
    )
    return 0


def _cmd_compare(run_dirs: list[str]) -> int:
    report = validate_run_comparison([Path(d) for d in run_dirs])
    print(json.dumps(report, indent=2))
    return 0 if report["comparable"] else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m benchmark", description="FinResolve Unified Benchmark Engine CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-architectures", help="List registered architectures and commit SHAs")
    sub.add_parser("datasets", help="Describe unified V2 + V3 dataset registry")

    p_val = sub.add_parser("validate", help="Validate dataset schemas, provenance, and preflight")
    p_val.add_argument("--split", default=None, help="Optional split filter")

    p_run = sub.add_parser("run", help="Run benchmark batch through Unified Benchmark Engine")
    p_run.add_argument("--architecture", default="deterministic", help="Architecture ID (deterministic, A0, A1, B, B_FINANCE_ONLY, C)")
    p_run.add_argument("--split", default="development", help="Dataset split")
    p_run.add_argument("--suite", default=None, help="Optional suite filter")
    p_run.add_argument("--mode", choices=["investigation", "recovery", "monitoring"], default="investigation")
    p_run.add_argument("--environment", choices=["simulator", "ministore", "postgres"], default="simulator")
    p_run.add_argument("--limit", type=int, default=None, help="Optional max tasks")
    p_run.add_argument("--run-id", default=None, help="Optional explicit run ID")
    p_run.add_argument("--allow-dirty", action="store_true", help="Allow dirty worktree for dev smoke only")

    p_cmp = sub.add_parser("compare", help="Validate fairness and compare two or more benchmark artifact runs")
    p_cmp.add_argument("--runs", nargs="+", required=True, help="Paths to artifact run directories")

    args = parser.parse_args(argv)
    if args.command == "list-architectures":
        return _cmd_list_architectures()
    if args.command == "datasets":
        return _cmd_datasets()
    if args.command == "validate":
        return _cmd_validate(args.split)
    if args.command == "run":
        return _cmd_run(args)
    if args.command == "compare":
        return _cmd_compare(args.runs)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
