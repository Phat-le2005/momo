# G1–G2 integration

test_g2_b1_reads_keep_g1_job_claim_and_attempt_receipts runs an actual Finance/B1 read graph with the G1 worker claim and fake Gemini transport. Normal execution persisted two independently accounted receipts of 39 tokens each, including cached and thinking usage. Cancellation during a real read retained LATE audit and suppressed the next model invocation. Cancellation during the second fake model response retained accounting and discarded the decision. Existing legacy single/batch tests also cover real shared read dispatch.
