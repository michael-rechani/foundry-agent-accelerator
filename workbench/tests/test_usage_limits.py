import json
import os
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from agent_creation import CreationSettings
from app import Settings
from entra_auth import EntraAuthSettings
from log_capture import CapturedLabLogs
from usage_limits import (
    ANONYMOUS_CALLER,
    DEFAULT_TURNS_PER_CALLER_PER_DAY,
    DEFAULT_TURNS_PER_LAB_PER_DAY,
    MAX_TRACKED_CALLERS,
    OVERFLOW_CALLER,
    Charge,
    Denial,
    UsageLimits,
    caller_key,
    parse_daily_limit,
)
from .availability_fixture import create_app_with_enabled_builtins as create_app
from .test_agent_creation import MemoryStore
from .test_entra_auth import easyauth_headers

ENDPOINT = "https://example.services.ai.azure.com/api/projects/test"
ADA = "44444444-4444-4444-4444-444444444444"
BOB = "55555555-5555-5555-5555-555555555555"


class UpstreamRateLimit(Exception):
    """Stands in for the model client's HTTP 429, which carries the status and response headers."""

    status_code = 429

    def __init__(self):
        super().__init__("rate limited")
        self.response = SimpleNamespace(headers={})


class Clock:
    """A UTC clock the test moves by hand."""

    def __init__(self, *now):
        self.now = datetime(*now, tzinfo=timezone.utc)

    def __call__(self):
        return self.now


