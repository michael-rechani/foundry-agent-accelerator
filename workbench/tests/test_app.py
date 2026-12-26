import asyncio
import json
import os
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

import azure.ai.projects.models  # noqa: F401  Loaded before tests replace `openai` in sys.modules.
from agent_creation import CreationSettings
from agent_templates import TEMPLATE_METADATA
from app import (ChatReviews, FoundryGateway, RateGate, Settings, cache_policy, collapse_duplicate_hosted_reply,
                 effective_tool_bindings, execution_receipts, load_agents, routed_agent_version)
from library_preview import StreamTooLargeError
from log_capture import CapturedLabLogs
from request_guard import ContentFilterBlocked
from verify_private import CheckError, SAMPLE_PROMPT, verify

from .availability_fixture import create_app_with_enabled_builtins as create_app


class ContentFilterError(Exception):
    """Stands in for a Foundry HTTP 400 content_filter rejection."""

    status_code = 400
    code = "content_filter"

    def __init__(self, detail="prompt blocked by ResponsibleAIPolicyViolation"):
        super().__init__(detail)
        self.body = {"code": "content_filter", "innererror": {"code": "ResponsibleAIPolicyViolation"}}


class RateLimitError(Exception):
    """Stands in for the model client's rate-limit error, which carries the HTTP status and response headers."""

    status_code = 429

    def __init__(self, headers=None):
        super().__init__("rate limited")
        self.response = SimpleNamespace(headers=headers if headers is not None else {})


