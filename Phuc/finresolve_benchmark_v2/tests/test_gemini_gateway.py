import json
import math
import io
import sys
import tempfile
import unittest
import urllib.error
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from benchmark.gemini_gateway import GeminiGateway


class FakeProvider:
    def __init__(self, tokens=100, failure=None):
        self.operations = []
        self.tokens = tokens
        self.failure = failure

    def __call__(self, operation, payload):
        self.operations.append((operation, payload))
        if operation == "countTokens":
            return 200, {"totalTokens": self.tokens}
        if self.failure:
            return self.failure, {"error": {"status": "RESOURCE_EXHAUSTED"}}
        return 200, {"usageMetadata": {"promptTokenCount": self.tokens, "candidatesTokenCount": 20, "thoughtsTokenCount": 30, "totalTokenCount": self.tokens + 50},
                     "modelVersion": "verified-test-model", "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "{}"}]}}]}


def limits(**changes):
    return {"max_model_calls": 2, "max_tokens": 10000, "max_cost": 1,
        "max_output_tokens": 1000, "input_usd_per_million": .75, "output_usd_per_million": 3.75, "thinking_level": "low", **changes}


def message(**changes):
    return {"kind": "model_request", "method": "POST", "url": "https://generativelanguage.googleapis.com/v1beta/models/verified-test-model:generateContent",
        "payload": {"systemInstruction": {"parts": [{"text": "System"}]}, "contents": [{"role": "user", "parts": [{"text": "Public task only"}]}], "generationConfig": {"candidateCount": 100}}, **changes}


class GeminiBudgetTests(unittest.TestCase):
    def test_forced_output_candidate_cap_and_thoughts_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = FakeProvider()
            gateway = GeminiGateway("verified-test-model", "PRIVATE-TEST-KEY", limits(), Path(tmp) / "ledger.json", post=provider)
            self.assertEqual(gateway.handle(message(), "T1")["status_code"], 200)
            generation = provider.operations[-1][1]["generationConfig"]
            self.assertEqual(generation["candidateCount"], 1)
            self.assertEqual(generation["maxOutputTokens"], 1000)
            self.assertEqual(gateway.totals()["tokens"], 150)
            self.assertAlmostEqual(gateway.totals()["cost_usd"], (100 * .75 + 50 * 3.75) / 1e6)
            self.assertNotIn("PRIVATE-TEST-KEY", gateway.path.read_text())

    def test_global_call_limit_survives_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = FakeProvider()
            file = Path(tmp) / "ledger.json"
            gateway = GeminiGateway("verified-test-model", "KEY", limits(max_model_calls=1), file, post=provider)
            gateway.handle(message(), "T1")
            resumed = GeminiGateway("verified-test-model", "KEY", limits(max_model_calls=1), file, post=provider)
            self.assertEqual(resumed.handle(message(), "T2")["origin"], "BUDGET_GUARD")
            self.assertEqual(sum(op == "generateContent" for op, _ in provider.operations), 1)

    def test_token_or_cost_cap_stops_before_generation(self):
        for budget in [limits(max_tokens=100), limits(max_cost=.000001)]:
            with self.subTest(budget=budget), tempfile.TemporaryDirectory() as tmp:
                provider = FakeProvider()
                gateway = GeminiGateway("verified-test-model", "KEY", budget, Path(tmp) / "ledger.json", post=provider)
                self.assertEqual(gateway.handle(message(), "T1")["origin"], "BUDGET_GUARD")
                self.assertFalse(any(op == "generateContent" for op, _ in provider.operations))

    def test_unknown_response_retains_reservation_and_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = FakeProvider(failure=599)
            gateway = GeminiGateway("verified-test-model", "KEY", limits(), Path(tmp) / "ledger.json", post=provider)
            gateway.handle(message(), "T1")
            self.assertEqual(gateway.totals()["usage_unknown_calls"], 1)
            self.assertGreater(gateway.totals()["budget_tokens_committed"], 1000)
            self.assertIsNone(gateway.totals()["cost_usd"])
            gateway.handle(message(), "T2")
            self.assertEqual(sum(op == "generateContent" for op, _ in provider.operations), 1)

    def test_reservation_exists_before_potential_paid_effect(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "ledger.json"
            def provider(operation, payload):
                if operation == "countTokens":
                    return 200, {"totalTokens": 100}
                saved = json.loads(file.read_text())
                self.assertEqual(saved["calls"][-1]["state"], "RESERVED_OUTCOME_UNKNOWN")
                self.assertGreater(saved["calls"][-1]["charge_cost_usd"], 0)
                return 599, {"error": {"status": "NETWORK_ERROR"}}
            GeminiGateway("verified-test-model", "KEY", limits(), file, post=provider).handle(message(), "T1")

    def test_endpoint_and_tools_and_media_cannot_escape_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = FakeProvider()
            gateway = GeminiGateway("verified-test-model", "KEY", limits(), Path(tmp) / "ledger.json", post=provider)
            self.assertEqual(gateway.handle(message(url="https://evil.invalid"), "T1")["status_code"], 403)
            attack = message()
            attack["payload"]["tools"] = [{"googleSearch": {}}]
            self.assertEqual(gateway.handle(attack, "T1")["status_code"], 400)
            attack = message()
            attack["payload"]["contents"][0]["parts"] = [{"inlineData": {"data": "AAA="}}]
            self.assertEqual(gateway.handle(attack, "T1")["status_code"], 400)
            self.assertEqual(provider.operations, [])

    def test_nonfinite_or_zero_budget_rejected(self):
        for value in [0, -1, math.nan, math.inf]:
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    GeminiGateway("verified-test-model", "KEY", limits(max_cost=value), Path(tmp) / "ledger.json", post=FakeProvider())

    def test_explicit_zero_thinking_budget_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = FakeProvider()
            gateway = GeminiGateway("verified-test-model", "KEY", limits(thinking_budget=0), Path(tmp) / "ledger.json", post=provider)
            gateway.handle(message(), "T1")
            self.assertEqual(provider.operations[-1][1]["generationConfig"]["thinkingConfig"], {"thinkingBudget": 0})

    def test_missing_model_preflight_never_sends_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            operations = []
            def provider(operation, payload):
                operations.append(operation)
                return 404, {"error": {"status": "NOT_FOUND"}}
            gateway = GeminiGateway("verified-test-model", "KEY", limits(), Path(tmp) / "ledger.json", post=provider)
            self.assertEqual(gateway.handle(message(), "T1")["origin"], "PROVIDER_PREFLIGHT")
            gateway.handle(message(), "T2")
            self.assertEqual(operations, ["countTokens"])
            self.assertEqual(gateway.totals()["model_calls"], 0)

    def test_provider_error_redacts_key_and_preserves_quota_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = "PRIVATE-TEST-KEY"
            body = {"error": {"status": "RESOURCE_EXHAUSTED", "message": "Quota for " + key,
                "details": [{"violations": [{"quotaId": "RequestsPerMinute", "quotaValue": "5"}]}, {"retryDelay": "12s"}]}}
            error = urllib.error.HTTPError("https://generativelanguage.googleapis.com", 429, "Quota", {}, io.BytesIO(json.dumps(body).encode()))
            gateway = GeminiGateway("verified-test-model", key, limits(), Path(tmp) / "ledger.json")
            with patch("benchmark.gemini_gateway.urllib.request.urlopen", side_effect=error):
                status, reply = gateway._post("generateContent", {})
            self.assertEqual(status, 429)
            self.assertNotIn(key, json.dumps(reply))
            self.assertEqual(reply["error"]["quota_violations"][0]["quotaId"], "RequestsPerMinute")

    def test_generation_pacing_is_applied_between_real_dispatches(self):
        with tempfile.TemporaryDirectory() as tmp:
            gateway = GeminiGateway("verified-test-model", "KEY", limits(min_model_interval=15), Path(tmp) / "ledger.json", post=FakeProvider())
            gateway.handle(message(), "T1")
            with patch("benchmark.gemini_gateway.time.sleep") as wait:
                gateway.handle(message(), "T2")
                wait.assert_called_once()
                self.assertGreater(wait.call_args.args[0], 0)
                self.assertLessEqual(wait.call_args.args[0], 15)

    def test_logged_transient_retry_recovers_without_resetting_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = FakeProvider()
            attempts = []
            def transient(operation, payload):
                if operation == "generateContent":
                    attempts.append(1)
                    if len(attempts) == 1:
                        return 503, {"error": {"status": "UNAVAILABLE"}}
                return provider(operation, payload)
            gateway = GeminiGateway("verified-test-model", "KEY", limits(provider_retries=1), Path(tmp) / "ledger.json", post=transient)
            with patch("benchmark.gemini_gateway.time.sleep"):
                self.assertEqual(gateway.handle(message(), "T1")["status_code"], 200)
            self.assertEqual(len(attempts), 2)
            self.assertEqual(gateway.totals()["model_calls"], 2)
            self.assertEqual(gateway.totals()["provider_recovered_calls"], 1)
            self.assertEqual(gateway.totals()["provider_unrecovered_error_calls"], 0)
            self.assertGreater(gateway.totals()["budget_tokens_committed"], 1000)

    def test_retry_does_not_bypass_generation_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = FakeProvider(failure=503)
            gateway = GeminiGateway("verified-test-model", "KEY", limits(provider_retries=2, max_model_calls=1), Path(tmp) / "ledger.json", post=provider)
            with patch("benchmark.gemini_gateway.time.sleep"):
                gateway.handle(message(), "T1")
            self.assertEqual(sum(op == "generateContent" for op, _ in provider.operations), 1)


if __name__ == "__main__":
    unittest.main()
