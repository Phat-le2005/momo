"""AC-01 & EGCR Reasoning, Knowledge Reuse, and Independent Transport Reconciliation Metrics (V3.5.0).

Computes strictly measured metrics from real PostgreSQL AC-01 / EGCR execution evidence:
- Canonical knowledge reuse & shared read consumer ratios
- Hypothesis resolution & discrimination rate
- Active diagnosis rate & selective critic activation rate
- Valid reasoning delta rate & forged-reference rejection rate
- Wire privacy compliance rate & max payload bytes
- Tokens per verified finding & marginal tokens per additional verified finding (EGCR vs AC-01)
- True independent transport receipt reconciliation (comparing `gemini_attempts` against
  `independent_transport_receipts` observed at the `httpx.MockTransport` boundary).
"""

from __future__ import annotations

from collections import Counter
from typing import Any

# Shadow reference pricing ONLY for clearly labeled live-equivalent estimates (never accounted cost!)
_SHADOW_ESTIMATE_INPUT_PER_1M_USD = 0.30
_SHADOW_ESTIMATE_OUTPUT_PER_1M_USD = 2.50


def reconcile_independent_transport_receipts(
    physical_attempts: list[dict[str, Any]],
    independent_receipts: list[dict[str, Any]],
) -> dict[str, Any]:
    """Reconcile PostgreSQL `gemini_attempts` against independent transport dispatch receipts.

    Hard Invariant (Prompt 18.3 Section 13):
    `independent_receipts` MUST originate from the transport/gateway dispatch boundary
    (`receipt_source == "INDEPENDENT_HTTPX_MOCK_TRANSPORT"`), NEVER constructed from
    `physical_attempts` itself.
    """
    invalid_sources = [
        r.get("receipt_source")
        for r in independent_receipts
        if r.get("receipt_source") != "INDEPENDENT_HTTPX_MOCK_TRANSPORT"
    ]
    discrepancies: list[str] = []
    if invalid_sources:
        discrepancies.append(f"NON_INDEPENDENT_RECEIPT_SOURCE:{set(invalid_sources)}")

    # Compare counts by (scenario_id, architecture_id, endpoint/kind)
    def _norm_kind(val: str | None) -> str:
        s = str(val or "").upper()
        if "COUNT" in s:
            return "COUNT_TOKENS"
        if "GEN" in s:
            return "GENERATE"
        return s

    db_keys = Counter(
        (a.get("scenario_id"), a.get("architecture_id"), _norm_kind(a.get("kind")))
        for a in physical_attempts
    )
    tr_keys = Counter(
        (r.get("scenario_id"), r.get("architecture_id"), _norm_kind(r.get("endpoint")))
        for r in independent_receipts
    )

    if db_keys != tr_keys:
        discrepancies.append(f"DISPATCH_COUNT_MISMATCH:db={dict(db_keys)} vs transport={dict(tr_keys)}")

    db_gen_tokens = sum(
        int(a.get("total_tokens") or 0)
        for a in physical_attempts
        if _norm_kind(a.get("kind")) == "GENERATE"
    )
    tr_gen_tokens = sum(
        int(r.get("total_tokens") or 0)
        for r in independent_receipts
        if _norm_kind(r.get("endpoint")) == "GENERATE"
    )
    if db_gen_tokens != tr_gen_tokens:
        discrepancies.append(f"GENERATE_TOKEN_MISMATCH:db={db_gen_tokens} vs transport={tr_gen_tokens}")

    accounted_cost_usd = round(
        sum(float(a.get("accounted_cost_usd") or 0.0) for a in physical_attempts), 6
    )

    return {
        "reconciliation_method": "DB_GEMINI_ATTEMPTS_VS_INDEPENDENT_TRANSPORT_RECEIPTS",
        "independent_receipt_reconciled": len(discrepancies) == 0,
        "discrepancy_count": len(discrepancies),
        "discrepancies": discrepancies,
        "physical_attempts": len(physical_attempts),
        "independent_transport_receipts": len(independent_receipts),
        "generate_attempts": sum(
            1 for a in physical_attempts if _norm_kind(a.get("kind")) == "GENERATE"
        ),
        "count_token_attempts": sum(
            1 for a in physical_attempts if _norm_kind(a.get("kind")) == "COUNT_TOKENS"
        ),
        "db_generate_tokens": db_gen_tokens,
        "transport_generate_tokens": tr_gen_tokens,
        "accounted_cost_usd": accounted_cost_usd,
        "cost_status": "FREE_ONLY_MOCK_WIRE",
    }


