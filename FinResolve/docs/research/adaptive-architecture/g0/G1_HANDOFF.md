# G1 handoff

**STOP_FOR_G0_REVIEW.** This branch is the coherent baseline for review.

1. Start G1a at `ai_core/model_adapter.py`, `telemetry.py`, `agents/pricing.py`, `agents/runtime.py` and the benchmark usage record consumers. First preserve optional thought/cache and raw total on success, truncation, invalid output and uncertain attempts. Separate wire metadata, normalized known components, estimate and billed cost. Resolve model/tier/date/effective-window semantics from official docs. Add backwards-compatible migration of result fields only as approved by G1 design.
2. Before G1b rollout, close GAP-01/02/07 with an explicit attempt contract. Compose supervisor and specialist contexts, retain original fences, introduce one transactional reservation/settlement authority, and test two independent processes, crash, cancellation-before/after dispatch and out-of-order results.
3. G1c requires approved route/project/quota profiles and explicit cost ceiling; G0 did not verify account billing. Keep offline/default behavior and source trust. G2 must reuse B1 and the existing Evidence Gap interface when available.

Use [characterization](./GAP_CHARACTERIZATION.md) to keep reproduced limits separate from regression checks, and [interface freeze](./INTERFACE_FREEZE.md) for source ownership. No holdout result or cross-architecture comparison was produced.
