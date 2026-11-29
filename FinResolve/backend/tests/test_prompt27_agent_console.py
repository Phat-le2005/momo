"""Integration regressions for exact run scope, read-back truth and mixed-source cursors."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.ai_core.runtime import BoundedAgentRuntime
from app.db.session import get_sessionmaker
from app.models.actions import ActionExecution, ActionProposal, Verification
from app.models.cases import Case, CaseEvent, Evidence
from app.models.supervisor import SupervisorActivity, SupervisorJob, SupervisorState


def seed(sid: str) -> None:
    with get_sessionmaker()() as db:
        db.add(
            Case(
                id="CASE-CONSOLE",
                session_id=sid,
                goal="Kiểm tra thanh toán",
                state="INVESTIGATING",
                version=1,
            )
        )
        db.add(SupervisorState(session_id=sid, world_epoch=1))
        db.flush()
        db.add(
            Evidence(
                id="EVD-A",
                case_id="CASE-CONSOLE",
                session_id=sid,
                kind="OBSERVED_FACT",
                source="MOCK",
                source_ref="PAY-A",
                payload_json={"paid": True},
            )
        )
        for i, rid in enumerate(("RUN-A", "RUN-B")):
            db.add(
                CaseEvent(
                    id=f"CE-{i}",
                    case_id="CASE-CONSOLE",
                    session_id=sid,
                    type="INVESTIGATION_STARTED",
                    payload_json={"run_id": rid, "model_mode": "DEMO_RULES", "is_fallback": True},
                )
            )
            db.add(
                ActionProposal(
                    id=f"PROP-{i}",
                    session_id=sid,
                    case_id="CASE-CONSOLE",
                    investigation_run_id=rid,
                    action_type="ORDER_SYNC",
                    status="EXECUTED" if i == 0 else "PROPOSED",
                    expected_version=1,
                    evidence_refs=["EVD-A"] if i == 0 else [],
                )
            )
        db.flush()
        db.add(
            ActionExecution(
                id="EX-A", proposal_id="PROP-0", idempotency_key="idem-A", state="EXECUTED"
            )
        )
        db.flush()
        db.add(
            Verification(
                id="VER-A",
                case_id="CASE-CONSOLE",
                action_execution_id="EX-A",
                case_version=1,
                verdict="PASSED",
            )
        )
        db.add(
            CaseEvent(
                id="CE-TOOL",
                case_id="CASE-CONSOLE",
                session_id=sid,
                type="TOOL_READ_COMPLETED",
                payload_json={
                    "run_id": "RUN-A",
                    "tool_name": "get_payment_record",
                    "args": {"payment_id": "PAY-A"},
                    "status": "OK",
                    "evidence_id": "EVD-A",
                },
            )
        )
        db.commit()


def headers(active_session: dict[str, str]) -> dict[str, str]:
    return {"X-Demo-Session": active_session["token"]}


def test_no_auth_unknown_run_and_other_session(
    client: TestClient, active_session: dict[str, str]
) -> None:
    seed(active_session["id"])
    assert client.get("/api/v1/agent-console/overview").status_code == 401
    assert (
        client.get(
            "/api/v1/agent-console/runs/missing", headers=headers(active_session)
        ).status_code
        == 404
    )
    other = client.post("/api/v1/demo/sessions", json={}).json()
    h = {"X-Demo-Session": other["token"]}
    for suffix in ("", "/events"):
        assert client.get(f"/api/v1/agent-console/runs/RUN-A{suffix}", headers=h).status_code == 404
    assert client.get("/api/v1/agent-console/runs", headers=h).json()["total_count"] == 0


def test_two_runs_same_case_keep_actions_and_evidence_separate(
    client: TestClient, active_session: dict[str, str]
) -> None:
    seed(active_session["id"])
    a = client.get("/api/v1/agent-console/runs/RUN-A", headers=headers(active_session))
    assert a.status_code == 200, a.text
    b = client.get("/api/v1/agent-console/runs/RUN-B", headers=headers(active_session)).json()
    assert a.json()["summary"]["status"] == "VERIFIED"
    assert b["summary"]["status"] == "WAITING_APPROVAL"
    assert [p["id"] for p in a.json()["proposals"]] == ["PROP-0"]
    assert [p["id"] for p in b["proposals"]] == ["PROP-1"]
    assert b["verifications"] == [] and b["executions"] == [] and b["evidence_items"] == []
    assert all(e["metadata"].get("run_id") == "RUN-A" for e in a.json()["events"])
    assert a.json()["summary"]["tools_called_count"] == 1
    assert a.json()["flow_steps"][2]["event_ids"]
    overview = client.get("/api/v1/agent-console/overview", headers=headers(active_session)).json()
    assert overview["total_runs_count"] == 2 and overview["verified_recoveries_count"] == 1
    assert overview["workspace_role"] == "READ_ONLY_PREVIEW"
    assert overview["recovery_breakdown"]["commerce_self_synced"] is None
    assert (
        client.get(
            "/api/v1/agent-console/runs?status=WAITING_APPROVAL", headers=headers(active_session)
        ).json()["total_count"]
        == 1
    )


@pytest.mark.parametrize(
    "mode", ["new_failed_verification", "stale_version", "new_unknown_execution"]
)
def test_old_pass_never_overrides_new_failure_or_stale_case(
    client: TestClient, active_session: dict[str, str], mode: str
) -> None:
    seed(active_session["id"])
    with get_sessionmaker()() as db:
        if mode == "stale_version":
            db.get(Case, "CASE-CONSOLE").version = 2
        elif mode == "new_unknown_execution":
            db.add(
                ActionExecution(
                    id="EX-NEW",
                    proposal_id="PROP-0",
                    idempotency_key="idem-new",
                    state="UNKNOWN",
                    created_at=datetime.now(UTC) + timedelta(seconds=2),
                )
            )
        else:
            db.add(
                Verification(
                    id="VER-NEW",
                    case_id="CASE-CONSOLE",
                    action_execution_id="EX-A",
                    case_version=1,
                    verdict="FAILED",
                    checked_at=datetime.now(UTC) + timedelta(seconds=1),
                )
            )
        db.commit()
    result = client.get("/api/v1/agent-console/runs/RUN-A", headers=headers(active_session)).json()
    assert result["summary"]["status"] != "VERIFIED"
    assert result["flow_steps"][-1]["status"] != "VERIFIED"


def test_all_mixed_events_and_late_arrival_use_same_stable_cursor(
    client: TestClient, active_session: dict[str, str]
) -> None:
    seed(active_session["id"])
    with get_sessionmaker()() as db:
        for i in range(210):
            db.add(
                SupervisorActivity(
                    id=f"ACT-{i}",
                    session_id=active_session["id"],
                    world_epoch=1,
                    run_id="RUN-A",
                    case_id="CASE-CONSOLE",
                    seq=1000 + i,
                    kind="TOOL_INVOKED",
                    title_vi="Đọc nguồn",
                    metadata_json={"tool_name": "get_order"},
                )
            )
        db.commit()
    url = "/api/v1/agent-console/runs/RUN-A"
    detail = client.get(url, headers=headers(active_session)).json()
    assert len(detail["events"]) == 200
    cursor, seen = 0, []
    while True:
        response = client.get(
            f"{url}/events?after_seq={cursor}&limit=71", headers=headers(active_session)
        )
        assert response.status_code == 200, response.text
        page = response.json()
        seen.extend(e["event_id"] for e in page["events"])
        cursor = page["next_cursor"]
        if not page["has_more"]:
            break
    assert len(seen) == len(set(seen)) == 212
    assert {e["event_id"]: e["seq"] for e in detail["events"]} == {
        e["event_id"]: e["seq"]
        for e in client.get(url, headers=headers(active_session)).json()["events"]
    }
    with get_sessionmaker()() as db:
        db.add(
            CaseEvent(
                id="CE-LATE",
                case_id="CASE-CONSOLE",
                session_id=active_session["id"],
                type="TOOL_READ_COMPLETED",
                created_at=datetime.now(UTC) - timedelta(days=1),
                payload_json={"run_id": "RUN-A", "tool_name": "get_order"},
            )
        )
        db.commit()
    late = client.get(f"{url}/events?after_seq={cursor}", headers=headers(active_session)).json()
    assert [e["event_id"] for e in late["events"]] == ["CASE:CE-LATE"]
    assert late["next_cursor"] > cursor


def test_invoked_tool_and_unverified_audit_are_not_success(
    client: TestClient, active_session: dict[str, str]
) -> None:
    seed(active_session["id"])
    with get_sessionmaker()() as db:
        for seq, kind in enumerate(("TOOL_INVOKED", "VERIFICATION_REQUESTED"), 1):
            db.add(
                SupervisorActivity(
                    id=f"ONLY-{seq}",
                    session_id=active_session["id"],
                    world_epoch=1,
                    run_id="RUN-B",
                    seq=seq,
                    kind=kind,
                    title_vi="Đang chờ kết quả",
                )
            )
        db.commit()
    result = client.get("/api/v1/agent-console/runs/RUN-B", headers=headers(active_session)).json()
    assert result["flow_steps"][2]["status"] == "RUNNING"
    assert result["flow_steps"][-1]["status"] != "VERIFIED"


def test_running_job_is_bound_by_recorded_job_id_before_result_exists(
    client: TestClient, active_session: dict[str, str]
) -> None:
    seed(active_session["id"])
    with get_sessionmaker()() as db:
        db.add(
            SupervisorJob(
                id="LIVE-JOB",
                session_id=active_session["id"],
                world_epoch=1,
                job_type="CASE_INVESTIGATION",
                dedupe_key="live",
                status="RUNNING",
                target_case_id="CASE-CONSOLE",
            )
        )
        evt = db.get(CaseEvent, "CE-0")
        evt.payload_json = {**evt.payload_json, "job_id": "LIVE-JOB", "world_epoch": 1}
        db.commit()
    result = client.get("/api/v1/agent-console/runs", headers=headers(active_session)).json()
    assert {r["run_id"] for r in result["runs"]} == {"RUN-A", "RUN-B"}
    assert next(r for r in result["runs"] if r["run_id"] == "RUN-A")["job_id"] == "LIVE-JOB"


def test_new_runtime_logs_remain_visible_after_reset_epoch(
    client: TestClient, active_session: dict[str, str]
) -> None:
    seed(active_session["id"])
    with get_sessionmaker()() as db:
        db.get(SupervisorState, active_session["id"]).world_epoch = 2
        db.add(
            Case(
                id="CASE-AFTER-RESET",
                session_id=active_session["id"],
                goal="Khách chưa cung cấp mã đơn hàng",
                state="NEW",
                version=1,
            )
        )
        db.commit()
        BoundedAgentRuntime(db).investigate_case(
            case_id="CASE-AFTER-RESET", session_id=active_session["id"], run_id="RUN-AFTER-RESET"
        )
    response = client.get(
        "/api/v1/agent-console/runs/RUN-AFTER-RESET", headers=headers(active_session)
    )
    assert response.status_code == 200, response.text
    assert response.json()["events"]
    assert all(e["world_epoch"] == 2 for e in response.json()["events"])
    assert (
        client.get("/api/v1/agent-console/runs/RUN-A", headers=headers(active_session)).status_code
        == 404
    )


def test_epoch_fences_case_events_and_queued_start_is_unknown(
    client: TestClient, active_session: dict[str, str]
) -> None:
    seed(active_session["id"])
    with get_sessionmaker()() as db:
        db.get(SupervisorState, active_session["id"]).world_epoch = 2
        db.add(
            SupervisorJob(
                id="JOB-NEW",
                session_id=active_session["id"],
                world_epoch=2,
                job_type="CASE_INVESTIGATION",
                dedupe_key="new-world",
                target_case_id="CASE-CONSOLE",
                status="QUEUED",
            )
        )
        db.commit()
    assert (
        client.get("/api/v1/agent-console/runs/RUN-A", headers=headers(active_session)).status_code
        == 404
    )
    listing = client.get("/api/v1/agent-console/runs", headers=headers(active_session)).json()
    assert listing["total_count"] == 1
    assert listing["runs"][0]["status"] == "QUEUED"
    assert listing["runs"][0]["started_at"] is None
    assert listing["runs"][0]["model_mode"] == "UNKNOWN"


def test_nested_and_free_text_secrets_are_redacted_without_business_writes(
    client: TestClient, active_session: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(active_session["id"])
    secret = "console-test-credential-do-not-leak"  # noqa: S105 - synthetic redaction fixture
    monkeypatch.setenv("EXPERIENCE_OPERATOR_TOKEN", secret)
    with get_sessionmaker()() as db:
        db.add(
            SupervisorActivity(
                id="ACT-SECRET",
                session_id=active_session["id"],
                world_epoch=1,
                run_id="RUN-A",
                seq=999,
                kind="TOOL_FAILED",
                title_vi=f"Lỗi {secret}",
                detail_vi="Bearer secret-value-12345 password=hunter222",
                metadata_json={
                    "nested": {"Authorization": "secret"},
                    "error": secret,
                    "token_usage": {"total_tokens": 19},
                },
            )
        )
        db.commit()
    result = client.get("/api/v1/agent-console/runs/RUN-A", headers=headers(active_session))
    assert result.status_code == 200, result.text
    assert (
        secret not in result.text
        and "secret-value-12345" not in result.text
        and "hunter222" not in result.text
    )
    event = next(e for e in result.json()["events"] if e["event_id"] == "ACT:ACT-SECRET")
    assert event["metadata"]["nested"]["Authorization"] == "[REDACTED]"
    assert event["metadata"]["token_usage"]["total_tokens"] == 19
    with get_sessionmaker()() as db:
        assert db.get(Case, "CASE-CONSOLE").version == 1
        assert db.get(ActionExecution, "EX-A").state == "EXECUTED"
