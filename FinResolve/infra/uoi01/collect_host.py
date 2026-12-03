"""Run directly on the Linux host and atomically publish the latest read-only sample."""

import argparse
import json
import os
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path


def cpu() -> tuple[int, int]:
    with Path("/proc/stat").open() as source:
        fields = list(map(int, source.readline().split()[1:9]))
    return sum(fields), fields[3] + fields[4]


def sample(mount: str) -> dict[str, object]:
    total, idle = cpu()
    time.sleep(0.25)
    later, later_idle = cpu()
    memory = {}
    for row in Path("/proc/meminfo").read_text().splitlines():
        name, _, value = row.partition(":")
        if name in {"MemTotal", "MemAvailable"}:
            memory[name] = int(value.split()[0]) * 1024
    fs = os.statvfs(mount)
    return {
        "source": "LINUX_HOST_PROCFS",
        "measured_at": datetime.now(UTC).isoformat(),
        "cpu_percent": round(
            100 * (1 - (later_idle - idle) / max(1, later - total)), 1
        ),
        "ram_total": memory["MemTotal"],
        "ram_available": memory["MemAvailable"],
        "disk_capacity": fs.f_blocks * fs.f_frsize,
        "disk_available": fs.f_bavail * fs.f_frsize,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mount", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    directory = args.output_dir.resolve(strict=True)
    output = directory / "host.json"
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=directory, delete=False
    ) as f:
        pending = Path(f.name)
        json.dump(sample(args.mount), f)
        f.flush()
        os.fchmod(f.fileno(), 0o644)
    pending.replace(output)


if __name__ == "__main__":
    main()
