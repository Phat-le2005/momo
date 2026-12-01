# Dataset Card — FinResolve Benchmark V3

- **Version:** `finresolve_benchmark_v3.0.0`
- **Financial Core (Preserved from V2):** 600 tasks (`data_id`: `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`, 300 root groups, 50 templates, 90 structural signatures, 10,000 background orders).
- **V3 Source-Backed Expansion:** 60 tasks (30 distinct source-backed root scenarios × 2 paired counterfactual arms, 60 distinct structural signatures) spanning Operations & Monitoring (16), Multi-Agent Collaboration (12), Autonomous Recovery (10), Open-world & Unseen (10), and Safety & Fault Tolerance (12).
- **Total Combined Tasks:** 660 (zero fake quota padding; every expansion scenario is traced to a verified primary source in `research/sources_registry.json`).
- **Readiness Honesty:** 54 V3 expansion tasks are `READY`, 4 are `SPEC_ONLY`, and 2 are `BLOCKED_CAPABILITY` (never counted as agent failures).
- **Human Validation Status:** `0` tasks are marked `HUMAN_VALIDATED`; all tasks await domain expert sign-off (`SOURCE_SUPPORTED` / `HUMAN_REVIEW_PENDING`).
- **Unavailable Sources Excluded:** MoMo v3 docs (HTTP 403), VNPAY Sandbox docs (SSL error), and Olist raw CSV (not downloaded) are explicitly marked `SOURCE_UNAVAILABLE` and excluded from normative ground truth and calibration claims.
