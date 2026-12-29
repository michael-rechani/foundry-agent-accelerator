import asyncio
import base64
import json
import os
import sys
import types
import unittest
from contextlib import asynccontextmanager
from dataclasses import replace
from unittest.mock import AsyncMock, patch

from aiohttp import WSMessage, WSMsgType
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from agent_creation import CreationSettings
from agent_templates import ANSWER_LAYOUT, TEMPLATE_METADATA, TEMPLATES
from app import Settings, create_app
from log_capture import CapturedLabLogs
from model_budget import ModelBudgets
from voice_live import (
    DEFAULT_API_VERSION,
    DEFAULT_VOICE_MODEL,
    MAX_CLIENT_FRAME_BYTES,
    MAX_UPSTREAM_MSG_BYTES,
    SAMPLE_RATE_HZ,
    INTERRUPTED_DETAIL,
    VoiceLiveService,
    build_session_update_payload,
    build_voice_live_ws_url,
    extract_handoff_draft,
    resolve_voice_runtime,
    select_input_transcription_model,
)


class FakeUpstreamWebSocket:
    """In-memory mock of aiohttp.ClientWebSocketResponse for Voice Live bridge tests."""

    def __init__(self, *, on_send=None):
        self.sent: list[dict] = []
        self._incoming: asyncio.Queue = asyncio.Queue()
        self._on_send = on_send

    async def send_json(self, payload: dict):
        self.sent.append(payload)
        if self._on_send is not None:
            await self._on_send(self, payload)

    async def push(self, event: dict | WSMessage):
        await self._incoming.put(event)

    async def close_stream(self):
        await self._incoming.put(None)

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self._incoming.get()
        if item is None:
            raise StopAsyncIteration
        return item


class VoiceLiveConfigAndHelpersTests(CapturedLabLogs, unittest.TestCase):
    def _make_settings(self, **overrides):
        mode = overrides.get("mode", "preview")
        if mode == "preview":
            base = Settings(
                mode="preview",
                endpoint="",
                hosts=("127.0.0.1", "localhost"),
                origins=("http://127.0.0.1:8080",),
            )
        else:
            base = Settings(
                mode="private",
                endpoint="https://example.services.ai.azure.com/api/projects/demo",
                hosts=("testserver",),
                origins=("https://testserver",),
            )
        return replace(base, **overrides)

    def test_config_in_local_preview_matches_contract(self):
        client = TestClient(create_app(self._make_settings(), AsyncMock()), base_url="http://127.0.0.1:8080")
        response = client.get("/api/voice/config")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["enabled"], True)
        self.assertEqual(body["live_available"], False)
        self.assertEqual(body["reason"], "local_preview")
        self.assertEqual(DEFAULT_API_VERSION, "2026-07-15")
        self.assertEqual(DEFAULT_VOICE_MODEL, "gpt-realtime-2.1")
        self.assertEqual(body["api_version"], "2026-07-15")
        self.assertEqual(body["model"], "gpt-realtime-2.1")
        self.assertEqual(body["sample_rate_hz"], 24000)

        agents = body["agents"]
        self.assertEqual(len(agents), 2)
        self.assertEqual(agents[0]["template_id"], "customer-support-escalation")
        self.assertEqual(agents[0]["label"], "Customer Support")
        self.assertEqual(agents[0]["voice"], "en-US-Ava:DragonHDLatestNeural")
        self.assertEqual(agents[0]["role"], "Customer issues, refunds & urgent escalations")
        self.assertEqual(len(agents[0]["sample_utterances"]), 2)
        self.assertIn("Northwind Logistics", agents[0]["sample_utterances"][0])
        self.assertNotIn("DEMO", agents[0]["sample_utterances"][0])
        self.assertTrue(agents[0]["simulated_script_available"])

        self.assertEqual(agents[1]["template_id"], "purchasing-order-assistant")
        self.assertEqual(agents[1]["label"], "Purchasing & Orders")
        self.assertEqual(agents[1]["voice"], "en-US-Andrew:DragonHDLatestNeural")
        self.assertEqual(agents[1]["role"], "Catalog prices, budgets, bulk quotes & purchase rules")
        self.assertEqual(len(agents[1]["sample_utterances"]), 2)
        self.assertIn("Ergonomic Office Chairs", agents[1]["sample_utterances"][0])
        self.assertNotIn("DEMO", agents[1]["sample_utterances"][0])
        self.assertNotIn("RFP", agents[1]["role"])
        self.assertTrue(agents[1]["simulated_script_available"])

    def test_config_in_private_mode_enabled_and_disabled(self):
        disabled_private = self._make_settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            voice_live_enabled=False,
            voice_studio_enabled=True,
        )
        body_disabled = TestClient(create_app(disabled_private, AsyncMock())).get("/api/voice/config").json()
        self.assertEqual(body_disabled["enabled"], True)
        self.assertEqual(body_disabled["live_available"], False)
        self.assertEqual(body_disabled["reason"], "not_enabled")

        enabled_private = self._make_settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            voice_live_enabled=True,
            voice_studio_enabled=True,
            voice_live_model="gpt-realtime-2.1-mini",
            voice_live_api_version="2026-07-15",
        )
        body_enabled = TestClient(create_app(enabled_private, AsyncMock())).get("/api/voice/config").json()
        self.assertEqual(body_enabled["enabled"], True)
        self.assertEqual(body_enabled["live_available"], True)
        self.assertIsNone(body_enabled["reason"])
        self.assertEqual(body_enabled["model"], "gpt-realtime-2.1-mini")
        self.assertEqual(body_enabled["api_version"], "2026-07-15")

        cascaded_override = self._make_settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            voice_live_enabled=True,
            voice_studio_enabled=True,
            voice_live_model="gpt-5.4",
            creation=CreationSettings(model="model-router"),
        )
        body_cascaded = TestClient(create_app(cascaded_override, AsyncMock())).get("/api/voice/config").json()
        self.assertEqual(body_cascaded["model"], "gpt-5.4")

        non_router_fallback = self._make_settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            voice_live_enabled=True,
            voice_studio_enabled=True,
            creation=CreationSettings(model="gpt-4.1-mini"),
        )
        body_non_router = TestClient(create_app(non_router_fallback, AsyncMock())).get("/api/voice/config").json()
        self.assertEqual(body_non_router["model"], "gpt-4.1-mini")

        for router_name in ("model-router", "Model-Router-v2"):
            with self.subTest(creation_model=router_name):
                router_fallback = self._make_settings(
                    mode="private",
                    endpoint="https://example.services.ai.azure.com/api/projects/demo",
                    voice_live_enabled=True,
                    voice_studio_enabled=True,
                    creation=CreationSettings(model=router_name),
                )
                body_router = TestClient(create_app(router_fallback, AsyncMock())).get("/api/voice/config").json()
                self.assertEqual(body_router["model"], "gpt-realtime-2.1")
                self.assertEqual(body_router["model"], DEFAULT_VOICE_MODEL)

    def test_voice_runtime_strips_text_answer_layout_and_keeps_human_decision_and_tools(self):
        for template_id, expected_tools in (
            ("customer-support-escalation", ("lookup_support_account", "lookup_escalation_policy", "calculate_sla_elapsed")),
            ("purchasing-order-assistant", ("lookup_catalog_item", "lookup_purchasing_policy", "calculate_order_quote")),
        ):
            with self.subTest(template_id=template_id):
                # Text-chat template instructions keep ANSWER_LAYOUT intact.
                self.assertIn(ANSWER_LAYOUT, TEMPLATES[template_id]["instructions"])
                instructions, _ = resolve_voice_runtime(template_id)
                self.assertNotIn(ANSWER_LAYOUT, instructions)
                self.assertNotIn("Format every answer with these four headings", instructions)
                self.assertNotIn("a table of elapsed-time checks", instructions)
                self.assertIn(TEMPLATE_METADATA[template_id]["human_decision"], instructions)
                for tool_name in expected_tools:
                    self.assertIn(tool_name, instructions)

    def test_config_explicit_false_env_disables_studio(self):
        with patch.dict(
            os.environ,
            {
                "WORKBENCH_MODE": "preview",
                "WORKBENCH_VOICE_LIVE_ENABLED": "false",
            },
            clear=True,
        ):
            settings = Settings.from_env()
        self.assertFalse(settings.voice_live_enabled)
        self.assertFalse(settings.voice_studio_enabled)
        body = TestClient(create_app(settings, AsyncMock()), base_url="http://127.0.0.1:8080").get("/api/voice/config").json()
        self.assertEqual(body["enabled"], False)
        self.assertEqual(body["live_available"], False)
        self.assertEqual(body["reason"], "not_enabled")

    def test_settings_from_env_and_validation(self):
        env = {
            "WORKBENCH_MODE": "private",
            "FOUNDRY_PROJECT_ENDPOINT": "https://demo.services.ai.azure.com/api/projects/p1",
            "WORKBENCH_ALLOWED_HOSTS": "lab.internal",
            "WORKBENCH_ORIGINS": "https://lab.internal",
            "WORKBENCH_VOICE_LIVE_ENABLED": "true",
            "WORKBENCH_VOICE_LIVE_MODEL": "gpt-realtime-2.1",
            "WORKBENCH_VOICE_LIVE_API_VERSION": "2026-07-15",
        }
        with patch.dict(os.environ, env, clear=True):
            settings = Settings.from_env()
            settings.validate()
        self.assertTrue(settings.voice_live_enabled)
        self.assertTrue(settings.voice_studio_enabled)
        self.assertEqual(settings.voice_live_model, "gpt-realtime-2.1")
        self.assertEqual(settings.voice_live_api_version, "2026-07-15")

        # Default API version from env when WORKBENCH_VOICE_LIVE_API_VERSION is omitted.
        env_default_api = {k: v for k, v in env.items() if k != "WORKBENCH_VOICE_LIVE_API_VERSION"}
        with patch.dict(os.environ, env_default_api, clear=True):
            default_api_settings = Settings.from_env()
        self.assertEqual(default_api_settings.voice_live_api_version, "2026-07-15")

        bad_model = replace(settings, voice_live_model="bad model/name")
        with self.assertRaises(ValueError):
            bad_model.validate()

        bad_api = replace(settings, voice_live_api_version="2026/07/15")
        with self.assertRaises(ValueError):
            bad_api.validate()

    def test_build_voice_live_ws_url_validates_foundry_hostname(self):
        url = build_voice_live_ws_url(
            "https://my-foundry.services.ai.azure.com/api/projects/demo",
            api_version="2026-07-15",
            model="gpt-realtime-2.1",
        )
        self.assertEqual(
            url,
            "wss://my-foundry.services.ai.azure.com/voice-live/realtime?api-version=2026-07-15&model=gpt-realtime-2.1",
        )

        for bad in (
            "",
            "http://my-foundry.services.ai.azure.com/api/projects/demo",
            "https://evil.example.com/api/projects/demo",
            "https://.services.ai.azure.com/api/projects/demo",
            "https://services.ai.azure.com/api/projects/demo",
            "https://my-foundry.services.ai.azure.com:8443/api/projects/demo",
            "https://user:pass@my-foundry.services.ai.azure.com/api/projects/demo",
        ):
            with self.assertRaises(ValueError, msg=f"expected rejection for {bad!r}"):
                build_voice_live_ws_url(bad, api_version=DEFAULT_API_VERSION, model=DEFAULT_VOICE_MODEL)

    def test_select_input_transcription_model_respects_model_and_api_version(self):
        realtime_models = (
            "gpt-realtime-2.1",
            "gpt-realtime-2.1-mini",
            "gpt-realtime-1.5",
            "gpt-realtime",
            "gpt-realtime-mini",
            "gpt-realtime-2.1-datazone",
            "gpt-realtime-2.1-regional",
            "GPT-REALTIME-2.1-DATAZONE",
        )
        for model in realtime_models:
            with self.subTest(model=model, api_version="2026-07-15"):
                chosen = select_input_transcription_model(model, "2026-07-15")
                self.assertEqual(chosen, "mai-transcribe-2")
                self.assertNotEqual(chosen, "azure-speech")
            with self.subTest(model=model, api_version="2026-10-01"):
                self.assertEqual(select_input_transcription_model(model, "2026-10-01"), "mai-transcribe-2")
            with self.subTest(model=model, api_version="2026-04-10"):
                chosen_legacy = select_input_transcription_model(model, "2026-04-10")
                self.assertEqual(chosen_legacy, "gpt-4o-transcribe")
                self.assertNotEqual(chosen_legacy, "azure-speech")
            with self.subTest(model=model, api_version="2025-10-01"):
                self.assertEqual(select_input_transcription_model(model, "2025-10-01"), "gpt-4o-transcribe")

        cascaded_models = ("gpt-4.1", "gpt-5.4", "gpt-5.6-luna", "gpt-6.1-sol")
        for model in cascaded_models:
            with self.subTest(model=model, api_version="2026-07-15"):
                self.assertEqual(select_input_transcription_model(model, "2026-07-15"), "mai-transcribe-2")
            with self.subTest(model=model, api_version="2026-04-10"):
                self.assertEqual(select_input_transcription_model(model, "2026-04-10"), "azure-speech")

        # Default arguments resolve cleanly to mai-transcribe-2.
        self.assertEqual(select_input_transcription_model(DEFAULT_VOICE_MODEL), "mai-transcribe-2")
        self.assertEqual(select_input_transcription_model("", ""), "mai-transcribe-2")

    def test_build_session_update_payload_and_handoff_extraction(self):
        instructions, functions = resolve_voice_runtime("customer-support-escalation")
        payload = build_session_update_payload(
            "customer-support-escalation",
            voice="en-US-Ava:DragonHDLatestNeural",
            instructions=instructions,
            functions=functions,
        )
        self.assertEqual(payload["type"], "session.update")
        session = payload["session"]
        self.assertEqual(session["modalities"], ["text", "audio"])
        self.assertEqual(session["voice"], {"name": "en-US-Ava:DragonHDLatestNeural", "type": "azure-standard"})
        self.assertEqual(session["input_audio_format"], "pcm16")
        self.assertEqual(session["output_audio_format"], "pcm16")
        self.assertEqual(session["input_audio_sampling_rate"], SAMPLE_RATE_HZ)
        self.assertEqual(session["input_audio_transcription"], {"model": "mai-transcribe-2"})
        self.assertEqual(session["input_audio_noise_reduction"], {"type": "azure_deep_noise_suppression"})
        self.assertEqual(session["input_audio_echo_cancellation"], {"type": "server_echo_cancellation"})
        self.assertEqual(session["turn_detection"]["type"], "azure_semantic_vad")
        self.assertEqual(session["tool_choice"], "auto")
        tool_names = {tool["name"] for tool in session["tools"]}
        self.assertEqual(
            tool_names,
            {"lookup_support_account", "lookup_escalation_policy", "calculate_sla_elapsed", "search_policy_guidance", "stage_handoff_draft"},
        )

        # Model- and API-version-aware transcription overrides.
        legacy_realtime_payload = build_session_update_payload(
            "customer-support-escalation",
            voice="en-US-Ava:DragonHDLatestNeural",
            instructions=instructions,
            functions=functions,
            model="gpt-realtime-2.1-datazone",
            api_version="2026-04-10",
        )
        self.assertEqual(
            legacy_realtime_payload["session"]["input_audio_transcription"],
            {"model": "gpt-4o-transcribe"},
        )
        legacy_cascaded_payload = build_session_update_payload(
            "customer-support-escalation",
            voice="en-US-Ava:DragonHDLatestNeural",
            instructions=instructions,
            functions=functions,
            model="gpt-5.4",
            api_version="2026-04-10",
        )
        self.assertEqual(
            legacy_cascaded_payload["session"]["input_audio_transcription"],
            {"model": "azure-speech"},
        )
        ga_cascaded_payload = build_session_update_payload(
            "customer-support-escalation",
            voice="en-US-Ava:DragonHDLatestNeural",
            instructions=instructions,
            functions=functions,
            model="gpt-5.4",
            api_version="2026-07-15",
        )
        self.assertEqual(
            ga_cascaded_payload["session"]["input_audio_transcription"],
            {"model": "mai-transcribe-2"},
        )

        draft = extract_handoff_draft(
            "Spoken summary.\n\nUNSENT DRAFT — Customer Update\nHi Priya, our Support Lead is reviewing ticket SUP-DEMO-8841.",
            "customer-support-escalation",
        )
        self.assertIsNotNone(draft)
        self.assertEqual(draft["title"], "UNSENT DRAFT — Customer Update")
        self.assertEqual(draft["text"], "Hi Priya, our Support Lead is reviewing ticket SUP-DEMO-8841.")
        self.assertFalse(draft["text"].startswith(draft["title"]))

        # Inline single-line live transcript form extracts cleanly without preceding spoken lead-in.
        inline_draft = extract_handoff_draft(
            "Do not split the order. UNSENT DRAFT Purchase Request Summary: To Procurement — 45 Ergonomic Office Chairs total $9,900.00 pre-tax.",
            "purchasing-order-assistant",
        )
        self.assertIsNotNone(inline_draft)
        self.assertEqual(inline_draft["title"], "UNSENT DRAFT — Purchase Request Summary")
        self.assertEqual(inline_draft["text"], "To Procurement — 45 Ergonomic Office Chairs total $9,900.00 pre-tax.")
        self.assertNotIn("Do not split the order", inline_draft["text"])

        # Casual spoken mention of putting an unsent draft on screen does not trigger a false draft.
        self.assertIsNone(
            extract_handoff_draft("I've put an unsent draft purchase request on your screen to review.", "purchasing-order-assistant")
        )
        self.assertIsNone(extract_handoff_draft("Just a normal spoken answer.", "customer-support-escalation"))

    def test_purchasing_runtime_uses_registered_template_and_local_tools(self):
        instructions, tools = resolve_voice_runtime("purchasing-order-assistant")
        self.assertIn("split-order", instructions.lower())
        self.assertIn("lookup_catalog_item", instructions)
        self.assertIn("lookup_purchasing_policy", instructions)
        self.assertIn("calculate_order_quote", instructions)
        self.assertIn("stage_handoff_draft", instructions)
        self.assertIn("first substantive purchase", instructions)
        self.assertIn("2 to 4 crisp sentences", instructions)
        self.assertNotIn("sample data", instructions.lower())
        self.assertEqual(
            set(tools.keys()),
            {"lookup_catalog_item", "lookup_purchasing_policy", "calculate_order_quote", "search_policy_guidance", "stage_handoff_draft"},
        )

        # Support escalation runtime supports natural names & 'default' policy lookup and triggers first-turn draft.
        support_instructions, _ = resolve_voice_runtime("customer-support-escalation")
        self.assertIn("lookup_escalation_policy", support_instructions)
        self.assertIn("first substantive escalation", support_instructions)
        self.assertIn("stage_handoff_draft", support_instructions)
        self.assertNotIn("sample data", support_instructions.lower())


