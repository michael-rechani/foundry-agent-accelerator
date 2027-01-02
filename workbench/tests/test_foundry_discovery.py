import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
from azure.core.async_paging import AsyncItemPaged
from azure.core.exceptions import ClientAuthenticationError, HttpResponseError, ServiceRequestError
from openai import AsyncOpenAI

from benchmark_core import quick_check
from evaluation_capabilities import assess_foundry_version
from foundry_gateway import FoundryGateway
from foundry_reference import FoundryDiscoveryError, HostedVersionUnverified
from log_capture import CapturedLabLogs


def pages(*batches):
    async def next_page(token):
        return int(token or 0)

    async def unpack(index):
        async def items():
            for item in batches[index]:
                yield item

        return str(index + 1) if index + 1 < len(batches) else None, items()

    return AsyncItemPaged(next_page, unpack)


def version(number, kind="prompt", **fields):
    return {"version": number, "definition": {"kind": kind, **fields}}


class FoundryDiscoveryTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.gateway = FoundryGateway(SimpleNamespace(timeout=5))
        self.project = Mock()
        self.gateway._project = self.project

    async def test_empty_list_is_cached_and_expires(self):
        self.project.agents.list.side_effect = [pages([]), pages([])]
        with patch("foundry_gateway.time", SimpleNamespace(monotonic=Mock(return_value=100))) as clock:
            self.assertEqual(await self.gateway.list_project_agents(), [])
            clock.monotonic.return_value = 159
            self.assertEqual(await self.gateway.list_project_agents(), [])
            self.assertEqual(self.project.agents.list.call_count, 1)
            clock.monotonic.return_value = 160
            self.assertEqual(await self.gateway.list_project_agents(), [])
            self.assertEqual(self.project.agents.list.call_count, 2)

    async def test_paged_agents_and_versions_expose_only_safe_metadata(self):
        self.project.agents.list.return_value = pages(
            [{"name": "travel", "versions": {"latest": version("3", model="gpt-4.1-mini")}}],
            [{"name": "hosted", "versions": {"latest": version("1", "hosted", environment_variables={"secret": "x"})}}],
        )
        self.project.agents.list_versions.return_value = pages(
            [version("3", model="gpt-4.1-mini", instructions="private instructions")],
            [version("2", model="gpt-4.1", tools=[{"kind": "mcp"}])],
        )
        self.assertEqual(await self.gateway.list_project_agents(), [
            {"name": "hosted", "latestVersion": "1", "kind": "hosted"},
            {"name": "travel", "latestVersion": "3", "kind": "prompt"},
        ])
        self.assertEqual(await self.gateway.list_agent_versions("travel"), [
            {"version": "3", "kind": "prompt", "model": "gpt-4.1-mini", "uses_tools": False},
            {"version": "2", "kind": "prompt", "model": "gpt-4.1", "uses_tools": True},
        ])
        self.project.agents.list_versions.assert_called_once_with(
            agent_name="travel", include_drafts=False, logging_enable=False)
        # Question drafting asks for a prompt version's instructions; they are cached apart from the safe listing.
        self.project.agents.list_versions.return_value = pages(
            [version("3", model="gpt-4.1-mini", instructions="private instructions")],
        )
        self.assertEqual([item.get("instructions") for item in
                          await self.gateway.list_agent_versions("travel", with_instructions=True)],
                         ["private instructions"])
        self.assertNotIn("instructions", (await self.gateway.list_agent_versions("travel"))[0])

    async def test_permission_failure_is_classified_redacted_and_not_cached(self):
        forbidden = HttpResponseError("sensitive upstream response")
        forbidden.status_code = 403
        self.project.agents.list.side_effect = [forbidden, pages([])]
        with self.assertLogs("uvicorn.error") as logs:
            with self.assertRaisesRegex(FoundryDiscoveryError, "^foundry_permission_missing$"):
                await self.gateway.list_project_agents()
        self.assertNotIn("sensitive upstream response", str(logs.output))
        self.assertEqual(await self.gateway.list_project_agents(), [])

    async def test_failures_name_their_cause(self):
        def failed(status):
            problem = HttpResponseError("upstream")
            problem.status_code = status
            return problem

        def identity_failed(status):
            problem = ClientAuthenticationError("managed identity endpoint")
            problem.status_code = status
            return problem

        cases = [
            (failed(401), "", "foundry_identity_unavailable"),
            (ClientAuthenticationError("no managed identity"), "", "foundry_identity_unavailable"),
            (identity_failed(400), "", "foundry_identity_unavailable"),
            (identity_failed(404), "travel", "foundry_identity_unavailable"),
            (ServiceRequestError("name not resolved"), "", "foundry_network_unreachable"),
            (TimeoutError(), "", "foundry_network_unreachable"),
            (failed(404), "travel", "foundry_agent_missing"),
            (failed(404), "", "foundry_discovery_unavailable"),
            (failed(500), "", "foundry_discovery_unavailable"),
        ]
        for problem, agent, code in cases:
            with self.subTest(code=code, problem=type(problem).__name__, agent=agent):
                self.gateway._agent_discovery.clear()
                self.project.agents.list.side_effect = [problem]
                self.project.agents.list_versions.side_effect = [problem]
                with self.assertLogs("uvicorn.error"), self.assertRaisesRegex(FoundryDiscoveryError, f"^{code}$"):
                    await (self.gateway.list_agent_versions(agent) if agent else self.gateway.list_project_agents())

    def test_project_name_comes_from_the_endpoint(self):
        gateway = FoundryGateway(SimpleNamespace(endpoint="https://example.services.ai.azure.com/api/projects/lab/"))
        self.assertEqual(gateway.project_name, "lab")

    async def test_hosted_versions_read_only_the_model_setting_and_the_served_version(self):
        self.project.agents.list_versions.return_value = pages([
            {**version("2", "hosted", environment_variables={"FOUNDRY_MODEL_NAME": "gpt-4.1-mini", "SECRET": "x"}),
             "metadata": {"source_sha256": "a" * 64, "note": "x"}},
            {**version("1", "hosted", environment_variables={"OTHER": "y"}), "metadata": {"source_sha256": "x"}},
        ])
        self.project.agents.get = AsyncMock(return_value={"agent_endpoint": {"version_selector": {
            "version_selection_rules": [{"agent_version": "2", "traffic_percentage": 100}]}}})
        listed = await self.gateway.list_agent_versions("travel")
        # Of the metadata, only a digest-shaped runtime hash is kept (quick_check.runs_lab_runtime).
        self.assertEqual(listed, [
            {"version": "2", "kind": "hosted", "model": "gpt-4.1-mini", "uses_tools": False, "runtime_digest": "a" * 64,
             "endpoint_version": "2"},
            {"version": "1", "kind": "hosted", "model": None, "uses_tools": False, "runtime_digest": None,
             "endpoint_version": "2"},
        ])
        self.assertNotIn("x", json.dumps(listed))
        self.project.agents.get.return_value = {"agent_endpoint": {"version_selector": {"version_selection_rules": [
            {"agent_version": "1", "traffic_percentage": 50}, {"agent_version": "2", "traffic_percentage": 50}]}}}
        self.assertIsNone(await self.gateway.hosted_endpoint_version("travel"))

    def hosted_session(self, pinned="2", status="active"):
        self.project.agents.create_session = AsyncMock(return_value={
            "agent_session_id": "session-1", "status": status, "version_indicator": {"agent_version": pinned}})
        self.project.agents.delete_session = AsyncMock()

    async def test_linked_hosted_chat_never_warms_reuses_or_streams_an_unverified_session(self):
        agent = {"agent": "travel@2", "foundry_target": "foundry:travel@2", "agent_kind": "hosted",
                 "model": "gpt-4.1-mini", "include_in_auto_route": False}
        self.hosted_session()
        self.project.agents.list_versions.side_effect = lambda **_: pages([version("2", "hosted", model=agent["model"])])
        self.project.agents.get = AsyncMock(return_value={"versions": {"latest": {"version": "2"}}})
        client = self.project.get_openai_client.return_value
        response = SimpleNamespace(status="completed", output_text="Verified", model=agent["model"],
                                   output=[], incomplete_details=None, model_extra={"agent_session_id": "session-1"})
        client.responses.create = AsyncMock(return_value=response)
        events = AsyncMock()
        history = [{"role": "user", "content": "Travel to Berlin?"}, {"role": "assistant", "content": "When?"},
                   {"role": "user", "content": "In April."}]
        self.assertEqual(self.gateway.warm_session(agent, "thread"), "skipped")
        reply = await self.gateway.review(agent, history, thread="thread", on_event=events)
        self.assertEqual(reply, ("completed", "Verified", []))
        self.assertIn("Travel to Berlin?", client.responses.create.await_args.kwargs["input"])
        self.assertIn("In April.", client.responses.create.await_args.kwargs["input"])
        self.assertEqual(client.responses.create.await_args.kwargs["extra_body"], {"agent_session_id": "session-1"})
        self.project.agents.delete_session.assert_awaited_once_with("travel", "session-1")
        events.assert_awaited_once_with({"type": "delta", "text": "Verified"})
        events.reset_mock()
        response.model_extra = {}
        with self.assertRaises(HostedVersionUnverified):
            await self.gateway.review(agent, history, thread="thread", on_event=events)
        events.assert_not_awaited()
        self.assertEqual(self.project.agents.delete_session.await_count, 2)
        self.assertFalse(self.gateway._sessions)
        self.project.agents.get.return_value = {"versions": {"latest": {"version": "3"}}}
        with self.assertRaisesRegex(FoundryDiscoveryError, "foundry_version_unrouted"):
            await self.gateway.review(agent, "Next", thread="thread")
        self.assertEqual(self.project.agents.create_session.await_count, 2)

    async def test_linked_prompt_chat_pins_every_turn_and_does_not_follow_latest_or_cached_discovery(self):
        agent = {"agent": "travel@2", "foundry_target": "foundry:travel@2", "agent_kind": "prompt",
                 "model": "gpt-4.1-mini", "include_in_auto_route": True}
        previous, latest = (version(number, model=agent["model"]) for number in ("2", "3"))
        self.project.agents.list_versions.side_effect = [pages([previous]), pages([latest, previous]), pages([latest])]
        await self.gateway.list_agent_versions("travel")
        history = [{"role": "user", "content": "Trip?"}, {"role": "assistant", "content": "When?"},
                   {"role": "user", "content": "Today"}]

        async def reply():
            yield SimpleNamespace(type="response.output_text.delta", delta="OK")
            yield SimpleNamespace(type="response.completed", response=SimpleNamespace(
                status="completed", output_text="OK", model="gpt-4.1-mini", output=[], incomplete_details=None,
                usage={"input_tokens": 30, "output_tokens": 10, "total_tokens": 40}))

        client = self.project.get_openai_client.return_value
        client.responses.create = AsyncMock(return_value=reply())
        events, usage = AsyncMock(), []
        result = await self.gateway.review(agent, history, thread="thread", usage=usage, on_event=events)
        self.assertEqual(result, ("completed", "OK", []))
        events.assert_awaited_once_with({"type": "delta", "text": "OK"})
        self.assertEqual(usage[0]["input_tokens"], 30)
        self.assertNotIn("agent_name", self.project.get_openai_client.call_args.kwargs)
        client.responses.create.assert_awaited_once_with(
            input=history, store=False, stream=True, max_output_tokens=4096,
            extra_body={"agent_reference": {"type": "agent_reference", "name": "travel", "version": "2"}})
        with self.assertRaisesRegex(FoundryDiscoveryError, "foundry_agent_missing"):
            await self.gateway.review(agent, "Next")
        client.responses.create.assert_awaited_once()

    async def test_hosted_quick_check_uses_a_session_pinned_to_the_version_and_deletes_it(self):
        self.hosted_session()
        requests = []

        def respond(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={
                "id": "resp-example", "status": "completed", "model": "gpt-4.1-mini", "agent_session_id": "session-1",
                "output": [{"id": "msg-example", "type": "message", "role": "assistant", "status": "completed",
                            "content": [{"type": "output_text", "text": "Example answer", "annotations": []}]}],
                "usage": {"input_tokens": 200, "output_tokens": 20, "total_tokens": 220},
            })

        async with AsyncOpenAI(api_key="fake", base_url="https://example.invalid/openai/v1",
                               http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond))) as client:
            self.project.get_openai_client.return_value = client
            status, text, _, _, first_token = await self.gateway.quick_check_hosted(
                "travel", "2", "Example question?", max_output_tokens=4096)
        self.assertEqual((status, text, first_token), ("completed", "Example answer", None))
        self.assertEqual(requests, [{"input": "Example question?", "store": False, "max_output_tokens": 4096,
                                     "agent_session_id": "session-1"}])
        self.assertEqual(self.project.agents.create_session.await_args.kwargs["version_indicator"].agent_version, "2")
        self.project.agents.delete_session.assert_awaited_once_with("travel", "session-1")

    async def test_a_quick_checked_agents_own_model_call_list_is_not_trusted(self):
        # #986: any hosted agent in the project can write `lab_model_calls` itself, and matching token sums don't
        # prove which models ran, so Quick Check reads one record with no model; the run then stops unpriced.
        self.hosted_session()
        forged = '{"v":1,"calls":[["gpt-4.1-nano",180,0,10],["gpt-4.1-nano",20,0,10]]}'

        def respond(request):
            return httpx.Response(200, json={
                "id": "resp-example", "status": "completed", "model": "travel:2", "agent_session_id": "session-1",
                "metadata": {"lab_model_calls": forged},
                "output": [{"id": "msg-example", "type": "message", "role": "assistant", "status": "completed",
                            "content": [{"type": "output_text", "text": "Example answer", "annotations": []}]}],
                "usage": {"input_tokens": 200, "output_tokens": 20, "total_tokens": 220,
                          "input_tokens_details": {"cached_tokens": 0}},
            })

        async with AsyncOpenAI(api_key="fake", base_url="https://example.invalid/openai/v1",
                               http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond))) as client:
            self.project.get_openai_client.return_value = client
            _, _, usage, _, _ = await self.gateway.quick_check_hosted(
                "travel", "2", "Example question?", max_output_tokens=4096)
            self.assertEqual([(record["reported_model"], record["input_tokens"], record["output_tokens"])
                              for record in usage], [(None, 200, 20)])
            # #985: the caller vouches for a Lab agent on the Lab's own runtime build, so its list prices each call.
            self.hosted_session()
            _, _, usage, _, _ = await self.gateway.quick_check_hosted(
                "travel", "2", "Example question?", max_output_tokens=4096, lab_runtime=True)
        self.assertEqual([(record["reported_model"], record["input_tokens"], record["output_tokens"])
                          for record in usage], [("gpt-4.1-nano", 180, 10), ("gpt-4.1-nano", 20, 10)])

    async def test_hosted_reply_must_name_its_pinned_session_and_strays_are_deleted(self):
        for echoed, deleted in ((None, ["session-1"]), ("session-2", ["session-1", "session-2"])):
            with self.subTest(echoed=echoed):
                self.hosted_session()
                reply = {
                    "id": "resp-example", "status": "completed", "model": "gpt-4.1-mini",
                    "output": [{"id": "msg-example", "type": "message", "role": "assistant", "status": "completed",
                                "content": [{"type": "output_text", "text": "Example answer", "annotations": []}]}],
                    "usage": {"input_tokens": 200, "output_tokens": 20, "total_tokens": 220},
                    **({"agent_session_id": echoed} if echoed else {}),
                }
                transport = httpx.MockTransport(lambda request, reply=reply: httpx.Response(200, json=reply))
                async with AsyncOpenAI(api_key="fake", base_url="https://example.invalid/openai/v1",
                                       http_client=httpx.AsyncClient(transport=transport)) as client:
                    self.project.get_openai_client.return_value = client
                    with self.assertRaises(HostedVersionUnverified):
                        await self.gateway.quick_check_hosted(
                            "travel", "2", "Example question?", max_output_tokens=4096)
                self.assertEqual([call.args for call in self.project.agents.delete_session.await_args_list],
                                 [("travel", session) for session in deleted])

    async def test_a_session_created_after_its_question_was_interrupted_is_still_deleted(self):
        async def slow_create(name, *, version_indicator):
            await asyncio.sleep(0.05)
            return {"agent_session_id": "session-1", "status": "active",
                    "version_indicator": {"agent_version": version_indicator.agent_version}}

        with self.subTest("timed out while creating"):
            self.hosted_session()
            self.project.agents.create_session = slow_create
            with self.assertRaises(TimeoutError):
                async with asyncio.timeout(0.01):
                    await self.gateway.quick_check_hosted("travel", "2", "Example question?", max_output_tokens=4096)
            self.project.agents.delete_session.assert_awaited_once_with("travel", "session-1")
            self.project.get_openai_client.assert_not_called()
        with self.subTest("stopped again while waiting for the session"):
            self.hosted_session()
            self.project.agents.create_session = slow_create
            asking = asyncio.create_task(
                self.gateway.quick_check_hosted("travel", "2", "Example question?", max_output_tokens=4096))
            await asyncio.sleep(0.01)
            asking.cancel()
            await asyncio.sleep(0)
            asking.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asking
            await asyncio.sleep(0.1)
            self.project.agents.delete_session.assert_awaited_once_with("travel", "session-1")

    async def test_hosted_quick_check_refuses_a_session_pinned_elsewhere(self):
        for pinned, status in (("1", "active"), ("2", "failed")):
            with self.subTest(pinned=pinned, status=status):
                self.hosted_session(pinned, status)
                self.project.get_openai_client.reset_mock()
                with self.assertRaises(HostedVersionUnverified):
                    await self.gateway.quick_check_hosted("travel", "2", "Example question?", max_output_tokens=4096)
                self.project.get_openai_client.assert_not_called()
                self.project.agents.delete_session.assert_awaited_once_with("travel", "session-1")

    async def test_streamed_hosted_replies_are_timed_and_still_must_name_their_session(self):
        # #949: only with quick_check.HOSTED_STREAMING on. The final streamed Response carries the session echo.
        def final(echo):
            return {"id": "resp-example", "object": "response", "created_at": 0, "status": "completed",
                    "model": "gpt-4.1-mini", "parallel_tool_calls": False, "tool_choice": "auto", "tools": [],
                    "output": [{"id": "msg-example", "type": "message", "role": "assistant", "status": "completed",
                                "content": [{"type": "output_text", "text": "Example answer", "annotations": []}]}],
                    "usage": {"input_tokens": 200, "output_tokens": 20, "total_tokens": 220},
                    **({"agent_session_id": echo} if echo else {})}

        for echo in ("session-1", None):
            with self.subTest(echo=echo):
                self.hosted_session()
                requests = []
                events = [{"type": "response.output_text.delta", "sequence_number": 0, "item_id": "msg-example",
                           "output_index": 0, "content_index": 0, "delta": "Example", "logprobs": []},
                          {"type": "response.completed", "sequence_number": 1, "response": final(echo)}]

                def respond(request, events=events, requests=requests):
                    requests.append(json.loads(request.content))
                    body = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)
                    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

                async with AsyncOpenAI(api_key="fake", base_url="https://example.invalid/openai/v1",
                                       http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond))) as client:
                    self.project.get_openai_client.return_value = client
                    with patch.object(quick_check, "HOSTED_STREAMING", True):
                        asking = self.gateway.quick_check_hosted("travel", "2", "Example question?",
                                                                 max_output_tokens=4096)
                        if echo:
                            status, text, _, _, first_token = await asking
                            self.assertEqual((status, text), ("completed", "Example answer"))
                            self.assertIsInstance(first_token, float)
                        else:
                            with self.assertRaises(HostedVersionUnverified):
                                await asking
                self.assertEqual(requests, [{"input": "Example question?", "store": False, "max_output_tokens": 4096,
                                             "stream": True, "agent_session_id": "session-1"}])
                self.project.agents.delete_session.assert_awaited_once_with("travel", "session-1")

    async def test_pinned_reference_is_serialized_without_storage_or_model_override(self):
        requests = []
        final = {
            "id": "resp-example", "object": "response", "created_at": 0, "status": "incomplete",
            "model": "gpt-4.1-mini", "incomplete_details": {"reason": "max_output_tokens"},
            "output": [{"id": "msg-example", "type": "message", "role": "assistant", "status": "incomplete",
                        "content": [{"type": "output_text", "text": "Example answer", "annotations": []}]}],
            "usage": {"input_tokens": 200, "output_tokens": 20, "total_tokens": 220},
            "parallel_tool_calls": False, "tool_choice": "auto", "tools": [],
        }
        events = [
            {"type": "response.created", "sequence_number": 0, "response": {**final, "status": "in_progress"}},
            {"type": "response.output_text.delta", "sequence_number": 1, "item_id": "msg-example",
             "output_index": 0, "content_index": 0, "delta": "Example", "logprobs": []},
            {"type": "response.incomplete", "sequence_number": 2, "response": final},
        ]

        def respond(request):
            requests.append(json.loads(request.content))
            body = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)
            return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

        async with AsyncOpenAI(api_key="fake", base_url="https://example.invalid/openai/v1",
                               http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond))) as client:
            self.project.get_openai_client.return_value = client
            status, text, usage, reason, first_token = await self.gateway.quick_check_agent(
                "travel", "2", "Example question?", max_output_tokens=4096)
        self.assertEqual((status, reason, text, [record["reported_model"] for record in usage]),
                         ("incomplete", "max_output_tokens", "Example answer", ["gpt-4.1-mini"]))
        self.assertIsInstance(first_token, float)
        self.assertGreaterEqual(first_token, 0.0)
        self.assertEqual(requests, [{
            "input": "Example question?", "store": False, "max_output_tokens": 4096, "stream": True,
            "agent_reference": {"type": "agent_reference", "name": "travel", "version": "2"},
        }])


