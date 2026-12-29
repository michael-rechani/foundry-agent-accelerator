import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from verify_private import SAMPLE_PROMPT, CheckError, PrivateClient, main, verify, verify_signed_out


class FakeClient:
    def __init__(self, *, receipt=True, conflict=True, persisted=True, specialists=True, receipt_count=1):
        self.calls = []
        self.review_bodies = []
        self.receipt = receipt
        self.receipt_count = receipt_count
        self.conflict = conflict
        self.persisted = persisted
        self.specialists = specialists
        self.etag = "one"
        self.body = None
        self.deleted = False

    def call(self, method, path, body=None, etag=None, expected=200):
        self.calls.append((method, path))
        if path == "/api/config":
            return {"mode": "private", "history_enabled": True, "default_agent": "customer-support-escalation",
                    "agents": [{"id": "customer-support-escalation", "agent": "customer-support-escalation",
                                "tools": {"inspect": "specialist"} if self.specialists else {}}]}
        if path == "/api/health/dependencies":
            return {"status": "ready", "foundry": "ready", "cosmos": "ready"}
        if path == "/api/reviews":
            self.review_bodies.append(body)
            return {"status": "completed", "text": "Synthetic answer", "agent": "customer-support-escalation", "receipts": [
                {"tool": "inspect", "agent": "specialist", "verified": True, "call_id": str(number), "output": "Finding"}
                for number in range(self.receipt_count)
            ] if self.receipt else []}
        if method == "POST":
            self.body = body
            return {"id": "11111111-1111-4111-8111-111111111111", "_etag": self.etag}
        if method == "GET" and self.deleted:
            if expected != 404:
                raise CheckError("Unexpected missing record")
            return {}
        if method == "GET":
            return {**self.body, "_etag": self.etag, **({} if self.persisted else {"turns": []})}
        if method == "PUT" and expected == 409:
            if not self.conflict:
                raise CheckError("Stale update was accepted")
            return {}
        if method == "PUT":
            self.etag = "two"
            return {"_etag": self.etag}
        if method == "DELETE":
            self.deleted = True
            return {"deleted": True}
        raise AssertionError("Unexpected test request")


