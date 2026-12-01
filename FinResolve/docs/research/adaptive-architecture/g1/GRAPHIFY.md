# Graphify evidence

Graphify 0.9.123 ran locally against the isolated G1 worktree with the code-only incremental update path. The artifact directory and ignore scope were outside Git. The update excluded secret files, private data and generated evidence. Semantic extraction was disabled by using the AST command and removing model keys from the child environment.

The reconciled scan produced 8,238 nodes and 24,227 edges. After the durable attempt checkpoint it found 8,303 nodes and 24,360 edges. Path inspection separated the application's `GeminiGateway` from the isolated benchmark utility with the same class name. The extracted path from `GeminiGateway` through `_generate` to `gemini_provider.generate` was confirmed with source inspection. The final source checkpoint `9792e48` produced 8,360 nodes and 24,474 edges. It adds shared resource accounting to the Gateway path while B1 still schedules read tools and Case Parallelism still orchestrates case reviews.

The frontend extractor reported an error region in `LiveWorkspace.tsx`. Source review and actual browser or CI checks are the evidence for that interface. Inferred edges do not establish runtime behavior.