class WorkbenchTests(CapturedLabLogs, unittest.TestCase):
    def setUp(self):
        self.gateway = AsyncMock()
        self.gateway.review.return_value = ("completed", "Finding APP-1", [])
        self.settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                                 ("testserver",), ("https://testserver",))
        self.client = TestClient(create_app(self.settings, self.gateway))
        self.headers = {"X-Workbench-Request": "1", "Origin": "https://testserver"}
        self.body = {"agent_id": "customer-support-escalation", "input": "Triage SUP-DEMO-8841"}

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

    def test_large_responses_are_compressed_and_keep_their_headers(self):
        accept = {**self.headers, "Accept-Encoding": "gzip"}
        compressed = self.client.get("/api/agent-templates", headers=accept)
        plain = self.client.get("/api/agent-templates", headers={**self.headers, "Accept-Encoding": "identity"})
        self.assertEqual(compressed.status_code, 200)
        self.assertEqual(compressed.headers["content-encoding"], "gzip")
        self.assertIn("accept-encoding", compressed.headers["vary"].lower())
        self.assertNotIn("content-encoding", plain.headers)
        self.assertLess(int(compressed.headers["content-length"]) * 3, len(plain.content))
        self.assertEqual(compressed.json(), plain.json())
        self.assertEqual(compressed.headers["cache-control"], "no-store")
        self.assertIn("frame-ancestors 'none'", compressed.headers["content-security-policy"])
        self.assertIn("x-correlation-id", compressed.headers)

    def test_small_responses_are_not_compressed(self):
        response = self.client.get("/healthz", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("content-encoding", response.headers)

    def test_healthz_supports_head_and_private_mode_sets_robots_header(self):
        head = self.client.head("/healthz")
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head.content, b"")
        self.assertEqual(head.headers["Strict-Transport-Security"], "max-age=31536000")
        self.assertEqual(head.headers["X-Robots-Tag"], "noindex, nofollow")

        get = self.client.get("/healthz")
        self.assertEqual(get.status_code, 200)
        self.assertEqual(get.json(), {"status": "ready", "mode": "private"})
        self.assertEqual(get.headers["X-Robots-Tag"], "noindex, nofollow")

        preview_client = TestClient(
            create_app(Settings("preview", "", ("localhost",), ("http://localhost",)), self.gateway),
            base_url="http://localhost",
        )
        preview_head = preview_client.head("/healthz")
        self.assertEqual(preview_head.status_code, 200)
        self.assertEqual(preview_head.content, b"")
        self.assertNotIn("X-Robots-Tag", preview_head.headers)
        self.assertNotIn("Strict-Transport-Security", preview_head.headers)

    def test_public_configuration_matches_request_limits(self):
        config = self.client.get("/api/config").json()
        self.assertEqual(config["default_agent"], "customer-support-escalation")
        self.assertEqual(config["history_scope"], "shared")
        self.assertEqual(config["title"], "Foundry Agent Lab")
        self.assertEqual(config["agents"][0]["prompts"][0]["label"], "Urgent outage & credit request")
        self.assertIn("customer message", config["agents"][0]["guidance"]["input"])
        self.assertIn("The bottom line", config["agents"][0]["guidance"]["output"])
        self.assertEqual(config["max_history_turns"], 10)
        self.assertEqual(config["review_timeout_ms"], 190000)
        self.assertEqual(config["history_timeout_ms"], 45000)
        self.assertEqual(config["max_request_bytes"], 65536)
        self.assertFalse(config["reviews_enabled"])
        route_paths = {getattr(route, "path", "") for route in self.client.app.routes}
        self.assertFalse(any(path.startswith("/api/review-runs") for path in route_paths))
        response = self.client.post("/api/reviews", json={**self.body, "input": "a" * config["max_characters"]}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        response = self.client.post("/api/reviews", json={**self.body, "input": "a" * (config["max_characters"] + 1)}, headers=self.headers)
        self.assertEqual(response.status_code, 400)

    def test_default_agent_and_deadline_are_validated(self):
        settings = replace(self.settings, visible_agents=("customer-support-escalation", "finance-contract-control"),
                           default_agent="finance-contract-control", timeout=60)
        config = TestClient(create_app(settings, self.gateway)).get("/api/config").json()
        self.assertEqual(config["default_agent"], "finance-contract-control")
        self.assertEqual(config["review_timeout_ms"], 70000)
        reordered = replace(self.settings, visible_agents=("finance-contract-control", "customer-support-escalation"))
        self.assertEqual(TestClient(create_app(reordered, self.gateway)).get("/api/config").json()["default_agent"],
                         "finance-contract-control")
        with self.assertRaises(ValueError):
            create_app(
                replace(self.settings, visible_agents=("customer-support-escalation",), default_agent="finance-contract-control"),
                self.gateway,
            )
        for timeout in (0, 181, float("nan"), True):
            with self.assertRaises(ValueError):
                replace(self.settings, timeout=timeout).validate()
        for title in ("", " " * 3, "a" * 81, "bad\ntitle", " " * 80 + "a"):
            with self.assertRaises(ValueError):
                replace(self.settings, title=title).validate()

    def test_starter_prompts_are_optional_and_validated(self):
        agent = self.client.get("/api/config").json()["agents"][0]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "agents.json"
            for prompts in (None, {}, [{}], [{"label": "", "text": "text"}],
                            [{"label": "label", "text": "a" * 4001}],
                            [{"label": "label", "text": "text"}] * 7):
                path.write_text(json.dumps([{**agent, "prompts": prompts}]), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_agents(path)
            agent.pop("prompts")
            path.write_text(json.dumps([agent]), encoding="utf-8")
            self.assertEqual(load_agents(path)[0]["prompts"], [])

    def test_agent_guidance_is_optional_and_validated(self):
        agent = self.client.get("/api/config").json()["agents"][0]
        guidance = agent["guidance"]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "agents.json"
            invalid = [None, [], {}, "guide", {**guidance, "extra": "unused"},
                       {key: value for key, value in guidance.items() if key != "configuration"}]
            invalid.extend({**guidance, key: value} for key in guidance
                           for value in ("", " ", None, 7, "a" * 1201))
            for value in invalid:
                with self.subTest(guidance=value):
                    path.write_text(json.dumps([{**agent, "guidance": value}]), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "Invalid agent guidance"):
                        load_agents(path)
            path.write_text(json.dumps([agent]), encoding="utf-8")
            self.assertEqual(load_agents(path)[0]["guidance"], guidance)
            agent["guidance"] = {**guidance, "input": "\U0001f600" * 1200}
            path.write_text(json.dumps([agent]), encoding="utf-8")
            self.assertEqual(load_agents(path)[0]["guidance"]["input"], "\U0001f600" * 1200)
            agent.pop("guidance")
            path.write_text(json.dumps([agent]), encoding="utf-8")
            self.assertNotIn("guidance", load_agents(path)[0])

    def test_static_catalog_cannot_shadow_a_created_agent_identifier(self):
        agent = self.client.get("/api/config").json()["agents"][0]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "agents.json"
            path.write_text(json.dumps([{
                **agent, "id": "created-11111111-2222-4333-8444-555555555555",
            }]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "identifier namespace is reserved"):
                load_agents(path)

    def test_catalog_guidance_and_flagship_targets_are_consistent(self):
        root = Path(__file__).resolve().parents[2]
        agents = load_agents(root / "workbench" / "agents.json")
        self.assertTrue(all("guidance" in agent for agent in agents))
        expected = [
            "customer-support-escalation",
            "finance-contract-control",
            "document-intake",
            "purchasing-order-assistant",
        ]
        self.assertEqual([agent["id"] for agent in agents], expected)
        for agent in agents:
            expected_kind = "prompt" if agent["id"] == "document-intake" else "hosted"
            expected_name = (
                f"{agent['id']}-prompt-agent" if expected_kind == "prompt" else f"{agent['id']}-agent"
            )
            self.assertEqual(agent["agent_kind"], expected_kind)
            self.assertEqual(agent["agent"], expected_name)
            self.assertEqual(agent["model"], "model-router")
            self.assertEqual(agent["tools"], {})

    def test_only_fingerprinted_assets_are_cached(self):
        for path in ("/assets/index-abcdefgh.js", "/assets/index-abcdefgh.css", "/assets/font-abcdefgh.woff2"):
            self.assertIn("immutable", cache_policy(path, 200))
            self.assertIn("immutable", cache_policy(path, 304))
            self.assertEqual(cache_policy(path, 404), "no-store")
        self.assertEqual(cache_policy("/", 200), "no-cache")
        for path in ("/api/config", "/api/conversations", "/assets/plain.js"):
            self.assertEqual(cache_policy(path, 200), "no-store")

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

    def test_unexpected_api_errors_have_safe_diagnostics_and_security_headers(self):
        application = create_app(self.settings, self.gateway)

        @application.get("/api/unexpected")
        async def unexpected():
            raise RuntimeError("sensitive exception message")

        # Keep this test route ahead of the static-files catch-all.
        application.router.routes.insert(0, application.router.routes.pop())
        with self.assertLogs("uvicorn.error", level="ERROR") as logs:
            response = TestClient(application).get("/api/unexpected?token=sensitive-query")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"], "internal_error")
        self.assertEqual(response.json()["request_id"], response.headers["X-Correlation-ID"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["referrer-policy"], "same-origin")
        self.assertIn("frame-ancestors 'none'", response.headers["content-security-policy"])
        event = json.loads(logs.records[-1].getMessage())
        self.assertEqual(event["route"], "/api/unexpected")
        self.assertEqual(event["dependency"], "application")
        self.assertEqual(event["error_type"], "RuntimeError")
        self.assertNotIn("sensitive", " ".join(logs.output) + response.text)

    def test_dependency_probe_is_cached_and_does_not_generate(self):
        store = AsyncMock()
        with TestClient(create_app(self.settings, self.gateway, store)) as client:
            for _ in range(3):
                response = client.get("/api/health/dependencies")
                self.assertEqual(response.status_code, 200)
                body = response.json()
                self.assertEqual(
                    {k: body[k] for k in ("status", "foundry", "cosmos", "mcp", "probed_live")},
                    {"status": "ready", "foundry": "ready", "cosmos": "ready", "mcp": "ready", "probed_live": False},
                )
                self.assertRegex(body["checked_at"], r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")
                self.assertGreaterEqual(body["foundry_detail"]["elapsed_ms"], 0)
                self.assertGreaterEqual(body["cosmos_detail"]["elapsed_ms"], 0)
                self.assertGreaterEqual(body["mcp_detail"]["tool_count"], 1)
                self.assertEqual(body["mcp_detail"]["search_status"], "disabled")
            self.gateway.check.assert_awaited_once()
            store.check.assert_awaited_once()
            self.gateway.review.assert_not_called()

    def test_dependency_refresh_respects_single_flight_cooldown_and_stays_disabled_in_preview(self):
        store = AsyncMock()
        clock = [100.0]
        with patch("app.time.monotonic", side_effect=lambda: clock[0]):
            with TestClient(create_app(self.settings, self.gateway, store)) as client:
                self.assertEqual(self.gateway.check.await_count, 1)

                # Inside the 5-second cooldown window: returns cached result without re-probing Azure.
                clock[0] = 102.0
                within = client.get("/api/health/dependencies?refresh=1")
                self.assertEqual(within.status_code, 200)
                self.assertFalse(within.json()["probed_live"])
                self.assertEqual(self.gateway.check.await_count, 1)

                # Once cooldown elapses: runs a live probe and reports probed_live=True.
                clock[0] = 106.0
                live = client.get("/api/health/dependencies?refresh=true")
                self.assertEqual(live.status_code, 200)
                self.assertTrue(live.json()["probed_live"])
                self.assertEqual(self.gateway.check.await_count, 2)
                self.assertEqual(store.check.await_count, 2)

        preview_gateway = AsyncMock()
        preview_settings = Settings("preview", "", ("localhost",), ("http://localhost",))
        with TestClient(create_app(preview_settings, preview_gateway), base_url="http://localhost") as preview:
            response = preview.get("/api/health/dependencies?refresh=1")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json(), {"status": "disabled"})
            preview_gateway.check.assert_not_awaited()

    def test_dependency_failure_does_not_fail_liveness_or_leak_details(self):
        self.gateway.check.side_effect = RuntimeError("secret dependency details")
        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            with TestClient(create_app(self.settings, self.gateway, AsyncMock())) as client:
                response = client.get("/api/health/dependencies")
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["foundry"], "unavailable")
                self.assertEqual(client.get("/healthz").status_code, 200)
        self.assertNotIn("secret", " ".join(logs.output))
        failures = [json.loads(record.getMessage()) for record in logs.records
                    if json.loads(record.getMessage())["event"] == "workbench_dependency_failed"]
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["dependency"], "foundry")
        self.assertEqual(failures[0]["error_type"], "RuntimeError")
        self.assertGreaterEqual(failures[0]["elapsed_ms"], 0)

    def test_foundry_failure_reports_which_step_was_slow(self):
        async def stalled(agents, timings):
            timings.update(stage="read", token_ms=41, read_ms=5003)
            raise TimeoutError("secret dependency details")

        self.gateway.check.side_effect = stalled
        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            with TestClient(create_app(self.settings, self.gateway, AsyncMock())) as client:
                self.assertEqual(client.get("/api/health/dependencies").status_code, 503)
        events = [json.loads(record.getMessage()) for record in logs.records]
        failure = next(event for event in events if event["event"] == "workbench_dependency_failed")
        self.assertEqual((failure["dependency"], failure["error_type"]), ("foundry", "TimeoutError"))
        self.assertEqual((failure["stage"], failure["token_ms"], failure["read_ms"]), ("read", 41, 5003))
        self.assertGreaterEqual(failure["elapsed_ms"], 0)
        self.assertNotIn("secret", " ".join(logs.output))

    def test_dependency_heartbeat_logs_how_long_each_probe_took(self):
        async def check(agents, timings):
            timings.update(stage="read", token_ms=12, read_ms=290)

        self.gateway.check.side_effect = check
        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            with TestClient(create_app(self.settings, self.gateway, AsyncMock())) as client:
                response = client.get("/api/health/dependencies")
        body = response.json()
        self.assertEqual({k: body[k] for k in ("status", "foundry", "cosmos", "mcp")},
                         {"status": "ready", "foundry": "ready", "cosmos": "ready", "mcp": "ready"})
        self.assertEqual((body["foundry_detail"]["token_ms"], body["foundry_detail"]["read_ms"]), (12, 290))
        events = [json.loads(record.getMessage()) for record in logs.records]
        heartbeat = next(event for event in events if event["event"] == "workbench_dependencies")
        self.assertEqual((heartbeat["foundry_token_ms"], heartbeat["foundry_read_ms"]), (12, 290))
        self.assertGreaterEqual(heartbeat["foundry_ms"], 0)
        self.assertGreaterEqual(heartbeat["cosmos_ms"], 0)
        self.assertGreaterEqual(heartbeat["mcp_ms"], 0)
        self.assertNotIn("stage", heartbeat)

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
        with patch("app.time.monotonic", return_value=100):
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
        with patch("starlette.requests.Request.stream", stalled), patch("app.asyncio.timeout", side_effect=lambda seconds: timeout(0.01)):
            response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 408)
        self.gateway.review.assert_not_called()

    def test_oversized_agent_response_is_rejected(self):
        self.gateway.review.return_value = ("completed", "a" * 100001, [])
        response = self.client.post("/api/reviews", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["error"], "response_too_large")
        self.assertEqual(response.headers["Strict-Transport-Security"], "max-age=31536000")

    def test_settings_fail_closed(self):
        for settings in (Settings("other", "", ("localhost",), ("http://localhost",)),
                         Settings("private", "https://evil.example", ("testserver",), ("https://testserver",)),
                         Settings("preview", "", ("*",), ("http://localhost",)),
                         Settings("preview", "", ("public.example",), ("https://public.example",))):
            with self.assertRaises(ValueError):
                settings.validate()

    def test_default_visible_agents_match_flagship_set_and_enable_auto_route(self):
        expected = [
            "customer-support-escalation",
            "finance-contract-control",
            "document-intake",
            "purchasing-order-assistant",
        ]
        with patch.dict("os.environ", {}, clear=True):
            env_settings = Settings.from_env()
        self.assertEqual(list(env_settings.visible_agents), expected)
        config = self.client.get("/api/config").json()
        self.assertEqual([agent["id"] for agent in config["agents"]], expected)
        self.assertEqual(config["default_agent"], "customer-support-escalation")
        self.assertEqual(
            config["auto_route"],
            {"enabled": True, "id": "auto", "label": "Auto-route", "targets": expected},
        )

    def test_session_reuse_window_defaults_to_25_minutes_and_keeps_env_override_and_bounds(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(Settings.from_env().session_reuse_seconds, 1500)
        with patch.dict("os.environ", {"WORKBENCH_SESSION_REUSE_SECONDS": "90"}, clear=True):
            self.assertEqual(Settings.from_env().session_reuse_seconds, 90)
        with patch.dict("os.environ", {"WORKBENCH_SESSION_REUSE_SECONDS": "3601"}, clear=True):
            with self.assertRaisesRegex(ValueError, "Session reuse"):
                Settings.from_env().validate()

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

    def test_visible_agents_are_explicitly_configurable(self):
        client = TestClient(create_app(replace(self.settings, visible_agents=("finance-contract-control",)), self.gateway))
        self.assertEqual([agent["id"] for agent in client.get("/api/config").json()["agents"]],
                         ["finance-contract-control"])
        response = client.post("/api/reviews", json={**self.body, "agent_id": "finance-contract-control"}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.gateway.review.call_args.args[0]["agent"], "finance-contract-control-agent")
        for visible in ((), ("missing",)):
            with self.assertRaises(ValueError):
                create_app(replace(self.settings, visible_agents=visible), self.gateway)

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


def parse_sse(text):
    """Parse an SSE body into a list of (event_name, parsed_data) tuples and comment lines."""
    events, comments = [], []
    event_name, data_lines = None, []
    for line in text.splitlines():
        if not line:
            if event_name is not None or data_lines:
                events.append((event_name or "message", json.loads("\n".join(data_lines))))
                event_name, data_lines = None, []
            continue
        if line.startswith(":"):
            comments.append(line[1:].strip())
        elif line.startswith("event:"):
            event_name = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data_lines.append(line.split(":", 1)[1].lstrip())
    if event_name is not None or data_lines:
        events.append((event_name or "message", json.loads("\n".join(data_lines))))
    return events, comments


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
            from app import _SlotLease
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


class FoundryGatewayTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    async def test_reviews_reuse_one_credential_project_and_connection_pool(self):
        response = SimpleNamespace(status="completed", output_text="Finding", model_dump=lambda: {"output": []})
        openai_client = MagicMock()
        openai_client.responses.create = AsyncMock(return_value=response)
        project, credential, pool = MagicMock(close=AsyncMock()), MagicMock(close=AsyncMock()), MagicMock(aclose=AsyncMock())
        project.get_openai_client.return_value = openai_client
        project_class, credential_class = MagicMock(return_value=project), MagicMock(return_value=credential)
        modules = {
            "azure.ai.projects.aio": SimpleNamespace(AIProjectClient=project_class),
            "azure.identity.aio": SimpleNamespace(ManagedIdentityCredential=credential_class),
            "openai": SimpleNamespace(DefaultAsyncHttpxClient=MagicMock(return_value=pool)),
        }
        settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                            ("testserver",), ("https://testserver",))
        gateway = FoundryGateway(settings)
        with patch.dict(sys.modules, modules):
            for agent in ("finance-contract-control-agent", "document-intake-agent"):
                self.assertEqual(await gateway.review({"agent": agent}, "Review"), ("completed", "Finding", []))
        project_class.assert_called_once_with(endpoint=settings.endpoint, credential=credential, allow_preview=True)
        credential_class.assert_called_once()
        self.assertEqual([call.kwargs for call in project.get_openai_client.call_args_list], [
            {"agent_name": agent, "timeout": settings.timeout, "max_retries": 0, "http_client": pool}
            for agent in ("finance-contract-control-agent", "document-intake-agent")
        ])
        openai_client.responses.create.assert_awaited_with(input="Review", store=False, stream=False)
        openai_client.close.assert_not_called()
        await gateway.close()
        pool.aclose.assert_awaited_once()
        project.close.assert_awaited_once()
        credential.close.assert_awaited_once()
        await gateway.close()
        pool.aclose.assert_awaited_once()

    @staticmethod
    def check_gateway(token_error=None, read_error=None):
        credential, project = MagicMock(), MagicMock()
        credential.__aenter__ = AsyncMock(return_value=credential)
        credential.__aexit__ = AsyncMock(return_value=None)
        project.__aenter__ = AsyncMock(return_value=project)
        project.__aexit__ = AsyncMock(return_value=None)
        credential.get_token = AsyncMock(side_effect=token_error)
        project.agents.get = AsyncMock(side_effect=read_error)
        modules = {
            "azure.ai.projects.aio": SimpleNamespace(AIProjectClient=MagicMock(return_value=project)),
            "azure.identity.aio": SimpleNamespace(ManagedIdentityCredential=MagicMock(return_value=credential)),
        }
        settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                            ("testserver",), ("https://testserver",))
        return FoundryGateway(settings), credential, project, patch.dict(sys.modules, modules)

    async def test_check_times_the_sign_in_and_the_agent_reads_separately(self):
        gateway, credential, project, modules = self.check_gateway()
        timings = {}
        with modules:
            await gateway.check([{"agent": "one"}, {"agent": "two"}], timings)
        credential.get_token.assert_awaited_once_with("https://ai.azure.com/.default")
        self.assertEqual([call.args for call in project.agents.get.await_args_list], [("one",), ("two",)])
        self.assertEqual(timings["stage"], "read")
        self.assertGreaterEqual(timings["token_ms"], 0)
        self.assertGreaterEqual(timings["read_ms"], 0)

    async def test_check_names_the_step_that_failed(self):
        gateway, _, project, modules = self.check_gateway(read_error=RuntimeError("stalled"))
        timings = {}
        with modules, self.assertRaises(RuntimeError):
            await gateway.check([{"agent": "one"}], timings)
        self.assertEqual(timings["stage"], "read")
        self.assertIn("token_ms", timings)
        self.assertIn("read_ms", timings)

        gateway, _, project, modules = self.check_gateway(token_error=RuntimeError("no token"))
        timings = {}
        with modules, self.assertRaises(RuntimeError):
            await gateway.check([{"agent": "one"}], timings)
        self.assertEqual(timings["stage"], "token")
        self.assertIn("token_ms", timings)
        self.assertNotIn("read_ms", timings)
        project.agents.get.assert_not_awaited()

    async def test_filtered_response_raises_without_caching_session(self):
        for response in (
            SimpleNamespace(status="incomplete", incomplete_details={"reason": "content_filter"},
                            output_text="", model_extra={"agent_session_id": "sess-1"},
                            model_dump=lambda: {"output": []}),
            SimpleNamespace(status="failed", error={"code": "content_filter"},
                            output_text="", model_extra={"agent_session_id": "sess-2"},
                            model_dump=lambda: {"output": []}),
        ):
            with self.subTest(status=response.status):
                openai_client = MagicMock()
                openai_client.responses.create = AsyncMock(return_value=response)
                project = MagicMock()
                project.get_openai_client.return_value = openai_client
                settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                                    ("testserver",), ("https://testserver",))
                gateway = FoundryGateway(settings)
                with patch.object(gateway, "_review_project", return_value=project):
                    with self.assertRaises(ContentFilterBlocked):
                        await gateway.review({"agent": "customer-support-escalation-agent"}, "Review",
                                             thread="0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b")
                self.assertEqual(openai_client.responses.create.await_count, 1)
                self.assertEqual(gateway._sessions, {})

    async def test_check_works_without_a_timings_dict(self):
        gateway, _, project, modules = self.check_gateway()
        with modules:
            await gateway.check([{"agent": "one"}])
        project.agents.get.assert_awaited_once_with("one")

    async def test_check_probes_every_agent_individually_and_preserves_safe_per_agent_breakdown(self):
        gateway, _, project, modules = self.check_gateway()
        project.agents.get = AsyncMock(side_effect=[TimeoutError("secret token details"), None])
        timings = {}
        agents = [
            {"id": "support", "agent": "support-agent", "agent_kind": "hosted"},
            {"id": "intake", "agent": "intake-agent", "agent_kind": "prompt"},
        ]
        with modules, self.assertRaises(TimeoutError):
            await gateway.check(agents, timings)
        self.assertEqual([call.args for call in project.agents.get.await_args_list], [("support-agent",), ("intake-agent",)])
        self.assertEqual(len(timings["agents"]), 2)
        first, second = timings["agents"]
        self.assertEqual((first["id"], first["agent"], first["kind"], first["status"], first["error_type"]),
                         ("support", "support-agent", "hosted", "unavailable", "TimeoutError"))
        self.assertNotIn("secret", json.dumps(timings))
        self.assertEqual((second["id"], second["agent"], second["kind"], second["status"]),
                         ("intake", "intake-agent", "prompt", "ready"))
        self.assertNotIn("error_type", second)
        self.assertGreaterEqual(first["elapsed_ms"], 0)
        self.assertGreaterEqual(second["elapsed_ms"], 0)

    def session_gateway(self, responses, reuse_seconds=600):
        openai_client = MagicMock()
        openai_client.responses.create = AsyncMock(side_effect=[SimpleNamespace(
            status=status, output_text="Finding", model_dump=lambda: {"output": []},
            model_extra={"agent_session_id": session_id},
        ) for status, session_id in responses])
        project = MagicMock(close=AsyncMock())
        project.get_openai_client.return_value = openai_client
        modules = {
            "azure.ai.projects.aio": SimpleNamespace(AIProjectClient=MagicMock(return_value=project)),
            "azure.identity.aio": SimpleNamespace(ManagedIdentityCredential=MagicMock(return_value=MagicMock(close=AsyncMock()))),
            "openai": SimpleNamespace(DefaultAsyncHttpxClient=MagicMock(return_value=MagicMock(aclose=AsyncMock()))),
        }
        settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                            ("testserver",), ("https://testserver",), session_reuse_seconds=reuse_seconds)
        return FoundryGateway(settings), openai_client, patch.dict(sys.modules, modules)

    @staticmethod
    def sent_sessions(openai_client):
        return [(call.kwargs.get("extra_body") or {}).get("agent_session_id")
                for call in openai_client.responses.create.await_args_list]

    async def test_chat_thread_reuses_its_session_per_agent(self):
        thread, other = "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b", "1f8b6c1e-2a3d-4e5f-9a7b-1c2d3e4f5a6b"
        gateway, openai_client, modules = self.session_gateway(
            [("completed", "s1"), ("completed", "s1"), ("completed", "s2"), ("completed", "s3"), ("completed", "s4")])
        with modules:
            for agent, chat in (("case", thread), ("case", thread), ("application", thread), ("case", other), ("case", None)):
                await gateway.review({"agent": agent}, "Review", thread=chat)
        self.assertEqual(self.sent_sessions(openai_client), [None, "s1", None, None, None])
        openai_client.responses.create.assert_awaited_with(input="Review", store=False, stream=False)
        await gateway.close()
        self.assertEqual(gateway._sessions, {})

    async def test_prompt_agent_skips_hosted_sandbox_session_reuse(self):
        thread = "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"
        gateway, openai_client, modules = self.session_gateway(
            [("completed", "s1"), ("completed", "s2")])
        prompt_agent = {"agent": "document-intake-prompt-agent", "agent_kind": "prompt"}
        with modules:
            await gateway.review(prompt_agent, "First turn", thread=thread)
            await gateway.review(prompt_agent, "Second turn", thread=thread)
        self.assertEqual(self.sent_sessions(openai_client), [None, None])
        self.assertEqual(gateway._sessions, {})
        await gateway.close()

    async def test_session_is_dropped_after_failure_expiry_or_when_disabled(self):
        thread = "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"
        gateway, openai_client, modules = self.session_gateway(
            [("completed", "s1"), ("failed", "s1"), ("completed", "s2"), ("completed", "s3")])
        now = [100.0]
        with modules, patch("app.time", SimpleNamespace(monotonic=lambda: now[0])):
            for elapsed in (0, 0, 0, 600):
                now[0] += elapsed
                await gateway.review({"agent": "case"}, "Review", thread=thread)
        self.assertEqual(self.sent_sessions(openai_client), [None, "s1", None, None])

        gateway, openai_client, modules = self.session_gateway([("completed", "s1"), ("completed", "s2")], reuse_seconds=0)
        with modules:
            for _ in range(2):
                await gateway.review({"agent": "case"}, "Review", thread=thread)
        self.assertEqual(self.sent_sessions(openai_client), [None, None])
        self.assertEqual(gateway._sessions, {})

    async def test_reused_sessions_are_bounded(self):
        gateway, _, modules = self.session_gateway([("completed", f"s{index}") for index in range(4)])
        with modules, patch("app.MAX_REUSED_SESSIONS", 2):
            for index in range(4):
                await gateway.review({"agent": "case"}, "Review", thread=f"{index}f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b")
        self.assertEqual([session for session, _ in gateway._sessions.values()], ["s2", "s3"])

    async def test_restart_rebuilds_clients_and_sends_full_history_without_old_session(self):
        gateway, client, modules = self.session_gateway([("completed", "old"), ("completed", "new")])
        prompt = [{"role": "user", "content": "Fictional input"},
                  {"role": "assistant", "content": "Finding"},
                  {"role": "user", "content": "Follow up"}]
        with modules:
            await gateway.review({"agent": "case"}, "Fictional input", thread="chat")
            await gateway.close()
            restarted = FoundryGateway(gateway.settings)
            await restarted.review({"agent": "case"}, prompt, thread="chat")
            await restarted.close()
        self.assertEqual(self.sent_sessions(client), [None, None])
        client.responses.create.assert_awaited_with(input=prompt, store=False, stream=False)
        self.assertEqual(gateway._sessions, {})
        self.assertEqual(restarted._sessions, {})

    async def test_overlapping_requests_never_lease_the_same_session(self):
        for completion_order in ((0, 1), (1, 0)):
            with self.subTest(completion_order=completion_order):
                gateway, client, modules = self.session_gateway([("completed", "initial")])
                entered = [asyncio.Event(), asyncio.Event()]
                finished = [asyncio.Event(), asyncio.Event()]
                prompts = [
                    [{"role": "user", "content": "First"}, {"role": "assistant", "content": "Finding"},
                     {"role": "user", "content": f"Follow up {index}"}] for index in range(2)
                ]

                async def respond(*, input, prompts=prompts, entered=entered, finished=finished, **kwargs):
                    index = prompts.index(input)
                    entered[index].set()
                    await finished[index].wait()
                    return SimpleNamespace(status="completed", output_text="Finding", model_dump=lambda: {"output": []},
                                           model_extra={"agent_session_id": ("initial", "separate")[index]})

                with modules:
                    await gateway.review({"agent": "case"}, "First", thread="chat")
                    client.responses.create.side_effect = respond
                    first = asyncio.create_task(gateway.review({"agent": "case"}, prompts[0], thread="chat"))
                    await asyncio.wait_for(entered[0].wait(), 1)
                    second = asyncio.create_task(gateway.review({"agent": "case"}, prompts[1], thread="chat"))
                    await asyncio.wait_for(entered[1].wait(), 1)
                    tasks = [first, second]
                    for index in completion_order:
                        finished[index].set()
                        await tasks[index]
                self.assertEqual(self.sent_sessions(client), [None, "initial", None])
                for call, prompt in zip(client.responses.create.await_args_list[1:], prompts, strict=True):
                    self.assertEqual(call.kwargs["input"], prompt)
                    self.assertFalse(call.kwargs["store"])
                self.assertEqual(len(gateway._sessions), 1)
                self.assertEqual(gateway._sessions[("chat", "case")][0],
                                 ("initial", "separate")[completion_order[-1]])

    async def test_exception_and_cancellation_discard_only_the_leased_session(self):
        for error in (RuntimeError("sensitive dependency message"), asyncio.CancelledError()):
            with self.subTest(error=type(error).__name__):
                gateway, client, modules = self.session_gateway([("completed", "s1"), ("completed", "other")])
                with modules:
                    await gateway.review({"agent": "case"}, "First", thread="chat")
                    await gateway.review({"agent": "case"}, "Other", thread="other-chat")
                    client.responses.create.side_effect = error
                    with self.assertRaises(type(error)):
                        await gateway.review({"agent": "case"}, "Follow up", thread="chat")
                    self.assertNotIn(("chat", "case"), gateway._sessions)
                    self.assertEqual(gateway._sessions[("other-chat", "case")][0], "other")
                    client.responses.create.side_effect = None
                    client.responses.create.return_value = SimpleNamespace(
                        status="completed", output_text="Finding", model_dump=lambda: {"output": []}, model_extra={})
                    await gateway.review({"agent": "case"}, "Retry", thread="chat")
                self.assertEqual(self.sent_sessions(client), [None, None, "s1", None])
                self.assertEqual(client.responses.create.await_count, 4)

    async def test_streaming_review_consumes_deltas_and_caches_session(self):
        final = SimpleNamespace(
            status="completed", output_text="Hello world",
            model_dump=lambda: {"output": []}, model_extra={"agent_session_id": "sess-stream"},
        )

        class FakeStream:
            def __init__(self):
                self._events = [
                    SimpleNamespace(type="response.output_text.delta", delta="Hello "),
                    SimpleNamespace(type="response.output_text.delta", delta="world"),
                    SimpleNamespace(type="response.completed", response=final),
                ]
                self.closed = False

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                self.closed = True

            def __aiter__(self):
                return self

            async def __anext__(self):
                if not self._events:
                    raise StopAsyncIteration
                return self._events.pop(0)

        stream = FakeStream()
        openai_client = MagicMock()
        openai_client.responses.create = AsyncMock(return_value=stream)
        project = MagicMock()
        project.get_openai_client.return_value = openai_client
        settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                            ("testserver",), ("https://testserver",))
        gateway = FoundryGateway(settings)
        seen = []

        async def on_event(payload):
            seen.append(payload)

        with patch.object(gateway, "_review_project", return_value=project):
            status, text, output = await gateway.review(
                {"agent": "customer-support-escalation-agent"}, "Review",
                thread="0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b", on_event=on_event,
            )
        self.assertEqual((status, text, output), ("completed", "Hello world", []))
        self.assertEqual(seen, [{"type": "delta", "text": "Hello "}, {"type": "delta", "text": "world"}])
        self.assertTrue(stream.closed)
        openai_client.responses.create.assert_awaited_once_with(input="Review", store=False, stream=True)
        self.assertEqual(gateway._sessions[("0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b", "customer-support-escalation-agent")][0],
                         "sess-stream")

    async def test_gateway_review_collapses_duplicate_hosted_output_streaming_and_non_streaming(self):
        single = "## Result\nAccount ACCT-DEMO-4091 requires VP Customer Success approval for $750."
        doubled = single + single
        dup_output = [{
            "type": "message",
            "role": "assistant",
            "content": [
                {"type": "output_text", "text": single},
                {"type": "output_text", "text": single},
            ],
        }]

        # Non-streaming duplicate output items + text.
        non_stream_final = SimpleNamespace(
            status="completed", output_text=doubled, model="gpt-4.1-mini",
            usage={"input_tokens": 30, "output_tokens": 20, "total_tokens": 50},
            model_dump=lambda: {"output": dup_output}, model_extra={},
        )
        openai_client = MagicMock()
        openai_client.responses.create = AsyncMock(return_value=non_stream_final)
        project = MagicMock()
        project.get_openai_client.return_value = openai_client
        settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                            ("testserver",), ("https://testserver",))
        gateway = FoundryGateway(settings)
        usage_records = []
        with patch.object(gateway, "_review_project", return_value=project):
            status, text, _ = await gateway.review(
                {"agent": "customer-support-escalation-agent"}, "Review", usage=usage_records,
            )
        self.assertEqual((status, text), ("completed", single))
        self.assertEqual(usage_records[0]["reported_model"], "gpt-4.1-mini")

        # Streaming trailing full-text replay delta (unpatched hosted container shape).
        class ReplayStream:
            def __init__(self):
                self._events = [
                    SimpleNamespace(type="response.output_text.delta", item_id="msg_1", content_index=0, delta=single[:30]),
                    SimpleNamespace(type="response.output_text.delta", item_id="msg_1", content_index=0, delta=single[30:]),
                    SimpleNamespace(type="response.output_text.delta", item_id="msg_1", content_index=0, delta=single),
                    SimpleNamespace(type="response.completed", response=non_stream_final),
                ]

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            def __aiter__(self):
                return self

            async def __anext__(self):
                if not self._events:
                    raise StopAsyncIteration
                return self._events.pop(0)

        openai_client.responses.create = AsyncMock(return_value=ReplayStream())
        seen = []

        async def on_event(payload):
            seen.append(payload)

        with patch.object(gateway, "_review_project", return_value=project):
            status, text, _ = await gateway.review(
                {"agent": "customer-support-escalation-agent"}, "Review", on_event=on_event,
            )
        self.assertEqual((status, text), ("completed", single))
        self.assertEqual("".join(event["text"] for event in seen if event["type"] == "delta"), single)

    async def test_gateway_review_retries_flattened_history_and_logs_structured_incomplete_on_turn2(self):
        class EventStream:
            def __init__(self, events):
                self._events = list(events)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            def __aiter__(self):
                return self

            async def __anext__(self):
                if not self._events:
                    raise StopAsyncIteration
                return self._events.pop(0)

        failed_turn2 = SimpleNamespace(
            status="failed",
            output_text="",
            model="",
            error={"code": "server_error", "message": "sensitive upstream text"},
            incomplete_details=None,
            usage=None,
            model_dump=lambda: {"output": [{"type": "reasoning"}]},
            model_extra={},
        )
        recovered_turn2 = SimpleNamespace(
            status="completed",
            output_text="",
            model="customer-support-escalation-agent:4",
            usage={"input_tokens": 40, "output_tokens": 25, "total_tokens": 65},
            model_dump=lambda: {
                "output": [{
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "VP Customer Success must approve credits over $500."}],
                }],
            },
            model_extra={"agent_session_id": "sess-turn2-recovered"},
        )
        turn2_history = [
            {"role": "user", "content": "Check account ACCT-DEMO-4091 for Northwind Logistics."},
            {"role": "assistant", "content": "Northwind Logistics is Enterprise Premier."},
            {"role": "user", "content": "Can I approve a $750 credit today?"},
        ]

        openai_client = MagicMock()
        openai_client.responses.create = AsyncMock(side_effect=[
            EventStream([SimpleNamespace(type="response.failed", response=failed_turn2)]),
            EventStream([
                SimpleNamespace(type="response.output_text.delta", item_id="m2", content_index=0, delta="VP Customer Success must approve credits over $500."),
                SimpleNamespace(type="response.completed", response=recovered_turn2),
            ]),
        ])
        project = MagicMock()
        project.get_openai_client.return_value = openai_client
        settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                            ("testserver",), ("https://testserver",))
        gateway = FoundryGateway(settings)
        thread_id = "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"
        gateway._keep_session((thread_id, "customer-support-escalation-agent"), "sess-turn1", time.monotonic())

        seen_events = []
        usage_records = []

        async def on_event(payload):
            seen_events.append(payload)

        with patch.object(gateway, "_review_project", return_value=project), \
                patch.object(gateway, "_delete_session", new_callable=AsyncMock) as delete_session, \
                self.assertLogs("uvicorn.error", level="WARNING") as logs:
            status, text, _ = await gateway.review(
                {"agent": "customer-support-escalation-agent"},
                turn2_history,
                thread=thread_id,
                usage=usage_records,
                on_event=on_event,
            )
            await asyncio.gather(*gateway._discarding)

        self.assertEqual(status, "completed")
        self.assertEqual(text, "VP Customer Success must approve credits over $500.")
        delete_session.assert_awaited_once_with("customer-support-escalation-agent", "sess-turn1")
        self.assertEqual(seen_events[0], {"type": "reset"})
        self.assertEqual(seen_events[1], {"type": "delta", "text": "VP Customer Success must approve credits over $500."})
        calls = openai_client.responses.create.await_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].kwargs["input"], turn2_history)
        self.assertEqual(calls[0].kwargs.get("extra_body"), {"agent_session_id": "sess-turn1"})
        self.assertIsInstance(calls[1].kwargs["input"], str)
        self.assertIn("Conversation history", calls[1].kwargs["input"])
        self.assertIn("Can I approve a $750 credit today?", calls[1].kwargs["input"])
        self.assertNotIn("extra_body", calls[1].kwargs)
        self.assertEqual(gateway._sessions[(thread_id, "customer-support-escalation-agent")][0], "sess-turn2-recovered")
        self.assertTrue(all(rec["model_status"] == "not_reported" for rec in usage_records))

        incomplete_events = [
            json.loads(record.getMessage())
            for record in logs.records
            if record.getMessage().startswith("{")
            and json.loads(record.getMessage()).get("event") == "workbench_hosted_incomplete"
        ]
        self.assertEqual(len(incomplete_events), 1)
        self.assertEqual(incomplete_events[0], {
            "event": "workbench_hosted_incomplete",
            "agent": "customer-support-escalation-agent",
            "status": "failed",
            "incomplete_reason": None,
            "error_code": "server_error",
            "rate_limited": False,
            "output_types": ["reasoning"],
            "had_history": True,
            "reuse": "hit",
            "retrying_flattened": True,
        })
        self.assertNotIn("Northwind", json.dumps(incomplete_events))
        self.assertNotIn("sensitive upstream text", json.dumps(incomplete_events))

        # End-to-end stream_respond succeeds on Turn 2 through the same fallback path.
        openai_client.responses.create = AsyncMock(side_effect=[
            EventStream([SimpleNamespace(type="response.failed", response=failed_turn2)]),
            EventStream([
                SimpleNamespace(type="response.output_text.delta", item_id="m3", content_index=0, delta="Escalated to VP."),
                SimpleNamespace(type="response.completed", response=SimpleNamespace(
                    status="completed", output_text="Escalated to VP.", model="",
                    usage={"input_tokens": 20, "output_tokens": 10, "total_tokens": 30},
                    model_dump=lambda: {"output": []}, model_extra={},
                )),
            ]),
        ])
        from app import _SlotLease
        gate = RateGate(20, 1)
        reviews = ChatReviews(settings, {}, gateway, AsyncMock(), gate, MagicMock(), availability=AsyncMock())
        await gate.slots.acquire()
        lease = _SlotLease(gate.slots)
        fake_request = SimpleNamespace(state=SimpleNamespace(request_id="req-turn2"))
        sse_events = []
        with patch.object(gateway, "_review_project", return_value=project):
            async for chunk in reviews.stream_respond(
                fake_request,
                {
                    "id": "customer-support-escalation",
                    "agent": "customer-support-escalation-agent",
                    "model": "model-router",
                    "tools": {},
                },
                turn2_history,
                lease=lease,
            ):
                event_name = None
                for line in chunk.splitlines():
                    if line.startswith("event: "):
                        event_name = line[7:]
                    elif line.startswith("data: ") and event_name:
                        sse_events.append((event_name, json.loads(line[6:])))
        self.assertEqual(sse_events[-1][0], "done")
        self.assertEqual(sse_events[-1][1]["text"], "Escalated to VP.")
        self.assertEqual(sse_events[-1][1]["model_observation"]["calls"][-1]["model_status"], "not_reported")

    async def test_gateway_review_surfaces_upstream_rate_limit_without_flattened_retry(self):
        from app import ModelBudgetWait

        settings = Settings(
            "private",
            "https://demo.services.ai.azure.com/api/projects/demo",
            ("testserver",),
            ("https://testserver",),
        )
        gateway = FoundryGateway(settings)
        thread_id = "11111111-1111-4111-8111-111111111111"
        gateway._keep_session((thread_id, "customer-support-escalation-agent"), "sess-turn1", time.monotonic())

        rate_limited = SimpleNamespace(
            status="failed",
            output_text="",
            model="",
            incomplete_details=None,
            error=SimpleNamespace(code="rate_limit_exceeded", message="Too many requests (429)"),
            usage=None,
            model_dump=lambda: {"output": []},
            model_extra={},
        )
        openai_client = MagicMock()
        openai_client.responses.create = AsyncMock(return_value=rate_limited)
        project = MagicMock()
        project.get_openai_client.return_value = openai_client

        turn2_history = [
            {"role": "user", "content": "Check Northwind Logistics."},
            {"role": "assistant", "content": "Enterprise Premier."},
            {"role": "user", "content": "Approve $750?"},
        ]
        with (
            patch.object(gateway, "_review_project", return_value=project),
            self.assertLogs("uvicorn.error", level="WARNING") as logs,
            self.assertRaises(ModelBudgetWait) as err,
        ):
            await gateway.review(
                {"id": "customer-support-escalation", "agent": "customer-support-escalation-agent", "tools": {}},
                turn2_history,
                thread=thread_id,
            )
        self.assertGreaterEqual(err.exception.retry_after, 1)
        self.assertEqual(openai_client.responses.create.await_count, 1)
        incomplete_events = [
            json.loads(record.getMessage())
            for record in logs.records
            if record.getMessage().startswith("{")
            and json.loads(record.getMessage()).get("event") == "workbench_hosted_incomplete"
        ]
        self.assertEqual(len(incomplete_events), 1)
        self.assertTrue(incomplete_events[0]["rate_limited"])
        self.assertFalse(incomplete_events[0]["retrying_flattened"])

    async def test_gateway_review_stream_error_retry_and_no_retry_after_partial_text(self):
        class EventStream:
            def __init__(self, events):
                self._events = list(events)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            def __aiter__(self):
                return self

            async def __anext__(self):
                if not self._events:
                    raise StopAsyncIteration
                return self._events.pop(0)

        turn2_history = [
            {"role": "user", "content": "Check ACCT-DEMO-4091."},
            {"role": "assistant", "content": "Enterprise Premier."},
            {"role": "user", "content": "Approve $750?"},
        ]
        stream_err = SimpleNamespace(type="error", error={"code": "invalid_request_error", "message": "reasoning replay"})
        ok_final = SimpleNamespace(
            status="completed", output_text="Recovered after stream error.", model="",
            usage=None, model_dump=lambda: {"output": []}, model_extra={},
        )
        openai_client = MagicMock()
        openai_client.responses.create = AsyncMock(side_effect=[
            EventStream([stream_err]),
            EventStream([
                SimpleNamespace(type="response.output_text.delta", item_id="m4", content_index=0, delta="Recovered after stream error."),
                SimpleNamespace(type="response.completed", response=ok_final),
            ]),
        ])
        project = MagicMock()
        project.get_openai_client.return_value = openai_client
        settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                            ("testserver",), ("https://testserver",))
        gateway = FoundryGateway(settings)

        seen = []

        async def on_event(payload):
            seen.append(payload)

        with patch.object(gateway, "_review_project", return_value=project), \
                self.assertLogs("uvicorn.error", level="WARNING") as logs:
            status, text, _ = await gateway.review(
                {"agent": "customer-support-escalation-agent"}, turn2_history, on_event=on_event,
            )
        self.assertEqual((status, text), ("completed", "Recovered after stream error."))
        self.assertEqual(seen[0], {"type": "reset"})
        self.assertEqual(openai_client.responses.create.await_count, 2)
        incomplete_logs = [
            json.loads(r.getMessage()) for r in logs.records
            if r.getMessage().startswith("{") and json.loads(r.getMessage()).get("event") == "workbench_hosted_incomplete"
        ]
        self.assertEqual(incomplete_logs[0]["error_code"], "invalid_request_error")
        self.assertTrue(incomplete_logs[0]["retrying_flattened"])

        # Mid-stream error AFTER text was already emitted must NOT retry.
        openai_client.responses.create = AsyncMock(side_effect=[
            EventStream([
                SimpleNamespace(type="response.output_text.delta", item_id="m5", content_index=0, delta="Partial "),
                stream_err,
            ]),
        ])
        with patch.object(gateway, "_review_project", return_value=project):
            with self.assertRaisesRegex(RuntimeError, "response_stream_error"):
                await gateway.review(
                    {"agent": "customer-support-escalation-agent"}, turn2_history, on_event=on_event,
                )
        self.assertEqual(openai_client.responses.create.await_count, 1)

        # If flattened retry also returns incomplete with no text, stop after one retry and log retrying_flattened=False.
        still_incomplete = SimpleNamespace(
            status="incomplete", output_text="", model="",
            incomplete_details={"reason": "max_output_tokens"}, error=None,
            usage=None, model_dump=lambda: {"output": [{"type": "reasoning"}]}, model_extra={},
        )
        openai_client.responses.create = AsyncMock(side_effect=[still_incomplete, still_incomplete])
        with patch.object(gateway, "_review_project", return_value=project), \
                self.assertLogs("uvicorn.error", level="WARNING") as retry_logs:
            status, text, _ = await gateway.review(
                {"agent": "customer-support-escalation-agent"}, turn2_history,
            )
        self.assertEqual((status, text), ("incomplete", ""))
        self.assertEqual(openai_client.responses.create.await_count, 2)
        retry_events = [
            json.loads(r.getMessage()) for r in retry_logs.records
            if r.getMessage().startswith("{") and json.loads(r.getMessage()).get("event") == "workbench_hosted_incomplete"
        ]
        self.assertEqual(len(retry_events), 2)
        self.assertEqual(retry_events[0]["retrying_flattened"], True)
        self.assertEqual(retry_events[1]["retrying_flattened"], False)
        self.assertEqual(retry_events[1]["incomplete_reason"], "max_output_tokens")

    async def test_reuse_window_slides_on_each_use_and_ends_after_idle_time(self):
        gateway, client, modules = self.session_gateway(
            [("completed", "s1"), ("completed", None), ("completed", None), ("completed", "s2")])
        now = [100.0]
        with modules, patch("app.time", SimpleNamespace(monotonic=lambda: now[0])):
            agents = self.warm_agents(gateway)
            for moment in (100, 599, 1098, 1698):
                now[0] = moment
                await gateway.review({"agent": "case"}, "Review", thread="chat")
            await asyncio.gather(*gateway._discarding)
        # s1 is 1,598 s old at the last turn but was last used 600 s earlier, so it ends there and not before.
        self.assertEqual(self.sent_sessions(client), [None, "s1", "s1", None])
        self.assertEqual(gateway._sessions[("chat", "case")], ("s2", 1698))
        agents.delete_session.assert_awaited_once_with("case", "s1")

    async def test_session_window_counts_from_the_end_of_the_turn(self):
        gateway, client, modules = self.session_gateway([])
        now = [100.0]

        async def respond(**kwargs):
            now[0] += 500
            return SimpleNamespace(status="completed", output_text="Finding", model_dump=lambda: {"output": []},
                                   model_extra={"agent_session_id": "slow-session"})

        client.responses.create.side_effect = respond
        with modules, patch("app.time", SimpleNamespace(monotonic=lambda: now[0])):
            await gateway.review({"agent": "case"}, "Review", thread="chat")
        self.assertEqual(gateway._sessions[("chat", "case")], ("slow-session", 600.0))

    async def test_a_leased_session_that_is_not_cached_again_is_deleted(self):
        def reply(status, session):
            return SimpleNamespace(status=status, output_text="Finding", model_dump=lambda: {"output": []},
                                   model_extra={"agent_session_id": session})

        cases = {
            "failed turn": (reply("failed", "s1"), ["s1"], None),
            "error": (RuntimeError("sensitive dependency message"), ["s1"], None),
            "cancelled": (asyncio.CancelledError(), ["s1"], None),
            "new session id": (reply("completed", "s2"), ["s1"], "s2"),
            "same session": (reply("completed", "s1"), [], "s1"),
        }
        for name, (outcome, deleted, cached) in cases.items():
            with self.subTest(name):
                gateway, client, modules = self.session_gateway([("completed", "s1")])
                with modules:
                    agents = self.warm_agents(gateway)
                    await gateway.review({"agent": "case"}, "First", thread="chat")
                    client.responses.create.side_effect = [outcome]
                    try:
                        await gateway.review({"agent": "case"}, "Follow up", thread="chat")
                    except (RuntimeError, asyncio.CancelledError):
                        pass
                    await asyncio.gather(*gateway._discarding)
                self.assertEqual(self.sent_sessions(client), [None, "s1"])
                self.assertEqual([call.args for call in agents.delete_session.await_args_list],
                                 [("case", session) for session in deleted])
                self.assertEqual(gateway._sessions.get(("chat", "case"), (None,))[0], cached)

    async def test_a_reused_session_that_fails_is_replaced_once_by_a_new_one(self):
        class UpstreamError(Exception):
            def __init__(self, status=None, body=None, code=None):
                super().__init__("Private upstream detail")
                self.status_code, self.body, self.code = status, body, code

        history = [{"role": "user", "content": "Private question"}, {"role": "assistant", "content": "Finding"},
                   {"role": "user", "content": "Follow up"}]
        gone = UpstreamError(404, code="session_not_found")
        cases = {
            "session gone": (gone, None, True),
            "server error": (UpstreamError(500), None, True),
            "error inside the stream": (UpstreamError(body={"code": "server_error"}), None, True),
            "new session fails too": (gone, gone, True),
            "signed out": (UpstreamError(401), None, False),
            "forbidden": (UpstreamError(403), None, False),
            "rate limited": (UpstreamError(429), None, False),
            "rate limited inside the stream": (UpstreamError(body={"code": "rate_limit_exceeded"}), None, False),
            "upstream timeout": (UpstreamError(504), None, False),
            "content filter": (UpstreamError(400, code="content_filter"), None, False),
            "slow": (TimeoutError(), None, False),
        }
        for name, (problem, second_problem, retried) in cases.items():
            with self.subTest(name):
                gateway, client, modules = self.session_gateway([("completed", "s1")])
                reply = SimpleNamespace(status="completed", output_text="Recovered", model_dump=lambda: {"output": []},
                                        model_extra={"agent_session_id": "s2"})
                with modules, self.assertLogs("uvicorn.error", level="INFO") as logs:
                    agents = self.warm_agents(gateway)
                    await gateway.review({"agent": "case"}, "First", thread="chat")
                    client.responses.create.side_effect = [problem, second_problem or reply]
                    if retried and second_problem is None:
                        self.assertEqual((await gateway.review({"agent": "case"}, history, thread="chat"))[1], "Recovered")
                    else:
                        with self.assertRaises(type(problem)):
                            await gateway.review({"agent": "case"}, history, thread="chat")
                    await asyncio.gather(*gateway._discarding)
                self.assertEqual(self.sent_sessions(client), [None, "s1", None] if retried else [None, "s1"])
                self.assertEqual(client.responses.create.await_args.kwargs["input"], history)
                agents.delete_session.assert_awaited_once_with("case", "s1")
                self.assertEqual(gateway._sessions.get(("chat", "case"), (None,))[0],
                                 "s2" if retried and second_problem is None else None)
                events = [json.loads(record.getMessage()) for record in logs.records]
                retries = [event for event in events if event["event"] == "workbench_session_retry"]
                self.assertEqual(len(retries), int(retried))
                if problem is gone:
                    self.assertEqual(retries, [{"event": "workbench_session_retry", "agent": "case",
                                                "error_type": "UpstreamError", "upstream_status": 404,
                                                "upstream_code": "session_not_found"}])
                self.assertNotIn("Private", " ".join(logs.output))

    async def test_rejected_hosted_history_is_retried_as_text_without_a_session(self):
        class InvalidValueError(Exception):
            status_code = 400
            code = "invalid_value"

        history = [
            {"role": "user", "content": "When did the outage start?"},
            {"role": "assistant", "content": "It started at 09:00 UTC."},
            {"role": "user", "content": "Give me the time again."},
        ]
        final = SimpleNamespace(status="completed", output_text="09:00 UTC", model_dump=lambda: {"output": []},
                                model_extra={"agent_session_id": "s2"}, model="", usage=None)

        async def reply(**kwargs):
            if isinstance(kwargs["input"], list) or kwargs.get("extra_body"):
                raise InvalidValueError("Private upstream detail")

            async def stream():
                yield SimpleNamespace(type="response.completed", response=final)
            return stream()

        for kind, reuse in (("hosted", True), ("hosted", False), ("prompt", False)):
            with self.subTest(kind=kind, reuse=reuse):
                gateway, client, modules = self.session_gateway([])
                client.responses.create.side_effect = reply
                agent = {"agent": "case", "agent_kind": kind}
                with modules, self.assertLogs("uvicorn.error", level="INFO") as logs:
                    agents = self.warm_agents(gateway)
                    if reuse:
                        gateway._keep_session(("chat", "case"), "s1", time.monotonic())
                    if kind == "prompt":
                        with self.assertRaises(InvalidValueError):
                            await gateway.review(agent, history, thread="chat", on_event=AsyncMock())
                    else:
                        status, text, _ = await gateway.review(agent, history, thread="chat", on_event=AsyncMock())
                        self.assertEqual((status, text), ("completed", "09:00 UTC"))
                    await asyncio.gather(*gateway._discarding)
                calls = client.responses.create.await_args_list
                self.assertEqual(calls[0].kwargs["input"], history)
                if kind == "prompt":
                    self.assertEqual(len(calls), 1)
                else:
                    self.assertEqual(self.sent_sessions(client), ["s1" if reuse else None, None])
                    self.assertEqual(
                        calls[1].kwargs["input"],
                        "Conversation history (previous turns, oldest first):\n\n"
                        "User:\nWhen did the outage start?\n\nAssistant:\nIt started at 09:00 UTC.\n\n"
                        "Current user message:\nGive me the time again.",
                    )
                    self.assertEqual(gateway._sessions[("chat", "case")][0], "s2")
                if reuse:
                    agents.delete_session.assert_awaited_once_with("case", "s1")
                else:
                    agents.delete_session.assert_not_awaited()
                self.assertNotIn("Private upstream detail", " ".join(logs.output))

    async def test_a_new_session_retry_that_returns_incomplete_does_not_retry_again(self):
        class MissingSessionError(Exception):
            status_code = 404
            code = "session_not_found"

        gateway, client, modules = self.session_gateway([])
        client.responses.create.side_effect = [
            MissingSessionError(),
            SimpleNamespace(status="failed", output_text="", model_dump=lambda: {"output": []}, model="", usage=None),
        ]
        history = [
            {"role": "user", "content": "First question"},
            {"role": "assistant", "content": "First answer"},
            {"role": "user", "content": "Follow up"},
        ]
        with modules:
            self.warm_agents(gateway)
            gateway._keep_session(("chat", "case"), "s1", time.monotonic())
            status, text, _ = await gateway.review({"agent": "case"}, history, thread="chat")
            await asyncio.gather(*gateway._discarding)
        self.assertEqual((status, text), ("failed", ""))
        self.assertEqual(self.sent_sessions(client), ["s1", None])

    async def test_a_reused_session_is_not_replaced_after_output_reached_the_page(self):
        class UpstreamError(Exception):
            status_code = 500

        async def stream(event):
            yield event
            raise UpstreamError("Private upstream detail")

        for event in (
            SimpleNamespace(type="response.output_text.delta", delta="Partial"),
            SimpleNamespace(type="response.output_item.added", item={"type": "function_call", "name": "lookup"}),
        ):
            with self.subTest(event.type):
                gateway, client, modules = self.session_gateway([("completed", "s1")])
                seen = AsyncMock()
                with modules:
                    self.warm_agents(gateway)
                    await gateway.review({"agent": "case"}, "First", thread="chat")
                    client.responses.create.side_effect = [stream(event)]
                    with self.assertRaises(UpstreamError):
                        await gateway.review({"agent": "case"}, "Follow up", thread="chat", on_event=seen)
                    await asyncio.gather(*gateway._discarding)
                seen.assert_awaited_once()
                self.assertEqual(self.sent_sessions(client), [None, "s1"])

    async def test_a_first_message_stream_error_on_a_warm_session_gets_a_new_session(self):
        async def stream(*events):
            for event in events:
                yield event

        final = SimpleNamespace(status="completed", output_text="Recovered", model_dump=lambda: {"output": []},
                                model_extra={"agent_session_id": "s2"}, model="", usage=None)
        gateway, client, modules = self.session_gateway([])
        client.responses.create.side_effect = [
            stream(SimpleNamespace(type="error", code="server_error", message="Private upstream detail")),
            stream(SimpleNamespace(type="response.completed", response=final)),
        ]
        with modules:
            self.warm_agents(gateway)
            gateway.warm_session({"agent": "case"}, self.WARM_THREAD)
            await asyncio.gather(*gateway._warming.values())
            _, text, _ = await gateway.review(
                {"agent": "case"}, "Review", thread=self.WARM_THREAD, on_event=AsyncMock())
            await asyncio.gather(*gateway._discarding)
        self.assertEqual(text, "Recovered")
        self.assertEqual(self.sent_sessions(client), ["warm-1", None])

    async def test_eviction_recovers_without_history_loss_and_logs_only_counts(self):
        gateway, client, modules = self.session_gateway([("completed", f"private-session-{i}") for i in range(6)])
        now = [100.0]
        prompt = [{"role": "user", "content": "Private fictional prompt"},
                  {"role": "assistant", "content": "Private fictional response"},
                  {"role": "user", "content": "Follow up"}]
        with modules, patch("app.time", SimpleNamespace(monotonic=lambda: now[0])), patch("app.MAX_REUSED_SESSIONS", 2), \
                self.assertLogs("uvicorn.error", level="INFO") as logs:
            for thread in ("private-chat-1", "private-chat-2", "private-chat-3", "private-chat-1"):
                await gateway.review({"agent": "private-agent"}, prompt, thread=thread)
            now[0] += 600
            await gateway.review({"agent": "private-agent"}, prompt, thread="private-chat-1")
            await gateway.review({"agent": "private-agent"}, prompt)
        self.assertEqual(self.sent_sessions(client), [None] * 6)
        self.assertEqual(gateway._sessions, {("private-chat-1", "private-agent"): ("private-session-4", 700)})
        events = [json.loads(record.getMessage()) for record in logs.records]
        self.assertEqual([event["reuse"] for event in events if event["event"] == "workbench_session"],
                         ["miss", "miss", "miss", "miss", "expired", "disabled"])
        self.assertEqual([event for event in events if event["event"] == "workbench_session_eviction"], [
            {"event": "workbench_session_eviction", "expired": 0, "capacity": 1, "cached_sessions": 2},
            {"event": "workbench_session_eviction", "expired": 0, "capacity": 1, "cached_sessions": 2},
            {"event": "workbench_session_eviction", "expired": 1, "capacity": 0, "cached_sessions": 1},
        ])
        self.assertNotIn("private", " ".join(logs.output).lower())
        for call in client.responses.create.await_args_list:
            self.assertEqual(call.kwargs["input"], prompt)
            self.assertFalse(call.kwargs["store"])

    WARM_THREAD = "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"

    @staticmethod
    def warm_agents(gateway, rules=None, session=None):
        """Fake the Foundry agents API on the gateway's project; returns it so tests can check the calls."""
        rules = rules if rules is not None else [{"type": "FixedRatio", "agent_version": "3", "traffic_percentage": 100}]
        agents = SimpleNamespace(
            get=AsyncMock(return_value={"agent_endpoint": {"version_selector": {"version_selection_rules": rules}}}),
            create_session=AsyncMock(return_value=session or {"agent_session_id": "warm-1", "status": "active"}),
            get_session=AsyncMock(), delete_session=AsyncMock(),
        )
        gateway._review_project().agents = agents
        return agents

    async def test_warm_session_is_picked_up_by_the_first_turn_without_a_model_call(self):
        gateway, client, modules = self.session_gateway([("completed", "warm-1")])
        with modules:
            agents = self.warm_agents(gateway)
            self.assertEqual(gateway.warm_session({"agent": "case"}, self.WARM_THREAD), "warming")
            self.assertEqual(gateway.warm_session({"agent": "case"}, self.WARM_THREAD), "warming")
            await asyncio.gather(*gateway._warming.values())
            self.assertEqual(gateway.warm_session({"agent": "case"}, self.WARM_THREAD), "ready")
            client.responses.create.assert_not_awaited()
            await gateway.review({"agent": "case"}, "Review", thread=self.WARM_THREAD)
        agents.create_session.assert_awaited_once()
        self.assertEqual(agents.create_session.await_args.args, ("case",))
        self.assertEqual(dict(agents.create_session.await_args.kwargs["version_indicator"]),
                         {"agent_version": "3", "type": "version_ref"})
        self.assertEqual(self.sent_sessions(client), ["warm-1"])
        self.assertEqual(list(gateway._sessions), [(self.WARM_THREAD, "case")])
        await gateway.close()

    async def test_first_turn_waits_for_a_warm_up_that_is_still_running(self):
        gateway, client, modules = self.session_gateway([("completed", "warm-1")])
        with modules:
            agents = self.warm_agents(gateway)
            release = asyncio.Event()

            async def slow_create(*args, **kwargs):
                await release.wait()
                return {"agent_session_id": "warm-1", "status": "active"}

            agents.create_session.side_effect = slow_create
            gateway.warm_session({"agent": "case"}, self.WARM_THREAD)
            turn = asyncio.create_task(gateway.review({"agent": "case"}, "Review", thread=self.WARM_THREAD))
            await asyncio.sleep(0.05)
            self.assertFalse(turn.done())
            release.set()
            await asyncio.wait_for(turn, 1)
        self.assertEqual(self.sent_sessions(client), ["warm-1"])

    async def test_slow_warm_up_does_not_hold_the_first_turn_forever(self):
        gateway, client, modules = self.session_gateway([("completed", "cold-1")])
        with modules, patch("app.WARM_JOIN_SECONDS", 0.05):
            agents = self.warm_agents(gateway)
            async def hang(*args, **kwargs):
                await asyncio.sleep(5)

            agents.create_session.side_effect = hang
            gateway.warm_session({"agent": "case"}, self.WARM_THREAD)
            await gateway.review({"agent": "case"}, "Review", thread=self.WARM_THREAD)
            await gateway.close()
        self.assertEqual(self.sent_sessions(client), [None])

    async def test_warm_session_skips_what_cannot_reuse_a_session(self):
        gateway, _, modules = self.session_gateway([])
        base = gateway.settings
        with modules:
            agents = self.warm_agents(gateway)
            self.assertEqual(gateway.warm_session({"agent": "intake", "agent_kind": "prompt"}, self.WARM_THREAD), "skipped")
            self.assertEqual(gateway.warm_session({"agent": "case"}, None), "skipped")
            for change in ({"session_warm": False}, {"session_reuse_seconds": 0}, {"mode": "preview"}):
                gateway.settings = replace(base, **change)
                self.assertEqual(gateway.warm_session({"agent": "case"}, self.WARM_THREAD), "skipped", change)
            gateway.settings = base
            gateway._keep_session((self.WARM_THREAD, "case"), "cached", time.monotonic())
            self.assertEqual(gateway.warm_session({"agent": "case"}, self.WARM_THREAD), "ready")
        agents.get.assert_not_awaited()
        agents.create_session.assert_not_awaited()
        self.assertEqual(gateway._warming, {})

    async def test_failed_warm_up_caches_nothing_and_logs_only_the_error_type(self):
        multiple = [{"agent_version": "2", "traffic_percentage": 50}, {"agent_version": "3", "traffic_percentage": 50}]
        cases = {
            "read": lambda agents: setattr(agents.get, "side_effect", RuntimeError("secret detail")),
            "create": lambda agents: setattr(agents.create_session, "side_effect", RuntimeError("secret detail")),
            "not_ready": lambda agents: setattr(
                agents.create_session, "return_value", {"agent_session_id": "bad", "status": "failed"}),
            "split_traffic": lambda agents: setattr(
                agents.get, "return_value", {"agent_endpoint": {"version_selector": {"version_selection_rules": multiple}}}),
        }
        for name, break_it in cases.items():
            with self.subTest(name):
                gateway, client, modules = self.session_gateway([])
                with modules, self.assertLogs("uvicorn.error", level="INFO") as logs:
                    break_it(self.warm_agents(gateway))
                    gateway.warm_session({"agent": "case"}, self.WARM_THREAD)
                    await asyncio.gather(*gateway._warming.values())
                self.assertEqual(gateway._sessions, {})
                self.assertNotIn("secret", " ".join(logs.output))
                self.assertNotIn("bad", " ".join(logs.output))
                event = json.loads(logs.records[-1].getMessage())
                self.assertEqual(event["event"], "workbench_session_warm")
                self.assertNotEqual(event["outcome"], "ready")

    async def test_warm_up_polls_until_ready_and_drops_a_session_a_turn_already_replaced(self):
        gateway, _, modules = self.session_gateway([])
        with modules, patch("app.asyncio.sleep", AsyncMock()):
            agents = self.warm_agents(gateway, session={"agent_session_id": "warm-1", "status": "creating"})
            agents.get_session.return_value = {"agent_session_id": "warm-1", "status": "active"}
            gateway.warm_session({"agent": "case"}, self.WARM_THREAD)
            await asyncio.gather(*gateway._warming.values())
            self.assertEqual(gateway._sessions[(self.WARM_THREAD, "case")][0], "warm-1")
            agents.get_session.assert_awaited_once_with("case", "warm-1")

            agents.create_session.return_value = {"agent_session_id": "warm-2", "status": "active"}
            gateway._sessions[(self.WARM_THREAD, "case")] = ("turn-1", time.monotonic())
            gateway._warming.clear()
            await gateway._warm((self.WARM_THREAD, "case"), {"agent": "case"})
            agents.delete_session.assert_awaited_once_with("case", "warm-2")
            self.assertEqual(gateway._sessions[(self.WARM_THREAD, "case")][0], "turn-1")

    async def test_warm_up_deletes_a_session_it_created_but_could_not_cache(self):
        creating = {"agent_session_id": "stuck", "status": "creating"}
        never = asyncio.Event()

        async def hang(*args):
            await never.wait()

        async def fail(*args):
            raise RuntimeError("secret detail")

        cases = {
            "not_ready": ({"agent_session_id": "bad", "status": "failed"}, None, "bad"),
            "timeout": (creating, hang, "stuck"),
            "error": (creating, fail, "stuck"),
        }
        for name, (session, get_session, expected) in cases.items():
            with self.subTest(name):
                gateway, _, modules = self.session_gateway([])
                with modules, patch("app.asyncio.sleep", AsyncMock()), patch("app.WARM_TIMEOUT_SECONDS", 0.05), \
                        self.assertLogs("uvicorn.error", level="INFO") as logs:
                    agents = self.warm_agents(gateway, session=session)
                    agents.get_session.side_effect = get_session
                    agents.delete_session.side_effect = RuntimeError("secret delete detail")
                    await gateway._warm((self.WARM_THREAD, "case"), {"agent": "case"})
                agents.delete_session.assert_awaited_once_with("case", expected)
                self.assertEqual(gateway._sessions, {})
                output = " ".join(logs.output)
                self.assertIn("workbench_session_delete", output)
                self.assertNotIn("secret", output)

    async def test_close_cancels_a_running_warm_up_and_deletes_its_session(self):
        gateway, _, modules = self.session_gateway([])
        with modules, patch("app.asyncio.sleep", AsyncMock()):
            agents = self.warm_agents(gateway, session={"agent_session_id": "warm-1", "status": "creating"})
            polled, never = asyncio.Event(), asyncio.Event()

            async def hang(*args):
                polled.set()
                await never.wait()

            agents.get_session.side_effect = hang
            gateway.warm_session({"agent": "case"}, self.WARM_THREAD)
            await asyncio.wait_for(polled.wait(), 1)
            await gateway.close()
        agents.delete_session.assert_awaited_once_with("case", "warm-1")

    async def test_dropped_cache_entries_are_deleted_and_close_deletes_the_rest(self):
        gateway, _, modules = self.session_gateway([])
        now = [100.0]
        with modules, patch("app.time", SimpleNamespace(monotonic=lambda: now[0])), patch("app.MAX_REUSED_SESSIONS", 2):
            agents = self.warm_agents(gateway)

            async def deleted():
                await asyncio.gather(*gateway._discarding)
                return sorted(call.args[1] for call in agents.delete_session.await_args_list)

            for index in range(3):
                gateway._keep_session((f"chat-{index}", "case"), f"s{index}", now[0])
            self.assertEqual(await deleted(), ["s0"])
            gateway._keep_session(("chat-2", "case"), "s2b", now[0])
            gateway._keep_session(("chat-3", "case"), "late", now[0] - 600)
            self.assertEqual(await deleted(), ["late", "s0", "s2"])
            now[0] += 600
            gateway._keep_session(("chat-4", "case"), "s4", now[0])
            self.assertEqual(await deleted(), ["late", "s0", "s1", "s2", "s2b"])
            await gateway.close()
        self.assertEqual(await deleted(), ["late", "s0", "s1", "s2", "s2b", "s4"])

    def test_routed_agent_version_follows_the_endpoint_rules(self):
        rule = {"type": "FixedRatio", "agent_version": "7", "traffic_percentage": 100}
        self.assertEqual(routed_agent_version(
            {"agent_endpoint": {"version_selector": {"version_selection_rules": [rule]}}, "versions": {"latest": {"version": "9"}}}), "7")
        self.assertEqual(routed_agent_version({"agent_endpoint": {}, "versions": {"latest": {"version": 9}}}), "9")
        self.assertIsNone(routed_agent_version(
            {"agent_endpoint": {"version_selector": {"version_selection_rules": [rule, rule]}}}))
        self.assertIsNone(routed_agent_version({}))
        self.assertEqual(routed_agent_version(SimpleNamespace(
            agent_endpoint=None, versions=SimpleNamespace(latest=SimpleNamespace(version="4")))), "4")


