"""Run matched CARO ablations with a shared, bounded API key-only Gemini pool."""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path

from benchmark import live_campaign
from benchmark.engine.datasets import UnifiedDatasetRegistry
from benchmark.live_gateway import PersistentRequestLedger, key_only_gateway_env
from benchmark.runtime_adapter.current_product_adapter import _ensure_backend_on_path
from benchmark.runtime_adapter.postgres_isolation import create_disposable_benchmark_db
from benchmark.runtime_adapter.vara_eval_runner import (
    _clear_backend_caches,
    _configure_env_for_disposable_db,
)
from run_benchmark import _build_live_auth, _build_preflight_status

ARMS = (
    ("V1", 1, True),
    ("CARO_SEQUENTIAL", 1, True),
    ("CARO_PARALLEL", 2, True),
    ("V6", 2, True),
    ("V0", 1, False),
    ("CARO_NO_LLM", 2, False),
)


def ledger(folder: Path) -> PersistentRequestLedger:
    return PersistentRequestLedger(folder / "model_requests.jsonl", folder / "quota_ledger.jsonl")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gemini-env", type=Path, required=True)
    parser.add_argument("--slot", type=int, required=True)
    parser.add_argument("--controlled-model", required=True)
    parser.add_argument("--task-file", type=Path, required=True)
    parser.add_argument("--split", default="validation")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prior-ledger", type=Path, action="append", default=[])
    parser.add_argument("--authorize-live", action="store_true", required=True)
    parser.add_argument("--confirm-free-tier", action="store_true", required=True)
    args = parser.parse_args()

    ids = json.loads(args.task_file.read_text(encoding="utf-8-sig"))
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        parser.error("--task-file must contain a JSON array of task IDs")
    records, contracts, _ = UnifiedDatasetRegistry().load_unified_catalog(
        dataset="combined", split=args.split,
    )
    eligible = {r.task_id for r in records
                if r.runtime_compatibility in {"SUPPORTED_PREFLIGHT", "SUPPORTED_VERIFIED"}
                and contracts.get(r.task_id) is not None}
    if len(set(ids)) != len(ids) or set(ids) - eligible:
        parser.error("Every task must be unique, compatible and have an Oracle contract")

    _ensure_backend_on_path()
    from app.ai_core.gemini_env_pool import environment_keys

    env = key_only_gateway_env(args.gemini_env)
    key = environment_keys(env).get(args.slot)
    if not key:
        parser.error("The chosen benchmark slot is missing")
    auth = _build_live_auth({}, authorize_live=True, confirm_free_tier=True,
                            preflight=_build_preflight_status({}), gemini_env_path=args.gemini_env,
                            key_only=True)
    if errors := auth.validate():
        parser.error(",".join(errors))

    if any(not (path / "model_requests.jsonl").is_file() for path in args.prior_ledger):
        parser.error("Each prior ledger directory must contain model_requests.jsonl")
    prior_ledgers = [ledger(path) for path in args.prior_ledger]
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "protocol.json").write_text(json.dumps({
        "task_ids": ids, "split": args.split, "seed": 29112026,
        "slot": args.slot, "controlled_model": args.controlled_model,
        "arms": [{"name": name, "supervisor_workers": n, "live": live} for name, n, live in ARMS],
        "local_limits": {"rpm": auth.quota_rpm, "tpm": auth.quota_tpm, "rpd": auth.quota_rpd},
    }, indent=2) + "\n", encoding="utf-8")

    for name in tuple(os.environ):
        if name.startswith(("GEMINI_API_KEY", "GEMINI_GATEWAY_", "GEMINI_BUDGET_")):
            os.environ.pop(name)
    os.environ.update({name: value for name, value in env.items() if name.startswith("GEMINI_GATEWAY_ENV_")})
    os.environ["GEMINI_API_KEYS"] = json.dumps({str(args.slot): key})
    logging.getLogger("httpx").setLevel(logging.WARNING)

    shared = create_disposable_benchmark_db(run_id="caro_comparison_pool")
    try:
        _configure_env_for_disposable_db(shared.db_url)
        for arm, workers, live in ARMS:
            print(json.dumps({"event": "ARM_START", "arm": arm, "n": len(ids)}), flush=True)
            options = {}
            if live:
                options.update(
                    provider_mode="LIVE_FREE_ONLY",
                    model_id="dynamic-native-router" if arm == "V6" else args.controlled_model,
                    auth_context=auth,
                    allow_key_only=True,
                    prior_ledgers=tuple(prior_ledgers),
                    shared_gateway_db=shared,
                )
            summary = live_campaign.run_unified_campaign(
                campaign_id=arm, campaigns_root=args.output, dataset="combined",
                split=args.split, task_ids=ids, seed=29112026, evaluation_arm=arm,
                supervisor_workers=workers, **options,
            )
            if live:
                prior_ledgers.append(ledger(args.output / arm))
            print(json.dumps({"event": "ARM_END", "arm": arm, "status": summary["campaign_status"],
                              "coverage": summary["coverage"]}), flush=True)
    finally:
        _clear_backend_caches()
        shared.drop()


if __name__ == "__main__":
    main()