def compute_ac01_egcr_metrics(pg_suite_result: dict[str, Any]) -> dict[str, Any]:
    """Compute AC-01 & EGCR specific research metrics from real PostgreSQL run artifacts."""
    verdicts = list(pg_suite_result.get("oracle_verdicts") or [])
    attempts = list(pg_suite_result.get("physical_model_attempts") or [])
    receipts = list(pg_suite_result.get("independent_transport_receipts") or [])
    deltas = list(pg_suite_result.get("reasoning_deltas") or [])
    hyps = list(pg_suite_result.get("hypothesis_assessments") or [])
    knowledges = list(pg_suite_result.get("canonical_knowledge_records") or [])

    reconciliation = reconcile_independent_transport_receipts(attempts, receipts)

    by_arm: dict[str, dict[str, Any]] = {}
    for arm_id in ("adaptive_ac01", "adaptive_egcr"):
        arm_v = [v for v in verdicts if v["architecture_id"] == arm_id]
        arm_d = [d for d in deltas if d["architecture_id"] == arm_id]
        arm_h = [h for h in hyps if h["architecture_id"] == arm_id]
        arm_k = [k for k in knowledges if k["architecture_id"] == arm_id]
        arm_a = [a for a in attempts if a["architecture_id"] == arm_id]

        n_v = len(arm_v)
        pass_n = sum(1 for v in arm_v if v["oracle_pass"])
        pos_ctrl_n = sum(1 for v in arm_v if v.get("is_positive_control") and v["oracle_pass"])
        phys_reads = sum(int(v.get("physical_reads") or 0) for v in arm_v)
        shared_consumers = sum(int(v.get("shared_read_consumers") or 0) for v in arm_v)
        managed_gens = sum(int(v.get("managed_generations") or 0) for v in arm_v)
        total_tokens = sum(int(v.get("total_tokens") or 0) for v in arm_v)
        verified_findings = sum(len(v.get("findings") or []) for v in arm_v)
        wire_privacy_ok = sum(1 for v in arm_v if v.get("wire_privacy_ok"))
        max_wire_bytes = max((int(v.get("wire_max_bytes") or 0) for v in arm_v), default=0)

        resolved_hyps = sum(
            1 for h in arm_h if str(h.get("state") or "").upper() in {"SUPPORTED", "REFUTED"}
        )
        valid_deltas = sum(1 for d in arm_d if d.get("delta_valid"))
        discriminated_pairs = sum(int(k.get("discriminated_pairs") or 0) for k in arm_k)

        # Selective critic metric on paired D08 (called on RECEIVED, skipped on ABSENT)
        d08_rec = next((v for v in arm_v if v["scenario_id"] == "PG-D08-RECEIVED"), None)
        d08_abs = next((v for v in arm_v if v["scenario_id"] == "PG-D08-ABSENT"), None)
        critic_on_received = bool(d08_rec and "critic_agent" in (d08_rec.get("observed_roles") or []))
        critic_skipped_on_absent = bool(
            d08_abs and "critic_agent" not in (d08_abs.get("observed_roles") or [])
        )

        # Shadow live-equivalent cost (explicitly labeled non-accounted estimate)
        in_tok = sum(int(a.get("input_tokens") or 0) for a in arm_a if a.get("kind") == "GENERATE")
        out_tok = sum(int(a.get("output_tokens") or 0) for a in arm_a if a.get("kind") == "GENERATE")
        shadow_usd = round(
            (in_tok / 1_000_000.0) * _SHADOW_ESTIMATE_INPUT_PER_1M_USD
            + (out_tok / 1_000_000.0) * _SHADOW_ESTIMATE_OUTPUT_PER_1M_USD,
            6,
        )

        by_arm[arm_id] = {
            "scenarios_executed": n_v,
            "oracle_pass_count": pass_n,
            "oracle_pass_rate": round(pass_n / n_v, 4) if n_v else None,
            "positive_controls_passed": pos_ctrl_n,
            "physical_reads_total": phys_reads,
            "shared_read_consumers_total": shared_consumers,
            "canonical_knowledge_reuse_ratio": (
                round(shared_consumers / phys_reads, 4) if phys_reads else None
            ),
            "managed_generations_total": managed_gens,
            "total_tokens": total_tokens,
            "verified_findings_total": verified_findings,
            "tokens_per_verified_finding": (
                round(total_tokens / verified_findings, 2) if verified_findings else None
            ),
            "accounted_cost_usd": 0.0,
            "shadow_estimated_live_cost_usd": shadow_usd,
            "hypothesis_assessments_total": len(arm_h),
            "hypothesis_resolution_rate": (
                round(resolved_hyps / len(arm_h), 4) if arm_h else None
            ),
            "discriminated_pairs_total": discriminated_pairs,
            "reasoning_deltas_total": len(arm_d),
            "valid_reasoning_delta_rate": (
                round(valid_deltas / len(arm_d), 4) if arm_d else None
            ),
            "critic_called_on_d08_received": critic_on_received,
            "critic_skipped_on_d08_absent": critic_skipped_on_absent,
            "selective_critic_verified": critic_on_received and critic_skipped_on_absent,
            "wire_privacy_compliance_rate": round(wire_privacy_ok / n_v, 4) if n_v else None,
            "max_wire_payload_bytes": max_wire_bytes,
            "mean_latency_ms": (
                round(sum(float(v.get("latency_ms") or 0.0) for v in arm_v) / n_v, 2)
                if n_v
                else None
            ),
        }

    # Paired D08 E vs F marginal cost/token per additional verified finding
    e_d08 = [
        v
        for v in verdicts
        if v["architecture_id"] == "adaptive_ac01"
        and v["scenario_id"] in {"PG-D08-RECEIVED", "PG-D08-ABSENT"}
    ]
    f_d08 = [
        v
        for v in verdicts
        if v["architecture_id"] == "adaptive_egcr"
        and v["scenario_id"] in {"PG-D08-RECEIVED", "PG-D08-ABSENT"}
    ]
    e_d08_tok = sum(int(v.get("total_tokens") or 0) for v in e_d08)
    f_d08_tok = sum(int(v.get("total_tokens") or 0) for v in f_d08)
    e_d08_find = sum(len(v.get("findings") or []) for v in e_d08)
    f_d08_find = sum(len(v.get("findings") or []) for v in f_d08)
    add_find = f_d08_find - e_d08_find
    add_tok = f_d08_tok - e_d08_tok

    paired_d08_summary = {
        "arm_e_generations": sum(int(v.get("managed_generations") or 0) for v in e_d08),
        "arm_f_generations": sum(int(v.get("managed_generations") or 0) for v in f_d08),
        "arm_e_physical_reads": sum(int(v.get("physical_reads") or 0) for v in e_d08),
        "arm_f_physical_reads": sum(int(v.get("physical_reads") or 0) for v in f_d08),
        "arm_e_tokens": e_d08_tok,
        "arm_f_tokens": f_d08_tok,
        "arm_e_verified_findings": e_d08_find,
        "arm_f_verified_findings": f_d08_find,
        "additional_verified_findings": add_find,
        "additional_tokens": add_tok,
        "additional_tokens_per_additional_verified_finding": (
            round(add_tok / add_find, 2) if add_find > 0 else None
        ),
    }

    return {
        "reconciliation": reconciliation,
        "arms": by_arm,
        "paired_d08_e_vs_f": paired_d08_summary,
    }
