"""Service-owned workspace boundaries on the existing PostgreSQL fixture."""

import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import (
    AnomalyObservation,
    CaseEvent,
    CommerceSourceBinding,
    DemoSession,
    MerchantWorkspace,
    MerchantWorkspaceAudit,
    SupervisorJob,
    SupervisorState,
)
from app.monitoring.detectors import DetectedAnomaly
from app.monitoring.service import (
    StaleLeaseError,
    _assert_binding_lease_in_txn,
    _create_commerce_case_and_job,
)
from app.monitoring.worker import run_monitor_tick
from app.product_operations.wire import Delegation, sign
from app.product_operations.workspace import provision, update_lifecycle
from app.supervisor.service import process_next_supervisor_job


def _configured(monkeypatch):
    secret = secrets.token_hex(32)
    for name, value in {
        "MERCHANT_OPERATIONS_ENABLED": "true",
        "MERCHANT_DELEGATION_SECRET": secret,
        "AUTONOMOUS_RECOVERY_ENABLED": "false",
        "COMMERCE_WRITE_KEY": "",
        "COMMERCE_SERVICE_BASE_URL": "http://commerce-api:8100",
    }.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    return secret


def _provision():
    with get_sessionmaker()() as db:
        workspace = provision(db, "merchant-a", "scope-a", 3, 5, 4)
        db.commit()
        return workspace.id, workspace.binding_id


def _delegation(**changes):
    now = int(time.time())
    return Delegation.model_validate(
        {
            "audience": "finresolve-merchant-operations/v1",
            "operation": "connection",
            "merchant": "merchant-a",
            "commerce_session": "scope-a",
            "commerce_epoch": 3,
            "account": "account-a",
            "actor_session": "session-a",
            "operator": "operator-a",
            "role": "MERCHANT_OWNER",
            "issued": now,
            "expires": now + 12,
        }
        | changes
    )


def _post(client, claim, signature):
    return client.post(
        "/api/v1/internal/merchant-operations",
        json=claim.model_dump(),
        headers={"X-UOI-Signature": signature},
    )


def test_workspace_provisioning_serializes_and_has_finite_quota(monkeypatch):
    _configured(monkeypatch)
    with ThreadPoolExecutor(max_workers=2) as threads:
        results = list(threads.map(lambda _: _provision(), range(2)))
    assert results[0] == results[1]
    with get_sessionmaker()() as db:
        assert db.scalar(select(func.count()).select_from(MerchantWorkspace)) == 1
        binding = db.get(CommerceSourceBinding, results[0][1])
        partition = db.get(DemoSession, binding.session_id)
        assert partition.managed_workspace and partition.max_cases == 4
        assert datetime.now(UTC) < partition.expires_at < datetime.now(UTC) + timedelta(days=6)
        assert (binding.world_epoch, binding.commerce_world_epoch) == (1, 3)


def test_workspace_provisioning_rolls_back_binding_and_partition(monkeypatch):
    _configured(monkeypatch)
    with get_sessionmaker()() as db:
        workspace = provision(db, "merchant-a", "scope-a", 3, 5, 4)
        workspace_id = workspace.id
        binding_id = workspace.binding_id
        session_id = db.get(CommerceSourceBinding, binding_id).session_id
        db.rollback()
    with get_sessionmaker()() as db:
        assert db.get(MerchantWorkspace, workspace_id) is None
        assert db.get(CommerceSourceBinding, binding_id) is None
        assert db.get(DemoSession, session_id) is None


def test_workspace_delegation_and_legacy_session_separation(client, monkeypatch):
    secret = _configured(monkeypatch)
    workspace_id, binding_id = _provision()
    with get_sessionmaker()() as db:
        partition = db.get(DemoSession, db.get(CommerceSourceBinding, binding_id).session_id)
        public_header = {"X-Demo-Session": partition.token}
        partition_id = partition.id
    claims = _delegation()
    response = _post(client, claims, sign(secret, claims))
    assert response.status_code == 200
    assert response.json()["workspace"] == workspace_id
    assert client.get("/api/v1/cases", headers=public_header).status_code == 401
    restored = client.post("/api/v1/experience/bootstrap", headers=public_header, json={})
    assert restored.status_code == 200 and restored.json()["session"]["session_id"] != partition_id
    assert _post(client, claims, "0" * 64).status_code == 401
    expired = _delegation(issued=1, expires=10)
    assert _post(client, expired, sign(secret, expired)).status_code == 401
    other = _delegation(merchant="merchant-b")
    assert _post(client, other, sign(secret, other)).status_code == 404
    stale = _delegation(commerce_epoch=2)
    assert _post(client, stale, sign(secret, stale)).status_code == 409


