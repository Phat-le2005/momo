from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import benchmark.runner as runner_mod
from benchmark.common import ROOT, read
from benchmark.generate import generate
from benchmark.report import aggregate
from benchmark.runner import run_eval


def test_run_eval_records_parallel_tools_config_and_distinct_run_ids(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        runner_mod.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(args=a[0], returncode=1, stdout="", stderr=""),
    )
    dataset = tmp_path / "ds"
    generate(dataset, seed=101, orders=20, cases=20)

    base_kwargs = dict(
        dataset=dataset,
        split="development",
        case_list=None,
        mode="rules",
        trials=1,
        timeout=30.0,
        seed=1234,
        max_cases=2,
        image="nonexistent-image-for-manifest-test:latest",
        resume=False,
        allow_model_api=False,
        max_model_calls=0,
        max_tokens=0,
        max_cost=0.0,
        input_usd_per_million=None,
        output_usd_per_million=None,
        max_output_tokens=4096,
        thinking_level="low",
        thinking_budget=None,
        model_config=None,
        model_timeout=30.0,
        model_interval=1.0,
        provider_retries=0,
        retry_base_seconds=1.0,
        max_batch_tasks=6,
        max_graph_depth=3,
        max_total_read_tools=12,
    )

    out_seq = run_eval(SimpleNamespace(**base_kwargs, output=tmp_path / "run_seq", parallel_tools=False))
    out_par = run_eval(SimpleNamespace(**base_kwargs, output=tmp_path / "run_par", parallel_tools=True))

    manifest_seq = read(out_seq / "run_manifest.json")
    manifest_par = read(out_par / "run_manifest.json")

    assert manifest_seq["configuration"]["parallel_tools_enabled"] is False
    assert manifest_par["configuration"]["parallel_tools_enabled"] is True
    assert manifest_par["configuration"]["max_batch_tasks"] == 6
    assert manifest_par["configuration"]["max_graph_depth"] == 3
    assert manifest_par["configuration"]["max_total_read_tools"] == 12
    assert manifest_seq["run_id"] != manifest_par["run_id"]


def test_report_aggregates_b1_efficiency_metrics():
    rows = [
        {
            "result": {
                "status": "COMPLETED",
                "latency_ms": 120.0,
                "observations": [{"observation": {}}, {"observation": {}}],
                "model_calls": 2,
                "valid_model_outputs": 2,
                "planner_rounds": 2,
                "batch_count": 1,
                "total_tool_executions": 3,
                "tokens": 500,
                "cost_usd": 0.001,
            },
            "grade": {"pass": True, "scored": True},
        },
        {
            "result": {
                "status": "COMPLETED",
                "latency_ms": 80.0,
                "observations": [{"observation": {}}],
                "model_calls": 1,
                "valid_model_outputs": 1,
                "planner_rounds": 1,
                "batch_count": 0,
                "total_tool_executions": 1,
                "tokens": 250,
                "cost_usd": 0.0005,
            },
            "grade": {"pass": True, "scored": True},
        },
    ]
    agg = aggregate(rows, requested=2)
    assert agg["planner_rounds"] == 3
    assert agg["batch_count"] == 1
    assert agg["total_tool_executions"] == 4
    assert agg["verified_task_successes"] == 2


def test_worker_enforces_deterministic_replay_for_track_a():
    worker_src = (ROOT / "runtime_public" / "worker.py").read_text(encoding="utf-8")
    tree = ast.parse(worker_src)
    runtime_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "BoundedAgentRuntime"
    ]
    assert len(runtime_calls) == 1
    kw_map = {kw.arg: kw.value for kw in runtime_calls[0].keywords}
    assert "parallel_tools_enabled" in kw_map
    assert isinstance(kw_map["deterministic_replay"], ast.Constant)
    assert kw_map["deterministic_replay"].value is True
    assert isinstance(kw_map["max_parallel_reads"], ast.Constant)
    assert kw_map["max_parallel_reads"].value == 1
