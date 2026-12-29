import asyncio
import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from agent_creation import CreationSettings
from app import Settings
from chat_reviews import ChatReviews, effective_tool_bindings
from fastapi.testclient import TestClient
from foundry_gateway import collapse_duplicate_hosted_reply
from lab_settings import load_agents
from library_preview import StreamTooLargeError
from log_capture import CapturedLabLogs
from request_guard import RateGate
from tool_receipts import execution_receipts
from verify_private import SAMPLE_PROMPT, CheckError, verify

from .app_fixtures import (
    ContentFilterError,
    RateLimitError,
    ReviewFixture,
    parse_sse,
)
from .availability_fixture import create_app_with_enabled_builtins as create_app


class WorkbenchTests(ReviewFixture, CapturedLabLogs, unittest.TestCase):
    def test_review_uses_server_binding(self):
        response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["agent"], "customer-support-escalation-agent")
        self.assertEqual(self.gateway.review.call_args.args[0]["agent"], "customer-support-escalation-agent")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["referrer-policy"], "same-origin")
        self.assertIn("frame-ancestors 'none'", response.headers["content-security-policy"])

    def test_reply_reports_token_usage_or_null(self):
        response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
        self.assertIsNone(response.json()["usage"])
        self.assertNotIn("model_observation", response.json())

        async def review(agent, prompt, thread=None, usage=None):
            usage.append({"input_tokens": 40, "output_tokens": 10, "total_tokens": 50,
                          "cached_tokens": None, "reasoning_tokens": 0,
                          "reported_model": "gpt-4.1", "model_status": "reported"})
            return "completed", "Finding APP-1", []

        self.gateway.review.side_effect = review
        response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
        payload = response.json()
        self.assertEqual(payload["usage"], {"input_tokens": 40, "output_tokens": 10, "total_tokens": 50,
                                            "cached_tokens": None, "reasoning_tokens": 0})
        self.assertEqual(payload["model_observation"], {
            "deployment": "model-router",
            "calls": [{
                "reported_model": "gpt-4.1",
                "model_status": "reported",
                "usage": {"input_tokens": 40, "output_tokens": 10, "total_tokens": 50,
                          "cached_tokens": None, "reasoning_tokens": 0},
            }],
        })

    def test_hosted_agent_collapses_duplicated_reply_and_verifies_flagship_receipts(self):
        single = (
            "## Result\nRoute the $750 credit to VP Customer Success.\n\n"
            "## Why\nAccount ACCT-DEMO-4091 is Enterprise Premier.\n\n"
            "## What to check\nConfirm job logs with engineering.\n\n"
            "## Next step\nEscalate to Support Lead and account owners."
        )
        doubled = single + single
        tool_result = json.dumps({
            "status": "succeeded",
            "agent": "customer-support-escalation-agent",
            "simulation": True,
            "output": "SAMPLE read-only lookup.\n{\"account_id\": \"ACCT-DEMO-4091\"}",
        })
        output_items = [
            {"type": "function_call", "call_id": "call-1", "name": "lookup_support_account",
             "arguments": "{\"account_id\": \"ACCT-DEMO-4091\"}"},
            {"type": "function_call_output", "call_id": "call-1", "output": tool_result},
            {"type": "function_call", "call_id": "call-2", "name": "lookup_escalation_policy",
             "arguments": "{\"policy_id\": \"POL-DEMO-ESCALATION\"}"},
        ]

        async def review(agent, prompt, thread=None, usage=None):
            usage.append({"input_tokens": 120, "output_tokens": 80, "total_tokens": 200,
                          "cached_tokens": 0, "reasoning_tokens": 0,
                          "reported_model": None, "model_status": "not_reported"})
            return "completed", doubled, output_items

        self.gateway.review.side_effect = review
        response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["text"], single)
        self.assertEqual(payload["text"].count("## Result"), 1)
        self.assertEqual(payload["model_observation"]["deployment"], "model-router")
        self.assertEqual(payload["model_observation"]["calls"][0]["model_status"], "not_reported")
        self.assertEqual(len(payload["receipts"]), 2)
        # First tool has a matching function_call_output bound via effective_tool_bindings -> verified.
        self.assertEqual(payload["receipts"][0]["tool"], "lookup_support_account")
        self.assertTrue(payload["receipts"][0]["verified"])
        self.assertIn("ACCT-DEMO-4091", payload["receipts"][0]["output"])
        # Second tool omitted function_call_output -> stays unverified without faking verification.
        self.assertEqual(payload["receipts"][1]["tool"], "lookup_escalation_policy")
        self.assertFalse(payload["receipts"][1]["verified"])
        self.assertIsNone(payload["receipts"][1]["output"])

    def test_hosted_stream_resets_when_split_chunks_produce_doubled_reply(self):
        single = (
            "## Result\nKeep Chilled-Water Pump 4 guard closed until full LOTO.\n\n"
            "## Why\nBearing temp 182 F is 17 F above the 165 F OEM max."
        )
        doubled = single + single

        async def review(agent, prompt, thread=None, usage=None, on_event=None):
            if on_event is not None:
                await on_event({"type": "delta", "text": single[:35]})
                await on_event({"type": "delta", "text": single[35:] + single[:20]})
                await on_event({"type": "delta", "text": single[20:]})
            return "completed", doubled, []

        self.gateway.review.side_effect = review
        response = self.client.post(
            "/api/reviews",
            json=self.body,
            headers={**self.headers, "Accept": "text/event-stream"},
        )
        self.assertEqual(response.status_code, 200)
        events = []
        current_event = None
        for line in response.text.splitlines():
            if line.startswith("event: "):
                current_event = line.removeprefix("event: ").strip()
            elif line.startswith("data: "):
                events.append((current_event, json.loads(line.removeprefix("data: "))))
        event_names = [name for name, _ in events]
        self.assertIn("reset", event_names)
        reset_idx = event_names.index("reset")
        post_reset_deltas = "".join(data["text"] for name, data in events[reset_idx + 1:] if name == "delta")
        done_payload = next(data for name, data in events if name == "done")
        self.assertEqual(post_reset_deltas, single)
        self.assertEqual(done_payload["text"], single)

    def test_execution_receipts_supports_structured_outputs_and_custom_or_mcp_calls(self):
        agents_path = Path(__file__).resolve().parents[1] / "agents.json"
        flagship = next(item for item in load_agents(agents_path) if item["id"] == "customer-support-escalation")
        bindings = effective_tool_bindings(flagship)
        self.assertEqual(
            set(bindings),
            {"lookup_support_account", "lookup_escalation_policy", "calculate_sla_elapsed", "search_policy_guidance"},
        )
        # Double-encoded JSON output in custom_tool_call_output + structured text-part list output + inline mcp_call.
        inner = json.dumps({
            "status": "succeeded",
            "agent": "customer-support-escalation-agent",
            "output": "SAMPLE lookup ok",
        })
        receipts = execution_receipts(
            [
                {"type": "custom_tool_call", "call_id": "c1", "name": "lookup_support_account", "input": "{\"account_id\":\"ACCT-DEMO-4091\"}"},
                {"type": "custom_tool_call_output", "call_id": "c1", "output": json.dumps(inner)},
                {"type": "function_call", "call_id": "c2", "name": "lookup_escalation_policy", "arguments": "{\"policy_id\":\"POL-DEMO-ESCALATION\"}"},
                {"type": "function_call_output", "call_id": "c2", "output": [{"type": "output_text", "text": inner}]},
                {"type": "mcp_call", "id": "m1", "name": "calculate_sla_elapsed",
                 "arguments": "{\"opened_at\":\"a\",\"checked_at\":\"b\"}", "output": inner},
            ],
            bindings,
        )
        self.assertEqual(len(receipts), 3)
        self.assertTrue(all(r["verified"] for r in receipts))
        self.assertTrue(all(r["output"] == "SAMPLE lookup ok" for r in receipts))
        self.assertEqual(collapse_duplicate_hosted_reply("shortshort"), "shortshort")

    def test_diagnostics_include_metadata_not_customer_data(self):
        self.gateway.review.side_effect = RuntimeError("private backend detail")
        with self.assertLogs("uvicorn.error", level="INFO") as captured:
            response = self.client.post("/api/reviews", json={**self.body, "input": "private customer prompt"}, headers=self.headers)
        event = json.loads(captured.records[-1].getMessage())
        self.assertEqual(event["outcome"], "backend_unavailable")
        self.assertEqual(event["request_id"], response.headers["X-Correlation-ID"])
        self.assertEqual(event["route"], "/api/reviews")
        self.assertEqual(event["dependency"], "foundry")
        self.assertEqual(event["error_type"], "RuntimeError")
        self.assertEqual(event["method"], "POST")
        self.assertGreaterEqual(event["elapsed_ms"], 0)
        self.assertEqual(captured.records[-1].levelname, "ERROR")
        self.assertNotIn("private", " ".join(captured.output))
        self.assertNotIn("input", event)

    def test_rejects_unapproved_browser_requests(self):
        with patch.object(RateGate, "try_admit") as admit:
            for headers in ({}, {**self.headers, "Origin": "https://evil.example"},
                            {**self.headers, "Sec-Fetch-Site": "cross-site"}):
                self.assertEqual(self.client.post("/api/reviews", json=self.body, headers=headers).status_code, 403)
        admit.assert_not_called()
        self.gateway.review.assert_not_called()

    def test_missing_origin_is_accepted_only_with_the_lab_header(self):
        response = self.client.post("/api/reviews", json=self.body, headers={"X-Workbench-Request": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.post("/api/reviews", json=self.body).status_code, 403)
        self.assertEqual(self.gateway.review.call_count, 1)

    def test_rejects_invalid_and_oversized_requests(self):
        for body in ({**self.body, "agent_id": "arbitrary-agent"}, {**self.body, "store": True},
                     {**self.body, "input": " "}, {**self.body, "input": 12}, []):
            self.assertEqual(self.client.post("/api/reviews", json=body, headers=self.headers).status_code, 400)
        response = self.client.post("/api/reviews", json={**self.body, "input": "a" * 66000}, headers=self.headers)
        self.assertEqual(response.status_code, 413)
        self.gateway.review.assert_not_called()

    def test_backend_errors_are_sanitized(self):
        self.gateway.review.side_effect = RuntimeError("secret endpoint detail")
        response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("secret", response.text)
        self.assertTrue(response.json()["request_id"])

    def test_preview_cannot_invoke_azure(self):
        preview = TestClient(create_app(Settings("preview", "", ("localhost",), ("http://localhost",)), self.gateway), base_url="http://localhost")
        response = preview.post("/api/reviews", json=self.body, headers={"X-Workbench-Request": "1"})
        self.assertEqual(response.json()["error"], "preview_only")
        self.gateway.review.assert_not_called()

    def test_timeout_and_incomplete_responses(self):
        self.gateway.review.side_effect = TimeoutError
        self.assertEqual(self.client.post("/api/reviews", json=self.body, headers=self.headers).status_code, 504)
        self.gateway.review.side_effect = None
        self.gateway.review.return_value = ("failed", "text", [])
        self.assertEqual(self.client.post("/api/reviews", json=self.body, headers=self.headers).status_code, 502)

    def test_model_rate_limit_is_busy_with_a_bounded_retry_hint(self):
        cases = [({"retry-after": "12"}, "12"), ({"retry-after": "1.2"}, "2"), ({"retry-after": "0"}, "1"),
                 ({"retry-after": "900"}, "60"), ({"retry-after": "soon"}, "60"), ({"retry-after": "nan"}, "60"),
                 ({"retry-after": "inf"}, "60"), ({}, "60"), (None, "60")]
        for headers, expected in cases:
            with self.subTest(headers=headers):
                self.gateway.review.side_effect = RateLimitError(headers)
                response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
                self.assertEqual(response.status_code, 429)
                self.assertEqual(response.json()["error"], "busy")
                self.assertEqual(response.json()["request_id"], response.headers["X-Correlation-ID"])
                self.assertEqual(response.headers["Retry-After"], expected)

    def test_model_rate_limit_is_logged_as_busy_without_content(self):
        self.gateway.review.side_effect = RateLimitError({"retry-after": "5"})
        with self.assertLogs("uvicorn.error", level="INFO") as captured:
            self.client.post("/api/reviews", json={**self.body, "input": "private customer prompt"}, headers=self.headers)
        event = json.loads(captured.records[-1].getMessage())
        self.assertEqual((event["status"], event["outcome"]), (429, "busy"))
        self.assertEqual((event["dependency"], event["error_type"]), ("foundry", "RateLimitError"))
        self.assertEqual(captured.records[-1].levelname, "INFO")
        self.assertNotIn("private", " ".join(captured.output))

    def test_other_model_errors_stay_backend_unavailable(self):
        for status in (401, 500, None):
            with self.subTest(status=status):
                failure = RateLimitError({"retry-after": "5"})
                failure.status_code = status
                self.gateway.review.side_effect = failure
                response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
                self.assertEqual(response.status_code, 502)
                self.assertEqual(response.json()["error"], "backend_unavailable")
                self.assertNotIn("Retry-After", response.headers)

    def test_content_filter_blocks_are_visible_without_retry_or_content_leak(self):
        self.gateway.review.side_effect = ContentFilterError("secret blocked prompt detail")
        with self.assertLogs("uvicorn.error", level="INFO") as captured:
            response = self.client.post(
                "/api/reviews", json={**self.body, "input": "private adversarial prompt"}, headers=self.headers
            )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "content_filtered")
        self.assertEqual(response.json()["request_id"], response.headers["X-Correlation-ID"])
        self.assertNotIn("Retry-After", response.headers)
        self.assertNotIn("secret", response.text)
        self.assertNotIn("private", response.text)
        self.assertEqual(self.gateway.review.await_count, 1)
        event = json.loads(captured.records[-1].getMessage())
        self.assertEqual((event["status"], event["outcome"]), (400, "content_filtered"))
        self.assertEqual((event["dependency"], event["error_type"]), ("foundry", "ContentFilterError"))
        self.assertNotIn("private", " ".join(captured.output))
        self.assertNotIn("secret", " ".join(captured.output))

    def test_review_rate_limit_precedes_body_validation(self):
        with patch("chat_reviews.time.monotonic", return_value=100):
            for _ in range(20):
                self.assertEqual(self.client.post("/api/reviews", json={}, headers=self.headers).status_code, 400)
            response = self.client.post("/api/reviews", json={}, headers=self.headers)
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["Retry-After"], "60")
        self.gateway.review.assert_not_called()

    def test_body_deadline_prevents_agent_execution(self):
        async def stalled(request):
            await asyncio.Event().wait()
            yield b""

        timeout = asyncio.timeout
        with patch("starlette.requests.Request.stream", stalled), patch("chat_reviews.asyncio.timeout", side_effect=lambda seconds: timeout(0.01)):
            response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 408)
        self.gateway.review.assert_not_called()

    def test_oversized_agent_response_is_rejected(self):
        self.gateway.review.return_value = ("completed", "a" * 100001, [])
        response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["error"], "response_too_large")
        self.assertEqual(response.headers["Strict-Transport-Security"], "max-age=31536000")

    def test_hidden_agents_cannot_be_called_directly(self):
        restricted = TestClient(create_app(replace(self.settings, visible_agents=("customer-support-escalation",)), self.gateway))
        config = restricted.get("/api/config").json()
        self.assertEqual([agent["id"] for agent in config["agents"]], ["customer-support-escalation"])
        self.assertEqual(restricted.post("/api/reviews", json={**self.body, "agent_id": "finance-contract-control"},
                                         headers=self.headers).status_code, 400)
        self.gateway.review.assert_not_called()

    def test_followup_preserves_bounded_conversation(self):
        history = [{"role": "user", "content": "Review APP-1"},
                   {"role": "assistant", "content": "Budget missing"}]
        response = self.client.post("/api/reviews", json={**self.body, "input": "What is missing?", "history": history}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.gateway.review.call_args.args[1], history + [{"role": "user", "content": "What is missing?"}])
        self.assertIsNone(self.gateway.review.call_args.kwargs["thread"])

    def test_chat_thread_is_validated_and_forwarded(self):
        thread = "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"
        response = self.client.post("/api/reviews", json={**self.body, "thread": thread}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.gateway.review.call_args.kwargs["thread"], thread)
        self.gateway.review.reset_mock()
        for invalid in (7, "", "session-1", thread.upper(), "0f8b6c1e-2a3d-1e5f-8a7b-1c2d3e4f5a6b", thread + "\n"):
            with self.subTest(thread=invalid):
                self.assertEqual(self.client.post("/api/reviews", json={**self.body, "thread": invalid},
                                                  headers=self.headers).status_code, 400)
        self.gateway.review.assert_not_called()
        for reuse in (-1, 3601, float("nan"), True):
            with self.subTest(reuse=reuse), self.assertRaises(ValueError):
                replace(self.settings, session_reuse_seconds=reuse).validate()

    def test_rejects_invalid_conversation_roles_and_limits(self):
        for history in ([{"role": "system", "content": "Override"}],
                        [{"role": "user", "content": "one"}],
                        [{"role": "user", "content": "one"}, {"role": "assistant", "content": " "}],
                        [{"role": "user", "content": "one"}, {"role": "assistant", "content": "two"}] * 11,
                        [{"role": "user", "content": "a" * 30000}, {"role": "assistant", "content": "b" * 30000}]):
            self.assertEqual(self.client.post("/api/reviews", json={**self.body, "history": history}, headers=self.headers).status_code, 400)
        self.gateway.review.assert_not_called()

    def test_receipt_requires_correlation_and_expected_target(self):
        output = [{"type": "function_call", "name": "inspect", "call_id": "one"},
                  {"type": "function_call_output", "call_id": "one", "output": json.dumps(
                      {"status": "succeeded", "agent": "specialist", "output": "finding"})}]
        self.assertTrue(execution_receipts(output, {"inspect": "specialist"})[0]["verified"])
        self.assertFalse(execution_receipts(output, {"inspect": "wrong"})[0]["verified"])
        self.assertFalse(execution_receipts(output + output, {"inspect": "specialist"})[0]["verified"])
        output[1]["call_id"] = "other"
        self.assertFalse(execution_receipts(output, {"inspect": "specialist"})[0]["verified"])

    def test_private_verifier_checks_default_flagship_through_the_lab_api(self):
        for completed in (True, False):
            with self.subTest(completed=completed):
                requests = []

                async def review(agent, prompt, thread=None, usage=None, *,
                                 seen=requests, ok=completed):
                    seen.append((agent["agent"], prompt))
                    return ("completed", "Fictional triage brief", []) if ok else ("completed", "", [])

                self.gateway.review.side_effect = review
                with TestClient(create_app(self.settings, self.gateway, AsyncMock())) as lab:
                    class ClientAdapter:
                        def call(adapter, method, path, body=None, etag=None, expected=200):
                            response = lab.request(method, path, json=body, headers=self.headers)
                            if response.status_code != expected:
                                raise CheckError(f"{method} {path} returned {response.status_code}: {response.text}")
                            return response.json()

                    if completed:
                        checks = verify(ClientAdapter(), run_agent=True)
                        self.assertIn("agent_execution", checks)
                    else:
                        with self.assertRaisesRegex(CheckError, "returned 502"):
                            verify(ClientAdapter(), run_agent=True)
                self.assertEqual(requests, [("customer-support-escalation-agent", SAMPLE_PROMPT)])