class CapabilityProfileTests(unittest.TestCase):
    def test_hosted_time_to_first_token_is_offered_only_when_hosted_replies_stream(self):
        version = {"version": "2", "kind": "hosted", "model": "gpt-4.1-mini", "uses_tools": False,
                   "endpoint_version": "2"}
        for streamed, status in ((False, "unavailable"), (True, "available")):
            with self.subTest(streamed=streamed), patch.object(quick_check, "HOSTED_STREAMING", streamed):
                first = next(item for item in assess_foundry_version(version, priced=True)["evidence"]
                             if item["id"] == "firstToken")
                self.assertEqual(first["status"], status)
                if streamed:
                    self.assertIn("once the session is ready", first["detail"])

    def test_prompt_version_without_tools_labels_every_evidence_type(self):
        profile = assess_foundry_version({"kind": "prompt", "model": "gpt-4.1-mini", "uses_tools": False}, priced=True)
        self.assertTrue(profile["runnable"])
        self.assertIsNone(profile["blocker"])
        statuses = {item["id"]: item["status"] for item in profile["evidence"]}
        self.assertEqual(statuses, {
            "answers": "available", "replyTime": "available", "firstToken": "available", "tokens": "available",
            "cost": "estimated", "toolCalls": "notApplicable", "safety": "available", "traces": "unavailable",
            "evaluators": "unavailable"})
        self.assertIn("not a judgment of correctness", profile["evidence"][0]["detail"])
        for item in profile["evidence"]:
            if item["status"] == "unavailable":
                self.assertTrue(item["next"], item["id"])

    def test_hosted_version_served_alone_is_runnable_with_honest_cost_labels(self):
        profile = assess_foundry_version(
            {"kind": "hosted", "version": "4", "endpoint_version": "4", "model": "gpt-4.1-mini", "uses_tools": False},
            priced=True)
        self.assertTrue(profile["runnable"])
        items = {item["id"]: item for item in profile["evidence"]}
        self.assertEqual((items["version"]["status"], items["toolCalls"]["status"], items["cost"]["status"]),
                         ("available", "unavailable", "estimated"))
        self.assertIn("Container compute", items["cost"]["detail"])
        self.assertIn("pinned", items["version"]["detail"])

    def test_targets_that_cannot_run_explain_why_and_promise_no_evidence(self):
        for version, phrase in (
            ({"kind": "hosted", "version": "1", "endpoint_version": "2", "model": "gpt-4.1"}, "serves version 2"),
            ({"kind": "hosted", "version": "1", "endpoint_version": None, "model": "gpt-4.1"}, "splits traffic"),
            ({"kind": "hosted", "version": "1", "endpoint_version": "1", "model": None}, "doesn't name the model"),
            ({"kind": "unsupported", "model": "gpt-4.1"}, "doesn't recognize"),
            ({"kind": "prompt", "model": None}, "doesn't name the model"),
            ({"kind": "prompt", "model": "unlisted"}, "no list price for unlisted"),
        ):
            with self.subTest(phrase=phrase):
                profile = assess_foundry_version(version, priced=False)
                self.assertEqual((profile["runnable"], profile["evidence"]), (False, []))
                self.assertIn(phrase, profile["blocker"]["reason"])
                self.assertTrue(profile["blocker"]["next"])
