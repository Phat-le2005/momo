"""Evaluator-owned, budgeted Gemini transport. No gold enters model requests.

The worker has no key or network. It forwards the app adapter's typed JSON HTTP
request; this transport counts tokens and reserves the run budget before sending.
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
import random
import time
from datetime import datetime, timezone
from pathlib import Path

from .common import digest, read, utc


class GeminiGateway:
    def __init__(self, model, api_key, limits, ledger_path, timeout=30, post=None):
        self.model = model.removeprefix("models/")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", self.model):
            raise ValueError("Invalid Gemini model identifier")
        if post is None:
            raise ValueError("Standalone Gemini requires an injected offline transport")
        self._key = api_key
        self.limits = limits
        self.path = Path(ledger_path)
        self.timeout = timeout
        self._post_override = post
        if any(not math.isfinite(limits[k]) or limits[k] <= 0 for k in ["max_model_calls", "max_tokens", "max_cost", "max_output_tokens", "input_usd_per_million", "output_usd_per_million"]):
            raise ValueError("Gemini execution requires positive call/token/cost/output limits and pricing")
        if not math.isfinite(limits.get("min_model_interval", 0)) or limits.get("min_model_interval", 0) < 0:
            raise ValueError("Model pacing interval must be finite and nonnegative")
        identity = digest({"model": self.model, "limits": limits})
        self.ledger = read(self.path) if self.path.exists() else {"version": "gemini-transport-v1", "configuration_hash": identity, "model": self.model, "calls": [], "metadata_requests": [], "denials": [], "halted": None}
        if self.ledger["configuration_hash"] != identity:
            raise ValueError("Provider budget resume configuration mismatch")
        self._save()

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def _post(self, operation, payload):
        status, response = self._post_override(operation, payload)
        if status == 200:
            return status, response
        error = response.get("error", {})
        details = error.get("details", [])
        violations = error.get("quota_violations", []) + [
            item for part in details for item in part.get("violations", [])
        ]
        safe_error = {
            "code": status,
            "status": error.get("status", "PROVIDER_ERROR"),
            "quota_violations": [
                {k: item[k] for k in ("quotaMetric", "quotaId", "quotaValue") if k in item}
                for item in violations
            ],
            "retry_delays": error.get("retry_delays", []) + [
                part["retryDelay"] for part in details if "retryDelay" in part
            ],
            "reasons": error.get("reasons", []) + [part["reason"] for part in details if "reason" in part],
            "message": str(error.get("message", "Provider request failed"))[:1200],
            "error_type": error.get("error_type"),
        }
        if self._key:
            # Replace in every string before handing the error to reporting or retry logic.
            def redact(value):
                if isinstance(value, str):
                    return value.replace(self._key, "[REDACTED]")
                if isinstance(value, list):
                    return [redact(item) for item in value]
                if isinstance(value, dict):
                    return {name: redact(item) for name, item in value.items()}
                return value
            safe_error = redact(safe_error)
        return status, {"error": safe_error}

    def totals(self, trial_id=None):
        calls = [c for c in self.ledger["calls"] if trial_id is None or c["trial_id"] == trial_id]
        return {"model_calls": len(calls), "provider_responses": sum(c.get("http_status") == 200 for c in calls),
            "tokens": sum(c.get("total_tokens", 0) or 0 for c in calls),
            "usage_unknown_calls": sum(c.get("total_tokens") is None for c in calls),
            "budget_tokens_committed": sum(c["charge_tokens"] for c in calls),
            "budget_cost_committed_usd": sum(c["charge_cost_usd"] for c in calls),
            "cost_usd": sum(c.get("estimated_cost_usd", 0) or 0 for c in calls) if all(c.get("estimated_cost_usd") is not None for c in calls) else None,
            "provider_error_calls": sum(c.get("http_status") not in (None, 200) for c in calls),
            "provider_recovered_calls": sum(bool(c.get("recovered_by_request_number")) for c in calls),
            "provider_unrecovered_error_calls": sum(c.get("http_status") not in (None, 200) and not c.get("recovered_by_request_number") for c in calls),
            "metadata_requests": sum(trial_id is None or m["trial_id"] == trial_id for m in self.ledger["metadata_requests"]),
            "budget_denials": sum(trial_id is None or d["trial_id"] == trial_id for d in self.ledger["denials"]),
            "billing_cost_usd": None, "cost_basis": "usageMetadata at configured paid rates; invoice/free-tier status unverified"}

    def _deny(self, reason, trial_id, status=429):
        self.ledger["denials"].append({"trial_id": trial_id, "reason": reason, "at": utc()})
        self._save()
        return {"status_code": status, "origin": "BUDGET_GUARD", "body": {"error": {"code": status, "status": reason, "message": reason}}}

    def handle(self, message, trial_id, _attempt=0):
        expected = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        if message.get("url") != expected or message.get("method") != "POST":
            return self._deny("MODEL_ENDPOINT_FORBIDDEN", trial_id, 403)
        payload = copy.deepcopy(message.get("payload", {}))
        if not isinstance(payload, dict) or set(payload) - {"systemInstruction", "contents", "generationConfig"}:
            return self._deny("MODEL_REQUEST_FIELDS_FORBIDDEN", trial_id, 400)
        for content in [payload.get("systemInstruction", {}), *payload.get("contents", [])]:
            if not isinstance(content, dict) or any(set(part) != {"text"} or not isinstance(part["text"], str) for part in content.get("parts", [])):
                return self._deny("TEXT_ONLY_MODEL_PROFILE", trial_id, 400)
        if len(json.dumps(payload).encode()) > 1_000_000:
            return self._deny("MODEL_PAYLOAD_LIMIT", trial_id, 400)
        config = payload.setdefault("generationConfig", {})
        if not isinstance(config, dict):
            return self._deny("GENERATION_CONFIG_FORBIDDEN", trial_id, 400)
        if set(config) - {"temperature", "responseMimeType", "maxOutputTokens", "candidateCount", "thinkingConfig"}:
            return self._deny("GENERATION_CONFIG_FORBIDDEN", trial_id, 400)
        config.update(maxOutputTokens=self.limits["max_output_tokens"], candidateCount=1, responseMimeType="application/json")
        if self.limits.get("thinking_budget") is not None:
            budget = self.limits["thinking_budget"]
            if type(budget) is not int or not 0 <= budget <= self.limits["max_output_tokens"]:
                return self._deny("INVALID_THINKING_BUDGET", trial_id, 400)
            config["thinkingConfig"] = {"thinkingBudget": budget}
        elif self.limits.get("thinking_level"):
            config["thinkingConfig"] = {"thinkingLevel": self.limits["thinking_level"].upper()}
        if self.ledger["halted"]:
            return self._deny(self.ledger["halted"], trial_id)
        totals = self.totals()
        if totals["model_calls"] >= self.limits["max_model_calls"]:
            self.ledger["halted"] = "MODEL_CALL_BUDGET_EXHAUSTED"
            return self._deny(self.ledger["halted"], trial_id)
        # Count the exact complete request before dispatch. No tools, media,
        # caching or multiple candidates can introduce an unreserved charge.
        status, counted = self._post("countTokens", {"generateContentRequest": {"model": "models/" + self.model, **payload}})
        self.ledger["metadata_requests"].append({"trial_id": trial_id, "operation": "countTokens", "http_status": status, "at": utc()})
        count = counted.get("totalTokens")
        if status != 200 or type(count) is not int or count <= 0:
            self.ledger["halted"] = "PROVIDER_TOKEN_PREFLIGHT_FAILED"
            self._save()
            return {"status_code": status if status != 200 else 502, "origin": "PROVIDER_PREFLIGHT", "body": counted if status != 200 else {"error": {"status": "INVALID_TOKEN_COUNT"}}}
        reserved_input = count + 128  # Conservative token-count/header margin.
        reserve = reserved_input + self.limits["max_output_tokens"]
        reserved_cost = (reserved_input * self.limits["input_usd_per_million"] + self.limits["max_output_tokens"] * self.limits["output_usd_per_million"]) / 1_000_000
        if totals["budget_tokens_committed"] + reserve > self.limits["max_tokens"] or totals["budget_cost_committed_usd"] + reserved_cost > self.limits["max_cost"]:
            self.ledger["halted"] = "MODEL_TOKEN_OR_COST_BUDGET_EXHAUSTED"
            return self._deny(self.ledger["halted"], trial_id)
        if self.ledger["calls"]:
            last = datetime.fromisoformat(self.ledger["calls"][-1]["started_at"])
            elapsed = (datetime.now(timezone.utc) - last).total_seconds()
            delay = max(0, self.limits.get("min_model_interval", 0) - elapsed)
            if delay:
                time.sleep(delay)
        call = {"trial_id": trial_id, "request_number": len(self.ledger["calls"]) + 1, "started_at": utc(),
            "transport_attempt": _attempt + 1,
            "payload_sha256": digest(payload), "counted_input_tokens": count, "max_output_tokens": self.limits["max_output_tokens"],
            "reserved_tokens": reserve, "reserved_cost_usd": reserved_cost, "charge_tokens": reserve, "charge_cost_usd": reserved_cost,
            "total_tokens": None, "estimated_cost_usd": None, "state": "RESERVED_OUTCOME_UNKNOWN"}
        self.ledger["calls"].append(call)
        self._save()  # Reservation is durable BEFORE the potentially paid call.
        started = time.perf_counter()
        status, body = self._post("generateContent", payload)
        call.update(http_status=status, finished_at=utc(), latency_ms=(time.perf_counter() - started) * 1000)
        usage = body.get("usageMetadata") or {}
        prompt, total = usage.get("promptTokenCount"), usage.get("totalTokenCount")
        if status == 200 and type(prompt) is int and type(total) is int and 0 <= prompt <= total:
            cost = (prompt * self.limits["input_usd_per_million"] + (total - prompt) * self.limits["output_usd_per_million"]) / 1_000_000
            call.update(state="USAGE_MEASURED", prompt_tokens=prompt, output_and_thought_tokens=total - prompt,
                candidates_tokens=usage.get("candidatesTokenCount"), thoughts_tokens=usage.get("thoughtsTokenCount"),
                total_tokens=total, estimated_cost_usd=cost, charge_tokens=total, charge_cost_usd=cost,
                model_version=body.get("modelVersion"), finish_reasons=[c.get("finishReason") for c in body.get("candidates", [])])
            if total > reserve or cost > reserved_cost + 1e-9:
                self.ledger["halted"] = "PROVIDER_EXCEEDED_RESERVATION_STOPPED"
                call["reservation_exceeded"] = True
        else:
            call["state"] = "USAGE_UNKNOWN_RESERVATION_RETAINED"
            call["provider_status"] = body.get("error", {}).get("status")
            call["error_type"] = body.get("error", {}).get("error_type")
            call["provider_error_sanitized"] = body.get("error")
        if status != 200:
            self.ledger["halted"] = "PROVIDER_ERROR_STOPPED"
        self._save()
        if status in (429, 503) and _attempt < self.limits.get("provider_retries", 0):
            error = body.get("error", {})
            violations = error.get("quota_violations") or []
            unavailable_quota = any(
                str(v.get("quotaValue")) == "0" or "day" in str(v.get("quotaId", "")).lower()
                for v in violations
            )
            if not unavailable_quota:
                delay = self.limits.get("retry_base_seconds", 10) * (2 ** _attempt)
                for value in error.get("retry_delays", []):
                    try:
                        delay = max(delay, float(str(value).removesuffix("s")))
                    except ValueError:
                        pass
                delay += random.uniform(0, .25)
                if math.isfinite(delay) and 0 <= delay <= self.limits.get("max_retry_wait_seconds", 60):
                    call["retry_scheduled_seconds"] = delay
                    self.ledger["halted"] = None
                    self._save()
                    time.sleep(delay)
                    response = self.handle(message, trial_id, _attempt + 1)
                    if response["status_code"] == 200:
                        call["recovered_by_request_number"] = self.ledger["calls"][-1]["request_number"]
                        self._save()
                    return response
        return {"status_code": status, "origin": "PROVIDER", "body": body}
