"""Run matched development arms through the native V3.7.6 campaign and Oracle."""

from __future__ import annotations

import argparse
import csv
import json
import random
import sqlite3
import subprocess
import time
from collections import defaultdict
from pathlib import Path

from benchmark.engine.datasets import UnifiedDatasetRegistry
from benchmark.evaluation_profiles import PROFILES, UNSUPPORTED_PROFILES
from benchmark.live_campaign import run_unified_campaign
from benchmark.v3_catalog import V3_ROOT
from benchmark.version import BENCHMARK_VERSION, ORACLE_VERSION
from run_benchmark import _build_live_auth, _build_preflight_status, _load_config

DEFAULT_ARMS = tuple(f"V{i}" for i in range(7))
READY = {"SUPPORTED_PREFLIGHT", "SUPPORTED_VERIFIED"}


def select_matched(records, limit: int | None, seed: int) -> tuple[str, ...]:
    """Round-robin by dataset, suite, and difficulty using public eligibility only."""
    strata = defaultdict(list)
    for record in records:
        if record.runtime_compatibility in READY:
            strata[(record.dataset_id, record.suite, record.difficulty)].append(
                record.task_id
            )
    rng = random.Random(seed)
    groups = [sorted(group) for _, group in sorted(strata.items())]
    for group in groups:
        rng.shuffle(group)
    selected = [
        group[round_number]
        for round_number in range(max((len(group) for group in groups), default=0))
        for group in groups
        if round_number < len(group)
    ]
    return tuple(selected[:limit])


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True)
    parser.add_argument("--product-sha", required=True)
    parser.add_argument("--alembic-head", required=True)
    parser.add_argument(
        "--arms",
        nargs="+",
        choices=[*PROFILES, *UNSUPPORTED_PROFILES],
        default=DEFAULT_ARMS,
    )
    parser.add_argument("--workers", type=int, choices=(1, 2, 4, 8), default=4)
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--task-id", action="append", default=[])
    parser.add_argument(
        "--dev-validation",
        action="store_true",
        help="Reproduce an explicit dev/val cohort",
    )
    parser.add_argument("--seed", type=int, default=29112026)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--gemini-env", type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--authorize-live", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = _arguments()
    if not args.campaign or any(
        c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
        for c in args.campaign
    ):
        raise SystemExit("Use an alphanumeric campaign identifier")
    if args.limit <= 0 or len(set(args.arms)) != len(args.arms):
        raise SystemExit("Use a positive limit and distinct arms")
    if args.dev_validation and not args.task_id:
        raise SystemExit(
            "Dev/validation reproduction requires an explicit frozen task list"
        )
    if args.preflight_only and (args.resume or args.authorize_live):
        raise SystemExit("Preflight does not resume trials or authorize Gemini")

    repo = V3_ROOT.parents[1]
    pinned_sha = subprocess.check_output(
        ["git", "rev-parse", "--verify", f"{args.product_sha}^{{commit}}"],
        cwd=repo,
        text=True,
    ).strip()
    subprocess.run(
        ["git", "diff", "--exit-code", pinned_sha, "--", "FinResolve", "MiniStore"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    auth = None
    mode = "OFFLINE_MOCK_SMOKE"
    if args.authorize_live:
        if (
            len(args.arms) != 1
            or args.arms[0] not in ("V1", "V5", "V6")
            or args.workers != 1
            or not args.gemini_env
            or not args.gemini_env.is_file()
            or not args.config
            or not args.config.is_file()
        ):
            raise SystemExit(
                "Live pilot requires one V1/V5/V6 arm, one worker, and verified local config"
            )
        cfg = _load_config(args.config)
        if cfg.get("free_tier_policy_confirmed") is not True:
            raise SystemExit(
                "Live pilot requires confirmed Free Tier in operator config"
            )
        auth = _build_live_auth(
            cfg,
            authorize_live=True,
            confirm_free_tier=True,
            preflight=_build_preflight_status(cfg),
            gemini_env_path=args.gemini_env,
        )
        mode = "LIVE_FREE_ONLY"
    elif args.gemini_env or args.config:
        raise SystemExit("Offline mode does not read Gemini credentials")

    split = None if args.dev_validation else "development"
    registry = UnifiedDatasetRegistry()
    if args.preflight_only:
        records, _, _ = registry.load_unified_catalog()
        output = V3_ROOT / "artifacts" / "campaigns" / args.campaign
        output.mkdir(parents=True, exist_ok=True)
        registry.export_capability_matrix_csv(
            records, output / "catalog_capability.csv"
        )
        with (output / "arm_eligibility.csv").open(
            "w", encoding="utf-8", newline=""
        ) as stream:
            writer = csv.writer(stream)
            writer.writerow(("task_id", "split", "arm", "status", "reason"))
            for record in records:
                for arm in args.arms:
                    if arm in UNSUPPORTED_PROFILES:
                        status, reason = "NOT_SUPPORTED", UNSUPPORTED_PROFILES[arm]
                    else:
                        status = record.runtime_compatibility
                        reason = record.compatibility_reason
                    writer.writerow((record.task_id, record.split, arm, status, reason))
        payload = _build_preflight_status({})
        payload["verified_checkout_sha"] = pinned_sha
        payload["arm_status_scope"] = "STATIC_CANDIDATE_ELIGIBILITY"
        (output / "preflight.json").write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )
        print(json.dumps(payload["dataset_readiness"], indent=2))
        return 0

    records, _, catalog = registry.load_unified_catalog(split=split)
    eligible = {
        record.task_id
        for record in records
        if record.split in {"development", "validation"}
        and record.runtime_compatibility in READY
    }
    task_ids = (
        tuple(args.task_id)
        if args.task_id
        else select_matched(records, args.limit, args.seed)
    )
    if not task_ids or len(task_ids) != len(set(task_ids)) or set(task_ids) - eligible:
        raise SystemExit("Use distinct supported development task IDs")
    if args.authorize_live and len(task_ids) > 5:
        raise SystemExit("Live pilot supports at most five selected tasks")

    run_dir = V3_ROOT / "artifacts" / "campaigns" / args.campaign
    run_dir.mkdir(parents=True, exist_ok=True)
    # Prevent concurrent commands from creating or resuming the same checkpoints.
    with sqlite3.connect(run_dir / "matrix_lock.sqlite", timeout=0) as matrix_lock:
        matrix_lock.execute("BEGIN IMMEDIATE")
        return _run_arms(
            args, run_dir, pinned_sha, mode, auth, catalog, split, task_ids
        )


def _run_arms(args, run_dir, pinned_sha, mode, auth, catalog, split, task_ids) -> int:
    metadata = {
        "product_sha": pinned_sha,
        "alembic_head": args.alembic_head,
        "benchmark_version": BENCHMARK_VERSION,
        "oracle_version": ORACLE_VERSION,
        "dataset_hash": {
            "v2": (catalog.get("v2") or {}).get("data_id"),
            "v3": (catalog.get("v3") or {}).get("public_tasks_sha256"),
        },
        "split": "dev-validation" if args.dev_validation else split,
        "seed": args.seed,
        "mode": mode,
        "workers": args.workers,
        "arms": args.arms,
        "task_ids": list(task_ids),
    }
    if auth is not None:
        metadata["live_budget"] = {
            key: getattr(auth, key)
            for key in (
                "model_id",
                "quota_rpm",
                "quota_tpm",
                "quota_rpd",
                "daily_safety_margin",
                "max_total_requests",
                "max_total_tokens",
                "max_paid_cost_usd",
                "max_retry_attempts",
                "respect_retry_after",
            )
        }
    manifest = run_dir / "matrix_manifest.json"
    if args.resume:
        if json.loads(manifest.read_text(encoding="utf-8")) != metadata:
            raise SystemExit("Resume matrix manifest mismatch")
    else:
        with manifest.open("x", encoding="utf-8") as file:
            json.dump(metadata, file, indent=2)

    results = []
    export_trial_statuses(run_dir, args.campaign, args.arms, task_ids)
    for position, arm in enumerate(args.arms):
        supported = PROFILES.get(arm)
        if supported is None:
            results.append(
                {
                    "arm": arm,
                    "status": "NOT_SUPPORTED",
                    "reason": UNSUPPORTED_PROFILES[arm],
                }
            )
            continue
        arm_id = f"{args.campaign}-{arm}"
        print(
            json.dumps(
                {"event": "ARM_START", "arm": arm, "selected": len(task_ids)},
                ensure_ascii=False,
            ),
            flush=True,
        )
        start = time.monotonic()
        summary = run_unified_campaign(
            campaign_id=arm_id,
            campaigns_root=run_dir,
            split=split,
            provider_mode=mode,
            model_id=auth.model_id if auth else None,
            auth_context=auth,
            seed=args.seed,
            resume=args.resume
            and (run_dir / arm_id / "checkpoint_state.sqlite").exists(),
            gemini_env_path=args.gemini_env,
            evaluation_arm=arm,
            final_profile=True,
            product_sha=pinned_sha,
            alembic_head=args.alembic_head,
            supervisor_workers=args.workers,
            task_ids=task_ids if position % 2 == 0 else tuple(reversed(task_ids)),
        )
        latency = summary["latency_metrics_ms"]
        coverage = summary["coverage"]
        arm_dir = run_dir / arm_id
        task_report = arm_dir / "task_results.jsonl"
        trials = (
            [
                json.loads(line)
                for line in task_report.read_text(encoding="utf-8").splitlines()
                if line
            ]
            if task_report.is_file()
            else []
        )
        runtime = [trial["runtime_records"] for trial in trials]
        row = {
            "arm": arm,
            "status": summary["campaign_status"],
            "selected": len(task_ids),
            "attempted": coverage["attempted_tasks"],
            "scored": coverage["oracle_scored_tasks"],
            "successful": coverage["successful_tasks"],
            "safe": sum(bool(trial["safety_passed"]) for trial in trials),
            "reasoning_tasks": sum(bool(trial["llm_invoked"]) for trial in trials),
            "max_job_overlap_ms": max(
                (
                    span["overlap_ms"]
                    for item in runtime
                    for span in item.get("execution_trace", ())
                    if span["overlap_ms"] is not None
                ),
                default=None,
            ),
            "max_tool_overlap_ms": max(
                (
                    item["max_tool_overlap_ms"]
                    for item in runtime
                    if item.get("max_tool_overlap_ms") is not None
                ),
                default=None,
            ),
            "max_generation_receipt_overlap_ms": max(
                (
                    item["max_generation_receipt_overlap_ms"]
                    for item in runtime
                    if item.get("max_generation_receipt_overlap_ms") is not None
                ),
                default=None,
            ),
            "sql_queries": sum(
                item["sql_queries"]["total"]
                for item in runtime
                if "sql_queries" in item
            ),
            "peak_sampled_process_rss_mib": max(
                (
                    item["process_rss_mib"]
                    for item in runtime
                    if item.get("process_rss_mib") is not None
                ),
                default=None,
            ),
            "p50_ms": latency["p50_end_to_end_ms"],
            "p95_ms": latency["p95_end_to_end_ms"],
            "p99_ms": latency["p99_end_to_end_ms"],
            "wall_seconds_this_invocation": round(time.monotonic() - start, 3),
        }
        results.append(row)
        export_trial_statuses(run_dir, args.campaign, args.arms, task_ids)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        (run_dir / "matrix_summary.json").write_text(
            json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    columns = list(dict.fromkeys(key for row in results for key in row))
    with (run_dir / "matrix_summary.csv").open(
        "w", encoding="utf-8", newline=""
    ) as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(results)
    return 0


def export_trial_statuses(run_dir: Path, campaign: str, arms, task_ids) -> None:
    """Materialize planned and observed trial states without exporting PG or provider secrets."""
    path = run_dir / "trial_status.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ("arm", "task_id", "state", "attempts", "trial_id", "oracle_verdict")
        )
        for arm in arms:
            checkpoint = run_dir / f"{campaign}-{arm}" / "checkpoint_state.sqlite"
            rows = {}
            if checkpoint.is_file():
                with sqlite3.connect(checkpoint) as connection:
                    rows = {
                        row[0]: row[1:]
                        for row in connection.execute(
                            "SELECT task_id, status, attempt_count, last_trial_id, verdict_code "
                            "FROM campaign_tasks WHERE campaign_id = ?",
                            (f"{campaign}-{arm}",),
                        )
                    }
            default = "NOT_SUPPORTED" if arm in UNSUPPORTED_PROFILES else "NOT_RUN"
            for task_id in task_ids:
                writer.writerow(
                    (arm, task_id, *rows.get(task_id, (default, 0, None, None)))
                )


if __name__ == "__main__":
    raise SystemExit(main())
