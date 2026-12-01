# H4 test receipts

Source checkpoint f0a8f26759ac027340abb83e6fd75a520c6be20e. Local full FinResolve regression is in g2-h-final.txt, and the final source-focused G1/G2 receipt is in g2-h-checkpoint.txt. Source-focused tests overlap the full suite.

PostgreSQL migrations from empty and 0021 to 0023 report a single head and no drift. The upgrade retained a historical Evidence and G1 UNKNOWN receipt with usage and price. MiniStore passed 84 and Benchmark V2 passed 36 plus 20 subtests. Both nine-service internal Compose arms passed with G2 flags on, one B1 off and one B1 on. The separate exact-SHA attestation records GitHub CI and Runtime Acceptance.
