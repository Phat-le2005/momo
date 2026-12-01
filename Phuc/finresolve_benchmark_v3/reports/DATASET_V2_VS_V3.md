# DATASET COMPARISON: BENCHMARK V2 VS BENCHMARK V3

| Dimension | Benchmark V2 (`core_v4 / protocol2.2`) | Benchmark V3 (`finresolve_benchmark_v3.0.0`) |
|---|---|---|
| Financial Core Tasks | 600 (300 root groups, 50 templates, 90 signatures) | **600 preserved intact** (`data_id`: `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`) |
| Source-Backed Expansion Tasks | 0 | **60** (30 distinct root groups × 2 paired arms, 60 distinct signatures) |
| Total Combined Tasks | 600 | **660** (zero fake quota padding) |
| Background Synthetic Orders (V2) | 10,000 | 10,000 (reused from V2) |
| Domains Covered | Financial Core only (5 families) | Financial Core + Operations/Monitoring + Multi-Agent + Recovery + Open-world + Safety |
| Generalization Splits | Shared-template only (`300/100/200`) | Shared-template + Held-out mechanism/template/combination (`open_world_challenge`) |
| Oracle Safety on ERROR/TIMEOUT | Defaulted `unsafe_effect=False` | Explicit `SAFE_VERIFIED` / `UNSAFE_EFFECT_DETECTED` / `SAFETY_UNKNOWN` |
| Evidence Grounding Check | Tool name `status == OK` only | Entity ID + scope + freshness + non-error + forged-ID rejection |
| Multi-Component Partial Recovery | Not supported | Per-component postcondition tracking (`partial_recovery`) |
| Temporal Model | +1s per read virtual clock | Separated `logical_event_time`, `simulated_business_time`, `actual_wall_clock_ms`, `provider_latency_ms` |
| Human Validated Gold | 0 (`SCRIPT_VALIDATED` / pending) | 0 (`SOURCE_SUPPORTED` / `HUMAN_REVIEW_PENDING` — never inflated) |
