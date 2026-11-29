"""Run backend integration checks on an isolated, unpublished PostgreSQL tmpfs."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
import uuid
from pathlib import Path

BENCH=Path(__file__).resolve().parents[1]
REPO=BENCH.parents[1]


def command(args,check=True):
    result=subprocess.run(args,capture_output=True,text=True,encoding="utf-8",errors="replace")
    if check and result.returncode:raise RuntimeError(result.stderr[-2000:] or result.stdout[-2000:])
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--image",default="finresolve-benchmark-tests:20261129")
    parser.add_argument("--output",type=Path,default=BENCH/"validation/local")
    args=parser.parse_args();output=args.output.resolve();output.mkdir(parents=True,exist_ok=True)
    command(["docker","image","inspect",args.image,"--format","{{.Id}}"])
    tag="finresolve-eda-check-"+uuid.uuid4().hex[:10];database=tag+"-db"
    command(["docker","network","create","--internal",tag])
    results=[]
    try:
        command(["docker","run","--detach","--name",database,"--network",tag,"--network-alias","bench-db",
                 "--memory","512m","--tmpfs","/var/lib/postgresql/data:rw,size=256m",
                 "-e","POSTGRES_HOST_AUTH_METHOD=trust","-e","POSTGRES_USER=benchmark",
                 "-e","POSTGRES_DB=benchmark_eda","postgres:16-alpine"])
        for _ in range(30):
            if command(["docker","exec",database,"pg_isready","-U","benchmark","-d","benchmark_eda"],check=False).returncode==0:break
            time.sleep(1)
        else:raise RuntimeError("Disposable PostgreSQL did not become ready")
        base=["docker","run","--rm","--network",tag,"--mount",f"type=bind,source={REPO/'FinResolve'},target=/repo/FinResolve,readonly",
              "--tmpfs","/tmp:rw","-w","/repo/FinResolve/backend","-e","PYTHONPATH=/repo/FinResolve/backend",
              "-e","PYTHONDONTWRITEBYTECODE=1","-e","TEST_DATABASE_URL=postgresql+psycopg://benchmark@bench-db/benchmark_eda",
              "--entrypoint","python",args.image]
        changed=["app/ai_core/context.py","app/ai_core/runtime.py","app/ai_core/understanding.py","app/connectors/read_tools.py","app/connectors/tool_contracts.py"]
        specs=[("pytest",["-m","pytest","-p","no:cacheprovider","-q","-ra"]),
               ("ruff",["-m","ruff","check","--no-cache",*changed,"tests/test_benchmark_reliability_v2.py"]),
               ("mypy",["-m","mypy","--cache-dir=/tmp/mypy",*changed])]
        for name,extra in specs:
            started=time.perf_counter();result=command(base+extra,check=False)
            text=re.sub(r"\b(?:dsk_[A-Za-z0-9_-]+|dmk_[A-Za-z0-9_.-]+)","[REDACTED_TEST_TOKEN]",result.stdout+result.stderr)
            (output/(name+".log")).write_text(text,encoding="utf-8")
            row={"check":name,"exit_code":result.returncode,"seconds":round(time.perf_counter()-started,2),"log":name+".log"}
            results.append(row);print(json.dumps(row),flush=True)
    finally:
        command(["docker","rm","-f",database],check=False)
        cleanup=command(["docker","network","rm",tag],check=False)
        summary={"pass":bool(results) and all(r["exit_code"]==0 for r in results),"checks":results,
                 "database":"isolated PostgreSQL tmpfs; no host port or live DB","network_removed":cleanup.returncode==0}
        (output/"summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    raise SystemExit(0 if summary["pass"] else 1)


if __name__=="__main__":main()
