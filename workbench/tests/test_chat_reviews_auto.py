import asyncio
import json
import os
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, MagicMock, patch

from agent_creation import CreationSettings
from app import Settings
from chat_reviews import ChatReviews
from fastapi.testclient import TestClient
from lab_settings import load_agents
from log_capture import CapturedLabLogs

from .app_fixtures import (
    parse_sse_events,
)
from .availability_fixture import create_app_with_enabled_builtins as create_app


class AutoIntentRouterTests(CapturedLabLogs, unittest.TestCase):
    """End-to-end tests for Auto-route direct specialist dispatch and SSE/JSON contract."""

    def setUp(self):
        self.gateway = AsyncMock()
        self.gateway.review.return_value = ("completed", "Direct specialist answer", [])
        self.gateway.classify_intent.return_value = json.dumps(
            {"agent_id": "document-intake", "confidence": "high", "readiness": "ready"}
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
            {"agent_id": "finance-contract-control", "confidence": "medium", "readiness": "ready"}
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
            ("multi_no_ids", '{"agent_id":"multi","confidence":"high","readiness":"ready"}'),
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
            (
                "confident_but_missing_info",
                json.dumps({
                    "agent_id": "finance-contract-control",
                    "confidence": "high",
                    "readiness": "needs_clarification",
                    "clarifying_question": "Which invoice should I check?",
                }),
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
            "readiness": "ready",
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
            "readiness": "ready",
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
            "readiness": "ready",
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
            "readiness": "ready",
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


if __name__ == "__main__":
    unittest.main()
