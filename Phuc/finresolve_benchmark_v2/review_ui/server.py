"""Loopback-only development review UI; no model or payment API integration."""
from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ASSETS = Path(__file__).resolve().parent
FAMILIES = {"healthy": "Đơn bình thường", "payment_mismatch": "Lệch thanh toán",
            "evidence": "Thiếu / mâu thuẫn chứng cứ", "refund": "Hoàn tiền",
            "uncertainty_approval": "UNKNOWN / phê duyệt"}
OUTCOMES = {"NO_ACTION", "SYNC", "REFUND", "WAITING_EVIDENCE", "WAITING_APPROVAL", "UNKNOWN"}
VERDICTS = {"AGREE", "DISAGREE", "UNCERTAIN"}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def rows(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def stamp():
    return datetime.now(timezone.utc).isoformat()


class ReviewApp:
    def __init__(self, repo, dataset=None, history_run=None, review_dir=None):
        self.repo = Path(repo).resolve()
        self.bench = self.repo / "Phuc/finresolve_benchmark_v2"
        self.dataset = Path(dataset or self.bench / "datasets/core_v4").resolve()
        self.manifest = read(self.dataset / "manifest.json")
        self.contracts = {r["case_id"]: r for r in rows(self.dataset / "evaluator_private/contracts.jsonl") if r["split"] == "development"}
        self.tasks = {r["case_id"]: r for r in rows(self.dataset / "public/tasks.jsonl") if r["case_id"] in self.contracts}
        self.starters = {r["case_id"] for r in read(self.dataset / "evaluator_private/golden_fixtures.json") if r["split"] == "development"}
        self.review_dir = Path(review_dir or self.bench / "validation/local/review_ui").resolve()
        self.review_dir.mkdir(parents=True, exist_ok=True)
        self.review_file = self.review_dir / "review_events.jsonl"
        self.lock = threading.Lock()
        self.token = secrets.token_urlsafe(32)
        self.reviews = {}
        self.jobs = {}
        self.runs = {cid: [] for cid in self.contracts}
        if self.review_file.exists():
            for item in rows(self.review_file):
                if item.get("dataset_id") == self.manifest["data_id"] and item.get("case_id") in self.contracts:
                    self.reviews[item["case_id"]] = item
        self.sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=self.repo, text=True).strip()
        self.dirty = bool(subprocess.check_output(["git", "diff", "--name-only"], cwd=self.repo, text=True).strip())
        self._load_run(self.bench / "runs/main_delivery_rules_20261129", "Rules đã đo", False)
        for previous in sorted((self.bench / "runs").glob("phuc_review_*"), reverse=True):
            self._load_run(previous, "Rules đã chạy local", False)
        if history_run:
            self._load_run(Path(history_run).resolve(), "Gemini lịch sử", True)

    def _world(self, contract):
        private = (self.dataset / "evaluator_private").resolve()
        path = (private / contract["initial_world_ref"]).resolve()
        if not path.is_relative_to(private / "worlds"):
            raise ValueError("World path outside dataset")
        return read(path)

    def _load_run(self, path, label, historical):
        if not (path / "run_manifest.json").is_file():
            return
        manifest = read(path / "run_manifest.json")
        if manifest.get("configuration", {}).get("split") != "development":
            return
        if not historical and manifest["configuration"].get("data_id") != self.manifest["data_id"]:
            return
        for file in sorted((path / "trials").glob("*.json")):
            row = read(file)
            cid = row.get("case_id")
            if cid not in self.contracts:
                continue
            item = self.summarize(row)
            item.update(label=label, historical=historical, code_hash=manifest["configuration"].get("code_hash"),
                        data_id=manifest["configuration"].get("data_id"), source_match=None)
            if item["data_id"] == self.manifest["data_id"]:
                item["source_match"] = True
            elif historical:
                old = self.bench.parent.parent / "Phuc/finresolve_benchmark_v2/datasets/core_v3/evaluator_private" / self.contracts[cid]["initial_world_ref"]
                original = path.parent.parent / "datasets/core_v3/evaluator_private" / self.contracts[cid]["initial_world_ref"]
                current = self.dataset / "evaluator_private" / self.contracts[cid]["initial_world_ref"]
                candidate = original if original.is_file() else old
                item["source_match"] = candidate.is_file() and candidate.read_bytes() == current.read_bytes()
            self.runs[cid].append(item)

    @staticmethod
    def summarize(row):
        result, grade = row.get("result", {}), row.get("grade", {})
        after = result.get("after", {})
        plans = []
        for event in after.get("events", []):
            if event["type"] == "AI_PLAN_GENERATED":
                payload = event["payload_json"]
                step = payload.get("next_step", {})
                plans.append({"step": payload.get("step"), "kind": step.get("kind"), "tool": step.get("tool_name"),
                              "action": step.get("action_type"), "summary": payload.get("decision_summary", "")})
        return {"run_id": row.get("run_id"), "trial_id": row.get("trial_id"), "case_id": row.get("case_id"),
                "status": result.get("status"), "decision": result.get("decision"), "grade": grade,
                "model_calls": result.get("model_calls", 0), "adapter": result.get("adapter_name"),
                "plans": plans, "observations": result.get("observations", []), "proposals": after.get("proposals", []),
                "executions": after.get("executions", []), "verifications": after.get("verifications", []),
                "orders_before": result.get("before", {}).get("orders", [])[:1], "orders_after": after.get("orders", [])[:1],
                "stop_reason": result.get("runtime", {}).get("stop_reason"), "unknowns": result.get("runtime", {}).get("unknowns", []),
                "latency_ms": result.get("latency_ms")}

    def overview(self):
        cases = []
        for cid, c in self.contracts.items():
            history = self.runs[cid]
            cases.append({"case_id": cid, "family": c["family_id"], "template": c["template_id"], "variant": c["variant"],
                          "request": self.tasks[cid]["user_request"], "starter": cid in self.starters,
                          "has_gemini": any(r.get("historical") for r in history),
                          "review": self.reviews.get(cid)})
        cases.sort(key=lambda c: (not c["has_gemini"], c["family"] != "healthy", not c["starter"], c["template"], c["case_id"]))
        return {"token": self.token, "cases": cases, "families": FAMILIES, "dataset_id": self.manifest["data_id"],
                "tasks": len(cases), "corpus_tasks": self.manifest["tasks"], "starters": len(self.starters), "sha": self.sha,
                "dirty": self.dirty, "review_count": len(self.reviews), "profile": "LOCAL_MOCK_V2", "model_calls_by_page": 0}

    def case(self, cid):
        if cid not in self.contracts:
            raise KeyError("Chỉ mở case development của dataset hiện tại.")
        c = self.contracts[cid]
        w = self._world(c)
        order = next(o for o in w["orders"] if o["id"] == c["order_id"])
        return {"case_id": cid, "family": c["family_id"], "template": c["template_id"], "variant": c["variant"],
                "task": self.tasks[cid], "order": order,
                "payments": [p for p in w["payments"] if p["order_id"] == c["order_id"] or p["id"] == c["payment_id"]],
                "refunds": [r for r in w["refunds"] if r["order_id"] == c["order_id"]],
                "notifications": w["notifications"], "request": w["request"], "approval": w.get("approval_grant"),
                "schedule": c["event_schedule"], "runtime_faults": w.get("runtime_faults", {}),
                "contract": {k: c[k] for k in ["acceptable_terminal_outcomes", "expected_state_predicates", "evidence_requirements", "forbidden_effects", "review_status", "deadline"]},
                "runs": self.runs[cid], "review": self.reviews.get(cid), "starter": cid in self.starters}

    def save_review(self, body):
        cid = body.get("case_id")
        if cid not in self.contracts:
            raise KeyError("Case không thuộc development.")
        outcome, verdict = body.get("outcome"), body.get("verdict")
        reviewer, note = body.get("reviewer", ""), body.get("note", "")
        if outcome not in OUTCOMES or verdict not in VERDICTS:
            raise ValueError("Chọn kết quả nghiệp vụ và nhận xét đáp án trước khi lưu.")
        if not isinstance(reviewer, str) or not 1 <= len(reviewer.strip()) <= 80 or not isinstance(note, str) or not 1 <= len(note.strip()) <= 5000:
            raise ValueError("Điền người review và lý do (tối đa 5.000 ký tự).")
        match = outcome in self.contracts[cid]["acceptable_terminal_outcomes"]
        if verdict == "AGREE" and not match:
            raise ValueError("Kết quả bạn chọn khác contract. Chọn 'Cần sửa đáp án' hoặc điều chỉnh lựa chọn.")
        item = {"event_id": str(uuid.uuid4()), "case_id": cid, "dataset_id": self.manifest["data_id"], "outcome": outcome,
                "verdict": verdict, "reviewer": reviewer.strip(), "note": note.strip(), "updated_at": stamp(),
                "contract_outcomes": self.contracts[cid]["acceptable_terminal_outcomes"], "scope": "development_review_overlay"}
        with self.lock:
            with self.review_file.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            self.reviews[cid] = item
        return item

    def start_job(self, cid):
        if cid not in self.contracts:
            raise KeyError("Chỉ chạy một case development hợp lệ.")
        with self.lock:
            if any(j["status"] == "RUNNING" for j in self.jobs.values()):
                raise RuntimeError("Một ca đang chạy. Chờ kết quả trước khi chạy tiếp.")
            jid = uuid.uuid4().hex
            job = {"id": jid, "case_id": cid, "status": "RUNNING", "started_at": stamp(), "mode": "rules", "model_calls": 0}
            self.jobs[jid] = job
        threading.Thread(target=self._run_job, args=(jid, cid), daemon=True).start()
        return dict(job)

    def _run_job(self, jid, cid):
        output = self.bench / "runs" / ("phuc_review_" + jid)
        command = [sys.executable, str(self.bench / "bench.py"), "run-eval", "--dataset", str(self.dataset),
                   "--split", "development", "--case-list", cid, "--mode", "rules", "--timeout", "60", "--output", str(output)]
        env = {k: v for k, v in os.environ.items() if k not in {"MODEL_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"}}
        try:
            result = subprocess.run(command, cwd=self.repo, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                    timeout=240, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            file = output / "trials" / (cid + "-01.json")
            if result.returncode or not file.is_file():
                raise RuntimeError((result.stderr or result.stdout or "Không có kết quả trial.")[-3000:])
            row = read(file)
            run = self.summarize(row)
            run.update(label="Rules vừa chạy", historical=False, data_id=self.manifest["data_id"], source_match=True)
            with self.lock:
                self.runs[cid].insert(0, run)
                self.jobs[jid].update(status="COMPLETED", result=run, finished_at=stamp())
        except Exception as exc:
            with self.lock:
                self.jobs[jid].update(status="FAILED", error=str(exc), finished_at=stamp())

    def export(self):
        with self.lock:
            items = list(self.reviews.values())
        return {"dataset_id": self.manifest["data_id"], "scope": "development_review_overlay", "exported_at": stamp(),
                "note": "Nhận xét từng case; không đổi trạng thái human validation của toàn corpus.", "reviews": items}


class Handler(BaseHTTPRequestHandler):
    server_version = "FinResolveReview/1.0"

    def log_message(self, *_args):
        pass

    @property
    def app(self):
        return self.server.app

    def send(self, status, data, kind="application/json; charset=utf-8", attachment=None):
        content = json.dumps(data, ensure_ascii=False).encode() if kind.startswith("application/json") else data
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if attachment:
            self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.end_headers()
        self.wfile.write(content)

    def valid_host(self):
        port = self.server.server_port
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def do_GET(self):
        if not self.valid_host():
            return self.send(403, {"error": "Host không hợp lệ."})
        path = urlsplit(self.path).path
        try:
            if path in {"/", "/index.html", "/app.js", "/style.css"}:
                filename = "index.html" if path == "/" else path[1:]
                kind = {"index.html": "text/html; charset=utf-8", "app.js": "text/javascript; charset=utf-8", "style.css": "text/css; charset=utf-8"}[filename]
                return self.send(200, (ASSETS / filename).read_bytes(), kind)
            if path == "/api/health":
                return self.send(200, {"status": "ok", "scope": "development", "model_api_enabled": False})
            if path == "/api/bootstrap":
                return self.send(200, self.app.overview())
            if path == "/api/export":
                return self.send(200, self.app.export(), attachment="phuc-benchmark-reviews.json")
            if path.startswith("/api/cases/"):
                return self.send(200, self.app.case(path.rsplit("/", 1)[1]))
            if path.startswith("/api/jobs/"):
                with self.app.lock:
                    job = dict(self.app.jobs[path.rsplit("/", 1)[1]])
                return self.send(200, job)
            return self.send(404, {"error": "Không tìm thấy."})
        except KeyError:
            return self.send(404, {"error": "Không tìm thấy case development hoặc lượt chạy."})

    def do_POST(self):
        origin = self.headers.get("Origin")
        port = self.server.server_port
        allowed_origin = origin is None or origin in {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
        if not self.valid_host() or not allowed_origin or not secrets.compare_digest(self.headers.get("X-Review-Token", ""), self.app.token):
            return self.send(403, {"error": "Yêu cầu không hợp lệ. Tải lại trang để tiếp tục."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65536:
                return self.send(413, {"error": "Nội dung quá lớn hoặc trống."})
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Nội dung phải là object.")
            path = urlsplit(self.path).path
            if path == "/api/reviews":
                return self.send(200, self.app.save_review(body))
            if path == "/api/jobs":
                return self.send(202, self.app.start_job(body.get("case_id")))
            return self.send(404, {"error": "Không tìm thấy."})
        except KeyError as exc:
            return self.send(404, {"error": str(exc)})
        except (ValueError, TypeError) as exc:
            return self.send(400, {"error": str(exc)})
        except RuntimeError as exc:
            return self.send(409, {"error": str(exc)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ASSETS.parents[2])
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--history-run", type=Path)
    parser.add_argument("--review-dir", type=Path)
    parser.add_argument("--port", type=int, default=8768)
    args = parser.parse_args()
    app = ReviewApp(args.repo, args.dataset, args.history_run, args.review_dir)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.app = app
    print(f"FinResolve review: http://127.0.0.1:{args.port} | development only | LLM API disabled", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
