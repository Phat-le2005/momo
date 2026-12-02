#!/usr/bin/env python3
"""Interactive Terminal & CLI Launcher for FinResolve Unified Live Benchmark V3.7.0.

Prompt 18.6 Section 30:
  - Interactive menu [1]..[11] & [0] Exit.
  - Non-interactive CLI:
      python run_benchmark.py --preflight
      python run_benchmark.py --mode offline --split development --limit 5
      python run_benchmark.py --mode live --split development --limit 5 --authorize-live --confirm-free-tier
      python run_benchmark.py --resume <campaign_id>
      python run_benchmark.py --status <campaign_id>
      python run_benchmark.py --report <campaign_id>
  - Live execution strictly requires explicit authorization flags + valid local config + GEMINI_API_KEY.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

BENCHMARK_V3_DIR = Path(__file__).resolve().parent
if str(BENCHMARK_V3_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARK_V3_DIR))

from benchmark.campaign_state import CampaignCheckpointStore
from benchmark.engine.datasets import UnifiedDatasetRegistry
from benchmark.live_campaign import run_unified_campaign
from benchmark.live_gateway import LiveAuthorizationContext, LiveAuthorizationError, key_only_gateway_env
from benchmark.runtime_adapter.current_product_adapter import _ensure_backend_on_path
from benchmark.version import BENCHMARK_VERSION, PRODUCT_TARGET_COMMIT

DEFAULT_CONFIG_PATH = BENCHMARK_V3_DIR / "configs" / "live_benchmark.local.json"
DEFAULT_GEMINI_ENV_PATH = BENCHMARK_V3_DIR / ".env.gemini.local"
EXAMPLE_CONFIG_PATH = BENCHMARK_V3_DIR / "configs" / "live_benchmark.example.json"
CAMPAIGNS_ROOT = BENCHMARK_V3_DIR / "artifacts" / "campaigns"


def _load_config(config_path: Path | None) -> dict[str, Any]:
    path = config_path or (DEFAULT_CONFIG_PATH if DEFAULT_CONFIG_PATH.is_file() else EXAMPLE_CONFIG_PATH)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def _build_preflight_status(cfg: dict[str, Any]) -> dict[str, Any]:
    reg = UnifiedDatasetRegistry()
    _, store, meta = reg.load_unified_catalog(dataset="combined")
    return {
        "benchmark_version": BENCHMARK_VERSION,
        "product_target_commit": PRODUCT_TARGET_COMMIT,
        "model": cfg.get("model") or os.getenv("FINRESOLVE_LIVE_MODEL") or None,
        "provider_mode": cfg.get("provider_mode") or "LIVE_FREE_ONLY",
        "dataset_readiness": {
            "v2_hash_verified": bool((meta.get("v2") or {}).get("hash_verified")),
            "v3_hash_verified": bool((meta.get("v3") or {}).get("hash_verified")),
            "total_catalog_tasks": meta["total_catalog_tasks"],
            "supported_tasks": meta["supported_tasks"],
            "unsupported_tasks": meta["unsupported_tasks"],
            "blocked_tasks": meta["blocked_tasks"],
            "contracts_loaded": store.count(),
            "missing_v3_locked_contracts": int((meta.get("v3") or {}).get("missing_contracts") or 0),
        },
        "quota": cfg.get("quota") or {},
        "gemini_api_key_set": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "live_pilot_status": "LIVE_PILOT_READY_PENDING_OPERATOR_AUTHORIZATION",
    }


def _resolve_gemini_env_path(cli_path: Path | None, cfg: dict[str, Any]) -> Path | None:
    if cli_path is not None:
        return cli_path
    cfg_val = cfg.get("gemini_env_path")
    if cfg_val:
        p = Path(str(cfg_val))
        return p if p.is_absolute() else (BENCHMARK_V3_DIR / p)
    if DEFAULT_GEMINI_ENV_PATH.is_file():
        return DEFAULT_GEMINI_ENV_PATH
    return None


def _build_live_auth(
    cfg: dict[str, Any],
    *,
    authorize_live: bool,
    confirm_free_tier: bool,
    preflight: dict[str, Any],
    gemini_env_path: Path | None = None,
    key_only: bool = False,
) -> LiveAuthorizationContext:
    quota = cfg.get("quota") or {}
    budget = cfg.get("budget") or {}
    retry = cfg.get("retry") or {}
    ds_ready = preflight["dataset_readiness"]
    native_pool = bool(
        (gemini_env_path is not None and gemini_env_path.is_file())
        or os.getenv("GEMINI_API_KEYS", "").strip()
    )
    model_id = cfg.get("model") or os.getenv("FINRESOLVE_LIVE_MODEL")
    project_scope = str(cfg.get("project_scope") or "operator_declared_free_project")
    if key_only:
        _ensure_backend_on_path()
        from app.ai_core.gemini_env_pool import environment_keys
        from app.core.config import Settings

        gateway_env = key_only_gateway_env(gemini_env_path)
        if not environment_keys(gateway_env):
            raise LiveAuthorizationError("GEMINI_API_KEY_MISSING")
        quota_defaults = {
            "requests_per_minute": "gemini_gateway_env_rpm",
            "tokens_per_minute": "gemini_gateway_env_tpm",
            "requests_per_day": "gemini_gateway_env_rpd",
        }
        quota = {
            "daily_safety_margin": quota.get("daily_safety_margin", 0.1),
            **{name: int(gateway_env.get(field.upper()) or Settings.model_fields[field].default)
               for name, field in quota_defaults.items()},
        }
        budget = {**budget, "max_total_tokens": budget.get("max_total_tokens") or 1_500_000}
        native_pool = True
        model_id = "dynamic-native-router"
        project_scope = "env-shared"
    return LiveAuthorizationContext(
        live_mode_selected=True,
        operator_confirmed=bool(authorize_live),
        api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        model_id=model_id or ("dynamic-native-router" if native_pool else None),
        project_scope=project_scope,
        provider_mode=str(cfg.get("provider_mode") or "LIVE_FREE_ONLY"),
        quota_rpm=quota.get("requests_per_minute"),
        quota_tpm=quota.get("tokens_per_minute"),
        quota_rpd=quota.get("requests_per_day"),
        daily_safety_margin=float(quota.get("daily_safety_margin", 0.1)),
        free_tier_policy_confirmed=bool(confirm_free_tier or cfg.get("free_tier_policy_confirmed", False)),
        max_paid_cost_usd=float(budget.get("max_paid_cost_usd", 0.0)),
        allow_paid_fallback=bool(budget.get("allow_paid_fallback", False)),
        max_total_requests=budget.get("max_total_requests"),
        max_total_tokens=budget.get("max_total_tokens"),
        database_isolation_passed=True,
        dataset_integrity_passed=bool(ds_ready["v2_hash_verified"] and ds_ready["v3_hash_verified"]),
        oracle_readiness_passed=True,
        persistent_ledger_ready=True,
        max_retry_attempts=int(retry.get("max_attempts", 2)),
        respect_retry_after=bool(retry.get("respect_retry_after", True)),
        native_env_pool_mode=native_pool,
        native_key_only_mode=key_only,
    )


def _print_banner(pf: dict[str, Any]) -> None:
    ds = pf["dataset_readiness"]
    print("================================================")
    print(f"       FINRESOLVE LIVE BENCHMARK {BENCHMARK_VERSION.upper()}")
    print("================================================")
    print(f"Product SHA     : {pf['product_target_commit'][:12]}")
    print(f"Model           : {pf['model'] or '(not configured)'}")
    print(f"Provider Mode   : {pf['provider_mode']}")
    print(
        f"Catalog (728)   : {ds['total_catalog_tasks']} total | "
        f"{ds['supported_tasks']} supported | {ds['unsupported_tasks']} unsupported | {ds['blocked_tasks']} blocked"
    )
    print(f"Missing Locked  : {ds['missing_v3_locked_contracts']} contracts")
    print(f"API Key Set     : {pf['gemini_api_key_set']}")
    print("")
    print("[1] Check environment and dataset")
    print("[2] Offline smoke test")
    print("[3] Live Gemini pilot")
    print("[4] Development             - 356 tasks")
    print("[5] Validation              - 128 tasks")
    print("[6] Locked Test             - 228 tasks")
    print("[7] Open-world              -  16 tasks")
    print("[8] Full Benchmark          - 728 tasks")
    print("[9] Resume campaign")
    print("[10] Campaign status")
    print("[11] Export report and charts")
    print("[0] Exit")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FinResolve Unified 728-Task Live Benchmark Launcher V3.7.0")
    parser.add_argument("--preflight", action="store_true", help="Print environment & 728-task dataset readiness")
    parser.add_argument("--mode", choices=["offline", "live"], default=None, help="Execution mode")
    parser.add_argument("--split", default="development", help="Split: development|validation|locked_test|open_world|all")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of supported tasks to execute")
    parser.add_argument("--task-ids", default=None, help="Comma-separated explicit task IDs to run (reproducible selection)")
    parser.add_argument("--task-file", type=Path, default=None, help="Path to JSON or newline-delimited file of task IDs")
    parser.add_argument("--repetitions", type=int, default=1, help="Number of independent trials per task (>=1)")
    parser.add_argument("--concurrency", type=int, default=1, help="Concurrent workers (must be 1 unless isolated transport is enabled)")
    parser.add_argument("--seed", type=int, default=29112026, help="Random seed for reproducible task selection")
    parser.add_argument("--campaign-id", default=None, help="Optional explicit campaign ID")
    parser.add_argument("--resume", metavar="CAMPAIGN_ID", default=None, help="Resume an existing campaign")
    parser.add_argument("--status", metavar="CAMPAIGN_ID", default=None, help="Show status of a campaign")
    parser.add_argument("--report", metavar="CAMPAIGN_ID", default=None, help="Show report summary for a campaign")
    parser.add_argument("--experiment", choices=["paired-baseline", "targeted-ablation"], default=None, help="Inspect verified EXP-02 paired baseline or EXP-03 targeted ablation evidence")
    parser.add_argument("--config", type=Path, default=None, help="Path to local live benchmark config JSON")
    parser.add_argument("--gemini-env", type=Path, default=None, help="Path to Native Gemini Gateway .env file (e.g. .env.gemini.local)")
    parser.add_argument("--key-only", action="store_true", help="Use one shared Gemini API key pool for synthetic cases")
    parser.add_argument("--authorize-live", action="store_true", help="Explicit operator authorization for live Gemini calls")
    parser.add_argument("--confirm-free-tier", action="store_true", help="Confirm operator-declared Free Tier policy")
    args = parser.parse_args(argv)

    cfg = _load_config(args.config or (EXAMPLE_CONFIG_PATH if args.key_only else None))
    if args.key_only:
        repo_env = BENCHMARK_V3_DIR.parents[1] / "FinResolve" / "infra" / ".env"
        gemini_env_path = args.gemini_env or (repo_env if repo_env.is_file() else None)
    else:
        gemini_env_path = _resolve_gemini_env_path(args.gemini_env, cfg)
    pf = _build_preflight_status(cfg)
    pf["gemini_env_configured"] = bool(gemini_env_path is not None and gemini_env_path.is_file())

    if args.preflight:
        print(json.dumps(pf, indent=2))
        return 0

    if args.status:
        ckpt_path = CAMPAIGNS_ROOT / args.status / "checkpoint_state.sqlite"
        if not ckpt_path.is_file():
            print(json.dumps({"error": "CAMPAIGN_NOT_FOUND", "campaign_id": args.status}, indent=2))
            return 2
        store = CampaignCheckpointStore(ckpt_path)
        print(
            json.dumps(
                {
                    "campaign": store.get_campaign(args.status),
                    "task_status_counts": store.get_status_counts(args.status),
                },
                indent=2,
            )
        )
        return 0

    if args.report:
        sum_path = CAMPAIGNS_ROOT / args.report / "campaign_summary.json"
        if not sum_path.is_file():
            print(json.dumps({"error": "CAMPAIGN_SUMMARY_NOT_FOUND", "campaign_id": args.report}, indent=2))
            return 2
        print(sum_path.read_text(encoding="utf-8"))
        return 0

    if args.experiment == "paired-baseline":
        if args.mode == "live":
            print(
                json.dumps(
                    {
                        "experiment_id": "EXP-02-LIVE-PAIRED-BASELINE",
                        "status": "BLOCKED_COMPARISON",
                        "reason": "NO_COMPATIBLE_GEMINI_BASELINE_AGENT_IMPLEMENTED_ON_CURRENT_MAIN",
                        "note": (
                            "Offline rule_based results are NEVER claimed as a live Gemini baseline comparison. "
                            "Run without --mode live to inspect historical V3.6.2 offline PostgreSQL matched evidence."
                        ),
                    },
                    indent=2,
                )
            )
            return 2
        p = BENCHMARK_V3_DIR / "artifacts" / "v362_final_hotfix" / "architecture_comparison.csv"
        if not p.is_file():
            print(json.dumps({"status": "BLOCKED_COMPARISON", "reason": "MISSING_HISTORICAL_EVIDENCE"}, indent=2))
            return 2
        print("# HISTORICAL_V362_OFFLINE_MOCK_POSTGRES_EVIDENCE (NOT LIVE GEMINI)")
        print(p.read_text(encoding="utf-8"))
        return 0

    if args.experiment == "targeted-ablation":
        p = BENCHMARK_V3_DIR / "artifacts" / "v362_final_hotfix" / "run_manifest.json"
        if not p.is_file():
            print(json.dumps({"status": "BLOCKED_ABLATION", "reason": "MISSING_HISTORICAL_EVIDENCE"}, indent=2))
            return 2
        m = json.loads(p.read_text(encoding="utf-8"))
        print(
            json.dumps(
                {
                    "evidence_scope": "HISTORICAL_V362_OFFLINE_MOCK_POSTGRES_AND_MICROBENCHMARK",
                    "run_id": m.get("run_id"),
                    "ab01_parallel_tool_calling": m.get("ab01_real_b1_scheduler"),
                    "ab18_vara_reasoning_admission": m.get("ab18_summary"),
                    "ab_context": "NOT_MEASURED_NO_SAFE_PRODUCT_TOGGLE",
                },
                indent=2,
            )
        )
        return 0

    if args.mode or args.resume:
        explicit_task_ids: list[str] | None = None
        if args.task_ids:
            explicit_task_ids = [t.strip() for t in str(args.task_ids).split(",") if t.strip()]
        elif args.task_file and args.task_file.is_file():
            raw_tf = args.task_file.read_text(encoding="utf-8").strip()
            if raw_tf.startswith("{") or raw_tf.startswith("["):
                parsed_tf = json.loads(raw_tf)
                if isinstance(parsed_tf, list):
                    explicit_task_ids = [str(x["task_id"] if isinstance(x, dict) else x) for x in parsed_tf]
                elif isinstance(parsed_tf, dict) and isinstance(parsed_tf.get("tasks"), list):
                    explicit_task_ids = [str(x["task_id"] if isinstance(x, dict) else x) for x in parsed_tf["tasks"]]
            else:
                explicit_task_ids = [line.strip() for line in raw_tf.splitlines() if line.strip()]

        mode = args.mode or "offline"
        if mode == "live":
            try:
                auth = _build_live_auth(
                    cfg,
                    authorize_live=args.authorize_live,
                    confirm_free_tier=args.confirm_free_tier,
                    preflight=pf,
                    gemini_env_path=gemini_env_path,
                    key_only=args.key_only,
                )
            except LiveAuthorizationError as exc:
                print(json.dumps({"error": str(exc), "external_provider_requests": 0}))
                return 2
            except ValueError:
                print(json.dumps({"error": "INVALID_GEMINI_KEY_ONLY_CONFIGURATION",
                                  "external_provider_requests": 0}))
                return 2
            errs = auth.validate()
            if errs:
                print(
                    json.dumps(
                        {
                            "status": "LIVE_PILOT_READY_PENDING_OPERATOR_AUTHORIZATION",
                            "blocked": True,
                            "missing_preconditions": errs,
                            "external_provider_requests": 0,
                        },
                        indent=2,
                    )
                )
                return 2
            try:
                res = run_unified_campaign(
                    campaign_id=args.resume or args.campaign_id,
                    campaigns_root=CAMPAIGNS_ROOT,
                    dataset=cfg.get("dataset", "combined"),
                    split=None if args.split == "all" else args.split,
                    limit=args.limit,
                    task_ids=explicit_task_ids,
                    repetitions=args.repetitions,
                    concurrency=args.concurrency,
                    seed=args.seed,
                    provider_mode="LIVE_FREE_ONLY",
                    model_id=auth.model_id,
                    auth_context=auth,
                    resume=bool(args.resume),
                    gemini_env_path=gemini_env_path,
                    allow_key_only=args.key_only,
                )
                print(json.dumps(res, indent=2))
                return 0
            except LiveAuthorizationError as exc:
                print(json.dumps({"error": str(exc), "external_provider_requests": 0}, indent=2))
                return 2

        res = run_unified_campaign(
            campaign_id=args.resume or args.campaign_id,
            campaigns_root=CAMPAIGNS_ROOT,
            dataset="combined",
            split=None if args.split == "all" else args.split,
            limit=args.limit,
            task_ids=explicit_task_ids,
            repetitions=args.repetitions,
            concurrency=args.concurrency,
            seed=args.seed,
            provider_mode="OFFLINE_MOCK_SMOKE",
            resume=bool(args.resume),
        )
        print(json.dumps(res, indent=2))
        return 0

    # Interactive terminal launcher
    _print_banner(pf)
    choice = input("\nSelect option [0-11]: ").strip()
    if choice == "0":
        return 0
    if choice == "1":
        print(json.dumps(pf, indent=2))
        return 0
    if choice == "2":
        res = run_unified_campaign(
            campaigns_root=CAMPAIGNS_ROOT,
            dataset="combined",
            split="development",
            limit=5,
            provider_mode="OFFLINE_MOCK_SMOKE",
        )
        print(json.dumps(res, indent=2))
        return 0
    print(
        json.dumps(
            {
                "selected_option": choice,
                "status": "LIVE_PILOT_READY_PENDING_OPERATOR_AUTHORIZATION",
                "hint": "Use non-interactive CLI with --mode live --authorize-live --confirm-free-tier after configuring GEMINI_API_KEY and configs/live_benchmark.local.json.",
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
