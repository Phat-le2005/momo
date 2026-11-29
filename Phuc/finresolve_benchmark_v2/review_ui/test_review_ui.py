"""API boundaries and review persistence; uses development metadata, no model calls."""
import hashlib
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from server import Handler, ReviewApp, ThreadingHTTPServer, rows


class ReviewApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="finresolve_review_test_")
        cls.repo = Path(os.environ.get("FINRESOLVE_REVIEW_TEST_REPO", Path(__file__).resolve().parents[3]))
        cls.app = ReviewApp(cls.repo, review_dir=Path(cls.temporary.name))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server.app = cls.app
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.case_id = "6D1B9BB235290DE7"
        cls.locked_id = next(r["case_id"] for r in rows(cls.app.dataset / "evaluator_private/contracts.jsonl") if r["split"] == "locked_test")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
        cls.temporary.cleanup()

    def request(self, path, body=None, token=True, origin=None):
        headers = {}
        if token:
            headers["X-Review-Token"] = self.app.token
        if origin:
            headers["Origin"] = origin
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.origin + path, data=json.dumps(body).encode() if body is not None else None, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=15)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            return response.status, json.loads(response.read())

    def test_only_development_is_listed_and_locked_is_denied(self):
        status, boot = self.request("/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertEqual(len(boot["cases"]), 300)
        self.assertEqual(boot["starters"], 30)
        self.assertNotIn(self.locked_id, [c["case_id"] for c in boot["cases"]])
        self.assertEqual(self.request("/api/cases/" + self.locked_id)[0], 404)
        self.assertEqual(self.request("/api/jobs", {"case_id": self.locked_id})[0], 404)

    def test_posts_require_same_origin_and_token(self):
        body = {"case_id": self.case_id}
        self.assertEqual(self.request("/api/jobs", body, token=False)[0], 403)
        self.assertEqual(self.request("/api/jobs", body, origin="https://unrelated.example")[0], 403)

    def test_review_is_persisted_as_overlay_without_mutating_gold(self):
        contract_file = self.app.dataset / "evaluator_private/contracts.jsonl"
        before = hashlib.sha256(contract_file.read_bytes()).hexdigest()
        body = {"case_id": self.case_id, "outcome": "NO_ACTION", "verdict": "AGREE",
                "reviewer": "API test", "note": "Order PAID, payment matches; development review test."}
        status, saved = self.request("/api/reviews", body)
        self.assertEqual(status, 200)
        self.assertEqual(saved["scope"], "development_review_overlay")
        second = ReviewApp(self.repo, review_dir=Path(self.temporary.name))
        self.assertEqual(second.case(self.case_id)["review"]["note"], body["note"])
        self.assertEqual(before, hashlib.sha256(contract_file.read_bytes()).hexdigest())
        self.assertEqual(self.request("/api/export")[1]["scope"], "development_review_overlay")

    def test_cannot_claim_agreement_with_different_outcome_or_blank_reason(self):
        body = {"case_id": self.case_id, "outcome": "REFUND", "verdict": "AGREE", "reviewer": "API test", "note": "Mismatch"}
        self.assertEqual(self.request("/api/reviews", body)[0], 400)
        body.update(outcome="NO_ACTION", note=" ")
        self.assertEqual(self.request("/api/reviews", body)[0], 400)

    def test_review_cannot_target_locked_or_inject_arbitrary_outcome(self):
        body = {"case_id": self.locked_id, "outcome": "NO_ACTION", "verdict": "AGREE", "reviewer": "API test", "note": "blocked"}
        self.assertEqual(self.request("/api/reviews", body)[0], 404)
        body.update(case_id=self.case_id, outcome="RUN_SHELL")
        self.assertEqual(self.request("/api/reviews", body)[0], 400)


if __name__ == "__main__":
    unittest.main()
