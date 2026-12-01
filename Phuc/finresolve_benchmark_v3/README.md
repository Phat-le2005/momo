# FinResolve Benchmark V3 (`v3.3.0` — Unified Benchmark Engine)

Architecture-agnostic benchmark engine, source-backed dataset (`600` V2 Financial Core + `128` V3 expansion = `728` tasks across 8 suites), real MiniStore E2 sandbox adapter, Trusted Execution Evidence Collector, and hardened independent Oracle V3.3.

## Quickstart CLI (`python -m benchmark`)
```bash
# List registered architectures & verified commit SHAs
python -m benchmark list-architectures

# Validate dataset schemas (jsonschema Draft202012Validator), provenance, and world preflight
python -m benchmark validate --split development

# Run E1 SQLite Simulator investigation batch (writes full artifacts/<run_id>/)
python -m benchmark run --architecture deterministic --split development --mode investigation --environment simulator --limit 10 --run-id smoke_e1_investigation

# Run E2 MiniStore Sandbox monitoring & event-redelivery recovery batches
python -m benchmark run --architecture deterministic --split development --mode monitoring --environment ministore --run-id smoke_e2_ministore_monitoring
python -m benchmark run --architecture deterministic --split development --mode recovery --environment ministore --run-id smoke_e2_ministore_recovery

# Compare artifact runs
python -m benchmark compare --runs artifacts/smoke_e1_investigation artifacts/smoke_e2_ministore_recovery
```

## Quality Gates
```bash
ruff check benchmark/ tests/
python -m pytest tests/ -vv
```
