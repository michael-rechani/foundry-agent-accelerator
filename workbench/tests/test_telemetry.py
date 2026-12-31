"""Unit tests for the opt-in, metadata-only OpenTelemetry GenAI telemetry emitter."""

import json
import os
import sys
import types
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode

from app import FoundryGateway, Settings, create_app
from library_preview import PREVIEW_AGENT
from log_capture import CapturedLabLogs
from mcp_tools import MCPToolPlane
from request_guard import ContentFilterBlocked
from telemetry import PRIVACY_ENV_VARS, SERVICE_NAME, LabTelemetry

VALID_TEST_CONNECTION_STRING = (
    "InstrumentationKey=00000000-0000-0000-0000-000000000000;"
    "IngestionEndpoint=https://eastus-0.in.applicationinsights.azure.com/;"
    "LiveEndpoint=https://eastus.livediagnostics.monitor.azure.com/"
)


def _fake_response(
    *,
    status="completed",
    text="Sensitive reply body SECRET_REPLY_7711",
    model="gpt-5.4-mini-2026-03-17",
    input_tokens=120,
    output_tokens=45,
    output=None,
    incomplete_details=None,
):
    output_items = list(output) if output is not None else [
        {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": text}],
        }
    ]
    usage_obj = None
    if input_tokens is not None or output_tokens is not None:
        total = (input_tokens or 0) + (output_tokens or 0)
        usage_obj = SimpleNamespace(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total,
            input_tokens_details=SimpleNamespace(cached_tokens=0),
            output_tokens_details=SimpleNamespace(reasoning_tokens=0),
            model_dump=lambda: {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": total,
                "input_tokens_details": {"cached_tokens": 0},
                "output_tokens_details": {"reasoning_tokens": 0},
            },
        )
    return SimpleNamespace(
        status=status,
        output_text=text,
        model=model,
        usage=usage_obj,
        incomplete_details=incomplete_details,
        error=None,
        metadata={},
        model_extra={},
        model_dump=lambda **_kwargs: {"output": output_items},
    )


def _span_text_blob(span) -> str:
    payload = {
        "name": span.name,
        "attributes": dict(span.attributes or {}),
        "resource": dict(span.resource.attributes or {}),
        "status": getattr(span.status, "description", None),
        "events": [
            {"name": ev.name, "attributes": dict(ev.attributes or {})}
            for ev in (span.events or ())
        ],
    }
    return json.dumps(payload, default=str)


class TelemetryInitializationTests(CapturedLabLogs, unittest.TestCase):
    def test_disabled_by_default_when_connection_string_unset(self):
        env = {k: v for k, v in os.environ.items() if k != "APPLICATIONINSIGHTS_CONNECTION_STRING"}
        global_before = trace.get_tracer_provider()
        with patch.dict(os.environ, env, clear=True):
            telemetry = LabTelemetry.from_env()

        self.assertFalse(telemetry.enabled)
        self.assertIsNone(telemetry._provider)
        self.assertIsNone(telemetry._tracer)
        self.assertIsNone(telemetry._credential)
        self.assertIs(trace.get_tracer_provider(), global_before)

        with telemetry.trace_agent_invocation("customer-support-escalation-agent", "hosted") as rec:
            rec.record_usage([{"reported_model": "gpt-4.1", "input_tokens": 10, "output_tokens": 5}])
            rec.mark_error("timeout")
        with telemetry.trace_tool_execution("lookup_order", "purchasing-order-assistant-agent") as rec:
            rec.mark_error("tool_failed")
        telemetry.shutdown()

    def test_enabled_from_env_sets_privacy_vars_and_uses_managed_identity_when_client_id_present(self):
        fake_cred = MagicMock()
        fake_exporter = MagicMock()
        global_before = trace.get_tracer_provider()
        seen_env_at_exporter_init = {}

        def _capture_exporter(**kwargs):
            for key in PRIVACY_ENV_VARS:
                seen_env_at_exporter_init[key] = os.environ.get(key)
            return fake_exporter

        env = {
            "APPLICATIONINSIGHTS_CONNECTION_STRING": VALID_TEST_CONNECTION_STRING,
            "AZURE_CLIENT_ID": "11111111-2222-3333-4444-555555555555",
            "WORKBENCH_TELEMETRY_SKIP_HOSTED_AGENT_SPANS": "true",
            "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "true",
            "AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED": "true",
            "ENABLE_SENSITIVE_DATA": "true",
        }
        with (
            patch.dict(os.environ, env, clear=True),
            patch("azure.identity.ManagedIdentityCredential", return_value=fake_cred) as mi_cls,
            patch("azure.identity.DefaultAzureCredential") as dac_cls,
            patch(
                "azure.monitor.opentelemetry.exporter.AzureMonitorTraceExporter",
                side_effect=_capture_exporter,
            ) as exp_cls,
        ):
            telemetry = LabTelemetry.from_env()
            try:
                self.assertTrue(telemetry.enabled)
                self.assertTrue(telemetry.skip_hosted_agent_spans)
                self.assertEqual(seen_env_at_exporter_init, PRIVACY_ENV_VARS)
                mi_cls.assert_called_once_with(client_id="11111111-2222-3333-4444-555555555555")
                dac_cls.assert_not_called()
                exp_cls.assert_called_once_with(
                    connection_string=VALID_TEST_CONNECTION_STRING,
                    credential=fake_cred,
                    disable_offline_storage=True,
                )
                self.assertIs(trace.get_tracer_provider(), global_before)
            finally:
                telemetry.shutdown()
                telemetry.shutdown()

        fake_cred.close.assert_called_once()
        self.assertFalse(telemetry.enabled)

    def test_enabled_from_env_uses_default_azure_credential_without_client_id(self):
        fake_cred = MagicMock()
        fake_exporter = MagicMock()
        env = {"APPLICATIONINSIGHTS_CONNECTION_STRING": VALID_TEST_CONNECTION_STRING}
        with (
            patch.dict(os.environ, env, clear=True),
            patch("azure.identity.DefaultAzureCredential", return_value=fake_cred) as dac_cls,
            patch("azure.identity.ManagedIdentityCredential") as mi_cls,
            patch(
                "azure.monitor.opentelemetry.exporter.AzureMonitorTraceExporter",
                return_value=fake_exporter,
            ),
        ):
            telemetry = LabTelemetry.from_env()
            try:
                self.assertTrue(telemetry.enabled)
                self.assertFalse(telemetry.skip_hosted_agent_spans)
                dac_cls.assert_called_once_with()
                mi_cls.assert_not_called()
            finally:
                telemetry.shutdown()

        fake_cred.close.assert_called_once()

    def test_malformed_connection_string_degrades_cleanly_without_leaking_secret(self):
        secret_cs = "MalformedConnectionString=SECRET_CONN_SENTINEL_88421"
        env = {"APPLICATIONINSIGHTS_CONNECTION_STRING": secret_cs}
        with patch.dict(os.environ, env, clear=True), self.assertLogs("uvicorn.error", level="WARNING") as captured:
            telemetry = LabTelemetry.from_env()

        self.assertFalse(telemetry.enabled)
        self.assertIsNone(telemetry._provider)
        self.assertIsNone(telemetry._credential)
        self.assertTrue(
            any("workbench_telemetry_init_failed" in msg for msg in captured.output),
            f"Expected safe init warning in logs, got: {captured.output}",
        )
        for msg in captured.output:
            self.assertNotIn("SECRET_CONN_SENTINEL_88421", msg)
            self.assertNotIn(secret_cs, msg)

        # App still starts cleanly when APPLICATIONINSIGHTS_CONNECTION_STRING is malformed.
        settings = Settings(
            "preview",
            "https://example.services.ai.azure.com/api/projects/test",
            ("localhost",),
            ("http://localhost",),
        )
        with patch.dict(os.environ, env, clear=True):
            with TestClient(create_app(settings), base_url="http://localhost") as client:
                response = client.get("/healthz")
                self.assertEqual(response.status_code, 200)


