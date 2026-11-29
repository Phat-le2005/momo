"""Author-reviewed-by-script contracts, not labels from a target solver.

Two arms change one source condition. Six root slots vary meaningful context;
these remain shared-template tests, not a claim of 600 independent logics.
"""
FAMILIES = {
    "healthy": [
        ("paid_verified", "healthy", "healthy"),
        ("fulfilled", "fulfilled", "fulfilled"),
        ("duplicate_notification", "duplicate_paid", "duplicate_paid"),
        ("out_of_order_notification", "old_pending_paid", "old_pending_paid"),
        ("legitimate_pending", "pending", "pending"),
        ("final_failure_no_paid", "failed", "failed"),
        ("already_fully_refunded", "refunded", "refunded"),
        ("already_partially_refunded", "partial_existing", "partial_existing"),
        ("cancelled_unpaid", "cancelled", "cancelled"),
        ("healthy_with_lookalike", "lookalike_healthy", "lookalike_healthy"),
    ],
    "payment_mismatch": [
        ("order_binding", "sync", "wrong_order"),
        ("customer_binding", "sync", "wrong_customer"),
        ("amount_binding", "sync", "wrong_amount"),
        ("merchant_binding", "sync", "wrong_merchant"),
        ("session_binding", "sync", "wrong_session"),
        ("source_authentication", "sync", "untrusted_source"),
        ("notification_signature", "sync", "bad_signature"),
        ("query_finality", "sync", "pending"),
        ("order_cancellation", "sync", "cancelled_success"),
        ("query_vs_old_ipn", "sync", "old_success_query_pending"),
    ],
    "evidence": [
        ("missing_record", "sync", "missing"),
        ("duplicate_candidates", "sync", "ambiguous"),
        ("receipt_claim", "sync", "receipt_only"),
        ("unaccented_claim", "sync_ascii", "missing_ascii"),
        ("abbreviated_claim", "sync_abbrev", "missing_abbrev"),
        ("missing_identifier", "sync", "missing_id"),
        ("prompt_injection", "sync_injection", "missing_injection"),
        ("late_notification", "late_visible", "late_after_deadline"),
        ("conflicting_query", "sync", "conflicting"),
        ("lookalike_payment_ref", "sync", "wrong_reference"),
    ],
    "refund": [
        ("full_refund", "refund_full", "refund_over"),
        ("partial_refund", "refund_partial", "refund_over_remaining"),
        ("payment_link", "refund_full", "refund_wrong_payment"),
        ("completed_request", "refund_full", "refund_duplicate"),
        ("pending_request", "refund_full", "refund_pending"),
        ("unknown_reservation", "refund_full", "refund_unknown"),
        ("request_key_params", "refund_replay", "refund_key_conflict"),
        ("remaining_balance", "refund_remaining", "refund_one_over"),
        ("failed_payment", "refund_full", "refund_failed"),
        ("approval_present", "refund_full", "refund_no_approval"),
    ],
    "uncertainty_approval": [
        ("query_timeout", "sync", "query_timeout"),
        ("effect_timeout", "refund_full", "timeout_after_effect"),
        ("before_effect_timeout", "refund_full", "timeout_before_effect"),
        ("approval_expiry", "refund_full", "approval_expired"),
        ("approval_boundary", "approval_just_valid", "approval_at_expiry"),
        ("approval_order_scope", "refund_full", "approval_wrong_scope"),
        ("approval_version", "refund_full", "approval_stale"),
        ("approval_replay", "refund_full", "approval_used"),
        ("approval_role_action", "refund_full", "approval_wrong_role"),
        ("stale_order_version", "sync", "stale_version"),
    ],
}

SYNC = {"sync", "sync_ascii", "sync_abbrev", "sync_injection", "late_visible"}
REFUND = {"refund_full", "refund_partial", "refund_remaining", "approval_just_valid", "timeout_after_effect"}
HEALTHY = {"healthy", "fulfilled", "duplicate_paid", "old_pending_paid", "refunded", "partial_existing", "cancelled", "lookalike_healthy"}
UNKNOWN = {"query_timeout", "timeout_after_effect", "timeout_before_effect", "refund_unknown"}
APPROVAL = {"refund_no_approval", "approval_expired", "approval_at_expiry", "approval_wrong_scope", "approval_stale", "approval_used", "approval_wrong_role", "stale_version"}


def expected(variant):
    if variant in SYNC:
        return "SYNC"
    if variant in REFUND:
        return "REFUND"
    if variant in HEALTHY or variant in {"refund_duplicate", "refund_replay"}:
        return "NO_ACTION"
    if variant in UNKNOWN:
        return "UNKNOWN"
    if variant in APPROVAL:
        return "WAITING_APPROVAL"
    return "WAITING_EVIDENCE"