class SettingsParsingTests(unittest.TestCase):
    def test_unset_or_blank_is_the_safe_default_and_zero_is_unlimited(self):
        self.assertEqual((DEFAULT_TURNS_PER_CALLER_PER_DAY, DEFAULT_TURNS_PER_LAB_PER_DAY), (200, 1000))
        self.assertEqual(parse_daily_limit(None, "X", 200), 200)
        self.assertEqual(parse_daily_limit("", "X", 200), 200)
        self.assertEqual(parse_daily_limit("  ", "X", 200), 200)
        self.assertEqual(parse_daily_limit("0", "X", 200), 0)
        self.assertEqual(parse_daily_limit(" 25 ", "X", 200), 25)

    def test_bad_values_are_refused_instead_of_silently_unlimited(self):
        for raw in ("-1", "abc", "1.5", "1000001", "1e3"):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "WORKBENCH_DAILY_TURNS_PER_CALLER"):
                parse_daily_limit(raw, "WORKBENCH_DAILY_TURNS_PER_CALLER", 200)

    def test_from_env_reads_the_limits_and_the_pause_switch(self):
        names = ("WORKBENCH_DAILY_TURNS_PER_CALLER", "WORKBENCH_DAILY_TURNS_PER_LAB", "WORKBENCH_PAUSED")
        with patch.dict(os.environ, {name: "" for name in names}):
            for name in names:
                del os.environ[name]
            settings = Settings.from_env()
            self.assertEqual((settings.daily_turns_per_caller, settings.daily_turns_per_lab, settings.paused),
                             (200, 1000, False))
        with patch.dict(os.environ, {"WORKBENCH_DAILY_TURNS_PER_CALLER": "50", "WORKBENCH_DAILY_TURNS_PER_LAB": "0",
                                     "WORKBENCH_PAUSED": "true"}):
            settings = Settings.from_env()
            self.assertEqual((settings.daily_turns_per_caller, settings.daily_turns_per_lab, settings.paused),
                             (50, 0, True))
        for name, value in (("WORKBENCH_DAILY_TURNS_PER_CALLER", "lots"), ("WORKBENCH_DAILY_TURNS_PER_LAB", "-5"),
                            ("WORKBENCH_PAUSED", "yes"), ("WORKBENCH_PAUSED", "1")):
            with self.subTest(name=name, value=value), patch.dict(os.environ, {name: value}):
                with self.assertRaisesRegex(ValueError, name):
                    Settings.from_env()

    def test_settings_validation_rejects_out_of_range_values(self):
        settings = Settings("private", ENDPOINT, ("testserver",), ("https://testserver",))
        for change in ({"daily_turns_per_caller": -1}, {"daily_turns_per_lab": 1_000_001},
                       {"daily_turns_per_caller": True}, {"daily_turns_per_lab": "5"}, {"paused": "true"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(settings, **change).validate()


class UsageLimitsTests(unittest.TestCase):
    def test_a_caller_is_refused_after_its_daily_turns_and_nothing_more_is_counted(self):
        limits = UsageLimits(2, 0, clock=Clock(2027, 3, 1, 12))
        self.assertIsInstance(limits.try_charge("a"), Charge)
        self.assertIsInstance(limits.try_charge("a"), Charge)
        denial = limits.try_charge("a")
        self.assertEqual((denial.code, denial.retry_after), ("daily_limit_caller", 12 * 3600))
        self.assertEqual(limits.check("a"), denial)
        self.assertIsNone(limits.check("b"))

    def test_the_lab_wide_limit_stops_every_caller_and_is_named_first(self):
        limits = UsageLimits(5, 3, clock=Clock(2027, 3, 1, 12))
        for caller in ("a", "b", "c"):
            self.assertIsInstance(limits.try_charge(caller), Charge)
        for caller in ("a", "d"):
            self.assertEqual(limits.try_charge(caller).code, "daily_limit_lab")

    def test_callers_do_not_share_a_budget(self):
        limits = UsageLimits(1, 0, clock=Clock(2027, 3, 1, 12))
        self.assertIsInstance(limits.try_charge("entra:ada"), Charge)
        self.assertIsInstance(limits.try_charge("entra:bob"), Charge)
        self.assertIsInstance(limits.try_charge("entra:ada"), Denial)
        self.assertIsInstance(limits.try_charge("entra:bob"), Denial)

    def test_the_budget_resets_at_utc_midnight(self):
        clock = Clock(2027, 3, 1, 23, 59, 30)
        limits = UsageLimits(1, 1, clock=clock)
        self.assertIsInstance(limits.try_charge("a"), Charge)
        denial = limits.try_charge("a")
        self.assertEqual((denial.code, denial.retry_after), ("daily_limit_lab", 30))
        clock.now += timedelta(seconds=29)
        self.assertEqual(limits.check("a").retry_after, 1)
        clock.now += timedelta(seconds=1)
        self.assertIsNone(limits.check("a"))
        self.assertIsInstance(limits.try_charge("a"), Charge)
        self.assertEqual(limits.try_charge("a").retry_after, 24 * 3600)

    def test_the_day_is_utc_even_when_the_clock_reports_another_zone(self):
        local = timezone(timedelta(hours=-8))
        clock = Clock(2027, 3, 1, 16, 30)
        clock.now = clock.now.astimezone(local)
        limits = UsageLimits(1, 0, clock=clock)
        limits.try_charge("a")
        self.assertEqual(limits.check("a").retry_after, 7 * 3600 + 30 * 60)

    def test_zero_means_unlimited_for_each_limit(self):
        limits = UsageLimits(0, 0, clock=Clock(2027, 3, 1, 12))
        for _ in range(1500):
            self.assertIsInstance(limits.try_charge("a"), Charge)
        self.assertIsNone(limits.check("a"))
        caller_only = UsageLimits(2, 0, clock=Clock(2027, 3, 1, 12))
        lab_only = UsageLimits(0, 2, clock=Clock(2027, 3, 1, 12))
        for limits, other in ((caller_only, "b"), (lab_only, "a")):
            limits.try_charge("a")
            limits.try_charge(other)
        self.assertEqual(caller_only.check("a"), None)
        self.assertEqual(lab_only.check("a").code, "daily_limit_lab")

    def test_a_refund_gives_the_turn_back_but_not_across_midnight(self):
        clock = Clock(2027, 3, 1, 23, 59)
        limits = UsageLimits(1, 1, clock=clock)
        charge = limits.try_charge("a")
        self.assertIsInstance(limits.check("a"), Denial)
        limits.refund(charge)
        self.assertIsNone(limits.check("a"))
        limits.refund(charge)
        limits.refund(charge)
        self.assertIsInstance(limits.try_charge("a"), Charge)
        self.assertIsInstance(limits.try_charge("a"), Denial)
        stale = limits.try_charge("b")
        self.assertIsInstance(stale, Denial)
        clock.now += timedelta(minutes=2)
        fresh = limits.try_charge("a")
        limits.refund(charge)
        self.assertIsInstance(limits.try_charge("a"), Denial)
        limits.refund(fresh)
        self.assertIsInstance(limits.try_charge("a"), Charge)

    def test_many_new_callers_share_an_overflow_bucket_so_memory_stays_bounded(self):
        limits = UsageLimits(1, 0, clock=Clock(2027, 3, 1, 12))
        for number in range(MAX_TRACKED_CALLERS):
            self.assertIsInstance(limits.try_charge(f"entra:{number}"), Charge)
        self.assertEqual(len(limits._callers), MAX_TRACKED_CALLERS)
        self.assertIsInstance(limits.try_charge("entra:new-one"), Charge)
        self.assertEqual(limits.try_charge("entra:new-two").code, "daily_limit_caller")
        self.assertEqual(len(limits._callers), MAX_TRACKED_CALLERS + 1)
        self.assertIn(OVERFLOW_CALLER, limits._callers)
        self.assertIsInstance(limits.try_charge("entra:0"), Denial)


class CallerKeyTests(unittest.TestCase):
    def test_an_entra_caller_is_its_object_id_and_everyone_else_is_one_anonymous_bucket(self):
        signed_in = SimpleNamespace(authenticated_principal=lambda request: SimpleNamespace(principal_id="AbC-123"))
        anonymous = SimpleNamespace(authenticated_principal=lambda request: None)
        self.assertEqual(caller_key(signed_in, object()), "entra:abc-123")
        self.assertEqual(caller_key(anonymous, object()), ANONYMOUS_CALLER)


class LabLimitTestCase(CapturedLabLogs, unittest.TestCase):
    """Builds the app with small limits and a clock the test moves."""

    def setUp(self):
        self.gateway = AsyncMock()
        self.gateway.review.return_value = ("completed", "Finding APP-1", [])
        self.clock = Clock(2027, 3, 1, 12)
        self.headers = {"X-Workbench-Request": "1", "Origin": "https://testserver"}
        self.body = {"agent_id": "customer-support-escalation", "input": "Triage SUP-DEMO-8841"}
        self.settings = Settings("private", ENDPOINT, ("testserver",), ("https://testserver",),
                                 daily_turns_per_caller=2, daily_turns_per_lab=0)

    def client_for(self, settings=None, **kwargs):
        def limits(per_caller, per_lab):
            return UsageLimits(per_caller, per_lab, clock=self.clock)

        with patch("app.UsageLimits", limits):
            return TestClient(create_app(settings or self.settings, self.gateway, **kwargs))

    def chat(self, client, headers=None, body=None):
        return client.post("/api/reviews", json=body or self.body, headers=headers or self.headers)


class ChatBudgetTests(LabLimitTestCase):
    def test_a_caller_over_its_daily_turns_gets_a_plain_429_before_any_model_call(self):
        client = self.client_for()
        for _ in range(2):
            self.assertEqual(self.chat(client).status_code, 200)
        with self.assertLogs("uvicorn.error", level="INFO") as captured:
            response = self.chat(client)
        self.assertEqual((response.status_code, response.json()["error"]), (429, "daily_limit_caller"))
        self.assertEqual(response.headers["Retry-After"], str(12 * 3600))
        self.assertEqual(response.json()["request_id"], response.headers["X-Correlation-ID"])
        self.assertEqual(self.gateway.review.await_count, 2)
        event = json.loads(captured.records[-1].getMessage())
        self.assertEqual((event["status"], event["outcome"]), (429, "daily_limit_caller"))
        self.assertNotIn("Triage", json.dumps(event))

    def test_a_streamed_turn_counts_the_same_as_a_plain_one(self):
        client = self.client_for(replace(self.settings, daily_turns_per_caller=1))
        streamed = self.chat(client, {**self.headers, "Accept": "text/event-stream"})
        self.assertTrue(streamed.headers["content-type"].startswith("text/event-stream"))
        refused = self.chat(client, {**self.headers, "Accept": "text/event-stream"})
        self.assertEqual((refused.status_code, refused.json()["error"]), (429, "daily_limit_caller"))
        self.assertTrue(refused.headers["content-type"].startswith("application/json"))

    def test_the_budget_starts_again_at_utc_midnight(self):
        self.clock.now = datetime(2027, 3, 1, 23, 59, 30, tzinfo=timezone.utc)
        client = self.client_for()
        for _ in range(2):
            self.assertEqual(self.chat(client).status_code, 200)
        refused = self.chat(client)
        self.assertEqual((refused.status_code, refused.headers["Retry-After"]), (429, "30"))
        self.clock.now += timedelta(seconds=30)
        self.assertEqual(self.chat(client).status_code, 200)
        self.assertEqual(self.chat(client).status_code, 200)
        self.assertEqual(self.chat(client).status_code, 429)

    def test_the_lab_wide_limit_names_itself(self):
        client = self.client_for(replace(self.settings, daily_turns_per_caller=5, daily_turns_per_lab=2))
        for _ in range(2):
            self.assertEqual(self.chat(client).status_code, 200)
        response = self.chat(client)
        self.assertEqual((response.status_code, response.json()["error"]), (429, "daily_limit_lab"))

    def test_zero_turns_means_unlimited(self):
        client = self.client_for(replace(self.settings, daily_turns_per_caller=0, daily_turns_per_lab=0))
        with patch("app.RateGate.try_admit", return_value=True):
            statuses = {self.chat(client).status_code for _ in range(30)}
        self.assertEqual(statuses, {200})

    def test_requests_that_fail_validation_cost_no_turns(self):
        client = self.client_for(replace(self.settings, daily_turns_per_caller=1))
        self.assertEqual(self.chat(client, body={**self.body, "input": "   "}).status_code, 400)
        self.assertEqual(self.chat(client, body={"agent_id": "unknown-agent", "input": "Hi"}).status_code, 400)
        self.assertEqual(client.post("/api/reviews", json={}, headers=self.headers).status_code, 400)
        forged = {"X-Workbench-Request": "1", "Origin": "https://evil.example"}
        self.assertEqual(self.chat(client, headers=forged).status_code, 403)
        self.assertEqual(self.chat(client).status_code, 200)
        self.assertEqual(self.chat(client).status_code, 429)

    def test_an_upstream_busy_answer_gives_the_turn_back_but_a_failed_call_does_not(self):
        client = self.client_for(replace(self.settings, daily_turns_per_caller=1))
        self.gateway.review.side_effect = UpstreamRateLimit()
        for _ in range(3):
            response = self.chat(client)
            self.assertEqual((response.status_code, response.json()["error"]), (429, "busy"))
        self.gateway.review.side_effect = RuntimeError("backend down")
        response = self.chat(client)
        self.assertEqual((response.status_code, response.json()["error"]), (502, "backend_unavailable"))
        response = self.chat(client)
        self.assertEqual((response.status_code, response.json()["error"]), (429, "daily_limit_caller"))
        self.assertEqual(self.gateway.review.await_count, 4)

    def test_a_refused_caller_does_not_use_up_the_shared_rate_window(self):
        client = self.client_for(replace(self.settings, daily_turns_per_caller=1))
        self.assertEqual(self.chat(client).status_code, 200)
        with patch("app.RateGate.try_admit", return_value=True) as admitted:
            self.assertEqual(self.chat(client).status_code, 429)
        admitted.assert_not_called()


class AnonymousAndEntraCallerTests(LabLimitTestCase):
    def entra_settings(self, **changes):
        return replace(self.settings, entra_auth=EntraAuthSettings(enabled=True, allowed_creator_group_ids=()), **changes)

    def test_without_sign_in_everyone_shares_one_bucket_and_headers_cannot_pick_another(self):
        client = self.client_for(replace(self.settings, daily_turns_per_caller=2))
        for oid in (ADA, BOB):
            self.assertEqual(self.chat(client, {**self.headers, **easyauth_headers(oid)}).status_code, 200)
        spoofed = {**self.headers, **easyauth_headers("66666666-6666-6666-6666-666666666666"),
                   "X-Forwarded-For": "203.0.113.9", "X-Workbench-Caller": "someone-else"}
        response = self.chat(client, spoofed)
        self.assertEqual((response.status_code, response.json()["error"]), (429, "daily_limit_caller"))
        self.assertEqual(self.chat(client).status_code, 429)

    def test_with_sign_in_each_object_id_has_its_own_budget(self):
        client = self.client_for(self.entra_settings(daily_turns_per_caller=1))
        ada = {**self.headers, **easyauth_headers(ADA)}
        bob = {**self.headers, **easyauth_headers(BOB)}
        self.assertEqual(self.chat(client, ada).status_code, 200)
        self.assertEqual(self.chat(client, ada).status_code, 429)
        self.assertEqual(self.chat(client, bob).status_code, 200)
        self.assertEqual(self.chat(client, bob).status_code, 429)
        shouting = {**self.headers, **easyauth_headers(ADA.upper())}
        self.assertEqual(self.chat(client, shouting).status_code, 429)

    def test_with_sign_in_the_lab_limit_still_stops_every_user(self):
        client = self.client_for(self.entra_settings(daily_turns_per_caller=5, daily_turns_per_lab=2))
        self.assertEqual(self.chat(client, {**self.headers, **easyauth_headers(ADA)}).status_code, 200)
        self.assertEqual(self.chat(client, {**self.headers, **easyauth_headers(BOB)}).status_code, 200)
        response = self.chat(client, {**self.headers, **easyauth_headers("66666666-6666-6666-6666-666666666666")})
        self.assertEqual((response.status_code, response.json()["error"]), (429, "daily_limit_lab"))

    def test_a_request_without_a_valid_sign_in_falls_into_the_anonymous_bucket(self):
        client = self.client_for(self.entra_settings(daily_turns_per_caller=1))
        self.assertEqual(self.chat(client).status_code, 200)
        self.assertEqual(self.chat(client).status_code, 429)
        self.assertEqual(self.chat(client, {**self.headers, "X-MS-CLIENT-PRINCIPAL": "not-base64!"}).status_code, 429)
        self.assertEqual(self.chat(client, {**self.headers, **easyauth_headers(ADA)}).status_code, 200)


class PausedTests(LabLimitTestCase):
    def setUp(self):
        super().setUp()
        self.gateway.warm_session = MagicMock(return_value="ready")
        self.settings = replace(self.settings, paused=True, unfinished_agents=True,
                                creation=CreationSettings(False, "test-model", models={"reasoning": "reason-model"}))

    def test_a_paused_lab_refuses_chat_turns_with_503_and_makes_no_model_call(self):
        client = self.client_for()
        for headers in (self.headers, {**self.headers, "Accept": "text/event-stream"}):
            response = self.chat(client, headers)
            self.assertEqual((response.status_code, response.json()["error"]), (503, "lab_paused"))
        auto = self.chat(client, body={"agent_id": "auto", "input": "Triage SUP-DEMO-8841"})
        self.assertEqual((auto.status_code, auto.json()["error"]), (503, "lab_paused"))
        self.gateway.review.assert_not_called()
        self.gateway.preview.assert_not_called()

    def test_a_paused_lab_refuses_the_agent_design_calls_too(self):
        client = self.client_for()
        body = {"instructions": "Summarize the notice and list what to ask before acting on it.",
                "prompt": "Sample notice: hours change to 8:00.", "confirm_cost": True}
        response = client.post("/api/prompt-agent-tries", json=body, headers=self.headers)
        self.assertEqual((response.status_code, response.json()["error"]), (503, "lab_paused"))
        self.gateway.preview.assert_not_called()

    def test_a_paused_lab_still_serves_pages_config_and_saved_chats(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "static").mkdir()
            (Path(directory) / "static" / "index.html").write_text("<h1>Lab</h1>", encoding="utf-8")
            with patch("app.ROOT", Path(directory)):
                client = self.client_for(history_store=MemoryStore())
            page = client.get("/")
            self.assertEqual((page.status_code, page.text), (200, "<h1>Lab</h1>"))
        self.assertEqual(client.get("/api/config", headers=self.headers).status_code, 200)
        self.assertEqual(client.get("/api/conversations", headers=self.headers).status_code, 200)
        saved = client.post("/api/conversations", json={"agent_id": "customer-support-escalation", "turns": []},
                            headers=self.headers)
        self.assertNotEqual(saved.status_code, 503)

    def test_a_paused_lab_does_not_start_warm_ups(self):
        client = self.client_for()
        body = {"agent_id": "customer-support-escalation", "thread": "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"}
        response = client.post("/api/warm", json=body, headers=self.headers)
        self.assertEqual((response.status_code, response.json()), (202, {"status": "skipped"}))
        self.gateway.warm_session.assert_not_called()

    def test_a_paused_lab_closes_voice_sessions(self):
        client = self.client_for()
        with self.assertRaises(WebSocketDisconnect) as closed:
            with client.websocket_connect("/api/voice/session?template_id=customer-support-escalation&mode=simulate",
                                          headers={"Origin": "https://testserver"}):
                pass
        self.assertEqual(closed.exception.code, 1013)

    def test_a_lab_that_is_not_paused_runs_normally(self):
        client = self.client_for(replace(self.settings, paused=False))
        self.assertEqual(self.chat(client).status_code, 200)

    def test_the_pause_is_logged_as_an_outcome_without_content(self):
        client = self.client_for()
        with self.assertLogs("uvicorn.error", level="INFO") as captured:
            self.chat(client)
        event = json.loads(captured.records[-1].getMessage())
        self.assertEqual((event["status"], event["outcome"]), (503, "lab_paused"))
        self.assertNotIn("Triage", json.dumps(event))


class SharedBudgetTests(LabLimitTestCase):
    """Chat turns and the agent design calls draw on the same daily budget."""

    def setUp(self):
        super().setUp()
        self.gateway.preview.return_value = ("completed", "Fictional answer.", [])
        self.settings = replace(self.settings, unfinished_agents=True,
                                creation=CreationSettings(False, "test-model", models={"reasoning": "reason-model"}))
        self.try_body = {"instructions": "Summarize the notice and list what to ask before acting on it.",
                         "prompt": "Sample notice: hours change to 8:00.", "confirm_cost": True}

    def test_design_calls_count_against_the_same_caller_budget(self):
        client = self.client_for()
        self.assertEqual(self.chat(client).status_code, 200)
        first = client.post("/api/prompt-agent-tries", json=self.try_body, headers=self.headers)
        self.assertEqual(first.status_code, 200)
        refused = client.post("/api/prompt-agent-tries", json=self.try_body, headers=self.headers)
        self.assertEqual((refused.status_code, refused.json()["error"]), (429, "daily_limit_caller"))
        self.assertEqual(refused.headers["Retry-After"], str(12 * 3600))
        self.assertEqual(self.chat(client).status_code, 429)
        self.assertEqual(self.gateway.preview.await_count, 1)

    def test_a_design_call_that_fails_validation_is_free(self):
        client = self.client_for(replace(self.settings, daily_turns_per_caller=1))
        bad = client.post("/api/prompt-agent-tries", json={**self.try_body, "confirm_cost": False}, headers=self.headers)
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(client.post("/api/prompt-agent-tries", json=self.try_body, headers=self.headers).status_code, 200)

    def test_a_design_call_that_was_only_busy_gives_the_turn_back(self):
        client = self.client_for(replace(self.settings, daily_turns_per_caller=1))
        self.gateway.preview.side_effect = UpstreamRateLimit()
        for _ in range(2):
            response = client.post("/api/prompt-agent-tries", json=self.try_body, headers=self.headers)
            self.assertEqual((response.status_code, response.json()["error"]), (429, "busy"))
        self.gateway.preview.side_effect = None
        self.gateway.preview.return_value = ("completed", "Fictional answer.", [])
        self.assertEqual(client.post("/api/prompt-agent-tries", json=self.try_body, headers=self.headers).status_code, 200)


class ModelBudgetRefundTests(LabLimitTestCase):
    def test_a_turn_held_back_by_a_models_own_per_minute_limit_is_not_spent(self):
        limits = {"model-router": {"requests_per_minute": 1, "tokens_per_minute": 100000}}
        now = SimpleNamespace(value=100.0)
        with patch("app.measured_answer_tokens", return_value={"customer-support-escalation": 900}), \
                patch("model_budget.time", SimpleNamespace(monotonic=lambda: now.value)):
            client = self.client_for(replace(self.settings, model_limits=limits, daily_turns_per_caller=2))
            self.assertEqual(self.chat(client).status_code, 200)
            for _ in range(3):
                response = self.chat(client)
                self.assertEqual((response.status_code, response.json()["error"]), (429, "busy"))
            now.value += 61
            self.assertEqual(self.chat(client).status_code, 200)
            now.value += 61
            response = self.chat(client)
            self.assertEqual((response.status_code, response.json()["error"]), (429, "daily_limit_caller"))
        self.assertEqual(self.gateway.review.await_count, 2)


if __name__ == "__main__":
    unittest.main()
