# Context and application replay

Context fields are type-validated. Optional diagnostics may be omitted before a typed mandatory overflow. Provenance and conflict controls retain the existing Finance decision boundary. Whole-wire paired context and scoped alias verification are open.

Each [application replay](g2_application_replay.json) uses the real Finance runtime and fixed PostgreSQL fixture, with simulated latency at the registry. Five paired runs per arm exclude one warmup. The fixture has no provider dispatch. B0r uses three scripted turns including STOP and B1 uses two.

| Arm | p50 wall ms | nearest-rank p95 wall ms |
|---|---:|---:|
| B0r | 173.093 | 179.806 |
| B1-S | 176.416 | 182.736 |
| B1-P2 | 120.565 | 145.382 |
| B1-P3 | 122.154 | 128.104 |
| D-off | 113.35 | 124.439 |
| D-on | 162.942 | 168.345 |

Shared reuse saved one physical read on the second investigation and increased median wall time in this small workload. The p95 is the maximum of five measured samples. The simulation does not measure live model performance.
