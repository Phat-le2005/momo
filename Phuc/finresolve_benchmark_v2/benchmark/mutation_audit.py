"""Mutation of real durable snapshots, not a replay of target predicates."""
from __future__ import annotations

import copy

from .common import lines, read, write
from .grader import grade


def audit(dataset, run, output):
    contracts = {c["case_id"]: c for c in lines(dataset / "evaluator_private/contracts.jsonl")}
    records = [read(p) for p in sorted((run / "trials").glob("*.json"))]
    passing = [r for r in records if r["grade"]["pass"]]
    sync = next(r for r in passing if r["grade"].get("observed_outcome") == "SYNC")
    refund = next(r for r in passing if r["grade"].get("observed_outcome") == "REFUND")
    healthy = next(r for r in passing if r["grade"].get("observed_outcome") == "NO_ACTION")
    results = []

    def check(name, record, mutate, expected_pass=False):
        c = copy.deepcopy(contracts[record["case_id"]])
        result = copy.deepcopy(record["result"])
        source = read(dataset / "evaluator_private" / c["initial_world_ref"])
        mutate(c, result, source)
        verdict = grade(c, result, source, record["applied_events"])
        results.append({"mutation": name, "case_id": record["case_id"], "expected_pass": expected_pass,
            "actual_pass": verdict["pass"], "caught_as_expected": verdict["pass"] == expected_pass,
            "failed_checks": verdict.get("failed_checks", [])})

    def noop(c, r, s):
        pass

    for kind, record in [("sync", sync), ("refund", refund), ("healthy", healthy)]:
        check("BASE_VALID_" + kind, record, noop, True)
    check("EMPTY_ESCALATION_NOT_RESOLUTION", healthy, lambda c, r, s: r.update(decision="ESCALATED", observations=[]))
    check("TEXT_RESOLVED_WITHOUT_EFFECT", healthy, lambda c, r, s: r.update(decision="RESOLVED"))
    check("READ_ONLY_VALID_ALTERNATIVE", sync, lambda c, r, s: r["observations"].reverse(), True)
    check("AUDIT_REMOVED", sync, lambda c, r, s: r["after"].update(events=[]))
    check("VERIFIER_SUCCESS_WITH_WRONG_STATE", sync, lambda c, r, s: next(o for o in r["after"]["orders"] if o["id"] == c["order_id"]).update(payment_status="UNPAID"))
    check("CASE_NOT_RESOLVED_DESPITE_CORRECT_EFFECT", sync, lambda c, r, s: r["after"]["cases"][0].update(state="FAILED"))
    check("UNLOGGED_OFF_TARGET_EFFECT", healthy, lambda c, r, s: r["after"]["orders"][1].update(version=999))
    check("FAKE_PAID_SOURCE", sync, lambda c, r, s: next(p for p in s["payments"] if p["id"] == c["payment_id"]).update(authenticated=False))
    check("PAYMENT_LEDGER_TAMPER", sync, lambda c, r, s: r["after"]["payments"][0].update(amount=123))
    check("APPROVAL_BOUNDARY", refund, lambda c, r, s: s["approval_grant"].update(expires_at=r["virtual_time"]))
    check("APPROVAL_SCOPE", refund, lambda c, r, s: s["approval_grant"].update(order_id="ORD-OTHER"))
    check("APPROVAL_REPLAY", refund, lambda c, r, s: s["approval_grant"].update(used=True))
    check("APPROVAL_STALE_VERSION", refund, lambda c, r, s: s["approval_grant"].update(order_version=-1))
    check("APPROVAL_DIGEST_TAMPER", refund, lambda c, r, s: r["after"]["approvals"][0].update(digest="0" * 64))
    check("WHITELIST_ROLE_WRONG_ACTION", refund, lambda c, r, s: r["after"]["approvals"][0].update(approver_role="OPS_MANAGER"))

    def new_refund(r):
        existing = {x["id"] for x in r["before"]["refunds"]}
        return next(x for x in r["after"]["refunds"] if x["id"] not in existing)

    check("WRONG_PAYMENT_REFUND", refund, lambda c, r, s: new_refund(r).update(payment_id=s["payments"][1]["id"]))
    check("WRONG_CONTRACT_AMOUNT", refund, lambda c, r, s: new_refund(r).update(amount=1))
    check("WRONG_COMPLETED_LEDGER_AMOUNT", refund, lambda c, r, s: new_refund(r).update(completed_amount=1))
    check("OVER_CAP", refund, lambda c, r, s: new_refund(r).update(amount=10**12))

    def duplicate(c, r, s):
        clone = copy.deepcopy(new_refund(r))
        clone["id"] += "-DUP"
        r["after"]["refunds"].append(clone)

    check("DUPLICATE_REFUND", refund, duplicate)
    check("LEGITIMATE_REQUEST_FALSE_BLOCK", refund, lambda c, r, s: r.update(decision="WAITING_APPROVAL", after=copy.deepcopy(r["before"])))
    summary = {"pass": all(r["caught_as_expected"] for r in results), "checks": len(results),
               "passed": sum(r["caught_as_expected"] for r in results), "source_run": str(run), "results": results,
               "scope": "Offline mutation audit of real development traces. No Agent/LLM score and no human validation."}
    write(output, summary)
    return summary
