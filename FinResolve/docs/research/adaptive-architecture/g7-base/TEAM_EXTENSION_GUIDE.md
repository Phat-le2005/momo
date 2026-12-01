# Extending the candidate

Use the tested patterns in [test_adaptive_base.py](../../../../backend/tests/test_adaptive_base.py).

- A server-defined ObjectiveRule can register an exact or order-only workflow, or a bounded task_generator paired with evaluate_tasks. A CooperativeRead declares node name, authorized role, tool and dependency names. Hook output is checked before scheduling. The evaluator receives only child dispositions; fresh authoritative records remain in the current B1/evidence lane.
- A registered AgentDefinition can supply a read-limited planner with explicit activation. Model suggestions use server aliases and typed B1 refs. Distinct managed Gateway task labels are assigned by role boundary. Cross-agent model nodes remain pending.
- Register other simulator ORDER_SYNC variants with the existing action preconditions. Bind the variant in Objective.recovery_skill. The existing action/mutation permission remains in Policy and Approval. An unregistered binding is denied.
- Retry and recovery use the existing Supervisor queue. Do not add budget resets or translate UNKNOWN dispatch into successful evidence. New source wake triggers require explicit provenance, material-version and scope checks.
