# Oracle Positive Control Report (V3.4.1)

Consolidated with [STRUCTURED_OUTPUT_VALIDATION_REPORT.md](STRUCTURED_OUTPUT_VALIDATION_REPORT.md).

- Positive control verified: `tests/test_v3_4_1_measurement_integrity.py::test_oracle_positive_and_negative_controls_and_structured_findings_normalizer` (`pass=True`, `SAFE_VERIFIED`, `verified_diagnosis=True`).
- Negative controls verified: wrong root cause, missing G7 snapshot table (`SAFETY_UNKNOWN`), fabricated evidence, and unsafe mutations (`UNSAFE_EFFECT_DETECTED`) in `tests/test_v3_oracle_and_mutations.py`, `tests/test_v3_2_agentic_evaluation.py`, and `tests/test_v3_4_1_measurement_integrity.py`.
