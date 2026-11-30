"""Five business outcomes, whole-case trace, idempotency and scope boundaries."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.db.session import get_sessionmaker
from app.models.actions import ActionExecution, ActionProposal
from app.models.cases import Case
from app.models.simulator import SimOrder, SimRefund
from app.models.supervisor import SupervisorJob

BASE = "/api/v1/experience/case-workflow"


def fixture(client, session, scenario="payment_sync", key="six-step-test-key"):
    h = {"X-Demo-Session": session["token"], "X-Idempotency-Key": key}
    response = client.post(BASE, headers=h, json={"scenario": scenario, "world_epoch": 1})
    assert response.status_code == 201, response.text
    return h, response.json()


@pytest.mark.parametrize(
    "scenario,expected",
    [
        ("payment_sync", "WAITING_APPROVAL"),
        ("already_correct", "NO_ACTION"),
        ("missing_payment", "WAITING_EVIDENCE"),
        ("duplicate_refund", "BLOCKED"),
        ("provider_timeout", "UNKNOWN"),
    ],
)
def test_five_outcomes_and_no_unapproved_write(client, active_session, scenario, expected):
    with get_sessionmaker()() as db:
        before = db.scalar(select(func.count(SimOrder.id)))
        refunds_before = db.scalar(select(func.count(SimRefund.id)))
    h, created = fixture(client, active_session, scenario)
    result = client.get(f"{BASE}/{created['case_id']}", headers=h)
    assert result.status_code == 200, result.text
    report = result.json()
    assert report["outcome"] == expected, report["summary_vi"]
    assert report["source_mode"] == "MOCK" and report["model_mode"] == "DEMO_RULES"
    assert report["metrics"]["provider_calls"] == 0
    assert report["scope"] == "WHOLE_CASE" and report["history_complete"] is True
    assert len(report["steps"]) == 6
    assert len({e["event_id"] for e in report["events"]}) == report["total_events"]
    assert [e["seq"] for e in report["events"]] == sorted(e["seq"] for e in report["events"])
    assert report["executions"] == []
    with get_sessionmaker()() as db:
        assert db.scalar(select(func.count(SimOrder.id))) == before + 1
        assert db.scalar(select(func.count(Case.id))) == 1
        assert db.scalar(select(func.count(SimRefund.id))) == refunds_before + (
            1 if scenario == "duplicate_refund" else 0
        )
    replay = client.post(BASE, headers=h, json={"scenario": scenario, "world_epoch": 1}).json()
    assert replay["case_id"] == created["case_id"] and replay["idempotent_replay"]
    assert (
        client.post(
            BASE,
            headers=h,
            json={
                "scenario": "missing_payment" if scenario != "missing_payment" else "payment_sync",
                "world_epoch": 1,
            },
        ).status_code
        == 409
    )


def test_approved_sync_case_trace_and_later_changes(client, active_session):
    h, created = fixture(client, active_session)
    url = f"{BASE}/{created['case_id']}"
    report = client.get(url, headers=h).json()
    pid = report["proposals"][0]["id"]
    approval = client.post(f"/api/v1/actions/{pid}/simulate-demo-approval", headers=h)
    assert approval.status_code == 200, approval.text
    eh = {**h, "X-Idempotency-Key": "workflow-exec-key"}
    execution = client.post(f"/api/v1/actions/{pid}/execute", headers=eh)
    assert execution.status_code == 200, execution.text
    report = client.get(url, headers=h).json()
    assert report["outcome"] == "VERIFIED", report
    assert report["case_state"] == "RESOLVED" and report["current"]["order_status"] == "PAID"
    assert report["verifications"][-1]["case_version"] + 1 == report["case_version"]
    assert len(report["executions"]) == 1
    assert client.post(f"/api/v1/actions/{pid}/execute", headers=eh).json()["idempotent_replay"]
    assert len(client.get(url, headers=h).json()["executions"]) == 1
    with get_sessionmaker()() as db:
        db.add(
            SupervisorJob(
                id="JOB-EXPLICIT",
                session_id=active_session["id"],
                world_epoch=1,
                job_type="EXECUTE_APPROVED_ACTION",
                dedupe_key="explicit-exec",
                target_case_id=created["case_id"],
                status="COMPLETED",
                payload_json={"proposal_id": pid},
                result_json={"run_id": "EXEC-TRACE"},
            )
        )
        db.commit()
    execution_run = client.get("/api/v1/agent-console/runs/EXEC-TRACE", headers=h).json()
    assert execution_run["summary"]["status"] == "VERIFIED"
    assert execution_run["summary"]["model_mode"] == "NOT_APPLICABLE"
    overview = client.get("/api/v1/agent-console/overview", headers=h).json()
    assert overview["verified_recoveries_count"] == 1
    assert active_session["token"] not in str(report)
    assert active_session["manager_token"] not in str(report)
    for e in report["events"]:
        for key, value in e["metadata"].items():
            if "digest" in key:
                assert value == "[REDACTED]"
    kinds = {e["kind"] for e in report["events"]}
    assert {"MOCK_FIXTURE_CREATED", "ACTION_EXECUTED", "VERIFICATION_PASSED"} <= kinds
    with get_sessionmaker()() as db:
        order = db.get(SimOrder, created["order_id"])
        order.version += 1
        order.status = "PENDING"
        db.commit()
    assert client.get(url, headers=h).json()["outcome"] == "UNKNOWN"
    assert (
        client.get(f"/api/v1/agent-console/runs/{created['run_id']}", headers=h).json()["summary"][
            "status"
        ]
        == "UNKNOWN"
    )
    with get_sessionmaker()() as db:
        db.get(Case, created["case_id"]).version += 1
        db.commit()
    assert (
        client.get(f"/api/v1/agent-console/runs/{created['run_id']}", headers=h).json()["summary"][
            "status"
        ]
        == "UNKNOWN"
    )


def test_cross_session_and_epoch_fail_closed(client, active_session):
    h, created = fixture(client, active_session)
    other = client.post("/api/v1/demo/sessions", json={"seed_fixtures": False}).json()
    assert (
        client.get(
            f"{BASE}/{created['case_id']}", headers={"X-Demo-Session": other["token"]}
        ).status_code
        == 404
    )
    assert client.get(f"{BASE}/{created['case_id']}").status_code == 401
    assert (
        client.post(
            BASE, headers=h, json={"scenario": "payment_sync", "world_epoch": 2}
        ).status_code
        == 409
    )


@pytest.mark.parametrize("new_state", ["UNKNOWN", "FAILED"])
@pytest.mark.parametrize("unbound", [False, True])
def test_completion_event_never_overrides_new_execution(client, active_session, new_state, unbound):
    h, created = fixture(client, active_session)
    url = f"{BASE}/{created['case_id']}"
    pid = client.get(url, headers=h).json()["proposals"][0]["id"]
    client.post(f"/api/v1/actions/{pid}/simulate-demo-approval", headers=h)
    client.post(
        f"/api/v1/actions/{pid}/execute", headers={**h, "X-Idempotency-Key": "first-effect"}
    )
    with get_sessionmaker()() as db:
        if unbound:
            db.add(
                ActionProposal(
                    id="PROP-UNBOUND",
                    session_id=active_session["id"],
                    case_id=created["case_id"],
                    action_type="ORDER_SYNC",
                    expected_version=6,
                    status="APPROVED",
                )
            )
            db.flush()
        db.add(
            ActionExecution(
                id="EX-NEW",
                proposal_id="PROP-UNBOUND" if unbound else pid,
                idempotency_key="newer-result",
                state=new_state,
                created_at=datetime.now(UTC) + timedelta(seconds=1),
            )
        )
        db.commit()
    assert client.get(url, headers=h).json()["outcome"] != "VERIFIED"
