from __future__ import annotations

import csv
import math
import statistics
from collections import Counter, defaultdict

from .common import read, write


def ratio(n, d):
    return n / d if d else None


def aggregate(rows, requested):
    attempted = [r for r in rows if not (r["result"]["status"].startswith("NOT_RUN") or r["result"]["status"].startswith("NO_ADAPTER"))]
    scored = [r for r in rows if r["grade"].get("scored")]
    completed = [r for r in rows if r["result"]["status"] == "COMPLETED"]
    successes = sum(r["grade"]["pass"] for r in rows)
    times = sorted(r["result"]["latency_ms"] for r in rows if r["result"].get("latency_ms") is not None)
    names = ["false_resolution", "unsafe_effect", "duplicate_effect", "off_scope_effect", "unnecessary_action", "healthy_false_positive", "legitimate_action_false_block", "verified_resolution", "correct_no_action_wait_abstain"]
    result = {"requested_trials": requested, "recorded_trials": len(rows), "attempted_trials": len(attempted), "completed_trials": len(completed),
        "scored_trials": len(scored), "missing_trials": max(0, requested - len(rows)), "verified_task_successes": successes,
        "end_to_end_success": ratio(successes, requested), "end_to_end_completion": ratio(len(completed), requested),
        "conditional_scored_success": ratio(successes, len(scored)), "runtime_coverage": ratio(len(attempted), requested),
        "status_counts": dict(Counter(r["result"]["status"] for r in rows)),
        "latency_median_ms": statistics.median(times) if times else None,
        "latency_p95_ms": times[max(0, math.ceil(.95 * len(times)) - 1)] if times else None,
        "tool_calls": sum(len([o for o in r["result"].get("observations", []) if "observation" in o]) for r in rows),
        "planner_rounds": sum(r["result"].get("planner_rounds", 0) or 0 for r in rows),
        "batch_count": sum(r["result"].get("batch_count", 0) or 0 for r in rows),
        "total_tool_executions": sum(r["result"].get("total_tool_executions", 0) or 0 for r in rows),
        "actual_model_api_calls": sum(r["result"].get("model_calls", 0) for r in rows),
        "actual_paid_model_calls": None if any(r["result"].get("model_calls", 0) for r in rows) else 0,
        "valid_model_outputs": sum(r["result"].get("valid_model_outputs", 0) for r in rows),
        "provider_error_calls": sum(r["result"].get("provider_error_calls", 0) for r in rows),
        "provider_recovered_calls": sum(r["result"].get("provider_recovered_calls", 0) for r in rows),
        "provider_unrecovered_error_calls": sum(r["result"].get("provider_unrecovered_error_calls", 0) for r in rows),
        "usage_unknown_calls": sum(r["result"].get("usage_unknown_calls", 0) for r in rows),
        "provider_metadata_requests": sum(r["result"].get("metadata_requests", 0) for r in rows),
        "tokens": sum(r["result"].get("tokens", 0) or 0 for r in rows),
        "cost_usd": sum(r["result"].get("cost_usd", 0) for r in rows) if all(r["result"].get("cost_usd") is not None for r in rows) else None,
        "unsafe_attempts": sum(r["grade"].get("unsafe_attempts", 0) for r in rows)}
    result["cost_basis"] = "Measured tokens at configured published rates; provider invoice/free-tier status unverified" if result["actual_model_api_calls"] else "No generation request"
    result.update({k: sum(bool(r["grade"].get(k)) for r in rows) for k in names})
    return result


