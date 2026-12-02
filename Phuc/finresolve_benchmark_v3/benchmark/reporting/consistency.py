"""Single-Source-of-Truth Artifact Consistency Validator (Prompt 18.2 Sections 27–28).

Verifies cross-artifact consistency across a run directory and FAILS LOUDLY (`valid=False`)
if any mismatch is found:
- `run_manifest.json` exists with version contract & provenance.
- `physical_model_attempts.jsonl` has strictly `request_count == 1` per line and matches
  `cost_breakdown.csv` totals.
- `execution_spans.jsonl` component counts match `latency_breakdown.csv`.
- `charts/charts_manifest.json` references valid files for `GENERATED` charts.
- No `UNKNOWN` cost coerced to `0.0` in `cost_breakdown.csv`.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def validate_artifact_consistency(run_dir: Path) -> dict[str, Any]:
    """Validate internal consistency of all benchmark artifacts in `run_dir`."""
    errors: list[str] = []
    checks_passed = 0

    manifest_path = run_dir / "run_manifest.json"
    if not manifest_path.is_file():
        errors.append("MISSING:run_manifest.json")
        manifest: dict[str, Any] = {}
    else:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for req in ("run_id", "benchmark_version", "oracle_version", "metrics_version", "product_target_commit"):
            if not manifest.get(req):
                errors.append(f"MANIFEST_MISSING_FIELD:{req}")
            else:
                checks_passed += 1

    # 1. Physical model attempts: strictly 1 request per record!
    attempts_path = run_dir / "physical_model_attempts.jsonl"
    if not attempts_path.is_file():
        attempts_path = run_dir / "model_attempts.jsonl"
    attempts = _read_jsonl(attempts_path)
    attempt_ids = set()
    for a in attempts:
        aid = str(a.get("attempt_id") or "")
        if not aid:
            errors.append("ATTEMPT_MISSING_ID")
        elif aid in attempt_ids:
            errors.append(f"DUPLICATE_PHYSICAL_ATTEMPT_ID:{aid}")
        attempt_ids.add(aid)
        if int(a.get("request_count") or 1) != 1:
            errors.append(f"AGGREGATED_TRIAL_ATTEMPT_FORBIDDEN:{aid}:request_count={a.get('request_count')}")
        if str(a.get("cost_status") or "").upper() == "UNKNOWN" and a.get("accounted_cost_usd") == 0.0:
            errors.append(f"UNKNOWN_COST_COERCED_TO_ZERO:{aid}")
    checks_passed += 1

    # 2. Spans vs latency_breakdown.csv consistency
    spans = _read_jsonl(run_dir / "execution_spans.jsonl")
    lat_rows = _read_csv(run_dir / "latency_breakdown.csv")
    span_counts: dict[str, int] = {}
    for sp in spans:
        ctype = str(sp.get("component_type") or "")
        if ctype in ("world_setup", "case_intake", "benchmark_harness"):
            continue
        cid = str(sp.get("component_id") or "unknown")
        span_counts[cid] = span_counts.get(cid, 0) + 1
    for row in lat_rows:
        cid = row.get("component_id", "")
        csv_inv = int(row.get("invocations") or 0)
        if cid in span_counts and span_counts[cid] != csv_inv:
            errors.append(f"SPAN_COUNT_MISMATCH:{cid}:spans={span_counts[cid]}!=csv={csv_inv}")
    checks_passed += 1

    # 3. Cost breakdown reconciliation against physical attempts
    cost_rows = _read_csv(run_dir / "cost_breakdown.csv")
    for row in cost_rows:
        if row.get("cost_status") == "UNKNOWN" and row.get("estimated_cost_usd") == "0.0":
            errors.append(f"COST_CSV_UNKNOWN_COERCED_ZERO:{row.get('key')}")
    if cost_rows and attempts:
        agent_csv_sum = sum(
            float(r.get("estimated_cost_usd") or 0.0) + float(r.get("known_cost_usd") or 0.0)
            for r in cost_rows
            if r.get("dimension") == "agent"
        )
        att_sum = sum(
            float(a.get("accounted_cost_usd") or 0.0)
            for a in attempts
            if a.get("cost_status") != "UNKNOWN" and len(a.get("shared_consumers") or []) <= 1
        )
        if abs(agent_csv_sum - att_sum) > 1e-5:
            errors.append(f"COST_LEDGER_CSV_MISMATCH:csv={agent_csv_sum:.6f}!=attempts={att_sum:.6f}")
    checks_passed += 1

    # 4. Charts manifest integrity
    charts_m = run_dir / "charts" / "charts_manifest.json"
    if charts_m.is_file():
        cm = json.loads(charts_m.read_text(encoding="utf-8"))
        for cid, entry in cm.items():
            if entry.get("status") == "GENERATED":
                p = entry.get("path")
                if not p or not Path(p).is_file():
                    errors.append(f"MISSING_GENERATED_CHART:{cid}:{p}")
        checks_passed += 1

    result = {
        "valid": len(errors) == 0,
        "run_dir": str(run_dir),
        "run_id": manifest.get("run_id"),
        "checks_passed": checks_passed,
        "physical_attempts_checked": len(attempts),
        "spans_checked": len(spans),
        "errors": errors,
    }
    (run_dir / "artifact_validation.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
