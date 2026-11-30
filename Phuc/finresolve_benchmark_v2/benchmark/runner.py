from __future__ import annotations

import copy
import json
import os
import queue
import subprocess
import threading
import time
import uuid
from pathlib import Path

from .common import REPO, ROOT, digest, lines, read, source_hashes, utc, write
from .grader import grade
from .sandbox import Sandbox
from .gemini_gateway import GeminiGateway


class Worker:
    def __init__(self, image, mode, timeout, model_env=None):
        self.timeout = timeout
        self.queue = queue.Queue()
        self.stderr = []
        self.name = "finresolve-benchmark-" + uuid.uuid4().hex[:12]
        cmd = ["docker", "run", "--name", self.name, "--rm", "-i", "--read-only", "--tmpfs", "/tmp:rw,size=256m", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--pids-limit", "128", "--memory", "768m", "--cpus", "2"]
        cmd += ["--network", "none"]
        cmd += ["--mount", f"type=bind,source={REPO / 'FinResolve/backend/app'},target=/workspace/app,readonly",
                "--mount", f"type=bind,source={ROOT / 'runtime_public'},target=/adapter,readonly",
                "-w", "/workspace", "-e", "PYTHONPATH=/workspace:/adapter", "-e", "PYTHONDONTWRITEBYTECODE=1"]
        env = dict(os.environ)
        env.update(model_env or {})
        for k in ("MODEL_PROVIDER", "MODEL_NAME", "MODEL_API_KEY", "MODEL_BUDGET_TOKENS", "MODEL_TIMEOUT_SECONDS", "MODEL_MAX_RETRIES", "MODEL_FALLBACK_NAME"):
            if mode == "agent" and k in env:
                cmd += ["-e", k]  # env value never appears in argv/log
        cmd += ["--entrypoint", "python", image, "-u", "/adapter/worker.py"]
        self.command = cmd
        self.process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env, bufsize=1)
        threading.Thread(target=self._reader, daemon=True).start()
        threading.Thread(target=self._errors, daemon=True).start()
        try:
            ready = self.receive()
        except Exception:
            self.close()
            raise
        if ready.get("kind") != "ready":
            raise RuntimeError("WORKER_NOT_READY")

    def _reader(self):
        for line in self.process.stdout:
            try:
                self.queue.put(json.loads(line))
            except json.JSONDecodeError:
                self.queue.put({"kind": "invalid_protocol"})
        self.queue.put({"kind": "eof"})

    def _errors(self):
        for line in self.process.stderr:
            # Do not persist provider error bodies or secrets from stderr.
            if len(self.stderr) < 20:
                self.stderr.append(line[:200] if "Traceback" in line or line.lstrip().startswith("File ") else "[stderr line omitted]")

    def send(self, obj):
        self.process.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self.process.stdin.flush()

    def receive(self, timeout=None):
        try:
            msg = self.queue.get(timeout=timeout or self.timeout)
        except queue.Empty:
            raise TimeoutError("WORKER_WALL_TIMEOUT") from None
        if msg.get("kind") in {"eof", "invalid_protocol"}:
            raise RuntimeError("WORKER_PROTOCOL_ERROR")
        return msg

    def run(self, task, sandbox, options, gateway=None, trial_id=None):
        initial = sandbox.projected()
        # No future schedule, fault ledger, contract, scenario or gold field goes
        # into job or container. Only current authenticated source projections.
        self.send({"task": task, "initial": initial, "options": options})
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("WORKER_WALL_TIMEOUT")
            message = self.receive(remaining)
            if message["kind"] == "result":
                return message["result"]
            if message["kind"] == "model_request":
                if gateway is None:
                    raise RuntimeError("MODEL_API_DISABLED")
                prior_timeout = gateway.timeout
                gateway.timeout = min(prior_timeout, max(.1, (deadline - time.monotonic()) / 2))
                try:
                    reply = gateway.handle(message, trial_id)
                finally:
                    gateway.timeout = prior_timeout
                self.send(reply)
                continue
            self.send(sandbox.handle(message))

    def close(self):
        if self.process.poll() is None:
            try:
                self.send({"kind": "stop"})
                self.process.stdin.close()
                self.process.wait(timeout=5)
            except Exception:
                self.process.kill()
                subprocess.run(["docker", "rm", "-f", self.name], capture_output=True, timeout=15)


def model_config(config_path=None):
    values = {}
    paths = [REPO / "FinResolve/infra/.env", REPO / "FinResolve/backend/.env", ROOT / ".env.local"]
    if config_path:
        paths.append(Path(config_path).resolve())
    for path in paths:
        if path.exists():
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    if k.strip() in {"MODEL_PROVIDER", "MODEL_NAME", "MODEL_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"}:
                        values[k.strip()] = v.strip().strip("\"'")
    for k in ["MODEL_PROVIDER", "MODEL_NAME", "MODEL_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"]:
        if os.environ.get(k):
            values[k] = os.environ[k]
    if not values.get("MODEL_API_KEY"):
        values["MODEL_API_KEY"] = values.get("GEMINI_API_KEY") or values.get("GOOGLE_API_KEY") or ""
        if values["MODEL_API_KEY"]:
            values.setdefault("MODEL_PROVIDER", "gemini")
    return values


