"""Real Draft 2020-12 JSON Schema Validator backed by `jsonschema.Draft202012Validator` (Section 30)."""

from __future__ import annotations

from typing import Any

from jsonschema import Draft202012Validator


def validate_against_schema(instance: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Validate `instance` against a Draft 2020-12 JSON Schema using `jsonschema`."""
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    errors: list[str] = []
    for err in sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path)):
        loc = path + "".join(
            f"[{p}]" if isinstance(p, int) else f".{p}" for p in err.absolute_path
        )
        errors.append(f"{loc}: {err.message}")
    return errors
