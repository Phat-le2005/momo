# Next Phase Handoff — Benchmark V3.4.1 -> Authorized Live AI Pilot

1. **Approve Pilot Budget JSON:** Copy `artifacts/v341_offline_verification/live_pilot_plan.json`'s `budget_limits`, review caps (`max_cost_usd=\$0.54`, `max_model_calls=180`), set `"approved_by_operator": true`, and re-run `python -m benchmark live-pilot --budget-config approved_budget.json --dry-run` to confirm `LIVE_PILOT_READY`.
2. **Execute Authorized Stage 3 Live Pilot (`development` split, 6 tasks × 3 reps):** Populate live Accuracy–Cost & Accuracy–Latency Pareto frontiers (`charts/08_*`, `09_*`) and evaluate `AB-01` / `AB-03` / `AB-10` under live Gemini 2.5 Flash.
3. **Wire Production Finance Live Planner & Unblock G7 Rollups:** Connect `ModelAgentPlannerAdapter` for `FINANCE_ONLY_LIVE` and close G7 `BASE-03..BASE-11` on `FinResolve/backend`.
