# Unified EDA Report — FinResolve Benchmark V2 + V3 (728 Tasks)

- **Benchmark Version:** `v3.7.8` (`oracle_v3.7.8`)
- **Total Tasks:** `728` (`600` V2 + `128` V3)
- **Unique Root Groups:** `386`
- **Contracts Available / NOT_AVAILABLE (Locked):** `684` / `44`
- **External API Calls:** `0` | **Private Gold / Canary Exported:** `False`

## 1. Split & Dataset Breakdown
{
  "locked_test": 200,
  "validation": 128,
  "development": 356,
  "locked_or_open_world": 44
}

## 2. Multi-Dimensional Capability Preflight (728 Tasks)
{
  "SUPPORTED_PREFLIGHT": 410,
  "UNSUPPORTED_CAPABILITY": 244,
  "BLOCKED_RUNTIME_ADAPTER": 30,
  "BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT": 44
}

## 3. Fidelity & Capability Blockers
{
  "UNSUPPORTED_OBJECTIVE": 270,
  "BLOCKED_MISSING_PRIVATE_EVALUATOR_CONTRACT": 44,
  "UNSUPPORTED_EVENT_SCHEDULE": 2,
  "UNSUPPORTED_CAPABILITY_REQUIREMENT": 2
}

## 4. World Complexity (Orders, Payments, Refunds, Events)
{
  "multi_order_worlds": 684,
  "multi_payment_worlds": 567,
  "worlds_with_refunds": 80,
  "worlds_with_events": 4,
  "entity_count_histogram": {
    "0": 44,
    "3": 6,
    "4": 67,
    "5": 10,
    "6+": 601
  }
}

## 5. Reproduction
```bash
python Phuc/finresolve_benchmark_v3/reports/v378_integrity_completion/unified_eda/run_unified_eda.py
```