class PrivateVerificationTests(unittest.TestCase):
    def test_default_checks_do_not_generate_or_write(self):
        client = FakeClient()
        self.assertEqual(verify(client), ["private_configuration", "cached_dependencies"])
        self.assertEqual(len(client.calls), 2)

    def test_opt_in_executes_once_and_cleans_up_with_conflict_check(self):
        client = FakeClient()
        checks = verify(client, check_storage=True, run_agent=True)
        self.assertTrue(client.deleted)
        self.assertEqual(client.review_bodies, [{"agent_id": "customer-support-escalation", "input": SAMPLE_PROMPT}])
        self.assertIn("agent_and_specialist_receipt", checks)
        self.assertIn("synthetic_record_deleted", checks)

    def test_nonempty_answer_without_a_verified_receipt_fails(self):
        client = FakeClient(receipt=False)
        with self.assertRaisesRegex(CheckError, "verified specialist"):
            verify(client, run_agent=True)
        self.assertIsNone(client.body)

    def test_a_second_specialist_receipt_fails_the_single_review_prompt(self):
        with self.assertRaisesRegex(CheckError, "one verified specialist"):
            verify(FakeClient(receipt_count=2), run_agent=True)

    def test_plain_agent_does_not_claim_specialist_verification(self):
        checks = verify(FakeClient(receipt=False, specialists=False), run_agent=True)
        self.assertIn("agent_execution", checks)
        self.assertNotIn("agent_and_specialist_receipt", checks)

    def test_cli_reports_checks_without_response_content(self):
        client = FakeClient(receipt=False, specialists=False)
        output = io.StringIO()
        with patch("verify_private.PrivateClient", return_value=client), redirect_stdout(output):
            code = main(["--base-url", "https://lab.example.invalid", "--run-agent"])
        self.assertEqual(code, 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["status"], "passed")
        self.assertIn("agent_execution", report["checks"])
        self.assertFalse(report["model_quality_verified"])
        self.assertNotIn("Synthetic answer", output.getvalue())

    def test_storage_failure_still_deletes_only_the_created_record(self):
        for client in (FakeClient(conflict=False), FakeClient(persisted=False)):
            with self.assertRaises(CheckError):
                verify(client, check_storage=True)
            self.assertTrue(client.deleted)
            self.assertEqual(sum(method == "POST" for method, _ in client.calls), 1)

    def test_requires_private_https_or_the_explicit_runtime_context(self):
        for url in ("http://lab.example.invalid", "https://user:secret@lab.example.invalid", "https://lab.example.invalid/api/config"):
            with self.assertRaises(CheckError):
                PrivateClient(url)
        with patch.dict("os.environ", {}, clear=True), self.assertRaises(CheckError):
            PrivateClient(loopback=True)

    def test_loopback_client_attaches_synthetic_easyauth_headers_only_when_entra_enabled(self):
        from entra_auth import parse_easyauth_headers

        with patch.dict(
            "os.environ",
            {"WORKBENCH_MODE": "private", "WORKBENCH_ALLOWED_HOSTS": "lab.example.invalid", "WORKBENCH_ENTRA_AUTH_ENABLED": "true"},
            clear=True,
        ):
            loopback_client = PrivateClient(loopback=True)
            https_client = PrivateClient("https://lab.example.invalid")

        parsed = parse_easyauth_headers({k.lower(): v for k, v in loopback_client.extra_headers.items()})
        self.assertFalse(parsed.malformed)
        self.assertIsNotNone(parsed.principal)
        self.assertEqual(parsed.principal.principal_name, "verify-private@loopback.invalid")
        self.assertEqual(https_client.extra_headers, {})

        with patch.dict(
            "os.environ",
            {"WORKBENCH_MODE": "private", "WORKBENCH_ALLOWED_HOSTS": "lab.example.invalid", "WORKBENCH_ENTRA_AUTH_ENABLED": "false"},
            clear=True,
        ):
            non_entra_client = PrivateClient(loopback=True)
        self.assertEqual(non_entra_client.extra_headers, {})


if __name__ == "__main__":
    unittest.main()


class SignedOutClient:
    def __init__(self, status, location=None, health="ready"):
        self.status, self.location, self.health = status, location, health
        self.calls = []

    def call(self, method, path, body=None, etag=None, expected=200):
        self.calls.append((method, path))
        if path != "/healthz":
            raise AssertionError("A signed-out check must not read Lab data")
        return {"status": self.health, "mode": "private"}

    def probe(self, path):
        self.calls.append(("PROBE", path))
        return self.status, self.location


class SignedOutVerificationTests(unittest.TestCase):
    def test_a_redirect_to_sign_in_or_a_401_passes(self):
        for status, location in ((302, "/.auth/login/aad?post_login_redirect_uri=%2Fapi%2Fconfig"),
                                 (302, "https://login.microsoftonline.com/tenant/oauth2/v2.0/authorize"), (401, None)):
            client = SignedOutClient(status, location)
            self.assertEqual(verify_signed_out(client), ["healthz", "sign_in_required"])
            self.assertEqual(client.calls, [("GET", "/healthz"), ("PROBE", "/api/config")])

    def test_an_api_that_answers_without_sign_in_fails(self):
        for status, location in ((200, None), (302, "https://example.com/elsewhere"), (403, None)):
            with self.assertRaisesRegex(CheckError, "without sign-in"):
                verify_signed_out(SignedOutClient(status, location))

    def test_an_unready_lab_fails_before_the_sign_in_probe(self):
        client = SignedOutClient(302, "/.auth/login/aad", health="starting")
        with self.assertRaisesRegex(CheckError, "not ready"):
            verify_signed_out(client)
        self.assertEqual(client.calls, [("GET", "/healthz")])

    def test_signed_out_can_not_be_combined_with_data_or_model_checks(self):
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()), patch("sys.stderr", io.StringIO()):
            main(["--base-url", "https://lab.example.internal", "--signed-out", "--run-agent"])

