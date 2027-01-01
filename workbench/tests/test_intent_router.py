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
    TRIAGE_TIMEOUT_SECONDS,
    auto_route_config,
    auto_route_enabled,
    build_triage_instructions,
    classify_and_route,
    eligible_specialists,
    extract_intent_excerpt,
    fallback_target,
    parse_triage_response,
    parse_triage_router_models,
    triage_model_for,
    triage_router_options,
)
from log_capture import CapturedLabLogs
from model_budget import ModelBudgets


COORDINATOR = {
    "id": "flagship-coordinator",
    "label": "Flagship workflow helper",
    "description": "Coordinator that hands off to specialists.",
    "agent": "flagship-coordinator-agent",
    "model": "model-router",
    "tools": {
        "inspect_document": "document-intake",
        "inspect_escalation": "customer-support-escalation",
    },
}
INTAKE_SPECIALIST = {
    "id": "document-intake",
    "label": "Document & form extraction",
    "description": "Extract structured fields from forms and flag missing or conflicting entries.",
    "agent": "document-intake",
    "model": "model-router",
    "tools": {},
}
ESCALATION_SPECIALIST = {
    "id": "customer-support-escalation",
    "label": "Support escalation triage",
    "description": "Triage SLA escalations into severity, missing facts, and an unsent reply draft.",
    "agent": "customer-support-escalation",
    "model": "model-router",
    "tools": {},
}


def sample_registry(*agents):
    return {agent["id"]: agent for agent in agents}


class IntentRouterUnitTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.registry = sample_registry(COORDINATOR, INTAKE_SPECIALIST, ESCALATION_SPECIALIST)
        self.settings = Settings(
            "private",
            "https://example.services.ai.azure.com/api/projects/test",
            ("testserver",),
            ("https://testserver",),
            visible_agents=("flagship-coordinator", "document-intake", "customer-support-escalation"),
            creation=CreationSettings(False, "model-router"),
            triage_model="model-router-triage",
        )
        self.budgets = ModelBudgets({}, {})

    def test_allowlist_and_enablement_require_at_least_two_standalone_specialists(self):
        self.assertEqual(
            [a["id"] for a in eligible_specialists(self.registry)],
            ["document-intake", "customer-support-escalation"],
        )
        self.assertTrue(auto_route_enabled(self.registry))
        self.assertEqual(
            auto_route_config(self.registry),
            {
                "enabled": True,
                "id": AUTO_AGENT_ID,
                "label": "Auto-route",
                "targets": ["document-intake", "customer-support-escalation"],
            },
        )

        only_coordinator = sample_registry(COORDINATOR)
        self.assertFalse(auto_route_enabled(only_coordinator))
        self.assertEqual(
            auto_route_config(only_coordinator),
            {"enabled": False, "id": AUTO_AGENT_ID, "label": "Auto-route", "targets": []},
        )

        one_specialist = sample_registry(COORDINATOR, INTAKE_SPECIALIST)
        self.assertFalse(auto_route_enabled(one_specialist))
        self.assertEqual(auto_route_config(one_specialist)["targets"], [])

    def test_fallback_prefers_visible_coordinator_then_first_specialist(self):
        self.assertEqual(fallback_target(self.registry)["id"], "flagship-coordinator")
        specialists_only = sample_registry(INTAKE_SPECIALIST, ESCALATION_SPECIALIST)
        self.assertEqual(fallback_target(specialists_only)["id"], "document-intake")

    def test_triage_model_uses_dedicated_setting_or_falls_back_to_creation_model(self):
        self.assertEqual(triage_model_for(self.settings), "model-router-triage")
        without_triage = replace(self.settings, triage_model="")
        self.assertEqual(triage_model_for(without_triage), "model-router")

    def test_triage_router_options_pin_models_only_for_router_deployments(self):
        expected = {
            "extra_headers": {"Foundry-Features": "ModelRouterControls=V1Preview"},
            "extra_body": {"routing_config": {
                "mode": "cost",
                "models": ["gpt-4.1-mini", "gpt-4.1-nano"],
                "session_affinity": {"strategy": "none"},
            }},
        }
        for deployment in ("model-router", "Model-Router-Triage"):
            self.assertEqual(triage_router_options(deployment, ("gpt-4.1-mini", "gpt-4.1-nano")), expected)
        self.assertEqual(triage_router_options("gpt-4.1", ("gpt-4.1-mini",)), {})
        self.assertEqual(triage_router_options("model-router", ()), {})

    def test_parse_triage_router_models_defaults_when_unset_and_disables_when_blank(self):
        self.assertEqual(parse_triage_router_models(None), ("gpt-4.1-mini",))
        self.assertEqual(parse_triage_router_models(""), ())
        self.assertEqual(parse_triage_router_models(" gpt-4.1-nano , ,gpt-4.1-mini,gpt-4.1-nano"), ("gpt-4.1-nano", "gpt-4.1-mini"))
        for bad in ("bad model", "gpt-4.1-mini;x", ",".join(f"m{index}" for index in range(9))):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "WORKBENCH_TRIAGE_ROUTER_MODELS"):
                parse_triage_router_models(bad)

    def test_extract_intent_excerpt_bounds_length_and_strips_large_attachments(self):
        long_attachment = "Sensitive payload row " * 500
        prompt = f"Please extract fields from this form.\n\n--- Attachment: form.pdf ---\n{long_attachment}"
        excerpt = extract_intent_excerpt(prompt)
        self.assertEqual(excerpt, "Please extract fields from this form.")
        self.assertLessEqual(len(excerpt), MAX_EXCERPT_CHARS)

        fenced = "Triage this support escalation ticket.\n```text\n" + ("ticket line\n" * 300) + "```"
        fenced_excerpt = extract_intent_excerpt(fenced)
        self.assertEqual(fenced_excerpt, "Triage this support escalation ticket.")
        self.assertLessEqual(len(fenced_excerpt), MAX_EXCERPT_CHARS)

        raw_blob = "Form field item: " + ("budget details " * 200)
        blob_excerpt = extract_intent_excerpt(raw_blob)
        self.assertEqual(len(blob_excerpt), MAX_EXCERPT_CHARS)
        self.assertTrue(blob_excerpt.startswith("Form field item: budget details"))

        history = [
            {"role": "user", "content": "Earlier unrelated message with secret-earlier-token"},
            {"role": "assistant", "content": "Earlier assistant reply"},
            {"role": "user", "content": "Now triage this new escalation ticket."},
        ]
        history_excerpt = extract_intent_excerpt(history)
        self.assertEqual(history_excerpt, "Now triage this new escalation ticket.")
        self.assertNotIn("secret-earlier-token", history_excerpt)

    def test_parse_triage_response_enforces_strict_allowlist_and_confidence(self):
        allowed = {"document-intake", "customer-support-escalation"}

        self.assertEqual(
            parse_triage_response('{"agent_id":"document-intake","confidence":"high","readiness":"ready"}', allowed),
            ("document-intake", "high", "matched"),
        )
        self.assertEqual(
            parse_triage_response(
                '```json\n{"agent_id":"customer-support-escalation","confidence":"medium","readiness":"ready"}\n```',
                allowed,
            ),
            ("customer-support-escalation", "medium", "matched"),
        )

        rejections = [
            ('{"agent_id":"document-intake","confidence":"low","reason":"unsure"}', "low_confidence"),
            ('{"agent_id":"multi","confidence":"high","readiness":"ready"}', "multi"),
            ('{"agent_id":"unclear","confidence":"medium","reason":"vague"}', "unclear"),
            ('{"agent_id":"flagship-coordinator","confidence":"high","reason":"coordinator"}', "disallowed_agent_id"),
            ('{"agent_id":"library-agent-designer","confidence":"high","reason":"hidden"}', "disallowed_agent_id"),
            ('{"agent_id":"hallucinated-agent","confidence":"high","reason":"nope"}', "disallowed_agent_id"),
            ("not json at all", "invalid_json"),
            ("", "empty_response"),
            ("[]", "invalid_json"),
            ('{"agent_id":"customer-support-escalation","confidence":"certain"}', "invalid_confidence"),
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
            {"agent_id": "customer-support-escalation", "confidence": "high", "readiness": "ready"}
        )
        full_prompt = "Triage this private customer escalation.\n\nAttachment:\n" + ("confidential-secret " * 400)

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
        self.assertEqual(decision.target["id"], "customer-support-escalation")
        self.assertEqual(decision.public_payload()["target_agent_id"], "customer-support-escalation")
        self.assertEqual(decision.public_payload()["target_label"], "Support escalation triage")
        self.assertEqual(decision.status_payload()["phase"], "routed")

        gateway.classify_intent.assert_awaited_once()
        model, instructions, excerpt = gateway.classify_intent.await_args.args
        self.assertEqual(model, "model-router-triage")
        self.assertIn("document-intake", instructions)
        self.assertIn("customer-support-escalation", instructions)
        self.assertNotIn("flagship-coordinator", instructions)
        self.assertLessEqual(len(excerpt), MAX_EXCERPT_CHARS)
        self.assertNotIn("confidential-secret", excerpt)
        self.assertEqual(gateway.classify_intent.await_args.kwargs["max_output_tokens"], TRIAGE_MAX_OUTPUT_TOKENS)

        joined_logs = " ".join(logs.output)
        self.assertNotIn("confidential-secret", joined_logs)
        self.assertNotIn("model-router-triage", joined_logs)
        event = json.loads(logs.records[-1].getMessage())
        self.assertEqual(event["event"], "workbench_intent_route")
        self.assertEqual(event["target_agent_id"], "customer-support-escalation")
        self.assertFalse(event["fallback"])

    async def test_classify_and_route_falls_back_on_timeout_error_and_budget_busy(self):
        gateway = AsyncMock()

        async def slow_classify(*args, **kwargs):
            await asyncio.sleep(5)
            return '{"agent_id":"customer-support-escalation","confidence":"high","reason":"slow"}'

        gateway.classify_intent.side_effect = slow_classify
        timeout_decision = await classify_and_route(
            "Triage these notes",
            registry=self.registry,
            settings=self.settings,
            gateway=gateway,
            budgets=self.budgets,
            timeout_seconds=0.02,
        )
        self.assertTrue(timeout_decision.fallback)
        self.assertEqual(timeout_decision.target["id"], "flagship-coordinator")
        self.assertEqual(timeout_decision.reason_code, "triage_timeout")

        gateway.classify_intent.side_effect = RuntimeError("backend down")
        error_decision = await classify_and_route(
            "Triage these notes",
            registry=self.registry,
            settings=self.settings,
            gateway=gateway,
            budgets=self.budgets,
        )
        self.assertTrue(error_decision.fallback)
        self.assertEqual(error_decision.target["id"], "flagship-coordinator")
        self.assertEqual(error_decision.reason_code, "triage_error")

        # Exhaust triage deployment budget: must fall back cleanly without calling gateway.classify_intent.
        busy_gateway = AsyncMock()
        tight_budgets = ModelBudgets(
            {"model-router-triage": {"requests_per_minute": 1, "tokens_per_minute": 10000}},
            {},
        )
        tight_budgets.try_admit("model-router-triage", None, estimated_tokens=100)
        busy_decision = await classify_and_route(
            "Triage these notes",
            registry=self.registry,
            settings=self.settings,
            gateway=busy_gateway,
            budgets=tight_budgets,
        )
        self.assertTrue(busy_decision.fallback)
        self.assertEqual(busy_decision.target["id"], "flagship-coordinator")
        self.assertEqual(busy_decision.reason_code, "triage_budget_busy")
        busy_gateway.classify_intent.assert_not_called()

    async def test_triage_error_fallback_logs_the_error_type_and_status_but_not_the_prompt(self):
        class UpstreamError(Exception):
            status_code = 429

        for problem, expected in ((UpstreamError("quota for private-prompt"), {"error_type": "UpstreamError", "status_code": 429}),
                                  (RuntimeError("private-prompt"), {"error_type": "RuntimeError"})):
            with self.subTest(error=type(problem).__name__):
                gateway = AsyncMock()
                gateway.classify_intent.side_effect = problem
                with self.assertLogs("uvicorn.error", level="INFO") as logs:
                    decision = await classify_and_route(
                        "Triage private-prompt",
                        registry=self.registry,
                        settings=self.settings,
                        gateway=gateway,
                        budgets=self.budgets,
                    )
                self.assertEqual(decision.reason_code, "triage_error")
                event = json.loads(logs.records[-1].getMessage())
                self.assertEqual(event["reason_code"], "triage_error")
                self.assertEqual({key: event.get(key) for key in expected}, expected)
                self.assertEqual("status_code" in event, "status_code" in expected)
                self.assertNotIn("private-prompt", " ".join(logs.output))

    async def test_classify_and_route_falls_back_to_first_specialist_without_coordinator(self):
        specialists_only = sample_registry(INTAKE_SPECIALIST, ESCALATION_SPECIALIST)
        gateway = AsyncMock()
        gateway.classify_intent.return_value = "not valid json"

        decision = await classify_and_route(
            "Help me with this",
            registry=specialists_only,
            settings=self.settings,
            gateway=gateway,
            budgets=self.budgets,
        )
        self.assertTrue(decision.fallback)
        self.assertEqual(decision.action, "fallback")
        self.assertEqual(decision.target["id"], "document-intake")

    async def test_classify_and_route_clarifies_when_ambiguous_without_coordinator(self):
        specialists_only = sample_registry(INTAKE_SPECIALIST, ESCALATION_SPECIALIST)
        gateway = AsyncMock()
        gateway.classify_intent.return_value = json.dumps({
            "agent_id": "unclear",
            "confidence": "low",
            "reason": "ambiguous",
            "clarifying_question": "Are you extracting form fields or triaging a support escalation?",
        })

        decision = await classify_and_route(
            "Help me with this",
            registry=specialists_only,
            settings=self.settings,
            gateway=gateway,
            budgets=self.budgets,
        )
        self.assertFalse(decision.fallback)
        self.assertEqual(decision.action, "clarify")
        self.assertEqual(decision.target["id"], AUTO_AGENT_ID)
        self.assertIn("Are you extracting form fields", decision.clarify_text)
        self.assertIn("Document & form extraction", decision.clarify_text)
        self.assertIn("Support escalation triage", decision.clarify_text)
        self.assertEqual(decision.public_payload()["action"], "clarify")
        self.assertEqual(decision.status_payload()["action"], "clarify")

        # Low-confidence single specialist without coordinator also asks for clarification.
        gateway.classify_intent.return_value = json.dumps({
            "agent_id": "document-intake",
            "confidence": "low",
            "reason": "unsure",
        })
        low_decision = await classify_and_route(
            "Can you look at this?",
            registry=specialists_only,
            settings=self.settings,
            gateway=gateway,
            budgets=self.budgets,
        )
        self.assertEqual(low_decision.action, "clarify")
        self.assertFalse(low_decision.fallback)

    async def test_classify_and_route_multi_specialist_fanout_and_coordinator_preference(self):
        specialists_only = sample_registry(INTAKE_SPECIALIST, ESCALATION_SPECIALIST)
        gateway = AsyncMock()
        gateway.classify_intent.return_value = json.dumps({
            "agent_id": "multi",
            "agent_ids": ["document-intake", "hidden-agent", "customer-support-escalation", "document-intake"],
            "confidence": "high",
            "readiness": "ready",
        })

        decision = await classify_and_route(
            "Extract the fields from this form and triage the customer SLA escalation.",
            registry=specialists_only,
            settings=self.settings,
            gateway=gateway,
            budgets=self.budgets,
        )
        self.assertFalse(decision.fallback)
        self.assertEqual(decision.action, "multi")
        self.assertEqual([a["id"] for a in decision.targets], ["document-intake", "customer-support-escalation"])
        self.assertEqual(
            decision.public_payload()["target_agent_ids"],
            ["document-intake", "customer-support-escalation"],
        )
        self.assertEqual(
            decision.status_payload()["agent_ids"],
            ["document-intake", "customer-support-escalation"],
        )

        # When a coordinator exists, multi still delegates cleanly to the coordinator.
        coord_decision = await classify_and_route(
            "Extract the fields from this form and triage the customer SLA escalation.",
            registry=self.registry,
            settings=self.settings,
            gateway=gateway,
            budgets=self.budgets,
        )
        self.assertTrue(coord_decision.fallback)
        self.assertEqual(coord_decision.action, "fallback")
        self.assertEqual(coord_decision.target["id"], "flagship-coordinator")

    async def test_classify_and_route_requires_readiness_even_with_high_confidence(self):
        registry = sample_registry(INTAKE_SPECIALIST, ESCALATION_SPECIALIST)
        gateway = AsyncMock()
        for result, question in (
            ({"agent_id": "document-intake", "readiness": "needs_clarification"},
             "Which form should I look at?"),
            ({"agent_id": "document-intake"}, ""),
            ({"agent_id": "document-intake", "readiness": True}, ""),
            ({"agent_id": "multi", "readiness": "ready", "agent_ids": list(registry)},
             "Which ticket should I check alongside the form?"),
        ):
            with self.subTest(result=result, question=question):
                gateway.classify_intent.return_value = json.dumps({
                    **result, "confidence": "high", "clarifying_question": question,
                })
                decision = await classify_and_route(
                    "Review this for me.",
                    registry=registry,
                    settings=self.settings,
                    gateway=gateway,
                    budgets=self.budgets,
                )
                self.assertEqual(decision.action, "clarify")
                self.assertEqual(decision.reason_code, "not_ready")
                self.assertEqual(decision.targets, ())
                self.assertIn(question or "tell me a bit about what you'd like", decision.clarify_text)

    def test_build_triage_instructions_lists_only_visible_specialists(self):
        instructions = build_triage_instructions([INTAKE_SPECIALIST, ESCALATION_SPECIALIST])
        self.assertIn('"document-intake"', instructions)
        self.assertIn('"customer-support-escalation"', instructions)
        self.assertNotIn("flagship-coordinator", instructions)
        self.assertIn("untrusted data", instructions)
        self.assertIn("conversational or meta question", instructions)
        self.assertIn("Try Auto-Route", instructions)
        self.assertIn("Built-in examples", instructions)
        self.assertIn("Import an agent", instructions)

    async def test_conversation_only_offers_workflows_enabled_for_the_current_lab(self):
        registry = sample_registry(
            {**INTAKE_SPECIALIST, "id": "created-first"},
            {**ESCALATION_SPECIALIST, "id": "created-second"},
        )
        gateway = AsyncMock()
        gateway.classify_intent.return_value = json.dumps({
            "agent_id": "unclear", "confidence": "high", "readiness": "needs_clarification",
            "clarifying_question": "Hi! What would you like to try?",
        })
        decision = await classify_and_route(
            "Hi, what can we do here?", registry=registry, settings=replace(self.settings, library_preview=False),
            gateway=gateway, budgets=self.budgets,
        )
        instructions = gateway.classify_intent.await_args.args[1]
        self.assertNotIn("Import an agent", instructions)
        self.assertNotIn("Built-in examples", instructions)
        self.assertIn("Try Auto-Route", instructions)
        self.assertEqual(decision.targets, ())
        self.assertEqual(decision.clarify_text.splitlines(), [
            "Hi! What would you like to try?", "",
            "Here's who can help in this Lab: Document & form extraction, Support escalation triage.",
        ])

    async def test_default_triage_timeout_and_clamping_to_request_timeout(self):
        self.assertEqual(TRIAGE_TIMEOUT_SECONDS, 20.0)
        gateway = AsyncMock()
        gateway.classify_intent.return_value = json.dumps({
            "agent_id": "document-intake",
            "confidence": "high",
            "readiness": "ready",
        })
        await classify_and_route(
            "Extract fields from form FORM-1",
            registry=self.registry,
            settings=self.settings,
            gateway=gateway,
            budgets=self.budgets,
        )
        self.assertEqual(gateway.classify_intent.await_args.kwargs["timeout_seconds"], 20.0)

        short_settings = replace(self.settings, timeout=8.0, triage_timeout=30.0)
        await classify_and_route(
            "Extract fields from form FORM-2",
            registry=self.registry,
            settings=short_settings,
            gateway=gateway,
            budgets=self.budgets,
        )
        self.assertEqual(gateway.classify_intent.await_args.kwargs["timeout_seconds"], 8.0)

    async def test_classify_and_route_attaches_triage_usage_and_model_to_decision(self):
        specialists_only = sample_registry(INTAKE_SPECIALIST, ESCALATION_SPECIALIST)
        gateway = AsyncMock()

        async def classify_with_usage(*args, **kwargs):
            kwargs["usage"].append({"input_tokens": 50, "output_tokens": 20, "total_tokens": 70, "model": "gpt-4.1-mini"})
            return json.dumps({
                "agent_id": "unclear",
                "confidence": "low",
                "reason": "greeting",
                "clarifying_question": "Hi! Happy to chat first — what would you like to try?",
            })

        gateway.classify_intent.side_effect = classify_with_usage
        decision = await classify_and_route(
            "Hey, what else can we do here?",
            registry=specialists_only,
            settings=self.settings,
            gateway=gateway,
            budgets=self.budgets,
        )
        self.assertEqual(decision.action, "clarify")
        self.assertEqual(decision.triage_model, "model-router-triage")
        self.assertEqual(len(decision.usage), 1)
        self.assertEqual(decision.usage[0]["total_tokens"], 70)

    def test_parse_triage_response_handles_large_unclosed_fences_in_linear_time(self):
        import time

        allowed = {"document-intake", "customer-support-escalation"}
        adversarial = "```json" + (" " * 50_000) + "x"
        started = time.perf_counter()
        selected, confidence, reason_code = parse_triage_response(adversarial, allowed)
        elapsed_ms = (time.perf_counter() - started) * 1000
        self.assertIsNone(selected)
        self.assertEqual(confidence, "low")
        self.assertEqual(reason_code, "invalid_json")
        self.assertLess(elapsed_ms, 500)

        self.assertEqual(extract_intent_excerpt("Triage this form", max_chars=0), "")
        self.assertEqual(extract_intent_excerpt("Triage this form", max_chars=-10), "")


if __name__ == "__main__":
    unittest.main()
