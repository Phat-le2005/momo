"""Reconcile declared VND batches without mutating Commerce or bank records."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.connectors.commerce import CommerceConnectorError, CommerceReadConnector

Ref = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")]
Kind = Literal[
    "MERCHANT_IMPORTED_PROVIDER_REPORT", "MERCHANT_IMPORTED_BANK_STATEMENT", "SYNTHETIC_FIXTURE"
]
COLUMNS = ["line_id", "kind", "reference", "amount_minor", "currency", "occurred_at"]


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statement_ref: Ref
    batch_ref: Ref
    source_kind: Kind
    period_start: datetime
    period_end: datetime
    declared_complete: bool
    csv_text: str = Field(min_length=1, max_length=65536)
    replaces: Ref | None = None

    @model_validator(mode="after")
    def period(self) -> Self:
        if self.period_start.utcoffset() is None or self.period_end.utcoffset() is None:
            raise ValueError("PERIOD_OFFSET_REQUIRED")
        if self.period_start >= self.period_end:
            raise ValueError("INVALID_PERIOD")
        return self


class Movement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line_id: Ref
    kind: Literal["PAYMENT", "REFUND", "FEE", "ADJUSTMENT", "PAYOUT", "BANK_CREDIT"]
    reference: Ref
    amount_minor: int = Field(ge=-(10**14), le=10**14)
    currency: Literal["VND"]
    occurred_at: datetime


def parse_import(request: ImportRequest) -> tuple[list[Movement], str]:
    encoded = request.csv_text.encode("utf-8")
    if len(encoded) > 65536:
        raise ValueError("FILE_TOO_LARGE")
    reader = csv.reader(io.StringIO(request.csv_text, newline=""), strict=True)
    if next(reader, None) != COLUMNS:
        raise ValueError("INVALID_CSV_HEADER")
    rows: dict[str, Movement] = {}
    for number, fields in enumerate(reader, 1):
        if number > 40 or len(fields) != len(COLUMNS):
            raise ValueError("INVALID_ROW_COUNT_OR_SHAPE")
        if not re.fullmatch(r"-?(?:0|[1-9][0-9]{0,14})", fields[3]):
            raise ValueError("INVALID_MINOR_AMOUNT")
        row = Movement.model_validate(dict(zip(COLUMNS, fields, strict=True)))
        if row.occurred_at.utcoffset() is None or not (
            request.period_start <= row.occurred_at < request.period_end
        ):
            raise ValueError("ROW_OUTSIDE_DECLARED_PERIOD")
        if row.kind in {"PAYMENT", "PAYOUT", "BANK_CREDIT"} and row.amount_minor <= 0:
            raise ValueError("POSITIVE_CREDIT_REQUIRED")
        if row.kind in {"FEE", "REFUND"} and row.amount_minor >= 0:
            raise ValueError("NEGATIVE_DEBIT_REQUIRED")
        if row.line_id in rows and rows[row.line_id] != row:
            raise ValueError("CONFLICTING_LINE_ID")
        rows[row.line_id] = row
    results = list(rows.values())
    credit_count = sum(row.kind == "BANK_CREDIT" for row in results)
    payout_count = sum(row.kind == "PAYOUT" for row in results)
    bank = request.source_kind == "MERCHANT_IMPORTED_BANK_STATEMENT"
    if not results or (bank and (credit_count != 1 or len(results) != 1)):
        raise ValueError("EXPECTED_EXACTLY_ONE_BANK_CREDIT")
    if not bank and (payout_count != 1 or credit_count):
        raise ValueError("EXPECTED_EXACTLY_ONE_PROVIDER_PAYOUT")
    keys = [(row.kind, row.reference) for row in results if row.kind in {"PAYMENT", "REFUND"}]
    if len(keys) != len(set(keys)):
        raise ValueError("DUPLICATE_SOURCE_MOVEMENT")
    digest_input = request.model_dump_json(exclude={"csv_text"}).encode() + b"\x00" + encoded
    return results, hashlib.sha256(digest_input).hexdigest()


def compare_batch(
    report: list[Movement],
    credit: Movement | None,
    *,
    declared_complete: bool,
    reader: CommerceReadConnector,
) -> dict[str, Any]:
    payout = next(row for row in report if row.kind == "PAYOUT")
    expected = sum(row.amount_minor for row in report if row.kind != "PAYOUT")
    comparisons = []
    payments = {row.reference: row for row in report if row.kind == "PAYMENT"}
    matched_refunds: set[str] = set()
    coverage = bool(payments) and reader.has_service_credential and declared_complete
    for payment_id, row in payments.items():
        try:
            observation = reader.get_investigation_snapshot(payment_id)
            snapshot = observation["data"]
            identity_matches = (
                snapshot["merchant_id"],
                snapshot["commerce_session_id"],
                snapshot["world_epoch"],
            ) == (reader.merchant_id, reader.commerce_session_id, reader.world_epoch)
            source_pay = snapshot["payment"]
            exposure = snapshot["refunds"]
            matched = (
                identity_matches
                and source_pay["payment_id"] == payment_id
                and source_pay["provider"] == source_pay["provider_environment"] == "LOCAL_MOCK"
                and source_pay["status"] in {"SUCCEEDED", "PARTIALLY_REFUNDED", "REFUNDED"}
                and source_pay["confirmed_at"] is not None
                and source_pay["amount_vnd"] == row.amount_minor
                and not exposure["pending_minor"]
                and not exposure["unknown_minor"]
            )
            if matched and exposure["completed_minor"]:
                refunds = reader.get_payment_refunds(payment_id)["data"]
                linked = {
                    entry["refund_id"]: entry["amount_vnd"]
                    for entry in refunds
                    if entry.get("payment_id") == payment_id and entry["status"] == "SUCCEEDED"
                }
                imported_for_payment = {
                    line.reference: -line.amount_minor
                    for line in report
                    if line.kind == "REFUND" and line.reference in linked
                }
                matched &= (
                    linked == imported_for_payment
                    and sum(linked.values()) == exposure["completed_minor"]
                )
                if matched:
                    matched_refunds.update(imported_for_payment)
            coverage &= matched
            comparisons.append(
                {
                    "line_id": row.line_id,
                    "status": "EXACT_MATCH" if matched else "UNVERIFIED",
                    "observed_at": observation["observed_at"],
                    "revision": snapshot["revision"],
                }
            )
        except (CommerceConnectorError, KeyError, TypeError):
            coverage = False
            comparisons.append({"line_id": row.line_id, "status": "SOURCE_UNAVAILABLE"})
    coverage &= matched_refunds == {row.reference for row in report if row.kind == "REFUND"}
    matched_credit = (
        credit.amount_minor if credit and credit.reference == payout.reference else None
    )
    provider_delta = payout.amount_minor - expected
    bank_delta = matched_credit - payout.amount_minor if matched_credit is not None else None
    if not coverage or bank_delta is None:
        status = "UNKNOWN"
    else:
        status = "DISCREPANCY" if provider_delta or bank_delta else "MATCHED_WITHIN_IMPORTED_SCOPE"
    return {
        "status": status,
        "expected_net_minor": expected,
        "reported_payout_minor": payout.amount_minor,
        "imported_credit_minor": matched_credit,
        "provider_delta_minor": provider_delta,
        "bank_delta_minor": bank_delta,
        "coverage": "IMPORTED_SCOPE_ONLY" if coverage else "INCOMPLETE",
        "comparisons": comparisons,
    }
