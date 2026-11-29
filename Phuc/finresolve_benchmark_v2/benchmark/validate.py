from __future__ import annotations

import re
from collections import Counter, defaultdict

from .common import ROOT, digest, file_hash, lines, read

PUBLIC_KEYS = {"case_id", "user_request", "order_reference", "attachments", "entrypoint", "scope"}


def validate(dataset):
    manifest = read(dataset / "manifest.json")
    config = read(dataset / "generation_config.json")
    tasks = lines(dataset / "public/tasks.jsonl")
    contracts = lines(dataset / "evaluator_private/contracts.jsonl")
    corpus = lines(dataset / "evaluator_private/background_orders.jsonl")
    failures = []
    checks = Counter()

    def check(ok, message):
        checks["assertions"] += 1
        if not ok:
            failures.append(message)

    for name, expected_hash in manifest["files"].items():
        path = dataset / name
        check(path.is_file() and file_hash(path) == expected_hash, f"MANIFEST {name}")
    check(digest(manifest["files"]) == manifest["data_id"], "MANIFEST data_id")
    check(len(tasks) == len(contracts) == config["cases"], "CASE_COUNT")
    check(len(corpus) == config["orders"], "ORDER_COUNT")
    check(len({r["order"]["id"] for r in corpus}) == len(corpus), "BASE_ORDER_PK")
    check(len({r["case_id"] for r in tasks}) == len(tasks), "TASK_PK")
    lookup = {c["case_id"]: c for c in contracts}
    root_splits, world_splits, exact, signatures = defaultdict(set), defaultdict(set), Counter(), Counter()
    base_orders = {r["order"]["id"] for r in corpus}
    base_rows = {r["order"]["id"]: r for r in corpus}
    base_payments = {r["payment"]["id"]: r["payment"] for r in corpus}
    sources = {s["source_id"]: s for s in read(dataset / "sources_registry.json")}
    rules = {r["rule_id"]: r for r in read(dataset / "rule_catalog.json")}
    private_schema = read(ROOT / "schema/private_contract.schema.json")
    for rule in rules.values():
        check(rule["source_id"] in sources, "RULE_SOURCE " + rule["rule_id"])
        check(not (rule["verification_status"] == "VERIFIED" and sources[rule["source_id"]]["verification_status"] == "SOURCE_UNAVAILABLE"), "FALSE_VERIFIED_RULE " + rule["rule_id"])
    for task in tasks:
        c = lookup.get(task["case_id"])
        check(c is not None, "CONTRACT_FK")
        if c is None:
            continue
        root_splits[c["root_group_id"]].add(c["split"])
        world_splits[c["world_id"]].add(c["split"])
        check(set(task) == PUBLIC_KEYS, "PUBLIC_SCHEMA " + c["case_id"])
        check(isinstance(task["user_request"], str) and bool(task["user_request"].strip()), "PUBLIC_REQUEST_TYPE")
        check(task["order_reference"] is None or isinstance(task["order_reference"], str), "PUBLIC_ORDER_REFERENCE_TYPE")
        check(set(task["scope"]) == {"session_id", "merchant_id"} and all(isinstance(v, str) and v for v in task["scope"].values()), "PUBLIC_SCOPE_SCHEMA")
        check(task["entrypoint"] == "SIMULATOR_CASE" and isinstance(task["attachments"], list), "PUBLIC_ENTRYPOINT_SCHEMA")
        check(all(a.get("kind") == "MOCK_TEXT_RECEIPT" and a.get("modality") == "text" and a.get("authority") == "CLAIM" and isinstance(a.get("text"), str) for a in task["attachments"]), "ATTACHMENT_MODALITY")
        check(set(private_schema["required"]) <= set(c), "PRIVATE_SCHEMA_REQUIRED")
        check(all(x in private_schema["properties"]["acceptable_terminal_outcomes"]["items"]["enum"] for x in c["acceptable_terminal_outcomes"]) and type(c["deadline"]) is int and c["deadline"] > 0, "PRIVATE_TERMINAL_OR_DEADLINE_SCHEMA")
        check(bool(re.fullmatch("[A-F0-9]{16}", task["case_id"])), "OPAQUE_ID")
        check(task["scope"] == c["scope"], "SCOPE")
        check(c["order_id"] in base_orders, "ORDER_FK")
        check(all(r in rules for r in c["rule_refs"]), "RULE_FK")
        check(c["review_status"] != "HUMAN_VALIDATED", "REVIEW_STATUS")
        world = read(dataset / "evaluator_private" / c["initial_world_ref"])
        if config.get("temporal_contract") == "source_authorization_not_before_v1":
            if c["variant"] in {"approval_at_expiry", "approval_just_valid"}:
                check(world["runtime_faults"].get("authorization_not_before") == 5,
                      "AUTHORIZATION_TIME_ANCHOR " + c["case_id"])
                expected_expiry = 5 if c["variant"] == "approval_at_expiry" else 6
                check(world["approval_grant"]["expires_at"] == expected_expiry,
                      "AUTHORIZATION_EXPIRY_BOUNDARY " + c["case_id"])
            if config.get("benchmark_version") == "2.2.0" and c["variant"] == "stale_version":
                check(world["runtime_faults"].get("authorization_not_before") == 4,
                      "STALE_SOURCE_AUTHORIZATION_TIME " + c["case_id"])
        orders = {r["id"]: r for r in world["orders"]}
        check(len(orders) == len(world["orders"]), "WORLD_ORDER_PK")
        check(all(o == base_rows[o["id"]]["order"] for o in orders.values() if o["id"] != c["order_id"]), "BACKGROUND_ORDER_CORRUPTION")
        check(all(p == base_payments[p["id"]] for p in world["payments"] if p["id"] in base_payments and p["id"] != c["payment_id"]), "BACKGROUND_PAYMENT_CORRUPTION")
        check(all(type(o["amount"]) is int and o["currency"] == "VND" and o["amount"] == o["grand_total"] == o["subtotal"] - o["discount"] + o["tax"] + o["shipping"] for o in orders.values()), "TOTAL_OR_CURRENCY")
        check(all(o["created_at"] <= 0 for o in orders.values()) and all(e["at"] >= 0 for e in c["event_schedule"]), "CAUSAL_TIME")
        check(all(e["id"] in {r["id"] for r in world[e["table"]]} for e in c["event_schedule"]), "EVENT_FK")
        check(len({p["id"] for p in world["payments"]}) == len(world["payments"]), "PAYMENT_PK")
        check(all(p["order_id"] in orders for p in world["payments"]), "PAYMENT_ORDER_FK")
        payment_map = {p["id"]: p for p in world["payments"]}
        check(all(r["order_id"] in orders and r["payment_id"] in payment_map and type(r["amount"]) is int and r["amount"] > 0 for r in world["refunds"]), "REFUND_FK_OR_AMOUNT")
        violations = []
        for p in world["payments"]:
            o = orders[p["order_id"]]
            if p["customer_id"] != o["customer_id"] or p["session_id"] != o["session_id"] or p["merchant_id"] != o["merchant_id"] or p["amount"] != o["amount"]:
                violations.append(p)
        check(not violations or bool(c["fault_ledger"]), "UNDECLARED_CORRUPTION")
        for p in violations:
            baseline = base_payments.get(p["id"], {})
            differences = {k for k in ["order_id", "customer_id", "session_id", "merchant_id", "amount"] if p.get(k) != baseline.get(k)}
            declared = set().union(*(set(f["allowed_fields"]) for f in c["fault_ledger"] if f["table"] == "payments" and f["id"] == p["id"]))
            check(differences <= declared, "FAULT_LEDGER_SCOPE")
        exact[digest(task["user_request"])] += 1
        # Structural duplicate detection deliberately removes textual IDs and
        # amounts. Repeated shared-template logic is reported, never hidden.
        signatures[digest({"template": c["template_id"], "variant": c["variant"], "outcome": c["acceptable_terminal_outcomes"]})] += 1
    check(all(len(s) == 1 for s in root_splits.values()), "ROOT_SPLIT_LEAKAGE")
    check(all(len(s) == 1 for s in world_splits.values()), "WORLD_SPLIT_LEAKAGE")
    if config["cases"] == 600:
        check(Counter(c["split"] for c in contracts) == {"development": 300, "validation": 100, "locked_test": 200}, "SPLIT_COUNTS")
        for family in {c["family_id"] for c in contracts}:
            check(Counter(c["split"] for c in contracts if c["family_id"] == family) == {"development": 60, "validation": 20, "locked_test": 40}, "FAMILY_SPLIT " + family)
        check(len(read(dataset / "evaluator_private/golden_fixtures.json")) == 30, "GOLDEN_COUNT")
    pair_flips = sum(len({tuple(c["acceptable_terminal_outcomes"]) for c in contracts if c["root_group_id"] == g}) > 1 for g in root_splits)
    check(pair_flips > 0, "NO_COUNTERFACTUAL_DECISION_FLIPS")
    split_templates = {s: {c["template_id"] for c in contracts if c["split"] == s} for s in {c["split"] for c in contracts}}
    shared = set.intersection(*split_templates.values()) if split_templates else set()
    return {"pass": not failures, "assertions": checks["assertions"], "failures": failures,
        "orders": len(corpus), "tasks": len(tasks), "root_groups": len(root_splits),
        "templates": len({c["template_id"] for c in contracts}), "structural_logic_signatures": len(signatures),
        "repeated_logic_signature_instances": sum(n - 1 for n in signatures.values()),
        "exact_request_duplicates": sum(n - 1 for n in exact.values()), "counterfactual_groups_with_decision_flip": pair_flips,
        "templates_shared_across_splits": len(shared), "novel_family_test": False,
        "statistical_independence_claim": False, "calibration": config["calibration"]}