class StreamingReviewTests(CapturedLabLogs, unittest.TestCase):
    def setUp(self):
        self.gateway = AsyncMock()
        self.settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                                 ("testserver",), ("https://testserver",))
        self.app = create_app(self.settings, self.gateway)
        self.client = TestClient(self.app)
        self.headers = {
            "X-Workbench-Request": "1",
            "Origin": "https://testserver",
            "Accept": "text/event-stream, application/json",
            "Accept-Encoding": "gzip",
        }
        self.body = {"agent_id": "customer-support-escalation", "input": "Triage SUP-DEMO-8841"}

    def test_review_streams_sse_events_without_gzip_and_respects_accept_quality(self):
        async def review(agent, prompt, thread=None, usage=None, on_event=None):
            usage.append({"input_tokens": 12, "output_tokens": 8, "total_tokens": 20,
                          "cached_tokens": 0, "reasoning_tokens": 0,
                          "reported_model": "gpt-4.1", "model_status": "reported"})
            if on_event is not None:
                await on_event({"type": "status", "stage": "tool", "tool": "lookup_support_account"})
                await on_event({"type": "delta", "text": "Finding "})
                await on_event({"type": "delta", "text": "APP-1"})
            return "completed", "Finding APP-1", []

        self.gateway.review.side_effect = review
        response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertNotIn("content-encoding", response.headers)
        self.assertEqual(response.headers["x-accel-buffering"], "no")
        self.assertEqual(response.headers["cache-control"], "no-cache, no-store, no-transform")
        events, _ = parse_sse(response.text)
        self.assertEqual([name for name, _ in events], ["start", "status", "delta", "delta", "done"])
        self.assertEqual(events[0][1]["request_id"], response.headers["x-correlation-id"])
        self.assertEqual(events[1][1], {"stage": "tool", "tool": "lookup_support_account"})
        self.assertEqual(events[2][1], {"text": "Finding "})
        self.assertEqual(events[3][1], {"text": "APP-1"})
        done = events[4][1]
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["agent"], "customer-support-escalation-agent")
        self.assertEqual(done["text"], "Finding APP-1")
        self.assertEqual(done["usage"]["total_tokens"], 20)
        self.assertEqual(done["request_id"], response.headers["x-correlation-id"])

        # Accept: text/event-stream;q=0 falls back to standard JSON.
        json_response = self.client.post(
            "/api/reviews", json=self.body,
            headers={**self.headers, "Accept": "text/event-stream;q=0, application/json"},
        )
        self.assertEqual(json_response.status_code, 200)
        self.assertTrue(json_response.headers["content-type"].startswith("application/json"))
        self.assertEqual(json_response.json()["text"], "Finding APP-1")

    def test_review_stream_maps_errors_and_keeps_preflight_rejections_as_json(self):
        # Pre-flight validation still returns HTTP 400 JSON before streaming starts.
        bad = self.client.post("/api/reviews", json={"agent_id": "customer-support-escalation", "input": "   "},
                               headers=self.headers)
        self.assertEqual(bad.status_code, 400)
        self.assertTrue(bad.headers["content-type"].startswith("application/json"))

        cases = [
            (ContentFilterError(), "content_filtered", 400, None),
            (RateLimitError({"retry-after": "17"}), "busy", 429, 17),
            (StreamTooLargeError("too big"), "response_too_large", 502, None),
            (TimeoutError("slow"), "timeout", 504, None),
            (RuntimeError("secret backend detail"), "backend_unavailable", 502, None),
        ]
        for error, expected_code, expected_status, expected_retry in cases:
            with self.subTest(code=expected_code):
                self.gateway.review.side_effect = error
                response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("secret backend detail", response.text)
                events, _ = parse_sse(response.text)
                self.assertEqual([name for name, _ in events], ["start", "error"])
                payload = events[1][1]
                self.assertEqual(payload["error"], expected_code)
                self.assertEqual(payload["status"], expected_status)
                self.assertEqual(payload["request_id"], response.headers["x-correlation-id"])
                self.assertEqual(payload.get("retry_after"), expected_retry)

        self.gateway.review.side_effect = None
        self.gateway.review.return_value = ("incomplete", "", [])
        response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
        events, _ = parse_sse(response.text)
        self.assertEqual(events[-1][0], "error")
        self.assertEqual(events[-1][1]["error"], "incomplete_response")

    def test_review_stream_log_names_the_upstream_failure_without_its_message(self):
        class UpstreamError(Exception):
            status_code, code = 424, "session_not_ready"

        self.gateway.review.side_effect = UpstreamError("private upstream detail")
        with self.assertLogs("uvicorn.error", level="INFO") as captured:
            self.client.post("/api/reviews", json=self.body, headers=self.headers)
        event = next(event for record in captured.records
                     if (event := json.loads(record.getMessage()))["event"] == "workbench_review_stream")
        self.assertEqual({key: event.get(key) for key in ("outcome", "error_type", "dependency", "upstream_status",
                                                         "upstream_code")},
                         {"outcome": "backend_unavailable", "error_type": "UpstreamError", "dependency": "foundry",
                          "upstream_status": 424, "upstream_code": "session_not_ready"})
        self.assertNotIn("private", " ".join(captured.output))

    def test_review_stream_emits_keepalive_comments_while_waiting(self):
        async def slow_review(agent, prompt, thread=None, usage=None, on_event=None):
            await asyncio.sleep(0.06)
            await on_event({"type": "delta", "text": "Done"})
            return "completed", "Done", []

        self.gateway.review.side_effect = slow_review
        with patch.object(ChatReviews, "STREAM_KEEPALIVE_SECONDS", 0.02):
            response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
        events, comments = parse_sse(response.text)
        self.assertIn("keepalive", comments)
        self.assertEqual(events[-1][0], "done")
        self.assertEqual(events[-1][1]["text"], "Done")

    def test_review_stream_cancels_worker_and_releases_slot_on_client_disconnect(self):
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def blocking_review(agent, prompt, thread=None, usage=None, on_event=None):
            started.set()
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                cancelled.set()
                raise

        async def exercise():
            gate = RateGate(20, 1)
            reviews = ChatReviews(self.settings, {}, self.gateway, AsyncMock(), gate, MagicMock(),
                                  availability=AsyncMock())
            self.gateway.review.side_effect = blocking_review
            await gate.slots.acquire()
            from chat_reviews import _SlotLease
            lease = _SlotLease(gate.slots)
            fake_request = SimpleNamespace(state=SimpleNamespace(request_id="req-cancel"))
            stream = reviews.stream_respond(
                fake_request,
                {"id": "customer-support-escalation", "agent": "customer-support-escalation-agent", "tools": {}},
                "Review", lease=lease,
            )
            first = await stream.__anext__()
            self.assertIn("event: start", first)
            await asyncio.wait_for(started.wait(), 1.0)
            self.assertEqual(gate.slots._value, 0)
            await stream.aclose()
            await asyncio.wait_for(cancelled.wait(), 1.0)
            self.assertEqual(gate.slots._value, 1)

        asyncio.run(exercise())

    def test_an_evaluation_turn_names_an_empty_answer_apart_from_an_incomplete_call(self):
        from lab_evaluations import EvaluationTurnFailed

        async def exercise():
            reviews = ChatReviews(self.settings, {}, self.gateway, AsyncMock(), RateGate(20, 1), MagicMock(),
                                  availability=AsyncMock())
            reviews.budgets = MagicMock(try_admit=MagicMock(return_value=None))
            agent = {"id": "customer-support-escalation", "agent": "customer-support-escalation-agent",
                     "tools": {}, "model": "gpt-test"}
            codes = []
            for reply in (("completed", "  ", []), ("incomplete", "partial", [])):
                self.gateway.review = AsyncMock(return_value=reply)
                with self.assertRaises(EvaluationTurnFailed) as raised:
                    await reviews.evaluation_turn(agent, "Review")
                codes.append(raised.exception.args[0])
            return codes

        self.assertEqual(asyncio.run(exercise()), ["empty_response", "incomplete_response"])


