import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from app import Settings, cache_policy
from fastapi.testclient import TestClient
from lab_settings import load_agents
from log_capture import CapturedLabLogs

from .app_fixtures import (
    ReviewFixture,
)
from .availability_fixture import create_app_with_enabled_builtins as create_app


class WorkbenchTests(ReviewFixture, CapturedLabLogs, unittest.TestCase):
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
        route_paths = self.client.app.openapi()["paths"]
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
        with patch("routes_health.time.monotonic", side_effect=lambda: clock[0]):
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


if __name__ == "__main__":
    unittest.main()