def test_revocation_fences_partition_and_pending_scan(client, monkeypatch):
    secret = _configured(monkeypatch)
    workspace_id, binding_id = _provision()
    with get_sessionmaker()() as db:
        binding = db.get(CommerceSourceBinding, binding_id)
        session_id = binding.session_id
        binding.lease_token = secrets.token_hex(16)
        db.commit()
        update_lifecycle(db, workspace_id, 1, renew_days=None)
        db.commit()
        assert db.get(CommerceSourceBinding, binding_id).lease_token is None
        assert not db.get(DemoSession, session_id).is_active
        assert run_monitor_tick(db, session_id=session_id) == []
        assert db.scalar(select(func.count()).select_from(MerchantWorkspaceAudit)) == 2
    claims = _delegation()
    assert _post(client, claims, sign(secret, claims)).status_code == 404


def test_partition_expiry_fences_a_claimed_scan(monkeypatch):
    _configured(monkeypatch)
    _, binding_id = _provision()
    with get_sessionmaker()() as db:
        binding = db.get(CommerceSourceBinding, binding_id)
        partition = db.get(DemoSession, binding.session_id)
        binding.lease_token = secrets.token_hex(16)
        binding.locked_until = datetime.now(UTC) + timedelta(seconds=30)
        partition.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
        with pytest.raises(StaleLeaseError, match="Managed workspace is no longer active"):
            _assert_binding_lease_in_txn(
                db, binding_id=binding_id, lease_token=binding.lease_token, expected_world_epoch=1
            )


@pytest.mark.parametrize("unsafe_profile", ["disabled", "recovery_enabled", "write_key_present"])
def test_managed_workspace_is_not_processed_by_a_write_capable_profile(monkeypatch, unsafe_profile):
    _configured(monkeypatch)
    _, binding_id = _provision()
    with get_sessionmaker().begin() as db:
        binding = db.get(CommerceSourceBinding, binding_id)
        sid = binding.session_id
        db.add(
            SupervisorJob(
                id="job-managed-workspace",
                session_id=sid,
                world_epoch=1,
                job_type="INVESTIGATE_CASE",
                dedupe_key="workspace-profile-switch",
            )
        )
    settings = get_settings()
    if unsafe_profile == "disabled":
        monkeypatch.setattr(settings, "merchant_operations_enabled", False)
    elif unsafe_profile == "recovery_enabled":
        monkeypatch.setattr(settings, "autonomous_recovery_enabled", True)
    else:
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "commerce_write_key", SecretStr(secrets.token_hex(32)))
    with get_sessionmaker()() as db:
        assert run_monitor_tick(db, session_id=sid) == []
        assert process_next_supervisor_job(session_id=sid) is None
        row = db.get(SupervisorJob, "job-managed-workspace")
        assert row.status == "QUEUED" and row.claim_token is None and row.attempt_count == 0


def test_renewal_updates_revision_and_checks_both_worlds_and_expiry(client, monkeypatch):
    secret = _configured(monkeypatch)
    workspace_id, binding_id = _provision()
    with get_sessionmaker().begin() as db:
        session_id = db.get(CommerceSourceBinding, binding_id).session_id
        earlier = db.get(DemoSession, session_id).expires_at
        renewed = update_lifecycle(db, workspace_id, 1, renew_days=10)
        assert renewed.revision == 2
        assert db.get(DemoSession, session_id).expires_at > earlier

    def connection(**overrides):
        claims = _delegation(**overrides)
        return _post(client, claims, sign(secret, claims))

    assert connection(revision=1).status_code == 409
    assert connection(revision=2, commerce_epoch=2).status_code == 409
    assert connection(revision=2).status_code == 200
    with get_sessionmaker().begin() as db:
        db.get(SupervisorState, session_id).world_epoch = 2
    assert connection(revision=2).status_code == 409
    with get_sessionmaker().begin() as db:
        with pytest.raises(ValueError, match="stale or disabled"):
            update_lifecycle(db, workspace_id, 2, renew_days=10)
        db.get(SupervisorState, session_id).world_epoch = 1
        db.get(DemoSession, session_id).expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert connection(revision=2).status_code == 409
    with get_sessionmaker().begin() as db:
        with pytest.raises(ValueError, match="expired partitions"):
            update_lifecycle(db, workspace_id, 2, renew_days=10)
        ws = update_lifecycle(db, workspace_id, 2, renew_days=None)
        assert ws.revision == 3
    assert connection().status_code == 404


