"""Coverage-aware counts over the actual scoped monitor inventory."""

from datetime import UTC, datetime
from typing import Any

from app.models.monitoring import CommerceSourceBinding


def business_health(
    binding: CommerceSourceBinding,
    *,
    coverage: dict[str, Any],
    orders: list[dict[str, Any]],
    payments: list[dict[str, Any]],
    refunds: list[dict[str, Any]],
    observed_at: datetime,
    grace_seconds: int,
) -> dict[str, Any]:
    complete = all(
        coverage.get(key) is True
        for key in ("orders_complete", "payments_complete", "refunds_complete")
    )
    terminal = [
        row
        for row in payments
        if row.get("status")
        in {
            "SUCCEEDED",
            "FAILED",
            "REFUNDED",
            "PARTIALLY_REFUNDED",
        }
    ]
    failed = sum(row.get("status") == "FAILED" for row in terminal)
    paid = [row for row in terminal if row["status"] != "FAILED"]
    by_id = {row["id"]: row for row in orders if row.get("id")}
    aged = 0
    unknown_age = 0
    for row in paid:
        order = by_id.get(row.get("order_id"))
        if row.get("is_synced_to_order") is not False:
            continue
        if order is None:
            unknown_age += 1
            continue
        if order.get("status") != "PENDING_PAYMENT":
            continue
        try:
            confirmed = datetime.fromisoformat(row["confirmed_at"])
            if confirmed.utcoffset() is None:
                raise ValueError("PAYMENT_CONFIRMATION_TIMEZONE_UNKNOWN")
            at = confirmed.astimezone(UTC)
            aged += (observed_at - at).total_seconds() >= grace_seconds
        except (KeyError, TypeError, ValueError):
            unknown_age += 1
    refunded = {
        row.get("payment_id")
        for row in refunds
        if row.get("payment_id") and row.get("status") == "SUCCEEDED"
    }
    refund_sample = {row["payment_id"] for row in paid if row.get("payment_id")}
    low_volume = len(terminal) < 10
    status = (
        "UNKNOWN"
        if not complete or unknown_age
        else "MONITORING_LOW_VOLUME"
        if low_volume
        else "OBSERVED"
    )
    return {
        "status": status,
        "coverage": "COMPLETE" if complete else "INCOMPLETE",
        "scope": "CURRENT_COMMERCE_WORLD_CUMULATIVE",
        "observed_at": observed_at.isoformat(),
        "regime": (binding.last_scan_coverage_json or {}).get("open_world", {}).get("regime"),
        "payment_terminal_count": len(terminal),
        "payment_failure_count": failed,
        "payment_unresolved_count": len(payments) - len(terminal),
        "payment_failure_rate": failed / len(terminal) if complete and not low_volume else None,
        "refund_payment_count": len(refunded & refund_sample),
        "refund_payment_denominator": len(refund_sample),
        "refund_payment_rate": len(refunded & refund_sample) / len(refund_sample)
        if complete and len(refund_sample) >= 10
        else None,
        "aged_unsynced_orders_or_payments": aged if complete and not unknown_age else None,
    }


def classify_regime(sessions: object, start: datetime, end: datetime) -> str:
    """Use the source's activity state only for a wholly covered fixed window."""
    if not isinstance(sessions, list) or end <= start:
        return "UNKNOWN"
    live = False
    for row in sessions:
        if not isinstance(row, dict) or row.get("status") not in {"LIVE", "ENDED", "SCHEDULED"}:
            return "UNKNOWN"
        try:
            begins, ends = (
                datetime.fromisoformat(row["starts_at"]),
                datetime.fromisoformat(row["ends_at"]),
            )
            if begins.utcoffset() is None or ends.utcoffset() is None or ends <= begins:
                return "UNKNOWN"
        except (KeyError, TypeError, ValueError):
            return "UNKNOWN"
        if begins >= end or ends <= start:
            continue
        if row["status"] != "LIVE" or begins > start or ends < end:
            return "UNKNOWN"
        live = True
    return "LIVE" if live else "NORMAL"


def window_health(
    source: dict[str, Any], *, regime: str, observed_backlog: int | None
) -> dict[str, Any]:
    from app.ai_core.shared_reads import digest

    result: dict[str, Any] = {
        "source": "MINISTORE_TERMINAL_PAYMENT_EVENTS",
        "scope": "LOCAL_MOCK_TERMINAL_COHORT_SAME_WINDOW_REFUNDS",
        "coverage": "INCOMPLETE",
        "status": "UNKNOWN",
        "regime": regime,
        "payment_failure_rate": None,
        "refund_payment_rate": None,
    }
    keys = ("terminal", "failed", "paid", "refunded_in_paid_cohort", "refund_activity_payments")
    counts = [source.get(key) for key in keys]
    if source.get("complete") is not True or any(
        type(count) is not int or count < 0 for count in counts
    ):
        return result
    terminal, failed, paid, refunded, activity = [int(source[key]) for key in keys]
    if (
        terminal != failed + paid
        or refunded > min(paid, activity)
        or any(not isinstance(source.get(key), str) for key in ("start", "end", "revision"))
    ):
        return result
    rate = failed / terminal if terminal >= 10 else None
    status = (
        "UNKNOWN"
        if regime == "UNKNOWN" or observed_backlog is None
        else "MONITORING_LOW_VOLUME"
        if rate is None
        else "DEGRADED"
        if rate >= 0.2 and observed_backlog > 0
        else "OBSERVED"
    )
    return {
        **result,
        **dict(zip(keys, counts, strict=True)),
        "coverage": "COMPLETE",
        "status": status,
        "start": source["start"],
        "end": source["end"],
        "observed_aged_backlog": observed_backlog,
        "payment_failure_rate": rate,
        "refund_payment_rate": refunded / paid if paid >= 10 else None,
        "revision": digest((source["revision"], regime, observed_backlog)),
    }
