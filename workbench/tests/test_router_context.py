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

    def run_agent(self, session_id, stream=False, collected=None):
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
            token = None
            if collected is not None:
                from azure.ai.agentserver.core import FoundryAgentRequestContext
                from azure.ai.agentserver.core._request_context import set_request_context

                token = set_request_context(FoundryAgentRequestContext(session_id=session_id))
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
            if token is not None:
                from azure.ai.agentserver.core._request_context import reset_request_context

                collected.append(router_context.take_model_calls())
                reset_request_context(token)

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

    def test_each_model_call_of_a_hosted_request_is_collected_with_its_model_and_counts_only(self):
        # #986: the hosted reply names the agent, so the runtime collects each routed call's model and tokens.
        for stream in (False, True):
            with self.subTest(stream=stream):
                collected = []
                self.run_agent("agent-session-123", stream, collected)
                self.assertEqual(collected, [[["gpt-fictional-b-2026-01-01", 100, 64, 5]]])
                self.assertIsNone(router_context.take_model_calls())

    def test_calls_without_a_hosted_session_are_still_logged_without_a_session_key(self):
        _, logs = self.run_agent(None)
        self.assertNotIn("session_key", json.loads(logs[0].split("router_turn ", 1)[1]))


class ReplyModelCallsTests(unittest.TestCase):
    """#986: each hosted reply lists its model calls in its public metadata, so the Lab can price a routed turn."""

    def call(self, model="gpt-5-mini-2025-08-07", input_tokens=1000, output_tokens=200, details=None):
        usage = {"input_tokens": input_tokens, "output_tokens": output_tokens}
        if details is not None:
            usage["input_tokens_details"] = details
        return SimpleNamespace(model=model, usage=usage)

    def test_a_call_is_its_model_and_counts_and_an_omitted_cached_count_is_zero(self):
        self.assertEqual(router_context.model_call(self.call()), ["gpt-5-mini-2025-08-07", 1000, 0, 200])
        self.assertEqual(router_context.model_call(self.call(details={})), ["gpt-5-mini-2025-08-07", 1000, 0, 200])
        self.assertEqual(router_context.model_call(self.call(details={"cached_tokens": 512})),
                         ["gpt-5-mini-2025-08-07", 1000, 512, 200])
        # Nothing else is made up: a missing model or token count, or an impossible cached count, is no record.
        for odd in (self.call(model=None), self.call(model=" "), self.call(input_tokens=None),
                    self.call(output_tokens=-1), self.call(details={"cached_tokens": 2000}),
                    self.call(details={"cached_tokens": "5"}), SimpleNamespace(model="gpt-5-mini")):
            with self.subTest(odd=odd):
                self.assertIsNone(router_context.model_call(odd))

    def test_a_call_named_only_by_the_router_takes_the_one_model_its_trace_says_answered(self):
        # #985: a hosted tool-call round reported `model-router`, so it couldn't be priced; the router's own trace
        # names the model that answered it.
        def traced(*attempts, model="model-router"):
            trace = {"model_router_details": {"mode": "balanced", "routing_trace": [{"attempts": [
                {"model": name, "result": {"status": status}} for name, status in attempts]}]}}
            # As the OpenAI SDK keeps it: an unknown response field lands in model_extra.
            return SimpleNamespace(model=model, usage={"input_tokens": 1354, "output_tokens": 161,
                                                       "input_tokens_details": {"cached_tokens": 1351}},
                                   model_extra={"model_selection_details": trace})

        for response, named in (
                (traced(("gpt-5.6-luna", 200)), "gpt-5.6-luna"),
                (traced(("gpt-5.4", 429), ("gpt-5.6-luna", "200")), "gpt-5.6-luna"),  # a failed attempt, then a pick
                (traced(("gpt-5.6-luna", 200), ("gpt-5.6-luna", 200)), "gpt-5.6-luna"),
                # Two different successful picks, no success, a router as the pick, or no trace: never guessed.
                (traced(("gpt-5.6-luna", 200), ("gpt-5.4", 200)), "model-router"),
                (traced(("gpt-5.6-luna", 500)), "model-router"),
                (traced(("gpt-5.6-luna", 200), (None, 200)), "model-router"),  # a success that names no model
                (traced(("gpt-5.6-luna", 200), (" ", 200)), "model-router"),
                (traced(("gpt-5.6-luna", 200), (None, 500)), "gpt-5.6-luna"),
                (traced(("model-router", 200)), "model-router"),
                (traced(("gpt-5.6-luna", True)), "model-router"),
                (self.call(model="model-router"), "model-router"),
                # A call that names its model keeps it, whatever the trace says.
                (traced(("gpt-5.4", 200), model="gpt-5.6-luna-2026-07-09"), "gpt-5.6-luna-2026-07-09")):
            with self.subTest(response=response):
                self.assertEqual(router_context.model_call(response)[0], named)
        self.assertEqual(router_context.model_call(traced(("gpt-5.6-luna", 200))), ["gpt-5.6-luna", 1354, 1351, 161])

    def test_the_value_lists_calls_in_order_or_totals_per_model_and_is_never_partial(self):
        calls = [["model-a", 10, 0, 1], ["model-b", 20, 5, 2], ["model-a", 30, 0, 3]]
        self.assertEqual(json.loads(router_context.model_calls_value(calls)), {"v": 1, "calls": calls})
        self.assertIsNone(router_context.model_calls_value([calls[0], None]))
        self.assertIsNone(router_context.model_calls_value([]))
        many = [["gpt-5-mini-2025-08-07", 1000, 0, 100], ["gpt-4.1-nano-2025-04-14", 900, 0, 90]] * 8
        value = router_context.model_calls_value(many)
        self.assertLessEqual(len(value), router_context.MAX_METADATA_VALUE)
        self.assertEqual(json.loads(value), {"v": 1, "models": [["gpt-5-mini-2025-08-07", 8, 8000, 0, 800],
                                                               ["gpt-4.1-nano-2025-04-14", 8, 7200, 0, 720]]})

    def test_a_finished_reply_carries_its_calls_and_the_lab_reads_them_only_when_they_add_up(self):
        import library_preview
        from azure.ai.agentserver.core import FoundryAgentRequestContext
        from azure.ai.agentserver.core._request_context import reset_request_context, set_request_context
        from azure.ai.agentserver.responses.streaming import ResponseEventStream

        self.assertTrue(router_context.install_reply_model_calls())
        self.assertTrue(router_context.install_reply_model_calls())  # idempotent
        token = set_request_context(FoundryAgentRequestContext(session_id="session-1"))
        try:
            router_context.record_model_call(self.call(model="model-router-2025-11-18", input_tokens=1800,
                                                       output_tokens=120))
            router_context.record_model_call(self.call(input_tokens=1995, output_tokens=896,
                                                       details={"cached_tokens": 1024}))
            stream = ResponseEventStream(response_id="caresp_" + "1" * 48, model="customer-support-escalation:3")
            stream.emit_created()
            stream.emit_in_progress()
            completed = stream.emit_completed()
        finally:
            reset_request_context(token)
        response = completed["response"] if isinstance(completed, dict) else completed.response
        metadata = response["metadata"]
        self.assertEqual(list(metadata), [router_context.MODEL_CALLS_KEY])
        self.assertNotIn("Secret", metadata[router_context.MODEL_CALLS_KEY])

        def reply(metadata, input_tokens=3795, output_tokens=1016, cached=1024):
            return SimpleNamespace(model="customer-support-escalation:3", metadata=metadata, model_extra={},
                                   usage={"input_tokens": input_tokens, "output_tokens": output_tokens,
                                          "input_tokens_details": {"cached_tokens": cached}})

        def read(response, **kwargs):
            return library_preview.usage_records(response, agent_name="customer-support-escalation", **kwargs)

        records = read(reply(metadata), lab_runtime=True)
        self.assertEqual([(r["reported_model"], r["input_tokens"], r["cached_tokens"], r["output_tokens"])
                          for r in records],
                         [("model-router-2025-11-18", 1800, 0, 120), ("gpt-5-mini-2025-08-07", 1995, 1024, 896)])
        # #986: token sums can't prove which models ran, so any agent the Lab didn't publish with its own runtime
        # (a Quick Check of a project agent, `experiments run` on a deployed agent) gets one record and no model.
        untrusted = read(reply(metadata))
        self.assertEqual([(r["reported_model"], r["input_tokens"], r["output_tokens"]) for r in untrusted],
                         [(None, 3795, 1016)])
        # A breakdown that doesn't add up to the reply's own usage, or is malformed, is not trusted: one record,
        # with no model, so the cost stays unknown.
        for odd in (reply(metadata, input_tokens=3796), reply({router_context.MODEL_CALLS_KEY: "{not json"}),
                    reply({router_context.MODEL_CALLS_KEY: '{"v":1,"calls":[["agent:3",3795,0,1016]]}'}),
                    reply({router_context.MODEL_CALLS_KEY: '{"v":2,"calls":[["gpt-5-mini",3795,0,1016]]}'}),
                    reply({router_context.MODEL_CALLS_KEY: '{"v":1,"calls":[["gpt-5-mini",3795,4000,1016]]}'}),
                    # Input and output add up, but the cached count doesn't, so the cheaper cached price isn't taken.
                    reply(metadata, cached=0), reply(metadata, cached=None)):
            with self.subTest(odd=(odd.metadata, odd.usage)):
                fallback = read(odd, lab_runtime=True)
                self.assertEqual(len(fallback), 1)
                self.assertIsNone(fallback[0]["reported_model"])

    def test_a_request_with_no_recorded_calls_leaves_the_reply_metadata_alone(self):
        envelope = {"metadata": {"kept": "yes"}}
        self.assertFalse(router_context.add_model_calls(envelope, None))
        self.assertFalse(router_context.add_model_calls(envelope, [None]))
        self.assertEqual(envelope, {"metadata": {"kept": "yes"}})
        full = {"metadata": {f"k{index}": "v" for index in range(router_context.MAX_METADATA_KEYS)}}
        self.assertFalse(router_context.add_model_calls(full, [["gpt-5-mini", 1, 0, 1]]))

    def test_an_incoming_breakdown_is_always_replaced_or_removed_never_passed_through(self):
        # #986: a caller's own request metadata must never reach the Lab as this runtime's breakdown.
        forged = '{"v":1,"calls":[["gpt-4.1-nano",3795,3795,1016]]}'
        for calls in (None, [], [None]):
            with self.subTest(calls=calls):
                envelope = {"metadata": {"kept": "yes", router_context.MODEL_CALLS_KEY: forged}}
                self.assertFalse(router_context.add_model_calls(envelope, calls))
                self.assertEqual(envelope, {"metadata": {"kept": "yes"}})
        envelope = {"metadata": {router_context.MODEL_CALLS_KEY: forged}}
        self.assertTrue(router_context.add_model_calls(envelope, [["gpt-5-mini", 1, 0, 1]]))
        self.assertEqual(json.loads(envelope["metadata"][router_context.MODEL_CALLS_KEY])["calls"],
                         [["gpt-5-mini", 1, 0, 1]])
        full = {"metadata": {**{f"k{index}": "v" for index in range(router_context.MAX_METADATA_KEYS - 1)},
                             router_context.MODEL_CALLS_KEY: forged}}
        router_context.add_model_calls(full, None)
        self.assertNotIn(router_context.MODEL_CALLS_KEY, full["metadata"])

        from azure.ai.agentserver.core import FoundryAgentRequestContext
        from azure.ai.agentserver.core._request_context import reset_request_context, set_request_context
        from azure.ai.agentserver.responses.streaming import ResponseEventStream

        router_context.install_reply_model_calls()
        for emit in ("emit_completed", "emit_incomplete", "emit_failed"):
            with self.subTest(emit=emit):
                token = set_request_context(FoundryAgentRequestContext(session_id="session-forged-" + emit))
                try:
                    stream = ResponseEventStream(response_id="caresp_" + "2" * 48, model="agent:1")
                    stream.response["metadata"] = {"kept": "yes", router_context.MODEL_CALLS_KEY: forged}
                    stream.emit_created()
                    stream.emit_in_progress()
                    final = getattr(stream, emit)()
                finally:
                    reset_request_context(token)
                response = final["response"] if isinstance(final, dict) else final.response
                self.assertNotIn(router_context.MODEL_CALLS_KEY, response.get("metadata") or {})


if __name__ == "__main__":
    unittest.main()
