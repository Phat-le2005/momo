# B1 synthetic timing

The two independent fixture reads have fixed delays of 40 ms and 60 ms. Each arm ran five measured samples after one recorded warmup. Tool identity, arguments and successful results are equal across arms. The B0r arm executes two serial scripted turns. B1 groups the same two tools into one scripted turn. B1-S and B1-P differ only in read overlap.

| Arm | Median wall ms | Nearest-rank p95 wall ms |
|---|---:|---:|
| B0r | 100.534 | 101.067 |
| B1-S | 101.199 | 101.314 |
| B1-P2 | 61.170 | 62.372 |
| B1-P3 | 61.007 | 61.076 |

[Raw runs](b1_controlled_runs.json) include queue, source path durations, planner turns and physical/logical counts. The five-sample p95 is the maximum and has limited precision. The timing arm uses synthetic I/O. The PostgreSQL single-flight test separately observes two logical requests and one real simulator source call. Provider throughput and whole-application planner latency remain unmeasured.