def test_merchant_quota_and_dossier_scope_on_source_loss(client, monkeypatch):
    secret = _configured(monkeypatch)
    with get_sessionmaker().begin() as db:
        a = provision(db, "merchant-a", "scope-a", 3, 5, 1)
        b = provision(db, "merchant-b", "scope-b", 3, 5, 1)
        refs = {}
        for merchant, workspace in [("a", a), ("b", b)]:
            binding = db.get(CommerceSourceBinding, workspace.binding_id)
            observation = AnomalyObservation(
                id=f"obs-{merchant}",
                source_binding_id=binding.id,
                session_id=binding.session_id,
                world_epoch=binding.world_epoch,
                merchant_id=binding.merchant_id,
                detector_code="D01",
                anomaly_type="PAYMENT_SUCCESS_ORDER_UNSYNCED",
                fingerprint=f"closure-{merchant}",
                severity="HIGH",
                lifecycle_state="OBSERVED",
                rationale="Synthetic fixture",
                affected_order_id=f"order-{merchant}",
            )
            db.add(observation)
            db.flush()
            candidate = DetectedAnomaly(
                detector_code="D01",
                anomaly_type=observation.anomaly_type,
                fingerprint=observation.fingerprint,
                severity="HIGH",
                affected_order_id=observation.affected_order_id,
                affected_payment_id=None,
                affected_entities={},
                evidence_refs=[],
                rationale="Synthetic fixture",
                case_type="PAYMENT_DISPUTE",
                recommended_action_hint="REVIEW",
            )
            case_id, _ = _create_commerce_case_and_job(
                db, binding=binding, obs=observation, candidate=candidate
            )
            assert case_id
            assert _create_commerce_case_and_job(
                db, binding=binding, obs=observation, candidate=candidate
            ) == (None, None)
            observation.linked_case_id = case_id
            binding.connectivity_status = "CONNECTED"
            binding.last_successful_scan_at = datetime.now(UTC)
            observation.verification_verdict = "VERIFIED_RECOVERY"
            db.add(
                CaseEvent(
                    id=f"step-{merchant}",
                    case_id=case_id,
                    session_id=binding.session_id,
                    type="TOOL_READ_COMPLETED",
                    payload_json={"private": "synthetic-sensitive-fixture"},
                )
            )
            refs[merchant] = case_id

    def read_scope(merchant, **fields):
        claim = _delegation(
            merchant=f"merchant-{merchant}", commerce_session=f"scope-{merchant}", **fields
        )
        return _post(client, claim, sign(secret, claim))

    assert read_scope("a").json()["data"]["case_count"] == 1
    assert read_scope("b").json()["data"]["case_count"] == 1
    result = read_scope("a", operation="incident", target="obs-a")
    assert result.status_code == 200
    assert result.json()["data"]["case"]["id"] == refs["a"]
    assert result.json()["data"]["investigation_steps"][0]["kind"] == "TOOL_READ_COMPLETED"
    assert result.json()["data"]["verification"] == "VERIFIED_RECOVERY"
    assert "synthetic-sensitive-fixture" not in result.text and refs["b"] not in result.text
    assert read_scope("b", operation="incident", target="obs-a").status_code == 404

    with get_sessionmaker().begin() as db:
        binding = db.scalar(
            select(CommerceSourceBinding).where(CommerceSourceBinding.merchant_id == "merchant-a")
        )
        binding.connectivity_status = "DISCONNECTED"
    stale = read_scope("a", operation="incident", target="obs-a").json()
    assert stale["source_status"] == "UNAVAILABLE"
    assert stale["data"]["verification"] is None
    assert stale["data"]["last_verification"] == "VERIFIED_RECOVERY"
    assert (
        read_scope("b", operation="incident", target="obs-b").json()["data"]["verification"]
        == "VERIFIED_RECOVERY"
    )
