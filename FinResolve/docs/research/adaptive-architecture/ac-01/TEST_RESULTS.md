# AC-01 evidence

## Baseline

The [main CI run](https://github.com/Phat-le2005/momo/actions/runs/46601833538/job/142484735335) logs show PostgreSQL reporting too many clients already during setup of test_crash_after_publish_before_commit. Test fixtures now dispose the cached engine before clearing its cache. All 37 shared-read tests passed locally together. The original suite-wide accumulation remains a separate hypothesis until exact-SHA backend CI completes.

The first candidate CI run exposed a race in the existing single-flight test. Its readiness signal fired before the follower attempted the advisory lock. The fixture now releases the physical leader only after the follower observes actual lock contention. The original PHYSICAL/FLIGHT_FOLLOWER assertion remains in place. [First candidate backend job](https://github.com/Phat-le2005/momo/actions/runs/46613660245/job/142525044710).

## Local acceptance

Ran focused pytest against dedicated PostgreSQL using test_adaptive_coordinator_ac01.py, test_incident_taskforce_prompt05.py, test_six_step_workflow.py, test_adaptive_base.py, test_adaptive_integration.py and test_g2_shared_reads.py. Follow-up material revision proof was executed separately. See [criterion to evidence mappings](ACCEPTANCE.json).

- The focused integration suite passed 103 tests on the implementation candidate. A supplemental two-Case PostgreSQL probe observed two separately scoped roots, one shared budget and exactly three reads at a cap of three.
- An isolated nine-service Compose stack reached healthy. A synthetic Incident processed by the running Supervisor persisted ADAPTIVE ownership, four frontier decisions, three physical reads, zero model calls and WAITING_APPROVAL.
- The PostgreSQL integration test exercised explicit approval through the API, the existing mock executor and independent verification. Inserting an UNKNOWN refund after proposal creation instead caused the executor guard to fail and the root to hold for review.
- Fresh migration, 0024 to 0025 upgrade and Alembic metadata comparison succeeded.
- Static checks use ruff check and ruff format --check with the changed Python path list and mypy app.

Exact-SHA verification links are in the [handoff](HANDOFF.md). Default workflow checks and enabled-mode evidence answer different questions.

## GitHub acceptance

Both workflows passed on e11041602e783abdcfc7d5846ec3b975c231ccde. The runtime matrix exercised the complete nine-service stack, real OCR, Chromium and persistent receipt verification with parallel tools enabled and disabled. The workflow used default Coordinator flags. The separate Coordinator-on Compose smoke used the same application source as this tested candidate.

- [FinResolve CI](https://github.com/Phat-le2005/momo/actions/runs/46615216735)
- [Runtime Acceptance](https://github.com/Phat-le2005/momo/actions/runs/46615216678)

Focused PostgreSQL regression from FinResolve/backend, after configuring a disposable database:

```sh
python -m pytest -o addopts= -q tests/test_adaptive_coordinator_ac01.py tests/test_incident_taskforce_prompt05.py tests/test_six_step_workflow.py tests/test_adaptive_base.py tests/test_adaptive_integration.py tests/test_g2_shared_reads.py
```
