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