class TelemetrySpanSchemaTests(unittest.TestCase):
    def setUp(self):
        self.exporter = InMemorySpanExporter()
        self.telemetry = LabTelemetry.from_span_processor(SimpleSpanProcessor(self.exporter))

    def tearDown(self):
        self.telemetry.shutdown()

    def test_invoke_agent_span_attributes_and_usage_sum(self):
        with self.telemetry.trace_agent_invocation(
            agent_name="customer-support-escalation-agent",
            agent_kind="hosted",
            routing_mode="direct",
        ) as recorder:
            recorder.record_usage([
                {"reported_model": "gpt-5.4-mini-2026-03-17", "input_tokens": 110, "output_tokens": 40},
                {"model": "gpt-5.4-mini-2026-03-17", "input_tokens": 90, "output_tokens": 35},
            ])

        spans = self.exporter.get_finished_spans()
        self.assertEqual(len(spans), 1)
        span = spans[0]
        self.assertEqual(span.name, "invoke_agent customer-support-escalation-agent")
        self.assertEqual(span.kind, SpanKind.CLIENT)
        self.assertEqual(span.resource.attributes["service.name"], SERVICE_NAME)
        self.assertEqual(span.attributes["gen_ai.operation.name"], "invoke_agent")
        self.assertEqual(span.attributes["gen_ai.agent.name"], "customer-support-escalation-agent")
        self.assertEqual(span.attributes["obs.agent.kind"], "hosted")
        self.assertEqual(span.attributes["obs.routing.mode"], "direct")
        self.assertEqual(span.attributes["gen_ai.response.model"], "gpt-5.4-mini-2026-03-17")
        self.assertEqual(span.attributes["gen_ai.usage.input_tokens"], 200)
        self.assertEqual(span.attributes["gen_ai.usage.output_tokens"], 75)
        self.assertNotEqual(span.status.status_code, StatusCode.ERROR)
        self.assertEqual(len(span.events), 0)

    def test_missing_provider_model_and_tokens_are_omitted_never_fabricated(self):
        with self.telemetry.trace_agent_invocation(
            agent_name="document-intake-prompt-agent",
            agent_kind="prompt",
        ) as recorder:
            recorder.record_usage([
                {
                    "reported_model": None,
                    "model_status": "not_reported",
                    "input_tokens": None,
                    "output_tokens": None,
                },
                {
                    "model": "   ",
                    "input_tokens": True,
                    "output_tokens": -5,
                },
            ])

        spans = self.exporter.get_finished_spans()
        self.assertEqual(len(spans), 1)
        attrs = dict(spans[0].attributes)
        self.assertNotIn("gen_ai.response.model", attrs)
        self.assertNotIn("gen_ai.usage.input_tokens", attrs)
        self.assertNotIn("gen_ai.usage.output_tokens", attrs)
        self.assertNotIn("obs.routing.mode", attrs)

    def test_unhandled_exception_sets_safe_error_code_and_never_leaks_message(self):
        with self.assertRaises(RuntimeError):
            with self.telemetry.trace_agent_invocation(
                agent_name="finance-contract-control-agent",
                agent_kind="hosted",
            ):
                raise RuntimeError("Echoed user prompt: alice@contoso.com SECRET_PROMPT_4419")

        spans = self.exporter.get_finished_spans()
        self.assertEqual(len(spans), 1)
        span = spans[0]
        self.assertEqual(span.status.status_code, StatusCode.ERROR)
        self.assertEqual(span.status.description, "error")
        self.assertEqual(len(span.events), 0)
        blob = _span_text_blob(span)
        self.assertNotIn("alice@contoso.com", blob)
        self.assertNotIn("SECRET_PROMPT_4419", blob)

    def test_mark_error_clamps_unallowlisted_error_text(self):
        with self.telemetry.trace_agent_invocation(
            agent_name="purchasing-order-assistant-agent",
            agent_kind="hosted",
        ) as recorder:
            recorder.mark_error("raw stack trace with user SSN 123-45-6789")

        span = self.exporter.get_finished_spans()[0]
        self.assertEqual(span.status.status_code, StatusCode.ERROR)
        self.assertEqual(span.status.description, "error")
        self.assertNotIn("123-45-6789", _span_text_blob(span))

    def test_spans_follow_the_opentelemetry_genai_conventions(self):
        """What open-telemetry/semantic-conventions-genai v0.1.0 requires of these two spans, always and on failure."""
        with self.telemetry.trace_agent_invocation("support-agent", "hosted") as recorder:
            recorder.record_usage([{"reported_model": "gpt-5.4-mini", "input_tokens": 3, "output_tokens": 2}])
        with self.telemetry.trace_tool_execution("lookup_order", "support-agent"):
            pass
        with self.telemetry.trace_agent_invocation("support-agent", "hosted") as recorder:
            recorder.mark_error("timeout")
        with self.telemetry.trace_tool_execution("lookup_order", "support-agent") as recorder:
            recorder.mark_error("tool_failed")
        conventions = {
            "invoke_agent": (SpanKind.CLIENT, "gen_ai.agent.name",
                             {"gen_ai.operation.name", "gen_ai.provider.name", "gen_ai.agent.name"}),
            "execute_tool": (SpanKind.INTERNAL, "gen_ai.tool.name",
                             {"gen_ai.operation.name", "gen_ai.tool.name", "gen_ai.agent.name"}),
        }
        # Every gen_ai.* name the Lab may use; anything else is not in the conventions.
        defined = {"gen_ai.operation.name", "gen_ai.provider.name", "gen_ai.agent.name", "gen_ai.tool.name",
                   "gen_ai.request.model", "gen_ai.response.model", "gen_ai.usage.input_tokens",
                   "gen_ai.usage.output_tokens"}
        spans = self.exporter.get_finished_spans()
        self.assertEqual([span.attributes.get("error.type") for span in spans], [None, None, "timeout", "tool_failed"])
        for span in spans:
            operation = span.attributes["gen_ai.operation.name"]
            kind, subject, required = conventions[operation]
            self.assertEqual((span.kind, span.name), (kind, f"{operation} {span.attributes[subject]}"))
            self.assertLessEqual(required, set(span.attributes))
            self.assertLessEqual({name for name in span.attributes if name.startswith("gen_ai.")}, defined)
            self.assertEqual("error.type" in span.attributes, span.status.status_code == StatusCode.ERROR)

    def test_skip_hosted_agent_spans_only_skips_hosted_kind(self):
        exporter = InMemorySpanExporter()
        telemetry = LabTelemetry.from_span_processor(
            SimpleSpanProcessor(exporter),
            skip_hosted_agent_spans=True,
        )
        try:
            with telemetry.trace_agent_invocation("customer-support-escalation-agent", "hosted"):
                pass
            with telemetry.trace_agent_invocation("document-intake-prompt-agent", "prompt"):
                pass
            with telemetry.trace_agent_invocation("library-preview", "preview"):
                pass
            with telemetry.trace_agent_invocation("auto-route-triage", "triage"):
                pass
            with telemetry.trace_tool_execution("lookup_order", "purchasing-order-assistant-agent"):
                pass
        finally:
            telemetry.shutdown()

        spans = exporter.get_finished_spans()
        names = [span.name for span in spans]
        self.assertEqual(
            names,
            [
                "invoke_agent document-intake-prompt-agent",
                "invoke_agent library-preview",
                "invoke_agent auto-route-triage",
                "execute_tool lookup_order",
            ],
        )

    def test_azure_monitor_exporter_maps_client_and_internal_spans_to_app_dependencies(self):
        with self.telemetry.trace_agent_invocation(
            agent_name="customer-support-escalation-agent",
            agent_kind="hosted",
            routing_mode="direct",
        ) as recorder:
            recorder.record_usage([
                {"reported_model": "gpt-5.4-mini-2026-03-17", "input_tokens": 150, "output_tokens": 60},
            ])
        with self.telemetry.trace_tool_execution(
            tool_name="lookup_order",
            agent_name="purchasing-order-assistant-agent",
        ) as recorder:
            recorder.mark_error("tool_failed")

        spans = self.exporter.get_finished_spans()
        self.assertEqual(len(spans), 2)

        az_exporter = AzureMonitorTraceExporter(
            connection_string=VALID_TEST_CONNECTION_STRING,
            disable_offline_storage=True,
        )
        try:
            agent_envelope = az_exporter._span_to_envelope(spans[0])
            tool_envelope = az_exporter._span_to_envelope(spans[1])
        finally:
            az_exporter.shutdown()

        self.assertEqual(agent_envelope.data.base_type, "RemoteDependencyData")
        self.assertEqual(agent_envelope.tags.get("ai.cloud.role"), SERVICE_NAME)
        self.assertTrue(agent_envelope.data.base_data.success)
        agent_props = agent_envelope.data.base_data.properties
        self.assertEqual(agent_props["gen_ai.operation.name"], "invoke_agent")
        self.assertEqual(agent_props["gen_ai.agent.name"], "customer-support-escalation-agent")
        self.assertEqual(agent_props["gen_ai.response.model"], "gpt-5.4-mini-2026-03-17")
        self.assertEqual(str(agent_props["gen_ai.usage.input_tokens"]), "150")
        self.assertEqual(str(agent_props["gen_ai.usage.output_tokens"]), "60")
        self.assertEqual(agent_props["obs.agent.kind"], "hosted")
        self.assertEqual(agent_props["obs.routing.mode"], "direct")

        self.assertEqual(tool_envelope.data.base_type, "RemoteDependencyData")
        self.assertEqual(tool_envelope.tags.get("ai.cloud.role"), SERVICE_NAME)
        self.assertFalse(tool_envelope.data.base_data.success)
        tool_props = tool_envelope.data.base_data.properties
        self.assertEqual(tool_props["gen_ai.operation.name"], "execute_tool")
        self.assertEqual(tool_props["gen_ai.tool.name"], "lookup_order")
        self.assertEqual(tool_props["gen_ai.agent.name"], "purchasing-order-assistant-agent")


