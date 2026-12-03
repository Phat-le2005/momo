"""Provision and revoke a finite-lived workspace without issuing a browser token."""

from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    CommerceSourceBinding,
    DemoSession,
    MerchantWorkspace,
    MerchantWorkspaceAudit,
    SupervisorState,
)
from app.monitoring.service import ensure_commerce_binding


def lock_scope(db: Session, merchant: str, commerce_session: str, epoch: int) -> None:
    # The canonical workspace spans epochs. Also coordinate with legacy source ownership.
    lock = text("SELECT pg_advisory_xact_lock(hashtext(:key))")
    db.execute(lock, {"key": f"merchant_workspace:{merchant}:{commerce_session}"})
    db.execute(lock, {"key": f"sandbox_owner:{merchant}:{commerce_session}:{epoch}"})


def record_lifecycle(
    db: Session, workspace: MerchantWorkspace, operation: str, previous: int
) -> None:
    db.add(
        MerchantWorkspaceAudit(
            id=uuid4().hex,
            workspace_id=workspace.id,
            operation=operation,
            actor_account="LOCAL_OPERATOR",
            actor_session="LOCAL_TOOL",
            actor_operator="LOCAL_OPERATOR",
            target=workspace.id,
            scope_revision=workspace.revision,
            previous_version=previous,
            new_version=workspace.revision,
        )
    )


def provision(
    db: Session, merchant: str, commerce_session: str, epoch: int, days: int, max_cases: int
) -> MerchantWorkspace:
    settings = get_settings()
    if not settings.merchant_operations_read_only or not settings.commerce_service_base_url.strip():
        raise ValueError("Enable the read-only product profile before provisioning")
    if not 1 <= days <= 90 or not 1 <= max_cases <= 1000 or epoch < 1:
        raise ValueError("Invalid finite lease or case quota")
    lock_scope(db, merchant, commerce_session, epoch)
    current = db.scalar(
        select(MerchantWorkspace).where(
            MerchantWorkspace.merchant_id == merchant,
            MerchantWorkspace.commerce_session_id == commerce_session,
        )
    )
    if current:
        binding = db.get(CommerceSourceBinding, current.binding_id)
        if binding is None or binding.commerce_world_epoch != epoch or current.status != "ACTIVE":
            raise ValueError("Existing workspace requires operator reconciliation")
        return current
    occupied = db.scalar(
        select(CommerceSourceBinding.id)
        .join(DemoSession)
        .where(
            CommerceSourceBinding.merchant_id == merchant,
            CommerceSourceBinding.commerce_session_id == commerce_session,
            CommerceSourceBinding.commerce_world_epoch == epoch,
            CommerceSourceBinding.is_enabled.is_(True),
            DemoSession.status == "ACTIVE",
            DemoSession.expires_at > datetime.now(UTC),
        )
        .limit(1)
    )
    if occupied:
        raise ValueError("An active binding already holds this commerce scope")
    partition = DemoSession(
        id=f"uoi-{uuid4().hex}",
        token=token_urlsafe(48),
        managed_workspace=True,
        expires_at=datetime.now(UTC) + timedelta(days=days),
        max_cases=max_cases,
    )
    db.add(partition)
    db.flush()
    binding = ensure_commerce_binding(
        db,
        session_id=partition.id,
        merchant_id=merchant,
        commerce_session_id=commerce_session,
        commerce_world_epoch=epoch,
        commit=False,
    )
    workspace = MerchantWorkspace(
        id=f"ws-{uuid4().hex}",
        merchant_id=merchant,
        commerce_session_id=commerce_session,
        binding_id=binding.id,
        revision=1,
        status="ACTIVE",
    )
    db.add(workspace)
    db.flush()
    record_lifecycle(db, workspace, "PROVISION", 0)
    return workspace


def update_lifecycle(
    db: Session, workspace_id: str, revision: int, *, renew_days: int | None
) -> MerchantWorkspace:
    workspace = db.get(MerchantWorkspace, workspace_id, with_for_update=True)
    if workspace is None or workspace.status != "ACTIVE" or workspace.revision != revision:
        raise ValueError("Workspace revision is no longer current")
    binding = db.get(CommerceSourceBinding, workspace.binding_id, with_for_update=True)
    if binding is None:
        raise ValueError("Workspace binding is missing")
    partition = db.get(DemoSession, binding.session_id, with_for_update=True)
    if partition is None or not partition.managed_workspace:
        raise ValueError("Managed workspace partition is missing")
    if renew_days is not None:
        state = db.get(SupervisorState, partition.id)
        if (
            not get_settings().merchant_operations_read_only
            or not 1 <= renew_days <= 90
            or not binding.is_enabled
            or binding.world_reset_required
            or state is None
            or state.world_epoch != binding.world_epoch
        ):
            raise ValueError("Cannot renew a stale or disabled binding")
        if not partition.is_active:
            raise ValueError("Renew while active; expired partitions require scope reconciliation")
        partition.expires_at = datetime.now(UTC) + timedelta(days=renew_days)
        operation = "RENEW"
    else:
        workspace.status = "REVOKED"
        binding.is_enabled = False
        binding.lease_token = None
        binding.locked_until = None
        partition.status = "REVOKED"
        operation = "REVOKE"
    workspace.revision += 1
    record_lifecycle(db, workspace, operation, revision)
    return workspace
