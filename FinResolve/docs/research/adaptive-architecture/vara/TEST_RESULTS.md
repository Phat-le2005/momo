# VARA test results

Paired worker fixtures use the same simulated payment scope, read caps, Gateway profile and mock HTTP handler. A distinct test-only diagnostic objective exercises the positive managed admission path.

## Matched D08

Each row had three physical reads, three charged logical admissions, and zero denied/refunded reads. COUNT and GENERATE are measured from separate G1 attempt rows and checked against the HTTP mock.

- Callback present: EGCR 3 COUNT + 3 GENERATE (804 synthetic tokens); VARA 0 + 0.
- Covered absence: EGCR 2 COUNT + 2 GENERATE (536 synthetic tokens); VARA 0 + 0.

All four runs retain three scoped facts, financial disagreement, both callback hypothesis assessments, the supported callback finding, processing UNKNOWN and REVIEW_REQUIRED with zero proposals. VARA also computes a rule-validated finance finding on covered absence.

The VARA trace takes order/payment receipts, derives finance disagreement and open callback hypotheses, selects the B1 history check with one distinguishable pair, then derives the callback finding and hypothesis assessments from the canonical events receipt. Only order, payment and history_check tasks are created.

## Enabled worker and recovery

The enabled isolated nine-service Compose worker persisted ADAPTIVE / VARA_V1 / WAITING_APPROVAL / PROPOSE with three facts, three physical and logical admissions and zero provider attempts. Approval, executor, verifier and refund-drift rejection ran against local synthetic business data. No new relational migration. The managed residual proof uses G1 HTTP MockTransport and does not establish real model performance.

## Chromium locator correction

The first candidate's default-off Runtime Acceptance reached Chromium. One matrix leg failed after Sandbox reload because its text selector matched two DOM copies of the heading. The browser log distinguished the accessible heading. The updated test locates this heading by exact accessible name and preserves route and visibility assertions. The change is confined to the existing test locator.

## Final checks

150 focused tests passed with disposable PostgreSQL. The final runner-only locator fix leaves the tested Python tree unchanged. Explicit-path Ruff lint and format checks passed; mypy passed for 164 application files.

Command from FinResolve/backend: python -m pytest -xq -o addopts= --tb=short -p no:cacheprovider tests/test_vara.py tests/test_egcr.py tests/test_adaptive_coordinator_ac01.py tests/test_adaptive_base.py tests/test_adaptive_integration.py tests/test_g2_shared_reads.py tests/test_incident_taskforce_prompt05.py tests/test_six_step_workflow.py

Both GitHub workflows passed on 7ee7b39fa63b8894218d466c261d5b599bc7ea22. Runtime Acceptance used default-off VARA and covered the nine-service Compose stack, HTTP, real OCR, Chromium and receipt persistence. The separate enabled Compose and managed mock tests prove VARA-on behavior.

[CI](https://github.com/Phat-le2005/momo/actions/runs/46682904586) and [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46682902716).