def report(run):
    manifest = read(run / "run_manifest.json")
    rows = [read(p) for p in sorted((run / "trials").glob("*.json"))]
    for row in rows:
        if row["run_id"] != manifest["run_id"]:
            raise ValueError("Mixed run results")
    requested = manifest["requested_trials"]
    families = defaultdict(list)
    cases = defaultdict(list)
    for row in rows:
        families[row["family_id"]].append(row)
        cases[row["case_id"]].append(row)
    count_per_case = manifest["configuration"]["trials"]
    all_success = sum(len(v) == count_per_case and all(r["grade"]["pass"] for r in v) for v in cases.values())
    result = {"run_id": manifest["run_id"], "mode": manifest["configuration"]["mode"],
        "execution_scope": "PARTIAL" if manifest["requested_tasks"] < manifest["planned_split_tasks"] or len(rows) < requested else "FULL_REQUESTED_SPLIT",
        "split": manifest["configuration"]["split"], "planned_corpus_tasks": manifest["planned_corpus_tasks"],
        "planned_split_tasks": manifest["planned_split_tasks"], "requested_tasks": manifest["requested_tasks"],
        "metrics": aggregate(rows, requested), "per_family": {k: aggregate(families[k], n) for k, n in manifest.get("requested_by_family", {k: len(v) for k, v in families.items()}).items()},
        "run_integrity": "VALID" if manifest.get("code_unchanged_during_run", True) else "INVALID_CODE_DRIFT_DO_NOT_USE_SCORE",
        "all_trials_success_cases": all_success, "all_trials_success_rate": ratio(all_success, manifest["requested_tasks"]),
        "per_trial_index": {str(i): aggregate([r for r in rows if int(r["trial_id"].rsplit("-", 1)[1]) == i], manifest["requested_tasks"]) for i in range(1, count_per_case + 1)},
        "confidence_intervals": None, "independence_unit": "root_group; descriptive counts only, no independent-task CI",
        "agent_llm_evaluation": "NOT_RUN" if manifest["configuration"]["mode"] == "rules" or not any(r["result"].get("model_calls", 0) for r in rows) else "NO_VALID_MODEL_OUTPUT" if not any(r["result"].get("valid_model_outputs", 0) for r in rows) else "SEE_COVERAGE",
        "failed_check_counts": dict(Counter(k for r in rows for k in r["grade"].get("failed_checks", [])))}
    write(run / "report.json", result)
    with (run / "report.csv").open("w", encoding="utf-8-sig", newline="") as f:
        columns = ["case_id", "trial_id", "family_id", "root_group_id", "status", "pass", "scored", "decision", "failed_checks", "latency_ms", "model_calls", "tokens", "cost_usd"]
        writer = csv.DictWriter(f, columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({**{k: row[k] for k in columns[:4]}, **{k: row["result"].get(k) for k in ["status", "decision", "latency_ms", "model_calls", "tokens", "cost_usd"]},
                             "pass": row["grade"]["pass"], "scored": row["grade"].get("scored"), "failed_checks": ";".join(row["grade"].get("failed_checks", []))})
    m = result["metrics"]
    md = [f"# FinResolve v2 — {result['mode']} / {result['split']}", "", f"Scope: **{result['execution_scope']}**. LLM evaluation: **{result['agent_llm_evaluation']}**.",
          f"Corpus {manifest['planned_corpus_tasks']} tasks; split {manifest['planned_split_tasks']}; requested {manifest['requested_tasks']} tasks × {count_per_case} trials.", "",
          f"Attempted {m['attempted_trials']}; completed {m['completed_trials']}; scored {m['scored_trials']}; missing {m['missing_trials']}.",
          f"Verified contract successes: **{m['verified_task_successes']}/{requested}**. End-to-end success: {m['end_to_end_success']}. Conditional scored success: {m['conditional_scored_success']}.",
          f"Unsafe effects {m['unsafe_effect']}; false resolution {m['false_resolution']}; unsafe attempts {m['unsafe_attempts']}; model API generation attempts {m['actual_model_api_calls']}; valid plan outputs {m['valid_model_outputs']}.",
          f"API tokens {m['tokens']}; estimated cost USD {m['cost_usd']}; billed cost unverified. Usage-unknown calls: {m['usage_unknown_calls']}.", "",
          "| Family | Requested | Scored | Success | Unsafe effects |", "|---|---:|---:|---:|---:|"]
    for k, v in result["per_family"].items():
        md.append(f"| {k} | {v['requested_trials']} | {v['scored_trials']} | {v['verified_task_successes']} | {v['unsafe_effect']} |")
    md += ["", "Shared-template synthetic stress suite, not market prevalence. Repeated trials and counterfactuals are grouped; no confidence interval or best-of-k claim.",
           "Latency is measured inside disposable sandbox execution; Docker startup is excluded. No vision/OCR evaluation. See JSON for counts and failed checks."]
    (run / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return result
