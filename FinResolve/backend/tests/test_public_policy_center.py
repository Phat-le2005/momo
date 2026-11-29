"""Public research views, immutable candidate data and trace boundaries."""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.knowledge.policy_lookup import PolicyContext, PolicyLookupArgs, lookup_policy
from app.knowledge.policy_registry import DATA, get_registry
from app.knowledge.policy_trace import incident_policy_trace
from app.knowledge.public_policy import get_public_catalog, load_public_catalog
from app.models.cases import CaseEvent

PUBLIC = "/api/v1/public"


def test_public_catalog_search_and_pinned_history(client: TestClient) -> None:
    response = client.get(f"{PUBLIC}/policies/meta")
    assert response.status_code == 200
    meta = response.json()
    assert (meta["active"]["records"], meta["active"]["sources"]) == (60, 40)
    assert (meta["candidate"]["records"], meta["candidate"]["sources"]) == (72, 44)
    assert meta["candidate_changes"] == 15
    assert meta["active"]["owner_approved"] == meta["candidate"]["owner_approved"] == 0
    assert meta["active"]["revision"] == get_registry().revision
    assert response.headers["cache-control"] == "public, max-age=60"
    assert (
        client.get(
            f"{PUBLIC}/policies/meta", headers={"If-None-Match": response.headers["etag"]}
        ).status_code
        == 304
    )

    def search(query: str) -> list[str]:
        result = client.get(f"{PUBLIC}/policies", params={"q": query, "pack": "MOMO"})
        assert result.status_code == 200
        return [row["ref"] for row in result.json()["items"]]

    assert search("hoàn tiền thẻ ATM") == search("hoan tien the ATM")
    assert any("ATM" in ref for ref in search("hoàn tiền thẻ ATM"))
    assert client.get(f"{PUBLIC}/policies", params={"q": "x" * 161}).status_code == 422
    assert client.get(f"{PUBLIC}/policies?page=0").status_code == 422
    assert client.get(f"{PUBLIC}/policies?merchant_id=private").status_code == 422
    assert client.get(f"{PUBLIC}/policies?page_size=51").status_code == 422

    candidate = f"{PUBLIC}/policies/MOMO-REFUND-AUTO/versions/research-2026-11-29-r2"
    assert client.get(candidate).status_code == 404
    record = client.get(candidate, params={"revision": meta["candidate"]["revision"]}).json()
    assert record["snapshot"] == "candidate"
    assert {source["source_id"] for source in record["sources"]} == {"M03", "M08"}
    old = record["history"][0]
    assert old["snapshot"] == "active"
    assert old["review_status"] == "CORRECTION_REQUIRED"
    before = client.get(
        f"{PUBLIC}/policies/{old['policy_id']}/versions/{old['version']}",
        params={"revision": old["revision"]},
    ).json()
    assert before["finresolve_guidance"] is None
    assert before["parameters"] == {}
    assert client.get(candidate, params={"revision": "0" * 64}).status_code == 404


def test_public_sources_conflict_and_fixture_envelopes(client: TestClient) -> None:
    catalog = get_public_catalog()
    for view in ("active", "candidate"):
        for row in catalog.records(view):
            payload = catalog.row(view, row, detail=True)
            assert payload["sources"]
            for source in payload["sources"]:
                assert source["locator"]
                url = source["url"]
                assert url is None or url.startswith("https://")
                assert url is None or source["issuer"] not in {"FINRESOLVE", "FINSHOP_DEMO"}
            assert "merchant_id" not in payload
            assert payload["scope"] is None or "binding_selector" not in payload["scope"]
    legal = client.get(f"{PUBLIC}/policy-sources/L01").json()
    assert legal["source_type"] == "LAW_METADATA" and legal["policies"] == []
    assert client.get(f"{PUBLIC}/policy-sources/V03").json()["url"] is None
    assert client.get(f"{PUBLIC}/policy-sources/Z99").status_code == 404

    expected = {
        "momo-pending": "WAIT_OBSERVATION",
        "momo-capture": "WAIT_CAPTURE_EVIDENCE",
        "return-v1": "WITHIN_SYNTHETIC_WINDOW",
        "return-v2": "REVIEW_SYNTHETIC_WINDOW",
        "lazada-conflict": "REVIEW_CONFLICT",
    }
    for scenario, recommendation in expected.items():
        response = client.get(f"{PUBLIC}/policy-playground/{scenario}")
        assert response.status_code == 200
        result = response.json()
        assert result["simulated"] and result["revision"] == catalog.active.revision
        assert result["recommendation"] == recommendation
        assert "binding_selector" not in result["input"]
    lazada = client.get(f"{PUBLIC}/policies/MOMO-LAZADA-24/versions/research-2026-11-29").json()
    assert {item["policy_id"] for item in lazada["comparison"]} == {
        "MOMO-LAZADA-24",
        "MOMO-LAZADA-48",
    }
    fixture = client.get(f"{PUBLIC}/policies/FINSHOP-DEMO-RETURN/versions/1.0").json()
    assert fixture["sources"][0]["url"] is None and fixture["history"][0]["version"] == "2.0"
    assert fixture["temporal"]["effective_to_exclusive"] == "2026-11-20"
    assert client.get(f"{PUBLIC}/policy-playground/custom").status_code == 404
    assert client.post(f"{PUBLIC}/policies").status_code == 405
    for private in ("/cases", "/experience/incidents/PRIVATE", "/agent-console/runs"):
        response = client.get("/api/v1" + private)
        assert response.status_code in {401, 403}
        assert "public" not in response.headers.get("cache-control", "")


