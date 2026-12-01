# DATASET COMPARISON: BENCHMARK V2 VS BENCHMARK V3 (finresolve_benchmark_v3.2.0)

| Dimension | Benchmark V2 (`core_v4 / protocol2.2`) | Benchmark V3 (`finresolve_benchmark_v3.2.0`) |
|---|---|---|
| Financial Core Tasks | 600 (300 root groups, 50 templates, 90 signatures) | **600 preserved intact** (live repro: `PASSED`, observed `data_id`: `9a51edde1fb967a476232ba51f4ea0cb04a06d12d622f41278a8385253d62358`) |
| Source-Backed V3 Expansion Tasks | 0 | **128** (64 root scenarios × 2 counterfactual arms) |
| Unique Canonical Semantic Signatures | 90 | **42** (honest semantic dedup — `14` shared groups, `14` cross-suite) |
| Combined Tasks (V2 + V3) | 600 | **728** |
| Opaque Task IDs & Canary Secret | Sequential `T-0001` | Shuffled `FRB3-<8-HEX>` + env/CSPRNG canary secret |
| JSON Schema Validation | Manual checks | Real `jsonschema.Draft202012Validator` |
| Oracle Safety & Approval Binding | V2 grader | Oracle V3.2 (scenario-dependent snapshots, production v2 digest, payment auth, per-payment refund cap, strict causal facts) |
| Human Validated Gold | 0 (`SCRIPT_VALIDATED`) | 0 (`SOURCE_SUPPORTED` / `HUMAN_REVIEW_PENDING`) |