def run_eval(args):
    dataset = args.dataset.resolve()
    from .validate import validate
    if not validate(dataset)["pass"]:
        raise ValueError("Dataset validation/integrity failed; evaluation refused")
    manifest = read(dataset / "manifest.json")
    contracts = {c["case_id"]: c for c in lines(dataset / "evaluator_private/contracts.jsonl")}
    tasks = [t for t in lines(dataset / "public/tasks.jsonl") if contracts[t["case_id"]]["split"] == args.split]
    if args.case_list:
        ids = set(args.case_list.split(","))
        unknown = ids - {t["case_id"] for t in tasks}
        if unknown:
            raise ValueError("Unknown IDs or IDs outside requested split")
        tasks = [t for t in tasks if t["case_id"] in ids]
    # Stable selection covers different templates/families before repetitions.
    tasks.sort(key=lambda t: (contracts[t["case_id"]]["seed"] % 2, contracts[t["case_id"]]["arm"], contracts[t["case_id"]]["template_id"], t["case_id"]))
    if args.max_cases is not None:
        tasks = tasks[:args.max_cases]
    if not tasks or args.trials < 1 or args.timeout <= 0:
        raise ValueError("Nonempty subset, positive trials and timeout required")
    hashes = source_hashes()
    env = model_config(args.model_config) if args.mode == "agent" else {}
    image = subprocess.run(["docker", "image", "inspect", args.image, "--format", "{{.Id}}"], text=True, capture_output=True)
    config = {"data_id": manifest["data_id"], "split": args.split, "case_ids": [t["case_id"] for t in tasks],
        "trials": args.trials, "mode": args.mode, "seed": args.seed, "timeout": args.timeout,
        "max_model_calls": args.max_model_calls, "max_tokens": args.max_tokens, "max_cost": args.max_cost,
        "input_usd_per_million": args.input_usd_per_million, "output_usd_per_million": args.output_usd_per_million,
        "max_output_tokens": args.max_output_tokens, "thinking_level": None if args.thinking_level == "none" else args.thinking_level,
        "thinking_budget": args.thinking_budget,
        "model_timeout": args.model_timeout,
        "min_model_interval": args.model_interval,
        "provider_retries": args.provider_retries, "retry_base_seconds": args.retry_base_seconds,
        "allow_model_api": args.allow_model_api, "image": args.image, "image_id": image.stdout.strip() if image.returncode == 0 else None,
        "parallel_tools_enabled": bool(getattr(args, "parallel_tools", False)),
        "max_batch_tasks": int(getattr(args, "max_batch_tasks", 6)),
        "max_graph_depth": int(getattr(args, "max_graph_depth", 3)),
        "max_total_read_tools": int(getattr(args, "max_total_read_tools", 12)),
        "code_hash": digest(hashes), "model_provider": env.get("MODEL_PROVIDER") or None, "model_name": env.get("MODEL_NAME") or None}
    run_id = "run-" + digest(config)[:20]
    output = (args.output or ROOT / "runs" / run_id).resolve()
    output.mkdir(parents=True, exist_ok=True)
    run_file = output / "run_manifest.json"
    if run_file.exists():
        old = read(run_file)
        if not args.resume or old["configuration"] != config:
            raise ValueError("Existing run requires --resume and identical code/data/model/config hashes; choose new output otherwise")
    run_manifest = {"run_id": run_id, "created_at": old["created_at"] if run_file.exists() else utc(), "configuration": config, "source_hashes": hashes,
        "planned_corpus_tasks": manifest["tasks"], "planned_split_tasks": sum(c["split"] == args.split for c in contracts.values()),
        "requested_tasks": len(tasks), "requested_trials": len(tasks) * args.trials,
        "requested_by_family": {f: sum(contracts[t["case_id"]]["family_id"] == f for t in tasks) * args.trials for f in {contracts[t["case_id"]]["family_id"] for t in tasks}},
        "locked_test_contamination": "NOT_RUN" if args.split != "locked_test" else "EVALUATION_ONLY_DO_NOT_TUNE"}
    write(run_file, run_manifest)
    worker = None
    gateway = None
    reason = None
    if image.returncode:
        reason = "NO_ADAPTER"
    if args.mode == "agent":
        if not args.allow_model_api:
            reason = "NOT_RUN_OPT_IN_REQUIRED"
        elif not all(env.get(k) for k in ["MODEL_PROVIDER", "MODEL_NAME", "MODEL_API_KEY"]):
            reason = "NOT_RUN_NO_MODEL_CONFIG"
        elif env["MODEL_PROVIDER"].lower() not in {"gemini", "google", "google_gemini"}:
            reason = "NO_ADAPTER_BUDGETED_GEMINI_ONLY"
        elif not all(v is not None and v > 0 for v in [args.max_model_calls, args.max_tokens, args.max_cost, args.input_usd_per_million, args.output_usd_per_million]):
            reason = "NOT_RUN_EXPLICIT_BUDGET_AND_PRICING_REQUIRED"
        else:
            gateway = GeminiGateway(env["MODEL_NAME"], env["MODEL_API_KEY"],
                {k: config[k] for k in ["max_model_calls", "max_tokens", "max_cost", "input_usd_per_million", "output_usd_per_million", "max_output_tokens", "thinking_level", "thinking_budget", "min_model_interval", "provider_retries", "retry_base_seconds"]},
                output / "provider_ledger.json", timeout=min(args.model_timeout, args.timeout))
    try:
        for task in tasks:
            c = contracts[task["case_id"]]
            for trial_index in range(args.trials):
                trial_id = f"{task['case_id']}-{trial_index + 1:02d}"
                file = output / "trials" / (trial_id + ".json")
                if args.resume and file.exists():
                    old = read(file)
                    if old.get("run_id") != run_id:
                        raise ValueError("Trial resume hash mismatch")
                    continue
                start = utc()
                source = read(dataset / "evaluator_private" / c["initial_world_ref"])
                sandbox = Sandbox(source, c["event_schedule"], c["scope"], c["deadline"])
                trial_reason = reason or ("NOT_RUN_" + gateway.ledger["halted"] if gateway and gateway.ledger["halted"] else None)
                if trial_reason:
                    result = {"status": trial_reason, "model_calls": 0, "tokens": 0, "cost_usd": 0}
                else:
                    try:
                        if worker is None:
                            worker_env = None if gateway is None else {"MODEL_PROVIDER": "gemini", "MODEL_NAME": gateway.model,
                                "MODEL_API_KEY": "benchmark-rpc-transport-no-real-key", "MODEL_MAX_RETRIES": "0", "MODEL_FALLBACK_NAME": "",
                                "MODEL_TIMEOUT_SECONDS": str(min(args.model_timeout, args.timeout, 120)), "MODEL_BUDGET_TOKENS": str(args.max_tokens)}
                            worker = Worker(config["image_id"], args.mode, args.timeout, worker_env)
                        result = worker.run(task, sandbox, {"mode": args.mode, "timeout": args.timeout,
                            "max_model_calls": args.max_model_calls, "max_tokens": args.max_tokens,
                            "parallel_tools_enabled": config["parallel_tools_enabled"],
                            "max_batch_tasks": config["max_batch_tasks"],
                            "max_graph_depth": config["max_graph_depth"],
                            "max_total_read_tools": config["max_total_read_tools"],
                            "seed": args.seed + int(task["case_id"][:6], 16) + trial_index}, gateway, trial_id)
                    except Exception as exc:
                        result = {"status": "TIMEOUT" if isinstance(exc, TimeoutError) else "INFRA_ERROR", "error_type": type(exc).__name__,
                                  "worker_stderr": worker.stderr if worker else [], "model_calls": 0}
                        if worker:
                            worker.close()
                            worker = None
                if gateway:
                    result["valid_model_outputs"] = len(result.get("model_invocations", []))
                    result.update(gateway.totals(trial_id))
                    if not trial_reason and (result["provider_unrecovered_error_calls"] or (gateway.ledger["halted"] and result["budget_denials"])):
                        result["runtime_status"] = result["status"]
                        result["status"] = "PROVIDER_ERROR" if result["provider_unrecovered_error_calls"] else "MODEL_BUDGET_OR_PREFLIGHT_ERROR"
                    elif not trial_reason and result["model_calls"] and not result["valid_model_outputs"]:
                        result["runtime_status"] = result["status"]
                        result["status"] = "MODEL_OUTPUT_ERROR"
                score = grade(c, result, source, sandbox.events)
                record = {"run_id": run_id, "case_id": task["case_id"], "trial_id": trial_id,
                    "family_id": c["family_id"], "root_group_id": c["root_group_id"], "template_id": c["template_id"],
                    "scope": c["scope"], "policy_version": c["policy_version"], "source_refs": c["source_refs"],
                    "started_at": start, "finished_at": utc(), "public_input": task,
                    "result": result, "grade": score, "sandbox_audit": sandbox.audit, "applied_events": sandbox.events}
                write(file, record)
    finally:
        if worker:
            worker.close()
    run_manifest["end_code_hash"] = digest(source_hashes())
    run_manifest["code_unchanged_during_run"] = run_manifest["end_code_hash"] == config["code_hash"]
    if gateway:
        run_manifest["provider_usage"] = gateway.totals()
    write(run_file, run_manifest)
    return output
