"""Zero-dependency strict JSON Schema validator enforcing schemas/*.schema.json."""

from __future__ import annotations

from typing import Any


def _type_matches(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def validate_against_schema(
    instance: Any, schema: dict[str, Any], *, path: str = "$"
) -> list[str]:
    """Validate `instance` against a Draft 2020-12 JSON Schema object; returns error list."""
    errors: list[str] = []

    expected_type = schema.get("type")
    if isinstance(expected_type, str):
        if not _type_matches(instance, expected_type):
            return [f"{path}: expected type '{expected_type}', got {type(instance).__name__}"]
    elif isinstance(expected_type, list) and not any(_type_matches(instance, t) for t in expected_type):
        return [f"{path}: expected one of {expected_type}, got {type(instance).__name__}"]

    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: value {instance!r} not in enum {schema['enum']}")

    if isinstance(instance, str):
        min_len = schema.get("minLength")
        if isinstance(min_len, int) and len(instance) < min_len:
            errors.append(f"{path}: string length {len(instance)} < minLength {min_len}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        minimum = schema.get("minimum")
        if minimum is not None and instance < minimum:
            errors.append(f"{path}: value {instance} < minimum {minimum}")

    if isinstance(instance, list):
        min_items = schema.get("minItems")
        if isinstance(min_items, int) and len(instance) < min_items:
            errors.append(f"{path}: array length {len(instance)} < minItems {min_items}")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(instance):
                errors.extend(validate_against_schema(item, item_schema, path=f"{path}[{idx}]"))

    if isinstance(instance, dict):
        required = schema.get("required") or []
        for req_key in required:
            if req_key not in instance:
                errors.append(f"{path}: missing required key '{req_key}'")
        props = schema.get("properties") or {}
        if schema.get("additionalProperties") is False:
            for k in instance:
                if k not in props:
                    errors.append(f"{path}: unexpected additional property '{k}'")
        for k, sub_schema in props.items():
            if k in instance and isinstance(sub_schema, dict):
                errors.extend(validate_against_schema(instance[k], sub_schema, path=f"{path}.{k}"))

    return errors
