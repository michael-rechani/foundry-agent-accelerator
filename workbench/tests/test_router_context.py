import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from agent_runtime import router_context
from agent_runtime.router_context import conversation_key, routing_summary

DETAILS = {"model_router_details": {
    "mode": "balanced",
    "session_affinity": {"strategy": "adaptive", "source": "session_id_header", "decision": "retain"},
    "routing_trace": [{"latency_ms": 800, "attempts": [
        {"model": "gpt-fictional-a", "result": {"status": 429, "error": {"code": "rate", "message": "private text"}}},
        {"model": "gpt-fictional-b", "result": {"status": 200}},
    ]}],
}}


def response_body():
    return {
        "id": "resp_1", "object": "response", "created_at": 1, "status": "completed", "model": "gpt-fictional-b-2026-01-01",
        "output": [{"id": "msg_1", "type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": "Reply text", "annotations": []}]}],
        "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
        "usage": {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 64},
                  "output_tokens": 5, "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 105},
        "model_selection_details": DETAILS,
    }


class RoutingSummaryTests(unittest.TestCase):
    def test_conversation_key_is_stable_opaque_and_bounded(self):
        key = conversation_key("agent-session-123")
        self.assertEqual(key, conversation_key("agent-session-123"))
        self.assertNotEqual(key, conversation_key("agent-session-124"))
        self.assertNotIn("agent-session-123", key)
        self.assertTrue(key.startswith("lab-") and len(key) == 36)
        self.assertIsNone(conversation_key(None))
        self.assertIsNone(conversation_key(""))

    def test_summary_keeps_the_chosen_model_attempts_and_tokens_but_no_error_text(self):
        summary = routing_summary(response_body())
        self.assertEqual(summary, {
            "model": "gpt-fictional-b-2026-01-01", "mode": "balanced", "affinity_strategy": "adaptive",
            "affinity_source": "session_id_header", "affinity_decision": "retain",
            "attempts": ["gpt-fictional-a:429", "gpt-fictional-b:200"],
            "input_tokens": 100, "cached_tokens": 64, "output_tokens": 5,
        })
        self.assertNotIn("private text", json.dumps(summary))

    def test_summary_reads_sdk_objects_that_keep_router_fields_in_model_extra(self):
        response = SimpleNamespace(
            model="gpt-fictional-b", model_extra={"model_selection_details": DETAILS},
            usage=SimpleNamespace(input_tokens=10, input_tokens_details=SimpleNamespace(cached_tokens=0), output_tokens=2),
        )
        summary = routing_summary(response)
        self.assertEqual(summary["mode"], "balanced")
        self.assertEqual(summary["cached_tokens"], 0)

    def test_summary_tolerates_missing_or_odd_router_fields(self):
        self.assertIsNone(routing_summary(None))
        self.assertIsNone(routing_summary({}))
        self.assertEqual(routing_summary({"model": "m", "model_selection_details": "unexpected"}), {"model": "m"})
        odd = {"model_selection_details": {"model_router_details": {
            "routing_trace": ["bad", {"attempts": "bad"}, {"attempts": [None, {"model": "m", "result": None}]}],
        }}}
        self.assertEqual(routing_summary(odd), {"attempts": ["m:None"]})


class LabRoutingLogTests(unittest.TestCase):
    def test_routed_response_is_logged_on_the_lab_log_with_no_session_key(self):
        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            summary = router_context.log_lab_routing(response_body())
        self.assertEqual(len(logs.output), 1)
        logged = json.loads(logs.output[0].split("router_turn ", 1)[1])
        self.assertEqual(logged, summary)
        self.assertEqual(logged["model"], "gpt-fictional-b-2026-01-01")
        self.assertEqual(logged["attempts"], ["gpt-fictional-a:429", "gpt-fictional-b:200"])
        self.assertNotIn("session_key", logged)
        for text in ("Reply text", "private text"):
            self.assertNotIn(text, logs.output[0])

    def test_unrouted_or_odd_responses_log_nothing_and_never_raise(self):
        for response in (None, {}, {"model": "gpt-fictional-b", "usage": {"input_tokens": 3}}, object()):
            with self.subTest(response=response), self.assertNoLogs("uvicorn.error", level="INFO"):
                self.assertIsNone(router_context.log_lab_routing(response))


class RouterMiddlewareTests(unittest.TestCase):
    def test_only_router_deployments_get_the_middleware(self):
        self.assertEqual(len(router_context.router_chat_middleware("model-router")), 1)
        self.assertEqual(len(router_context.router_chat_middleware("Model-Router-Triage")), 1)
        self.assertEqual(router_context.router_chat_middleware("gpt-4.1-mini"), [])
        self.assertEqual(router_context.router_chat_middleware(None), [])

    def run_agent(self, session_id, stream=False):
        from agent_framework import Agent
        from agent_framework.openai import OpenAIChatClient
        from openai import AsyncOpenAI

        requests = []

        def handler(request):
            payload = json.loads(request.content)
            requests.append((dict(request.headers), payload))
            if not payload.get("stream"):
                return httpx.Response(200, json=response_body())
            events = [
                {"type": "response.created", "sequence_number": 0,
                 "response": {**response_body(), "status": "in_progress", "output": [], "usage": None}},
                {"type": "response.output_text.delta", "sequence_number": 1, "item_id": "msg_1", "output_index": 0,
                 "content_index": 0, "delta": "Reply text", "logprobs": []},
                {"type": "response.completed", "sequence_number": 2, "response": response_body()},
            ]
            body = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)
            return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})

        async def exercise():
            http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            client = OpenAIChatClient(
                model="model-router", async_client=AsyncOpenAI(base_url="http://fake.local/v1/", api_key="x", http_client=http),
            )
            agent = Agent(client=client, name="fictional", instructions="Fictional.", default_options={"store": False},
                          middleware=router_context.router_chat_middleware("model-router"))
            if stream:
                async for _ in agent.run("Secret prompt text", stream=True):
                    pass
            else:
                await agent.run("Secret prompt text")
            await http.aclose()

        with patch.object(router_context, "platform_session_id", return_value=session_id), \
                self.assertLogs("agent_runtime.router", level="INFO") as logs:
            asyncio.run(exercise())
        return requests[-1], logs.output

    def test_model_calls_log_the_routing_choice_and_send_no_extra_routing_fields(self):
        key = conversation_key("agent-session-123")
        for stream in (False, True):
            with self.subTest(stream=stream):
                (headers, payload), logs = self.run_agent("agent-session-123", stream)
                self.assertNotIn("x-ms-session-id", headers)
                self.assertNotIn("prompt_cache_key", payload)
                self.assertIs(payload["store"], False)
                self.assertEqual(len(logs), 1)
                logged = json.loads(logs[0].split("router_turn ", 1)[1])
                self.assertEqual(logged["model"], "gpt-fictional-b-2026-01-01")
                self.assertEqual(logged["affinity_decision"], "retain")
                self.assertEqual(logged["cached_tokens"], 64)
                self.assertEqual(logged["session_key"], key)
                self.assertNotIn("Secret prompt text", logs[0])
                self.assertNotIn("Reply text", logs[0])
                self.assertNotIn("agent-session-123", logs[0])

    def test_calls_without_a_hosted_session_are_still_logged_without_a_session_key(self):
        _, logs = self.run_agent(None)
        self.assertNotIn("session_key", json.loads(logs[0].split("router_turn ", 1)[1]))


if __name__ == "__main__":
    unittest.main()