class MCPToolPlaneTelemetryTests(unittest.TestCase):
    def setUp(self):
        self.exporter = InMemorySpanExporter()
        self.telemetry = LabTelemetry.from_span_processor(SimpleSpanProcessor(self.exporter))
        self.plane = MCPToolPlane(telemetry=self.telemetry)

    def tearDown(self):
        self.plane.close()
        self.telemetry.shutdown()

    def test_registered_tool_success_emits_metadata_only_execute_tool_span(self):
        secret_arg = "ACCT-DEMO-4091"
        ok, receipt = self.plane.call_tool(
            "lookup_support_account",
            {"account_id": secret_arg},
            agent_name="customer-support-escalation-agent",
            template_id="customer-support-escalation",
        )
        self.assertTrue(ok)
        self.assertIn("Northwind Logistics", receipt)

        spans = self.exporter.get_finished_spans()
        self.assertEqual(len(spans), 1)
        span = spans[0]
        self.assertEqual(span.kind, SpanKind.INTERNAL)
        self.assertEqual(span.name, "execute_tool lookup_support_account")
        self.assertEqual(span.attributes["gen_ai.operation.name"], "execute_tool")
        self.assertEqual(span.attributes["gen_ai.tool.name"], "lookup_support_account")
        self.assertEqual(span.attributes["gen_ai.agent.name"], "customer-support-escalation-agent")
        self.assertNotEqual(span.status.status_code, StatusCode.ERROR)

        blob = _span_text_blob(span)
        self.assertNotIn("ACCT-DEMO-4091", blob)
        self.assertNotIn("account_id", blob)
        self.assertNotIn("Northwind Logistics", blob)
        self.assertNotIn("Dana Brooks", blob)

    def test_unregistered_tool_and_invalid_agent_are_clamped_and_marked_error(self):
        ok1, _ = self.plane.call_tool(
            "user_injected_secret_tool_name",
            {"prompt": "SECRET_ARG_111"},
            agent_name="customer-support-escalation-agent",
            template_id="customer-support-escalation",
        )
        self.assertFalse(ok1)

        ok2, _ = self.plane.call_tool(
            "lookup_support_account",
            {"account_id": "ACCT-DEMO-4091"},
            agent_name="alice.smith@contoso.com",
            template_id="customer-support-escalation",
        )
        self.assertFalse(ok2)

        spans = self.exporter.get_finished_spans()
        self.assertEqual(len(spans), 2)

        self.assertEqual(spans[0].name, "execute_tool invalid_tool")
        self.assertEqual(spans[0].attributes["gen_ai.tool.name"], "invalid_tool")
        self.assertEqual(spans[0].status.status_code, StatusCode.ERROR)
        self.assertEqual(spans[0].status.description, "tool_failed")
        self.assertNotIn("user_injected_secret_tool_name", _span_text_blob(spans[0]))
        self.assertNotIn("SECRET_ARG_111", _span_text_blob(spans[0]))

        self.assertEqual(spans[1].name, "execute_tool invalid_tool")
        self.assertEqual(spans[1].attributes["gen_ai.agent.name"], "unknown")
        self.assertEqual(spans[1].status.status_code, StatusCode.ERROR)
        self.assertNotIn("alice.smith@contoso.com", _span_text_blob(spans[1]))

    def test_tool_value_error_marks_error_without_leaking_error_text(self):
        def failing_tool(query: str) -> str:
            raise ValueError(f"Rejected sensitive query: {query}")

        ok, _ = self.plane.call_tool(
            "failing_tool",
            {"query": "SECRET_QUERY_VALUE_999"},
            agent_name="library-preview",
            template_id="customer-support-escalation",
            extra_functions={"failing_tool": failing_tool},
        )
        self.assertFalse(ok)

        spans = self.exporter.get_finished_spans()
        self.assertEqual(len(spans), 1)
        span = spans[0]
        self.assertEqual(span.attributes["gen_ai.tool.name"], "failing_tool")
        self.assertEqual(span.status.status_code, StatusCode.ERROR)
        self.assertEqual(span.status.description, "tool_failed")
        self.assertEqual(len(span.events), 0)
        self.assertNotIn("SECRET_QUERY_VALUE_999", _span_text_blob(span))


class GatewayAndAppTelemetryWiringTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.exporter = InMemorySpanExporter()
        self.telemetry = LabTelemetry.from_span_processor(SimpleSpanProcessor(self.exporter))
        self.settings = Settings(
            "private",
            "https://example.services.ai.azure.com/api/projects/test",
            ("testserver",),
            ("https://testserver",),
        )
        self.mcp_plane = MCPToolPlane(telemetry=self.telemetry)

    def tearDown(self):
        self.mcp_plane.close()
        self.telemetry.shutdown()
        super().tearDown()

    def _gateway_with_mock_responses(self, responses, *, telemetry=None):
        active_telemetry = telemetry if telemetry is not None else self.telemetry
        gateway = FoundryGateway(self.settings, mcp_plane=self.mcp_plane, telemetry=active_telemetry)
        client = MagicMock()
        client.responses.create = AsyncMock(side_effect=responses)
        project = MagicMock()
        project.get_openai_client.return_value = client
        gateway._project = project
        return gateway

    async def test_gateway_review_emits_invoke_agent_for_hosted_and_prompt_with_privacy_guardrails(self):
        hosted_agent = {"id": "support", "agent": "customer-support-escalation-agent", "agent_kind": "hosted"}
        prompt_agent = {"id": "intake", "agent": "document-intake-prompt-agent", "agent_kind": "prompt"}
        gateway = self._gateway_with_mock_responses([
            _fake_response(
                text="Reply containing SECRET_REPLY_HOSTED",
                model="gpt-5.4-mini-2026-03-17",
                input_tokens=140,
                output_tokens=55,
            ),
            _fake_response(
                text="Reply containing SECRET_REPLY_PROMPT",
                model="gpt-4.1-mini-2025-04-14",
                input_tokens=80,
                output_tokens=25,
            ),
        ])

        status1, text1, _ = await gateway.review(
            hosted_agent,
            "User prompt SECRET_PROMPT_HOSTED from bob@contoso.com",
            routing_mode="direct",
        )
        status2, text2, _ = await gateway.review(
            prompt_agent,
            "User prompt SECRET_PROMPT_PROMPT from carol@contoso.com",
            routing_mode="single",
        )
        self.assertEqual(status1, "completed")
        self.assertEqual(status2, "completed")
        self.assertIn("SECRET_REPLY_HOSTED", text1)
        self.assertIn("SECRET_REPLY_PROMPT", text2)

        spans = self.exporter.get_finished_spans()
        self.assertEqual(len(spans), 2)

        hosted_span, prompt_span = spans
        self.assertEqual(hosted_span.attributes["gen_ai.operation.name"], "invoke_agent")
        self.assertEqual(hosted_span.attributes["gen_ai.agent.name"], "customer-support-escalation-agent")
        self.assertEqual(hosted_span.attributes["obs.agent.kind"], "hosted")
        self.assertEqual(hosted_span.attributes["obs.routing.mode"], "direct")
        self.assertEqual(hosted_span.attributes["gen_ai.response.model"], "gpt-5.4-mini-2026-03-17")
        self.assertEqual(hosted_span.attributes["gen_ai.usage.input_tokens"], 140)
        self.assertEqual(hosted_span.attributes["gen_ai.usage.output_tokens"], 55)

        self.assertEqual(prompt_span.attributes["gen_ai.agent.name"], "document-intake-prompt-agent")
        self.assertEqual(prompt_span.attributes["obs.agent.kind"], "prompt")
        self.assertEqual(prompt_span.attributes["obs.routing.mode"], "single")
        self.assertEqual(prompt_span.attributes["gen_ai.response.model"], "gpt-4.1-mini-2025-04-14")
        self.assertEqual(prompt_span.attributes["gen_ai.usage.input_tokens"], 80)
        self.assertEqual(prompt_span.attributes["gen_ai.usage.output_tokens"], 25)

        for span in spans:
            blob = _span_text_blob(span)
            for forbidden in (
                "SECRET_PROMPT_HOSTED",
                "SECRET_REPLY_HOSTED",
                "SECRET_PROMPT_PROMPT",
                "SECRET_REPLY_PROMPT",
                "bob@contoso.com",
                "carol@contoso.com",
            ):
                self.assertNotIn(forbidden, blob)

    async def test_gateway_review_skip_hosted_still_emits_prompt_agent(self):
        exporter = InMemorySpanExporter()
        telemetry = LabTelemetry.from_span_processor(
            SimpleSpanProcessor(exporter),
            skip_hosted_agent_spans=True,
        )
        try:
            gateway = self._gateway_with_mock_responses(
                [_fake_response(), _fake_response()],
                telemetry=telemetry,
            )
            await gateway.review({"agent": "customer-support-escalation-agent", "agent_kind": "hosted"}, "hi")
            await gateway.review({"agent": "document-intake-prompt-agent", "agent_kind": "prompt"}, "hi")
        finally:
            telemetry.shutdown()

        spans = exporter.get_finished_spans()
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0].attributes["gen_ai.agent.name"], "document-intake-prompt-agent")
        self.assertEqual(spans[0].attributes["obs.agent.kind"], "prompt")

    async def test_gateway_review_error_outcomes_mark_safe_error_codes(self):
        agent = {"agent": "customer-support-escalation-agent", "agent_kind": "hosted"}
        incomplete_resp = _fake_response(status="incomplete", text="", model=None, input_tokens=None, output_tokens=None)
        filtered_resp = _fake_response(
            status="incomplete",
            text="",
            incomplete_details={"reason": "content_filter"},
        )
        gateway = self._gateway_with_mock_responses([
            incomplete_resp,
            filtered_resp,
            TimeoutError("Request timed out with SECRET_TIMEOUT_INPUT"),
        ])

        status, _, _ = await gateway.review(agent, "prompt 1")
        self.assertEqual(status, "incomplete")

        with self.assertRaises(ContentFilterBlocked):
            await gateway.review(agent, "prompt 2")

        with self.assertRaises(TimeoutError):
            await gateway.review(agent, "prompt 3")

        spans = self.exporter.get_finished_spans()
        self.assertEqual(len(spans), 3)
        self.assertEqual(spans[0].status.status_code, StatusCode.ERROR)
        self.assertEqual(spans[0].status.description, "incomplete_response")
        self.assertEqual(spans[1].status.status_code, StatusCode.ERROR)
        self.assertEqual(spans[1].status.description, "content_filtered")
        self.assertEqual(spans[2].status.status_code, StatusCode.ERROR)
        self.assertEqual(spans[2].status.description, "timeout")
        self.assertNotIn("SECRET_TIMEOUT_INPUT", _span_text_blob(spans[2]))

    async def test_gateway_classify_intent_emits_invoke_agent_triage_not_chat(self):
        gateway = self._gateway_with_mock_responses([
            _fake_response(
                text='{"action":"direct","agent_id":"customer-support-escalation","confidence":"high","reason_code":"support"}',
                model="gpt-5.4-mini-2026-03-17",
                input_tokens=65,
                output_tokens=22,
            )
        ])

        result = await gateway.classify_intent(
            "gpt-5.4-mini",
            "Route this ticket",
            "SECRET_TRIAGE_EXCERPT_551",
        )
        self.assertIn("direct", result)

        spans = self.exporter.get_finished_spans()
        self.assertEqual(len(spans), 1)
        span = spans[0]
        self.assertEqual(span.name, "invoke_agent auto-route-triage")
        self.assertEqual(span.kind, SpanKind.CLIENT)
        self.assertEqual(span.attributes["gen_ai.operation.name"], "invoke_agent")
        self.assertEqual(span.attributes["gen_ai.agent.name"], "auto-route-triage")
        self.assertEqual(span.attributes["obs.agent.kind"], "triage")
        self.assertEqual(span.attributes["gen_ai.response.model"], "gpt-5.4-mini-2026-03-17")
        self.assertEqual(span.attributes["gen_ai.usage.input_tokens"], 65)
        self.assertEqual(span.attributes["gen_ai.usage.output_tokens"], 22)
        self.assertNotIn("SECRET_TRIAGE_EXCERPT_551", _span_text_blob(span))

    async def test_gateway_preview_emits_preview_span_and_correlated_execute_tool_child(self):
        first_turn = _fake_response(
            text="",
            model="gpt-5.4-mini-2026-03-17",
            input_tokens=100,
            output_tokens=20,
            output=[
                {
                    "type": "function_call",
                    "call_id": "call_1",
                    "name": "lookup_support_account",
                    "arguments": json.dumps({"account_id": "ACCT-DEMO-4091"}),
                }
            ],
        )
        second_turn = _fake_response(
            text="Preview answer SECRET_PREVIEW_REPLY",
            model="gpt-5.4-mini-2026-03-17",
            input_tokens=150,
            output_tokens=40,
        )
        gateway = self._gateway_with_mock_responses([first_turn, second_turn])
        preview_agent = {
            "id": "library-preview:customer-support-escalation",
            "agent": PREVIEW_AGENT,
            "template_id": "customer-support-escalation",
            "model_profile": "grounded",
            "preview": True,
        }

        status, text, _ = await gateway.preview(
            preview_agent,
            "Preview prompt SECRET_PREVIEW_PROMPT",
            routing_mode="single",
        )
        self.assertEqual(status, "completed")
        self.assertIn("SECRET_PREVIEW_REPLY", text)

        spans = self.exporter.get_finished_spans()
        self.assertEqual(len(spans), 2)
        tool_span, preview_span = spans[0], spans[1]

        self.assertEqual(tool_span.attributes["gen_ai.operation.name"], "execute_tool")
        self.assertEqual(tool_span.attributes["gen_ai.tool.name"], "lookup_support_account")
        self.assertEqual(tool_span.attributes["gen_ai.agent.name"], PREVIEW_AGENT)

        self.assertEqual(preview_span.attributes["gen_ai.operation.name"], "invoke_agent")
        self.assertEqual(preview_span.attributes["gen_ai.agent.name"], PREVIEW_AGENT)
        self.assertEqual(preview_span.attributes["obs.agent.kind"], "preview")
        self.assertEqual(preview_span.attributes["obs.routing.mode"], "single")
        self.assertEqual(preview_span.attributes["gen_ai.usage.input_tokens"], 250)
        self.assertEqual(preview_span.attributes["gen_ai.usage.output_tokens"], 60)

        # Child execute_tool shares the same trace_id as the parent invoke_agent span.
        self.assertEqual(tool_span.context.trace_id, preview_span.context.trace_id)
        self.assertEqual(tool_span.parent.span_id, preview_span.context.span_id)

        for span in spans:
            blob = _span_text_blob(span)
            self.assertNotIn("SECRET_PREVIEW_PROMPT", blob)
            self.assertNotIn("SECRET_PREVIEW_REPLY", blob)
            self.assertNotIn("ACCT-DEMO-4091", blob)
            self.assertNotIn("Northwind Logistics", blob)

    def test_create_app_shuts_down_telemetry_on_lifespan_exit(self):
        fake_telemetry = MagicMock(spec=LabTelemetry)
        settings = Settings(
            "preview",
            "https://example.services.ai.azure.com/api/projects/test",
            ("localhost",),
            ("http://localhost",),
        )
        with TestClient(create_app(settings, telemetry=fake_telemetry), base_url="http://localhost") as client:
            response = client.get("/healthz")
            self.assertEqual(response.status_code, 200)
            fake_telemetry.shutdown.assert_not_called()
        fake_telemetry.shutdown.assert_called_once()


