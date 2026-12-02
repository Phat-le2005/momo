# PROMPT 17.0.3 — UNIFIED BENCHMARK ENGINE ARCHITECTURE (`v3.3.0`)

## 1. Pipeline Overview
```mermaid
flowchart LR
    DR["Dataset Registry (V2 + V3.2)"] --> SS["Scenario Selector"]
    SS --> EM["Environment Manager (E1/E2/E3)"]
    EM --> WL["World Loader + Fidelity Verifier"]
    WL --> TS["Temporal Event Scheduler"]
    TS --> AA["Architecture Adapter (BenchmarkAdapter)"]
    AA --> EC["Trusted Execution Evidence Collector"]
    EC --> SC["Multi-Session Source State Collector"]
    SC --> OR["Independent Oracle V3.3"]
    OR --> MA["Metrics Aggregator (Per-Metric Applicability)"]
    MA --> AS["Raw Artifact Store (artifacts/<run_id>/)"]
```

## 2. Implemented CLI Commands (`benchmark/__main__.py`)
```bash
python -m benchmark list-architectures
python -m benchmark validate --split development
python -m benchmark run --architecture deterministic --split development --mode investigation --environment simulator --limit 10 --run-id smoke_e1_investigation
python -m benchmark run --architecture deterministic --split development --mode monitoring --environment ministore --run-id smoke_e2_ministore_monitoring
python -m benchmark run --architecture deterministic --split development --mode recovery --environment ministore --run-id smoke_e2_ministore_recovery
python -m benchmark compare --runs artifacts/smoke_e1_investigation artifacts/smoke_e2_ministore_recovery
```

## 3. Extensibility Toward 1,800 Tasks (`ScenarioPluginRegistry`)
Core runner is decoupled from scenario definitions; adding a new family requires only registering a `ScenarioPluginSpec` + world/fault rules without modifying `UnifiedBenchmarkRunner`.
