"""Offline reference comparison on the supplied development fixtures."""

import json
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any

from app.knowledge.policy_lookup import (
    PolicyContext,
    PolicyLookupArgs,
    _words,
    lexical_score,
    lookup_policy,
)
from app.knowledge.policy_rag import retrieve_applicable_policies
from app.knowledge.policy_registry import get_registry


def compare() -> dict[str, Any]:
    fixtures = (
        Path(__file__).resolve().parents[1] / "tests/fixtures/policy_intelligence_cases.jsonl"
    )
    cases = [json.loads(line) for line in fixtures.read_text(encoding="utf-8").splitlines()]
    registry = get_registry()
    results: dict[str, Any] = {}
    for variant in ("B0_LEGACY_IDS", "B1_LEXICAL", "B2_SCOPED"):
        timings = []
        matched = expected_count = violations = 0
        misses = []
        for case in cases:
            trusted = case["trusted_context"]
            if trusted.get("requested_merchant_id", trusted.get("merchant_id")) != trusted.get(
                "merchant_id"
            ):
                continue  # This fixture belongs at the authorization boundary.
            query = case["query_vi"]
            start = perf_counter()
            if variant == "B0_LEGACY_IDS":
                ids = {
                    result["policy_id"] for result in retrieve_applicable_policies(query, top_k=5)
                }
                presented = ids
            elif variant == "B1_LEXICAL":
                terms = _words(query)
                ranked = sorted(
                    (
                        (lexical_score(row, terms), row.policy_id, row.version)
                        for row in registry.records
                    ),
                    key=lambda item: (-item[0], item[1], item[2]),
                )
                ids = {policy_id for score, policy_id, _ in ranked[:5] if score > 0}
                presented = ids
            else:
                context = PolicyContext(
                    **{k: v for k, v in trusted.items() if k in PolicyContext.__dataclass_fields__},
                    facts=trusted,
                )
                result = lookup_policy(context, PolicyLookupArgs(query=query))
                ids = {hit.policy_id for hit in result.hits}
                presented = {hit.policy_id for hit in result.hits if hit.lane == "APPLICABLE"}
            timings.append(1000 * (perf_counter() - start))
            expected = case["expected"]
            required = set(expected["required_reference_ids"])
            wrong = set(expected["forbidden_reference_ids"]) & presented
            expected_count += len(required)
            matched += len(required & ids)
            violations += bool(wrong)
            if required - ids:
                misses.append({"case": case["case_id"], "refs": sorted(required - ids)})
        results[variant] = {
            "cases": len(timings),
            "references_found": matched,
            "references_expected": expected_count,
            "cases_with_forbidden_presentations": violations,
            "p50_ms": round(median(timings), 3),
            "p95_ms": round(sorted(timings)[(len(timings) * 95 + 99) // 100 - 1], 3),
            "reference_misses": misses,
        }
    return {
        "corpus_revision": registry.revision,
        "scope": "offline reference evaluation on supplied development fixtures",
        "variants": results,
    }


if __name__ == "__main__":
    print(json.dumps(compare(), indent=2))