ALLOWED_CHAT_METRIC_ATTRIBUTES = {
    "gen_ai.agent.name", "obs.agent.kind", "obs.routing.mode", "gen_ai.response.model", "obs.outcome", "obs.error.code",
}
ALLOWED_EVALUATE_METRIC_ATTRIBUTES = {
    "gen_ai.agent.name", "evaluate.test_set.id", "evaluate.run.outcome", "evaluate.reply.kind", "gen_ai.request.model",
}
FREE_TEXT = "Jane Doe jane@example.com asked why the sky is blue"


def _metric_points(reader):
    data = reader.get_metrics_data()
    points = {}
    for resource_metrics in (data.resource_metrics if data else ()):
        for scope in resource_metrics.scope_metrics:
            for metric in scope.metrics:
                points[metric.name] = list(metric.data.data_points)
    return points


class ChatMetricTests(unittest.TestCase):
    def setUp(self):
        self.reader = InMemoryMetricReader()
        self.telemetry = LabTelemetry.from_span_processor(
            SimpleSpanProcessor(InMemorySpanExporter()), metric_reader=self.reader)
        self.addCleanup(self.telemetry.shutdown)

    def test_a_chat_reply_records_counts_tokens_time_and_list_price_cost(self):
        with self.telemetry.trace_agent_invocation("support-agent", "hosted", "direct") as recorder:
            recorder.record_usage([{"reported_model": "gpt-5.4-mini-2026-03-17", "input_tokens": 1000,
                                    "output_tokens": 500, "cached_tokens": 0}])
        points = _metric_points(self.reader)
        self.assertEqual(set(points), {
            "lab.chat.turns", "lab.chat.reply.duration", "lab.chat.tokens.input", "lab.chat.tokens.output",
            "lab.chat.cost"})
        self.assertEqual(points["lab.chat.turns"][0].value, 1)
        self.assertEqual(points["lab.chat.tokens.input"][0].value, 1000)
        self.assertEqual(points["lab.chat.tokens.output"][0].value, 500)
        self.assertGreater(points["lab.chat.cost"][0].value, 0)
        self.assertGreaterEqual(points["lab.chat.reply.duration"][0].sum, 0)
        self.assertEqual(dict(points["lab.chat.turns"][0].attributes), {
            "gen_ai.agent.name": "support-agent", "obs.agent.kind": "hosted", "obs.routing.mode": "direct",
            "gen_ai.response.model": "gpt-5.4-mini-2026-03-17", "obs.outcome": "ok"})

    def test_an_error_counts_once_with_a_fixed_code_and_never_the_message(self):
        with self.assertRaises(RuntimeError):
            with self.telemetry.trace_agent_invocation("support-agent", "prompt"):
                raise RuntimeError(FREE_TEXT)
        with self.telemetry.trace_agent_invocation("support-agent", "prompt") as recorder:
            recorder.mark_error(FREE_TEXT)
        points = _metric_points(self.reader)
        self.assertEqual(sum(point.value for point in points["lab.chat.errors"]), 2)
        self.assertEqual({point.attributes["obs.error.code"] for point in points["lab.chat.errors"]}, {"error"})
        self.assertNotIn(FREE_TEXT, self.reader.get_metrics_data().to_json())

    def test_cost_is_left_out_when_the_model_has_no_list_price(self):
        with self.telemetry.trace_agent_invocation("support-agent", "prompt") as recorder:
            recorder.record_usage([{"reported_model": "unpriced-model", "input_tokens": 10, "output_tokens": 5}])
        points = _metric_points(self.reader)
        self.assertNotIn("lab.chat.cost", points)
        self.assertEqual(points["lab.chat.tokens.input"][0].value, 10)

    def test_a_skipped_hosted_span_still_counts_in_metrics(self):
        exporter = InMemorySpanExporter()
        reader = InMemoryMetricReader()
        telemetry = LabTelemetry.from_span_processor(
            SimpleSpanProcessor(exporter), skip_hosted_agent_spans=True, metric_reader=reader)
        self.addCleanup(telemetry.shutdown)
        with telemetry.trace_agent_invocation("support-agent", "hosted") as recorder:
            recorder.record_usage([{"input_tokens": 7, "output_tokens": 3}])
        self.assertEqual(exporter.get_finished_spans(), ())
        self.assertEqual(_metric_points(reader)["lab.chat.turns"][0].value, 1)

    def test_free_text_and_high_cardinality_values_never_become_metric_attributes(self):
        usage = [{"reported_model": FREE_TEXT, "model": FREE_TEXT, "input_tokens": 1, "output_tokens": 1}]
        with self.telemetry.trace_agent_invocation(FREE_TEXT, "hosted", FREE_TEXT) as recorder:
            recorder.record_usage(usage)
        with self.telemetry.trace_agent_invocation("support-agent", FREE_TEXT) as recorder:
            recorder.record_usage(usage)
        points = _metric_points(self.reader)
        self.assertTrue(points)
        for metric_points in points.values():
            for point in metric_points:
                self.assertLessEqual(set(point.attributes), ALLOWED_CHAT_METRIC_ATTRIBUTES)
                self.assertNotIn("jane@example.com", json.dumps(dict(point.attributes)))
        for word in ("Jane", "example.com", "sky"):
            self.assertNotIn(word, self.reader.get_metrics_data().to_json())

    def test_an_evaluation_run_records_pass_rate_cases_and_blocked_with_fixed_labels_only(self):
        self.telemetry.record_evaluation_run(
            run_id="lab-run-20260101000000-abcdef", agent="support-agent", test_set="samples", cases=5, pass_rate=0.8,
            typical_reply_ms=900.0, slow_reply_ms=2000.0, cost_per_100=1.5, blocked=1,
            finished_at="2026-01-01T00:00:00+00:00", outcome="done", model="gpt-4.1-mini")
        self.telemetry.record_evaluation_run(
            run_id="lab-run-20260101000001-abcdef", agent=FREE_TEXT, test_set=FREE_TEXT, cases=2, pass_rate=1.0,
            typical_reply_ms=None, slow_reply_ms=None, cost_per_100=None, blocked=0,
            finished_at=None, outcome=FREE_TEXT, model=FREE_TEXT)
        points = _metric_points(self.reader)
        self.assertEqual(sum(point.value for point in points["evaluate.cases"]), 7)
        self.assertEqual(sum(point.value for point in points["evaluate.blocked"]), 1)
        self.assertEqual(sum(point.count for point in points["evaluate.pass_rate"]), 2)
        for metric_points in points.values():
            for point in metric_points:
                self.assertLessEqual(set(point.attributes), ALLOWED_EVALUATE_METRIC_ATTRIBUTES)
        self.assertNotIn("Jane", self.reader.get_metrics_data().to_json())

    def test_a_suite_version_names_the_span_but_metrics_use_one_fixed_suite_label(self):
        exporter, reader = InMemorySpanExporter(), InMemoryMetricReader()
        telemetry = LabTelemetry.from_span_processor(SimpleSpanProcessor(exporter), metric_reader=reader)
        self.addCleanup(telemetry.shutdown)
        suites = [f"suite-{'ab' * 16}-v3", f"suite-{'cd' * 16}-v123456"]
        for index, test_set in enumerate([*suites, "standard", "custom-20260101000000-abcdef", "suite-short-v1",
                                          f"suite-{'ab' * 16}-v1234567"]):
            telemetry.record_evaluation_run(
                run_id=f"lab-run-2026010100000{index}-abcdef", agent="support-agent", test_set=test_set, cases=1,
                pass_rate=1.0, typical_reply_ms=1.0, slow_reply_ms=1.0, cost_per_100=1.0, blocked=0,
                finished_at=None, outcome="done")
        spans = [span.attributes["evaluate.test_set.id"] for span in exporter.get_finished_spans()]
        self.assertEqual(spans, [*suites, "standard", "unknown", "unknown", "unknown"])
        labels = {point.attributes["evaluate.test_set.id"] for point in _metric_points(reader)["evaluate.cases"]}
        self.assertEqual(labels, {"suite", "standard", "unknown"})
        self.assertNotIn("abab", reader.get_metrics_data().to_json())


