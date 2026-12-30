import asyncio
import json
import os
import sys
import time
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from agent_creation import CreationSettings
from app import FoundryGateway, Settings
from chat_reviews import ChatReviews
from fastapi.testclient import TestClient
from foundry_gateway import routed_agent_version
from log_capture import CapturedLabLogs
from request_guard import ContentFilterBlocked, RateGate

from .availability_fixture import create_app_with_enabled_builtins as create_app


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

    async def test_model_deployments_read_the_sdk_models_wire_names(self):
        from azure.ai.projects.models import ModelDeployment
        deployment = ModelDeployment._deserialize({
            "name": "gpt-5-mini", "type": "ModelDeployment", "modelName": "gpt-5-mini",
            "modelVersion": "2025-08-07", "modelPublisher": "OpenAI", "capabilities": {"chatCompletion": "true"}}, [])

        async def listed(**_):
            yield deployment

        async def read(load, **_):
            return await load()

        settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                            ("testserver",), ("https://testserver",))
        gateway = FoundryGateway(settings)
        project = MagicMock()
        project.deployments.list = listed
        with patch.object(gateway, "_review_project", return_value=project), patch.object(gateway, "_read", read):
            self.assertEqual(await gateway.list_model_deployments(), [
                {"name": "gpt-5-mini", "model": "gpt-5-mini", "version": "2025-08-07", "publisher": "OpenAI",
                 "chat": True}])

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
        with modules, patch("foundry_gateway.time", SimpleNamespace(monotonic=lambda: now[0])):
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
        with modules, patch("foundry_gateway.MAX_REUSED_SESSIONS", 2):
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
        from chat_reviews import _SlotLease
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
        from model_budget import ModelBudgetWait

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
        with modules, patch("foundry_gateway.time", SimpleNamespace(monotonic=lambda: now[0])):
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
        with modules, patch("foundry_gateway.time", SimpleNamespace(monotonic=lambda: now[0])):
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
        with modules, patch("foundry_gateway.time", SimpleNamespace(monotonic=lambda: now[0])), \
                patch("foundry_gateway.MAX_REUSED_SESSIONS", 2), \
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
        with modules, patch("foundry_gateway.WARM_JOIN_SECONDS", 0.05):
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
        with modules, patch("foundry_gateway.asyncio.sleep", AsyncMock()):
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
                with modules, patch("foundry_gateway.asyncio.sleep", AsyncMock()), \
                        patch("foundry_gateway.WARM_TIMEOUT_SECONDS", 0.05), \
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
        with modules, patch("foundry_gateway.asyncio.sleep", AsyncMock()):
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
        with modules, patch("foundry_gateway.time", SimpleNamespace(monotonic=lambda: now[0])), \
                patch("foundry_gateway.MAX_REUSED_SESSIONS", 2):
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
