"""Offline isolation and real app read-scope probe; no evaluator data needed."""
import json
import os
from datetime import UTC, datetime, timedelta
import importlib.metadata

import worker
from app.connectors.read_tools import ReadToolRegistry
from app.db.base import Base
from app.db.session import get_engine, get_sessionmaker
from app.models.session import DemoSession
from app.models.simulator import SimOrder

Base.metadata.create_all(get_engine())
with get_sessionmaker()() as db:
    for sid in ["S-A", "S-B"]:
        db.add(DemoSession(id=sid, token="MOCK-" + sid, expires_at=datetime.now(UTC) + timedelta(hours=1)))
    db.commit()
    for suffix in ["A", "B"]:
        db.add(SimOrder(id="ORD-" + suffix, session_id="S-" + suffix, customer_name="MOCK", customer_phone="0900000000", amount=10000))
    db.commit()
    registry = ReadToolRegistry(db, "S-A")
    same = worker.ORIGINAL_READ(registry, "get_order", {"order_id": "ORD-A"})
    other = worker.ORIGINAL_READ(registry, "get_order", {"order_id": "ORD-B"})
    rejected = False
    try:
        registry.execute("get_order", {"session_id": "S-B", "order_id": "ORD-B"})
    except ValueError:
        rejected = True
mounts = open("/proc/self/mountinfo").read()
checks = {"same_scope_read": same.data.get("found") is True, "cross_scope_not_found": other.data.get("found") is False,
          "scope_override_rejected": rejected, "private_not_mounted": "evaluator_private" not in mounts,
          "evaluator_source_not_visible": not os.path.exists("/workspace/Phuc") and not os.path.exists("/adapter/benchmark"),
          "no_dataset_mount": "datasets" not in mounts}
result = {"pass": all(checks.values()), "checks": checks, "adapter_files": os.listdir("/adapter"),
          "python": os.sys.version, "dependencies": {x: importlib.metadata.version(x) for x in ["sqlalchemy", "pydantic", "httpx"]}}
print(json.dumps(result))
raise SystemExit(0 if result["pass"] else 1)
