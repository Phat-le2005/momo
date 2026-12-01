# Team extension interfaces

Register an ObjectiveRule in ObjectiveRegistry with a deterministic selector and either a domain workflow or a task generator plus evaluator. The server-side plan uses CooperativeRead contracts with kind READ or REASON, bounded dependencies, tool grants, optional registry agent ID and an optional evidence condition. The Objective can also register the managed reasoning plan to use after an incomplete Fast Path.

Register a read-only AgentDefinition and activate it in AgentRegistry before using it with a custom agent ID. The claim, task profile, alias validation, G1 accounting and B1 scheduler remain shared. Use the scoped typed step and canonical evidence links for handoff. Avoid passing raw payloads or free text into the managed context.

Bind a registered simulator RecoverySkill version to the objective. The skill uses the existing action contract and can only create a proposal under current trusted facts. Approval and independent verification retain authority.

[Executable examples](../../../../backend/tests/test_adaptive_base.py) include an unrelated registered objective, a new approved skill, two managed reasoning workers and a Lead handoff with both Finance and conditional Critic.