@pytest.mark.parametrize("tamper", ["record", "digest", "law", "url", "operator"])
def test_invalid_candidate_cannot_become_public_or_change_active(
    tmp_path: Path,
    tamper: str,
) -> None:
    shutil.copytree(DATA, tmp_path / "data")
    directory = tmp_path / "data"
    if tamper in {"record", "law"}:
        path = directory / "candidate_seed.jsonl"
        key = "title_vi" if tamper == "record" else "source_ids"
        value = "Changed" if tamper == "record" else ["L01"]
    elif tamper == "url":
        path = directory / "candidate_manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["sources"][0]["url"] = "https://www.momo.vn@foreign.invalid/path"
        path.write_text(json.dumps(manifest), encoding="utf-8")
    else:
        path = directory / "record_reviews.jsonl"
        key = "record_sha256" if tamper == "digest" else "formal_owner_approval"
        value = "0" * 64 if tamper == "digest" else "ACCEPTED_ADVISORY"
    if tamper != "url":
        rows = path.read_text(encoding="utf-8").splitlines()
        row = json.loads(rows[0])
        row[key] = value
        rows[0] = json.dumps(row)
        path.write_text("\n".join(rows), encoding="utf-8")
    active = get_registry()
    with pytest.raises(ValueError):
        load_public_catalog(directory, active)
    assert get_registry() is active


def test_signature_false_and_uncertain_method_do_not_establish_scope() -> None:
    result = lookup_policy(
        PolicyContext(
            operation="PAYMENT_VERIFY",
            payment_provider="VNPAY",
            product="PAY_2_1_0",
            facts={"signature_valid": False, "identity_match": True, "amount_match": True},
        ),
        PolicyLookupArgs(query="IPN chữ ký", top_k=5),
    )
    ipn = next(row for row in result.hits if row.policy_id == "VNPAY-IPN-RETURN")
    assert ipn.lane != "APPLICABLE" and "signature_valid" in ipn.missing_context


def test_incident_policy_trace_keeps_epoch_case_and_run() -> None:
    from app.knowledge.policy_demo import run_policy_demo

    lookup = run_policy_demo("lazada-conflict").model_dump(mode="json")
    first, second = [hit["ref"] for hit in lookup["hits"][:2]]

    def event(kind: str, payload: dict, *, session: str = "s1", case: str = "c1") -> CaseEvent:
        return CaseEvent(type=kind, session_id=session, case_id=case, payload_json=payload)

    plan = {"run_id": "current", "world_epoch": 2, "cited_policy_refs": [first, "FAKE"]}
    read = {
        "run_id": "current",
        "world_epoch": 2,
        "status": "OK",
        "tool_name": "get_policy",
        "policy_lookup": lookup,
    }
    foreign = {"run_id": "current", "world_epoch": 2, "cited_policy_refs": [second]}
    rows = [
        event("AI_PLAN_GENERATED", foreign, session="s2"),
        event("AI_PLAN_GENERATED", foreign, case="c2"),
        event("AI_PLAN_GENERATED", foreign | {"world_epoch": 1}),
        event("AI_PLAN_GENERATED", plan),
        event("TOOL_READ_COMPLETED", read | {"run_id": "older"}),
        event("TOOL_READ_COMPLETED", read),
    ]
    result = incident_policy_trace(rows, session_id="s1", case_id="c1", epoch=2)
    assert result and result["cited"] == [first]
    assert result["lookup"]["revision"] == get_registry().revision
    assert incident_policy_trace(rows[:-1], session_id="s1", case_id="c1", epoch=2) is None
