"""Read-tool argument contracts shared by planner documentation, DAG validation, and dispatch.

These schemas describe lookup parameters, never grant identity or payment truth.
Source-specific contracts ensure every advertised parameter has exact authorized semantics for
both SIMULATOR and COMMERCE_HTTP backends (never silently ignoring unsupported filters).
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from pydantic import ValidationError

from app.knowledge.policy_lookup import PolicyLookupArgs


def _schema(
    strings: tuple[str, ...], identifiers: tuple[str, ...] = (), *, integers: tuple[str, ...] = ()
) -> dict[str, Any]:
    properties: dict[str, Any] = {
        key: {"type": "string", "minLength": 1, "maxLength": 128} for key in strings
    }
    properties.update(
        {
            key: {
                "type": "integer",
                "minimum": 1,
                "maximum": 100_000_000_000 if key == "amount" else 10000,
            }
            for key in integers
        }
    )
    result: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if identifiers:
        result["anyOf"] = [{"required": [key]} for key in identifiers]
    return result


READ_TOOL_INPUT_SCHEMAS: dict[str, dict[str, Any]] = {
    "get_order": _schema(
        ("order_id", "customer_phone"),
        ("order_id", "customer_phone", "amount"),
        integers=("amount",),
    ),
    "get_payment_record": _schema(("payment_id", "provider_ref"), ("payment_id", "provider_ref")),
    "find_payment_candidates": _schema(
        ("order_id", "provider_ref", "customer_phone"),
        ("order_id", "provider_ref", "amount", "customer_phone"),
        integers=("amount",),
    ),
    "get_refund_history": _schema(("order_id", "payment_id"), ("order_id", "payment_id")),
    "get_inventory": _schema(
        ("order_id", "product_id", "sku", "warehouse_id"),
        ("order_id", "product_id", "sku"),
    ),
    "get_policy": PolicyLookupArgs.model_json_schema(),
    "get_order_events": _schema(
        ("order_id", "customer_phone"),
        ("order_id", "customer_phone"),
        integers=("limit",),
    ),
    "get_operational_telemetry": _schema((), integers=("window_seconds",)),
    "get_incident_experience": _schema(("merchant_id", "query", "symptom"), integers=("limit",)),
}

# Compatibility alias for seeded demonstration references only; real sources use exact values.
for _tool in ("get_payment_record", "find_payment_candidates"):
    READ_TOOL_INPUT_SCHEMAS[_tool]["properties"]["provider_ref"]["description"] = (
        "Exact source provider_ref, or MOMO_TXN_NNN alias of an observed MOCK_MOMO "
        "MOMO_TXN_<12 uppercase hex>_NNN record; multiple matches remain ambiguous."
    )


COMMERCE_HTTP_READ_TOOL_INPUT_SCHEMAS: dict[str, dict[str, Any]] = {
    "get_order": _schema(
        ("order_id", "customer_phone"),
        ("order_id", "customer_phone", "amount"),
        integers=("amount",),
    ),
    "get_payment_record": _schema(("payment_id", "provider_ref"), ("payment_id", "provider_ref")),
    "find_payment_candidates": _schema(
        ("order_id", "provider_ref"),
        ("order_id", "provider_ref", "amount"),
        integers=("amount",),
    ),
    "get_refund_history": _schema(("order_id", "payment_id"), ("order_id", "payment_id")),
    "get_inventory": _schema(
        ("order_id", "variant_id", "sku"),
        ("order_id", "variant_id", "sku"),
    ),
    "get_policy": PolicyLookupArgs.model_json_schema(),
    "get_order_events": _schema(
        ("order_id",),
        ("order_id",),
        integers=("limit",),
    ),
    "get_operational_telemetry": _schema((), integers=("window_seconds",)),
    "get_incident_experience": _schema(("merchant_id", "query", "symptom"), integers=("limit",)),
}


def read_tool_input_schemas() -> dict[str, Any]:
    return deepcopy(READ_TOOL_INPUT_SCHEMAS)


def read_tool_contracts_for_source(
    source_system: str = "SIMULATOR", *, include_server_tools: bool = False
) -> dict[str, Any]:
    norm = (source_system or "SIMULATOR").strip().upper()
    if norm == "COMMERCE_HTTP":
        contracts = deepcopy(COMMERCE_HTTP_READ_TOOL_INPUT_SCHEMAS)
        if include_server_tools:
            contracts["get_delivery_batch_receipt"] = {
                **_schema(("batch_id", "revision")),
                "anyOf": [{"required": ["batch_id", "revision"]}],
            }
        return contracts
    return deepcopy(READ_TOOL_INPUT_SCHEMAS)


def argument_errors(
    tool_name: str,
    args: dict[str, Any],
    *,
    source_system: str = "SIMULATOR",
    include_server_tools: bool = False,
) -> list[str]:
    if tool_name == "get_policy":
        try:
            PolicyLookupArgs.model_validate(args)
        except ValidationError as exc:
            return [
                f"{'.'.join(map(str, issue['loc']))}: {issue['msg']}"
                for issue in exc.errors(include_input=False, include_url=False)
            ]
        return []
    contracts = read_tool_contracts_for_source(
        source_system, include_server_tools=include_server_tools
    )
    schema = contracts.get(tool_name)
    if schema is None:
        return [f"Unknown read tool: {tool_name}"]
    errors: list[str] = []
    supplied = {key: value for key, value in args.items() if value is not None}
    for key in args:
        if key not in schema["properties"] and args[key] is None:
            errors.append(f"Unsupported argument '{key}' even when null")
    for key, value in supplied.items():
        # Existing MOCK test hook stays accepted for SIMULATOR but is never advertised to models.
        if (
            key == "simulate_timeout"
            and isinstance(value, bool)
            and source_system.strip().upper() == "SIMULATOR"
        ):
            continue
        prop = schema["properties"].get(key)
        if prop is None:
            errors.append(
                f"Unsupported or unexpected argument '{key}' for tool '{tool_name}' "
                f"on source '{(source_system or 'SIMULATOR').strip().upper()}'"
            )
        elif prop["type"] == "string" and (
            not isinstance(value, str) or not value.strip() or len(value) > prop["maxLength"]
        ):
            errors.append(f"{key} must be a nonempty string <= {prop['maxLength']} chars")
        elif prop["type"] == "integer" and (
            type(value) is not int or not prop["minimum"] <= value <= prop["maximum"]
        ):
            errors.append(f"{key} must be a strict integer in the documented range")
    alternatives = schema.get("anyOf", [])
    if alternatives and not any(
        all(supplied.get(k) not in (None, "") for k in option["required"])
        for option in alternatives
    ):
        names = ", ".join(option["required"][0] for option in alternatives)
        errors.append(f"Supply at least one lookup identifier: {names}")
    return errors
