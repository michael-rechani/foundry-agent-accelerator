import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from azure.core.async_paging import AsyncItemPaged
from azure.core.exceptions import ClientAuthenticationError, HttpResponseError, ServiceRequestError
from openai import AsyncOpenAI

from evaluation_capabilities import assess_foundry_version
from foundry_gateway import FoundryGateway
from foundry_reference import FoundryDiscoveryError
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


    async def test_pinned_reference_is_serialized_without_storage_or_model_override(self):
        requests = []

        def respond(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={
                "id": "resp-example", "status": "incomplete", "model": "gpt-4.1-mini",
                "incomplete_details": {"reason": "max_output_tokens"},
                "output": [{"id": "msg-example", "type": "message", "role": "assistant", "status": "incomplete",
                            "content": [{"type": "output_text", "text": "Example answer", "annotations": []}]}],
                "usage": {"input_tokens": 200, "output_tokens": 20, "total_tokens": 220},
            })

        async with AsyncOpenAI(api_key="fake", base_url="https://example.invalid/openai/v1",
                               http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond))) as client:
            self.project.get_openai_client.return_value = client
            status, text, usage, reason = await self.gateway.quick_check_agent(
                "travel", "2", "Example question?", max_output_tokens=4096)
        self.assertEqual((status, reason, text, usage["reported_model"]),
                         ("incomplete", "max_output_tokens", "Example answer", "gpt-4.1-mini"))
        self.assertEqual(requests, [{
            "input": "Example question?", "store": False, "max_output_tokens": 4096,
            "agent_reference": {"type": "agent_reference", "name": "travel", "version": "2"},
        }])


class CapabilityProfileTests(unittest.TestCase):
    def test_prompt_version_without_tools_labels_every_evidence_type(self):
        profile = assess_foundry_version({"kind": "prompt", "model": "gpt-4.1-mini", "uses_tools": False}, priced=True)
        self.assertTrue(profile["runnable"])
        self.assertIsNone(profile["blocker"])
        statuses = {item["id"]: item["status"] for item in profile["evidence"]}
        self.assertEqual(statuses, {
            "answers": "available", "replyTime": "available", "firstToken": "unavailable", "tokens": "available",
            "cost": "estimated", "toolCalls": "notApplicable", "safety": "available", "traces": "unavailable",
            "evaluators": "unavailable"})
        self.assertIn("not a judgment of correctness", profile["evidence"][0]["detail"])
        for item in profile["evidence"]:
            if item["status"] == "unavailable":
                self.assertTrue(item["next"], item["id"])

    def test_targets_that_cannot_run_explain_why_and_promise_no_evidence(self):
        for version, phrase in (
            ({"kind": "hosted", "model": "gpt-4.1", "uses_tools": False}, "hosted agents"),
            ({"kind": "unsupported", "model": "gpt-4.1"}, "doesn't recognize"),
            ({"kind": "prompt", "model": None}, "doesn't name the model"),
            ({"kind": "prompt", "model": "unlisted"}, "no list price for unlisted"),
        ):
            with self.subTest(phrase=phrase):
                profile = assess_foundry_version(version, priced=False)
                self.assertEqual((profile["runnable"], profile["evidence"]), (False, []))
                self.assertIn(phrase, profile["blocker"]["reason"])
                self.assertTrue(profile["blocker"]["next"])
