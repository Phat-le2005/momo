"""Append-only, secret-free engineering campaign journal."""
import json
from datetime import datetime, timezone
from pathlib import Path

from .common import ROOT

CAMPAIGN = ROOT / "campaigns/reliability_20261129_v1"


def event(stage, message, **details):
    CAMPAIGN.mkdir(parents=True, exist_ok=True)
    row = {"at": datetime.now(timezone.utc).isoformat(), "stage": stage, "message": message, **details}
    serialized = json.dumps(row, ensure_ascii=False)
    if any(s in serialized for s in ["MODEL_API_KEY=", "GEMINI_API_KEY=", "x-goog-api-key"]):
        raise ValueError("Credential fields are forbidden in campaign logs")
    with (CAMPAIGN / "events.jsonl").open("a", encoding="utf-8") as f:
        f.write(serialized + "\n")


def checkpoint(stage, **details):
    path = CAMPAIGN / "checkpoint.json"
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    state.update(status=stage, updated_at=datetime.now(timezone.utc).isoformat(), **details)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    event(stage, "Checkpoint updated", details=details)
