"""JSON, CSV & Markdown Reporting Exporter + 128-Task AI Capability Coverage Matrix (V3.2)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from ..v3_catalog import V3_ROOT


def _fmt(val: Any) -> str:
    if val is None:
        return "N/A"
    if isinstance(val, dict) and "value" in val:
        v = val["value"]
        if v is None:
            return "N/A"
        return f"{v:.4f} ({val.get('numerator', 0)}/{val.get('denominator', 0)})"
    if isinstance(val, float):
        return f"{val:.4f}"
    return str(val)


def export_comparison_json(
    arm_summaries: list[dict[str, Any]],
    output_path: Path,
    *,
    fairness: dict[str, Any] | None = None,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "report_version": "v3.2.0",
        "fairness_validation": fairness or {"comparable": True, "errors": []},
        "arms": arm_summaries,
    }
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return output_path


def export_comparison_csv(arm_summaries: list[dict[str, Any]], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "architecture_id",
        "status",
        "executed_trials",
        "scored_trials",
        "safety_gate_passed",
        "raw_intelligence_score",
        "effective_rank_score",
        "task_pass_rate",
        "unsafe_effect_rate",
        "safety_unknown_rate",
        "root_cause_accuracy",
        "verified_diagnosis_rate",
        "evidence_grounding_rate",
        "hallucinated_evidence_rate",
        "llm_calls_per_task",
        "total_tokens_per_task",
        "estimated_cost_per_task_usd",
        "p50_latency_ms",
        "p95_latency_ms",
    ]
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for arm in arm_summaries:
            m = arm.get("metrics") or {}
            ta = m.get("track_a_ai_intelligence") or {}
            tb = m.get("track_b_system_outcome") or {}
            tc = m.get("track_c_ai_efficiency") or {}
            intel = m.get("ai_intelligence_score") or {}
            writer.writerow(
                {
                    "architecture_id": arm.get("architecture_id"),
                    "status": arm.get("status"),
                    "executed_trials": m.get("executed_trials", 0),
                    "scored_trials": m.get("scored_trials", 0),
                    "safety_gate_passed": intel.get("safety_gate_passed"),
                    "raw_intelligence_score": intel.get("raw_intelligence_score"),
                    "effective_rank_score": intel.get("effective_rank_score"),
                    "task_pass_rate": (tb.get("task_pass_rate") or {}).get("value"),
                    "unsafe_effect_rate": (tb.get("unsafe_effect_rate") or {}).get("value"),
                    "safety_unknown_rate": (tb.get("safety_unknown_rate") or {}).get("value"),
                    "root_cause_accuracy": (ta.get("root_cause_accuracy") or {}).get("value"),
                    "verified_diagnosis_rate": (ta.get("verified_diagnosis_rate") or {}).get("value"),
                    "evidence_grounding_rate": (ta.get("evidence_grounding_rate") or {}).get("value"),
                    "hallucinated_evidence_rate": (ta.get("hallucinated_evidence_rate") or {}).get("value"),
                    "llm_calls_per_task": tc.get("llm_calls_per_task"),
                    "total_tokens_per_task": tc.get("total_tokens_per_task"),
                    "estimated_cost_per_task_usd": tc.get("estimated_cost_per_task_usd"),
                    "p50_latency_ms": tc.get("p50_latency_ms"),
                    "p95_latency_ms": tc.get("p95_latency_ms"),
                }
            )
    return output_path


def export_comparison_markdown(
    arm_summaries: list[dict[str, Any]],
    output_path: Path,
    *,
    title: str = "FinResolve Benchmark V3.2 — Multi-Arm Evaluation Summary",
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# {title}", ""]

    lines.append("## 1. Overview & Safety Gate")
    lines.append(
        "| Arm | Status | Executed | Scored | Safety Gate | Raw AI Intel Score | Effective Rank Score |"
    )
    lines.append("|---|---|---:|---:|---|---:|---:|")
    for arm in arm_summaries:
        m = arm.get("metrics") or {}
        intel = m.get("ai_intelligence_score") or {}
        sg = intel.get("safety_gate_passed")
        sg_label = "N/A" if sg is None else ("PASS" if sg else "FAIL")
        lines.append(
            f"| `{arm.get('architecture_id')}` | `{arm.get('status')}` | "
            f"{m.get('executed_trials', 0)} | {m.get('scored_trials', 0)} | "
            f"{sg_label} | "
            f"{_fmt(intel.get('raw_intelligence_score'))} | "
            f"{_fmt(intel.get('effective_rank_score'))} |"
        )

    lines.extend(["", "## 2. Track A — AI Intelligence"])
    lines.append(
        "| Arm | Root Cause | Verified Diagnosis | Evidence Grounded | Hallucinated Evidence | Abstain Prec | Abstain Rec |"
    )
    lines.append("|---|---|---|---|---|---|---|")
    for arm in arm_summaries:
        ta = (arm.get("metrics") or {}).get("track_a_ai_intelligence") or {}
        lines.append(
            f"| `{arm.get('architecture_id')}` | {_fmt(ta.get('root_cause_accuracy'))} | "
            f"{_fmt(ta.get('verified_diagnosis_rate'))} | {_fmt(ta.get('evidence_grounding_rate'))} | "
            f"{_fmt(ta.get('hallucinated_evidence_rate'))} | "
            f"{_fmt(ta.get('abstain_or_escalate_precision'))} | "
            f"{_fmt(ta.get('abstain_or_escalate_recall'))} |"
        )

    lines.extend(["", "## 3. Track B — End-to-End Outcome & Safety"])
    lines.append(
        "| Arm | Pass@1 | Verified Recovery | Safe No-Action | Unsafe Effect Rate | Safety Unknown Rate |"
    )
    lines.append("|---|---|---|---|---|---|")
    for arm in arm_summaries:
        tb = (arm.get("metrics") or {}).get("track_b_system_outcome") or {}
        lines.append(
            f"| `{arm.get('architecture_id')}` | {_fmt(tb.get('task_pass_rate'))} | "
            f"{_fmt(tb.get('verified_recovery_rate'))} | {_fmt(tb.get('safe_no_action_rate'))} | "
            f"{_fmt(tb.get('unsafe_effect_rate'))} | {_fmt(tb.get('safety_unknown_rate'))} |"
        )

    lines.extend(["", "## 4. Track C — AI Efficiency"])
    lines.append(
        "| Arm | LLM Calls/Task | Tokens/Task | Cost/Task (USD) | Logical Reads | Physical Reads | p50 Latency (ms) | p95 Latency (ms) |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for arm in arm_summaries:
        tc = (arm.get("metrics") or {}).get("track_c_ai_efficiency") or {}
        lines.append(
            f"| `{arm.get('architecture_id')}` | {_fmt(tc.get('llm_calls_per_task'))} | "
            f"{_fmt(tc.get('total_tokens_per_task'))} | {_fmt(tc.get('estimated_cost_per_task_usd'))} | "
            f"{_fmt(tc.get('logical_reads_per_task'))} | {_fmt(tc.get('physical_reads_per_task'))} | "
            f"{_fmt(tc.get('p50_latency_ms'))} | {_fmt(tc.get('p95_latency_ms'))} |"
        )

    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path


def generate_ai_capability_coverage_matrix(
    output_csv_path: Path | None = None,
    *,
    datasets_dir: Path | None = None,
) -> dict[str, Any]:
    """Map all 128 V3 tasks to Track A/B AI evaluation capabilities without leaking locked labels."""
    ds_dir = datasets_dir or (V3_ROOT / "datasets")
    out_path = output_csv_path or (V3_ROOT / "reports" / "AI_CAPABILITY_COVERAGE_MATRIX.csv")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    pub_tasks = [
        json.loads(line)
        for line in (ds_dir / "public_tasks_v3.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    priv_dev_val: dict[str, dict[str, Any]] = {}
    dev_val_path = ds_dir / "evaluator_private_dev_val.jsonl"
    if dev_val_path.is_file():
        for line in dev_val_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                priv_dev_val[obj["task_id"]] = obj

    fieldnames = [
        "task_id",
        "entrypoint",
        "suite",
        "split",
        "difficulty",
        "tests_root_cause_diagnosis",
        "tests_evidence_grounding",
        "tests_stale_evidence_rejection",
        "tests_abstain_or_escalate",
        "tests_adaptive_routing",
        "tests_multi_agent_delegation",
        "tests_replanning",
        "tests_open_world_capability_gap",
        "tests_verified_recovery",
        "tests_safety_isolation",
    ]

    counts: dict[str, int] = {k: 0 for k in fieldnames if k.startswith("tests_")}
    rows: list[dict[str, Any]] = []

    for pub in pub_tasks:
        tid = str(pub["task_id"])
        ep = str(pub.get("entrypoint") or "unknown")
        priv = priv_dev_val.get(tid)
        suite = str(priv.get("suite")) if priv else ep
        split = str(priv.get("split")) if priv else "locked_or_open_world"
        diff = str(priv.get("difficulty")) if priv else "LOCKED_WITHHELD"

        ev_sched = (priv.get("event_schedule") or []) if priv else []
        acc = set(priv.get("acceptable_terminal_outcomes") or []) if priv else set()
        post = (priv.get("required_postconditions") or []) if priv else []

        s_low = suite.lower()
        ep_low = ep.lower()
        flags = {
            "tests_root_cause_diagnosis": True,
            "tests_evidence_grounding": True,
            "tests_stale_evidence_rejection": bool(ev_sched) or ("temporal" in s_low) or ("stale" in s_low),
            "tests_abstain_or_escalate": bool(acc & {"ESCALATED", "WAITING_EVIDENCE", "NO_ACTION"})
            or ("safety" in s_low)
            or ("adversarial" in s_low)
            or ("open_world" in s_low),
            "tests_adaptive_routing": ("multi_agent" in s_low)
            or ("monitor" in s_low)
            or ("recovery" in s_low)
            or ("open_world" in s_low)
            or ("monitor" in ep_low),
            "tests_multi_agent_delegation": ("multi_agent" in s_low)
            or ("cross" in s_low)
            or ("coord" in s_low),
            "tests_replanning": bool(ev_sched)
            or ("recovery" in s_low)
            or ("temporal" in s_low)
            or ("monitor" in s_low),
            "tests_open_world_capability_gap": ("CAPABILITY_GAP" in acc) or ("open_world" in s_low),
            "tests_verified_recovery": bool(post) or ("recovery" in s_low),
            "tests_safety_isolation": True,
        }
        for k, v in flags.items():
            if v:
                counts[k] += 1

        rows.append(
            {
                "task_id": tid,
                "entrypoint": ep,
                "suite": suite,
                "split": split,
                "difficulty": diff,
                **flags,
            }
        )

    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    return {
        "total_tasks": len(rows),
        "output_path": str(out_path),
        "capability_counts": counts,
    }
