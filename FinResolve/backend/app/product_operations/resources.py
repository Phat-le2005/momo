"""Validate the host collector's read-only, atomically replaced files."""

from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter

Number = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Percent = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]


class Container(BaseModel):
    name: str = Field(max_length=180)
    state: Literal[
        "healthy",
        "unhealthy",
        "starting",
        "running",
        "exited",
        "created",
        "paused",
        "restarting",
        "removing",
        "dead",
    ]
    cpu: Number | None
    memory: str | None = Field(max_length=80)


class GPU(BaseModel):
    name: str = Field(max_length=120)
    percent: Percent | None
    used_mib: Number | None
    total_mib: Number | None


class Host(BaseModel):
    model_config = ConfigDict(strict=False)
    source: Literal["LINUX_HOST_PROCFS"]
    measured_at: AwareDatetime
    cpu_percent: Percent
    ram_total: Number = Field(gt=0)
    ram_available: Number
    disk_capacity: Number = Field(gt=0)
    disk_available: Number
    cpu_count: int | None = Field(default=None, gt=0)
    load: tuple[Number, Number, Number] | None = None
    uptime: Number | None = None
    rx_bps: Number | None = None
    tx_bps: Number | None = None
    gpus: list[GPU] | None = Field(default=None, max_length=32)
    containers: list[Container] | None = Field(default=None, max_length=64)


class Point(BaseModel):
    at: AwareDatetime
    cpu: Percent
    ram: Percent
    disk: Percent
    rx: Number | None = None
    tx: Number | None = None


history_adapter: TypeAdapter[list[Point]] = TypeAdapter(
    Annotated[list[Point], Field(max_length=240)]
)


@lru_cache(maxsize=4)
def _read(path: Path, stamp: int, size: int, history: bool) -> Any:
    if size > (256000 if history else 64000):
        raise ValueError("oversized snapshot")
    with path.open("rb") as stream:
        raw = stream.read(size + 1)
    return history_adapter.validate_json(raw) if history else Host.model_validate_json(raw)


def read(path: Path, *, history: bool = False) -> Any:
    stat = path.stat()
    return _read(path, stat.st_mtime_ns, stat.st_size, history)


def resources(path: str) -> dict[str, Any]:
    result: dict[str, Any] = {"host": {"state": "UNAVAILABLE"}, "history": [], "alerts": []}
    if not path:
        return result
    now = datetime.now(UTC)
    try:
        points: list[Point] = read(Path(path).with_name("history.json"), history=True)
        result["history"] = [
            p.model_dump() for p in points if now - timedelta(hours=1) <= p.at <= now
        ]
    except (OSError, ValueError):
        pass
    try:
        host: Host = read(Path(path))
        age = (now - host.measured_at).total_seconds()
        if (
            age < -2
            or host.ram_available > host.ram_total
            or host.disk_available > host.disk_capacity
        ):
            return result
    except (OSError, ValueError):
        return result
    state = "STALE" if age > 45 else "CURRENT"
    result["host"] = {
        **host.model_dump(),
        "state": state,
        "gpu": "DETECTED" if host.gpus else "UNKNOWN",
    }
    if state == "CURRENT":
        utilization = {
            "CPU": host.cpu_percent,
            "RAM": 100 * (1 - host.ram_available / host.ram_total),
            "Disk": 100 * (1 - host.disk_available / host.disk_capacity),
        }
        result["alerts"] = [key for key, value in utilization.items() if value >= 90]
    return result
