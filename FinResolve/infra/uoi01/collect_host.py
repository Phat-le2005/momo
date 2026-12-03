"""One Linux host sample per invocation. Docker access stays on the host."""
import argparse
import csv
import json
import os
import shutil
import subprocess
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path


def lines(command):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=6, check=True)
        return result.stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return None


def counters():
    cpu = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    rx = tx = 0
    for row in Path("/proc/net/dev").read_text().splitlines()[2:]:
        interface, values = row.split(":")
        # Physical/default uplinks only; exclude loopback and virtual Docker bridges.
        if Path("/sys/class/net", interface.strip(), "device").exists():
            fields = values.split()
            rx += int(fields[0])
            tx += int(fields[8])
    return sum(cpu), cpu[3] + cpu[4], rx, tx


def docker_metrics(project):
    listing = lines(["docker", "ps", "-a", "--filter", "label=com.docker.compose.project=" + project,
                     "--format", "{{.ID}}|{{.Names}}|{{.State}}|{{.Status}}"])
    if listing is None:
        return None
    rows = [line.split("|", 3) for line in listing][:64]
    names = [row[1] for row in rows if row[2] == "running"]
    stats = lines(["docker", "stats", "--no-stream", "--format",
                   "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}", *names]) if names else []
    readings = {}
    for line in stats or []:
        key, percent, memory = line.split("|")
        try:
            readings[key] = (float(percent.rstrip("%")), memory)
        except ValueError:
            continue
    result = []
    for _, name, state, status in rows:
        cpu, memory = readings.get(name, (None, None))
        health = next((value for value in ("unhealthy", "healthy", "starting")
                       if value in status.lower()), state)
        result.append(dict(name=name, state=health, cpu=cpu, memory=memory))
    return result


def gpu_metrics():
    binary = shutil.which("nvidia-smi")
    if not binary:
        return None
    rows = lines([binary, "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                  "--format=csv,noheader,nounits"])
    result = []
    for name, util, used, total in csv.reader(rows or [], skipinitialspace=True):
        result.append(dict(name=name, percent=int(util) if util.isdigit() else None,
                           used_mib=int(used) if used.isdigit() else None,
                           total_mib=int(total) if total.isdigit() else None))
    return result or None


def sample(mount, project):
    start = time.monotonic()
    first = counters()
    time.sleep(0.3)
    total, idle, rx, tx = counters()
    elapsed = time.monotonic() - start
    memory = {}
    for row in Path("/proc/meminfo").read_text().splitlines():
        name, _, value = row.partition(":")
        if name in {"MemTotal", "MemAvailable"}:
            memory[name] = int(value.split()[0]) * 1024
    fs = os.statvfs(mount)
    return {
        "source": "LINUX_HOST_PROCFS", "measured_at": datetime.now(UTC).isoformat(),
        "cpu_percent": round(100 * (1 - (idle - first[1]) / max(1, total - first[0])), 1),
        "ram_total": memory["MemTotal"], "ram_available": memory["MemAvailable"],
        "disk_capacity": fs.f_blocks * fs.f_frsize, "disk_available": fs.f_bavail * fs.f_frsize,
        "cpu_count": os.cpu_count(), "load": list(os.getloadavg()),
        "uptime": float(Path("/proc/uptime").read_text().split()[0]),
        "rx_bps": round((rx - first[2]) / elapsed) if rx >= first[2] and rx else None,
        "tx_bps": round((tx - first[3]) / elapsed) if tx >= first[3] and tx else None,
        "gpus": gpu_metrics(), "containers": docker_metrics(project),
    }


def publish(path, data):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     delete=False) as file:
        pending = Path(file.name)
        json.dump(data, file, allow_nan=False)
        file.flush()
        os.fchmod(file.fileno(), 0o644)
    pending.replace(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mount", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--project", default="finresolve-production")
    args = parser.parse_args()
    directory = args.output_dir.resolve(strict=True)
    current = sample(args.mount, args.project)
    history = directory / "history.json"
    try:
        with history.open("rb") as stream:
            previous = json.loads(stream.read(256001))
        cutoff = datetime.now(UTC) - timedelta(hours=1)
        points = [p for p in previous if datetime.fromisoformat(p["at"]) >= cutoff][-239:]
    except (OSError, ValueError, KeyError, TypeError):
        points = []
    points.append(dict(at=current["measured_at"], cpu=current["cpu_percent"],
                       ram=round(100 * (1 - current["ram_available"] / current["ram_total"]), 1),
                       disk=round(100 * (1 - current["disk_available"] / current["disk_capacity"]), 1),
                       rx=current["rx_bps"], tx=current["tx_bps"]))
    publish(history, points)
    publish(directory / "host.json", current)


if __name__ == "__main__":
    main()
