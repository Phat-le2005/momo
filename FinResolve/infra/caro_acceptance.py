"""Targeted HTTP acceptance for a disposable, internal-only CARO Compose project."""

import json
import os
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
from app.db.session import get_sessionmaker
from app.models import AgentTask, AnomalyObservation, CommerceSourceBinding, DemoSession
from sqlalchemy import select


def run() -> dict:
    if os.getenv("CARO_ACCEPTANCE_PROJECT") not in {
        "finresolve-caro-proof",
        "finresolve-caro-candidate",
        "finresolve-caro-integration",
        "finresolve-riec01-adaptive",
        "finresolve-prpe01-adaptive",
        "finresolve-uoi01-adaptive",
    }:
        raise SystemExit("requires the isolated CARO Compose project")
    fin = "http://api:8000/api/v1/experience"
    shop = "http://commerce-api:8100/api/v1/store"
    operator = os.environ["EXPERIENCE_OPERATOR_TOKEN"]
    alias = uuid4().hex[:12]
    with httpx.Client(timeout=15) as client:

        def request(method, url, headers=None, **kwargs):
            response = client.request(method, url, headers=headers, **kwargs)
            assert response.status_code < 300, (
                method,
                response.status_code,
                response.url.path,
            )
            return response.json()

        preview = request("POST", fin + "/bootstrap", json={})["session"]
        assert preview["workspace_role"] == "READ_ONLY_PREVIEW"
        assert (
            client.get(
                fin + "/caro/work", headers={"X-Demo-Session": preview["token"]}
            ).status_code
            == 403
        )
        operator_headers = {"X-Operator-Token": operator}
        with get_sessionmaker()() as db:
            existing_binding = db.scalar(
                select(CommerceSourceBinding)
                .where(CommerceSourceBinding.is_enabled.is_(True))
                .limit(1)
            )
            if existing_binding:
                existing_session = db.get(DemoSession, existing_binding.session_id)
                if existing_session and existing_session.is_active:
                    operator_headers["X-Demo-Session"] = existing_session.token
        controller = request(
            "POST", fin + "/bootstrap", headers=operator_headers, json={}
        )["session"]
        assert controller["workspace_role"] == "CONTROLLER"
        headers = {"X-Demo-Session": controller["token"]}
        sid = controller["session_id"]
        customer = request(
            "POST",
            shop + "/customers/session",
            json={"display_name": "Caro fixture", "phone": "0901234567"},
        )
        customer_headers = {"X-Customer-Token": customer["session_token"]}
        variants = request("GET", shop + "/products", customer_headers)
        variant = next(x["id"] for product in variants for x in product["variants"])
        request(
            "POST",
            shop + "/cart/items",
            customer_headers,
            json={"variant_id": variant, "quantity": 1},
        )
        order = request(
            "POST",
            shop + "/checkout",
            customer_headers,
            json={
                "recipient_name": "Caro fixture",
                "recipient_phone": "0901234567",
                "shipping_address": "Synthetic test address only",
                "payment_method": "LOCAL_MOCK",
                "idempotency_key": f"CARO-{alias}",
            },
        )["order"]
        pay = request(
            "POST",
            shop + "/orders/" + order["id"] + "/mock-pay",
            customer_headers,
            json={"outcome": "SUCCEEDED", "auto_sync_order": False},
        )["payment"]
        time.sleep(6)
        request("POST", fin + "/scan", headers)
        deadline = time.monotonic() + 55
        state = None
        receipt = None
        while time.monotonic() < deadline:
            latest = request("GET", shop + "/orders/" + order["id"], customer_headers)
            state = latest.get("order", latest)["status"]
            with get_sessionmaker()() as db:
                obs = db.scalar(
                    select(AnomalyObservation).where(
                        AnomalyObservation.affected_order_id == order["id"],
                        AnomalyObservation.session_id == sid,
                        AnomalyObservation.detector_code == "D01",
                    )
                )
                root = (
                    db.scalar(
                        select(AgentTask).where(
                            AgentTask.case_id == obs.linked_case_id,
                            AgentTask.role == "COORDINATOR",
                        )
                    )
                    if obs
                    else None
                )
                if root:
                    receipt = {
                        "root": root.id,
                        "version": root.adaptive_contract["version"],
                        "stop": (root.adaptive_receipt or {}).get("stop_reason"),
                        "reads": (root.adaptive_receipt or {}).get("resources"),
                        "canonical_refs": root.evidence_refs,
                        "verdict": obs.verification_verdict,
                    }
            if receipt and receipt["stop"] == "VERIFIED_RECOVERY":
                break
            time.sleep(2)

        fulfillment = None
        if state == "CONFIRMED" and os.getenv("CARO_TEST_MERCHANT_PASSWORD"):
            time.sleep(6)
            request("POST", fin + "/scan", headers)
            inbox = request("GET", fin + "/caro/work", headers)["items"]
            task = next(
                item
                for item in inbox
                if item["target_ref"] == order["id"] and item["kind"] == "FULFILLMENT"
            )
            assert (
                request(
                    "POST",
                    fin + f"/caro/work/{task['id']}/acknowledge",
                    headers,
                    json={"expected_version": task["version"]},
                )["state"]
                == "ACKNOWLEDGED"
            )
            task = next(
                item
                for item in request("GET", fin + "/caro/work", headers)["items"]
                if item["id"] == task["id"]
            )
            assert task["business_outcome"] not in {"VERIFIED_RECOVERY", "VERIFIED"}
            merchant = "http://commerce-api:8100/api/v1/merchant"
            merchant_auth = request(
                "POST",
                merchant + "/auth/login",
                json={
                    "username": "merchant_owner",
                    "password": os.environ["CARO_TEST_MERCHANT_PASSWORD"],
                },
            )
            mh = {"X-Merchant-Token": merchant_auth["merchant_token"]}
            for status in ("PROCESSING", "SHIPPED"):
                request(
                    "PATCH",
                    merchant + f"/orders/{order['id']}/status",
                    mh,
                    json={"status": status},
                )
            request("POST", fin + "/scan", headers)
            task = next(
                item
                for item in request("GET", fin + "/caro/work", headers)["items"]
                if item["id"] == task["id"]
            )
            assert (
                task["state"] == "DONE"
                and task["business_outcome"] == "VERIFIED_RECOVERY"
            )
            fulfillment = task["business_outcome"]

        at = datetime.now(UTC)
        start, end = at - timedelta(hours=1), at + timedelta(hours=1)
        base = {
            "batch_ref": f"BATCH-{alias}",
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "declared_complete": True,
        }
        header = "line_id,kind,reference,amount_minor,currency,occurred_at\n"
        payout = "PAYOUT-" + alias
        paid = pay["amount_vnd"]
        timestamp = at.isoformat()
        report = {
            **base,
            "statement_ref": f"PROVIDER-{alias}",
            "source_kind": "SYNTHETIC_FIXTURE",
            "csv_text": header
            + f"sale,PAYMENT,{pay['id']},{paid},VND,{timestamp}\n"
            + f"fee,FEE,{payout},-1000,VND,{timestamp}\npayout,PAYOUT,{payout},{paid - 1000},VND,{timestamp}\n",
        }
        imported = request("POST", fin + "/caro/settlements", headers, json=report)
        assert (
            imported["trust"] == "SYNTHETIC"
            and imported["comparison"]["status"] == "UNKNOWN"
        )
        assert (
            request("POST", fin + "/caro/settlements", headers, json=report)["ref"]
            == imported["ref"]
        )
        assert (
            client.post(
                fin + "/caro/settlements",
                headers={"X-Demo-Session": preview["token"]},
                json=report,
            ).status_code
            == 403
        )
        bank = {
            **base,
            "statement_ref": f"BANK-{alias}",
            "source_kind": "MERCHANT_IMPORTED_BANK_STATEMENT",
            "csv_text": header
            + f"credit,BANK_CREDIT,{payout},{paid - 1200},VND,{timestamp}\n",
        }
        difference = request("POST", fin + "/caro/settlements", headers, json=bank)
        assert difference["comparison"]["status"] == "DISCREPANCY", difference[
            "comparison"
        ]
        assert difference["comparison"]["bank_delta_minor"] == -200
        work_id = difference["work_id"]
        work = request("GET", fin + "/caro/work", headers)["items"]
        row = next(item for item in work if item["id"] == work_id)
        assert row["business_outcome"] is None
        for _ in range(2):
            ack = request(
                "POST",
                fin + f"/caro/work/{work_id}/acknowledge",
                headers,
                json={"expected_version": row["version"]},
            )
            assert (
                ack["state"] == "ACKNOWLEDGED" and ack["version"] == row["version"] + 1
            )
        corrected = {
            **bank,
            "statement_ref": f"BANK-V2-{alias}",
            "replaces": bank["statement_ref"],
            "csv_text": header
            + f"credit,BANK_CREDIT,{payout},{paid - 1000},VND,{timestamp}\n",
        }
        matched = request("POST", fin + "/caro/settlements", headers, json=corrected)
        assert matched["comparison"]["status"] == "MATCHED_WITHIN_IMPORTED_SCOPE", (
            matched["comparison"]
        )
        row = next(
            item
            for item in request("GET", fin + "/caro/work", headers)["items"]
            if item["id"] == work_id
        )
        assert row["state"] == "DONE" and row["business_outcome"] is None

        request(
            "POST",
            shop + "/cart/items",
            customer_headers,
            json={"variant_id": variant, "quantity": 1},
        )
        lookalike = request(
            "POST",
            shop + "/checkout",
            customer_headers,
            json={
                "recipient_name": "Caro fixture",
                "recipient_phone": "0901234567",
                "shipping_address": "Synthetic test address only",
                "payment_method": "LOCAL_MOCK",
                "idempotency_key": f"CARO-LOOKALIKE-{alias}",
            },
        )["order"]
        complaint_url = shop + f"/orders/{lookalike['id']}/complaints"
        complaint = request(
            "POST",
            complaint_url,
            customer_headers,
            json={"description": "Synthetic complaint with two possible payments"},
        )
        request("POST", fin + "/scan", headers)
        work = request("GET", fin + "/caro/work?limit=100", headers)["items"]
        needed = next(item for item in work if item["target_ref"] == complaint["id"])
        assert needed["state"] == "OPEN" and needed["kind"] == "REQUEST_INFORMATION"
        request(
            "POST",
            complaint_url + f"/{complaint['id']}/transaction-reference",
            customer_headers,
            json={"reference": pay["id"]},
        )
        request("POST", fin + "/scan", headers)
        work = request("GET", fin + "/caro/work?limit=100", headers)["items"]
        assert (
            next(item for item in work if item["id"] == needed["id"])["state"] == "DONE"
        )
        with get_sessionmaker()() as db:
            exact = next(
                obs
                for obs in db.scalars(
                    select(AnomalyObservation).where(
                        AnomalyObservation.session_id == sid,
                        AnomalyObservation.anomaly_type == "COMMERCE_COMPLAINT",
                        AnomalyObservation.affected_payment_id == pay["id"],
                    )
                )
                if obs.affected_entities_json.get("complaint_id") == complaint["id"]
            )
            assert exact.affected_order_id == order["id"]
        return {
            "order_state": state,
            "runtime": receipt,
            "work_state": row["state"],
            "fulfillment": fulfillment,
            "complaint_identity": "ASK_INFORMATION_THEN_EXACT",
            "comparison": difference["comparison"],
            "correction": matched["comparison"],
            "health": request("GET", fin + "/caro/health", headers),
        }


if __name__ == "__main__":
    result = run()
    print(json.dumps(result, sort_keys=True))
    assert result["order_state"] == "CONFIRMED"
    assert result["runtime"] and result["runtime"]["version"] == 4
    assert result["runtime"]["stop"] == "VERIFIED_RECOVERY"
    assert len(result["runtime"]["canonical_refs"]) == 3
    assert result["runtime"]["reads"]["generate_attempts"] == 0
