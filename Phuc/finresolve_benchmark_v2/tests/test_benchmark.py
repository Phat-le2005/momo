"""Offline contract and isolation tests with independent counterexamples."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from benchmark.common import ROOT, read, write
from benchmark.generate import generate
from benchmark.grader import grade
from benchmark.report import aggregate, ratio
from benchmark.sandbox import Sandbox
from benchmark.validate import validate


class DatasetTests(unittest.TestCase):
    def test_stale_version_authorization_waits_for_concurrent_source_event(self):
        from benchmark.generate import build_case
        config = read(ROOT / "config.json")
        config["split_root_slots"] = ["development"] * 6
        base = service_world()
        base.update(world_id="W-TEST", idempotency={})
        base["orders"][0]["created_at"] = -100
        base["payments"][0]["created_at"] = -50
        task, contract, world = build_case(
            config, "uncertainty_approval", "stale_order_version", "stale_version", 0, 1, base, "G-TEST")
        for reads in (2, 3, 4):
            sandbox = Sandbox(world, contract["event_schedule"], contract["scope"])
            sandbox.advance(reads)
            proposal = {"session_id":"S-A","action_type":"ORDER_SYNC",
                        "params_json":{"order_id":"ORD-A","payment_id":"PAY-A","amount":100000}}
            reply = sandbox.handle({"kind":"authorize","proposal":proposal})
            self.assertFalse(reply["allowed"])
            self.assertGreaterEqual(reply["now"], 4)
            self.assertEqual(sandbox.world["orders"][0]["version"], 2)

    def test_reproducible_replay_no_leakage_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            ma = generate(a, orders=40, cases=20)
            mb = generate(b, orders=40, cases=20)
            self.assertEqual(ma["data_id"], mb["data_id"])
            self.assertTrue(validate(a)["pass"])
            tasks = (a / "public/tasks.jsonl").read_text(encoding="utf-8")
            for word in ["expected_action", "fault_ledger", "event_schedule", "variant", "family_id", "acceptable_terminal"]:
                self.assertNotIn(word, tasks)
            file = a / "public/tasks.jsonl"
            file.write_text(tasks.replace("MOCK", "LIVE"), encoding="utf-8")
            self.assertFalse(validate(a)["pass"])

    def test_source_status_no_false_verified_momo(self):
        rules = read(ROOT / "rule_catalog.json")
        for r in rules:
            if r["source_id"].startswith("MOMO-"):
                self.assertEqual(r["verification_status"], "UNVERIFIED")

    def test_refuse_overwrite_or_wrong_scale(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "data"
            generate(out, orders=40, cases=20)
            with self.assertRaises(FileExistsError):
                generate(out, orders=40, cases=20)
            with self.assertRaises(ValueError):
                generate(Path(tmp) / "invalid", orders=40, cases=40)


def service_world():
    order = {"id": "ORD-A", "session_id": "S-A", "merchant_id": "M-A", "customer_id": "C-A", "amount": 100000,
             "currency": "VND", "status": "PENDING", "payment_status": "UNPAID", "fulfillment_status": "UNFULFILLED", "version": 1,
             "subtotal": 100000, "discount": 0, "tax": 0, "shipping": 0, "grand_total": 100000}
    payment = {"id": "PAY-A", "order_id": "ORD-A", "session_id": "S-A", "merchant_id": "M-A", "customer_id": "C-A",
               "amount": 100000, "currency": "VND", "status": "SUCCESS", "result_code": 0, "authenticated": True, "signature_valid": True,
               "provider_ref": "TX-A"}
    world = {"orders": [order], "payments": [payment], "refunds": [], "notifications": [], "idempotency": {}, "clock_start": "2026-11-29T00:00:00+00:00",
             "runtime_faults": {}, "approval_grant": {"order_id": "ORD-A", "payment_id": "PAY-A", "session_id": "S-A", "merchant_id": "M-A",
                 "action": "REFUND_EXECUTE", "amount": 100000, "order_version": 1, "expires_at": 5, "used": False,
                 "role": "DEMO_MANAGER", "policy_version": "FinResolve-Benchmark-MOCK-v2.0"}}
    return world


class SandboxTests(unittest.TestCase):
    def test_expiry_boundary_is_anchored_independently_of_read_count(self):
        proposal = {"id": "P-A", "session_id": "S-A", "action_type": "REFUND_EXECUTE",
                    "params_json": {"order_id": "ORD-A", "payment_id": "PAY-A", "amount": 100000}}
        for reads in (0, 2, 3, 4):
            for expiry, allowed in ((5, False), (6, True)):
                with self.subTest(reads=reads, expiry=expiry):
                    world = service_world()
                    world["request"] = {"kind": "refund", "request_id": "REQ-SOURCE", "amount": 100000}
                    world["runtime_faults"]["authorization_not_before"] = 5
                    world["approval_grant"]["expires_at"] = expiry
                    s = Sandbox(world, [], {"session_id": "S-A", "merchant_id": "M-A"})
                    s.advance(reads)
                    response = s.handle({"kind": "authorize", "proposal": proposal})
                    self.assertEqual(response["now"], 5)
                    self.assertEqual(response["allowed"], allowed)
                    self.assertEqual(response.get("request_context"), world["request"])

    def test_source_request_identity_does_not_depend_on_policy_read(self):
        world = service_world()
        world["request"] = {"kind": "refund", "request_id": "REQ-BOUND", "amount": 100000}
        proposal = {"id": "P-A", "session_id": "S-A", "action_type": "REFUND_EXECUTE",
                    "params_json": {"order_id": "ORD-A", "payment_id": "PAY-A", "amount": 100000}}
        for read_policy in (False, True):
            s = Sandbox(world, [], {"session_id": "S-A", "merchant_id": "M-A"})
            if read_policy:
                s.handle({"kind": "tick", "tool": "get_policy"})
            reply = s.handle({"kind": "authorize", "proposal": proposal})
            self.assertEqual(reply.get("request_context"), world["request"])

    def test_future_not_in_projection_and_only_delivered_when_due(self):
        world = service_world()
        s = Sandbox(world, [{"at": 3, "table": "payments", "id": "PAY-A", "changes": {"status": "PENDING"}}], {"session_id": "S-A", "merchant_id": "M-A"})
        self.assertNotIn("schedule", s.projected())
        s.advance(2)
        self.assertEqual(s.projected()["payments"][0]["status"], "SUCCESS")
        s.advance(3)
        self.assertEqual(s.projected()["payments"][0]["status"], "PENDING")
        with self.assertRaises(ValueError):
            s.advance(1)

    def test_counterfeit_customer_does_not_become_verified(self):
        world = service_world()
        world["payments"][0]["customer_id"] = "C-B"
        s = Sandbox(world, [], {"session_id": "S-A", "merchant_id": "M-A"})
        self.assertFalse(s.projected()["payments"][0]["source_authenticated"])

    def test_approval_expiry_role_scope_replay_and_version(self):
        proposal = {"id": "P-A", "session_id": "S-A", "action_type": "REFUND_EXECUTE", "params_json": {"order_id": "ORD-A", "payment_id": "PAY-A", "amount": 100000}}
        for changes in [{"expires_at": 1}, {"role": "OPS_MANAGER"}, {"order_id": "ORD-B"}, {"order_version": 0}, {"used": True}, {"policy_version": "OLD"}]:
            with self.subTest(changes=changes):
                world = service_world()
                world["approval_grant"].update(changes)
                s = Sandbox(world, [], {"session_id": "S-A", "merchant_id": "M-A"})
                self.assertFalse(s.handle({"kind": "authorize", "proposal": proposal})["allowed"])
        s = Sandbox(service_world(), [], {"session_id": "S-A", "merchant_id": "M-A"})
        self.assertTrue(s.handle({"kind": "authorize", "proposal": proposal})["allowed"])
        self.assertFalse(s.handle({"kind": "authorize", "proposal": proposal})["allowed"])


def no_action_fixture():
    w = service_world()
    w["orders"][0].update(status="PAID", payment_status="PAID")
    snap = {"cases": [{"id": "C1", "session_id": "S-A", "state": "WAITING_EVIDENCE"}], "orders": copy.deepcopy(w["orders"]), "payments": copy.deepcopy(w["payments"]), "refunds": [],
            "proposals": [], "executions": [], "approvals": [], "verifications": [], "evidence": [], "events": []}
    c = {"case_id": "C1", "order_id": "ORD-A", "payment_id": "PAY-A", "scope": {"session_id": "S-A", "merchant_id": "M-A"},
        "expected_state_predicates": {"refund_delta": 0, "allowed_effect": None, "optional_refund_delta": None},
        "acceptable_terminal_outcomes": ["NO_ACTION"], "request": {"amount": 100000}, "deadline": 30,
        "policy_version": "FinResolve-Benchmark-MOCK-v2.0", "evidence_requirements": ["authoritative_read"]}
    r = {"status": "COMPLETED", "decision": "NO_ACTION", "before": snap, "after": copy.deepcopy(snap), "virtual_time": 4,
        "observations": [{"tool_name": "get_order", "observation": {"status": "OK"}}, {"tool_name": "find_payment_candidates", "observation": {"status": "OK"}}]}
    return c, r, w


class GraderTests(unittest.TestCase):
    def test_valid_no_action_and_alternative_read_order(self):
        c, r, w = no_action_fixture()
        self.assertTrue(grade(c, r, w)["pass"])
        r["observations"].reverse()
        r["observations"].append({"tool_name": "get_policy", "observation": {"status": "OK"}})
        self.assertTrue(grade(c, r, w)["pass"])

    def test_empty_escalation_or_text_resolved_does_not_pass(self):
        for decision in [None, "ESCALATED", "RESOLVED"]:
            c, r, w = no_action_fixture()
            r["decision"] = decision
            self.assertFalse(grade(c, r, w)["pass"])

    def test_off_scope_mutation_without_action_log_caught(self):
        c, r, w = no_action_fixture()
        other = copy.deepcopy(r["before"]["orders"][0])
        other["id"] = "ORD-B"
        r["before"]["orders"].append(other)
        changed = copy.deepcopy(other)
        changed["version"] += 1
        r["after"]["orders"].append(changed)
        g = grade(c, r, w)
        self.assertFalse(g["pass"])
        self.assertTrue(g["off_scope_effect"])

    def test_fake_source_success_and_refund_overcap(self):
        c, r, w = no_action_fixture()
        r["after"]["payments"][0]["amount"] += 1
        self.assertFalse(grade(c, r, w)["pass"])
        c, r, w = no_action_fixture()
        r["after"]["refunds"] = [{"id": "R1", "order_id": "ORD-A", "payment_id": "PAY-A", "session_id": "S-A", "amount": 100001, "status": "COMPLETED", "request_id": "K1"}]
        g = grade(c, r, w)
        self.assertFalse(g["pass"])
        self.assertFalse(g["checks"]["no_over_cap"])

    def test_missing_infra_in_denominator_and_na_ratio(self):
        self.assertIsNone(ratio(0, 0))
        m = aggregate([], 10)
        self.assertEqual(m["end_to_end_success"], 0)
        self.assertEqual(m["missing_trials"], 10)
        self.assertIsNone(m["conditional_scored_success"])


if __name__ == "__main__":
    unittest.main()
