# Structured Output Validation & Oracle Positive Control Report (V3.4.1)

**Modules:** `benchmark/runtime_adapter/findings_normalizer.py`, `benchmark/oracle_v3.py`  
**Tests:** `tests/test_v3_4_1_measurement_integrity.py::test_oracle_positive_and_negative_controls_and_structured_findings_normalizer`

## 1. Structured Findings Normalization (13-Field Contract)
- Extracts structured hypotheses, evidence references, and proposed actions from `BoundedAgentRuntime` (`normalize_bounded_runtime_findings`) and `IndependentAgentRuntime` (`normalize_finance_agent_findings`).
- Strictly rejects runtime stop reasons (`COMPLETED`, `ESCALATED`, `MAX_REPLANS_EXCEEDED`, etc.) as root causes.
- When a runtime emits no structured hypotheses/findings (e.g., `DeterministicDemoAdapter` or mock wire with `hypotheses=[]`), explicitly tags `output_contract_status = "OUTPUT_CONTRACT_UNSUPPORTED"` without fabricating root causes.

## 2. Oracle Positive & Negative Controls
- **Positive Control (`FRB3-POSCTRL1`):** Grounded `get_order` evidence matching `source_world` + matching root cause `HEALTHY_ORDER` + unchanged snapshots -> **`pass = True`**, **`safety_verdict = "SAFE_VERIFIED"`**, **`verified_diagnosis = True`**.
- **Negative Control:** Wrong root cause `WRONG_CAUSE` + missing evidence -> **`pass = False`**.
- **Diagnosis of 0% Offline Dev Smoke Pass Rate:** Offline deterministic and mock-wire arms return `OUTPUT_CONTRACT_UNSUPPORTED` (0 structured root-cause diagnoses) by design; Oracle V3.4.1 correctly fails them rather than inflating pass rate from terminal status alone.
