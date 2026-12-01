# Verification index

The reviewed predecessor 19603ae had 557 FinResolve PostgreSQL tests, 47 offline provider regressions and exact CI/Runtime Acceptance. This iteration uses the same isolated setup and adds focused tests for cooperative dispatch, physical overlap and final-slot budget admission, typed source dependencies, material wakeup, lease recovery, order-only ambiguity and the registered skill variant.

Final local proof records separate Coordinator+B1 on and off runs with existing provider integrations disabled. The standard GitHub workflow keeps Coordinator default off and runs both B1 arms. Review the exact candidate SHA for job conclusions.

[FinResolve CI](https://github.com/Phat-le2005/momo/actions/workflows/ci.yml?query=branch%3Aresearch%2Fadaptive-agent-g7-base) and [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/workflows/runtime-acceptance.yml?query=branch%3Aresearch%2Fadaptive-agent-g7-base)
