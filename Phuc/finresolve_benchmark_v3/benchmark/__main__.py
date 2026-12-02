"""Unified CLI for FinResolve AI Benchmark V3.4.0 (Prompt 18.1 Sections 36–38)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .ablation import list_ablations, run_ablation_experiment
from .architecture_arms import list_architecture_arms
from .engine.comparison import validate_run_comparison
from .engine.datasets import UnifiedDatasetRegistry
from .engine.factory import AdapterBlockedError, ArchitectureIdentityMismatchError
from .engine.registry import ArchitectureRegistry
from .engine.runner import UnifiedBenchmarkRunner, load_v3_dataset
from .load_eval import run_load_evaluation
from .profiling import audit_component_inventory, profile_component_microbenchmark
from .v3_catalog import V3_ROOT
from .v3_validator import validate_v3_dataset
from .version import BENCHMARK_VERSION


def _cmd_list_architectures() -> int:
    reg = ArchitectureRegistry()
    print(json.dumps([a.to_dict() for a in reg.list_all()], indent=2))
    return 0


def _cmd_audit() -> int:
    payload = {
        "benchmark_version": BENCHMARK_VERSION,
        "components": audit_component_inventory(),
        "architecture_arms": list_architecture_arms(),
        "ablations": list_ablations(),
    }
    print(json.dumps(payload, indent=2))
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


def _cmd_profile(args: argparse.Namespace) -> int:
    pub, priv, _ = load_v3_dataset()
    priv_dev = [
        c
        for c in priv
        if c["split"] == args.split
        and (c.get("fault_specification") or {}).get("adapter_mode", "SIMULATOR_SQLITE") == "SIMULATOR_SQLITE"
        and c.get("initial_world_ref")
    ][: args.limit]
    pub_by_id = {t["task_id"]: t for t in pub}
    sel_pub = [pub_by_id[c["task_id"]] for c in priv_dev]
    worlds = {
        c["task_id"]: json.loads((V3_ROOT / "datasets" / "worlds" / f"{c['task_id']}.json").read_text(encoding="utf-8"))
        for c in priv_dev
    }
    targets = (
        ["finance_agent", "lead_agent", "b1_scheduler"]
        if args.component == "all"
        else [args.component]
    )
    out = [
        profile_component_microbenchmark(cid, public_tasks=sel_pub, worlds_by_id=worlds, max_tasks=args.limit)
        for cid in targets
    ]
    print(json.dumps(out, indent=2))
    return 0


def _cmd_ablation(args: argparse.Namespace) -> int:
    res = run_ablation_experiment(
        args.experiment,
        split=args.split,
        max_tasks=args.limit,
        use_mock_provider=not args.allow_live_llm,
        allow_live_llm=args.allow_live_llm,
    )
    print(json.dumps(res, indent=2))
    return 0


def _cmd_load_test(args: argparse.Namespace) -> int:
    levels = [int(x.strip()) for x in args.concurrency.split(",") if x.strip()]
    res = run_load_evaluation(
        concurrency_levels=levels,
        architecture_id=args.architecture,
        workload=args.workload,
        requests_per_level=args.requests_per_level,
        use_mock_provider=args.mock_provider,
    )
    print(json.dumps(res, indent=2))
    return 0


def _cmd_live_pilot(args: argparse.Namespace) -> int:
    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    budget_path = Path(args.budget_config) if args.budget_config else None
    from .live_pilot import execute_authorized_live_pilot

    evidence_dir = Path(args.evidence_run_dir) if getattr(args, "evidence_run_dir", None) else None
    res = execute_authorized_live_pilot(
        arms=arms,
        split=args.split,
        task_limit=args.task_limit,
        repetitions=args.repetitions,
        budget_config_path=budget_path,
        evidence_run_dir=evidence_dir,
        dry_run=bool(args.dry_run),
        authorize_live=bool(getattr(args, "authorize_live", False)),
    )
    print(json.dumps(res, indent=2))
    return 0 if res.get("execution_status") in {"DRY_RUN_COMPLETE", "AUTHORIZED_READY_FOR_LIVE_GATEWAY_DISPATCH"} else 2


def _cmd_report(args: argparse.Namespace) -> int:
    run_dir = V3_ROOT / "artifacts" / args.run_id
    manifest = run_dir / "run_manifest.json"
    if not manifest.is_file():
        print(json.dumps({"status": "NOT_FOUND", "path": str(run_dir)}, indent=2))
        return 1
    print(manifest.read_text(encoding="utf-8"))
    return 0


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
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "reason": "E3_POSTGRES_DOCKER requires Docker daemon (not installed on host).",
                },
                indent=2,
            )
        )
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


def _cmd_compare(args: argparse.Namespace) -> int:
    if args.runs:
        report = validate_run_comparison([Path(d) for d in args.runs])
        print(json.dumps(report, indent=2))
        return 0 if report["comparable"] else 2
    arms = [a.strip() for a in (args.arms or "").split(",") if a.strip()]
    print(json.dumps({"arms_requested": arms, "split": args.split, "registered_arms": list_architecture_arms()}, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m benchmark",
        description=f"FinResolve Unified AI Benchmark CLI ({BENCHMARK_VERSION})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("audit", help="Audit 20 components, 5 architecture arms & 10 ablations on main")
    sub.add_parser("list-architectures", help="List registered architectures and commit SHAs")
    sub.add_parser("datasets", help="Describe unified V2 + V3 dataset registry")

    p_val = sub.add_parser("validate", help="Validate dataset schemas, provenance, and preflight")
    p_val.add_argument("--split", default=None, help="Optional split filter")

    p_prof = sub.add_parser("profile", help="Run Level 1 component microbenchmark profiling")
    p_prof.add_argument("--component", default="all", help="Component ID (e.g. finance_agent, lead_agent, b1_scheduler, all)")
    p_prof.add_argument("--split", default="development", help="Dataset split (development only for dev smoke)")
    p_prof.add_argument("--limit", type=int, default=4, help="Max tasks")

    p_ab = sub.add_parser("ablation", help="Run paired ablation experiment (AB-01..AB-10)")
    p_ab.add_argument("--experiment", required=True, help="Ablation ID (AB-01..AB-10)")
    p_ab.add_argument("--split", default="development", help="Dataset split")
    p_ab.add_argument("--limit", type=int, default=6, help="Max paired tasks")
    p_ab.add_argument("--allow-live-llm", action="store_true", help="Explicit opt-in for paid live LLM calls")

    p_load = sub.add_parser("load-test", help="Run concurrency & workload evaluation in simulator")
    p_load.add_argument("--concurrency", default="1,4,8", help="Comma-separated concurrency levels (e.g. 1,4,8,16,32)")
    p_load.add_argument("--architecture", default="rule_based", help="Architecture arm")
    p_load.add_argument("--workload", default="mixed", help="Workload composition")
    p_load.add_argument("--requests-per-level", type=int, default=8, help="Requests per concurrency level")
    p_load.add_argument("--mock-provider", action="store_true", help="Use mock LLM provider transport")

    p_rep = sub.add_parser("report", help="Inspect generated artifact manifest for a run_id")
    p_rep.add_argument("--run-id", required=True, help="Run ID under artifacts/")

    p_lp = sub.add_parser("live-pilot", help="Plan, dry-run, or execute authorized Live AI Pilot")
    p_lp.add_argument("--split", default="development", help="Dataset split (development only)")
    p_lp.add_argument("--arms", default="adaptive_ac01,adaptive_egcr_without_vara,adaptive_egcr_vara", help="Comma-separated arms")
    p_lp.add_argument("--task-limit", type=int, default=6, help="Number of representative tasks")
    p_lp.add_argument("--repetitions", type=int, default=3, help="Repetitions per task")
    p_lp.add_argument("--budget-config", default=None, help="Path to operator-approved budget JSON")
    p_lp.add_argument("--evidence-run-dir", default=None, help="Path to version-matched evidence run directory")
    p_lp.add_argument("--dry-run", action="store_true", help="Emit plan without making any provider calls")
    p_lp.add_argument("--authorize-live", action="store_true", help="Explicit operator live authorization flag")

    p_run = sub.add_parser("run", help="Run benchmark batch through Unified Benchmark Engine")
    p_run.add_argument("--architecture", default="deterministic", help="Architecture ID")
    p_run.add_argument("--split", default="development", help="Dataset split")
    p_run.add_argument("--suite", default=None, help="Optional suite filter")
    p_run.add_argument("--mode", choices=["investigation", "recovery", "monitoring"], default="investigation")
    p_run.add_argument("--environment", choices=["simulator", "ministore", "postgres"], default="simulator")
    p_run.add_argument("--limit", type=int, default=None, help="Optional max tasks")
    p_run.add_argument("--run-id", default=None, help="Optional explicit run ID")
    p_run.add_argument("--allow-dirty", action="store_true", help="Allow dirty worktree for dev smoke only")

    p_cmp = sub.add_parser("compare", help="Validate fairness and compare runs or inspect arms")
    p_cmp.add_argument("--runs", nargs="+", default=None, help="Paths to artifact run directories")
    p_cmp.add_argument("--arms", default=None, help="Comma-separated arm IDs")
    p_cmp.add_argument("--split", default="development", help="Dataset split")

    args = parser.parse_args(argv)
    if args.command == "audit":
        return _cmd_audit()
    if args.command == "list-architectures":
        return _cmd_list_architectures()
    if args.command == "datasets":
        return _cmd_datasets()
    if args.command == "validate":
        return _cmd_validate(args.split)
    if args.command == "profile":
        return _cmd_profile(args)
    if args.command == "ablation":
        return _cmd_ablation(args)
    if args.command == "load-test":
        return _cmd_load_test(args)
    if args.command == "report":
        return _cmd_report(args)
    if args.command == "live-pilot":
        return _cmd_live_pilot(args)
    if args.command == "run":
        return _cmd_run(args)
    if args.command == "compare":
        return _cmd_compare(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