class LibraryPreviewTests(CapturedLabLogs, unittest.TestCase):
    def setUp(self):
        self.gateway = AsyncMock()
        self.gateway.review.return_value = ("completed", "Finding APP-1", [])
        self.gateway.preview.return_value = ("completed", "Preview answer", [])
        self.settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                                 ("testserver",), ("https://testserver",), unfinished_agents=True,
                                 creation=CreationSettings(False, "test-model", models={"reasoning": "reason-model"}))
        self.client = TestClient(create_app(self.settings, self.gateway))
        self.headers = {"X-Workbench-Request": "1", "Origin": "https://testserver"}

    def test_configuration_reports_preview_capability(self):
        self.assertEqual(self.client.get("/api/config").json()["library_preview"], {
            "enabled": True, "reason": None, "agent": "lab-library-preview",
            "default_model": "test-model", "benchmark_models": ["test-model", "reason-model"],
        })
        for settings, reason, base_url in (
            (replace(self.settings, library_preview=False, extra_benchmark_models=("gpt-4.1",)),
             "not_enabled", "http://testserver"),
            (replace(self.settings, creation=CreationSettings(),
                     model_limits={"gpt-4.1": {"requests_per_minute": 5, "tokens_per_minute": 10000}}),
             "model_not_configured", "http://testserver"),
            (Settings("preview", "", ("localhost",), ("http://localhost",),
                      creation=CreationSettings(False, "test-model"), extra_benchmark_models=("gpt-4.1",)),
             "local_preview", "http://localhost"),
        ):
            config = TestClient(create_app(settings, self.gateway), base_url=base_url).get("/api/config").json()
            self.assertEqual(config["library_preview"], {
                "enabled": False, "reason": reason, "agent": "lab-library-preview",
                "default_model": None, "benchmark_models": [],
            })

    def test_benchmark_models_allowlist_order_deduplication_and_env_validation(self):
        limit = {"requests_per_minute": 10, "tokens_per_minute": 10000}
        settings = replace(
            self.settings,
            creation=CreationSettings(
                False, "model-router",
                models={"reasoning": "gpt-5.4", "extraction": "model-router", "tool_calling": "gpt-4.1-mini"},
            ),
            model_limits={"zeta-model": limit, "gpt-4.1": limit, "gpt-5.4": limit, "alpha-model": limit},
            extra_benchmark_models=("custom-b", "gpt-4.1", "custom-a"),
        )
        self.assertEqual(
            settings.benchmark_models,
            ("model-router", "gpt-5.4", "gpt-4.1-mini", "alpha-model", "gpt-4.1", "zeta-model", "custom-b", "custom-a"),
        )
        config = TestClient(create_app(settings, self.gateway)).get("/api/config").json()["library_preview"]
        self.assertEqual(config["default_model"], "model-router")
        self.assertEqual(config["benchmark_models"], list(settings.benchmark_models))

        with patch.dict("os.environ", {"WORKBENCH_BENCHMARK_MODELS": " gpt-4.1 , gpt-4.1-mini, gpt-4.1 , "}):
            self.assertEqual(Settings.from_env().extra_benchmark_models, ("gpt-4.1", "gpt-4.1-mini"))
        with patch.dict("os.environ", {"WORKBENCH_BENCHMARK_MODELS": "   "}):
            self.assertEqual(Settings.from_env().extra_benchmark_models, ())
        for bad in ("bad model", "../secret", "-leading", "a" * 129):
            with self.subTest(bad=bad), patch.dict("os.environ", {"WORKBENCH_BENCHMARK_MODELS": bad}):
                with self.assertRaisesRegex(ValueError, "WORKBENCH_BENCHMARK_MODELS"):
                    Settings.from_env()
            with self.subTest(direct=bad), self.assertRaisesRegex(ValueError, "WORKBENCH_BENCHMARK_MODELS"):
                create_app(replace(self.settings, extra_benchmark_models=(bad,)), self.gateway)
        with self.assertRaisesRegex(ValueError, "WORKBENCH_BENCHMARK_MODELS"):
            create_app(replace(self.settings, extra_benchmark_models=["gpt-4.1"]), self.gateway)

    def test_preview_model_override_routes_budgets_reasoning_logs_and_observation(self):
        reply = SimpleNamespace(
            status="completed", output_text="Benchmark answer", model="gpt-4.1-2025-04-14",
            usage={"input_tokens": 12, "output_tokens": 5, "total_tokens": 17},
            model_dump=lambda **_: {"output": []},
        )
        router_reply = SimpleNamespace(
            status="completed", output_text="Router answer", model="gpt-4.1-mini-2025-04-14",
            usage={"input_tokens": 10, "output_tokens": 4, "total_tokens": 14},
            model_dump=lambda **_: {"output": []},
        )
        openai_client, project = MagicMock(), MagicMock()
        openai_client.responses.create = AsyncMock(side_effect=[reply, router_reply, router_reply, router_reply])
        project.get_openai_client.return_value = openai_client
        limits = {
            "model-router": {"requests_per_minute": 3, "tokens_per_minute": 100000},
            "reason-model": {"requests_per_minute": 2, "tokens_per_minute": 100000},
            "gpt-4.1": {"requests_per_minute": 1, "tokens_per_minute": 100000},
        }
        creation = CreationSettings(
            False, "model-router",
            models={"reasoning": "reason-model"},
            preview_encrypted_reasoning={"model-router": False, "reason-model": True, "gpt-4.1": True},
        )
        settings = replace(self.settings, creation=creation, model_limits=limits)
        gateway = FoundryGateway(settings)
        client = TestClient(create_app(settings, gateway))

        with patch.object(gateway, "_review_project", return_value=project), \
                self.assertLogs("uvicorn.error", level="INFO") as logs:
            override = client.post(
                "/api/reviews",
                json={"agent_id": "library-finance-contract-control", "input": "Check MSA-DEMO-310", "model": "gpt-4.1"},
                headers=self.headers,
            )
            blocked = client.post(
                "/api/reviews",
                json={"agent_id": "library-finance-contract-control", "input": "Check again", "model": "gpt-4.1"},
                headers=self.headers,
            )
            router_override = client.post(
                "/api/reviews",
                json={"agent_id": "library-finance-contract-control", "input": "Check with router", "model": "model-router"},
                headers=self.headers,
            )
            default_omitted = client.post(
                "/api/reviews",
                json={"agent_id": "library-finance-contract-control", "input": "Check with default"},
                headers=self.headers,
            )
            default_none = client.post(
                "/api/reviews",
                json={"agent_id": "library-finance-contract-control", "input": "Check with null", "model": None},
                headers=self.headers,
            )

        self.assertEqual(override.status_code, 200, override.text)
        self.assertEqual(override.json()["model_observation"]["deployment"], "gpt-4.1")
        self.assertEqual((blocked.status_code, blocked.json()["error"]), (429, "busy"))
        self.assertEqual(router_override.status_code, 200, router_override.text)
        self.assertEqual(router_override.json()["model_observation"]["deployment"], "model-router")
        self.assertEqual(default_omitted.status_code, 200, default_omitted.text)
        self.assertEqual(default_omitted.json()["model_observation"]["deployment"], "reason-model")
        self.assertEqual(default_none.status_code, 200, default_none.text)
        self.assertEqual(default_none.json()["model_observation"]["deployment"], "reason-model")

        calls = openai_client.responses.create.await_args_list
        self.assertEqual([call.kwargs["model"] for call in calls],
                         ["gpt-4.1", "model-router", "reason-model", "reason-model"])
        self.assertEqual(calls[0].kwargs.get("include"), ["reasoning.encrypted_content"])
        self.assertIsNone(calls[1].kwargs.get("include"))
        self.assertEqual(calls[2].kwargs.get("include"), ["reasoning.encrypted_content"])
        self.assertEqual(calls[3].kwargs.get("include"), ["reasoning.encrypted_content"])

        events = [json.loads(record.getMessage()) for record in logs.records if record.getMessage().startswith("{")]
        preview_events = [event for event in events if event.get("event") == "workbench_library_preview"]
        self.assertEqual([event["deployment"] for event in preview_events],
                         ["gpt-4.1", "model-router", "reason-model", "reason-model"])
        busy_events = [event for event in events if event.get("event") == "workbench_model_busy"]
        self.assertEqual([event["deployment"] for event in busy_events], ["gpt-4.1"])

    def test_model_override_rejects_unlisted_invalid_and_non_preview_requests(self):
        created_id = "created-11111111-2222-3333-4444-555555555555"
        created_agent = {
            "id": created_id, "agent": "hosted-custom", "template_id": "document-intake",
            "model": "test-model", "tools": {},
        }
        with patch("app.AgentCreations.resolve_agent", new=AsyncMock(return_value=created_agent)):
            for payload in (
                {"agent_id": "library-document-intake", "input": "Summarize", "model": "unlisted-deployment"},
                {"agent_id": "library-document-intake", "input": "Summarize", "model": ""},
                {"agent_id": "library-document-intake", "input": "Summarize", "model": 42},
                {"agent_id": "library-document-intake", "input": "Summarize", "model": True},
                {"agent_id": "library-document-intake", "input": "Summarize", "model": ["test-model"]},
                {"agent_id": "library-document-intake", "input": "Summarize", "model": "bad model!"},
                {"agent_id": "customer-support-escalation", "input": "Triage SUP-DEMO-8841", "model": "test-model"},
                {"agent_id": created_id, "input": "Summarize", "model": "test-model"},
            ):
                with self.subTest(payload=payload):
                    response = self.client.post("/api/reviews", json=payload, headers=self.headers)
                    self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_request"))
        self.gateway.preview.assert_not_called()
        self.gateway.review.assert_not_called()

        allowed = self.client.post(
            "/api/reviews",
            json={"agent_id": "customer-support-escalation", "input": "Triage SUP-DEMO-8841", "model": None},
            headers=self.headers,
        )
        self.assertEqual(allowed.status_code, 200)
        self.gateway.review.assert_awaited_once()

    def test_preview_chat_uses_template_binding_without_publishing(self):
        response = self.client.post("/api/reviews", json={"agent_id": "library-document-intake", "input": "Summarize"},
                                    headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["agent"], "lab-library-preview")
        self.assertEqual(response.json()["text"], "Preview answer")
        agent = self.gateway.preview.call_args.args[0]
        self.assertEqual((agent["template_id"], agent["preview"]), ("document-intake", True))
        self.gateway.review.assert_not_called()

    def test_preview_api_uses_router_and_profile_override_with_separate_budgets(self):
        response = SimpleNamespace(status="completed", output_text="Preview", model_dump=lambda **_: {"output": []})
        openai_client, project = MagicMock(), MagicMock()
        openai_client.responses.create = AsyncMock(return_value=response)
        project.get_openai_client.return_value = openai_client
        limits = {name: {"requests_per_minute": 1, "tokens_per_minute": 100000}
                  for name in ("model-router", "reason-model")}
        settings = replace(self.settings, model_limits=limits,
                           creation=CreationSettings(False, "model-router", models={"reasoning": "reason-model"}))
        gateway = FoundryGateway(settings)
        client = TestClient(create_app(settings, gateway))
        with patch.object(gateway, "_review_project", return_value=project):
            for agent in ("library-document-intake", "library-finance-contract-control"):
                body = {"agent_id": agent, "input": "Summarize"}
                self.assertEqual(client.post("/api/reviews", json=body, headers=self.headers).status_code, 200)
                blocked = client.post("/api/reviews", json=body, headers=self.headers)
                self.assertEqual((blocked.status_code, blocked.json()["error"]), (429, "busy"))
        calls = openai_client.responses.create.await_args_list
        self.assertEqual([call.kwargs["model"] for call in calls], ["model-router", "reason-model"])
        self.assertTrue(all(call.kwargs["store"] is False for call in calls))

    def test_preview_api_uses_selected_deployment_capability_through_the_tool_loop(self):
        call = {
            "type": "function_call", "call_id": "lookup-1", "name": "lookup_vendor_contract",
            "arguments": json.dumps({"contract_id": "MSA-DEMO-310"}),
        }
        cases = (
            ("model-router", False),
            ("fixed-alias", False),
            ("reason-model", True),
            ("unknown-router", True),
        )
        for deployment, include in cases:
            with self.subTest(deployment=deployment):
                first = SimpleNamespace(status="completed", output_text="", model="gpt-4.1",
                                        usage={"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
                                        model_dump=lambda **_: {"output": [call]})
                second = SimpleNamespace(status="completed", output_text="Preview", model="gpt-4.1-mini",
                                         usage={"input_tokens": 20, "output_tokens": 3, "total_tokens": 23},
                                         model_dump=lambda **_: {"output": []})
                openai_client, project = MagicMock(), MagicMock()
                openai_client.responses.create = AsyncMock(side_effect=[first, second])
                project.get_openai_client.return_value = openai_client
                creation = CreationSettings(
                    False, "model-router", models={"reasoning": deployment},
                    preview_encrypted_reasoning={"model-router": False, "fixed-alias": False, "reason-model": True},
                )
                settings = replace(self.settings, creation=creation)
                gateway = FoundryGateway(settings)
                client = TestClient(create_app(settings, gateway))
                with patch.object(gateway, "_review_project", return_value=project):
                    response = client.post(
                        "/api/reviews",
                        json={"agent_id": "library-finance-contract-control", "input": "Check MSA-DEMO-310"},
                        headers=self.headers,
                    )
                self.assertEqual(response.status_code, 200, response.text)
                self.assertTrue(response.json()["receipts"][0]["verified"])
                self.assertEqual(response.json()["model_observation"], {
                    "deployment": deployment,
                    "calls": [
                        {"reported_model": "gpt-4.1", "model_status": "reported",
                         "usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12,
                                   "cached_tokens": None, "reasoning_tokens": None}},
                        {"reported_model": "gpt-4.1-mini", "model_status": "reported",
                         "usage": {"input_tokens": 20, "output_tokens": 3, "total_tokens": 23,
                                   "cached_tokens": None, "reasoning_tokens": None}},
                    ],
                })
                calls = openai_client.responses.create.await_args_list
                self.assertEqual(len(calls), 2)
                for request in calls:
                    self.assertEqual(request.kwargs["model"], deployment)
                    self.assertFalse(request.kwargs["store"])
                    self.assertTrue(request.kwargs["tools"])
                    self.assertEqual(request.kwargs.get("include"), ["reasoning.encrypted_content"] if include else None)
                self.assertTrue(any(item.get("type") == "function_call_output" for item in calls[1].kwargs["input"]))

    def test_agent_designer_chat_uses_the_preview_path(self):
        response = self.client.post("/api/reviews", json={"agent_id": "library-agent-designer", "input": "Good morning"},
                                    headers=self.headers)
        self.assertEqual(response.status_code, 200)
        agent = self.gateway.preview.call_args.args[0]
        self.assertEqual((agent["template_id"], agent["tools"], agent["preview"]), ("agent-designer", {}, True))
        self.gateway.review.assert_not_called()
        disabled = TestClient(create_app(replace(self.settings, library_preview=False), self.gateway))
        response = disabled.post("/api/reviews", json={"agent_id": "library-agent-designer", "input": "Hi"},
                                 headers=self.headers)
        self.assertEqual((response.status_code, response.json()["error"]), (503, "library_preview_disabled"))

    def test_preview_receipts_are_verified_against_the_preview_binding(self):
        output = [{"type": "function_call", "call_id": "one", "name": "lookup_support_account"},
                  {"type": "function_call_output", "call_id": "one", "output": json.dumps(
                      {"status": "succeeded", "agent": "lab-library-preview", "simulation": True,
                       "output": "ACCT-DEMO-4091"})}]
        self.gateway.preview.return_value = ("completed", "Answer", output)
        response = self.client.post("/api/reviews",
                                    json={"agent_id": "library-customer-support-escalation", "input": "Check ACCT-DEMO-4091"},
                                    headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["receipts"][0]["verified"])

    def test_disabled_or_unknown_previews_are_rejected(self):
        body = {"agent_id": "library-document-intake", "input": "Summarize"}
        disabled = TestClient(create_app(replace(self.settings, library_preview=False), self.gateway))
        response = disabled.post("/api/reviews", json=body, headers=self.headers)
        self.assertEqual((response.status_code, response.json()["error"]), (503, "library_preview_disabled"))
        response = self.client.post("/api/reviews", json={**body, "agent_id": "library-missing"}, headers=self.headers)
        self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_request"))
        self.gateway.preview.assert_not_called()

    def test_unfinished_previews_are_refused_unless_the_operator_allows_them(self):
        hidden = TestClient(create_app(replace(self.settings, unfinished_agents=False), self.gateway))
        body = {"agent_id": "library-finance-contract-control", "input": "Summarize"}
        with patch.dict(TEMPLATE_METADATA["finance-contract-control"], {"availability": "preview"}):
            response = hidden.post("/api/reviews", json=body, headers=self.headers)
            self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_request"))
            self.gateway.preview.assert_not_called()
            response = hidden.post("/api/reviews", json={**body, "agent_id": "library-document-intake"}, headers=self.headers)
            self.assertEqual(response.status_code, 200)

    def test_unfinished_flag_must_be_boolean_and_defaults_off(self):
        self.assertFalse(Settings("preview", "", ("localhost",), ("http://localhost",)).unfinished_agents)
        with self.assertRaisesRegex(ValueError, "Unfinished agent"):
            create_app(replace(self.settings, unfinished_agents="yes"), self.gateway)
        with patch.dict("os.environ", {"WORKBENCH_UNFINISHED_AGENTS_ENABLED": "maybe"}):
            with self.assertRaisesRegex(ValueError, "WORKBENCH_UNFINISHED_AGENTS_ENABLED"):
                Settings.from_env()
        with patch.dict("os.environ", {"WORKBENCH_UNFINISHED_AGENTS_ENABLED": "true"}):
            self.assertTrue(Settings.from_env().unfinished_agents)

    def test_preview_flag_must_be_boolean(self):
        with self.assertRaisesRegex(ValueError, "Library preview enablement"):
            create_app(replace(self.settings, library_preview="yes"), self.gateway)
        with patch.dict("os.environ", {"WORKBENCH_LIBRARY_PREVIEW_ENABLED": "maybe"}):
            with self.assertRaisesRegex(ValueError, "WORKBENCH_LIBRARY_PREVIEW_ENABLED"):
                Settings.from_env()

    def test_budget_alert_status_is_reported_in_private_mode_only(self):
        self.assertIs(self.client.get("/api/config").json()["budget_alerts"], False)
        enabled = replace(self.settings, budget_alerts=True)
        self.assertIs(TestClient(create_app(enabled, self.gateway)).get("/api/config").json()["budget_alerts"],
                      enabled.mode == "private")
        with self.assertRaisesRegex(ValueError, "Budget alert status"):
            create_app(replace(self.settings, budget_alerts="yes"), self.gateway)
        with patch.dict("os.environ", {"WORKBENCH_BUDGET_ALERTS_ENABLED": "maybe"}):
            with self.assertRaisesRegex(ValueError, "WORKBENCH_BUDGET_ALERTS_ENABLED"):
                Settings.from_env()
        with patch.dict("os.environ", {"WORKBENCH_BUDGET_ALERTS_ENABLED": "true"}):
            self.assertIs(Settings.from_env().budget_alerts, True)

    def test_session_warm_flag_is_reported_and_parsed(self):
        self.assertIs(self.client.get("/api/config").json()["session_warm"], True)
        for change in ({"session_warm": False}, {"session_reuse_seconds": 0}):
            self.assertIs(TestClient(create_app(replace(self.settings, **change), self.gateway)).get("/api/config")
                          .json()["session_warm"], False, change)
        with self.assertRaisesRegex(ValueError, "Session warm-up enablement"):
            create_app(replace(self.settings, session_warm="yes"), self.gateway)
        self.assertIs(Settings.from_env().session_warm, True)
        with patch.dict("os.environ", {"WORKBENCH_SESSION_WARM_ENABLED": "false"}):
            self.assertIs(Settings.from_env().session_warm, False)
        with patch.dict("os.environ", {"WORKBENCH_SESSION_WARM_ENABLED": "maybe"}):
            with self.assertRaisesRegex(ValueError, "WORKBENCH_SESSION_WARM_ENABLED"):
                Settings.from_env()

    def test_warm_endpoint_starts_a_background_session_for_a_prebuilt_agent(self):
        self.gateway.warm_session = MagicMock(return_value="warming")
        body = {"agent_id": "customer-support-escalation", "thread": "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"}
        response = self.client.post("/api/warm", json=body, headers=self.headers)
        self.assertEqual((response.status_code, response.json()), (202, {"status": "warming"}))
        agent, thread = self.gateway.warm_session.call_args.args
        self.assertEqual((agent["agent"], thread), ("customer-support-escalation-agent", body["thread"]))
        self.gateway.review.assert_not_awaited()

    def test_warm_endpoint_warms_the_fallback_agent_for_auto_route(self):
        self.gateway.warm_session = MagicMock(return_value="warming")
        body = {"agent_id": "auto", "thread": "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"}
        response = self.client.post("/api/warm", json=body, headers=self.headers)
        self.assertEqual((response.status_code, response.json()), (202, {"status": "warming"}))
        agent, thread = self.gateway.warm_session.call_args.args
        self.assertEqual((agent["agent"], thread), ("customer-support-escalation-agent", body["thread"]))
        self.gateway.warm_session.assert_called_once()
        self.gateway.review.assert_not_awaited()
        self.gateway.classify_intent.assert_not_awaited()

    def test_warm_endpoint_rejects_bad_requests_before_touching_foundry(self):
        self.gateway.warm_session = MagicMock(return_value="warming")
        thread = "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"
        good = {"agent_id": "customer-support-escalation", "thread": thread}
        self.assertEqual(self.client.post("/api/warm", json=good, headers={"X-Workbench-Request": "1", "Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.client.post("/api/warm", json=good, headers={"Origin": "https://testserver"}).status_code, 403)
        for body in ({"agent_id": "customer-support-escalation"}, {**good, "input": "x"}, {**good, "thread": "chat"},
                     {**good, "thread": 5}, {**good, "agent_id": "unknown"}, {**good, "agent_id": "preview-case"},
                     {**good, "agent_id": 7}, ["customer-support-escalation"]):
            response = self.client.post("/api/warm", json=body, headers=self.headers)
            self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_request"), body)
        self.assertEqual(self.client.post("/api/warm", content="{", headers={**self.headers, "Content-Type": "application/json"})
                         .status_code, 400)
        self.gateway.warm_session.assert_not_called()

    def test_warm_endpoint_does_nothing_when_off_and_is_rate_limited(self):
        self.gateway.warm_session = MagicMock(return_value="ready")
        body = {"agent_id": "customer-support-escalation", "thread": "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"}
        preview = replace(self.settings, mode="preview", hosts=("localhost",), origins=("http://localhost",))
        for settings in (replace(self.settings, session_warm=False), preview):
            client = TestClient(create_app(settings, self.gateway), base_url=f"http://{settings.hosts[0]}")
            response = client.post("/api/warm", json=body, headers={"X-Workbench-Request": "1", "Origin": settings.origins[0]})
            self.assertEqual((response.status_code, response.json()), (202, {"status": "skipped"}))
        self.gateway.warm_session.assert_not_called()
        statuses = [self.client.post("/api/warm", json=body, headers=self.headers).status_code for _ in range(11)]
        self.assertEqual(statuses, [202] * 10 + [429])
        self.assertEqual(self.gateway.warm_session.call_count, 10)

    def test_foundry_portal_link_is_built_from_the_project_resource_id(self):
        self.assertIsNone(self.client.get("/api/config").json()["foundry_portal"])
        project = ("/subscriptions/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee/resourceGroups/rg-lab"
                   "/providers/Microsoft.CognitiveServices/accounts/example/projects/test")
        linked = replace(self.settings, foundry_project_id=project)
        self.assertEqual(TestClient(create_app(linked, self.gateway)).get("/api/config").json()["foundry_portal"],
                         "https://ai.azure.com/nextgen/r/qqqqqru7TMyN3e7u7u7u7g,rg-lab,,example,test")
        self.assertIsNone(replace(linked, mode="preview", hosts=("localhost",), origins=("http://localhost",)).foundry_portal)
        for invalid in (project.replace("/projects/test", "/projects/other"), project.replace("example", "another"),
                        project.replace("aaaaaaaa-bbbb", "not-a-guid-0000"), project + "/extra", "https://ai.azure.com"):
            with self.assertRaisesRegex(ValueError, "WORKBENCH_FOUNDRY_PROJECT_ID"):
                create_app(replace(self.settings, foundry_project_id=invalid), self.gateway)
        with patch.dict("os.environ", {"WORKBENCH_FOUNDRY_PROJECT_ID": project}):
            self.assertEqual(Settings.from_env().foundry_project_id, project)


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


class LibraryPreviewGatewayTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    async def test_preview_uses_profile_override_or_default_router(self):
        response = SimpleNamespace(status="completed", output_text="Preview", model_dump=lambda **_: {"output": []})
        openai_client = MagicMock()
        openai_client.responses.create = AsyncMock(return_value=response)
        project, pool = MagicMock(close=AsyncMock()), MagicMock(aclose=AsyncMock())
        project.get_openai_client.return_value = openai_client
        modules = {
            "azure.ai.projects.aio": SimpleNamespace(AIProjectClient=MagicMock(return_value=project)),
            "azure.identity.aio": SimpleNamespace(ManagedIdentityCredential=MagicMock(return_value=MagicMock(close=AsyncMock()))),
            "openai": SimpleNamespace(DefaultAsyncHttpxClient=MagicMock(return_value=pool)),
        }
        settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                            ("testserver",), ("https://testserver",),
                            creation=CreationSettings(False, "model-router", models={"reasoning": "reason-model"}))
        gateway = FoundryGateway(settings)
        agent = {"template_id": "finance-contract-control", "model_profile": "reasoning"}
        with patch.dict(sys.modules, modules):
            self.assertEqual(await gateway.preview(agent, "Summarize"), ("completed", "Preview", []))
            agent["model_profile"] = "extraction"
            self.assertEqual(await gateway.preview(agent, "Summarize"), ("completed", "Preview", []))
        self.assertEqual(project.get_openai_client.call_args.kwargs,
                         {"timeout": settings.timeout, "max_retries": 0, "http_client": pool})
        calls = openai_client.responses.create.await_args_list
        self.assertEqual([call.kwargs["model"] for call in calls], ["reason-model", "model-router"])
        self.assertTrue(all(call.kwargs["store"] is False for call in calls))


def parse_sse_events(body):
    events = []
    for block in body.strip().split("\n\n"):
        event_name, data_lines = None, []
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[len("event: "):]
            elif line.startswith("data: "):
                data_lines.append(line[len("data: "):])
        if event_name is not None:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


class AutoIntentRouterTests(CapturedLabLogs, unittest.TestCase):
    """End-to-end tests for Auto-route direct specialist dispatch and SSE/JSON contract."""

    def setUp(self):
        self.gateway = AsyncMock()
        self.gateway.review.return_value = ("completed", "Direct specialist answer", [])
        self.gateway.classify_intent.return_value = json.dumps(
            {"agent_id": "document-intake", "confidence": "high", "reason": "form extraction request"}
        )
        self.settings = Settings(
            "private",
            "https://example.services.ai.azure.com/api/projects/test",
            ("testserver",),
            ("https://testserver",),
            visible_agents=("customer-support-escalation", "document-intake", "finance-contract-control"),
            creation=CreationSettings(False, "model-router"),
            triage_model="model-router-triage",
        )
        self.client = TestClient(create_app(self.settings, self.gateway))
        self.headers = {"X-Workbench-Request": "1", "Origin": "https://testserver"}

    def test_triage_model_env_and_validation_and_reserved_auto_id(self):
        with patch.dict("os.environ", {"WORKBENCH_TRIAGE_MODEL": "model-router-triage"}):
            self.assertEqual(Settings.from_env().triage_model, "model-router-triage")
        with patch.dict("os.environ", {"WORKBENCH_TRIAGE_MODEL": "   "}):
            self.assertEqual(Settings.from_env().triage_model, "")
        self.assertEqual(Settings.from_env().triage_router_models, ("gpt-4.1-mini",))
        for raw, expected in (("", ()), ("  ", ()), ("gpt-4.1-nano, gpt-4.1-mini,gpt-4.1-nano", ("gpt-4.1-nano", "gpt-4.1-mini"))):
            with self.subTest(raw=raw), patch.dict("os.environ", {"WORKBENCH_TRIAGE_ROUTER_MODELS": raw}):
                self.assertEqual(Settings.from_env().triage_router_models, expected)
        with patch.dict("os.environ", {"WORKBENCH_TRIAGE_ROUTER_MODELS": "bad model"}), \
                self.assertRaisesRegex(ValueError, "WORKBENCH_TRIAGE_ROUTER_MODELS"):
            Settings.from_env()
        with self.assertRaisesRegex(ValueError, "WORKBENCH_TRIAGE_ROUTER_MODELS"):
            create_app(replace(self.settings, triage_router_models=("bad model",)), self.gateway)
        for bad in ("bad model", "../secret", "-leading", "a" * 129):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "WORKBENCH_TRIAGE_MODEL"):
                create_app(replace(self.settings, triage_model=bad), self.gateway)
        agent = self.client.get("/api/config").json()["agents"][0]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "agents.json"
            path.write_text(json.dumps([{**agent, "id": "auto"}]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "reserved"):
                load_agents(path)

    def test_triage_timeout_default_env_override_validation_and_forwarding(self):
        with patch.dict("os.environ", {}, clear=False):
            os.environ.pop("WORKBENCH_TRIAGE_TIMEOUT_SECONDS", None)
            self.assertEqual(Settings.from_env().triage_timeout, 20.0)
        with patch.dict("os.environ", {"WORKBENCH_TRIAGE_TIMEOUT_SECONDS": "   "}):
            self.assertEqual(Settings.from_env().triage_timeout, 20.0)
        with patch.dict("os.environ", {"WORKBENCH_TRIAGE_TIMEOUT_SECONDS": "27.5"}):
            parsed = Settings.from_env()
            parsed.validate()
            self.assertEqual(parsed.triage_timeout, 27.5)
        for bad_env in ("fast", "0", "-5", "61", "nan", "inf"):
            with self.subTest(bad_env=bad_env), patch.dict(
                "os.environ", {"WORKBENCH_TRIAGE_TIMEOUT_SECONDS": bad_env}
            ):
                with self.assertRaisesRegex(ValueError, "WORKBENCH_TRIAGE_TIMEOUT_SECONDS"):
                    Settings.from_env().validate()
        for bad_val in (True, 0, -1.0, 60.5, float("nan"), float("inf")):
            with self.subTest(bad_val=bad_val), self.assertRaisesRegex(
                ValueError, "WORKBENCH_TRIAGE_TIMEOUT_SECONDS"
            ):
                create_app(replace(self.settings, triage_timeout=bad_val), self.gateway)

        # Custom triage_timeout is forwarded to gateway.classify_intent on Auto-route requests.
        custom_client = TestClient(
            create_app(replace(self.settings, triage_timeout=25.0), self.gateway)
        )
        response = custom_client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Extract fields from form FORM-1"},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.gateway.classify_intent.await_args.kwargs["timeout_seconds"], 25.0)

        # Triage timeout is clamped to overall review timeout when triage_timeout > settings.timeout.
        clamped_client = TestClient(
            create_app(replace(self.settings, timeout=12.0, triage_timeout=30.0), self.gateway)
        )
        clamped_response = clamped_client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Extract fields from form FORM-2"},
            headers=self.headers,
        )
        self.assertEqual(clamped_response.status_code, 200)
        self.assertEqual(self.gateway.classify_intent.await_args.kwargs["timeout_seconds"], 12.0)

    def test_config_exposes_auto_route_only_when_two_specialists_are_visible(self):
        config = self.client.get("/api/config").json()
        self.assertEqual(
            config["auto_route"],
            {
                "enabled": True,
                "id": "auto",
                "label": "Auto-route",
                "targets": ["customer-support-escalation", "finance-contract-control", "document-intake"],
            },
        )
        single = TestClient(create_app(
            replace(self.settings, visible_agents=("customer-support-escalation",)), self.gateway
        ))
        self.assertEqual(
            single.get("/api/config").json()["auto_route"],
            {"enabled": False, "id": "auto", "label": "Auto-route", "targets": []},
        )
        rejected = single.post("/api/reviews", json={"agent_id": "auto", "input": "Check this"}, headers=self.headers)
        self.assertEqual((rejected.status_code, rejected.json()["error"]), (409, "auto_route_unavailable"))

    def test_warm_endpoint_accepts_auto_route_only_when_it_is_enabled(self):
        self.gateway.warm_session = MagicMock(return_value="warming")
        body = {"agent_id": "auto", "thread": "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"}
        single = TestClient(create_app(
            replace(self.settings, visible_agents=("customer-support-escalation",)), self.gateway
        ))
        rejected = single.post("/api/warm", json=body, headers=self.headers)
        self.assertEqual((rejected.status_code, rejected.json()["error"]), (409, "auto_route_unavailable"))
        self.gateway.warm_session.assert_not_called()
        accepted = self.client.post("/api/warm", json=body, headers=self.headers)
        self.assertEqual((accepted.status_code, accepted.json()), (202, {"status": "warming"}))
        # The fallback agent is the first visible specialist, never a call to triage.
        self.assertEqual(self.gateway.warm_session.call_args.args[0]["agent"], "customer-support-escalation-agent")
        self.gateway.classify_intent.assert_not_awaited()

    def test_explicit_agent_ids_bypass_triage_with_zero_overhead(self):
        for agent_id, expected_runtime in (
            ("document-intake", "document-intake-prompt-agent"),
            ("finance-contract-control", "finance-contract-control-agent"),
            ("customer-support-escalation", "customer-support-escalation-agent"),
        ):
            with self.subTest(agent_id=agent_id):
                response = self.client.post(
                    "/api/reviews",
                    json={"agent_id": agent_id, "input": "Review this document"},
                    headers=self.headers,
                )
                self.assertEqual(response.status_code, 200)
                body = response.json()
                self.assertEqual(body["agent"], expected_runtime)
                self.assertNotIn("routing", body)
        self.gateway.classify_intent.assert_not_called()

    def test_auto_routes_directly_to_specialists_and_sends_full_prompt_only_to_specialist(self):
        full_doc = "Extract fields from this intake form.\n\n--- Attachment: form.txt ---\n" + ("Budget line item " * 200)
        response = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": full_doc},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["agent"], "document-intake-prompt-agent")
        self.assertEqual(body["routing"]["mode"], "auto")
        self.assertEqual(body["routing"]["target_agent_id"], "document-intake")
        self.assertEqual(body["routing"]["target_label"], "Document Assistant")
        self.assertFalse(body["routing"]["fallback"])
        self.assertIsInstance(body["routing"]["triage_ms"], int)
        # Triage got only bounded excerpt; specialist got the entire document intact.
        triage_excerpt = self.gateway.classify_intent.await_args.args[2]
        self.assertLessEqual(len(triage_excerpt), 400)
        self.assertNotIn("Budget line item", triage_excerpt)
        self.assertEqual(self.gateway.review.await_args.args[0]["agent"], "document-intake-prompt-agent")
        self.assertEqual(self.gateway.review.await_args.args[1], full_doc)

        # Second turn routes directly to finance-contract-control.
        self.gateway.classify_intent.return_value = json.dumps(
            {"agent_id": "finance-contract-control", "confidence": "medium", "reason": "invoice variance"}
        )
        finance_response = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Reconcile this vendor invoice against MSA-DEMO-310"},
            headers=self.headers,
        )
        self.assertEqual(finance_response.status_code, 200)
        finance_body = finance_response.json()
        self.assertEqual(finance_body["agent"], "finance-contract-control-agent")
        self.assertEqual(finance_body["routing"]["target_agent_id"], "finance-contract-control")
        self.assertFalse(finance_body["routing"]["fallback"])

    def test_auto_rejects_model_override_and_falls_back_on_invalid_or_ambiguous_triage(self):
        bad_model = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Check this", "model": "model-router"},
            headers=self.headers,
        )
        self.assertEqual((bad_model.status_code, bad_model.json()["error"]), (400, "invalid_request"))

        for label, side_effect_or_return in (
            ("hallucinated", '{"agent_id":"secret-agent","confidence":"high","reason":"bad"}'),
            ("hidden_specialist", '{"agent_id":"purchasing-order-assistant","confidence":"high","reason":"hidden"}'),
            ("legacy_multi_no_ids", '{"agent_id":"multi","confidence":"high","reason":"both"}'),
            ("malformed", "not-json"),
            ("backend_error", RuntimeError("triage failure")),
            ("timeout", TimeoutError()),
        ):
            with self.subTest(case=label):
                if isinstance(side_effect_or_return, Exception):
                    self.gateway.classify_intent.side_effect = side_effect_or_return
                else:
                    self.gateway.classify_intent.side_effect = None
                    self.gateway.classify_intent.return_value = side_effect_or_return
                response = self.client.post(
                    "/api/reviews",
                    json={"agent_id": "auto", "input": "Check both the form and invoice"},
                    headers=self.headers,
                )
                self.assertEqual(response.status_code, 200)
                body = response.json()
                self.assertEqual(body["agent"], "customer-support-escalation-agent")
                self.assertEqual(body["routing"]["target_agent_id"], "customer-support-escalation")
                self.assertTrue(body["routing"]["fallback"])

    def test_auto_clarifies_ambiguous_or_low_confidence_without_invoking_specialist(self):
        for label, payload in (
            (
                "unclear",
                json.dumps({
                    "agent_id": "unclear",
                    "confidence": "low",
                    "reason": "vague",
                    "clarifying_question": "Do you need invoice reconciliation or support triage?",
                }),
            ),
            (
                "low_confidence",
                json.dumps({"agent_id": "finance-contract-control", "confidence": "low", "reason": "unsure"}),
            ),
        ):
            with self.subTest(case=label):
                self.gateway.review.reset_mock()
                self.gateway.classify_intent.side_effect = None
                self.gateway.classify_intent.return_value = payload
                response = self.client.post(
                    "/api/reviews",
                    json={"agent_id": "auto", "input": "Can you help me with this thing?"},
                    headers=self.headers,
                )
                self.assertEqual(response.status_code, 200)
                body = response.json()
                self.assertEqual(body["agent"], "auto")
                self.assertEqual(body["receipts"], [])
                self.assertEqual(body["routing"]["action"], "clarify")
                self.assertEqual(body["routing"]["target_agent_id"], "auto")
                self.assertFalse(body["routing"]["fallback"])
                self.assertIn("Document Assistant", body["text"])
                self.gateway.review.assert_not_awaited()

        # SSE stream also returns clarify directly without specialist invocation.
        self.gateway.review.reset_mock()
        self.gateway.classify_intent.return_value = json.dumps({
            "agent_id": "unclear",
            "confidence": "medium",
            "reason": "ambiguous",
        })
        stream = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Help please"},
            headers={**self.headers, "Accept": "text/event-stream"},
        )
        self.assertEqual(stream.status_code, 200)
        events = parse_sse_events(stream.text)
        self.assertEqual([name for name, _ in events], ["start", "status", "status", "delta", "done"])
        self.assertEqual(events[2][1]["action"], "clarify")
        self.assertEqual(events[-1][1]["routing"]["action"], "clarify")
        self.gateway.review.assert_not_awaited()

    def test_auto_multi_specialist_fanout_synthesizes_answers_and_merges_receipts(self):
        self.gateway.classify_intent.return_value = json.dumps({
            "agent_id": "multi",
            "agent_ids": ["document-intake", "finance-contract-control"],
            "confidence": "high",
            "reason": "form extraction and invoice reconciliation",
        })

        async def branch_review(agent, prompt, thread=None, usage=None, on_event=None):
            if agent["id"] == "document-intake":
                return "completed", "Extracted vendor name and totals.", []
            return (
                "completed",
                "Invoice exceeds MSA rate cap by $450.",
                [
                    {"type": "function_call", "name": "search_policy_guidance", "call_id": "c-pol"},
                    {
                        "type": "function_call_output",
                        "call_id": "c-pol",
                        "output": json.dumps({
                            "status": "succeeded",
                            "agent": "finance-contract-control-agent",
                            "output": "KB-FIN-001: MSA rate cap policy",
                        }),
                    },
                ],
            )

        self.gateway.review.side_effect = branch_review
        response = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Extract the vendor form and check the invoice variance."},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["agent"], "auto")
        self.assertEqual(body["routing"]["action"], "multi")
        self.assertEqual(body["routing"]["target_agent_ids"], ["document-intake", "finance-contract-control"])
        self.assertFalse(body["routing"]["fallback"])
        self.assertIn("### Document Assistant", body["text"])
        self.assertIn("Extracted vendor name and totals.", body["text"])
        self.assertIn("### Finance & Billing", body["text"])
        self.assertIn("Invoice exceeds MSA rate cap by $450.", body["text"])
        self.assertEqual(len(body["receipts"]), 1)
        self.assertTrue(body["receipts"][0]["verified"])
        self.assertEqual(body["receipts"][0]["tool"], "search_policy_guidance")
        self.assertEqual(body["receipts"][0]["agent"], "finance-contract-control-agent")

        # SSE stream emits multi routed status and synthesized answer.
        stream = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Extract the vendor form and check the invoice variance."},
            headers={**self.headers, "Accept": "text/event-stream"},
        )
        self.assertEqual(stream.status_code, 200)
        events = parse_sse_events(stream.text)
        self.assertEqual([name for name, _ in events], ["start", "status", "status", "delta", "done"])
        self.assertEqual(events[2][1]["action"], "multi")
        self.assertEqual(events[2][1]["agent_ids"], ["document-intake", "finance-contract-control"])
        self.assertEqual(events[-1][1]["routing"]["action"], "multi")

    def test_auto_multi_specialist_partial_failure_is_logged_by_error_type_only(self):
        self.gateway.classify_intent.return_value = json.dumps({
            "agent_id": "multi",
            "agent_ids": ["document-intake", "finance-contract-control"],
            "confidence": "high",
            "reason": "form extraction and invoice reconciliation",
        })
        for failure in (RuntimeError("secret detail"), asyncio.CancelledError()):
            with self.subTest(type(failure).__name__):
                async def branch_review(agent, prompt, thread=None, usage=None, on_event=None, _failure=failure):
                    if agent["id"] == "document-intake":
                        raise _failure
                    return "completed", "Invoice exceeds MSA rate cap by $450.", []

                self.gateway.review.side_effect = branch_review
                with self.assertLogs("uvicorn.error", level="WARNING") as logs:
                    response = self.client.post(
                        "/api/reviews",
                        json={"agent_id": "auto", "input": "Extract the vendor form and check the invoice variance."},
                        headers=self.headers,
                    )
                self.assertEqual(response.status_code, 200)
                text = response.json()["text"]
                self.assertIn("_Unavailable during this turn", text)
                self.assertIn("Invoice exceeds MSA rate cap by $450.", text)
                events = [json.loads(record.getMessage()) for record in logs.records]
                self.assertEqual(
                    [event for event in events if event["event"] == "workbench_multi_specialist_failed"],
                    [{"event": "workbench_multi_specialist_failed", "specialist": "document-intake",
                      "error_type": type(failure).__name__}],
                )
                self.assertNotIn("secret", " ".join(logs.output))

    def test_auto_clarify_reports_triage_usage_and_model_observation(self):
        async def classify_with_usage(model, instructions, excerpt, *, timeout_seconds=10.0, max_output_tokens=220, usage=None):
            if usage is not None:
                usage.append({
                    "input_tokens": 95,
                    "output_tokens": 42,
                    "total_tokens": 137,
                    "cached_tokens": 0,
                    "reasoning_tokens": 0,
                    "reported_model": "gpt-4.1-mini",
                    "model_status": "reported",
                })
            return json.dumps({
                "agent_id": "unclear",
                "confidence": "low",
                "reason": "conversational greeting",
                "clarifying_question": "Of course — happy to chat first! What would you like to explore?",
            })

        self.gateway.classify_intent.side_effect = classify_with_usage
        response = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Can we just chat first?"},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["routing"]["action"], "clarify")
        self.assertIn("happy to chat first", body["text"])
        self.assertEqual(body["usage"]["input_tokens"], 95)
        self.assertEqual(body["usage"]["output_tokens"], 42)
        self.assertEqual(body["usage"]["total_tokens"], 137)
        self.assertEqual(body["model_observation"]["deployment"], "model-router-triage")
        self.assertEqual(body["model_observation"]["calls"][0]["reported_model"], "gpt-4.1-mini")
        self.assertEqual(body["model_observation"]["calls"][0]["model_status"], "reported")

    def test_auto_multi_specialist_scopes_each_branch_without_mutating_caller_prompt(self):
        self.gateway.classify_intent.return_value = json.dumps({
            "agent_id": "multi",
            "agent_ids": ["customer-support-escalation", "finance-contract-control"],
            "confidence": "high",
            "reason": "support outage and invoice dispute",
        })
        seen_prompts = {}

        async def record_review(agent, prompt, thread=None, usage=None, on_event=None):
            seen_prompts[agent["id"]] = prompt
            return "completed", f"Scoped answer from {agent['label']}.", []

        self.gateway.review.side_effect = record_review

        # 1) String prompt scoping
        resp = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Check the SLA breach and the $1,400 billing variance."},
            headers=self.headers,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Customer Support", seen_prompts["customer-support-escalation"])
        self.assertIn("Finance & Billing", seen_prompts["customer-support-escalation"])
        self.assertIn("Check the SLA breach", seen_prompts["customer-support-escalation"])
        self.assertIn("Finance & Billing", seen_prompts["finance-contract-control"])
        self.assertIn("Customer Support", seen_prompts["finance-contract-control"])

        # 2) History list prompt scoping never mutates the caller's prompt list or message dicts
        original_messages = [
            {"role": "user", "content": "Earlier message"},
            {"role": "assistant", "content": "Earlier reply"},
            {"role": "user", "content": "Check both the SLA and the invoice now."},
        ]
        snapshot = json.dumps(original_messages)
        targets = (
            {"id": "customer-support-escalation", "label": "Customer Support"},
            {"id": "finance-contract-control", "label": "Finance & Billing"},
        )
        scoped_support = ChatReviews._scope_multi_prompt(original_messages, targets[0], targets)
        self.assertEqual(json.dumps(original_messages), snapshot)
        self.assertEqual(scoped_support[0]["content"], "Earlier message")
        self.assertIn("You are Customer Support", scoped_support[-1]["content"])
        self.assertIn("Finance & Billing is handling", scoped_support[-1]["content"])
        self.assertTrue(scoped_support[-1]["content"].endswith("Check both the SLA and the invoice now."))

    def test_auto_triage_budget_busy_falls_back_while_specialist_budget_still_returns_429(self):
        limits = {
            "model-router-triage": {"requests_per_minute": 1, "tokens_per_minute": 10000},
            "model-router": {"requests_per_minute": 2, "tokens_per_minute": 100000},
        }
        client = TestClient(create_app(replace(self.settings, model_limits=limits), self.gateway))
        # Turn 1: triage admitted -> direct to document-intake (1/2 on model-router).
        first = client.post("/api/reviews", json={"agent_id": "auto", "input": "Extract form fields"}, headers=self.headers)
        self.assertEqual(first.status_code, 200)
        self.assertFalse(first.json()["routing"]["fallback"])
        # Turn 2: triage budget busy -> clean fallback to default flagship (2/2 on model-router), NOT 429!
        second = client.post("/api/reviews", json={"agent_id": "auto", "input": "Extract form fields"}, headers=self.headers)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.json()["routing"]["fallback"])
        self.assertEqual(second.json()["agent"], "customer-support-escalation-agent")
        # Turn 3: target specialist deployment budget exhausted -> HTTP 429 busy.
        third = client.post("/api/reviews", json={"agent_id": "auto", "input": "Extract form fields"}, headers=self.headers)
        self.assertEqual((third.status_code, third.json()["error"]), (429, "busy"))
        self.assertIn("Retry-After", third.headers)

    def test_auto_sse_emits_routing_and_routed_status_without_leaking_model_or_prompt(self):
        async def review_stream(agent, prompt, thread=None, usage=None, on_event=None):
            if on_event is not None:
                await on_event({"type": "delta", "text": "Extraction complete."})
            return "completed", "Extraction complete.", []

        self.gateway.review.side_effect = review_stream
        response = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Extract my SECRET-PROMPT-42 from the form"},
            headers={**self.headers, "Accept": "text/event-stream"},
        )
        self.assertEqual(response.status_code, 200)
        events = parse_sse_events(response.text)
        names = [name for name, _ in events]
        self.assertEqual(names, ["start", "status", "status", "delta", "done"])
        self.assertEqual(events[1][1], {"phase": "routing", "detail": "Choosing the best specialist..."})
        routed_status = events[2][1]
        self.assertEqual(routed_status["phase"], "routed")
        self.assertEqual(routed_status["agent_id"], "document-intake")
        self.assertEqual(routed_status["agent_label"], "Document Assistant")
        self.assertFalse(routed_status["fallback"])
        self.assertIsInstance(routed_status["elapsed_ms"], int)
        # Never leak internal triage model name or user prompt text in SSE events.
        self.assertNotIn("model-router-triage", response.text)
        self.assertNotIn("SECRET-PROMPT-42", response.text)
        done = events[-1][1]
        self.assertEqual(done["agent"], "document-intake-prompt-agent")
        self.assertEqual(done["routing"]["mode"], "auto")
        self.assertEqual(done["routing"]["target_agent_id"], "document-intake")
        self.assertEqual(done["routing"]["target_label"], "Document Assistant")
        self.assertFalse(done["routing"]["fallback"])

    def test_auto_sse_enforces_target_budget_as_busy_error_event(self):
        limits = {"model-router": {"requests_per_minute": 1, "tokens_per_minute": 100000}}
        client = TestClient(create_app(replace(self.settings, model_limits=limits), self.gateway))
        self.assertEqual(
            client.post("/api/reviews", json={"agent_id": "document-intake", "input": "Warmup"}, headers=self.headers).status_code,
            200,
        )
        stream = client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Extract form fields"},
            headers={**self.headers, "Accept": "text/event-stream"},
        )
        self.assertEqual(stream.status_code, 200)
        events = parse_sse_events(stream.text)
        self.assertEqual([name for name, _ in events], ["start", "status", "status", "error"])
        self.assertEqual(events[-1][1]["error"], "busy")
        self.assertEqual(events[-1][1]["status"], 429)
        self.assertGreaterEqual(events[-1][1]["retry_after"], 1)

    def test_saved_conversations_support_auto_routing_metadata_and_reject_forgery(self):
        saved_docs = {}

        class MemoryStore:
            async def close(self):
                pass

            async def check(self):
                pass

            async def list_created_agents(self, project):
                return []

            async def list(self, agents, cursor, *, owner_id=None):
                items = [
                    {"id": d["id"], "title": d["title"], "agent_id": d["agent_id"], "updated_at": d["updated_at"]}
                    for d in saved_docs.values()
                    if d["agent_id"] in agents
                ]
                return {"items": items, "cursor": None}

            async def get(self, identifier, *, partition_key=None):
                return saved_docs.get(identifier)

            async def create(self, document):
                stored = {**document, "_etag": "etag-1"}
                saved_docs[stored["id"]] = stored
                return stored

            async def replace(self, document, etag):
                stored = {**document, "_etag": "etag-2"}
                saved_docs[stored["id"]] = stored
                return stored

            async def delete(self, identifier, etag, *, partition_key=None):
                saved_docs.pop(identifier, None)

        client = TestClient(create_app(self.settings, self.gateway, history_store=MemoryStore()))
        turn = {
            "question": "Extract form fields",
            "result": {
                "request_id": "req-1",
                "status": "completed",
                "agent": "document-intake-prompt-agent",
                "text": "Extracted fields",
                "receipts": [],
                "elapsed_ms": 250,
                "routing": {
                    "mode": "auto",
                    "target_agent_id": "document-intake",
                    "target_label": "Document & form extraction",
                    "fallback": False,
                    "triage_ms": 42,
                },
            },
        }
        saved = client.post("/api/conversations", json={"agent_id": "auto", "turns": [turn]}, headers=self.headers)
        self.assertEqual(saved.status_code, 200)
        listed = client.get("/api/conversations", headers=self.headers).json()["items"]
        self.assertEqual([item["agent_id"] for item in listed], ["auto"])
        loaded = client.get(f"/api/conversations/{saved.json()['id']}", headers=self.headers).json()
        self.assertEqual(loaded["turns"][0]["result"]["routing"]["target_agent_id"], "document-intake")

        # Forged routing on explicit agent must be rejected.
        forged_explicit = client.post(
            "/api/conversations",
            json={"agent_id": "document-intake", "turns": [turn]},
            headers=self.headers,
        )
        self.assertEqual(forged_explicit.status_code, 400)

        # Mismatched target_agent_id vs runtime agent on auto conversation must be rejected.
        mismatched = {
            **turn,
            "result": {**turn["result"], "agent": "finance-contract-control-agent"},
        }
        forged_auto = client.post(
            "/api/conversations",
            json={"agent_id": "auto", "turns": [mismatched]},
            headers=self.headers,
        )
        self.assertEqual(forged_auto.status_code, 400)

        # Clarify and multi auto-route turns are accepted and forged multi targets rejected.
        clarify_turn = {
            "question": "Help please",
            "result": {
                "request_id": "req-2",
                "status": "completed",
                "agent": "auto",
                "text": "Could you clarify what kind of help you need?",
                "receipts": [],
                "elapsed_ms": 30,
                "routing": {
                    "mode": "auto",
                    "action": "clarify",
                    "target_agent_id": "auto",
                    "target_label": "Clarification needed",
                    "fallback": False,
                    "triage_ms": 20,
                },
            },
        }
        multi_turn = {
            "question": "Extract form and check invoice",
            "result": {
                "request_id": "req-3",
                "status": "completed",
                "agent": "auto",
                "text": "Combined answer",
                "receipts": [],
                "elapsed_ms": 420,
                "routing": {
                    "mode": "auto",
                    "action": "multi",
                    "target_agent_id": "document-intake",
                    "target_label": "Document Assistant + Finance Control",
                    "target_agent_ids": ["document-intake", "finance-contract-control"],
                    "target_labels": ["Document Assistant", "Finance Control"],
                    "fallback": False,
                    "triage_ms": 35,
                },
            },
        }
        saved_multi = client.post(
            "/api/conversations",
            json={"agent_id": "auto", "turns": [clarify_turn, multi_turn]},
            headers=self.headers,
        )
        self.assertEqual(saved_multi.status_code, 200)

        forged_multi = {
            **multi_turn,
            "result": {
                **multi_turn["result"],
                "routing": {
                    **multi_turn["result"]["routing"],
                    "target_agent_ids": ["document-intake", "nonexistent-agent"],
                },
            },
        }
        self.assertEqual(
            client.post("/api/conversations", json={"agent_id": "auto", "turns": [forged_multi]}, headers=self.headers).status_code,
            400,
        )

    def test_observability_url_env_validation_and_config_exposure(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(Settings.from_env().observability_url)
        self.assertIsNone(self.client.get("/api/config").json()["observability_url"])

        valid = "https://observatory.contoso.example/d/lab?env=prod"
        with patch.dict("os.environ", {"WORKBENCH_OBSERVABILITY_URL": f"  {valid}  "}):
            self.assertEqual(Settings.from_env().observability_url, valid)
        with_obs = TestClient(create_app(replace(self.settings, observability_url=valid), self.gateway))
        self.assertEqual(with_obs.get("/api/config").json()["observability_url"], valid)

        for invalid in (
            "",
            "   ",
            "http://observatory.contoso.example/d/lab",
            "javascript:alert(1)",
            "data:text/html,hi",
            "https://",
            "https://user:pass@observatory.contoso.example/d/lab",
            "https://observatory.contoso.example\\evil",
            "https://observatory.contoso.example/bad space",
            "not-a-url",
        ):
            with self.subTest(invalid=invalid):
                with patch.dict("os.environ", {"WORKBENCH_OBSERVABILITY_URL": invalid}):
                    self.assertIsNone(Settings.from_env().observability_url)
                with self.assertRaises(ValueError):
                    create_app(replace(self.settings, observability_url=invalid), self.gateway)

    def test_turn_timings_cover_direct_auto_clarify_and_multi_for_json_sse_and_logs(self):
        # 1) Direct non-Auto-Route turn: has total_ms + specialist_ms, omits triage_ms & specialists.
        with self.assertLogs("uvicorn.error", level="INFO") as direct_logs:
            direct = self.client.post(
                "/api/reviews",
                json={"agent_id": "document-intake", "input": "SENSITIVE-DIRECT-PROMPT"},
                headers=self.headers,
            )
        self.assertEqual(direct.status_code, 200)
        direct_body = direct.json()
        self.assertEqual(direct_body["timings"]["total_ms"], direct_body["elapsed_ms"])
        self.assertIsInstance(direct_body["timings"]["specialist_ms"], int)
        self.assertNotIn("triage_ms", direct_body["timings"])
        self.assertNotIn("specialists", direct_body["timings"])
        direct_events = [json.loads(r.getMessage()) for r in direct_logs.records if r.getMessage().startswith("{")]
        direct_req = next(e for e in direct_events if e.get("event") == "workbench_request")
        self.assertIsInstance(direct_req.get("specialist_ms"), int)
        self.assertNotIn("triage_ms", direct_req)
        self.assertEqual((direct_req.get("agent"), direct_req.get("agent_kind")), (direct_body["agent"], "prompt"))
        self.assertNotIn("SENSITIVE-DIRECT-PROMPT", " ".join(direct_logs.output))

        # 2) Auto-Route direct turn (JSON + SSE): has total_ms, triage_ms, specialist_ms; omits specialists.
        with self.assertLogs("uvicorn.error", level="INFO") as auto_logs:
            auto_resp = self.client.post(
                "/api/reviews",
                json={"agent_id": "auto", "input": "SENSITIVE-AUTO-PROMPT"},
                headers=self.headers,
            )
        self.assertEqual(auto_resp.status_code, 200)
        auto_body = auto_resp.json()
        self.assertEqual(auto_body["timings"]["total_ms"], auto_body["elapsed_ms"])
        self.assertEqual(auto_body["timings"]["triage_ms"], auto_body["routing"]["triage_ms"])
        self.assertIsInstance(auto_body["timings"]["specialist_ms"], int)
        self.assertNotIn("specialists", auto_body["timings"])
        auto_events = [json.loads(r.getMessage()) for r in auto_logs.records if r.getMessage().startswith("{")]
        auto_req = next(e for e in auto_events if e.get("event") == "workbench_request")
        self.assertEqual(auto_req.get("triage_ms"), auto_body["timings"]["triage_ms"])
        self.assertEqual(auto_req.get("specialist_ms"), auto_body["timings"]["specialist_ms"])
        self.assertEqual(auto_req.get("agent"), auto_body["agent"])
        self.assertNotIn("SENSITIVE-AUTO-PROMPT", " ".join(auto_logs.output))

        with self.assertLogs("uvicorn.error", level="INFO") as auto_sse_logs:
            auto_sse = self.client.post(
                "/api/reviews",
                json={"agent_id": "auto", "input": "Extract fields"},
                headers={**self.headers, "Accept": "text/event-stream"},
            )
        self.assertEqual(auto_sse.status_code, 200)
        auto_done = parse_sse_events(auto_sse.text)[-1][1]
        stream_event = next(
            json.loads(r.getMessage()) for r in auto_sse_logs.records
            if r.getMessage().startswith("{") and json.loads(r.getMessage()).get("event") == "workbench_review_stream"
        )
        self.assertEqual(stream_event.get("agent"), auto_done["agent"])
        self.assertIn(stream_event.get("agent_kind"), ("hosted", "prompt"))
        stream_request = next(
            json.loads(r.getMessage()) for r in auto_sse_logs.records
            if r.getMessage().startswith("{") and json.loads(r.getMessage()).get("event") == "workbench_request"
        )
        self.assertNotIn("agent", stream_request)
        self.assertEqual(auto_done["timings"]["total_ms"], auto_done["elapsed_ms"])
        self.assertIsInstance(auto_done["timings"]["triage_ms"], int)
        self.assertIsInstance(auto_done["timings"]["specialist_ms"], int)
        self.assertNotIn("specialists", auto_done["timings"])

        # 3) Auto-Route clarify turn (JSON + SSE): has total_ms + triage_ms; omits specialist_ms & specialists.
        self.gateway.classify_intent.return_value = json.dumps({
            "agent_id": "unclear",
            "confidence": "low",
            "reason": "ambiguous",
            "clarifying_question": "Which topic should I focus on?",
        })
        clarify = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Can you help?"},
            headers=self.headers,
        )
        self.assertEqual(clarify.status_code, 200)
        clarify_body = clarify.json()
        self.assertEqual(clarify_body["timings"]["total_ms"], clarify_body["elapsed_ms"])
        self.assertEqual(clarify_body["timings"]["triage_ms"], clarify_body["routing"]["triage_ms"])
        self.assertNotIn("specialist_ms", clarify_body["timings"])
        self.assertNotIn("specialists", clarify_body["timings"])

        clarify_sse = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Can you help?"},
            headers={**self.headers, "Accept": "text/event-stream"},
        )
        clarify_done = parse_sse_events(clarify_sse.text)[-1][1]
        self.assertIsInstance(clarify_done["timings"]["triage_ms"], int)
        self.assertNotIn("specialist_ms", clarify_done["timings"])

        # 4) Auto-Route multi turn (JSON + SSE) with one completed branch and one failed branch.
        self.gateway.classify_intent.return_value = json.dumps({
            "agent_id": "multi",
            "agent_ids": ["document-intake", "finance-contract-control"],
            "confidence": "high",
            "reason": "needs both document and finance specialists",
        })

        async def branch_review(agent, prompt, thread=None, usage=None, on_event=None):
            if agent["id"] == "finance-contract-control":
                raise RuntimeError("boom")
            return "completed", "Extracted document fields.", []

        self.gateway.review.side_effect = branch_review
        multi = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Extract the form and check the invoice."},
            headers=self.headers,
        )
        self.assertEqual(multi.status_code, 200)
        multi_body = multi.json()
        timings = multi_body["timings"]
        self.assertEqual(timings["total_ms"], multi_body["elapsed_ms"])
        self.assertIsInstance(timings["triage_ms"], int)
        self.assertIsInstance(timings["specialist_ms"], int)
        self.assertEqual(len(timings["specialists"]), 2)
        self.assertEqual(
            [(b["id"], b["label"], b["status"]) for b in timings["specialists"]],
            [
                ("document-intake", "Document Assistant", "completed"),
                ("finance-contract-control", "Finance & Billing", "failed"),
            ],
        )
        self.assertTrue(all(isinstance(b["elapsed_ms"], int) and b["elapsed_ms"] >= 0 for b in timings["specialists"]))

        multi_sse = self.client.post(
            "/api/reviews",
            json={"agent_id": "auto", "input": "Extract the form and check the invoice."},
            headers={**self.headers, "Accept": "text/event-stream"},
        )
        multi_done = parse_sse_events(multi_sse.text)[-1][1]
        self.assertEqual(len(multi_done["timings"]["specialists"]), 2)
        self.assertEqual(multi_done["timings"]["specialists"][1]["status"], "failed")

    def test_saved_conversations_preserve_timings_and_reject_invalid_timings(self):
        saved_docs = {}

        class MemoryStore:
            async def close(self):
                pass

            async def check(self):
                pass

            async def list_created_agents(self, project):
                return []

            async def list(self, agents, cursor, *, owner_id=None):
                return {"items": [], "cursor": None}

            async def get(self, identifier, *, partition_key=None):
                return saved_docs.get(identifier)

            async def create(self, document):
                stored = {**document, "_etag": "etag-1"}
                saved_docs[stored["id"]] = stored
                return stored

        client = TestClient(create_app(self.settings, self.gateway, history_store=MemoryStore()))
        turn = {
            "question": "Extract form and check invoice",
            "result": {
                "request_id": "req-timings",
                "status": "completed",
                "agent": "auto",
                "text": "Combined answer",
                "receipts": [],
                "elapsed_ms": 16200,
                "routing": {
                    "mode": "auto",
                    "action": "multi",
                    "target_agent_id": "document-intake",
                    "target_label": "Document Assistant + Finance & Billing",
                    "target_agent_ids": ["document-intake", "finance-contract-control"],
                    "target_labels": ["Document Assistant", "Finance & Billing"],
                    "fallback": False,
                    "triage_ms": 310,
                },
                "timings": {
                    "total_ms": 16200,
                    "triage_ms": 310,
                    "specialist_ms": 15890,
                    "specialists": [
                        {"id": "document-intake", "label": "Document Assistant", "elapsed_ms": 4100, "status": "completed"},
                        {"id": "finance-contract-control", "label": "Finance & Billing", "elapsed_ms": 15890, "status": "completed"},
                    ],
                },
            },
        }
        saved = client.post("/api/conversations", json={"agent_id": "auto", "turns": [turn]}, headers=self.headers)
        self.assertEqual(saved.status_code, 200, saved.text)
        loaded = client.get(f"/api/conversations/{saved.json()['id']}", headers=self.headers).json()
        self.assertEqual(loaded["turns"][0]["result"]["timings"], turn["result"]["timings"])

        bad_turn = {
            **turn,
            "result": {**turn["result"], "timings": {"total_ms": 100, "unexpected": 1}},
        }
        self.assertEqual(
            client.post("/api/conversations", json={"agent_id": "auto", "turns": [bad_turn]}, headers=self.headers).status_code,
            400,
        )


class IntentGatewayTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    async def test_classify_intent_calls_responses_api_with_bounded_parameters(self):
        response = SimpleNamespace(
            status="completed",
            model="gpt-4.1-mini-2025-04-14",
            usage={
                "input_tokens": 80,
                "output_tokens": 25,
                "total_tokens": 105,
                "input_tokens_details": {"cached_tokens": 0},
                "output_tokens_details": {"reasoning_tokens": 0},
            },
            output_text='{"agent_id":"finance-contract-control","confidence":"high","reason":"invoice variance"}',
        )
        openai_client = MagicMock()
        openai_client.responses.create = AsyncMock(return_value=response)
        project = MagicMock()
        project.get_openai_client.return_value = openai_client
        settings = Settings(
            "private",
            "https://example.services.ai.azure.com/api/projects/test",
            ("testserver",),
            ("https://testserver",),
            triage_model="model-router-triage",
        )
        gateway = FoundryGateway(settings)
        recorded_usage = []
        with patch.object(gateway, "_review_project", return_value=project):
            text = await gateway.classify_intent(
                "model-router-triage",
                "Classify",
                "Summarize case notes",
                timeout_seconds=8.0,
                max_output_tokens=120,
                usage=recorded_usage,
            )
        self.assertEqual(text, response.output_text)
        self.assertEqual(len(recorded_usage), 1)
        self.assertEqual(recorded_usage[0]["total_tokens"], 105)
        self.assertEqual(recorded_usage[0]["reported_model"], "gpt-4.1-mini-2025-04-14")
        self.assertEqual(recorded_usage[0]["model_status"], "reported")
        project.get_openai_client.assert_called_once_with(timeout=8.0, max_retries=0, http_client=None)
        # model-router-triage is a router deployment, so the call pins the fast model with router controls.
        openai_client.responses.create.assert_awaited_once_with(
            model="model-router-triage",
            instructions="Classify",
            input="Summarize case notes",
            max_output_tokens=120,
            store=False,
            stream=False,
            extra_headers={"Foundry-Features": "ModelRouterControls=V1Preview"},
            extra_body={"routing_config": {
                "mode": "cost",
                "models": ["gpt-4.1-mini"],
                "session_affinity": {"strategy": "none"},
            }},
        )

        openai_client.close.assert_not_called()
        await gateway.close()

    async def _triage_gateway(self, *, deployment="model-router", router_models=("gpt-4.1-mini",), side_effect=None):
        response = SimpleNamespace(
            status="completed",
            model="gpt-4.1-mini-2025-04-14",
            usage=None,
            output_text='{"agent_id":"document-intake","confidence":"high","reason":"intake"}',
        )
        openai_client = MagicMock()
        openai_client.responses.create = AsyncMock(side_effect=side_effect or [response] * 4)
        project = MagicMock()
        project.get_openai_client.return_value = openai_client
        settings = Settings(
            "private",
            "https://example.services.ai.azure.com/api/projects/test",
            ("testserver",),
            ("https://testserver",),
            triage_model=deployment,
            triage_router_models=router_models,
        )
        gateway = FoundryGateway(settings)
        patcher = patch.object(gateway, "_review_project", return_value=project)
        patcher.start()
        self.addCleanup(patcher.stop)
        return gateway, openai_client.responses.create

    async def test_classify_intent_sends_no_router_options_to_plain_deployments_or_when_pin_is_off(self):
        for deployment, router_models in (("gpt-4.1", ("gpt-4.1-mini",)), ("model-router", ())):
            with self.subTest(deployment=deployment, router_models=router_models):
                gateway, create = await self._triage_gateway(deployment=deployment, router_models=router_models)
                await gateway.classify_intent(deployment, "Classify", "Summarize case notes")
                self.assertEqual(create.await_count, 1)
                self.assertEqual(
                    set(create.await_args.kwargs),
                    {"model", "instructions", "input", "max_output_tokens", "store", "stream"},
                )

    async def test_classify_intent_logs_the_router_choice_without_the_excerpt_or_reply(self):
        reply = SimpleNamespace(
            status="completed", model="gpt-fictional-a", usage=None, output_text="Private reply text",
            model_selection_details={"model_router_details": {"mode": "cost"}},
        )
        gateway, _ = await self._triage_gateway(side_effect=[reply])
        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            await gateway.classify_intent("model-router", "Classify", "Private excerpt text")
        lines = [line for line in logs.output if "router_turn" in line]
        self.assertEqual(len(lines), 1)
        logged = json.loads(lines[0].split("router_turn ", 1)[1])
        self.assertEqual((logged["model"], logged["mode"]), ("gpt-fictional-a", "cost"))
        for text in ("Private excerpt text", "Private reply text"):
            self.assertNotIn(text, "\n".join(logs.output))

    async def test_review_logs_the_router_choice_for_prompt_agents_only(self):
        def reply():
            return SimpleNamespace(
                status="completed", output_text="Finding", model="gpt-fictional-a", usage=None,
                model_selection_details={"model_router_details": {"mode": "cost"}},
                model_dump=lambda: {"output": []},
            )

        for kind, expected in (("prompt", 1), ("hosted", 0)):
            with self.subTest(kind=kind):
                openai_client = MagicMock()
                openai_client.responses.create = AsyncMock(return_value=reply())
                project = MagicMock()
                project.get_openai_client.return_value = openai_client
                gateway = FoundryGateway(Settings(
                    "private", "https://example.services.ai.azure.com/api/projects/test",
                    ("testserver",), ("https://testserver",),
                ))
                with patch.object(gateway, "_review_project", return_value=project), \
                        self.assertLogs("uvicorn.error", level="INFO") as logs:
                    await gateway.review({"agent": "fictional-agent", "agent_kind": kind}, "Private prompt text")
                lines = [line for line in logs.output if "router_turn" in line]
                self.assertEqual(len(lines), expected)
                self.assertNotIn("Private prompt text", "\n".join(logs.output))
                self.assertNotIn("Finding", "\n".join(lines))

    async def test_classify_intent_retries_once_without_pin_on_400_and_pauses_the_pin(self):
        class ModelUnavailable(Exception):
            status_code = 400

        reply = SimpleNamespace(status="completed", model="grok-4-1-fast-reasoning", usage=None, output_text="{}")
        gateway, create = await self._triage_gateway(side_effect=[
            ModelUnavailable("none of the requested models is available"), reply, reply, reply,
        ])
        with self.assertLogs("uvicorn.error", level="WARNING") as logs:
            self.assertEqual(await gateway.classify_intent("model-router", "Classify", "Summarize notes"), "{}")
        self.assertIn("workbench_triage_router_pin_rejected", "\n".join(logs.output))
        self.assertEqual(create.await_count, 2)
        pinned, retried = create.await_args_list
        self.assertIn("routing_config", pinned.kwargs["extra_body"])
        self.assertNotIn("extra_body", retried.kwargs)
        self.assertNotIn("extra_headers", retried.kwargs)

        # The next calls skip the pin instead of failing first and retrying every time.
        await gateway.classify_intent("model-router", "Classify", "Summarize notes")
        self.assertEqual(create.await_count, 3)
        self.assertNotIn("extra_body", create.await_args.kwargs)

        gateway._triage_pin_resume_at = 0.0
        await gateway.classify_intent("model-router", "Classify", "Summarize notes")
        self.assertIn("extra_body", create.await_args.kwargs)

    async def test_classify_intent_does_not_retry_other_errors_or_content_filter_blocks(self):
        class ServerError(Exception):
            status_code = 500

        class FilteredRequest(Exception):
            status_code = 400
            code = "content_filter"

        for problem in (ServerError("boom"), FilteredRequest("blocked")):
            with self.subTest(problem=type(problem).__name__):
                gateway, create = await self._triage_gateway(side_effect=[problem])
                with self.assertRaises(type(problem)):
                    await gateway.classify_intent("model-router", "Classify", "Summarize notes")
                self.assertEqual(create.await_count, 1)
                self.assertEqual(gateway._triage_pin_resume_at, 0.0)

    async def test_ai_gateway_routes_direct_model_calls_while_review_stays_on_foundry_project(self):
        import httpx2
        from openai import DefaultAsyncHttpxClient

        seen_requests = []

        def mock_handler(request: httpx2.Request) -> httpx2.Response:
            seen_requests.append({
                "method": request.method,
                "url": str(request.url),
                "authorization": request.headers.get("authorization"),
                "body": json.loads(request.content.decode("utf-8")),
            })
            return httpx2.Response(
                200,
                json={
                    "id": "resp_gw_1",
                    "object": "response",
                    "created_at": 1700000000,
                    "status": "completed",
                    "model": "gpt-4.1-mini-2025-04-14",
                    "usage": {
                        "input_tokens": 50,
                        "output_tokens": 12,
                        "total_tokens": 62,
                        "input_tokens_details": {"cached_tokens": 0},
                        "output_tokens_details": {"reasoning_tokens": 0},
                    },
                    "output": [{
                        "id": "msg_1",
                        "type": "message",
                        "role": "assistant",
                        "status": "completed",
                        "content": [{
                            "type": "output_text",
                            "text": '{"agent_id":"document-intake","confidence":"high","reason":"intake"}',
                            "annotations": [],
                        }],
                    }],
                },
            )

        settings = Settings(
            "private",
            "https://example.services.ai.azure.com/api/projects/test",
            ("testserver",),
            ("https://testserver",),
            creation=CreationSettings(model="model-router"),
            triage_model="model-router-triage",
            ai_gateway_openai_base_url="https://apim-demo.azure-api.net/ai-gateway/openai/v1/",
            ai_gateway_token_scope="api://00000000-0000-0000-0000-000000000001/.default",
        )
        settings.validate()
        gateway = FoundryGateway(settings)
        credential = MagicMock()
        credential.get_token = AsyncMock(return_value=SimpleNamespace(token="entra-gw-token"))
        credential.close = AsyncMock()
        gateway._credential = credential
        gateway._http_client = DefaultAsyncHttpxClient(transport=httpx2.MockTransport(mock_handler))

        triage_usage = []
        with patch.object(gateway, "_review_project", side_effect=AssertionError("direct model call must not touch AIProjectClient")):
            triage_text = await gateway.classify_intent(
                "model-router-triage",
                "Classify",
                "Summarize case notes",
                timeout_seconds=8.0,
                max_output_tokens=120,
                usage=triage_usage,
            )
            preview_usage = []
            preview_status, preview_text, _ = await gateway.preview(
                {"template_id": "document-intake", "model_profile": "fast", "agent": "preview"},
                "Summarize these notes.",
                usage=preview_usage,
                model="model-router",
            )

        self.assertIn("document-intake", triage_text)
        self.assertEqual(triage_usage[0]["reported_model"], "gpt-4.1-mini-2025-04-14")
        self.assertEqual(preview_status, "completed")
        self.assertIn("document-intake", preview_text)
        self.assertEqual(preview_usage[0]["reported_model"], "gpt-4.1-mini-2025-04-14")
        self.assertEqual(len(seen_requests), 2)
        for req in seen_requests:
            self.assertEqual(req["method"], "POST")
            self.assertEqual(req["url"], "https://apim-demo.azure-api.net/ai-gateway/openai/v1/responses")
            self.assertEqual(req["authorization"], "Bearer entra-gw-token")
            self.assertIs(req["body"]["store"], False)
        self.assertEqual(credential.get_token.await_count, 2)
        for call in credential.get_token.await_args_list:
            self.assertEqual(call.args, ("api://00000000-0000-0000-0000-000000000001/.default",))

        # review() MUST still call Foundry Agent Service directly via AIProjectClient.
        review_response = SimpleNamespace(
            status="completed",
            model="gpt-5.4-mini",
            usage=None,
            output_text="Hosted agent reply.",
            model_extra={"agent_session_id": "sess-1"},
            model_dump=lambda: {"output": []},
        )
        review_openai = MagicMock()
        review_openai.responses.create = AsyncMock(return_value=review_response)
        project = MagicMock()
        project.get_openai_client.return_value = review_openai
        with patch.object(gateway, "_review_project", return_value=project):
            status, text, _ = await gateway.review(
                {"agent": "customer-support-escalation-agent", "agent_kind": "hosted"},
                "Review this escalation.",
            )
        self.assertEqual((status, text), ("completed", "Hosted agent reply."))
        project.get_openai_client.assert_called_once()
        self.assertEqual(
            project.get_openai_client.call_args.kwargs["agent_name"],
            "customer-support-escalation-agent",
        )

        await gateway.close()
        credential.close.assert_awaited_once()
        self.assertIsNone(gateway._http_client)
        self.assertIsNone(gateway._credential)

    def test_settings_and_config_expose_non_secret_ai_gateway_enabled_flag(self):
        base_kwargs = {
            "mode": "private",
            "endpoint": "https://example.services.ai.azure.com/api/projects/test",
            "hosts": ("testserver",),
            "origins": ("https://testserver",),
            "creation": CreationSettings(model="model-router"),
        }
        disabled_app = TestClient(create_app(Settings(**base_kwargs), MagicMock()))
        disabled_config = disabled_app.get("/api/config").json()
        self.assertIs(disabled_config["ai_gateway_enabled"], False)

        gateway_url = "https://apim-demo.azure-api.net/ai-gateway/openai/v1"
        gateway_scope = "api://00000000-0000-0000-0000-000000000001/.default"
        enabled_settings = Settings(
            **base_kwargs,
            ai_gateway_openai_base_url=gateway_url,
            ai_gateway_token_scope=gateway_scope,
        )
        enabled_settings.validate()
        enabled_app = TestClient(create_app(enabled_settings, MagicMock()))
        enabled_config = enabled_app.get("/api/config").json()
        self.assertIs(enabled_config["ai_gateway_enabled"], True)
        self.assertNotIn(gateway_url, json.dumps(enabled_config))
        self.assertNotIn(gateway_scope, json.dumps(enabled_config))

        for bad_kwargs in (
            {"ai_gateway_openai_base_url": "http://apim.azure-api.net/ai-gateway/openai/v1"},
            {"ai_gateway_openai_base_url": "https://apim.azure-api.net/ai-gateway/openai/v1/responses"},
            {"ai_gateway_openai_base_url": "   "},
            {"ai_gateway_token_scope": gateway_scope},
            {"ai_gateway_openai_base_url": gateway_url, "ai_gateway_token_scope": "https://cognitiveservices.azure.com"},
        ):
            with self.subTest(bad_kwargs=bad_kwargs), self.assertRaises(ValueError):
                Settings(**base_kwargs, **bad_kwargs).validate()

        with patch.dict(
            os.environ,
            {
                "WORKBENCH_MODE": "private",
                "FOUNDRY_PROJECT_ENDPOINT": "https://example.services.ai.azure.com/api/projects/test",
                "WORKBENCH_ALLOWED_HOSTS": "testserver",
                "WORKBENCH_ORIGINS": "https://testserver",
                "WORKBENCH_CREATE_MODEL": "model-router",
                "AI_GATEWAY_OPENAI_BASE_URL": f"  {gateway_url}/  ",
                "AI_GATEWAY_TOKEN_SCOPE": f"  {gateway_scope}  ",
            },
            clear=True,
        ):
            loaded = Settings.from_env()
            loaded.validate()
            self.assertEqual(loaded.ai_gateway_openai_base_url, f"{gateway_url}/")
            self.assertEqual(loaded.ai_gateway_token_scope, gateway_scope)


if __name__ == "__main__":
    unittest.main()