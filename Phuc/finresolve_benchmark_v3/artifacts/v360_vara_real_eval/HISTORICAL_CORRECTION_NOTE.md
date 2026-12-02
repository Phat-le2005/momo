# HISTORICAL CORRECTION NOTE (V3.6.0 -> V3.6.1)

Per Prompt 18.5 Section 25, the V3.6.0 artifact directory (`V360-VARA-1C6CB54C`) is preserved
verbatim for audit provenance, with the following corrections superseded by V3.6.1
(`artifacts/v361_premerge_acceptance/`):

1. **Evidence Grounding:** V3.6.0 checked `len(refs) > 0` without independent `TrustedEvidenceRegistry`
   entailment verification. V3.6.1 verifies every reference against real PostgreSQL tool/G2 receipts.
2. **Load Verified Throughput:** V3.6.0 equated exception-free worker completion with Oracle verification
   (`if ok: oracle_ok += 1`). V3.6.1 grades every load request through the hardened Common Oracle.
3. **Architecture Scope Matching:** V3.6.0 compared unequal trial counts (A=8, D=8, E=10, F=11).
   V3.6.1 separates matched 4-arm common scope (8 tasks), E/F0/F paired scope (10 tasks), and
   test-only residual reasoning control (1 task).
4. **Live Runner Status:** V3.6.1 explicitly returns `LIVE_EXECUTION_NOT_IMPLEMENTED` (exit code 2)
   for non-dry-run invocations.