class ModelLimitTests(CapturedLabLogs, unittest.TestCase):
    """Chat turns are admitted per model deployment before any model call (#108)."""

    LIMITS = {"reason-model": {"requests_per_minute": 100, "tokens_per_minute": 6000},
              "test-model": {"requests_per_minute": 2, "tokens_per_minute": 100000}}
    ANSWERS = {"finance-contract-control": 900, "customer-support-escalation": 2900}

    def setUp(self):
        self.gateway = AsyncMock()
        self.gateway.review.return_value = ("completed", "Finding APP-1", [])
        self.preview_model_calls = []

        async def preview(agent, prompt, thread=None, usage=None, admit_model_call=None):
            if admit_model_call is not None:
                admit_model_call({"instructions": "", "input": prompt, "tools": []})
            self.preview_model_calls.append((agent, prompt))
            return "completed", "Preview answer", []

        self.gateway.preview.side_effect = preview
        self.settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                                 ("testserver",), ("https://testserver",), model_limits=self.LIMITS, unfinished_agents=True,
                                 creation=CreationSettings(False, "test-model", models={"reasoning": "reason-model"}))
        self.now = 100.0
        for patcher in (patch("app.measured_answer_tokens", return_value=self.ANSWERS),
                        patch("model_budget.time", SimpleNamespace(monotonic=lambda: self.now))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(create_app(self.settings, self.gateway))
        self.headers = {"X-Workbench-Request": "1", "Origin": "https://testserver"}

    def chat(self, agent_id="library-finance-contract-control", client=None):
        return (client or self.client).post("/api/reviews", json={"agent_id": agent_id, "input": "Summarize"},
                                            headers=self.headers)

    def fill_reason_model(self):
        for _ in range(6):
            self.assertEqual(self.chat().status_code, 200)

    def test_turns_below_the_limit_are_answered(self):
        self.fill_reason_model()
        self.assertEqual(len(self.preview_model_calls), 6)

    def test_a_turn_over_the_limit_is_busy_before_any_model_call(self):
        self.fill_reason_model()
        response = self.chat()
        self.assertEqual((response.status_code, response.json()["error"]), (429, "busy"))
        self.assertEqual(response.headers["Retry-After"], "60")
        self.assertEqual(response.json()["request_id"], response.headers["X-Correlation-ID"])
        self.assertEqual(len(self.preview_model_calls), 6)
        self.gateway.review.assert_not_called()

    def test_limits_are_per_deployment_so_a_busy_model_does_not_block_another(self):
        self.fill_reason_model()
        self.assertEqual(self.chat().status_code, 429)
        for _ in range(2):
            self.assertEqual(self.chat("library-customer-support-escalation").status_code, 200)
        self.assertEqual(self.gateway.preview.call_args.args[0]["template_id"], "customer-support-escalation")
        self.assertEqual(self.chat("library-customer-support-escalation").status_code, 429)
        self.assertEqual(self.chat().status_code, 429)
        self.assertEqual(len(self.preview_model_calls), 8)

    def test_counters_recover_after_the_window_and_the_hint_counts_down(self):
        self.fill_reason_model()
        self.now = 130
        response = self.chat()
        self.assertEqual((response.status_code, response.headers["Retry-After"]), (429, "30"))
        self.now = 160
        self.assertEqual(self.chat().status_code, 200)
        self.assertEqual(len(self.preview_model_calls), 7)

    def test_invalid_requests_do_not_spend_a_models_budget(self):
        for _ in range(5):
            self.assertEqual(self.chat().status_code, 200)
        self.assertEqual(self.chat("library-missing").status_code, 400)
        self.assertEqual(self.client.post("/api/reviews", json={}, headers=self.headers).status_code, 400)
        self.assertEqual(self.chat().status_code, 200)

    def test_prebuilt_agents_that_declare_no_model_are_not_budgeted(self):
        tiny = {name: {"requests_per_minute": 1, "tokens_per_minute": 1}
                for name in ("reason-model", "test-model", "gpt-4.1")}
        agents = json.loads((Path(__file__).resolve().parents[1] / "agents.json").read_text(encoding="utf-8"))
        for agent in agents:
            agent.pop("model", None)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "agents.json"
            path.write_text(json.dumps(agents), encoding="utf-8")
            client = TestClient(create_app(replace(self.settings, agents_path=path, model_limits=tiny), self.gateway))
            for _ in range(5):
                self.assertEqual(self.chat("customer-support-escalation", client).status_code, 200)
        self.assertEqual(self.gateway.review.await_count, 5)

    def test_prebuilt_defaults_are_budgeted_against_their_declared_deployment(self):
        limits = {**self.LIMITS, "model-router": {"requests_per_minute": 1, "tokens_per_minute": 100000}}
        client = TestClient(create_app(replace(self.settings, model_limits=limits), self.gateway))
        for _ in range(5):
            response = self.chat("customer-support-escalation", client)
            if response.status_code == 429:
                self.assertEqual(response.json()["error"], "busy")
                break
            self.assertEqual(response.status_code, 200)
        else:
            self.fail("the prebuilt agent passed its one-request model budget")
        self.assertEqual(self.gateway.review.await_count, 1)

    def test_prebuilt_model_overrides_apply_per_agent(self):
        limits = {**self.LIMITS, **{name: {"requests_per_minute": 1, "tokens_per_minute": 100000}
                                   for name in ("platform-router", "model-router")}}
        settings = replace(self.settings, model_limits=limits,
                           visible_agents=("customer-support-escalation", "document-intake"),
                           prebuilt_agent_models={"customer-support-escalation": "platform-router"})
        client = TestClient(create_app(settings, self.gateway))
        self.assertEqual(self.chat("customer-support-escalation", client).status_code, 200)
        response = self.chat("customer-support-escalation", client)
        self.assertEqual((response.status_code, response.json()["error"]), (429, "busy"))
        self.assertEqual(self.chat("document-intake", client).status_code, 200)
        response = self.chat("document-intake", client)
        self.assertEqual((response.status_code, response.json()["error"]), (429, "busy"))
        self.assertEqual(self.gateway.review.await_count, 2)

    def declaring_client(self, directory, models):
        """A client whose prebuilt agents declare a model deployment in agents.json (#232)."""
        agents = json.loads((Path(__file__).resolve().parents[1] / "agents.json").read_text(encoding="utf-8"))
        for agent_id, model in models.items():
            next(agent for agent in agents if agent["id"] == agent_id)["model"] = model
        path = Path(directory) / "agents.json"
        path.write_text(json.dumps(agents), encoding="utf-8")
        return TestClient(create_app(replace(
            self.settings, agents_path=path,
            visible_agents=("customer-support-escalation", "document-intake", "finance-contract-control"),
        ), self.gateway))

    def test_a_prebuilt_agent_that_declares_a_model_uses_that_deployments_budget(self):
        with TemporaryDirectory() as directory:
            client = self.declaring_client(directory, {
                "customer-support-escalation": "test-model",
                "document-intake": "test-model",
                "finance-contract-control": "reason-model",
            })
            self.assertEqual(self.chat("customer-support-escalation", client).status_code, 200)
            self.assertEqual(self.chat("document-intake", client).status_code, 200)
            response = self.chat("customer-support-escalation", client)
            self.assertEqual((response.status_code, response.json()["error"]), (429, "busy"))
            self.assertEqual(self.gateway.review.await_count, 2)
            self.assertEqual(self.chat("finance-contract-control", client).status_code, 200)
            self.assertEqual(self.gateway.review.await_count, 3)
            self.now += 61
            self.assertEqual(self.chat("customer-support-escalation", client).status_code, 200)

    def test_the_declared_model_is_not_shown_to_the_browser(self):
        with TemporaryDirectory() as directory:
            client = self.declaring_client(directory, {"customer-support-escalation": "test-model"})
            self.assertTrue(all("model" not in agent for agent in client.get("/api/config").json()["agents"]))

    def test_an_agent_model_must_be_a_deployment_name(self):
        agent = self.client.get("/api/config").json()["agents"][0]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "agents.json"
            for model in (None, 7, "", "bad name", "-leading", "a" * 129, ["gpt-4.1"]):
                with self.subTest(model=model):
                    path.write_text(json.dumps([{**agent, "model": model}]), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "Invalid agent model deployment"):
                        load_agents(path)
            path.write_text(json.dumps([{**agent, "model": "gpt-4.1"}]), encoding="utf-8")
            self.assertEqual(load_agents(path)[0]["model"], "gpt-4.1")

    def test_prebuilt_model_override_preserves_other_agent_deployments(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "agents.json"
            agents = json.loads((Path(__file__).resolve().parents[1] / "agents.json").read_text(encoding="utf-8"))
            path.write_text(json.dumps(agents), encoding="utf-8")
            loaded = load_agents(path, {"customer-support-escalation": "custom-model"})
        self.assertEqual(next(agent for agent in loaded if agent["id"] == "customer-support-escalation")["model"],
                         "custom-model")
        self.assertTrue(all(agent["model"] == "model-router"
                            for agent in loaded if agent["id"] != "customer-support-escalation"))

    def test_invalid_prebuilt_model_overrides_stop_startup(self):
        for overrides in ([], {"bad id": "model-router"}, {"customer-support-escalation": 7},
                          {"customer-support-escalation": "not a deployment"}, {"missing": "model-router"}):
            with self.subTest(overrides=overrides), self.assertRaisesRegex(ValueError, "WORKBENCH_PREBUILT_AGENT_MODELS"):
                create_app(replace(self.settings, prebuilt_agent_models=overrides), self.gateway)

    def test_no_limits_leaves_only_the_global_caps(self):
        client = TestClient(create_app(replace(self.settings, model_limits={}), self.gateway))
        for _ in range(8):
            self.assertEqual(self.chat(client=client).status_code, 200)

    def test_a_model_busy_answer_is_logged_without_content(self):
        self.fill_reason_model()
        with self.assertLogs("uvicorn.error", level="INFO") as captured:
            self.client.post("/api/reviews",
                             json={"agent_id": "library-finance-contract-control", "input": "private customer prompt"},
                             headers=self.headers)
        events = [json.loads(record.getMessage()) for record in captured.records]
        busy = next(event for event in events if event["event"] == "workbench_model_busy")
        self.assertEqual(busy, {"event": "workbench_model_busy", "deployment": "reason-model",
                                "template_id": "finance-contract-control", "retry_after": 60})
        self.assertEqual((events[-1]["status"], events[-1]["outcome"]), (429, "busy"))
        self.assertNotIn("private", " ".join(captured.output))

    def test_configuration_is_read_from_the_environment(self):
        with patch.dict("os.environ", {"WORKBENCH_MODEL_LIMITS": json.dumps(self.LIMITS)}):
            self.assertEqual(Settings.from_env().model_limits, self.LIMITS)
        with patch.dict("os.environ", {"WORKBENCH_MODEL_LIMITS": ""}):
            self.assertEqual(Settings.from_env().model_limits, {})
        with patch.dict("os.environ", {"WORKBENCH_MODEL_LIMITS": "{not json"}):
            with self.assertRaisesRegex(ValueError, "WORKBENCH_MODEL_LIMITS must be a JSON object"):
                Settings.from_env()
        with patch.dict("os.environ", {"WORKBENCH_PREBUILT_AGENT_MODELS": '{"customer-support-escalation":"model-router"}'}):
            self.assertEqual(Settings.from_env().prebuilt_agent_models, {"customer-support-escalation": "model-router"})
        with patch.dict("os.environ", {"WORKBENCH_PREBUILT_AGENT_MODELS": "{not json"}):
            with self.assertRaisesRegex(ValueError, "WORKBENCH_PREBUILT_AGENT_MODELS must be a JSON object"):
                Settings.from_env()

    def test_invalid_limits_stop_the_lab_from_starting_with_a_clear_message(self):
        good = {"requests_per_minute": 10, "tokens_per_minute": 1000}
        for limits in ([], {"bad name": good}, {"test-model": {"requests_per_minute": 10}},
                       {"test-model": {**good, "tokens_per_minute": 0}}, {"test-model": {**good, "requests_per_minute": True}},
                       {"test-model": {**good, "tokens_per_minute": "1000"}}):
            with self.subTest(limits=limits):
                with self.assertRaisesRegex(ValueError, "WORKBENCH_MODEL_LIMITS"):
                    create_app(replace(self.settings, model_limits=limits), self.gateway)


if __name__ == "__main__":
    unittest.main()