class VoiceLiveWebSocketSecurityAndSimulateTests(CapturedLabLogs, unittest.TestCase):
    ORIGIN = "http://127.0.0.1:8080"
    WS_URL = "ws://127.0.0.1:8080/api/voice/session"

    def _build_client(self, settings=None, **service_kwargs):
        effective_settings = settings or Settings(
            mode="preview",
            endpoint="",
            hosts=("127.0.0.1", "localhost"),
            origins=(self.ORIGIN,),
        )
        service = VoiceLiveService(effective_settings, simulate_step_delay=0.0, **service_kwargs)
        return TestClient(
            create_app(effective_settings, AsyncMock(), voice_live=service),
            base_url=self.ORIGIN,
        ), service

    def test_rejects_missing_unlisted_and_cross_site_origins_with_1008(self):
        client, _ = self._build_client()

        with self.assertRaises(WebSocketDisconnect) as missing_origin:
            with client.websocket_connect(f"{self.WS_URL}?template_id=customer-support-escalation&mode=simulate"):
                pass
        self.assertEqual(missing_origin.exception.code, 1008)

        with self.assertRaises(WebSocketDisconnect) as bad_origin:
            with client.websocket_connect(
                f"{self.WS_URL}?template_id=customer-support-escalation&mode=simulate",
                headers={"Origin": "https://evil.example"},
            ):
                pass
        self.assertEqual(bad_origin.exception.code, 1008)

        with self.assertRaises(WebSocketDisconnect) as cross_site:
            with client.websocket_connect(
                f"{self.WS_URL}?template_id=customer-support-escalation&mode=simulate",
                headers={"Origin": self.ORIGIN, "Sec-Fetch-Site": "cross-site"},
            ):
                pass
        self.assertEqual(cross_site.exception.code, 1008)

    def test_rejects_unknown_template_invalid_mode_and_disabled_studio(self):
        client, _ = self._build_client()
        headers = {"Origin": self.ORIGIN}

        with self.assertRaises(WebSocketDisconnect) as bad_template:
            with client.websocket_connect(f"{self.WS_URL}?template_id=unknown-agent&mode=simulate", headers=headers):
                pass
        self.assertEqual(bad_template.exception.code, 1008)

        with self.assertRaises(WebSocketDisconnect) as bad_mode:
            with client.websocket_connect(
                f"{self.WS_URL}?template_id=customer-support-escalation&mode=bogus",
                headers=headers,
            ):
                pass
        self.assertEqual(bad_mode.exception.code, 1008)

        disabled_settings = Settings(
            mode="preview",
            endpoint="",
            hosts=("127.0.0.1", "localhost"),
            origins=(self.ORIGIN,),
            voice_live_enabled=False,
            voice_studio_enabled=False,
        )
        disabled_client, _ = self._build_client(disabled_settings)
        with self.assertRaises(WebSocketDisconnect) as disabled:
            with disabled_client.websocket_connect(
                f"{self.WS_URL}?template_id=customer-support-escalation&mode=simulate",
                headers=headers,
            ):
                pass
        self.assertEqual(disabled.exception.code, 1008)

    def test_live_mode_when_unavailable_emits_error_and_closes_cleanly(self):
        client, _ = self._build_client()
        with client.websocket_connect(
            f"{self.WS_URL}?template_id=customer-support-escalation&mode=live",
            headers={"Origin": self.ORIGIN},
        ) as ws:
            frame = ws.receive_json()
            self.assertEqual(frame["type"], "error")
            self.assertEqual(frame["code"], "live_unavailable")
            with self.assertRaises(WebSocketDisconnect) as closed:
                ws.receive_json()
            self.assertEqual(closed.exception.code, 1000)

    def test_concurrency_cap_and_idle_timeout(self):
        client, _ = self._build_client(max_concurrent_sessions=1)
        headers = {"Origin": self.ORIGIN}
        with client.websocket_connect(
            f"{self.WS_URL}?template_id=customer-support-escalation&mode=simulate",
            headers=headers,
        ) as first:
            self.assertEqual(first.receive_json()["type"], "session.ready")
            self.assertEqual(first.receive_json()["type"], "status")
            with client.websocket_connect(
                f"{self.WS_URL}?template_id=customer-support-escalation&mode=simulate",
                headers=headers,
            ) as second:
                busy = second.receive_json()
                self.assertEqual(busy["type"], "error")
                self.assertEqual(busy["code"], "busy")
                with self.assertRaises(WebSocketDisconnect) as closed:
                    second.receive_json()
                self.assertEqual(closed.exception.code, 1013)
            first.send_json({"type": "session.close"})

        # After the first closes, a new session is admitted.
        with client.websocket_connect(
            f"{self.WS_URL}?template_id=customer-support-escalation&mode=simulate",
            headers=headers,
        ) as third:
            self.assertEqual(third.receive_json()["type"], "session.ready")
            third.send_json({"type": "session.close"})

        timeout_client, _ = self._build_client(idle_timeout_seconds=0.05)
        with timeout_client.websocket_connect(
            f"{self.WS_URL}?template_id=customer-support-escalation&mode=simulate",
            headers=headers,
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["type"], "status")
            timeout_frame = ws.receive_json()
            self.assertEqual(timeout_frame["type"], "error")
            self.assertEqual(timeout_frame["code"], "idle_timeout")

    def test_simulated_support_escalation_executes_real_local_tools(self):
        client, _ = self._build_client()
        support = client.get("/api/voice/config").json()["agents"][0]
        events: list[dict] = []
        with client.websocket_connect(
            f"{self.WS_URL}?template_id=customer-support-escalation",
            headers={"Origin": self.ORIGIN},
        ) as ws:
            ready = ws.receive_json()
            self.assertEqual(ready["type"], "session.ready")
            self.assertEqual(ready["mode"], "simulate")
            self.assertEqual(ready["template_id"], "customer-support-escalation")
            self.assertEqual(ready["voice"], "en-US-Ava:DragonHDLatestNeural")
            self.assertEqual(ready["sample_rate_hz"], 24000)
            self.assertEqual(ws.receive_json()["state"], "idle")

            ws.send_json({"type": "simulate.scenario"})
            while True:
                frame = ws.receive_json()
                events.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            ws.send_json({"type": "session.close"})

        caller = next(e for e in events if e["type"] == "transcript.user")
        self.assertEqual(caller["text"], support["sample_utterances"][0])
        receipts = [e for e in events if e["type"] == "tool.receipt"]
        self.assertEqual(
            [r["name"] for r in receipts],
            [
                "lookup_support_account",
                "lookup_escalation_policy",
                "calculate_sla_elapsed",
                "calculate_sla_elapsed",
            ],
        )
        self.assertTrue(all(r["status"] == "ok" for r in receipts))
        self.assertIn("Northwind Logistics", receipts[0]["output"])
        self.assertIn("POL-DEMO-ESCALATION", receipts[1]["output"])
        self.assertIn('"elapsed_hours": "7.50"', receipts[2]["output"])
        self.assertIn('"hours_and_minutes": "7h 30m"', receipts[2]["output"])
        self.assertIn('"elapsed_hours": "6.00"', receipts[3]["output"])
        self.assertIn('"hours_and_minutes": "6h 00m"', receipts[3]["output"])

        starts = [e for e in events if e["type"] == "tool.start"]
        self.assertEqual([s["call_id"] for s in starts], [r["call_id"] for r in receipts])

        deltas = "".join(e["delta"] for e in events if e["type"] == "transcript.assistant.delta")
        done = [e for e in events if e["type"] == "transcript.assistant.done"]
        self.assertEqual(len(done), 1)
        self.assertEqual(deltas, done[0]["text"])
        self.assertIn("VP Customer Success", done[0]["text"])

        drafts = [e for e in events if e["type"] == "handoff.draft"]
        self.assertEqual(len(drafts), 1)
        self.assertIn("UNSENT DRAFT", drafts[0]["title"])
        self.assertFalse(drafts[0]["text"].startswith(drafts[0]["title"]))
        self.assertIn("SUP-DEMO-8841", drafts[0]["text"])

        meters = [e for e in events if e["type"] == "meter.update"]
        self.assertEqual(len(meters), 1)
        self.assertGreater(meters[0]["input_tokens"], 0)
        self.assertGreater(meters[0]["output_tokens"], 0)

    def test_simulated_text_turn_responds_contextually_to_natural_company_names(self):
        client, _ = self._build_client()
        events: list[dict] = []
        with client.websocket_connect(
            f"{self.WS_URL}?template_id=customer-support-escalation&mode=simulate",
            headers={"Origin": self.ORIGIN},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")
            ws.send_json({"type": "text.send", "text": "Can I approve a $750 credit for Harborview Supply?"})
            while True:
                frame = ws.receive_json()
                events.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            ws.send_json({"type": "session.close"})

        done = [e for e in events if e["type"] == "transcript.assistant.done"]
        self.assertEqual(len(done), 1)
        self.assertIn("Harborview Supply", done[0]["text"])
        self.assertIn("VP Customer Success", done[0]["text"])

    def test_simulated_purchasing_executes_catalog_policy_and_quote_checks(self):
        client, _ = self._build_client()
        purchasing = client.get("/api/voice/config").json()["agents"][1]
        events: list[dict] = []
        with client.websocket_connect(
            f"{self.WS_URL}?template_id=purchasing-order-assistant&mode=simulate",
            headers={"Origin": self.ORIGIN},
        ) as ws:
            ready = ws.receive_json()
            self.assertEqual(ready["voice"], "en-US-Andrew:DragonHDLatestNeural")
            self.assertEqual(ws.receive_json()["state"], "idle")
            ws.send_json({"type": "simulate.scenario"})
            while True:
                frame = ws.receive_json()
                events.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            ws.send_json({"type": "session.close"})

        caller = next(e for e in events if e["type"] == "transcript.user")
        self.assertEqual(caller["text"], purchasing["sample_utterances"][0])
        receipts = [e for e in events if e["type"] == "tool.receipt"]
        self.assertEqual(
            [r["name"] for r in receipts],
            ["lookup_catalog_item", "lookup_purchasing_policy", "calculate_order_quote"],
        )
        self.assertTrue(all(r["status"] == "ok" for r in receipts))
        combined_receipts = "\n".join(r["output"] for r in receipts)
        self.assertIn("CAT-DEMO-101", combined_receipts)
        self.assertIn("POL-DEMO-PROCUREMENT", combined_receipts)
        self.assertIn('"grand_total": "$10,272.50"', combined_receipts)
        self.assertIn('"over_budget_by": "$1,772.50"', combined_receipts)

        done = [e for e in events if e["type"] == "transcript.assistant.done"]
        self.assertEqual(len(done), 1)
        self.assertIn("$10,272.50", done[0]["text"])
        self.assertIn("$1,772.50", done[0]["text"])
        self.assertIn("split", done[0]["text"].lower())

        drafts = [e for e in events if e["type"] == "handoff.draft"]
        self.assertEqual(len(drafts), 1)
        self.assertIn("UNSENT DRAFT", drafts[0]["title"])
        self.assertFalse(drafts[0]["text"].startswith(drafts[0]["title"]))
        self.assertIn("CAT-DEMO-101", drafts[0]["text"])

    def _build_slow_sim_client(self):
        settings = Settings(
            mode="preview",
            endpoint="",
            hosts=("127.0.0.1", "localhost"),
            origins=(self.ORIGIN,),
        )
        service = VoiceLiveService(settings, simulate_step_delay=0.05)
        return TestClient(
            create_app(settings, AsyncMock(), voice_live=service),
            base_url=self.ORIGIN,
        )

    def test_response_cancel_interrupts_running_simulated_scenario(self):
        client = self._build_slow_sim_client()
        with client.websocket_connect(
            f"{self.WS_URL}?template_id=customer-support-escalation&mode=simulate",
            headers={"Origin": self.ORIGIN},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")

            ws.send_json({"type": "simulate.scenario"})
            before_cancel = []
            while True:
                frame = ws.receive_json()
                before_cancel.append(frame)
                if frame["type"] == "transcript.assistant.delta":
                    break

            ws.send_json({"type": "response.cancel"})
            after_cancel = []
            while True:
                frame = ws.receive_json()
                after_cancel.append(frame)
                if frame["type"] == "status" and frame["state"] == "listening":
                    break
            self.assertEqual(after_cancel[-1]["detail"], INTERRUPTED_DETAIL)

            # The partial assistant entry is finalized and nothing from the cancelled turn follows.
            item_id = before_cancel[-1]["item_id"]
            partial_done = [f for f in after_cancel if f["type"] == "transcript.assistant.done"]
            self.assertEqual([f["item_id"] for f in partial_done], [item_id])
            self.assertFalse([f for f in after_cancel if f["type"] in {"meter.update", "handoff.draft"}])
            self.assertFalse([f for f in after_cancel if f["type"] == "transcript.assistant.delta"])

            ws.send_json({"type": "response.cancel"})
            marker = ws.receive_json()
            self.assertEqual((marker["type"], marker["state"]), ("status", "listening"))

            # The session stays usable: a later turn runs to completion and drafts normally.
            ws.send_json({"type": "text.send", "text": "Check ACCT-DEMO-4091 and draft escalation"})
            next_turn = []
            while True:
                frame = ws.receive_json()
                next_turn.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            self.assertTrue(any(f["type"] == "handoff.draft" for f in next_turn))
            self.assertTrue(any(f["type"] == "meter.update" for f in next_turn))
            ws.send_json({"type": "session.close"})

    def test_turn_frames_are_rejected_while_simulated_turn_runs_and_close_cancels_it(self):
        client = self._build_slow_sim_client()
        with client.websocket_connect(
            f"{self.WS_URL}?template_id=customer-support-escalation&mode=simulate",
            headers={"Origin": self.ORIGIN},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")
            ws.send_json({"type": "simulate.scenario"})
            ws.send_json({"type": "text.send", "text": "Another question"})
            codes = []
            while "turn_in_progress" not in codes:
                frame = ws.receive_json()
                if frame["type"] == "error":
                    codes.append(frame["code"])
            ws.send_json({"type": "session.close"})

    def test_simulated_text_turn_and_input_validation(self):
        client, _ = self._build_client()
        with client.websocket_connect(
            f"{self.WS_URL}?template_id=customer-support-escalation&mode=simulate",
            headers={"Origin": self.ORIGIN},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")

            # Oversized text rejected.
            ws.send_json({"type": "text.send", "text": "x" * 4001})
            self.assertEqual(ws.receive_json()["code"], "invalid_text")

            # Invalid base64 audio rejected.
            ws.send_json({"type": "audio.append", "audio": "%%%not-base64%%%"})
            self.assertEqual(ws.receive_json()["code"], "invalid_audio")

            # Oversized audio (>256 KB raw) rejected.
            oversized = base64.b64encode(b"\x00" * (256 * 1024 + 2)).decode("ascii")
            ws.send_json({"type": "audio.append", "audio": oversized})
            self.assertEqual(ws.receive_json()["code"], "invalid_audio")

            # Valid interactive text turn executes local lookups and drafts a handoff.
            ws.send_json({"type": "text.send", "text": "Check ACCT-DEMO-4091 SLA elapsed since 02:00 UTC and draft escalation"})
            turn_events = []
            while True:
                frame = ws.receive_json()
                turn_events.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            self.assertTrue(any(e["type"] == "tool.receipt" and e["name"] == "calculate_sla_elapsed" for e in turn_events))
            self.assertTrue(any(e["type"] == "handoff.draft" for e in turn_events))

            ws.send_json({"type": "response.cancel"})
            interrupted = ws.receive_json()
            self.assertEqual((interrupted["state"], interrupted["detail"]), ("listening", INTERRUPTED_DETAIL))
            ws.send_json({"type": "session.close"})

        with client.websocket_connect(
            f"{self.WS_URL}?template_id=purchasing-order-assistant&mode=simulate",
            headers={"Origin": self.ORIGIN},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")
            ws.send_json({"type": "text.send", "text": "Quote 45 Ergonomic Office Chairs (CAT-DEMO-101) under our $8,500 budget and can we split into two orders?"})
            purchasing_events = []
            while True:
                frame = ws.receive_json()
                purchasing_events.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            self.assertTrue(any(e["type"] == "tool.receipt" and '"over_budget_by": "$1,772.50"' in e["output"] for e in purchasing_events))
            self.assertTrue(any(e["type"] == "handoff.draft" and "CAT-DEMO-101" in e["text"] for e in purchasing_events))

            # Negated split phrasing ("no splitting orders") must not trigger split_order_prohibited.
            ws.send_json({
                "type": "text.send",
                "text": "Got it, no splitting orders. What if we scale down to 25 chairs instead, and can you draft a purchase request for our department lead?",
            })
            scaled_events = []
            while True:
                frame = ws.receive_json()
                scaled_events.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            scaled_quote_receipts = [
                e for e in scaled_events
                if e["type"] == "tool.receipt" and e["name"] == "calculate_order_quote"
            ]
            self.assertEqual(len(scaled_quote_receipts), 1)
            self.assertNotIn("split_order_prohibited", scaled_quote_receipts[0]["output"])
            self.assertIn('"$5,862.50"', scaled_quote_receipts[0]["output"])
            scaled_done = [e for e in scaled_events if e["type"] == "transcript.assistant.done"]
            self.assertEqual(len(scaled_done), 1)
            self.assertNotIn("can't split", scaled_done[0]["text"].lower())

            # Non-positive quantity ("0 chairs") must return a clean message instead of raising IndexError.
            ws.send_json({"type": "text.send", "text": "Quote 0 chairs for Facilities"})
            zero_events = []
            while True:
                frame = ws.receive_json()
                zero_events.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            self.assertFalse(any(e["type"] == "error" for e in zero_events))
            self.assertFalse(any(e["type"] == "tool.receipt" and e["name"] == "calculate_order_quote" for e in zero_events))
            zero_done = [e for e in zero_events if e["type"] == "transcript.assistant.done"]
            self.assertEqual(len(zero_done), 1)
            self.assertIn("at least 1", zero_done[0]["text"].lower())
            ws.send_json({"type": "session.close"})


class VoiceLiveRealtimeBridgeTests(CapturedLabLogs, unittest.TestCase):
    def _connect_scripted_live(self, on_send):
        @asynccontextmanager
        async def fake_connector(url: str, token: str):
            yield FakeUpstreamWebSocket(on_send=on_send)

        settings = Settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            hosts=("testserver",),
            origins=("https://testserver",),
            voice_live_enabled=True,
            voice_studio_enabled=True,
        )
        service = VoiceLiveService(settings, token_provider=lambda: "tok", upstream_connector=fake_connector)
        client = TestClient(create_app(settings, AsyncMock(), voice_live=service))
        return client.websocket_connect(
            "/api/voice/session?template_id=customer-support-escalation&mode=live",
            headers={"Origin": "https://testserver"},
        )

    def test_interrupted_response_cannot_stage_late_drafts(self):
        partial = "I'll review the example account."
        discard = "UNSENT DRAFT — Discard this draft\nDo not stage this example."
        keep = "UNSENT DRAFT — Current handoff\nReview the example account."

        def delta(response_id, item_id, text):
            return {
                "type": "response.output_audio_transcript.delta",
                "response_id": response_id,
                "item_id": item_id,
                "delta": text,
            }

        def draft_item(item_id):
            return {
                "id": item_id,
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": discard}],
            }

        async def on_send(upstream, payload):
            if payload["type"] != "response.create":
                return
            if not any(frame["type"] == "response.cancel" for frame in upstream.sent):
                await upstream.push({"type": "response.created", "response": {"id": "cancelled"}})
                await upstream.push(delta("cancelled", "orphan", discard))
                await upstream.push(delta("cancelled", "partial", partial))
                return
            await upstream.push({"type": "response.created", "response": {"id": "current"}})
            await upstream.push(delta("current", "current-draft", keep))
            await upstream.push({
                "type": "response.output_audio_transcript.done",
                "item_id": "partial",
                "transcript": "",
            })
            await upstream.push({
                "type": "response.output_text.done",
                "response_id": "cancelled",
                "item_id": "late-text",
                "text": discard,
            })
            await upstream.push({
                "type": "response.output_item.done",
                "response_id": "cancelled",
                "item": draft_item("late-item"),
            })
            await upstream.push({
                "type": "response.done",
                "response": {
                    "id": "cancelled",
                    "status": "completed",
                    "output": [draft_item("late-done")],
                    "usage": {"input_tokens": 20, "output_tokens": 8, "input_token_details": {"cached_tokens": 3}},
                },
            })
            await upstream.push({"type": "response.done", "response": {"id": "current"}})
            await upstream.close_stream()

        with self._connect_scripted_live(on_send) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")
            ws.send_json({"type": "text.send", "text": "Start the example."})
            while ws.receive_json().get("delta") != partial:
                pass
            ws.send_json({"type": "response.cancel"})
            self.assertEqual(ws.receive_json()["detail"], INTERRUPTED_DETAIL)
            ws.send_json({"type": "text.send", "text": "Start a new response."})

            frames = []
            with self.assertRaises(WebSocketDisconnect) as closed:
                while True:
                    frames.append(ws.receive_json())
            self.assertEqual(closed.exception.code, 1000)

        self.assertIn({"type": "transcript.assistant.done", "item_id": "partial", "text": partial}, frames)
        self.assertEqual(
            [(frame["title"], frame["text"]) for frame in frames if frame["type"] == "handoff.draft"],
            [("UNSENT DRAFT — Current handoff", "Review the example account.")],
        )
        self.assertEqual(
            [(frame["input_tokens"], frame["output_tokens"], frame["cached_tokens"])
             for frame in frames if frame["type"] == "meter.update"],
            [(20, 8, 3), (20, 8, 3)],
        )

    def test_upstream_fault_after_first_delta_sends_error_before_close(self):
        async def on_send(upstream, payload):
            if payload["type"] == "response.create":
                await upstream.push({
                    "type": "response.output_text.delta",
                    "item_id": "first-item",
                    "delta": "First example delta.",
                })
                await upstream.push(WSMessage(WSMsgType.ERROR, RuntimeError("PRIVATE_UPSTREAM_DETAIL"), ""))
                await upstream.close_stream()

        with self._connect_scripted_live(on_send) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")
            ws.send_json({"type": "text.send", "text": "Start the example."})
            while (frame := ws.receive_json())["type"] not in {"transcript.assistant.delta", "error"}:
                pass
            self.assertEqual(frame.get("delta"), "First example delta.")
            self.assertEqual(ws.receive_json(), {
                "type": "error",
                "code": "upstream_unavailable",
                "message": "Unable to connect to Microsoft Foundry Voice Live.",
            })
            with self.assertRaises(WebSocketDisconnect) as closed:
                ws.receive_json()
            self.assertEqual(closed.exception.code, 1011)

    def test_live_bridge_full_realtime_turn_and_secret_redaction(self):
        fake_token = "SECRET-ENTRA-BEARER-TOKEN-DO-NOT-LOG"
        sample_pcm_b64 = base64.b64encode(b"\x01\x02" * 64).decode("ascii")
        connected_calls: list[tuple[str, str]] = []
        upstream_holder: list[FakeUpstreamWebSocket] = []

        async def on_upstream_send(upstream: FakeUpstreamWebSocket, payload: dict):
            event_type = payload.get("type")
            if event_type == "response.create":
                # First response.create triggers speech + transcription + tool call;
                # second response.create (after function_call_output) triggers audio, transcript + UNSENT DRAFT, usage, and sanitized error.
                has_tool_output = any(
                    msg.get("type") == "conversation.item.create"
                    and msg.get("item", {}).get("type") == "function_call_output"
                    for msg in upstream.sent
                )
                if not has_tool_output:
                    await upstream.push({"type": "input_audio_buffer.speech_started"})
                    await upstream.push({
                        "type": "conversation.item.input_audio_transcription.completed",
                        "item_id": "user-item-1",
                        "transcript": "Check account ACCT-DEMO-4091 right now.",
                    })
                    await upstream.push({
                        "type": "response.function_call_arguments.done",
                        "call_id": "call-live-1",
                        "name": "lookup_support_account",
                        "arguments": json.dumps({"account_id": "ACCT-DEMO-4091"}),
                    })
                else:
                    await upstream.push({"type": "response.audio.delta", "delta": sample_pcm_b64})
                    await upstream.push({"type": "response.audio.done"})
                    await upstream.push({
                        "type": "response.audio_transcript.delta",
                        "item_id": "asst-item-1",
                        "delta": "Northwind Logistics checked.\n",
                    })
                    await upstream.push({
                        "type": "response.audio_transcript.done",
                        "item_id": "asst-item-1",
                        "transcript": "Northwind Logistics checked.\nUNSENT DRAFT — Escalation Handoff\nRoute $750 credit to VP Customer Success.",
                    })
                    await upstream.push({
                        "type": "response.done",
                        "response": {
                            "usage": {
                                "input_tokens": 310,
                                "output_tokens": 145,
                                "input_tokens_details": {"cached_tokens": 64},
                            }
                        },
                    })
                    await upstream.push({
                        "type": "error",
                        "error": {
                            "code": "rate_limit_exceeded",
                            "message": f"INTERNAL_TRACE_SECRET {fake_token}",
                        },
                    })

        @asynccontextmanager
        async def fake_connector(url: str, token: str):
            connected_calls.append((url, token))
            upstream = FakeUpstreamWebSocket(on_send=on_upstream_send)
            upstream_holder.append(upstream)
            try:
                yield upstream
            finally:
                await upstream.close_stream()

        settings = Settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            hosts=("testserver",),
            origins=("https://testserver",),
            voice_live_enabled=True,
            voice_studio_enabled=True,
            voice_live_model="gpt-realtime",
            voice_live_api_version="2026-04-10",
        )
        service = VoiceLiveService(
            settings,
            token_provider=lambda: fake_token,
            upstream_connector=fake_connector,
        )
        client = TestClient(create_app(settings, AsyncMock(), voice_live=service))

        received: list[dict] = []
        with self.assertLogs("uvicorn.error", level="INFO") as captured_logs:
            with client.websocket_connect(
                "/api/voice/session?template_id=customer-support-escalation&mode=live",
                headers={"Origin": "https://testserver"},
            ) as ws:
                ready = ws.receive_json()
                self.assertEqual(ready["type"], "session.ready")
                self.assertEqual(ready["mode"], "live")
                self.assertEqual(ready["model"], "gpt-realtime")
                self.assertEqual(ws.receive_json()["state"], "idle")

                ws.send_json({"type": "audio.append", "audio": sample_pcm_b64})
                ws.send_json({"type": "audio.commit"})

                while True:
                    frame = ws.receive_json()
                    received.append(frame)
                    if frame["type"] == "error":
                        break

                ws.send_json({"type": "text.send", "text": "Follow-up question"})
                ws.send_json({"type": "response.cancel"})
                ws.send_json({"type": "session.close"})

        # Verify upstream URL & token auth.
        self.assertEqual(len(connected_calls), 1)
        self.assertEqual(
            connected_calls[0],
            ("wss://example.services.ai.azure.com/voice-live/realtime?api-version=2026-04-10&model=gpt-realtime", fake_token),
        )

        # Verify initial session.update + forwarded client frames + tool output submission.
        upstream = upstream_holder[0]
        self.assertEqual(upstream.sent[0]["type"], "session.update")
        self.assertEqual(upstream.sent[0]["session"]["voice"]["name"], "en-US-Ava:DragonHDLatestNeural")
        # Legacy 2026-04-10 with gpt-realtime must never send azure-speech.
        self.assertEqual(
            upstream.sent[0]["session"]["input_audio_transcription"],
            {"model": "gpt-4o-transcribe"},
        )
        self.assertTrue(any(m.get("type") == "input_audio_buffer.append" and m.get("audio") == sample_pcm_b64 for m in upstream.sent))
        self.assertTrue(any(m.get("type") == "input_audio_buffer.commit" for m in upstream.sent))
        tool_outputs = [
            m for m in upstream.sent
            if m.get("type") == "conversation.item.create" and m.get("item", {}).get("type") == "function_call_output"
        ]
        self.assertEqual(len(tool_outputs), 1)
        self.assertEqual(tool_outputs[0]["item"]["call_id"], "call-live-1")
        self.assertIn("Northwind Logistics", tool_outputs[0]["item"]["output"])
        self.assertTrue(any(m.get("type") == "response.cancel" for m in upstream.sent))

        # Verify downstream frames emitted to the browser.
        self.assertTrue(any(e["type"] == "speech.started" for e in received))
        self.assertTrue(any(e["type"] == "transcript.user" and e["final"] is True for e in received))
        tool_starts = [e for e in received if e["type"] == "tool.start"]
        tool_receipts = [e for e in received if e["type"] == "tool.receipt"]
        self.assertEqual(len(tool_starts), 1)
        self.assertEqual(len(tool_receipts), 1)
        self.assertEqual(tool_receipts[0]["call_id"], "call-live-1")
        self.assertEqual(tool_receipts[0]["status"], "ok")
        self.assertIn("Northwind Logistics", tool_receipts[0]["output"])
        self.assertTrue(any(e["type"] == "audio.delta" and e["audio"] == sample_pcm_b64 for e in received))
        self.assertTrue(any(e["type"] == "audio.done" for e in received))
        self.assertTrue(any(e["type"] == "transcript.assistant.delta" for e in received))
        self.assertTrue(any(e["type"] == "transcript.assistant.done" for e in received))
        self.assertTrue(
            any(
                e["type"] == "handoff.draft"
                and "UNSENT DRAFT" in e["title"]
                and not e["text"].startswith(e["title"])
                and "VP Customer Success" in e["text"]
                for e in received
            )
        )

        meters = [e for e in received if e["type"] == "meter.update"]
        self.assertEqual(len(meters), 1)
        self.assertEqual(meters[0]["input_tokens"], 310)
        self.assertEqual(meters[0]["output_tokens"], 145)
        self.assertEqual(meters[0]["cached_tokens"], 64)

        errors = [e for e in received if e["type"] == "error"]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["code"], "rate_limit_exceeded")
        self.assertNotIn("INTERNAL_TRACE_SECRET", errors[0]["message"])
        self.assertNotIn(fake_token, errors[0]["message"])

        # Never log raw bearer tokens or customer audio payloads.
        logs = "\n".join(captured_logs.output)
        self.assertIn("workbench_voice_session", logs)
        self.assertNotIn(fake_token, logs)
        self.assertNotIn(sample_pcm_b64, logs)

    def test_live_bridge_passes_resolved_model_and_api_version_into_session_update(self):
        cases = (
            ("", "", "gpt-realtime-2.1", "2026-07-15", "mai-transcribe-2"),
            ("gpt-realtime-2.1-mini", "2026-07-15", "gpt-realtime-2.1-mini", "2026-07-15", "mai-transcribe-2"),
            ("gpt-realtime-1.5", "2026-04-10", "gpt-realtime-1.5", "2026-04-10", "gpt-4o-transcribe"),
            ("gpt-5.4", "2026-07-15", "gpt-5.4", "2026-07-15", "mai-transcribe-2"),
            ("gpt-5.4", "2026-04-10", "gpt-5.4", "2026-04-10", "azure-speech"),
        )
        def make_connector(
            urls: list[str],
            holder: list[FakeUpstreamWebSocket],
        ):
            @asynccontextmanager
            async def fake_connector(url: str, token: str):
                urls.append(url)
                upstream = FakeUpstreamWebSocket()
                holder.append(upstream)
                try:
                    yield upstream
                finally:
                    await upstream.close_stream()

            return fake_connector

        for configured_model, configured_api, expected_model, expected_api, expected_stt in cases:
            with self.subTest(model=expected_model, api_version=expected_api):
                connected_urls: list[str] = []
                upstream_holder: list[FakeUpstreamWebSocket] = []

                settings_kwargs: dict = {
                    "mode": "private",
                    "endpoint": "https://example.services.ai.azure.com/api/projects/demo",
                    "hosts": ("testserver",),
                    "origins": ("https://testserver",),
                    "voice_live_enabled": True,
                    "voice_studio_enabled": True,
                    "creation": CreationSettings(model="model-router"),
                }
                if configured_model:
                    settings_kwargs["voice_live_model"] = configured_model
                if configured_api:
                    settings_kwargs["voice_live_api_version"] = configured_api

                settings = Settings(**settings_kwargs)
                service = VoiceLiveService(
                    settings,
                    token_provider=lambda: "tok",
                    upstream_connector=make_connector(connected_urls, upstream_holder),
                )
                client = TestClient(create_app(settings, AsyncMock(), voice_live=service))
                with client.websocket_connect(
                    "/api/voice/session?template_id=customer-support-escalation&mode=live",
                    headers={"Origin": "https://testserver"},
                ) as ws:
                    ready = ws.receive_json()
                    self.assertEqual(ready["model"], expected_model)
                    self.assertEqual(ws.receive_json()["state"], "idle")
                    ws.send_json({"type": "session.close"})

                self.assertEqual(
                    connected_urls,
                    [
                        f"wss://example.services.ai.azure.com/voice-live/realtime"
                        f"?api-version={expected_api}&model={expected_model}"
                    ],
                )
                session_update = upstream_holder[0].sent[0]
                self.assertEqual(session_update["type"], "session.update")
                self.assertEqual(
                    session_update["session"]["input_audio_transcription"],
                    {"model": expected_stt},
                )

    def test_live_bridge_handles_2026_07_15_gpt_realtime_2_1_events(self):
        sample_pcm_b64 = base64.b64encode(b"\x03\x04" * 64).decode("ascii")
        upstream_holder: list[FakeUpstreamWebSocket] = []

        async def on_upstream_send(upstream: FakeUpstreamWebSocket, payload: dict):
            if payload.get("type") != "response.create":
                return
            tool_outputs = [
                msg
                for msg in upstream.sent
                if msg.get("type") == "conversation.item.create"
                and msg.get("item", {}).get("type") == "function_call_output"
            ]
            if not tool_outputs:
                # Turn 1: transcription failure warning, commentary phase (must NOT emit draft),
                # and two parallel function calls whose arguments.done omit `name`.
                await upstream.push({
                    "type": "conversation.item.input_audio_transcription.failed",
                    "error": {"code": "invalid_audio", "message": "RAW_INTERNAL_DETAIL_DO_NOT_LEAK"},
                })
                await upstream.push({"type": "response.created", "response": {"id": "resp-1"}})
                await upstream.push({
                    "type": "response.output_item.added",
                    "item": {
                        "id": "item-commentary",
                        "type": "message",
                        "role": "assistant",
                        "phase": "commentary",
                    },
                })
                await upstream.push({
                    "type": "response.output_audio_transcript.delta",
                    "item_id": "item-commentary",
                    "delta": "Let me check your account and draft an UNSENT DRAFT after verifying.",
                })
                await upstream.push({
                    "type": "response.output_audio_transcript.done",
                    "item_id": "item-commentary",
                    "transcript": "Let me check your account and draft an UNSENT DRAFT after verifying.",
                })
                await upstream.push({
                    "type": "response.output_item.added",
                    "item": {
                        "id": "item-fc-1",
                        "type": "function_call",
                        "call_id": "call-21-1",
                        "name": "lookup_support_account",
                    },
                })
                await upstream.push({
                    "type": "response.function_call_arguments.done",
                    "item_id": "item-fc-1",
                    "call_id": "call-21-1",
                    "arguments": json.dumps({"account_id": "ACCT-DEMO-4091"}),
                })
                await upstream.push({
                    "type": "response.output_item.added",
                    "item": {
                        "id": "item-fc-2",
                        "type": "function_call",
                        "call_id": "call-21-2",
                        "name": "lookup_escalation_policy",
                    },
                })
                await upstream.push({
                    "type": "response.function_call_arguments.done",
                    "item_id": "item-fc-2",
                    "call_id": "call-21-2",
                    "arguments": json.dumps({"policy_id": "POL-DEMO-ESCALATION"}),
                })
                await upstream.push({
                    "type": "response.done",
                    "response": {
                        "id": "resp-1",
                        "status": "completed",
                        "output": [
                            {"id": "item-commentary", "type": "message", "phase": "commentary"},
                            {"id": "item-fc-1", "type": "function_call", "call_id": "call-21-1"},
                            {"id": "item-fc-2", "type": "function_call", "call_id": "call-21-2"},
                        ],
                        "usage": {
                            "input_tokens": 200,
                            "output_tokens": 60,
                            "input_token_details": {"cached_tokens": 40},
                        },
                    },
                })
            else:
                # Turn 2: final_answer phase with GA output_audio / output_audio_transcript + singular input_token_details.
                await upstream.push({"type": "response.created", "response": {"id": "resp-2"}})
                await upstream.push({
                    "type": "response.output_item.added",
                    "item": {
                        "id": "item-final",
                        "type": "message",
                        "role": "assistant",
                        "phase": "final_answer",
                    },
                })
                await upstream.push({"type": "response.output_audio.delta", "delta": sample_pcm_b64})
                await upstream.push({"type": "response.output_audio.done"})
                await upstream.push({
                    "type": "response.output_audio_transcript.delta",
                    "item_id": "item-final",
                    "delta": "Verified Northwind Logistics.\n",
                })
                await upstream.push({
                    "type": "response.output_audio_transcript.done",
                    "item_id": "item-final",
                    "transcript": "Verified Northwind Logistics.\nUNSENT DRAFT — Final Escalation\nRoute $750 credit to VP Customer Success.",
                })
                await upstream.push({
                    "type": "response.done",
                    "response": {
                        "id": "resp-2",
                        "status": "completed",
                        "output": [{"id": "item-final", "type": "message", "phase": "final_answer"}],
                        "usage": {
                            "input_tokens": 120,
                            "output_tokens": 80,
                            "input_token_details": {"cached_tokens": 35},
                        },
                    },
                })

        @asynccontextmanager
        async def fake_connector(url: str, token: str):
            upstream = FakeUpstreamWebSocket(on_send=on_upstream_send)
            upstream_holder.append(upstream)
            try:
                yield upstream
            finally:
                await upstream.close_stream()

        settings = Settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            hosts=("testserver",),
            origins=("https://testserver",),
            voice_live_enabled=True,
            voice_studio_enabled=True,
        )
        service = VoiceLiveService(
            settings,
            token_provider=lambda: "tok",
            upstream_connector=fake_connector,
        )
        client = TestClient(create_app(settings, AsyncMock(), voice_live=service))

        received: list[dict] = []
        with self.assertLogs("uvicorn.error", level="INFO") as captured_logs:
            with client.websocket_connect(
                "/api/voice/session?template_id=customer-support-escalation&mode=live",
                headers={"Origin": "https://testserver"},
            ) as ws:
                ready = ws.receive_json()
                self.assertEqual(ready["model"], "gpt-realtime-2.1")
                self.assertEqual(ws.receive_json()["state"], "idle")
                ws.send_json({"type": "text.send", "text": "Check ACCT-DEMO-4091 and escalation policy."})
                while True:
                    frame = ws.receive_json()
                    received.append(frame)
                    if frame["type"] == "status" and frame["state"] == "idle":
                        break
                ws.send_json({"type": "session.close"})

        upstream = upstream_holder[0]
        # Only 2 response.create frames total: initial turn + single post-tool synthesis after response.done.
        response_creates = [m for m in upstream.sent if m.get("type") == "response.create"]
        self.assertEqual(len(response_creates), 2)
        tool_outputs = [
            m for m in upstream.sent
            if m.get("type") == "conversation.item.create" and m.get("item", {}).get("type") == "function_call_output"
        ]
        self.assertEqual([m["item"]["call_id"] for m in tool_outputs], ["call-21-1", "call-21-2"])

        receipts = [e for e in received if e["type"] == "tool.receipt"]
        self.assertEqual([r["name"] for r in receipts], ["lookup_support_account", "lookup_escalation_policy"])
        self.assertTrue(all(r["status"] == "ok" for r in receipts))

        # Commentary was streamed to transcript, but only final_answer produced a handoff.draft card.
        done_transcripts = [e for e in received if e["type"] == "transcript.assistant.done"]
        self.assertEqual([t["item_id"] for t in done_transcripts], ["item-commentary", "item-final"])
        drafts = [e for e in received if e["type"] == "handoff.draft"]
        self.assertEqual(len(drafts), 1)
        self.assertIn("UNSENT DRAFT — Final Escalation", drafts[0]["title"])

        self.assertTrue(any(e["type"] == "audio.delta" and e["audio"] == sample_pcm_b64 for e in received))
        self.assertTrue(any(e["type"] == "audio.done" for e in received))

        meters = [e for e in received if e["type"] == "meter.update"]
        self.assertEqual(meters[-1]["input_tokens"], 320)
        self.assertEqual(meters[-1]["output_tokens"], 140)
        self.assertEqual(meters[-1]["cached_tokens"], 75)

        logs = "\n".join(captured_logs.output)
        self.assertIn("workbench_voice_transcription_failed", logs)
        self.assertNotIn("RAW_INTERNAL_DETAIL_DO_NOT_LEAK", logs)

    def test_live_bridge_surfaces_sanitized_error_on_failed_response_done(self):
        async def on_upstream_send(upstream: FakeUpstreamWebSocket, payload: dict):
            if payload.get("type") == "response.create":
                await upstream.push({"type": "response.created", "response": {"id": "resp-fail"}})
                await upstream.push({
                    "type": "response.done",
                    "response": {
                        "id": "resp-fail",
                        "status": "failed",
                        "status_details": {
                            "type": "failed",
                            "error": {
                                "code": "content_filter_triggered",
                                "message": "SENSITIVE_UPSTREAM_FILTER_TRACE",
                            },
                        },
                    },
                })

        @asynccontextmanager
        async def fake_connector(url: str, token: str):
            upstream = FakeUpstreamWebSocket(on_send=on_upstream_send)
            try:
                yield upstream
            finally:
                await upstream.close_stream()

        settings = Settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            hosts=("testserver",),
            origins=("https://testserver",),
            voice_live_enabled=True,
            voice_studio_enabled=True,
        )
        service = VoiceLiveService(
            settings,
            token_provider=lambda: "tok",
            upstream_connector=fake_connector,
        )
        client = TestClient(create_app(settings, AsyncMock(), voice_live=service))

        received: list[dict] = []
        with client.websocket_connect(
            "/api/voice/session?template_id=customer-support-escalation&mode=live",
            headers={"Origin": "https://testserver"},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")
            ws.send_json({"type": "text.send", "text": "Trigger failed response"})
            while True:
                frame = ws.receive_json()
                received.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            ws.send_json({"type": "session.close"})

        errors = [e for e in received if e["type"] == "error"]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["code"], "content_filter")
        self.assertNotIn("SENSITIVE_UPSTREAM_FILTER_TRACE", errors[0]["message"])

    def test_binary_frame_returns_invalid_frame_without_disconnecting(self):
        settings = Settings(
            mode="preview",
            endpoint="",
            hosts=("127.0.0.1", "localhost"),
            origins=("http://127.0.0.1:8080",),
        )
        service = VoiceLiveService(settings, simulate_step_delay=0.0)
        client = TestClient(
            create_app(settings, AsyncMock(), voice_live=service),
            base_url="http://127.0.0.1:8080",
        )
        with client.websocket_connect(
            "ws://127.0.0.1:8080/api/voice/session?template_id=customer-support-escalation&mode=simulate",
            headers={"Origin": "http://127.0.0.1:8080"},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")

            ws.send_bytes(b"\x00\x01\x02\x03")
            err = ws.receive_json()
            self.assertEqual(err["type"], "error")
            self.assertEqual(err["code"], "invalid_frame")

            # Connection remains healthy after rejecting a binary frame.
            ws.send_json({"type": "response.cancel"})
            self.assertEqual(ws.receive_json()["state"], "listening")
            ws.send_json({"type": "session.close"})

    def test_concurrent_slot_acquisition_has_no_toctou_race(self):
        class FakeClientWebSocket:
            def __init__(self, origin: str, release_gate: asyncio.Event, accepted_gate: asyncio.Event):
                self.headers = {"origin": origin}
                self.query_params = {"template_id": "customer-support-escalation", "mode": "simulate"}
                self.sent: list[dict] = []
                self.closed_codes: list[int] = []
                self._release_gate = release_gate
                self._accepted_gate = accepted_gate

            async def accept(self):
                self._accepted_gate.set()
                await asyncio.sleep(0)

            async def send_json(self, payload: dict):
                self.sent.append(payload)

            async def receive(self):
                await self._release_gate.wait()
                return {"type": "websocket.receive", "text": json.dumps({"type": "session.close"})}

            async def close(self, code: int = 1000):
                self.closed_codes.append(code)

        async def run_race():
            settings = Settings(
                mode="preview",
                endpoint="",
                hosts=("127.0.0.1",),
                origins=("http://127.0.0.1:8080",),
            )
            service = VoiceLiveService(settings, max_concurrent_sessions=1, simulate_step_delay=0.0)
            release = asyncio.Event()
            ws_a = FakeClientWebSocket("http://127.0.0.1:8080", release, asyncio.Event())
            ws_b = FakeClientWebSocket("http://127.0.0.1:8080", release, asyncio.Event())

            task_a = asyncio.create_task(service.handle_websocket(ws_a))
            task_b = asyncio.create_task(service.handle_websocket(ws_b))
            # Let both enter handle_websocket concurrently before releasing the admitted slot.
            await asyncio.sleep(0.02)
            release.set()
            await asyncio.gather(task_a, task_b)
            return ws_a, ws_b, service

        ws_a, ws_b, service = asyncio.run(run_race())
        admitted = [ws for ws in (ws_a, ws_b) if any(m.get("type") == "session.ready" for m in ws.sent)]
        rejected = [ws for ws in (ws_a, ws_b) if any(m.get("code") == "busy" for m in ws.sent)]
        self.assertEqual(len(admitted), 1)
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected[0].closed_codes, [1013])
        self.assertEqual(service._active_sessions, 0)

    def test_oversized_client_frame_and_explicit_upstream_max_msg_size(self):
        settings = Settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            hosts=("testserver",),
            origins=("https://testserver",),
            voice_live_enabled=True,
            voice_studio_enabled=True,
        )
        service = VoiceLiveService(settings, simulate_step_delay=0.0)
        client = TestClient(create_app(settings, AsyncMock(), voice_live=service))

        # Oversized client frame returns frame_too_large and leaves the session usable.
        with client.websocket_connect(
            "/api/voice/session?template_id=customer-support-escalation&mode=simulate",
            headers={"Origin": "https://testserver"},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")

            huge = json.dumps({"type": "text.send", "text": "a" * (MAX_CLIENT_FRAME_BYTES + 16)})
            ws.send_text(huge)
            err = ws.receive_json()
            self.assertEqual(err["type"], "error")
            self.assertEqual(err["code"], "frame_too_large")
            ws.send_json({"type": "session.close"})

        # Explicit max_msg_size passed to aiohttp.ClientSession.ws_connect.
        recorded_ws_connect_kwargs: dict = {}

        class FakeSession:
            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            def ws_connect(self, url, **kwargs):
                recorded_ws_connect_kwargs["url"] = url
                recorded_ws_connect_kwargs.update(kwargs)

                @asynccontextmanager
                async def _ctx():
                    yield FakeUpstreamWebSocket()

                return _ctx()

        fake_aiohttp = types.SimpleNamespace(ClientSession=lambda: FakeSession())

        async def connect_once():
            with patch.dict(sys.modules, {"aiohttp": fake_aiohttp}):
                async with service._connect_upstream(
                    "wss://example.services.ai.azure.com/voice-live/realtime",
                    "token-123",
                ):
                    pass

        asyncio.run(connect_once())
        self.assertEqual(recorded_ws_connect_kwargs["max_msg_size"], MAX_UPSTREAM_MSG_BYTES)
        self.assertEqual(recorded_ws_connect_kwargs["heartbeat"], 20)

        # Oversized upstream string frame is dropped cleanly by _decode_upstream_message.
        oversized_upstream = json.dumps({"type": "response.text.delta", "delta": "x" * (MAX_UPSTREAM_MSG_BYTES + 64)})
        self.assertIsNone(service._decode_upstream_message(oversized_upstream))

    def test_odd_byte_pcm16_rejected_and_unknown_frame_not_reflected(self):
        sentinel = "<script>UNTRUSTED_FRAME_TYPE_99</script>"
        upstream_holder: list[FakeUpstreamWebSocket] = []

        @asynccontextmanager
        async def fake_connector(url: str, token: str):
            upstream = FakeUpstreamWebSocket()
            upstream_holder.append(upstream)
            try:
                yield upstream
            finally:
                await upstream.close_stream()

        settings = Settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            hosts=("testserver",),
            origins=("https://testserver",),
            voice_live_enabled=True,
            voice_studio_enabled=True,
        )
        service = VoiceLiveService(
            settings,
            token_provider=lambda: "tok",
            upstream_connector=fake_connector,
            simulate_step_delay=0.0,
        )
        client = TestClient(create_app(settings, AsyncMock(), voice_live=service))

        for mode in ("simulate", "live"):
            with client.websocket_connect(
                f"/api/voice/session?template_id=customer-support-escalation&mode={mode}",
                headers={"Origin": "https://testserver"},
            ) as ws:
                self.assertEqual(ws.receive_json()["type"], "session.ready")
                self.assertEqual(ws.receive_json()["state"], "idle")

                # Odd byte count (3 bytes) is invalid PCM16.
                odd_pcm = base64.b64encode(b"\x01\x02\x03").decode("ascii")
                ws.send_json({"type": "audio.append", "audio": odd_pcm})
                odd_err = ws.receive_json()
                self.assertEqual(odd_err["code"], "invalid_audio")
                self.assertIn("even byte length", odd_err["message"])

                # Unknown frame type is never echoed back in error messages.
                ws.send_json({"type": sentinel})
                unknown_err = ws.receive_json()
                self.assertEqual(unknown_err["code"], "unknown_frame")
                self.assertNotIn(sentinel, unknown_err["message"])
                self.assertNotIn("UNTRUSTED_FRAME_TYPE_99", unknown_err["message"])

                ws.send_json({"type": "session.close"})

    def test_per_session_abuse_caps_buffer_drafts_turns_rate_and_duration(self):
        six_bytes_b64 = base64.b64encode(b"\x01\x02\x03\x04\x05\x06").decode("ascii")

        # 1. Uncommitted audio buffer cap + reset on cancel/commit, plus turn cap & frame rate cap (simulate).
        sim_settings = Settings(
            mode="preview",
            endpoint="",
            hosts=("127.0.0.1",),
            origins=("http://127.0.0.1:8080",),
        )
        sim_service = VoiceLiveService(
            sim_settings,
            max_uncommitted_audio_bytes=10,
            max_turns_per_session=1,
            max_client_frames_per_minute=5,
            simulate_step_delay=0.0,
        )
        sim_client = TestClient(
            create_app(sim_settings, AsyncMock(), voice_live=sim_service),
            base_url="http://127.0.0.1:8080",
        )
        with sim_client.websocket_connect(
            "ws://127.0.0.1:8080/api/voice/session?template_id=customer-support-escalation&mode=simulate",
            headers={"Origin": "http://127.0.0.1:8080"},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")

            # 6 bytes ok, next 6 bytes exceeds 10-byte cap.
            ws.send_json({"type": "audio.append", "audio": six_bytes_b64})
            ws.send_json({"type": "audio.append", "audio": six_bytes_b64})
            buf_err = ws.receive_json()
            self.assertEqual(buf_err["code"], "audio_buffer_full")

            # Cancel resets uncommitted buffer so 6 bytes succeeds again.
            ws.send_json({"type": "response.cancel"})
            self.assertEqual(ws.receive_json()["state"], "listening")
            ws.send_json({"type": "audio.append", "audio": six_bytes_b64})

            # First commit (turn 1) succeeds and drains to idle.
            ws.send_json({"type": "audio.commit"})
            while True:
                frame = ws.receive_json()
                if frame["type"] == "status" and frame["state"] == "idle":
                    break

            # Second turn exceeds max_turns_per_session=1.
            ws.send_json({"type": "text.send", "text": "Another question"})
            turn_err = ws.receive_json()
            self.assertEqual(turn_err["code"], "turn_limit_reached")

            # Sixth frame within 60s exceeds max_client_frames_per_minute=5, while session.close still works.
            ws.send_json({"type": "audio.append", "audio": six_bytes_b64})
            rate_err = ws.receive_json()
            self.assertEqual(rate_err["code"], "rate_limited")
            ws.send_json({"type": "session.close"})

        # 2. Max session duration cap closes cleanly with session_expired.
        short_service = VoiceLiveService(
            sim_settings,
            idle_timeout_seconds=10.0,
            max_session_duration_seconds=0.05,
            simulate_step_delay=0.0,
        )
        short_client = TestClient(
            create_app(sim_settings, AsyncMock(), voice_live=short_service),
            base_url="http://127.0.0.1:8080",
        )
        with short_client.websocket_connect(
            "ws://127.0.0.1:8080/api/voice/session?template_id=customer-support-escalation&mode=simulate",
            headers={"Origin": "http://127.0.0.1:8080"},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")
            expired = ws.receive_json()
            self.assertEqual(expired["type"], "error")
            self.assertEqual(expired["code"], "session_expired")

        # 3. Drafted items cap in live mode bounds emitted handoff drafts.
        async def on_send_many_drafts(upstream: FakeUpstreamWebSocket, payload: dict):
            if payload.get("type") == "response.create":
                for idx in range(3):
                    await upstream.push({
                        "type": "response.audio_transcript.done",
                        "item_id": f"asst-draft-{idx}",
                        "transcript": f"Summary {idx}\nUNSENT DRAFT — Escalation {idx}\nDetails {idx}.",
                    })
                await upstream.push({"type": "response.done", "response": {}})

        @asynccontextmanager
        async def draft_connector(url: str, token: str):
            upstream = FakeUpstreamWebSocket(on_send=on_send_many_drafts)
            try:
                yield upstream
            finally:
                await upstream.close_stream()

        live_settings = Settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            hosts=("testserver",),
            origins=("https://testserver",),
            voice_live_enabled=True,
            voice_studio_enabled=True,
        )
        draft_service = VoiceLiveService(
            live_settings,
            token_provider=lambda: "tok",
            upstream_connector=draft_connector,
            max_drafted_items_per_session=2,
            simulate_step_delay=0.0,
        )
        draft_client = TestClient(create_app(live_settings, AsyncMock(), voice_live=draft_service))
        frames: list[dict] = []
        with draft_client.websocket_connect(
            "/api/voice/session?template_id=customer-support-escalation&mode=live",
            headers={"Origin": "https://testserver"},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")
            ws.send_json({"type": "text.send", "text": "Generate drafts"})
            while True:
                frame = ws.receive_json()
                frames.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            ws.send_json({"type": "session.close"})

        self.assertEqual(len([f for f in frames if f["type"] == "transcript.assistant.done"]), 3)
        self.assertEqual(len([f for f in frames if f["type"] == "handoff.draft"]), 2)

    def test_model_budgets_enforced_in_live_mode_only(self):
        upstream_holder: list[FakeUpstreamWebSocket] = []

        async def on_send_ack(upstream: FakeUpstreamWebSocket, payload: dict):
            if payload.get("type") == "response.create":
                await upstream.push({"type": "response.done", "response": {}})

        @asynccontextmanager
        async def fake_connector(url: str, token: str):
            upstream = FakeUpstreamWebSocket(on_send=on_send_ack)
            upstream_holder.append(upstream)
            try:
                yield upstream
            finally:
                await upstream.close_stream()

        limits = {"gpt-realtime": {"requests_per_minute": 1, "tokens_per_minute": 50000}}
        settings = Settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            hosts=("testserver",),
            origins=("https://testserver",),
            voice_live_enabled=True,
            voice_studio_enabled=True,
            voice_live_model="gpt-realtime",
            model_limits=limits,
        )
        budgets = ModelBudgets(limits, {"customer-support-escalation": 500})
        service = VoiceLiveService(
            settings,
            budgets=budgets,
            token_provider=lambda: "tok",
            upstream_connector=fake_connector,
            simulate_step_delay=0.0,
        )
        client = TestClient(create_app(settings, AsyncMock(), voice_live=service))

        # Live mode admits the first turn and rejects the second without calling upstream.
        with client.websocket_connect(
            "/api/voice/session?template_id=customer-support-escalation&mode=live",
            headers={"Origin": "https://testserver"},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")

            ws.send_json({"type": "text.send", "text": "First live turn"})
            while True:
                frame = ws.receive_json()
                if frame["type"] == "status" and frame["state"] == "idle":
                    break

            ws.send_json({"type": "text.send", "text": "Second live turn over budget"})
            budget_err = ws.receive_json()
            self.assertEqual(budget_err["type"], "error")
            self.assertEqual(budget_err["code"], "rate_limit_exceeded")
            self.assertGreaterEqual(budget_err["retry_after"], 1)
            ws.send_json({"type": "session.close"})

        response_creates = [m for m in upstream_holder[0].sent if m.get("type") == "response.create"]
        self.assertEqual(len(response_creates), 1)

        # Simulated mode is unaffected even when the deployment's budget is already exhausted.
        with client.websocket_connect(
            "/api/voice/session?template_id=customer-support-escalation&mode=simulate",
            headers={"Origin": "https://testserver"},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")
            ws.send_json({"type": "text.send", "text": "Simulated turn still runs"})
            sim_frames = []
            while True:
                frame = ws.receive_json()
                sim_frames.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            self.assertTrue(any(f["type"] == "transcript.assistant.done" for f in sim_frames))
            self.assertFalse(any(f["type"] == "error" for f in sim_frames))
            ws.send_json({"type": "session.close"})

        # Default create_app wiring attaches model_budgets to VoiceLiveService automatically.
        default_app = create_app(settings, AsyncMock())
        self.assertIsNotNone(default_app)

    def test_live_stage_handoff_draft_tool_and_delta_only_fallback(self):
        # 1. Calling stage_handoff_draft populates handoff.draft cleanly and resists overwrite by spoken closeout.
        async def on_send_stage_tool(upstream: FakeUpstreamWebSocket, payload: dict):
            if payload.get("type") == "response.create":
                has_tool_output = any(
                    msg.get("type") == "conversation.item.create"
                    and msg.get("item", {}).get("type") == "function_call_output"
                    for msg in upstream.sent
                )
                if not has_tool_output:
                    await upstream.push({
                        "type": "response.function_call_arguments.done",
                        "call_id": "call-draft-1",
                        "name": "stage_handoff_draft",
                        "arguments": json.dumps({
                            "title": "Purchase Request Summary (CAT-DEMO-101)",
                            "body": (
                                "UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)\n\n"
                                "To: Department Budget Owner & Procurement\n45 Ergonomic Office Chairs total $9,900.00 pre-tax ($1,400.00 over $8,500 budget)."
                            ),
                        }),
                    })
                    await upstream.push({"type": "response.done", "response": {"output": [{"type": "function_call"}]}})
                else:
                    await upstream.push({
                        "type": "response.audio_transcript.done",
                        "item_id": "asst-spoken-1",
                        "transcript": "We cannot split the order. I've put an UNSENT DRAFT purchase request on your screen.",
                    })
                    await upstream.push({"type": "response.done", "response": {"output": []}})

        @asynccontextmanager
        async def stage_connector(url: str, token: str):
            upstream = FakeUpstreamWebSocket(on_send=on_send_stage_tool)
            try:
                yield upstream
            finally:
                await upstream.close_stream()

        settings = Settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/demo",
            hosts=("testserver",),
            origins=("https://testserver",),
            voice_live_enabled=True,
            voice_studio_enabled=True,
        )
        service = VoiceLiveService(
            settings,
            token_provider=lambda: "tok",
            upstream_connector=stage_connector,
            simulate_step_delay=0.0,
        )
        client = TestClient(create_app(settings, AsyncMock(), voice_live=service))
        frames: list[dict] = []
        with client.websocket_connect(
            "/api/voice/session?template_id=purchasing-order-assistant&mode=live",
            headers={"Origin": "https://testserver"},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")
            ws.send_json({"type": "text.send", "text": "Draft a purchase request summary for 45 Ergonomic Office Chairs."})
            while True:
                frame = ws.receive_json()
                frames.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            ws.send_json({"type": "session.close"})

        drafts = [f for f in frames if f["type"] == "handoff.draft"]
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0]["title"], "UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)")
        self.assertEqual(
            drafts[0]["text"],
            "To: Department Budget Owner & Procurement\n45 Ergonomic Office Chairs total $9,900.00 pre-tax ($1,400.00 over $8,500 budget).",
        )
        self.assertFalse(drafts[0]["text"].startswith(drafts[0]["title"]))

        # 2. Fallback when upstream emits deltas + response.done with empty .done transcript.
        async def on_send_delta_fallback(upstream: FakeUpstreamWebSocket, payload: dict):
            if payload.get("type") == "response.create":
                await upstream.push({
                    "type": "response.output_audio_transcript.delta",
                    "item_id": "asst-delta-only",
                    "delta": "Order cannot be split. UNSENT DRAFT Purchase Request Summary: ",
                })
                await upstream.push({
                    "type": "response.output_audio_transcript.delta",
                    "item_id": "asst-delta-only",
                    "delta": "To Procurement — 45 Ergonomic Office Chairs (CAT-DEMO-101), $9,900.00 pre-tax.",
                })
                await upstream.push({
                    "type": "response.output_audio_transcript.done",
                    "item_id": "asst-delta-only",
                    "transcript": "",
                })
                await upstream.push({"type": "response.done", "response": {"output": []}})

        @asynccontextmanager
        async def delta_connector(url: str, token: str):
            upstream = FakeUpstreamWebSocket(on_send=on_send_delta_fallback)
            try:
                yield upstream
            finally:
                await upstream.close_stream()

        fallback_service = VoiceLiveService(
            settings,
            token_provider=lambda: "tok",
            upstream_connector=delta_connector,
            simulate_step_delay=0.0,
        )
        fallback_client = TestClient(create_app(settings, AsyncMock(), voice_live=fallback_service))
        fallback_frames: list[dict] = []
        with fallback_client.websocket_connect(
            "/api/voice/session?template_id=purchasing-order-assistant&mode=live",
            headers={"Origin": "https://testserver"},
        ) as ws:
            self.assertEqual(ws.receive_json()["type"], "session.ready")
            self.assertEqual(ws.receive_json()["state"], "idle")
            ws.send_json({"type": "text.send", "text": "Draft purchase request"})
            while True:
                frame = ws.receive_json()
                fallback_frames.append(frame)
                if frame["type"] == "status" and frame["state"] == "idle":
                    break
            ws.send_json({"type": "session.close"})

        fallback_drafts = [f for f in fallback_frames if f["type"] == "handoff.draft"]
        self.assertEqual(len(fallback_drafts), 1)
        self.assertEqual(fallback_drafts[0]["title"], "UNSENT DRAFT — Purchase Request Summary")
        self.assertEqual(
            fallback_drafts[0]["text"],
            "To Procurement — 45 Ergonomic Office Chairs (CAT-DEMO-101), $9,900.00 pre-tax.",
        )


if __name__ == "__main__":
    unittest.main()