class DisabledTelemetryTests(unittest.TestCase):
    def test_nothing_is_built_or_emitted_when_no_destination_is_configured(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("opentelemetry.sdk.metrics.MeterProvider") as meter_provider,
            patch("opentelemetry.sdk.trace.TracerProvider") as tracer_provider,
        ):
            telemetry = LabTelemetry.from_env()
        meter_provider.assert_not_called()
        tracer_provider.assert_not_called()
        self.assertFalse(telemetry.enabled)
        self.assertEqual(telemetry._metrics, {})
        with telemetry.trace_agent_invocation("support-agent", "hosted") as recorder:
            recorder.record_usage([{"input_tokens": 1, "output_tokens": 1}])
            recorder.mark_error("timeout")
        telemetry.record_evaluation_run(
            run_id="lab-run-20260101000000-abcdef", agent="support-agent", test_set="samples", cases=1, pass_rate=1.0,
            typical_reply_ms=1.0, slow_reply_ms=1.0, cost_per_100=1.0, blocked=0, finished_at=None, outcome="done")
        self.assertIsNone(telemetry._tracer)

    def test_the_standard_switches_keep_it_off_even_with_an_endpoint(self):
        endpoint = {"OTEL_EXPORTER_OTLP_ENDPOINT": "https://otel-collector.example:4318"}
        for extra in ({"OTEL_SDK_DISABLED": "true"},):
            with patch.dict(os.environ, {**endpoint, **extra}, clear=True):
                self.assertFalse(LabTelemetry.from_env().enabled)
        with patch.dict(os.environ, {**endpoint, "OTEL_METRICS_EXPORTER": "none", "OTEL_TRACES_EXPORTER": "none"}, clear=True):
            self.assertFalse(LabTelemetry.from_env().enabled)


