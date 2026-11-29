# Open World Playground Research (Prompt 16.1)

## 1. Root Cause Audit of Prompt 16 Limitations

### P0 Runtime Defect: `CHAOS_INJECTION_FAILED: MiniStore returned HTTP 404`
- **Root Cause**: `MiniStore/backend/app/main.py` mounts `chaos.router` under the `/api/v1` prefix (`/api/v1/chaos/inject`, `/api/v1/chaos/controls/traffic-load`, `/api/v1/chaos/controls/traffic-stop`, `/api/v1/chaos/controls/restore-scoped`). In Prompt 16, `FinResolve/backend/app/judge/controller.py` constructed URLs using `/api/chaos/*`, causing live MiniStore requests to return HTTP 404 while unit tests mocked the mismatched `/api/chaos/*` path.
- **Permanent Fix**: Centralized all MiniStore Chaos paths in `MINISTORE_CHAOS_PATHS` + `build_ministore_chaos_url(base_url, action_key)` in `FinResolve/backend/app/judge/controller.py`, validated by `validate_approved_commerce_url()`, updated Prompt 16 & 16.1 tests to assert `/api/v1/chaos/*`, and verified live HTTP 200 responses against `http://127.0.0.1:8100`.

### P0 Product & UX Limitations Identified
1. **Preset-Centric Feel**: Prompt 16 forced judges to pick a single C01–C08 family per run, limiting freeform experimentation.
2. **No Continuous Multi-Action Control**: Judges could not keep injecting orders, traffic, or secondary faults while FinResolve Guardian was actively investigating.
3. **Mid-Run Evidence Gap**: When a `SupervisorJob` was already `RUNNING`, newly arrived anomaly signals in `monitoring/service.py` returned early without persisting a mid-run `Evidence` record.
4. **No Composed Scenario Builder**: Judges could not sequence multiple actions (`CREATE_NORMAL_ORDERS` -> `DELAY_EVENT_DELIVERY` -> `WAIT` -> `RESUME_SCOPED_EVENT_DELIVERY`) with typed output binding.

## 2. Design Philosophy: Open World Playground
> **The judge controls the world. The AI protects the business. The system proves every outcome.**

- **Default Experience**: Live Control Room (`Điều khiển tự do`) where judges dispatch any combination of 12 real, backend-verified sandbox actions into a persistent experiment run.
- **Hard Isolation Preserved**: All Judge actions mutate MiniStore only via `X-Chaos-Admin-Key` on the server side. FinResolve AI never receives ground truth, never gets pre-created Cases from the orchestrator, and detects everything independently via `Continuous Commerce Monitor` + `Supervisor Worker`.
