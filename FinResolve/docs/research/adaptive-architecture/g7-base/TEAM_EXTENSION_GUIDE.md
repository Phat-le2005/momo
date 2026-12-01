# Extending the candidate

Executable examples are in [test_adaptive_base.py](../../../../backend/tests/test_adaptive_base.py).

- **Objective.** Construct ObjectiveRule(Objective(code, version, detector, kind, severity), supports) and inject an ObjectiveRegistry into adaptive_integration.investigate. Keep matches unambiguous and treat detector hints as routing. This example changes the selected objective for supported intake. Adding a new production intake type also needs server-side routing registration.
- **Specialist.** Register an enabled, read-only AgentDefinition, assign its ID to the objective planner_agent and pass the AgentRegistry to investigate. The worker intersects offered tools with the role definition and gives the planner a sanitized fixed projection. The fixture bypasses prompt loading only for the synthetic definition. Keep prompt validation on for server-defined deployments.
- **Skill.** Register a RecoverySkill descriptor with a unique version, existing action, MOCK source and declared action preconditions. The registry validates eligibility but cannot approve or execute. Keep records, exact scope, approval and independent verification on the action path.
- **Extensions.** Do not pass private evidence or free-form claims to the provider. Keep new task/role versions and grants under backend control. Keep newly proposed handoff/wakeup paths closed until independent worker, restart and budget behavior are characterized.
