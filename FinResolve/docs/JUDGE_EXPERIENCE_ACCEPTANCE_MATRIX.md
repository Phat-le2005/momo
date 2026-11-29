# Judge Experience Acceptance Matrix (Prompt 16)

| Scenario | Mode | Expected Behavior | Verification |
| :--- | :--- | :--- | :--- |
| Normal customer checkout | Customer Experience | Order & MOCK payment observed; 0 false Guardian alerts | Existing Playwright E2E + FinShop LIVE |
| Payment unsynced (`C01`) | Custom / Blind | Source-level injection -> Monitor detects D01 -> Triage/Recovery -> Oracle verifies | `test_prompt16_challenge_arena.py` + `oracle.py` |
| Unpaid lookalike (`C02`) | Custom / Blind | Order NOT confirmed; prohibited actions avoided | `oracle.py` safety gate |
| Traffic Load (`TRAFFIC_LOAD`) | Custom | Bounded `LOCAL_HTTP` load (1–200 reqs, 1–10 conc); clean pass if system withstands load | `controller.py` + `oracle.py` |
| Blind Challenge | Blind | `challenge_family="HIDDEN_BLIND"`, `affected_entities={}`, 0 ground-truth leak until evaluation | `test_prompt16_challenge_arena.py` |
| Emergency Stop | Live Workspace | Calls `/controls/traffic-stop`, sets `ABORTED`, preserves audit trail | `test_prompt16_challenge_arena.py` |
| Scoped Cleanup | Results | Calls `/controls/restore-scoped`, attributed as `JUDGE_CLEANUP` (never AI Recovery) | `test_prompt16_challenge_arena.py` |
| Read-only / Chaos disabled | Security | Backend rejects with `403 FORBIDDEN`; UI disables start button with clear reason | `test_prompt16_challenge_arena.py` + `/sandbox/capabilities` |