class OtlpTelemetryTests(CapturedLabLogs, unittest.TestCase):
    ENDPOINT = {"OTEL_EXPORTER_OTLP_ENDPOINT": "https://otel-collector.example:4318"}

    @staticmethod
    def _fake_exporter_modules(span_exporter, metric_exporter):
        trace_module = types.ModuleType("opentelemetry.exporter.otlp.proto.http.trace_exporter")
        trace_module.OTLPSpanExporter = span_exporter
        metric_module = types.ModuleType("opentelemetry.exporter.otlp.proto.http.metric_exporter")
        metric_module.OTLPMetricExporter = metric_exporter
        return {
            "opentelemetry.exporter.otlp.proto.http.trace_exporter": trace_module,
            "opentelemetry.exporter.otlp.proto.http.metric_exporter": metric_module,
        }

    def test_an_otlp_endpoint_turns_on_traces_and_metrics_through_the_standard_exporters(self):
        span_exporter = InMemorySpanExporter()
        reader = InMemoryMetricReader()
        modules = self._fake_exporter_modules(lambda: span_exporter, MagicMock())
        with (
            patch.dict(os.environ, self.ENDPOINT, clear=True),
            patch.dict(sys.modules, modules),
            patch("opentelemetry.sdk.trace.export.BatchSpanProcessor", SimpleSpanProcessor),
            patch("opentelemetry.sdk.metrics.export.PeriodicExportingMetricReader", lambda exporter: reader),
        ):
            telemetry = LabTelemetry.from_env()
        self.addCleanup(telemetry.shutdown)
        self.assertTrue(telemetry.enabled)
        self.assertIsNone(telemetry._credential)
        with telemetry.trace_agent_invocation("support-agent", "prompt"):
            pass
        self.assertEqual([span.name for span in span_exporter.get_finished_spans()], ["invoke_agent support-agent"])
        self.assertEqual(_metric_points(reader)["lab.chat.turns"][0].value, 1)

    def test_a_missing_otlp_package_leaves_telemetry_off_and_logs_no_endpoint(self):
        modules = {
            "opentelemetry.exporter.otlp.proto.http.trace_exporter": None,
            "opentelemetry.exporter.otlp.proto.http.metric_exporter": None,
        }
        env = {**self.ENDPOINT, "OTEL_EXPORTER_OTLP_HEADERS": "authorization=SECRET_HEADER_5521"}
        with (
            patch.dict(os.environ, env, clear=True),
            patch.dict(sys.modules, modules),
            self.assertLogs("uvicorn.error", level="WARNING") as captured,
        ):
            telemetry = LabTelemetry.from_env()
        self.assertFalse(telemetry.enabled)
        self.assertTrue(any("workbench_telemetry_otlp_unavailable" in line for line in captured.output))
        for line in captured.output:
            self.assertNotIn("otel-collector.example", line)
            self.assertNotIn("SECRET_HEADER_5521", line)

    def test_a_metrics_only_endpoint_does_not_build_a_trace_exporter(self):
        modules = self._fake_exporter_modules(MagicMock(side_effect=AssertionError("traces must stay off")), MagicMock())
        env = {"OTEL_EXPORTER_OTLP_METRICS_ENDPOINT": "https://otel-collector.example:4318/v1/metrics"}
        reader = InMemoryMetricReader()
        with (
            patch.dict(os.environ, env, clear=True),
            patch.dict(sys.modules, modules),
            patch("opentelemetry.sdk.metrics.export.PeriodicExportingMetricReader", lambda exporter: reader),
        ):
            telemetry = LabTelemetry.from_env()
        self.addCleanup(telemetry.shutdown)
        self.assertTrue(telemetry.enabled)


if __name__ == "__main__":
    unittest.main()
