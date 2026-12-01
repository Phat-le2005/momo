# Context and replay status

The packet requires independently attested fresh facts before displaying positive authority, propagates Shared Sandbox restrictions into nested rows and strips fields outside its typed allowlist. The final wire still includes lanes that require scoped aliasing and privacy work. The compound injection, reversible scoped alias, 12-case paired final-wire comparison and its mandatory-field recall remain unverified. B16, B17 and B18 stay open.

A one-case paired probe captured the actual HTTPX mock wire with the Finance runtime and G1 job claim active. A synthetic raw claim marker remained in both requests of each arm. Full mode used 11,151 and 12,679 bytes. Semantic mode used 11,444 and 12,594 bytes. This is a witness of the remaining raw claim lane, not 12-case replay or a real model check. Private receipt SHA-256 92cf7e1321c75b2cf4efbdb22a97ce6d25ecb4c72d51355a6c215dacb5d7d3fa.

The separate C14 application replay ran on the real Finance runtime and PostgreSQL with a scripted planner and simulated source delays. Each arm contains one warmup and five measured pairs. All source requests were against the simulator. Raw sanitized timings remain in the private evidence directory. SHA-256 `0917b9286a94cdb86ae3092ae7c14b7d6efcaca22de51aacd424331b39b48525`.

| Arm | Median ms | Nearest-rank p95 ms |
|---|---:|---:|
| B0r | 155.866 | 164.177 |
| B1-S | 138.654 | 145.951 |
| B1-P2 | 101.094 | 194.037 |
| B1-P3 | 120.302 | 134.052 |
| D-off | 111.545 | 157.688 |
| D-on | 160.373 | 168.681 |

D-on saved one physical read in the second investigation and had higher median latency than D-off. The p95 is the maximum of five measured samples. These runs measure mechanisms on synthetic data and do not measure real model quality or full-wire recall.

[Sanitized measurements](whole_wire_replay.json)
