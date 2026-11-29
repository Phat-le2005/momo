"""Publish aggregate evidence from local runs, never raw trials, keys or gold."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


RUNS = [
    ("rules_development", "reliability_rules_dev_v4_20261129", "VALID_DEVELOPMENT", None),
    ("gemini_smoke", "reliability_gemini_smoke_v3_20261129", "VALID_DEVELOPMENT_SAMPLE", None),
    ("gemini_validation_v4", "reliability_gemini_validation_v4_20261129", "PARTIAL_EXPOSED_ENGINEERING_REGRESSION", "Daily provider quota; not held-out accuracy"),
    ("quarantined_v2_smoke", "reliability_gemini_smoke_20261129", "QUARANTINED", "Expiry fixture depended on read count; driver request identity depended on policy retrieval"),
    ("quarantined_v3_validation", "reliability_gemini_validation_v3_20261129", "QUARANTINED", "Stale source-version event depended on read count; validation exposed during harness debugging"),
]


def capture(root):
    records = []
    for label, name, status, reason in RUNS:
        directory = root / "runs" / name
        report = read(directory / "report.json")
        manifest = read(directory / "run_manifest.json")
        config = manifest["configuration"]
        row = {"label": label, "run_id": report["run_id"], "local_run_name": name,
               "evidence_status": status, "reason": reason,
               "split": report["split"], "mode": report["mode"],
               "metrics": report["metrics"], "per_family": report["per_family"],
               "run_integrity": report["run_integrity"],
               "configuration": {k: config.get(k) for k in ["data_id", "code_hash", "model_name", "model_provider", "trials", "seed", "timeout", "model_timeout", "min_model_interval", "provider_retries", "max_output_tokens", "thinking_level"]},
               "report_sha256": hashlib.sha256((directory / "report.json").read_bytes()).hexdigest()}
        ledger = directory / "provider_ledger.json"
        if ledger.exists():
            calls = read(ledger)["calls"]
            row["provider_usage"] = {"generation_attempts": len(calls),
                "http_200": sum(c.get("http_status") == 200 for c in calls),
                "known_tokens": sum(c.get("total_tokens") or 0 for c in calls),
                "usage_unknown_calls": sum(c.get("total_tokens") is None for c in calls),
                "known_estimated_usd": round(sum(c.get("estimated_cost_usd") or 0 for c in calls), 10),
                "committed_estimated_usd": round(sum(c["charge_cost_usd"] for c in calls), 10)}
            row["provider_ledger_sha256"] = hashlib.sha256(ledger.read_bytes()).hexdigest()
        records.append(row)
    campaign = root / "campaigns/reliability_20261129_v1"
    selection = set(read(campaign / "development_20_selection.json")["case_ids"])
    families = defaultdict(lambda: {"requested": 0, "successes": 0})
    for file in (root / "runs/reliability_rules_dev_v4_20261129/trials").glob("*.json"):
        row = read(file)
        if row["case_id"] in selection:
            families[row["family_id"]]["requested"] += 1
            families[row["family_id"]]["successes"] += int(row["grade"]["pass"])
    assert sum(r["requested"] for r in families.values()) == 20
    return {"prepared_date": "2026-11-29", "scope": "CURATED_HISTORICAL_AGGREGATES_NOT_CURRENT_MAIN_CERTIFICATION",
            "raw_runs_distributed": False, "billing_verified": False,
            "measurement_warning": "Historical app snapshot included local Console work not part of this delivery. New main checks are recorded separately; these scores are not reruns on the delivered Git tree.",
            "records": records, "paired_rules_20": dict(families),
            "paired_case_ids_sha256": hashlib.sha256(json.dumps(sorted(selection),ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest(),
            "paired_comparison": "Same 20 development tasks/10 roots, one trial/task, rules 60s wall budget vs Gemini 480s. Descriptive, no independent-task CI.",
            "execution_checks": {"historical_backend_tests": 257, "historical_benchmark_tests": 27,
                "historical_mutation_controls": 24, "historical_browser_tests": 7,
                "browser_fixture_cases": 6, "browser_real_mock_api_cases": 1,
                "physical_device_tested": False},
            "provider_block": {k: read(campaign / "provider_daily_quota_block.json")[k] for k in ["status", "model", "observed_http_status", "provider_daily_limit", "provider_estimated_retry_at_vietnam", "estimate_not_guarantee"]},
            "locked_test": {"requested_corpus_tasks": 200, "executed_tasks": 0, "status": "NOT_RUN"}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--local-benchmark-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = capture(args.local_benchmark_root.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"records": len(result["records"]), "raw_traces_included": False}))
