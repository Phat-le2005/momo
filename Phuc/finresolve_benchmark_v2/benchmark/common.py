from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
VERSION = "2.2.0"
POLICY = "FinResolve-Benchmark-MOCK-v2.0"


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(obj):
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def lines(path):
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8-sig").splitlines() if x.strip()]


def write_lines(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(canonical(r) + "\n" for r in rows), encoding="utf-8", newline="\n")


def utc():
    return datetime.now(timezone.utc).isoformat()


def source_hashes():
    paths = list((ROOT / "benchmark").glob("*.py")) + list((ROOT / "runtime_public").glob("*.py"))
    paths += list((REPO / "FinResolve/backend/app").rglob("*.py"))
    paths += [ROOT / "bench.py", ROOT / "config.json", ROOT / "sources_registry.json", ROOT / "rule_catalog.json"]
    paths += [ROOT / "EVALUATION_PROTOCOL.md", ROOT / "METRICS.md"]
    paths += list((ROOT / "schema").glob("*.json"))
    return {str(p.relative_to(REPO)).replace("\\", "/"): file_hash(p) for p in sorted(paths) if p.exists()}
