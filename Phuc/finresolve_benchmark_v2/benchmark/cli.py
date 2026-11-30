from __future__ import annotations

import argparse
import json
from pathlib import Path

from .common import ROOT, write
from .generate import generate
from .memory_ablation import measure_events, read_events, run_memory_matrix
from .report import report
from .runner import run_eval
from .mutation_audit import audit
from .validate import validate


def main():
    parser = argparse.ArgumentParser(description="FinResolve isolated synthetic benchmark v2")
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate")
    gen.add_argument("--seed", type=int)
    gen.add_argument("--orders", type=int)
    gen.add_argument("--cases", type=int)
    gen.add_argument("--config", type=Path)
    gen.add_argument("--output", type=Path, required=True)
    val = sub.add_parser("validate")
    val.add_argument("--dataset", type=Path, required=True)
    val.add_argument("--output", type=Path)
    run = sub.add_parser("run-eval")
    run.add_argument("--dataset", type=Path, required=True)
    run.add_argument("--split", choices=["development", "validation", "locked_test"], default="development")
    run.add_argument("--case-list")
    run.add_argument("--mode", choices=["rules", "agent"], default="rules")
    run.add_argument("--trials", type=int, default=1)
    run.add_argument("--timeout", type=float, default=60)
    run.add_argument("--seed", type=int, default=29112026)
    run.add_argument("--max-cases", type=int)
    run.add_argument("--image", default="finresolve-api:latest")
    run.add_argument("--output", type=Path)
    run.add_argument("--resume", action="store_true")
    run.add_argument("--allow-model-api", action="store_true")
    run.add_argument("--max-model-calls", type=int, default=0)
    run.add_argument("--max-tokens", type=int, default=0)
    run.add_argument("--max-cost", type=float, default=0)
    run.add_argument("--input-usd-per-million", type=float)
    run.add_argument("--output-usd-per-million", type=float)
    run.add_argument("--max-output-tokens", type=int, default=4096)
    run.add_argument("--thinking-level", choices=["low", "medium", "high", "minimal", "none"], default="low")
    run.add_argument("--thinking-budget", type=int)
    run.add_argument("--model-config", type=Path)
    run.add_argument("--model-timeout", type=float, default=60)
    run.add_argument("--model-interval", type=float, default=6)
    run.add_argument("--provider-retries", type=int, choices=range(4), default=0)
    run.add_argument("--retry-base-seconds", type=float, default=10)
    run.add_argument("--parallel-tools", action="store_true")
    run.add_argument("--max-batch-tasks", type=int, default=6)
    run.add_argument("--max-graph-depth", type=int, default=3)
    run.add_argument("--max-total-read-tools", type=int, default=12)
    rep = sub.add_parser("report")
    rep.add_argument("--run", type=Path, required=True)
    mutation = sub.add_parser("audit-grader")
    mutation.add_argument("--dataset", type=Path, required=True)
    mutation.add_argument("--run", type=Path, required=True)
    mutation.add_argument("--output", type=Path, required=True)
    memory = sub.add_parser("memory-ablation", help="Run V1–V4 on dedicated PostgreSQL fixtures")
    memory.add_argument("--container", default="finresolve-memory-qa")
    memory.add_argument("--output", type=Path, required=True)
    memory.add_argument("--repeats", type=int, choices=range(1, 6), default=2)
    metrics = sub.add_parser("memory-metrics", help="Summarize correlated memory JSON events")
    metrics.add_argument("--log", type=Path, required=True)
    metrics.add_argument("--output", type=Path, required=True)
    metrics.add_argument("--input-usd-per-million", type=float)
    metrics.add_argument("--output-usd-per-million", type=float)
    args = parser.parse_args()
    if args.command == "generate":
        result = generate(args.output.resolve(), args.seed, args.orders, args.cases, args.config)
        result = {k: v for k, v in result.items() if k != "files"}
    elif args.command == "validate":
        result = validate(args.dataset.resolve())
        if args.output:
            write(args.output, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if not result["pass"]:
            raise SystemExit(1)
        return
    elif args.command == "run-eval":
        output = run_eval(args)
        result = report(output)
        result = {"output": str(output), "run_id": result["run_id"], "scope": result["execution_scope"], "metrics": result["metrics"]}
    elif args.command == "audit-grader":
        result = audit(args.dataset.resolve(), args.run.resolve(), args.output.resolve())
        print(json.dumps({k: v for k, v in result.items() if k != "results"}, ensure_ascii=False, indent=2))
        if not result["pass"]:
            raise SystemExit(1)
        return
    elif args.command == "memory-ablation":
        result = run_memory_matrix(args.container, args.output.resolve(), args.repeats)
    elif args.command == "memory-metrics":
        rates = (args.input_usd_per_million, args.output_usd_per_million)
        if (rates[0] is None) != (rates[1] is None):
            parser.error("Provide both token rates or neither")
        if any(rate is not None and not 0 < rate < float("inf") for rate in rates):
            parser.error("Token rates must be finite and positive")
        with args.log.open(encoding="utf-8-sig") as log:
            events = list(read_events(log))
        if not events:
            parser.error("No FinResolve correlated JSON events in log")
        result = measure_events(events, input_rate=rates[0], output_rate=rates[1])
        write(args.output.resolve(), result)
    else:
        result = report(args.run.resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2))
