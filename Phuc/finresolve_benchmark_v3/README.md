# FinResolve Benchmark V3 (Research-Backed)

Source-backed research benchmark extending `Phuc/finresolve_benchmark_v2/` (`core_v4 / protocol2.2`, 600 Financial Core tasks preserved intact) with verified, source-traceable scenarios across Operations & Monitoring, Multi-Agent Collaboration, Autonomous Recovery, Open-world & Unseen, and Safety & Fault Tolerance, plus Independent Oracle V3.

## Quick Commands
```powershell
cd Phuc/finresolve_benchmark_v3
$env:PYTHONPATH="."
python -m benchmark.v3_eda
pytest tests/ -vv
```

## Key Directories
- `research/`: Primary source registry, live access log, Vietnamese survey (`RESEARCH_SURVEY_VI.md`), `REFERENCES.md`, `references.bib`, license report, and source-to-task mapping.
- `audits/`: V2 bit-for-bit reproduction & gold audit + Oracle V3 reliability report.
- `schemas/`: Strict JSON Schemas separating `public_task` from `private_contract` and `source_provenance`.
- `benchmark/`: `oracle_v3.py`, `v3_catalog.py`, `v3_validator.py`, `v3_eda.py`.
- `datasets/`: Generated `manifest.json`, `public_tasks_v3.jsonl`, and isolated evaluator-private splits.
- `reports/`: V2 vs V3 comparison, EDA/coverage, validation, capability matrix, and readiness report.
