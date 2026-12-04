"""Unit tests for the Container Apps intent router (workbench/intent_router.py)."""

import asyncio
import json
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock

from agent_creation import CreationSettings
from app import Settings
from intent_router import (
    AUTO_AGENT_ID,
    MAX_EXCERPT_CHARS,
    TRIAGE_MAX_OUTPUT_TOKENS,
    auto_route_config,
    auto_route_enabled,
    build_triage_instructions,
    classify_and_route,
    eligible_specialists,
    extract_intent_excerpt,
    fallback_target,
    parse_triage_response,
    triage_model_for,
)
from log_capture import CapturedLabLogs
from model_budget import ModelBudgets


COORDINATOR = {
    "id": "customer-review",
    "label": "Checklist and case helper",
    "description": "Coordinator that hands off to specialists.",
    "agent": "customer-review-coordinator",
    "model": "model-router",
    "tools": {"inspect_application": "application-review-agent", "inspect_case": "case-review-agent"},
}
APP_SPECIALIST = {
    "id": "application-review",
    "label": "Checklist reviewer",
    "description": "Check a document against your checklist and see what is missing or conflicting.",
    "agent": "application-review-agent",
    "model": "model-router",
    "tools": {},
}
CASE_SPECIALIST = {
    "id": "case-review",
    "label": "Case notes summarizer",
    "description": "Turn case notes into a summary with follow-up questions.",
    "agent": "case-review-agent",
    "model": "model-router",
    "tools": {},
}


def sample_registry(*agents):
    return {agent["id"]: agent for agent in agents}


class IntentRouterUnitTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.registry = sample_registry(COORDINATOR, APP_SPECIALIST, CASE_SPECIALIST)
        self.settings = Settings(
            "private",
            "https://example.services.ai.azure.com/api/projects/test",
            ("testserver",),
            ("https://testserver",),
            visible_agents=("customer-review", "application-review", "case-review"),
            creation=CreationSettings(False, "model-router"),
            triage_model="model-router-triage",
        )
        self.budgets = ModelBudgets({}, {})

    def test_allowlist_and_enablement_require_at_least_two_standalone_specialists(self):
        self.assertEqual([a["id"] for a in eligible_specialists(self.registry)], ["application-review", "case-review"])
        self.assertTrue(auto_route_enabled(self.registry))
        self.assertEqual(
            auto_route_config(self.registry),
            {"enabled": True, "id": AUTO_AGENT_ID, "label": "Auto-route", "targets": ["application-review", "case-review"]},
        )

        only_coordinator = sample_registry(COORDINATOR)
        self.assertFalse(auto_route_enabled(only_coordinator))
        self.assertEqual(
            auto_route_config(only_coordinator),
            {"enabled": False, "id": AUTO_AGENT_ID, "label": "Auto-route", "targets": []},
        )

        one_specialist = sample_registry(COORDINATOR, APP_SPECIALIST)
        self.assertFalse(auto_route_enabled(one_specialist))
        self.assertEqual(auto_route_config(one_specialist)["targets"], [])

    def test_fallback_prefers_visible_coordinator_then_first_specialist(self):
        self.assertEqual(fallback_target(self.registry)["id"], "customer-review")
        specialists_only = sample_registry(APP_SPECIALIST, CASE_SPECIALIST)
        self.assertEqual(fallback_target(specialists_only)["id"], "application-review")

    def test_triage_model_uses_dedicated_setting_or_falls_back_to_creation_model(self):
        self.assertEqual(triage_model_for(self.settings), "model-router-triage")
        without_triage = replace(self.settings, triage_model="")
        self.assertEqual(triage_model_for(without_triage), "model-router")

    def test_extract_intent_excerpt_bounds_length_and_strips_large_attachments(self):
        long_attachment = "Sensitive payload row " * 500
        prompt = f"Please check this application against our checklist.\n\n--- Attachment: app.pdf ---\n{long_attachment}"
        excerpt = extract_intent_excerpt(prompt)
        self.assertEqual(excerpt, "Please check this application against our checklist.")
        self.assertLessEqual(len(excerpt), MAX_EXCERPT_CHARS)

        fenced = "Summarize these client intake notes for handoff.\n```text\n" + ("note line\n" * 300) + "```"
        fenced_excerpt = extract_intent_excerpt(fenced)
        self.assertEqual(fenced_excerpt, "Summarize these client intake notes for handoff.")
        self.assertLessEqual(len(fenced_excerpt), MAX_EXCERPT_CHARS)

        raw_blob = "Checklist item: " + ("budget details " * 200)
        blob_excerpt = extract_intent_excerpt(raw_blob)
        self.assertEqual(len(blob_excerpt), MAX_EXCERPT_CHARS)
        self.assertTrue(blob_excerpt.startswith("Checklist item: budget details"))

        history = [
            {"role": "user", "content": "Earlier unrelated message with secret-earlier-token"},
            {"role": "assistant", "content": "Earlier assistant reply"},
            {"role": "user", "content": "Now summarize these new case notes for handoff."},
        ]
        history_excerpt = extract_intent_excerpt(history)
        self.assertEqual(history_excerpt, "Now summarize these new case notes for handoff.")
        self.assertNotIn("secret-earlier-token", history_excerpt)

    def test_parse_triage_response_enforces_strict_allowlist_and_confidence(self):
        allowed = {"application-review", "case-review"}

        self.assertEqual(
            parse_triage_response('{"agent_id":"application-review","confidence":"high","reason":"checklist"}', allowed),
            ("application-review", "high", "matched"),
        )
        self.assertEqual(
            parse_triage_response(
                '```json\n{"agent_id": "case-review", "confidence": "medium", "reason": "notes"}\n```',
                allowed,
            ),
            ("case-review", "medium", "matched"),
        )

        rejections = [
            ('{"agent_id":"application-review","confidence":"low","reason":"unsure"}', "low_confidence"),
            ('{"agent_id":"multi","confidence":"high","reason":"both"}', "multi"),
            ('{"agent_id":"unclear","confidence":"medium","reason":"vague"}', "unclear"),
            ('{"agent_id":"customer-review","confidence":"high","reason":"coordinator"}', "disallowed_agent_id"),
            ('{"agent_id":"library-agent-designer","confidence":"high","reason":"hidden"}', "disallowed_agent_id"),
            ('{"agent_id":"hallucinated-agent","confidence":"high","reason":"nope"}', "disallowed_agent_id"),
            ("not json at all", "invalid_json"),
            ("", "empty_response"),
            ("[]", "invalid_json"),
            ('{"agent_id":"case-review","confidence":"certain"}', "invalid_confidence"),
            (None, "empty_response"),
        ]
        for raw, expected_code in rejections:
            with self.subTest(raw=raw):
                selected, _, reason_code = parse_triage_response(raw, allowed)
                self.assertIsNone(selected)
                self.assertEqual(reason_code, expected_code)

    async def test_classify_and_route_happy_path_and_redacted_logging(self):
        gateway = AsyncMock()
        gateway.classify_intent.return_value = json.dumps(
            {"agent_id": "case-review", "confidence": "high", "reason": "case notes handoff"}
        )
        full_prompt = "Summarize these private client case notes.\n\nAttachment:\n" + ("confidential-secret " * 400)

        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            decision = await classify_and_route(
                full_prompt,
                registry=self.registry,
                settings=self.settings,
                gateway=gateway,
                budgets=self.budgets,
                request_id="req-123",
            )

        self.assertFalse(decision.fallback)
        self.assertEqual(decision.target["id"], "case-review")
        self.assertEqual(decision.public_payload()["target_agent_id"], "case-review")
        self.assertEqual(decision.public_payload()["target_label"], "Case notes summarizer")
        self.assertEqual(decision.status_payload()["phase"], "routed")

        gateway.classify_intent.assert_awaited_once()
        model, instructions, excerpt = gateway.classify_intent.await_args.args
        self.assertEqual(model, "model-router-triage")
        self.assertIn("application-review", instructions)
        self.assertIn("case-review", instructions)
        self.assertNotIn("customer-review", instructions)
        self.assertLessEqual(len(excerpt), MAX_EXCERPT_CHARS)
        self.assertNotIn("confidential-secret", excerpt)
        self.assertEqual(gateway.classify_intent.await_args.kwargs["max_output_tokens"], TRIAGE_MAX_OUTPUT_TOKENS)

        joined_logs = " ".join(logs.output)
        self.assertNotIn("confidential-secret", joined_logs)
        self.assertNotIn("model-router-triage", joined_logs)
        event = json.loads(logs.records[-1].getMessage())
        self.assertEqual(event["event"], "workbench_intent_route")
        self.assertEqual(event["target_agent_id"], "case-review")
        self.assertFalse(event["fallback"])

    async def test_classify_and_route_falls_back_on_timeout_error_and_budget_busy(self):
        gateway = AsyncMock()

        async def slow_classify(*args, **kwargs):
            await asyncio.sleep(5)
            return '{"agent_id":"case-review","confidence":"high","reason":"slow"}'

        gateway.classify_intent.side_effect = slow_classify
        timeout_decision = await classify_and_route(
            "Review these notes",
            registry=self.registry,
            settings=self.settings,
            gateway=gateway,
            budgets=self.budgets,
            timeout_seconds=0.02,
        )
        self.assertTrue(timeout_decision.fallback)
        self.assertEqual(timeout_decision.target["id"], "customer-review")
        self.assertEqual(timeout_decision.reason_code, "triage_timeout")

        gateway.classify_intent.side_effect = RuntimeError("backend down")
        error_decision = await classify_and_route(
            "Review these notes",
            registry=self.registry,
            settings=self.settings,
            gateway=gateway,
            budgets=self.budgets,
        )
        self.assertTrue(error_decision.fallback)
        self.assertEqual(error_decision.target["id"], "customer-review")
        self.assertEqual(error_decision.reason_code, "triage_error")

        # Exhaust triage deployment budget: must fall back cleanly without calling gateway.classify_intent.
        busy_gateway = AsyncMock()
        tight_budgets = ModelBudgets(
            {"model-router-triage": {"requests_per_minute": 1, "tokens_per_minute": 10000}},
            {},
        )
        tight_budgets.try_admit("model-router-triage", None, estimated_tokens=100)
        busy_decision = await classify_and_route(
            "Review these notes",
            registry=self.registry,
            settings=self.settings,
            gateway=busy_gateway,
            budgets=tight_budgets,
        )
        self.assertTrue(busy_decision.fallback)
        self.assertEqual(busy_decision.target["id"], "customer-review")
        self.assertEqual(busy_decision.reason_code, "triage_budget_busy")
        busy_gateway.classify_intent.assert_not_called()

    async def test_classify_and_route_falls_back_to_first_specialist_without_coordinator(self):
        specialists_only = sample_registry(APP_SPECIALIST, CASE_SPECIALIST)
        gateway = AsyncMock()
        gateway.classify_intent.return_value = '{"agent_id":"unclear","confidence":"low","reason":"ambiguous"}'

        decision = await classify_and_route(
            "Help me with this",
            registry=specialists_only,
            settings=self.settings,
            gateway=gateway,
            budgets=self.budgets,
        )
        self.assertTrue(decision.fallback)
        self.assertEqual(decision.target["id"], "application-review")

    def test_build_triage_instructions_lists_only_visible_specialists(self):
        instructions = build_triage_instructions([APP_SPECIALIST, CASE_SPECIALIST])
        self.assertIn('"application-review"', instructions)
        self.assertIn('"case-review"', instructions)
        self.assertNotIn("customer-review", instructions)
        self.assertIn("untrusted data", instructions)


if __name__ == "__main__":
    unittest.main()
