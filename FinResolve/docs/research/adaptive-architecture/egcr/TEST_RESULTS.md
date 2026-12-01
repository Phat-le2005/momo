# EGCR acceptance evidence

The task manifest was verified. Main and the accepted AC-01 handoff had identical trees. Baseline CI and Runtime Acceptance passed on f343f0a. Historical acceptance records are preserved.

Enabled runtime proof uses the existing Supervisor job path and disposable PostgreSQL, the production G1 adapter with mock HTTP, and real B1/G2 simulator reads. The separate nine-service Compose project kept its network private. Its running worker persisted ADAPTIVE ownership, contract version 3, three canonical facts and three physical reads with zero model calls before WAITING_APPROVAL.

For the paired D08 fixture, the inputs are identical. The order and verified exact payment differ by 100 minor units, and the covered history has a genuine WEBHOOK_RECEIVED simulator row. The mock supplies role-appropriate proposals. The fixture's answer is not placed on the model wire.

| Mode | Physical reads | Managed generations | Outcome |
| --- | ---: | ---: | --- |
| AC-01 | 3 | 1 | REVIEW_REQUIRED, legacy Critic re-read |
| EGCR | 3 | 3 | REVIEW_REQUIRED, new event history and rule-validated Operations and Critic findings |
| EGCR with covered receipt absent | 3 | 2 | REVIEW_REQUIRED, supported absence hypothesis, no Critic |

The EGCR received trace is order and payment receipts, Lead hypotheses and accepted history test, B1 event observation, supported/refuted hypothesis pair, Operations finding and targeted financial handoff, then Critic's grounded counterfinding. Processing remains UNKNOWN. Comparing this paired fixture does not measure accuracy or reference cost of a real model.

FinResolve CI and Runtime Acceptance passed at 7a6fbece2f4b5e3010458a8811808eca991d10bf. The runtime matrix used default EGCR-off flags and exercised the nine-service stack, local OCR, Chromium and receipt persistence with parallel tools enabled and disabled. The independent enabled Compose and managed mock worker evidence establish the EGCR-on behavior. [CI](https://github.com/Phat-le2005/momo/actions/runs/46627528874) | [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46627528841).

## Local checks

- Combined PostgreSQL regression: 121 passed. After adding the lease loss case and final reasoning accounting assertions, the EGCR module passed 19 tests on disposable PostgreSQL.
- Command from FinResolve/backend: python -m pytest -xq -o addopts= tests/test_egcr.py tests/test_adaptive_coordinator_ac01.py tests/test_adaptive_base.py tests/test_adaptive_integration.py tests/test_g2_shared_reads.py tests/test_incident_taskforce_prompt05.py tests/test_six_step_workflow.py. Then ran the EGCR module alone for the final targeted check.
- G1 persisted synthetic provider usage of 268 tokens per successful managed generation. The paired fixtures accumulated 268 (AC-01), 804 (EGCR receipt present), and 536 (EGCR receipt absent). These are mock response usage fields, measured through the real ledger.
- Ruff lint and format check passed for the 15 changed Python files. Mypy passed for 163 application source files. No relational migration was needed.
