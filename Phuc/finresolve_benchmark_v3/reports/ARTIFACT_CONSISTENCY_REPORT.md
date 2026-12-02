# Artifact Consistency Report (V3.4.1)

**Validator:** `benchmark/reporting/consistency.py::validate_artifact_consistency`  
**Artifact:** `artifacts/v341_offline_verification/artifact_validation.json`

## Validation Verdict (`v341_offline_verification`)
- **`valid`: `True`**
- **`checks_passed`: `9`**
- **`physical_attempts_checked`: `40`** (all `request_count == 1`, zero duplicates, zero `UNKNOWN -> 0` coercions, matches `cost_breakdown.csv` with `delta_usd = 0.0`)
- **`spans_checked`: `136`** (component counts match `latency_breakdown.csv`)
- **`charts/charts_manifest.json`:** All `10` `GENERATED` PNG files verified on disk; `4` live/G7 charts honestly marked `NOT_RUN`.
- **`errors`: `[]`**
