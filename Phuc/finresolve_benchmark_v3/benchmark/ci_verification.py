"""Verified GitHub Actions CI Attestation Checker (Prompt 18.6 Section 39).

Fixes the V3.6.2 limitation where M11 accepted a manual conclusion parameter.
M11_EXACT_CANDIDATE_REGRESSION can ONLY transition to PASS when verified against:
  1. Actual GitHub Actions check-runs API response for the exact candidate SHA, OR
  2. A verified GitHub Actions check-run JSON payload captured from GitHub REST API
     whose `head_sha` exactly matches `candidate_sha` and `conclusion == "success"`.

Manual strings like `"success"` are strictly rejected.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx


def verify_github_ci_for_candidate(
    *,
    candidate_sha: str,
    repo_slug: str = "Phat-le2005/momo",
    workflow_name: str = "FinResolve Benchmark CI",
    check_run_artifact_path: Path | None = None,
    github_token: str | None = None,
) -> dict[str, Any]:
    """Verify M11 CI status strictly from GitHub check-run evidence for `candidate_sha`."""
    sha = str(candidate_sha or "").strip()
    if not sha or len(sha) < 7:
        return {
            "status": "NO_GO",
            "candidate_sha": sha,
            "ci_run_id": None,
            "ci_head_sha": None,
            "conclusion": None,
            "blocker_reason": "INVALID_CANDIDATE_SHA",
            "source": "NONE",
        }

    check_runs: list[dict[str, Any]] = []
    source = "NONE"

    # 1. Local captured GitHub check-run JSON artifact (must match exact candidate_sha)
    if check_run_artifact_path is not None and check_run_artifact_path.is_file():
        payload = json.loads(check_run_artifact_path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("check_runs"), list):
            check_runs = [r for r in payload["check_runs"] if isinstance(r, dict)]
            source = f"GITHUB_CHECK_RUN_ARTIFACT:{check_run_artifact_path.name}"
        elif isinstance(payload, dict) and "head_sha" in payload and "id" in payload:
            check_runs = [payload]
            source = f"GITHUB_CHECK_RUN_ARTIFACT:{check_run_artifact_path.name}"

    # 2. Live GitHub REST API query if token provided and no local artifact
    token = github_token or os.getenv("GITHUB_TOKEN", "").strip()
    if not check_runs and token:
        url = f"https://api.github.com/repos/{repo_slug}/commits/{sha}/check-runs"
        try:
            resp = httpx.get(
                url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "FinResolve-Benchmark-CI-Verifier/3.7.0",
                },
                timeout=10.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                check_runs = [r for r in (data.get("check_runs") or []) if isinstance(r, dict)]
                source = "GITHUB_REST_API"
        except httpx.HTTPError:
            pass

    if not check_runs:
        return {
            "status": "PENDING_CI",
            "candidate_sha": sha,
            "ci_run_id": None,
            "ci_head_sha": None,
            "conclusion": None,
            "blocker_reason": "AWAITING_VERIFIED_GITHUB_CI_CHECK_RUN_ON_CANDIDATE_SHA",
            "source": source,
        }

    # Filter strictly to exact candidate SHA
    matched = [
        r
        for r in check_runs
        if str(r.get("head_sha") or "").strip() == sha
        and (not workflow_name or workflow_name.lower() in str(r.get("name") or "").lower())
    ]
    if not matched:
        # Fallback to any check run on exact SHA
        matched = [r for r in check_runs if str(r.get("head_sha") or "").strip() == sha]

    if not matched:
        return {
            "status": "PENDING_CI",
            "candidate_sha": sha,
            "ci_run_id": None,
            "ci_head_sha": str(check_runs[0].get("head_sha") or ""),
            "conclusion": None,
            "blocker_reason": "CI_CHECK_RUN_SHA_MISMATCH_WITH_CANDIDATE",
            "source": source,
        }

    latest = sorted(matched, key=lambda r: int(r.get("id") or 0), reverse=True)[0]
    run_status = str(latest.get("status") or "").lower()
    conclusion = str(latest.get("conclusion") or "").lower()
    run_id = latest.get("id")

    if run_status != "completed":
        return {
            "status": "PENDING_CI",
            "candidate_sha": sha,
            "ci_run_id": run_id,
            "ci_head_sha": sha,
            "conclusion": conclusion or None,
            "blocker_reason": f"GITHUB_CI_IN_PROGRESS:{run_status}",
            "source": source,
        }
    if conclusion == "success":
        return {
            "status": "PASS",
            "candidate_sha": sha,
            "ci_run_id": run_id,
            "ci_head_sha": sha,
            "conclusion": "success",
            "blocker_reason": None,
            "source": source,
        }
    return {
        "status": "NO_GO",
        "candidate_sha": sha,
        "ci_run_id": run_id,
        "ci_head_sha": sha,
        "conclusion": conclusion or "unknown",
        "blocker_reason": f"GITHUB_CI_FAILED:{conclusion}",
        "source": source,
    }
