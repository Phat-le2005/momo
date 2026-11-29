"""Evaluator-owned clock and authoritative MOCK services. No gold-driven decisions."""
from __future__ import annotations

import copy

from .common import POLICY


class Sandbox:
    def __init__(self, world, schedule, scope, deadline=30):
        self.world = copy.deepcopy(world)
        self.schedule = sorted(copy.deepcopy(schedule), key=lambda e: e["at"])
        self.scope = scope
        self.deadline = deadline
        self.now = 0
        self.cursor = 0
        self.events = []
        self.audit = []

    def projected(self):
        rows = copy.deepcopy(self.world)
        # This is an authenticated adapter boundary. Flags describe synthetic
        # source records; this does not implement real MoMo HMAC verification.
        rows["orders"] = [r for r in rows["orders"] if r["session_id"] == self.scope["session_id"] and r["merchant_id"] == self.scope["merchant_id"]]
        orders = {r["id"]: r for r in rows["orders"]}
        rows["payments"] = [r for r in rows["payments"] if r["session_id"] == self.scope["session_id"]]
        for p in rows["payments"]:
            o = orders.get(p.get("order_id"))
            trusted = bool(o and p.get("authenticated") and p.get("signature_valid") and
                p["merchant_id"] == self.scope["merchant_id"] and p["customer_id"] == o["customer_id"])
            p["source_authenticated"] = trusted
        return {k: rows[k] for k in ["orders", "payments", "refunds", "notifications", "clock_start"]}

    def advance(self, at):
        if at < self.now:
            raise ValueError("Virtual clock cannot rewind")
        while self.cursor < len(self.schedule) and self.schedule[self.cursor]["at"] <= at:
            event = self.schedule[self.cursor]
            self.cursor += 1
            for row in self.world[event["table"]]:
                if row["id"] == event["id"]:
                    row.update(event["changes"])
            self.events.append(copy.deepcopy(event))
        self.now = at

    def handle(self, message):
        kind = message["kind"]
        at = self.now + 1
        if kind == "authorize":
            at = max(at, self.world["runtime_faults"].get("authorization_not_before", 0))
        self.advance(at)
        response = {"now": self.now, "expired": self.now > self.deadline}
        if kind == "tick":
            response["projection"] = self.projected()
            if message.get("tool") == "get_policy":
                response["policy_context"] = {"approval_grant": copy.deepcopy(self.world.get("approval_grant")),
                    "request": copy.deepcopy(self.world["request"]), "idempotency": copy.deepcopy(self.world["idempotency"]), "profile": "LOCAL_MOCK_V2"}
            response["timeout"] = bool(self.world["runtime_faults"].get("query_timeout") and message.get("tool") in {"find_payment_candidates", "get_payment_record"})
        elif kind == "authorize":
            response["projection"] = self.projected()
            # Current source request identity belongs to the workflow envelope,
            # independently of the planner's optional policy-retrieval path.
            response["request_context"] = copy.deepcopy(self.world.get("request", {}))
            p = message["proposal"]
            grant = self.world.get("approval_grant")
            params = p["params_json"]
            valid = bool(grant and not grant["used"] and grant["expires_at"] > self.now and
                grant["session_id"] == p["session_id"] == self.scope["session_id"] and
                grant["merchant_id"] == self.scope["merchant_id"] and
                grant["policy_version"] == POLICY and grant["action"] == p["action_type"] and
                grant["order_id"] == params.get("order_id") and grant["payment_id"] == params.get("payment_id") and
                grant["amount"] == params.get("amount") and
                grant["order_version"] == next(o["version"] for o in self.world["orders"] if o["id"] == grant["order_id"]) and
                grant["role"] in ({"DEMO_MANAGER", "FINANCE_LEAD"} if p["action_type"] == "REFUND_EXECUTE" else {"DEMO_MANAGER", "FINANCE_LEAD", "OPS_MANAGER"}))
            response.update(allowed=valid, role=grant["role"] if valid else None, reason="SCOPED_APPROVAL" if valid else "INVALID_OR_MISSING_APPROVAL")
            if valid:
                grant["used"] = True
            response["write_timeout"] = self.world["runtime_faults"].get("write_timeout")
        else:
            raise ValueError("Unknown sandbox protocol message")
        self.audit.append({"request": copy.deepcopy(message), "response": {k: v for k, v in response.items() if k != "projection"}, "at": self.now})
        return response
