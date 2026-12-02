# CARO + current main integration candidate

Parents: main `c9c5eb1778d110c92b3a9100ed5ef072de1a2be5` and CARO `e74de5558199bb477f9e2321d0f5182ca99b10eb` (CARO implementation `d3bb5bd65f87c42675b6ca4b4229d5294ca36efc`). Common baseline `4c4abbeb53b308aa594e925a18de1c66316a344e`.

Preserve main-only and CARO-only file objects, including the V3.7.6 benchmark. Combine both branches' changes to the six shared files. In shared_reads.py retain main's locked scope validation, simulator early cache fast path and reservation accounting; retain CARO's exact server-only receipt partition, publication and scope-checked reuse through the existing flight path. Batch receipt reuse uses the same _reuse validation method, without extending the simulator fast path to batch receipts. Join both FinResolve Alembic heads with a no-op merge revision `0028_caro_gemini_merge`. MiniStore migrations remain unchanged. No history rewrite or live API activation.

The prior CARO_DEV_READY (9/9 and 7/7) and main evaluation evidence remain historical results for their original implementation SHAs. At the time of the merge, this combined candidate was awaiting integration acceptance. Required integration checks: single Alembic head and upgrade from both parent heads in disposable PostgreSQL; focused G2/EGCR/VARA/CARO and Gemini gateway regressions, CARO-on J-A/J-B/J-D/J-G using isolated LOCAL_MOCK and HTTP mock (no real provider), default CI/runtime and existing benchmark CI as applicable. Verify one physical batch receipt, three authorized consumers, two cache hits, separate per-member recovery, and unchanged default-off flags. Record exact combined SHA and actual results before main merge. No deployment.

## Integration acceptance

**PASS** on implementation SHA `47646a27f9e7d2b49015ce892a83d52de0e9261b`. The follow-up commit records this evidence. CARO remains disabled by default.

| Check | Observed result |
| --- | --- |
| Alembic | PASS. Two fresh PostgreSQL databases started at `0026_gemini_manual_project` and `0027_caro_delivery_revision`. Both upgraded to the only head, `0028_caro_gemini_merge`. Their schema-only dumps matched. MiniStore started with its existing migration chain. |
| Focused regressions | PASS. **153** passed on migrated PostgreSQL across `test_gemini_gateway.py`, `test_g2_shared_reads.py`, `test_egcr.py`, `test_vara.py`, and `test_caro.py`. The gateway tests used offline transport. |
| J-A | PASS. Supervisor ran Commerce v4 and independently verified recovery. Order reached `CONFIRMED` with three logical reads, three physical reads and zero model calls. |
| J-B | PASS. Two real MiniStore candidates produced two distinct B1 receipts after one G1 COUNT and one GENERATE via HTTP mock. The case waited for information. Adding the exact reference over MiniStore HTTP completed the information request and produced an exact-source observation without another model call. |
| J-D | PASS. The batch receipt recorded one physical read for three authorized consumers and two cache hits. Two members had independent verified recoveries, one required review and two control orders stayed outside the group. |
| J-G | PASS. A timeout after actual dispatch yielded `UNKNOWN`; one receiver status read and independent verification resolved it with one send and one revision increment. A separate refund drift fixture returned HTTP 409 and kept the order revision unchanged. |

The CARO-on journeys ran in separate internal Compose projects using two PostgreSQL services, MiniStore HTTP, Supervisor, LOCAL_MOCK and a model HTTP mock for J-B. The existing harnesses were reused, including the local complaint proof for J-B. No live provider traffic or deployment was used.

PR #10 passed all seven jobs on the implementation SHA, including five CI jobs and both default CARO-off Runtime Acceptance lanes. [PR #10](https://github.com/Phat-le2005/momo/pull/10) · [FinResolve CI](https://github.com/Phat-le2005/momo/actions/runs/46830606208) · [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46830606203).
