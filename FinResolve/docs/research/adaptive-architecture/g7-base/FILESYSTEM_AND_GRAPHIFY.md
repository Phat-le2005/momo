# Filesystem safety and graph

Changes were made in the existing isolated checkout with canonical path and reparse checks, explicit write allowlist, and 54 protected sentinel hashes. Ruff used only explicit changed-Python-file lists. No recovery operations or recursive formatter were used.

Graphify followed the worker to reason_once from the reviewed candidate, then incrementally refreshed the changed AST sources. Graph data stays local. Source and focused tests validate the exercised paths.
