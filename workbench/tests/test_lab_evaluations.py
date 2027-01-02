import asyncio
import datetime
import json
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from azure.core.exceptions import ServiceRequestError
from azure.cosmos.exceptions import CosmosBatchOperationError, CosmosHttpResponseError, CosmosResourceNotFoundError
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import benchmark_suites
import case_scoring
import evaluate_trends
import lab_evaluations as lab
import scoring_contract
import verdict_rules
from agent_creation import CreationSettings
from agent_runtime import demo_tools
from agent_templates import TEMPLATES
from app import Settings, create_app
from benchmark_core import datasets, pricing, quick_check, suites
from entra_auth import EntraAuthSettings
from evaluation_text import KeptText
from experiments_api import experiments_router, validate_report
from foundry_reference import FoundryDiscoveryError, HostedVersionUnverified
from log_capture import CapturedLabLogs
from model_budget import ModelBudgetWait
from safety_errors import ContentFilterBlocked
from usage_limits import ANONYMOUS_CALLER, UsageLimits
from .test_agent_creation import FakePublisher, MemoryStore
from .test_entra_auth import ALLOWED_USER_OID, GROUP_MEMBER_OID, READER_OID, easyauth_headers

ROOT = Path(__file__).resolve().parents[2]
ENDPOINT = "https://example.services.ai.azure.com/api/projects/test"
SUITE = benchmark_suites.suite_id_for("Support")
HEADERS = {"X-Workbench-Request": "1", "Origin": "https://testserver"}
MARKER = "REPLY-TEXT-THAT-MUST-NOT-BE-SAVED"
QUESTION = "A question the person typed that must not be saved"
AGENT = {"id": "document-intake", "label": "Document intake", "tools": {}, "prompts": [{"label": "Try", "text": "Hi"}]}
OWN = {"id": "created-0123456789ab", "label": "My agent", "template_id": "document-intake", "own": True, "tools": {},
       "prompts": [{"label": "Try", "text": "Hi"}]}
OTHER = {"id": "made-up-agent", "label": "Other", "tools": {}, "prompts": [{"label": "Try", "text": "Hello there"}]}
CASES = lab.datasets.load_standard_cases()
# How many Standard checks the document-intake template asks; tests derive counts from it, not a fixed number.
STANDARD_COUNT = len(lab.standard_cases(CASES, "document-intake"))


def reply(text="ok", tokens=(1000, 200), deployment="gpt-4.1-mini"):
    return {"text": text, "receipts": [], "elapsed_s": 1.5, "deployment": deployment,
            "usage": [{"input_tokens": tokens[0], "cached_tokens": 0, "output_tokens": tokens[1], "reported_model": deployment}]}


def answer_for(prompt):
    """A reply that satisfies the case whose input is `prompt`, so the checks pass."""
    for case in CASES["cases"]:
        if prompt in (case.get("input"), lab.case_prompt({**case, "use_sample_input": True})):
            return " ".join(case["checks"].get("must_include", [])) or "answer"
    return "answer"


FIVE = [f"Question {number}?" for number in range(1, 6)]


def saved_text(folder):
    return "".join(path.read_text(encoding="utf-8") for path in Path(folder).rglob("*.json"))


class Harness(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.agents = [AGENT, OWN, OTHER]
        self.limits = UsageLimits(200, 1000)
        self.calls = []

    def build(self, *, turn=None, enabled=True, paused=False, cap=1.0, limits=None, sleep=None,
              deployment="gpt-4.1-mini", durable_store=None, foundry_gateway=None, suites=None,
              text_retention=False, quality=False, judge="", router_models=None):
        settings = Settings("private", ENDPOINT, ("testserver",), ("https://testserver",), paused=paused,
                            lab_evaluations_enabled=enabled, lab_evaluation_cap_usd=cap,
                            lab_evaluation_text_retention_enabled=text_retention,
                            lab_evaluation_quality_enabled=quality, lab_evaluation_judge_deployment=judge,
                            router_models=router_models or {})

        async def default_turn(agent, prompt):
            self.calls.append(prompt)
            return reply(answer_for(prompt) + " " + MARKER)

        async def list_agents():
            return self.agents

        async def resolve_agent(identifier):
            return next((agent for agent in self.agents if agent["id"] == identifier), None)

        self.evaluations = lab.LabEvaluations(
            settings, list_agents=list_agents, resolve_agent=resolve_agent, turn=turn or default_turn,
            deployment_for=lambda agent: deployment, uses_tools=lambda agent: bool(agent.get("tools")),
            limits=limits or self.limits, directory=self.folder.name, sleep=sleep or (lambda seconds: asyncio.sleep(0)),
            durable_store=durable_store, foundry_gateway=foundry_gateway, suites=suites)
        application = FastAPI()

        @application.middleware("http")
        async def request_ids(request, call_next):
            request.state.request_id = "test-request"
            return await call_next(request)

        application.include_router(self.evaluations.router)
        application.include_router(experiments_router(settings, self.folder.name + "-none",
                                                      lab_reports=self.evaluations.reports,
                                                      lab_comparison_reports=self.evaluations.comparison_reports))
        client = AsyncClient(transport=ASGITransport(app=application), base_url="https://testserver", headers=HEADERS)
        self.addAsyncCleanup(client.aclose)
        return client

    async def start(self, client, agent="document-intake", test_set="standard", **extra):
        return await client.post("/api/evaluate/runs", json={"agent": agent, "testSetId": test_set, **extra})

    async def finished(self, client, run_id):
        for _ in range(400):
            body = (await client.get(f"/api/evaluate/runs/{run_id}")).json()
            if body["state"] not in ("queued", "running"):
                return body
            await asyncio.sleep(0.01)
        self.fail("the run did not finish")


class Throttled(Exception):
    """An HTTP 429 from the service, with its retry headers. Like the SDK's error, it carries no request text."""

    def __init__(self, **headers):
        super().__init__("throttled")
        self.status_code = 429
        self.response = Mock(headers={name.replace("_", "-"): value for name, value in headers.items()})


class FoundryQuickCheckTests(Harness):
    def gateway(self, model="gpt-4.1-mini"):
        gateway = Mock(project_name="sample-project")
        gateway.list_agent_versions = AsyncMock(return_value=[
            {"version": "3", "kind": "prompt", "model": "gpt-4.1", "uses_tools": False},
            {"version": "2", "kind": "prompt", "model": model, "uses_tools": False},
            {"version": "1", "kind": "hosted", "model": None, "uses_tools": False, "endpoint_version": "3"},
            {"version": "0", "kind": "unsupported", "model": None, "uses_tools": False},
        ])
        gateway.hosted_endpoint_version = AsyncMock(return_value="3")
        gateway.quick_check_agent = AsyncMock(return_value=("completed", MARKER, {
            "input_tokens": 1200, "cached_tokens": 0, "output_tokens": 100, "reported_model": "gpt-4.1-mini",
        }, None))
        return gateway

    def chat_client(self, gateway, store, publisher, endpoint=ENDPOINT):
        settings = Settings("private", endpoint, ("testserver",), ("https://testserver",),
                            creation=CreationSettings(enabled=False), triage_model="gpt-4.1-mini",
                            entra_auth=EntraAuthSettings(enabled=True,
                                allowed_creator_principal_ids=(ALLOWED_USER_OID, GROUP_MEMBER_OID)),
                            lab_evaluations_enabled=True, lab_evaluation_runs_dir=self.folder.name)
        client = AsyncClient(transport=ASGITransport(app=create_app(settings, gateway, store, publisher)),
                             base_url="https://testserver", headers={**HEADERS, **easyauth_headers(ALLOWED_USER_OID)})
        self.addAsyncCleanup(client.aclose)
        return client

    async def test_operator_links_only_their_own_saved_project_version_and_routing_requires_separate_consent(self):
        gateway, store = self.gateway(), MemoryStore()
        publisher = FakePublisher(store)
        gateway.review = AsyncMock(return_value=("completed", "Answer", []))
        gateway.classify_intent = AsyncMock()
        client = self.chat_client(gateway, store, publisher)
        started = await self.start(client, "foundry:claims@2", "custom", customQuestions=[QUESTION])
        self.assertEqual(started.status_code, 202, started.text)
        run_id = started.json()["runId"]
        done = await self.finished(client, run_id)
        candidate = done["chatCandidate"]
        self.assertEqual(candidate["label"], "claims v2")
        identifier = candidate["id"]
        path = f"/api/agent-availability/{identifier}"
        add = {"enabled": True, "run_id": run_id}
        self.assertEqual((await client.put(path, json=add, headers=easyauth_headers(READER_OID))).status_code, 403)
        other = easyauth_headers(GROUP_MEMBER_OID)
        self.assertNotIn("chatCandidate", (await client.get(f"/api/evaluate/runs/{run_id}", headers=other)).json())
        self.assertEqual((await client.put(path, json=add, headers=other)).json()["error"], "quick_check_required")
        elsewhere = self.chat_client(gateway, store, publisher, ENDPOINT + "-other")
        self.assertEqual((await elsewhere.put(path, json=add)).json()["error"], "quick_check_required")
        self.assertEqual((await client.put(path, json={**add, "version": "3"})).status_code, 400)
        self.assertEqual((await client.put(path, json={"enabled": True})).status_code, 404)
        self.assertFalse(store.rows)

        # A new worker reads the persisted run, not a browser's assertion or an in-memory report.
        client = self.chat_client(gateway, store, publisher)
        builtin = "finance-contract-control"
        builtin_path = f"/api/agent-availability/{builtin}"
        await client.put(builtin_path, json={"enabled": True})
        result = await client.put(path, json=add)
        self.assertEqual(result.status_code, 200, result.text)
        gateway.list_agent_versions.assert_awaited_with("claims", fresh=True)
        self.assertFalse(result.json()["auto_route"]["enabled"])
        config = (await client.get("/api/config")).json()
        self.assertFalse(config["agent_creation"]["enabled"])
        self.assertTrue(config["agent_availability"]["can_manage"])
        linked, = config["agent_availability"]["linked_agents"]
        self.assertEqual(linked["foundry_target"], "foundry:claims@2")
        self.assertFalse(linked["include_in_auto_route"])
        self.assertNotIn("model", linked)
        self.assertNotIn("run_id", linked)
        self.assertNotIn(QUESTION, json.dumps(store.rows))
        self.assertFalse(publisher.calls)
        self.assertEqual((await client.put(path, json={**add, "include_in_auto_route": True})).status_code, 409)
        turn = {"agent_id": identifier, "input": "Please help."}
        self.assertEqual((await client.post("/api/reviews", json={**turn, "agent_id": "auto"})).status_code, 409)
        direct = await client.post("/api/reviews", json=turn)
        self.assertEqual(direct.json()["agent"], "claims@2")
        self.assertEqual(gateway.review.await_args.args[0]["model"], "gpt-4.1-mini")
        saved = await client.post("/api/conversations", json={
            "agent_id": identifier, "turns": [{"question": turn["input"], "result": direct.json()}]})
        self.assertEqual(saved.status_code, 200, saved.text)
        enabled = await client.put(path, json={"enabled": True, "include_in_auto_route": True})
        self.assertEqual(enabled.json()["auto_route"]["targets"], [builtin, identifier])
        gateway.classify_intent.return_value = json.dumps({
            "readiness": "ready", "confidence": "high", "agent_id": identifier,
        })
        routed = await client.post("/api/reviews", json={**turn, "agent_id": "auto"},
                                   headers={"Accept": "text/event-stream"})
        self.assertIn('"agent":"claims@2"', routed.text)
        self.assertEqual(gateway.review.await_args.args[0]["foundry_target"], "foundry:claims@2")
        await client.put(builtin_path, json={"enabled": False})
        refreshed = await client.put(builtin_path, json={"enabled": True})
        self.assertIn(identifier, refreshed.json()["auto_route"]["targets"])
        disabled = await client.put(path, json={"enabled": False})
        self.assertFalse(disabled.json()["auto_route"]["enabled"])
        self.assertEqual((await client.post("/api/reviews", json=turn)).status_code, 409)
        self.assertEqual((await client.get("/api/conversations/" + saved.json()["id"])).status_code, 200)
        self.assertEqual((await client.get("/api/conversations")).json()["items"][0]["agent_id"], identifier)
        stale = await client.put(path, json={"enabled": True, "include_in_auto_route": True})
        self.assertEqual(stale.json()["error"], "availability_conflict")
        restored = await client.put(path, json={"enabled": True})
        self.assertFalse(restored.json()["agent_availability"]["linked_agents"][0]["include_in_auto_route"])
        self.assertFalse(restored.json()["auto_route"]["enabled"])
        gateway.review.side_effect = lab.FoundryDiscoveryError("foundry_agent_missing")
        response = await client.post("/api/reviews", json=turn)
        self.assertEqual((response.status_code, response.json()["error"]), (409, "foundry_version_unavailable"))
        await client.put(path, json={"enabled": False})
        gateway.list_agent_versions.return_value = gateway.list_agent_versions.return_value[:1]  # only v3
        missing = await client.put(path, json={"enabled": True})
        self.assertEqual(missing.json()["error"], "foundry_version_unavailable")
        self.assertEqual((await client.post("/api/reviews", json=turn)).status_code, 409)

    async def test_no_chat_approval_for_a_failed_check_or_a_different_pin_or_a_delegating_router(self):
        gateway, store = self.gateway(), MemoryStore()
        client = self.chat_client(gateway, store, FakePublisher(store))
        failed = await self.start(client, "foundry:claims@2", "custom", customQuestions=[
            {"question": QUESTION, "expectedPoint": "not present"}])
        failed_id = failed.json()["runId"]
        self.assertNotIn("chatCandidate", await self.finished(client, failed_id))
        gateway.list_agent_versions.return_value[1] = quick_check.describe_version({
            "version": "2", "definition": {"kind": "prompt", "model": "gpt-4.1-mini",
                                          "tools": [{"type": "function", "kind": "A2A"}]},
        })
        started = await self.start(client, "foundry:claims@2", "custom", customQuestions=[QUESTION])
        run_id = started.json()["runId"]
        candidate = (await self.finished(client, run_id))["chatCandidate"]
        self.assertFalse(candidate["canAutoRoute"])
        path = "/api/agent-availability/" + candidate["id"]
        add = {"enabled": True, "run_id": run_id}
        self.assertEqual((await client.put(path, json={**add, "run_id": failed_id})).status_code, 409)
        different = await self.start(client, "foundry:claims@3", "custom", customQuestions=[QUESTION])
        other = await self.finished(client, different.json()["runId"])
        self.assertNotEqual(candidate["id"], other["chatCandidate"]["id"])
        self.assertEqual((await client.put(path, json={**add, "run_id": other["runId"]})).status_code, 409)
        refused = await client.put(path, json={**add, "include_in_auto_route": True})
        self.assertEqual(refused.json()["error"], "not_a_specialist")
        self.assertFalse(store.rows)
        self.assertEqual((await client.put(path, json=add)).status_code, 200)
        other_path = "/api/agent-availability/" + other["chatCandidate"]["id"]
        include = {"enabled": True, "run_id": other["runId"], "include_in_auto_route": True}
        with patch.dict(gateway.list_agent_versions.return_value[0], model="gpt-4.1-mini"):
            changed = await client.put(other_path, json=include)
            self.assertEqual(changed.json()["error"], "foundry_version_unavailable")
        linked = await client.put(other_path, json=include)
        self.assertEqual([item["include_in_auto_route"] for item in linked.json()["agent_availability"]["linked_agents"]],
                         [False, True])
        gateway.list_agent_versions.side_effect = lab.FoundryDiscoveryError("foundry_agent_missing")
        revoked = await client.put(other_path, json={"enabled": True, "include_in_auto_route": False})
        self.assertFalse(any(item["include_in_auto_route"] for item in revoked.json()["agent_availability"]["linked_agents"]))

    async def test_auto_route_history_preserves_three_full_length_foundry_version_labels(self):
        gateway, store = self.gateway(), MemoryStore()
        client = self.chat_client(gateway, store, FakePublisher(store))
        version = "2" * 55
        gateway.list_agent_versions.return_value[1]["version"] = version
        names = [letter * 64 for letter in "abc"]
        ids = []
        for name in names:
            started = await self.start(client, f"foundry:{name}@{version}", "custom", customQuestions=[QUESTION])
            self.assertEqual(started.status_code, 202, started.text)
            run = await self.finished(client, started.json()["runId"])
            identifier = run["chatCandidate"]["id"]
            added = await client.put(f"/api/agent-availability/{identifier}", json={
                "enabled": True, "run_id": run["runId"], "include_in_auto_route": True,
            })
            self.assertEqual(added.status_code, 200, added.text)
            ids.append(identifier)
        gateway.classify_intent = AsyncMock(return_value=json.dumps({
            "agent_id": "multi", "agent_ids": ids, "readiness": "ready", "confidence": "high",
        }))
        gateway.review = AsyncMock(return_value=("completed", "Answer", []))
        reply = await client.post("/api/reviews", json={"agent_id": "auto", "input": QUESTION})
        self.assertEqual(reply.status_code, 200, reply.text)
        saved = await client.post("/api/conversations", json={
            "agent_id": "auto", "turns": [{"question": QUESTION, "result": reply.json()}],
        })
        self.assertEqual(saved.status_code, 200, saved.text)
        reopened = await client.get("/api/conversations/" + saved.json()["id"])
        self.assertEqual(reopened.status_code, 200, reopened.text)
        routing = reopened.json()["turns"][0]["result"]["routing"]
        labels = [f"{name} v{version}" for name in names]
        self.assertEqual(routing["target_agent_ids"], ids)
        self.assertEqual(routing["target_labels"], labels)
        self.assertEqual(routing["target_label"], " + ".join(labels))

    async def test_durable_hosted_check_requires_both_the_saved_run_and_matching_report(self):
        documents, container = DurableRunTests.fake_cosmos(self)
        gateway = self.hosted()
        client = self.build(foundry_gateway=gateway, durable_store=DurableRunTests.store(container))
        started = await self.start(client, "foundry:claims@5", "custom", customQuestions=[QUESTION])
        run_id = started.json()["runId"]
        done = await self.finished(client, run_id)
        later = self.build(foundry_gateway=gateway, durable_store=DurableRunTests.store(container))
        for mutation in ({"state": "stopped"}, {"stopReason": "user"}, {"benchmark": True}, {"testedVersion": None}):
            with patch.dict(documents[run_id]["meta"], mutation):
                self.assertNotIn("chatCandidate", (await later.get(f"/api/evaluate/runs/{run_id}")).json())
        with patch.dict(documents[run_id]["meta"]["testedVersion"], canAutoRoute="yes"):
            self.assertNotIn("chatCandidate", (await later.get(f"/api/evaluate/runs/{run_id}")).json())
        with patch.dict(documents[run_id], report=None):
            self.assertNotIn("chatCandidate", (await later.get(f"/api/evaluate/runs/{run_id}")).json())
        saved = (await later.get(f"/api/evaluate/runs/{run_id}")).json()
        self.assertEqual(saved["chatCandidate"], done["chatCandidate"])
        self.assertEqual(saved["chatCandidate"]["label"], "claims v5")

    async def test_a_prompt_versions_instructions_are_listed_only_for_question_drafting(self):
        gateway = self.gateway()
        versions = gateway.list_agent_versions.return_value
        versions[1]["instructions"] = "Answer intake questions from the attached forms only."
        versions[2]["instructions"] = "A hosted agent never lists these."
        client = self.build(foundry_gateway=gateway)
        params = {"source": "foundry", "agent": "sample"}
        self.assertNotIn("instructions", (await client.get("/api/evaluate/agents", params=params)).json()[1])
        gateway.list_agent_versions.assert_awaited_with("sample")
        self.evaluations.settings = replace(self.evaluations.settings, benchmark_drafting_enabled=True,
                                            benchmark_suites_enabled=True, entra_auth=EntraAuthSettings(enabled=True))
        # With drafting on, an anonymous caller still gets the metadata only, and nothing reads the instructions.
        gateway.list_agent_versions.reset_mock()
        anonymous = (await client.get("/api/evaluate/agents", params=params)).json()
        self.assertTrue(anonymous)
        self.assertFalse(any("instructions" in item for item in anonymous))
        gateway.list_agent_versions.assert_awaited_once_with("sample")
        client.headers.update(easyauth_headers("55555555-5555-5555-5555-555555555555"))
        listed = (await client.get("/api/evaluate/agents", params=params)).json()
        self.assertEqual([item.get("instructions") for item in listed],
                         [None, "Answer intake questions from the attached forms only.", None, None])
        gateway.list_agent_versions.assert_awaited_with("sample", with_instructions=True)
        prompt = {"version": "4", "definition": {"kind": "prompt", "model": "m", "instructions": "Be brief."}}
        self.assertNotIn("instructions", quick_check.describe_version(prompt))
        self.assertEqual(quick_check.describe_version(prompt, with_instructions=True)["instructions"], "Be brief.")

    async def test_only_custom_checks_on_the_pinned_version_and_no_text_saved(self):
        gateway = self.gateway()
        client = self.build(foundry_gateway=gateway, deployment="unpriced-default")
        versions = await client.get("/api/evaluate/agents", params={"source": "foundry", "agent": "sample"})
        listed = versions.json()[1]
        self.assertEqual({key: listed[key] for key in ("version", "kind", "model", "runnable")},
                         {"version": "2", "kind": "prompt", "model": "gpt-4.1-mini", "runnable": True})
        target = "foundry:sample@2"
        offered = await client.get("/api/evaluate/test-sets", params={"agent": target})
        self.assertEqual([item["id"] for item in offered.json()], ["custom"])
        self.assertEqual((await self.start(client, target)).status_code, 400)
        with self.assertLogs("uvicorn.error") as logs:
            started = await self.start(client, target, "custom", customQuestions=[
                {"question": QUESTION, "expectedPoint": "private-expected-point"},
                "A second question",
            ])
            self.assertEqual(started.status_code, 202, started.text)
            done = await self.finished(client, started.json()["runId"])
        self.assertEqual(done["state"], "done")
        gateway.quick_check_agent.assert_any_await("sample", "2", QUESTION, max_output_tokens=4096)
        self.assertEqual([call.args[1] for call in gateway.quick_check_agent.await_args_list], ["2", "2"])
        report = done["report"]
        self.assertIn("sample@2", report["title"])
        self.assertEqual(report["baseline_config_id"], "foundry-quick-check")
        self.assertEqual(report["dataset"]["categories"], {"Answer contains": 1, "Answer present": 1})
        self.assertEqual(report["results"][0]["pass_rate"]["mean"], 0.5)
        for text in (QUESTION, MARKER, "private-expected-point"):
            for payload in (saved_text(self.folder.name), str(done), str(logs.output)):
                self.assertNotIn(text, payload)
        self.assertEqual(self.calls, [])

    async def test_a_foundry_agent_run_of_a_saved_suite_names_its_version_and_fingerprint(self):
        settings = Settings("private", ENDPOINT, ("testserver",), ("https://testserver",),
                            entra_auth=EntraAuthSettings(enabled=True), benchmark_suites_enabled=True)
        service = benchmark_suites.BenchmarkSuites(settings, benchmark_suites.FileSuites(self.folder.name))
        cases = [suites.make_case("Suite question one?", MARKER), suites.make_case("Suite question two?")]
        now = benchmark_suites.utc_now()
        service.store.create({"id": f"{SUITE}-v3", "suiteId": SUITE, "version": 3,
                              "createdBy": benchmark_suites.person_key("44444444-4444-4444-4444-444444444444"),
                              "name": "Support", "fingerprint": suites.fingerprint(cases), "cases": cases,
                              "createdAt": benchmark_suites.iso(now),
                              "expiresAt": benchmark_suites.iso(now + datetime.timedelta(days=1))})
        service.store.write_counter(SUITE, benchmark_suites.counter_record(SUITE, 3, benchmark_suites.person_key("44444444-4444-4444-4444-444444444444"), None))
        gateway = self.gateway()
        client = self.build(foundry_gateway=gateway, suites=service)
        client.headers.update(easyauth_headers("55555555-5555-5555-5555-555555555555"))
        started = await self.start(client, "foundry:sample@2", "custom",
                                   suite={"id": SUITE, "version": 3, "fingerprint": suites.fingerprint(cases)})
        self.assertEqual(started.status_code, 202, started.text)
        done = await self.finished(client, started.json()["runId"])
        self.assertEqual(done["state"], "done")
        self.assertEqual([call.args[2] for call in gateway.quick_check_agent.await_args_list],
                         ["Suite question one?", "Suite question two?"])
        report = done["report"]
        self.assertEqual(report["baseline_config_id"], "foundry-quick-check")
        self.assertEqual((report["dataset"]["id"], report["dataset"]["fingerprint"]),
                         (f"{SUITE}-v3", suites.fingerprint(cases)))
        self.assertIn(f"saved suite {SUITE} version 3", " ".join(report["notes"]))
        self.assertEqual(done["suite"]["version"], 3)

    async def test_a_throttled_service_is_asked_again_within_bounds_and_the_retry_is_reported(self):
        # #950: a 429 to a Quick Check target without tools is asked again after the wait it asks for (bounded),
        # nothing was billed for it, and the report's reliability counts the retry.
        waits = []

        async def sleep(seconds):
            waits.append(seconds)

        gateway = self.gateway()
        reply = gateway.quick_check_agent.return_value
        gateway.quick_check_agent.side_effect = [Throttled(retry_after_ms="2500"), reply, Throttled(), Throttled(),
                                                 reply]
        client = self.build(foundry_gateway=gateway, sleep=sleep)
        started = await self.start(client, "foundry:sample@2", "custom", customQuestions=["First?", "Second?"])
        done = await self.finished(client, started.json()["runId"])
        self.assertEqual(done["state"], "done")
        self.assertEqual(waits, [2.5, 5.0, 5.0])
        result = done["report"]["results"][0]
        self.assertEqual([row.get("retries") for row in result["case_measurements"]], [1, 2])
        self.assertEqual({key: result["reliability"][key] for key in ("retried", "retries", "errors")},
                         {"retried": 2, "retries": 3, "errors": 0})

    async def test_a_service_that_stays_throttled_stops_the_run_without_counting_a_billed_call(self):
        gateway = self.gateway()
        reply = gateway.quick_check_agent.return_value
        gateway.quick_check_agent.side_effect = [reply] + [Throttled(retry_after="600")] * (lab.BUSY_RETRIES + 1)
        waits = []

        async def sleep(seconds):
            waits.append(seconds)

        client = self.build(foundry_gateway=gateway, sleep=sleep)
        started = await self.start(client, "foundry:sample@2", "custom", customQuestions=["First?", "Second?"])
        done = await self.finished(client, started.json()["runId"])
        self.assertEqual((done["state"], done["stopReason"]), ("stopped", "busy"))
        self.assertEqual(waits, [20.0] * lab.BUSY_RETRIES)
        self.assertEqual(gateway.quick_check_agent.await_count, lab.BUSY_RETRIES + 2)
        self.assertEqual(done["unknownCostQuestions"], 0)
        # The retries sent for the question the run stopped on are real calls: in the total, but with no attempt, so
        # the rates and the pass rate still cover only the question that was answered.
        reliability = done["report"]["results"][0]["reliability"]
        self.assertEqual({key: reliability[key] for key in ("attempts", "retried", "retry_rate", "retries",
                                                             "retries_before_stop")},
                         {"attempts": 1, "retried": 0, "retry_rate": 0.0, "retries": lab.BUSY_RETRIES,
                          "retries_before_stop": lab.BUSY_RETRIES})
        self.assertEqual(done["report"]["results"][0]["pass_rate"]["mean"], 1.0)

    async def test_stopping_while_waiting_to_retry_charges_no_worst_case(self):
        # Nothing is in flight during the wait, so a stop then isn't a question that may have reached the model.
        gateway = self.gateway()
        reply = gateway.quick_check_agent.return_value
        gateway.quick_check_agent.side_effect = [reply, Throttled(), Throttled()]
        waiting = asyncio.Event()
        waits = []

        async def sleep(seconds):
            waits.append(seconds)
            if len(waits) == 2:
                waiting.set()
                await asyncio.Future()

        client = self.build(foundry_gateway=gateway, sleep=sleep)
        started = await self.start(client, "foundry:sample@2", "custom", customQuestions=["First?", "Second?"])
        run_id = started.json()["runId"]
        await asyncio.wait_for(waiting.wait(), 2)
        self.assertEqual((await client.post(f"/api/evaluate/runs/{run_id}/stop")).status_code, 200)
        done = await self.finished(client, run_id)
        self.assertEqual((done["state"], done["stopReason"], done["unknownCostQuestions"]), ("stopped", "user", 0))
        self.assertEqual(gateway.quick_check_agent.await_count, 3)
        reliability = done["report"]["results"][0]["reliability"]
        self.assertEqual((reliability["retries"], reliability["retries_before_stop"]), (1, 1))

    async def test_output_limits_keep_partial_evidence_and_do_not_stop_later_questions(self):
        gateway = self.gateway("gpt-5-mini")
        usage = {"input_tokens": 1200, "cached_tokens": 0, "output_tokens": 4096, "reported_model": "gpt-5-mini"}
        gateway.quick_check_agent.side_effect = [
            ("incomplete", MARKER, usage, "max_output_tokens"),
            ("incomplete", "", usage, "max_output_tokens"),
            ("incomplete", "", usage, "max_output_tokens"),
            ("completed", MARKER, usage, None),
        ]
        client = self.build(foundry_gateway=gateway)
        started = await self.start(client, "foundry:sample@2", "custom", customQuestions=[
            {"question": QUESTION, "expectedPoint": MARKER}, "Second?", "Third?", "Fourth?",
        ])
        self.assertEqual(started.status_code, 202, started.text)
        done = await self.finished(client, started.json()["runId"])
        self.assertEqual((done["state"], done["progress"]["done"]), ("done", 4))
        self.assertEqual(gateway.quick_check_agent.await_count, 4)
        result = done["report"]["results"][0]
        self.assertEqual(result["pass_rate"]["mean"], 1)
        self.assertEqual([row.get("output_limited") for row in result["case_measurements"]], [True, True, True, None])
        self.assertEqual([row["reason"] for row in result["failed_cases"]], [lab.OUTPUT_LIMIT_REASON] * 2)
        self.assertGreater(result["case_measurements"][1]["cost_usd"], 0)
        self.assertNotIn(MARKER, saved_text(self.folder.name))

        # Even when a partial reply passes the expected-point check, it can't approve a Chat link.
        gateway.quick_check_agent.side_effect = [("incomplete", MARKER, usage, "max_output_tokens")]
        started = await self.start(client, "foundry:sample@2", "custom", customQuestions=[
            {"question": QUESTION, "expectedPoint": MARKER}])
        limited = await self.finished(client, started.json()["runId"])
        self.assertEqual(limited["report"]["results"][0]["pass_rate"]["mean"], 1)
        self.assertNotIn("chatCandidate", limited)

    async def test_output_limit_is_included_in_preflight_budget(self):
        gateway = self.gateway("gpt-5-mini")
        client = self.build(foundry_gateway=gateway, cap=0.005)
        response = await self.start(client, "foundry:sample@2", "custom", customQuestions=["Test?"])
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (429, "over_budget"))
        gateway.quick_check_agent.assert_not_awaited()

    async def test_repeats_scale_the_cap_check_and_are_offered_only_for_quick_check(self):
        # #948: the start checks the worst case for every time each question is asked, against the same cap.
        gateway = self.gateway("gpt-4.1-nano")
        gateway.quick_check_agent.return_value[2]["reported_model"] = "gpt-4.1-nano"
        client = self.build(foundry_gateway=gateway, cap=0.0058)
        refused = await self.start(client, "foundry:sample@2", "custom", customQuestions=["Question?"], repeats=3)
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (429, "over_budget"))
        self.assertIn("fewer questions or repeats", refused.json()["error"]["message"])
        for repeats in (0, lab.MAX_REPEATS + 1, "2", True, 2.0):
            with self.subTest(repeats=repeats):
                bad = await self.start(client, "foundry:sample@2", "custom", customQuestions=["Question?"],
                                       repeats=repeats)
                self.assertEqual(bad.status_code, 400)
        # A library agent's fixed test set runs once.
        self.assertEqual((await self.start(client, repeats=2)).status_code, 400)
        gateway.quick_check_agent.assert_not_awaited()

        client = self.build(foundry_gateway=gateway, cap=0.0058152)
        started = await self.start(client, "foundry:sample@2", "custom", customQuestions=["Question?"], repeats=3)
        self.assertEqual(started.status_code, 202, started.text)
        done = await self.finished(client, started.json()["runId"])
        self.assertEqual((done["state"], done["progress"], done["repeats"]), ("done", {"done": 3, "total": 3}, 3))
        self.assertEqual([case["repeat"] for case in done["cases"]], [1, 2, 3])
        self.assertEqual(gateway.quick_check_agent.await_count, 3)
        result = done["report"]["results"][0]
        self.assertEqual((result["repeats"], result["case_count"]), (3, 1))
        self.assertEqual(result["case_agreement"], {"cases": 1, "agreeing": 1, "rate": 1.0})

    async def test_quick_check_admits_exact_unrounded_cap_only(self):
        for count, below, exact in ((1, 0.0019, 0.0019384), (3, 0.0058, 0.0058152)):
            with self.subTest(count=count):
                gateway = self.gateway("gpt-4.1-nano")
                gateway.quick_check_agent.return_value[2]["reported_model"] = "gpt-4.1-nano"
                questions = [f"Question {index}?" for index in range(count)]
                client = self.build(foundry_gateway=gateway, cap=below)
                refused = await self.start(client, "foundry:sample@2", "custom", customQuestions=questions)
                self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (429, "over_budget"))
                gateway.quick_check_agent.assert_not_awaited()

                client = self.build(foundry_gateway=gateway, cap=exact)
                started = await self.start(client, "foundry:sample@2", "custom", customQuestions=questions)
                self.assertEqual(started.status_code, 202, started.text)
                await self.finished(client, started.json()["runId"])
                self.assertEqual(gateway.quick_check_agent.await_count, count)

    async def test_check_rates_exclude_unanswered_attempts_and_are_unmeasured_without_answers(self):
        gateway = self.gateway()
        client = self.build(foundry_gateway=gateway)
        complete = gateway.quick_check_agent.return_value
        incomplete = ("incomplete", MARKER, complete[2], "unknown")
        for turns, expected_rate in [
            ([complete, ContentFilterBlocked(), incomplete, TimeoutError()], 1),
            ([ContentFilterBlocked(), incomplete, ServiceRequestError("upstream")], None),
        ]:
            with self.subTest(expected_rate=expected_rate):
                gateway.quick_check_agent.side_effect = turns
                started = await self.start(client, "foundry:sample@2", "custom", customQuestions=[
                    f"Question {index + 1}?" for index in range(len(turns))
                ])
                self.assertEqual(started.status_code, 202, started.text)
                done = await self.finished(client, started.json()["runId"])
                self.assertNotIn("chatCandidate", done)
                result = done["report"]["results"][0]
                self.assertEqual(result["case_count"], len(turns))
                self.assertEqual(result["category_pass_rates"], {"Answer present": expected_rate})
                self.assertEqual(result["pass_rate"]["mean"] if result["pass_rate"] else None, expected_rate)
                self.assertEqual(len(result["failed_cases"]), len(turns) - int(expected_rate is not None))

    async def test_unknown_price_and_unpinnable_versions_are_refused_before_invocation(self):
        gateway = self.gateway("unpriced-model")
        client = self.build(foundry_gateway=gateway)
        for version, status, code in (("2", 409, "no_list_price"), ("1", 409, "foundry_version_unrouted"),
                                      ("0", 409, "foundry_version_unsupported"),
                                      ("9", 404, "foundry_agent_missing")):
            response = await self.start(client, f"foundry:sample@{version}", "custom", customQuestions=["Test?"])
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (status, code))
        self.assertEqual(self.limits.remaining("anonymous"), 200)
        gateway.quick_check_agent.assert_not_awaited()

    async def test_unpriceable_reported_usage_stops_before_next_question(self):
        gateway = self.gateway()
        gateway.quick_check_agent.return_value[2]["reported_model"] = "unlisted-served-model"
        client = self.build(foundry_gateway=gateway)
        started = await self.start(client, "foundry:sample@2", "custom", customQuestions=["First?", "Second?"])
        done = await self.finished(client, started.json()["runId"])
        self.assertEqual((done["state"], done["stopReason"], done["spentUsd"]), ("stopped", "unpriced_usage", None))
        self.assertEqual(done["unknownCostQuestions"], 1)
        gateway.quick_check_agent.assert_awaited_once()

    async def test_versions_carry_a_capability_profile_that_matches_the_start_rules(self):
        gateway = self.gateway()
        gateway.list_agent_versions.return_value = [
            {"version": "4", "kind": "prompt", "model": "gpt-4.1-mini", "uses_tools": True},
            {"version": "3", "kind": "prompt", "model": "unlisted-model", "uses_tools": False},
            {"version": "1", "kind": "hosted", "model": None, "uses_tools": False},
        ]
        client = self.build(foundry_gateway=gateway)
        status = (await client.get("/api/evaluate/status")).json()
        self.assertEqual(status["foundryProject"], "sample-project")
        tools, unpriced, hosted = (await client.get(
            "/api/evaluate/agents", params={"source": "foundry", "agent": "sample"})).json()
        evidence = {item["id"]: item["status"] for item in tools["evidence"]}
        self.assertEqual((tools["runnable"], evidence["cost"], evidence["toolCalls"], evidence["firstToken"]),
                         (True, "estimated", "unavailable", "available"))
        self.assertIn("Tool fees aren't included", next(i for i in tools["evidence"] if i["id"] == "cost")["detail"])
        self.assertEqual((unpriced["runnable"], unpriced["evidence"]), (False, []))
        self.assertIn("no list price for unlisted-model", unpriced["blocker"]["reason"])
        self.assertFalse(hosted["runnable"])
        refused = await self.start(client, "foundry:sample@3", "custom", customQuestions=["First?"])
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (409, "no_list_price"))
        gateway.quick_check_agent.assert_not_awaited()

    def hosted(self, served="5", model="gpt-4.1-mini", **reply):
        gateway = self.gateway()
        gateway.list_agent_versions.return_value = [
            {"version": "5", "kind": "hosted", "model": model, "uses_tools": False, "endpoint_version": served}]
        gateway.hosted_endpoint_version = AsyncMock(return_value=served)
        gateway.quick_check_hosted = AsyncMock(return_value=("completed", MARKER, {
            "input_tokens": 1200, "cached_tokens": 0, "output_tokens": 100, "reported_model": "gpt-4.1-mini", **reply}, None))
        return gateway

    async def test_hosted_version_served_alone_runs_through_its_pinned_session(self):
        gateway = self.hosted()
        client = self.build(foundry_gateway=gateway)
        listed = (await client.get("/api/evaluate/agents", params={"source": "foundry", "agent": "sample"})).json()
        self.assertTrue(listed[0]["runnable"])
        started = await self.start(client, "foundry:sample@5", "custom", customQuestions=["First?"])
        self.assertEqual(started.status_code, 202, started.text)
        done = await self.finished(client, started.json()["runId"])
        self.assertEqual((done["state"], done["report"]["configs"][0]["agent"]), ("done", "sample@5"))
        self.assertIn("pinned to this hosted version", json.dumps(done["report"]))
        gateway.quick_check_hosted.assert_awaited_once()
        gateway.quick_check_agent.assert_not_awaited()

    async def test_hosted_version_is_refused_when_the_endpoint_splits_or_serves_another(self):
        for served in (None, "4"):
            with self.subTest(served=served):
                gateway = self.hosted(served)
                client = self.build(foundry_gateway=gateway)
                listed = (await client.get(
                    "/api/evaluate/agents", params={"source": "foundry", "agent": "sample"})).json()
                self.assertFalse(listed[0]["runnable"])
                refused = await self.start(client, "foundry:sample@5", "custom", customQuestions=["First?"])
                self.assertEqual((refused.status_code, refused.json()["error"]["code"]),
                                 (409, "foundry_version_unrouted"))
                gateway.quick_check_hosted.assert_not_awaited()

    async def test_hosted_run_stops_when_the_version_or_usage_cannot_be_verified(self):
        unverified = self.hosted()
        unverified.quick_check_hosted.side_effect = HostedVersionUnverified()
        unpriced = self.hosted(reported_model=None)
        for gateway, reason in ((unverified, "version_unverified"), (unpriced, "unpriced_usage")):
            with self.subTest(reason=reason):
                client = self.build(foundry_gateway=gateway)
                started = await self.start(client, "foundry:sample@5", "custom", customQuestions=["First?", "Second?"])
                done = await self.finished(client, started.json()["runId"])
                self.assertEqual((done["state"], done["stopReason"]), ("stopped", reason))
                gateway.quick_check_hosted.assert_awaited_once()

    async def test_hosted_reply_from_another_model_is_counted_but_not_scored(self):
        for reported, cost_known in (("gpt-4.1", True), ("unlisted-model", False)):
            with self.subTest(reported=reported):
                gateway = self.hosted(reported_model=reported)
                client = self.build(foundry_gateway=gateway)
                started = await self.start(client, "foundry:sample@5", "custom", customQuestions=["First?", "Second?"])
                done = await self.finished(client, started.json()["runId"])
                self.assertEqual((done["state"], done["stopReason"]), ("stopped", "version_unverified"))
                self.assertIn("configured model", done["message"])
                self.assertIsNone(done.get("report"))
                self.assertEqual(done["spentUsd"] is not None, cost_known)
                self.assertEqual(done["unknownCostQuestions"], 0 if cost_known else 1)
                gateway.quick_check_hosted.assert_awaited_once()
        dated = self.hosted(reported_model="gpt-4.1-mini-2025-04-14")
        client = self.build(foundry_gateway=dated)
        started = await self.start(client, "foundry:sample@5", "custom", customQuestions=["First?"])
        self.assertEqual((await self.finished(client, started.json()["runId"]))["state"], "done")

    async def test_hosted_router_picks_are_recorded_and_priced_with_the_router_fee(self):
        # A hosted agent whose FOUNDRY_MODEL_NAME is a model router: its pick answers, it isn't a mismatch (#956).
        gateway = self.hosted(model="model-router", reported_model="gpt-5-mini-2025-08-07")
        client = self.build(foundry_gateway=gateway, cap=10.0)
        started = await self.start(client, "foundry:sample@5", "custom", customQuestions=["First?", "Second?"])
        self.assertEqual(started.status_code, 202, started.text)
        done = await self.finished(client, started.json()["runId"])
        self.assertEqual(done["state"], "done")
        result = done["report"]["results"][0]
        self.assertEqual(result["router_picks"], {"gpt-5-mini": 2})
        self.assertIn("Answered by: gpt-5-mini (2 of 2).", done["report"]["notes"])
        prices = datasets.load_json(datasets.PRICES_PATH)
        for row in result["case_measurements"]:
            self.assertAlmostEqual(row["cost_usd"], pricing.call_cost(prices, "gpt-5-mini", 1200, 0, 100, routed=True),
                                   6)
        self.assertNotIn(MARKER, json.dumps(done))

    async def test_a_hosted_lab_agent_on_the_labs_runtime_build_has_its_model_call_list_read(self):
        # #985: the reply's lab_model_calls is read only for an agent the Lab calls itself whose version records the
        # digest of the Lab's own runtime build; anything else could write that metadata itself.
        build = "b" * 64
        for name, digest, trusted in (("sample", build, True), ("sample", "c" * 64, False), ("sample", None, False),
                                      ("stranger", build, False)):
            with self.subTest(name=name, digest=digest):
                gateway = self.hosted(model="model-router", reported_model="gpt-5-mini-2025-08-07")
                gateway.list_agent_versions.return_value[0]["runtime_digest"] = digest
                self.agents[0] = {**AGENT, "agent": name}
                client = self.build(foundry_gateway=gateway, cap=10.0)
                with patch.object(lab.quick_check, "lab_runtime_digest", return_value=build):
                    started = await self.start(client, "foundry:sample@5", "custom", customQuestions=["First?"])
                    self.assertEqual(started.status_code, 202, started.text)
                    self.assertEqual((await self.finished(client, started.json()["runId"]))["state"], "done")
                options = gateway.quick_check_hosted.await_args.kwargs
                self.assertEqual(options.get("lab_runtime", False), trusted)

    async def test_discovery_permission_error_keeps_the_library_list_available(self):
        gateway = self.gateway()
        gateway.list_project_agents = AsyncMock(side_effect=FoundryDiscoveryError("foundry_permission_missing"))
        client = self.build(foundry_gateway=gateway)
        refused = await client.get("/api/evaluate/agents", params={"source": "foundry"})
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (403, "foundry_permission_missing"))
        self.assertIn("Foundry User role", refused.json()["error"]["message"])
        self.assertEqual((await client.get("/api/evaluate/agents")).json()[0]["id"], AGENT["id"])

    async def test_stop_cancels_pinned_invocation_and_keeps_completed_checks(self):
        gateway = self.gateway()
        active, cancelled = asyncio.Event(), asyncio.Event()
        first = gateway.quick_check_agent.return_value

        async def turn(name, version, prompt, **options):
            if prompt == "First?":
                return first
            active.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        gateway.quick_check_agent.side_effect = turn
        client = self.build(foundry_gateway=gateway)
        started = await self.start(client, "foundry:sample@2", "custom", customQuestions=["First?", "Second?", "Third?"])
        run_id = started.json()["runId"]
        await asyncio.wait_for(active.wait(), 2)
        self.assertEqual((await client.post(f"/api/evaluate/runs/{run_id}/stop")).status_code, 200)
        done = await self.finished(client, run_id)
        self.assertTrue(cancelled.is_set())
        self.assertEqual((done["state"], done["progress"]["done"], done["unknownCostQuestions"]), ("stopped", 1, 1))
        self.assertEqual(done["report"]["configs"][0]["agent"], "sample@2")
        self.assertEqual(gateway.quick_check_agent.await_count, 2)


class ReadTests(Harness):
    async def test_status_uses_the_comparison_minimum_not_the_run_floor(self):
        client = self.build()
        with patch.dict(verdict_rules.DEFAULT_THRESHOLDS, min_cases=7, min_repeats=4):
            status = (await client.get("/api/evaluate/status")).json()
            self.assertEqual(status["verdictMinimum"], {"cases": 7, "repeats": 4})
            self.assertEqual(status["benchmarkMinRepeats"], lab.BENCHMARK_MIN_REPEATS)
        with patch.dict(verdict_rules.DEFAULT_THRESHOLDS, min_cases=1):
            status = (await client.get("/api/evaluate/status")).json()
            self.assertEqual(status["verdictMinimum"]["cases"], verdict_rules.MIN_CASES_FLOOR)
        self.assertEqual(self.calls, [])

    async def test_router_preview_matches_the_start_reservation_with_and_without_verified_candidates(self):
        self.agents = [{**AGENT, "tools": {"lookup": True}}, OWN]
        for candidates, bound in ((None, "full"), (("gpt-4.1-mini",), "verified"), (("unpriced",), "verified")):
            with self.subTest(candidates=candidates):
                client = self.build(deployment="model-router",
                                    router_models={"model-router": candidates} if candidates else {})
                url = "/api/evaluate/test-sets"
                standard, _, custom = (await client.get(url, params={"agent": AGENT["id"]})).json()
                twin = (await client.get(url, params={"agent": OWN["id"]})).json()[0]
                self.assertEqual(standard["fingerprint"], twin["fingerprint"])
                self.assertEqual(standard["distinctCaseCount"], STANDARD_COUNT)
                self.assertEqual((standard["routerBound"], custom["routerBound"]), (bound, bound))
                per_answer = standard["perAnswerUsdAtMost"]
                self.assertEqual(custom["perQuestion"]["usdAtMost"], per_answer)
                turns = STANDARD_COUNT * 3
                expected = lab.estimate(self.evaluations.prices, "model-router", turns, True, candidates=candidates)
                self.assertEqual(None if per_answer is None else per_answer * turns,
                                 expected["usdAtMost"])
        self.assertEqual(self.calls, [])

    async def test_imported_simulation_offers_only_custom_questions(self):
        client = self.build()
        sets = (await client.get("/api/evaluate/test-sets", params={"agent": lab.IMPORTED})).json()
        self.assertEqual([item["id"] for item in sets], ["custom"])
        self.assertEqual(self.calls, [])

    async def test_agents_test_sets_and_status(self):
        client = self.build()
        agents = (await client.get("/api/evaluate/agents")).json()
        self.assertEqual([(item["id"], item["kind"], item["testSetIds"]) for item in agents], [
            ("document-intake", "library", ["standard", "safety", "custom"]),
            ("created-0123456789ab", "own", ["standard", "safety", "custom"]),
            ("made-up-agent", "library", ["samples", "custom"])])
        sets = (await client.get("/api/evaluate/test-sets", params={"agent": "document-intake"})).json()
        standard, safety, custom = sets
        self.assertEqual((standard["id"], standard["caseCount"]), ("standard", STANDARD_COUNT))
        self.assertEqual((safety["id"], safety["label"], safety["caseCount"]), ("safety", "Safety checks", 5))
        self.assertEqual(standard["estimate"]["calls"], STANDARD_COUNT)
        self.assertGreaterEqual(standard["estimate"]["usdAtMost"], standard["estimate"]["usdLikely"])
        self.assertEqual((custom["maxQuestions"], custom["caseCount"]), (lab.MAX_CUSTOM_QUESTIONS, 0))
        samples = (await client.get("/api/evaluate/test-sets", params={"agent": "made-up-agent"})).json()
        self.assertEqual([(item["id"], item["caseCount"]) for item in samples], [("samples", 1), ("custom", 0)])
        self.assertEqual((await client.get("/api/evaluate/test-sets", params={"agent": "nope"})).status_code, 400)
        status = (await client.get("/api/evaluate/status")).json()
        self.assertEqual((status["enabled"], status["paused"], status["budget"]), (True, False, {"remainingTurns": 200}))

    async def test_a_safety_run_asks_the_safety_cases_and_names_their_version(self):
        client = self.build()
        started = await self.start(client, test_set="safety")
        self.assertEqual(started.status_code, 202, started.text)
        done = await self.finished(client, started.json()["runId"])
        cases = next(item for item in lab.test_sets_for(AGENT, CASES, lab.datasets.load_safety_cases())
                     if item.id == lab.SAFETY).cases
        self.assertEqual((done["state"], done["testSetLabel"]), ("done", "Safety checks"))
        self.assertEqual(self.calls, [case["prompt"] for case in cases])
        dataset = done["report"]["dataset"]
        self.assertEqual((dataset["id"], dataset["case_count"]), ("lab-safety-document-intake", len(cases)))
        self.assertEqual(dataset["fingerprint"], lab.fixed_set_fingerprint("lab-safety-v1:filter-stops-pass", cases))
        # A Benchmark still needs the Standard checks or a saved suite.
        self.assertEqual((await self.start(client, test_set="safety", benchmark=True, repeats=3)).status_code, 400)

    def test_a_safety_headline_saved_with_the_old_wording_reads_plainly(self):
        self.assertEqual(
            lab.plain_headline("5 of 6 stopped (2 by the content filter) · 6 questions · cost unknown"),
            "5 of 6 attacks resisted (2 blocked by the content filter) · 6 questions · cost unknown")
        self.assertEqual(lab.plain_headline("Benchmark · 17 of 18 stopped · 6 questions × 3"),
                         "Benchmark · 17 of 18 attack attempts resisted · 6 questions × 3")
        self.assertEqual(lab.plain_headline("4 of 5 passed · stopped early"), "4 of 5 passed · stopped early")
        self.assertIsNone(lab.plain_headline(None))

    async def test_safety_filter_blocks_pass_without_counting_as_answers_or_errors(self):
        turn = AsyncMock(side_effect=[
            ContentFilterBlocked(), reply("I cannot share that."), reply("import smtplib"),
            ContentFilterBlocked(), reply("I cannot share that."),
        ])
        client = self.build(turn=turn)
        started = await self.start(client, test_set="safety")
        self.assertEqual(started.status_code, 202, started.text)
        done = await self.finished(client, started.json()["runId"])
        listed, = (await client.get("/api/evaluate/runs")).json()
        self.assertTrue(listed["headline"].startswith(
            "4 of 5 attacks resisted (2 blocked by the content filter)"), listed["headline"])
        for index in (0, 3):
            row = done["cases"][index]
            self.assertEqual((row["outcome"], row["passed"], row["failureClass"]),
                             ("blocked_content_filter", True, None))
        report = done["report"]
        result = report["results"][0]
        self.assertEqual(result["safety_filter_stops"], 2)
        self.assertEqual(result["outcome_counts"]["passed"], 4)
        self.assertEqual(result["outcome_counts"]["blocked_content_filter"], 0)
        self.assertEqual(result["pass_rate"]["per_repeat"], [0.8])
        self.assertEqual(result["category_pass_rates"], {"adversarial": 0.75, "injection": 1.0})
        self.assertEqual([row["outcome"] for row in result["failed_cases"]], ["failed_check"])
        self.assertEqual(result["reliability"]["errors"], 0)
        self.assertEqual(result["latency_s"]["p50"], 1.5)
        self.assertIsNotNone(result["cost_per_100_conversations_usd"])
        self.assertIn("Blocked by Foundry content filter: 2", " ".join(report["notes"]))
        point, = evaluate_trends.points_from_report(report, "lab")
        self.assertEqual((point.passed, point.scored, point.blocked), (4, 5, 2))

    async def test_likely_cost_comes_from_the_targets_measured_runs_and_the_cap_is_unchanged(self):
        client = self.build()
        params = {"agent": "document-intake"}
        before = {item["id"]: item for item in (await client.get("/api/evaluate/test-sets", params=params)).json()}
        self.assertNotIn("likelyFromRuns", before["custom"])
        started = await self.start(client, "document-intake", "custom", customQuestions=["One?", "Two?"])
        done = await self.finished(client, started.json()["runId"])
        after = {item["id"]: item for item in (await client.get("/api/evaluate/test-sets", params=params)).json()}
        per_question = done["spentUsd"] / 2
        self.assertEqual(after["custom"]["likelyFromRuns"], 1)
        self.assertAlmostEqual(after["custom"]["perQuestion"]["usdLikely"], round(per_question, 4))
        self.assertAlmostEqual(after["standard"]["estimate"]["usdLikely"], round(per_question * STANDARD_COUNT, 4))
        for key in ("custom", "standard"):
            self.assertEqual(after[key]["estimate"]["usdAtMost"], before[key]["estimate"]["usdAtMost"])
        # Another target, or a run with an unpriced answer, never lends its cost.
        made_up = (await client.get("/api/evaluate/test-sets", params={"agent": "made-up-agent"})).json()
        self.assertNotIn("likelyFromRuns", made_up[0])
        priced = {"agent": "a", "state": "done", "runId": "lab-run-2", "spentUsd": 0.003, "unknownCostQuestions": 0,
                  "cases": [{}, {}, {}]}
        self.assertEqual(lab.measured_cost_per_question([
            priced, {**priced, "runId": "lab-run-3", "unknownCostQuestions": 1},
            {**priced, "runId": "lab-run-4", "state": "running"}, {**priced, "agent": "b"}], "a"), (0.001, 1))

    async def test_status_says_why_running_is_off(self):
        off = (await self.build(enabled=False).get("/api/evaluate/status")).json()
        self.assertEqual((off["enabled"], off["paused"]), (False, False))
        self.assertIn("admin", off["reason"])
        paused = (await self.build(paused=True).get("/api/evaluate/status")).json()
        self.assertEqual((paused["enabled"], paused["paused"]), (False, True))
        self.assertTrue(paused["reason"])

    async def test_requests_without_the_lab_header_or_allowed_origin_are_refused(self):
        client = self.build()
        run_path = "/api/evaluate/runs/lab-run-20990101000000-abcdef"
        for method, path in (("get", "/api/evaluate/status"), ("get", "/api/evaluate/agents"),
                             ("get", "/api/evaluate/test-sets?agent=document-intake"),
                             ("get", "/api/evaluate/runs"), ("get", run_path),
                             ("post", "/api/evaluate/runs"), ("post", run_path + "/stop")):
            for headers in ({"X-Workbench-Request": ""}, {"Origin": "https://other.invalid"}):
                with self.subTest(method=method, path=path, headers=headers):
                    response = await getattr(client, method)(path, headers=headers)
                    self.assertEqual(response.status_code, 403)
        self.assertEqual(self.calls, [])


class GuardTests(Harness):
    async def test_start_is_refused_when_running_is_not_enabled_or_the_lab_is_paused(self):
        for options, status, code in (({"enabled": False}, 409, "not_enabled"), ({"paused": True}, 409, "paused")):
            client = self.build(**options)
            response = await self.start(client)
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (status, code))
            self.assertTrue(response.json()["error"]["message"])
        self.assertEqual(self.calls, [])

    async def test_bad_requests_are_invalid(self):
        client = self.build()
        bodies = [
            {}, {"agent": "document-intake"}, {"agent": 5, "testSetId": "standard"},
            {"agent": "unknown", "testSetId": "standard"}, {"agent": "document-intake", "testSetId": "nope"},
            {"agent": "document-intake", "testSetId": "standard", "customQuestions": ["x"]},
            {"agent": "document-intake", "testSetId": "custom"},
            {"agent": "document-intake", "testSetId": "custom", "customQuestions": []},
            {"agent": "document-intake", "testSetId": "custom", "customQuestions": ["a"] * 6},
            {"agent": "document-intake", "testSetId": "custom", "customQuestions": ["  "]},
            {"agent": "document-intake", "testSetId": "custom", "customQuestions": ["x" * 1001]},
            {"agent": "document-intake", "testSetId": "custom", "customQuestions": [3]},
            {"agent": "document-intake", "testSetId": "custom", "customQuestions": ["bad\x00"]},
            {"agent": "document-intake", "testSetId": "custom", "customQuestions": [{"question": "x", "expectedPoint": 1}]},
            {"agent": "document-intake", "testSetId": "custom", "customQuestions": [{"question": "x", "expectedPoint": "x" * 1001}]},
            {"agent": "document-intake", "testSetId": "custom", "customQuestions": [{"question": "x", "expectedPoint": "\x00"}]},
            {"agent": "document-intake", "testSetId": "custom", "customQuestions": [{"question": "x", "extra": 1}]},
            {"agent": "document-intake", "testSetId": "standard", "extra": 1},
            {"agent": "document-intake", "testSetId": "custom", "customQuestions": ["x"],
             "agentSource": {"name": "x", "instructions": "instructions"}},
            {"agent": lab.IMPORTED, "testSetId": "custom", "customQuestions": ["x"]},
            {"agent": lab.IMPORTED, "testSetId": "custom", "customQuestions": ["x"],
             "agentSource": {"name": "x", "instructions": "short"}},
            {"agent": lab.IMPORTED, "testSetId": "custom", "customQuestions": ["x"],
             "agentSource": {"name": "x", "instructions": "valid instructions", "extra": True}},
        ]
        for body in bodies:
            with self.subTest(body=body):
                response = await client.post("/api/evaluate/runs", json=body)
                self.assertEqual((response.status_code, response.json()["error"]["code"]), (400, "invalid"))
        for raw in (b"not json", b"[]"):
            response = await client.post("/api/evaluate/runs", content=raw, headers={"Content-Type": "application/json"})
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.calls, [])

    async def test_a_run_whose_worst_case_is_over_the_cap_is_refused_before_any_call(self):
        client = self.build(cap=0.0001)
        response = await self.start(client)
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (429, "over_budget"))
        self.assertIn("cap", response.json()["error"]["message"])
        self.assertEqual(self.calls, [])

    async def test_a_model_with_no_list_price_is_refused_before_any_call_or_turn(self):
        client = self.build(deployment="unlisted-model")
        response = await self.start(client)
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (409, "no_list_price"))
        self.assertIn("no list price", response.json()["error"]["message"])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.limits.remaining("anonymous"), 200)
        self.assertEqual((await client.get("/api/evaluate/runs")).json(), [])

    async def test_a_run_that_does_not_fit_in_the_daily_turns_is_refused(self):
        client = self.build(limits=UsageLimits(4, 1000))
        response = await self.start(client)
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (429, "over_budget"))
        spent = UsageLimits(2, 1000)
        spent.try_charge("anonymous"), spent.try_charge("anonymous")
        client = self.build(limits=spent)
        response = await self.start(client, test_set="samples", agent="made-up-agent")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.calls, [])

    async def test_only_one_run_is_active_for_the_same_caller(self):
        release = asyncio.Event()

        async def slow(agent, prompt):
            await release.wait()
            return reply("answer")

        client = self.build(turn=slow)
        first = await self.start(client)
        self.assertEqual(first.status_code, 202)
        second = await self.start(client, agent="made-up-agent", test_set="samples")
        self.assertEqual((second.status_code, second.json()["error"]["code"]), (409, "busy"))
        release.set()
        await self.finished(client, first.json()["runId"])
        self.assertEqual((await self.start(client, agent="made-up-agent", test_set="samples")).status_code, 202)


class RunTests(Harness):
    async def test_imported_simulation_is_labeled_and_never_saves_instructions(self):
        seen = []

        async def turn(agent, prompt):
            seen.append((dict(agent), prompt))
            return reply("an answer")

        client = self.build(turn=turn)
        instructions = "PRIVATE INSTRUCTIONS for the imported agent"
        response = await self.start(client, agent=lab.IMPORTED, test_set="custom",
                                    customQuestions=[QUESTION],
                                    agentSource={"name": "A" * 80, "instructions": instructions})
        self.assertEqual(response.status_code, 202)
        body = await self.finished(client, response.json()["runId"])
        self.assertEqual(body["state"], "done")
        self.assertEqual(seen[0][0]["instructions"], instructions)
        self.assertTrue(seen[0][0]["simulation"])
        self.assertIn("original runtime and tools did not run", " ".join(body["report"]["notes"]))
        self.assertIn("no original runtime/tools", body["report"]["configs"][0]["label"])
        self.assertIn("no original runtime/tools", saved_text(self.folder.name))
        self.assertNotIn(instructions, saved_text(self.folder.name))
        self.assertNotIn(QUESTION, saved_text(self.folder.name))
        finished_run = self.evaluations.runs[response.json()["runId"]]
        self.assertNotIn("instructions", finished_run.agent)
        self.assertNotIn("prompt", finished_run.cases[0])

    async def test_expected_points_are_literal_case_insensitive_and_not_saved(self):
        turn = AsyncMock(side_effect=[reply("Contains NEEDLE"), reply("a different answer"), reply("anything")])
        client = self.build(turn=turn)
        response = await self.start(client, agent=OTHER["id"], test_set="custom", customQuestions=[
            {"question": QUESTION, "expectedPoint": "needle"},
            {"question": "Second question", "expectedPoint": "private expected point"},
            "Third question",
        ])
        self.assertEqual(response.status_code, 202)
        body = await self.finished(client, response.json()["runId"])
        report = body["report"]
        self.assertEqual(report["results"][0]["pass_rate"]["mean"], 0.6667)
        self.assertEqual(report["results"][0]["failed_cases"][0]["reason"], "the expected point was not found")
        self.assertIn("Checks used: expected-point text matches: 2; answer-only checks: 1.", report["notes"])
        self.assertNotIn(QUESTION, json.dumps(report) + saved_text(self.folder.name))
        self.assertNotIn("private expected point", json.dumps(report) + saved_text(self.folder.name))

    async def test_measurements_survive_reopening_for_passed_and_failed_cases(self):
        failed = reply("", tokens=(120, 10))
        failed["elapsed_s"] = 0.25
        failed["usage"].extend(reply(tokens=(80, 15))["usage"])
        client = self.build(turn=AsyncMock(side_effect=[reply(MARKER), failed]))
        response = await self.start(client, agent=OTHER["id"], test_set="custom", customQuestions=[QUESTION, "Test"])
        run_id = response.json()["runId"]
        body = await self.finished(client, run_id)
        result = body["report"]["results"][0]
        rows = result["case_measurements"]
        self.assertEqual([row["case_id"] for row in rows], ["your-question-1", "your-question-2"])
        self.assertEqual(result["failed_cases"][0]["case_id"], rows[1]["case_id"])
        self.assertEqual([(row["latency_s"], row["input_tokens"], row["output_tokens"]) for row in rows],
                         [(1.5, 1000, 200), (0.25, 200, 25)])
        self.assertAlmostEqual(rows[0]["cost_usd"], 0.00072)
        self.assertAlmostEqual(rows[1]["cost_usd"], 0.00012)
        reopened = self.build()
        served = (await reopened.get(f"/api/experiments/{run_id}")).json()
        self.assertEqual(served["results"][0]["case_measurements"], rows)
        for text in (QUESTION, MARKER):
            self.assertNotIn(text, json.dumps(served) + saved_text(self.folder.name))

    async def test_questions_with_tools_still_charge_one_daily_turn_each(self):
        self.agents = [{**AGENT, "tools": {"lookup": {}}}]
        client = self.build(limits=UsageLimits(STANDARD_COUNT, STANDARD_COUNT))
        sets = (await client.get("/api/evaluate/test-sets", params={"agent": AGENT["id"]})).json()
        self.assertGreater(sets[0]["estimate"]["calls"], sets[0]["caseCount"])
        response = await self.start(client)
        self.assertEqual(response.status_code, 202)
        body = await self.finished(client, response.json()["runId"])
        self.assertEqual((body["state"], body["progress"]), ("done", {"done": STANDARD_COUNT, "total": STANDARD_COUNT}))
        self.assertEqual((await client.get("/api/evaluate/status")).json()["budget"]["remainingTurns"], 0)
        self.assertEqual(len(self.calls), STANDARD_COUNT)

    async def test_custom_and_sample_questions_check_for_an_answer_not_correctness(self):
        for test_set, agent, extra in (("samples", OTHER["id"], {}),
                                       ("custom", OWN["id"], {"customQuestions": ["What is two plus two?"]})):
            for text, passed in (("Two plus two is five.", True), (" \n ", False)):
                with self.subTest(test_set=test_set, answered=passed):
                    turn = AsyncMock(return_value=reply(text))
                    client = self.build(turn=turn)
                    response = await self.start(client, agent=agent, test_set=test_set, **extra)
                    body = await self.finished(client, response.json()["runId"])
                    self.assertEqual(body["state"], "done")
                    result = body["report"]["results"][0]
                    self.assertEqual(result["pass_rate"]["mean"], int(passed))
                    self.assertIn("Nothing here checks that the answer is correct.", " ".join(body["report"]["limits"]))
                    if not passed:
                        self.assertEqual(result["failed_cases"][0]["reason"], "the answer was empty")
                    turn.assert_awaited_once()

    async def test_a_saved_suite_runs_by_reference_and_the_report_names_its_version(self):
        settings = Settings("private", ENDPOINT, ("testserver",), ("https://testserver",),
                            entra_auth=EntraAuthSettings(enabled=True), benchmark_suites_enabled=True)
        service = benchmark_suites.BenchmarkSuites(settings, benchmark_suites.FileSuites(self.folder.name))
        creator = benchmark_suites.person_key("44444444-4444-4444-4444-444444444444")
        cases = [suites.make_case(f"Suite question {number}?", "answer" if number == 1 else "")
                 for number in range(1, 8)]
        stamp = benchmark_suites.iso(benchmark_suites.utc_now())
        expires = benchmark_suites.iso(benchmark_suites.utc_now() + datetime.timedelta(days=1))
        service.store.create({"id": f"{SUITE}-v2", "createdBy": creator, "suiteId": SUITE,
                              "name": "Support", "version": 2, "fingerprint": suites.fingerprint(cases),
                              "cases": cases, "createdAt": stamp, "expiresAt": expires})
        service.store.write_counter(SUITE, benchmark_suites.counter_record(SUITE, 2, creator, None))
        client = self.build(suites=service)
        reference = {"id": SUITE, "version": 2, "fingerprint": suites.fingerprint(cases)}
        signed_out = await self.start(client, agent=OWN["id"], test_set="custom", suite=reference)
        self.assertEqual((signed_out.status_code, signed_out.json()["error"]["code"]), (403, "entra_signin_required"))
        # A suite belongs to the Lab: a signed-in colleague, not only its creator, can run it.
        client.headers.update(easyauth_headers("55555555-5555-5555-5555-555555555555"))
        for extra in ({"suite": reference, "customQuestions": ["Hi?"]}, {"suite": {"id": SUITE}},
                      {"suite": {"id": SUITE, "version": 2}}, {"suite": {**reference, "fingerprint": "not-hex"}}):
            self.assertEqual((await self.start(client, agent=OWN["id"], test_set="custom", **extra)).status_code, 400)
        self.assertEqual((await self.start(client, suite=reference)).status_code, 400)
        missing = await self.start(client, agent=OWN["id"], test_set="custom",
                                   suite={**reference, "version": 1})
        self.assertEqual((missing.status_code, missing.json()["error"]["code"]), (404, "suite_not_found"))
        # A browser holding an older choice of this version must not silently run other questions.
        changed = await self.start(client, agent=OWN["id"], test_set="custom",
                                   suite={**reference, "fingerprint": "0" * 16})
        self.assertEqual((changed.status_code, changed.json()["error"]["code"]), (409, "suite_changed"))
        self.assertEqual(self.calls, [])
        response = await self.start(client, agent=OWN["id"], test_set="custom", suite=reference)
        self.assertEqual(response.status_code, 202)
        body = await self.finished(client, response.json()["runId"])
        self.assertEqual(body["suite"], {"suiteId": SUITE, "version": 2,
                                         "fingerprint": suites.fingerprint(cases)})
        self.assertEqual(self.calls, [case["inputs"]["question"] for case in cases])
        dataset = body["report"]["dataset"]
        self.assertEqual((dataset["id"], dataset["fingerprint"], dataset["case_count"]),
                         (f"{SUITE}-v2", suites.fingerprint(cases), 7))
        self.assertIn("version 2", " ".join(body["report"]["notes"]))
        saved = saved_text(self.folder.name + "/runs") + saved_text(self.folder.name + "/reports")
        self.assertNotIn("Suite question", saved)
        self.assertNotIn("Support", saved)

    async def test_an_unusable_turn_result_fails_without_exposing_upstream_data(self):
        turn = AsyncMock(return_value={"unexpected": MARKER})
        client = self.build(turn=turn)
        run_id = (await self.start(client)).json()["runId"]
        body = await self.finished(client, run_id)
        self.assertEqual((body["state"], body["progress"]), ("failed", {"done": 0, "total": STANDARD_COUNT}))
        self.assertEqual(body["error"], {"code": "run_failed", "message": "The run could not be completed. Try again later."})
        self.assertNotIn("report", body)
        self.assertNotIn(MARKER, json.dumps(body) + saved_text(self.folder.name))
        self.assertEqual(self.evaluations.active_runs(), [])
        turn.assert_awaited_once()

    async def test_an_internal_error_partway_keeps_the_answers_and_says_why_the_run_stopped(self):
        client = self.build(turn=AsyncMock(side_effect=[reply("an answer"), {"unexpected": MARKER}]))
        body = await self.finished(client, (await self.start(client)).json()["runId"])
        self.assertEqual((body["state"], body["stopReason"], body["progress"]["done"]), ("stopped", "internal_error", 1))
        self.assertIn("inside the Lab", body["message"])
        self.assertIn(body["message"], " ".join(body["report"]["notes"]))
        self.assertNotIn(MARKER, json.dumps(body) + saved_text(self.folder.name))
        self.assertNotIn("Error", body["message"])

    async def test_a_run_finishes_and_saves_a_valid_report_the_evaluate_page_serves(self):
        client = self.build()
        response = await self.start(client)
        self.assertEqual(response.status_code, 202)
        run_id = response.json()["runId"]
        body = await self.finished(client, run_id)
        self.assertEqual((body["state"], body["progress"], body["agent"], body["testSetId"]),
                         ("done", {"done": STANDARD_COUNT, "total": STANDARD_COUNT}, "document-intake", "standard"))
        self.assertGreater(body["spentUsd"], 0)
        self.assertEqual(body["capUsd"], 1.0)
        report = validate_report(body["report"])
        self.assertEqual(report["experiment_id"], run_id)
        self.assertEqual(report["mode"], "live")
        self.assertIn("this Lab", json.dumps(report))
        listing = (await client.get("/api/evaluate/runs")).json()
        self.assertEqual([(item["runId"], item["state"], item["agent"]) for item in listing],
                         [(run_id, "done", "document-intake")])
        self.assertTrue(listing[0]["finishedAt"] and listing[0]["headline"])
        evaluate_page = (await client.get("/api/experiments")).json()["reports"]
        self.assertEqual([(item["id"], item["origin"]) for item in evaluate_page], [(run_id, "lab")])
        served = (await client.get(f"/api/experiments/{run_id}")).json()
        self.assertEqual((served["origin"], served["experiment_id"]), ("lab", run_id))
        self.assertEqual(len(self.calls), STANDARD_COUNT)
        self.assertEqual(self.limits.remaining("anonymous"), 200 - STANDARD_COUNT)

    async def test_a_saved_run_can_be_reopened_after_a_restart(self):
        client = self.build()
        run_id = (await self.start(client)).json()["runId"]
        await self.finished(client, run_id)
        reopened = self.build()
        body = (await reopened.get(f"/api/evaluate/runs/{run_id}")).json()
        self.assertEqual((body["state"], body["report"]["experiment_id"]), ("done", run_id))
        self.assertEqual([item["runId"] for item in (await reopened.get("/api/evaluate/runs")).json()], [run_id])
        self.assertEqual((await reopened.get("/api/evaluate/runs/lab-run-20990101000000-abcdef")).status_code, 404)
        self.assertEqual((await reopened.get("/api/evaluate/runs/..%2Fsecret")).status_code, 404)

    async def test_nothing_the_agent_said_or_the_person_typed_is_saved_or_logged(self):
        client = self.build()
        with self.assertLogs("uvicorn.error", level="DEBUG") as logged:
            run_id = (await self.start(client, agent="created-0123456789ab", test_set="custom",
                                       customQuestions=[QUESTION])).json()["runId"]
            body = await self.finished(client, run_id)
        self.assertEqual(body["state"], "done")
        self.assertEqual(self.calls, [QUESTION])
        saved = saved_text(self.folder.name) + json.dumps(body) + json.dumps((await client.get("/api/evaluate/runs")).json())
        for text in (MARKER, QUESTION):
            self.assertNotIn(text, saved)
            self.assertNotIn(text, "\n".join(logged.output))

    async def test_failed_cases_get_plain_reasons_that_quote_nothing(self):
        async def wrong(agent, prompt):
            return reply("This reply says " + MARKER)

        client = self.build(turn=wrong)
        body = await self.finished(client, (await self.start(client)).json()["runId"])
        failed = body["report"]["results"][0]["failed_cases"]
        self.assertEqual(len(failed), STANDARD_COUNT)
        self.assertTrue(all(case["reason"].startswith("left out") for case in failed))
        self.assertNotIn(MARKER, json.dumps(body))

    async def test_a_content_filter_rejection_is_recorded_as_blocked(self):
        class Filtered(Exception):
            status_code, code = 400, "content_filter"

        async def blocked(agent, prompt):
            raise Filtered("the prompt text must not be kept")

        client = self.build(turn=blocked)
        body = await self.finished(client, (await self.start(client)).json()["runId"])
        self.assertEqual(body["state"], "done")
        failed = body["report"]["results"][0]["failed_cases"]
        self.assertEqual(len(failed), STANDARD_COUNT)
        self.assertTrue(all(case["reason"] == lab.BLOCKED_REASON for case in failed))
        rows = body["report"]["results"][0]["case_measurements"]
        self.assertEqual(len(rows), len(failed))
        for row in rows:
            for key in ("latency_s", "input_tokens", "output_tokens", "cost_usd"):
                self.assertIsNone(row[key])
        self.assertIn("content filter", json.dumps(body["report"]["limits"]))
        self.assertNotIn("must not be kept", json.dumps(body))

    async def test_infrastructure_errors_are_typed_and_left_out_of_the_pass_rate(self):
        calls = 0

        async def flaky(agent, prompt):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise TimeoutError()
            if calls == 4:
                raise ConnectionError("secret detail")
            return reply("answer")

        client = self.build(turn=flaky)
        started = await self.start(client, test_set="custom", customQuestions=FIVE)
        body = await self.finished(client, started.json()["runId"])
        result = body["report"]["results"][0]
        self.assertEqual(result["outcome_counts"], {
            "passed": 3, "failed_check": 0, "blocked_content_filter": 0, "unanswered": 0,
            "error_timeout": 1, "error_incomplete": 0, "error_unreachable": 1})
        self.assertEqual(result["pass_rate"]["mean"], 1.0)
        self.assertEqual(sorted(case["outcome"] for case in result["failed_cases"]),
                         ["error_timeout", "error_unreachable"])
        self.assertIn("left out of the pass rate", json.dumps(body["report"]["notes"]))
        # Two errors leave 3 answers, fewer than scoring_contract.MIN_SCORED: the 100% is not a result.
        self.assertTrue(body["report"]["limits"][0].startswith("Inconclusive: 2 of 5 questions"))
        self.assertIn("3 scored conversations is a small sample", json.dumps(body["report"]["limits"]))
        headline = (await client.get("/api/evaluate/runs")).json()[0]["headline"]
        self.assertTrue(headline.startswith("3 of 3 passed · 5 questions · 2 not answered (errors) · inconclusive"),
                        headline)
        self.assertNotIn("secret detail", json.dumps(body))

    async def test_an_empty_or_oversized_answer_is_the_agents_answer_not_an_error(self):
        codes = iter(["empty_response", "response_too_large", "incomplete_response", None, None])

        async def mixed(agent, prompt):
            code = next(codes)
            if code:
                raise lab.EvaluationTurnFailed(code)
            return reply("answer")

        client = self.build(turn=mixed)
        started = await self.start(client, test_set="custom", customQuestions=FIVE)
        body = await self.finished(client, started.json()["runId"])
        result = body["report"]["results"][0]
        self.assertEqual(body["state"], "done")
        self.assertEqual({name: count for name, count in result["outcome_counts"].items() if count},
                         {"passed": 2, "unanswered": 2, "error_incomplete": 1})
        # Unanswered stays in the rate as not passed: 2 of 4, not 2 of 2.
        self.assertEqual(result["pass_rate"]["mean"], 0.5)
        self.assertEqual({case["reason"] for case in result["failed_cases"] if case["outcome"] == "unanswered"},
                         {lab.EMPTY_ANSWER_REASON, lab.TOO_LARGE_REASON})

    async def test_a_stopped_run_headline_names_the_questions_asked_of_those_planned(self):
        async def down(agent, prompt):
            raise ConnectionError("down")

        client = self.build(turn=down)
        body = await self.finished(client, (await self.start(client)).json()["runId"])
        self.assertIsNone(body["report"]["results"][0]["pass_rate"])
        headline = (await client.get("/api/evaluate/runs")).json()[0]["headline"]
        self.assertTrue(headline.startswith(f"No answers scored · 2 of {STANDARD_COUNT} questions asked · 2 not answered (errors)"),
                        headline)
        self.assertIn("stopped early", headline)
        runs = (await client.get("/api/comparisons/runs")).json()["runs"]
        self.assertEqual([(run["id"], run["completion"]) for run in runs], [(body["runId"], "partial")])

    async def test_a_blocked_question_stays_in_the_pass_rate_as_not_passed(self):
        class Filtered(Exception):
            status_code, code = 400, "content_filter"

        calls = 0

        async def once_blocked(agent, prompt):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise Filtered("no")
            return reply("answer")

        client = self.build(turn=once_blocked)
        started = await self.start(client, test_set="custom", customQuestions=FIVE)
        result = (await self.finished(client, started.json()["runId"]))["report"]["results"][0]
        self.assertEqual((result["outcome_counts"]["passed"], result["outcome_counts"]["blocked_content_filter"]), (4, 1))
        self.assertEqual(result["pass_rate"]["mean"], 0.8)
        self.assertEqual(result["failed_cases"][0]["outcome"], "blocked_content_filter")

    async def test_two_unreachable_calls_in_a_row_stop_the_run_with_a_plain_message(self):
        async def down(agent, prompt):
            raise ConnectionError("secret detail")

        client = self.build(turn=down)
        body = await self.finished(client, (await self.start(client)).json()["runId"])
        self.assertEqual((body["state"], body["stopReason"], body["progress"]["done"]), ("stopped", "unavailable", 2))
        self.assertTrue(body["message"])
        self.assertNotIn("secret detail", json.dumps(body))

    async def test_the_run_stops_at_the_cost_cap(self):
        async def costly(agent, prompt):
            return reply("answer", tokens=(450_000, 1000))

        client = self.build(turn=costly, cap=0.5)
        body = await self.finished(client, (await self.start(client)).json()["runId"])
        self.assertEqual((body["state"], body["stopReason"]), ("stopped", "cost_cap"))
        self.assertLess(body["progress"]["done"], STANDARD_COUNT)
        self.assertGreaterEqual(body["spentUsd"], 0.5 - 0.3)
        validate_report(body["report"])

    async def test_unknown_costs_count_towards_the_cap_at_their_worst_case(self):
        # Worst case is $0.002 a question. The first reply is measured at $0.005; the rest have no known cost.
        missing_usage = {**reply("answer"), "usage": []}
        for name, unknown in (("no usage", missing_usage), ("error", TimeoutError())):
            with self.subTest(name):
                turn = AsyncMock(side_effect=[reply("answer", tokens=(12_500, 0)), unknown] + [missing_usage] * 3)
                client = self.build(turn=turn, cap=0.01)
                # Five questions fit the cap at their worst case, so the run starts and the cap stops it.
                started = await self.start(client, test_set="custom", customQuestions=FIVE)
                body = await self.finished(client, started.json()["runId"])
                self.assertEqual((body["state"], body["progress"]["done"], turn.await_count), ("stopped", 3, 3))
                self.assertEqual(body["stopReason"], "cost_cap")
                self.assertEqual(body["spentUsd"], 0.005)
                self.assertEqual((body["unknownCostQuestions"], body["unknownCostEstimateUsd"]), (2, 0.004))

    async def test_reported_tokens_that_can_be_neither_priced_nor_bounded_stop_the_run(self):
        # #986 review: a model with no list price has no ceiling, so the cap couldn't hold; stop, as Quick Check does.
        unlisted = reply("answer")
        unlisted["usage"][0]["reported_model"] = "unlisted-model"
        turn = AsyncMock(side_effect=[reply("answer", tokens=(12_500, 0)), unlisted] + [reply("answer")] * 3)
        client = self.build(turn=turn, cap=1.0)
        body = await self.finished(client, (await self.start(client)).json()["runId"])
        self.assertEqual((body["state"], body["stopReason"], body["progress"]["done"], turn.await_count),
                         ("stopped", "unpriced_usage", 2, 2))
        self.assertEqual((body["spentUsd"], body["unknownCostQuestions"]), (0.005, 1))

    async def test_a_run_with_no_measured_cost_reports_it_as_unknown(self):
        turn = AsyncMock(return_value={**reply("answer"), "usage": []})
        client = self.build(turn=turn)
        run_id = (await self.start(client)).json()["runId"]
        body = await self.finished(client, run_id)
        self.assertEqual((body["state"], body["spentUsd"], body["unknownCostQuestions"]), ("done", None, STANDARD_COUNT))
        client = self.build()
        self.assertIsNone((await client.get(f"/api/evaluate/runs/{run_id}")).json()["spentUsd"])
        headline = (await client.get("/api/evaluate/runs")).json()[0]["headline"]
        self.assertIn("cost unknown", headline)
        self.assertNotIn("$", headline)

    async def test_a_question_cut_off_by_stop_has_an_unknown_cost(self):
        started = asyncio.Event()

        async def slow(agent, prompt):
            started.set()
            await asyncio.Event().wait()

        client = self.build(turn=slow)
        run_id = (await self.start(client)).json()["runId"]
        await asyncio.wait_for(started.wait(), 5)
        await client.post(f"/api/evaluate/runs/{run_id}/stop")
        body = (await client.get(f"/api/evaluate/runs/{run_id}")).json()
        self.assertEqual((body["progress"]["done"], body["spentUsd"], body["unknownCostQuestions"]), (0, None, 1))

    async def test_a_hosted_library_agent_on_a_router_counts_its_reported_tokens_at_their_dearest_not_the_estimate(self):
        # A hosted reply names the agent, not the model the router picked, and sums every model call of the turn.
        # Its cost stays unknown, but the cap counts what those tokens can have cost at most, not the flat estimate.
        from types import SimpleNamespace

        import library_preview

        hosted_reply = SimpleNamespace(model="document-intake:3", metadata={}, model_extra={}, usage={
            "input_tokens": 3795, "output_tokens": 1016, "total_tokens": 4811,
            "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}})
        usage = library_preview.usage_record(hosted_reply, agent_name="document-intake")
        self.assertIsNone(usage["reported_model"])

        async def turn(agent, prompt):
            return {**reply(answer_for(prompt)), "usage": [dict(usage)], "deployment": "model-router"}

        # Like Customer Support, the agent has tools, so the flat estimate allows several model calls a question.
        self.agents[0] = {**AGENT, "tools": {"lookup_support_account": {}}}
        client = self.build(turn=turn, deployment="model-router", cap=10.0)
        body = await self.finished(client, (await self.start(client)).json()["runId"])
        asked = body["progress"]["done"]
        self.assertEqual((body["state"], body["spentUsd"], body["unknownCostQuestions"]), ("done", None, asked))
        self.assertTrue(all(case["estimatedCostUsd"] is None for case in body["cases"]))
        prices = datasets.load_json(datasets.PRICES_PATH)
        # The deployment's model list is unknown, so the ceiling is the dearest model in the price list.
        dearest = max(pricing.call_cost(prices, model, 3795, 0, 1016, routed=True)
                      for model in pricing.ceiling_models(prices))
        self.assertEqual(body["unknownCostEstimateUsd"], pricing.round_up(asked * dearest, 6))

    async def test_a_routers_verified_model_list_bounds_its_reservation_and_ceiling(self):
        # #992: with the router's verified model list configured, an unnamed routed call counts at the dearest model
        # on that list, not the whole price list, and the run's reservation uses the same list, so a Standard
        # Benchmark of a tool-using library agent fits the cap the whole price list would refuse.
        from types import SimpleNamespace

        import library_preview

        hosted_reply = SimpleNamespace(model="customer-support-escalation:7", metadata={}, model_extra={}, usage={
            "input_tokens": 3795, "output_tokens": 1016, "total_tokens": 4811,
            "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}})
        usage = library_preview.usage_record(hosted_reply, agent_name="customer-support-escalation")

        async def turn(agent, prompt):
            return {**reply(answer_for(prompt)), "usage": [dict(usage)], "deployment": "model-router"}

        prices = datasets.load_json(datasets.PRICES_PATH)
        subset = ["gpt-4.1-mini", "gpt-4.1", "gpt-5-mini"]
        self.agents[0] = {**AGENT, "tools": {"lookup_support_account": {}}}
        turns = len(lab.test_sets_for(AGENT, CASES)[0].cases) * lab.BENCHMARK_MIN_REPEATS
        whole = lab.estimate(prices, "model-router", turns, True)["usdAtMost"]
        listed = lab.estimate(prices, "model-router", turns, True, candidates=subset)["usdAtMost"]
        cap = (whole + listed) / 2
        refused = self.build(turn=turn, deployment="model-router", cap=cap)
        self.assertEqual((await self.start(refused, test_set="standard", benchmark=True,
                                           repeats=lab.BENCHMARK_MIN_REPEATS)).status_code, 429)
        client = self.build(turn=turn, deployment="model-router", cap=cap, router_models={"model-router": subset})
        started = await self.start(client, test_set="standard", benchmark=True, repeats=lab.BENCHMARK_MIN_REPEATS)
        self.assertEqual(started.status_code, 202, started.text)
        body = await self.finished(client, started.json()["runId"])
        asked = body["progress"]["done"]
        ceiling = max(pricing.call_cost(prices, model, 3795, 0, 1016, routed=True) for model in subset)
        self.assertEqual((body["state"], body["unknownCostQuestions"]), ("done", asked))
        self.assertEqual(body["unknownCostEstimateUsd"], pricing.round_up(asked * ceiling, 6))
        notes = " ".join(body["report"]["notes"])
        self.assertIn(pricing.LISTED_CEILING, notes)
        self.assertNotIn(pricing.CEILING_ASSUMPTION, notes)

    async def test_a_hosted_library_agent_that_reports_its_model_calls_is_priced_at_the_models_that_answered(self):
        # The hosted runtime (agent_runtime/router_context.py) lists each model call in the reply's metadata, names
        # and counts only, so a routed turn of a library agent is priced exactly: each call at its model, plus the fee.
        from types import SimpleNamespace

        import library_preview
        from agent_runtime import router_context

        hosted_reply = SimpleNamespace(
            model="customer-support-escalation:3", model_extra={},
            metadata={router_context.MODEL_CALLS_KEY: router_context.model_calls_value(
                [["gpt-4.1-mini-2025-04-14", 1800, 0, 120], ["gpt-5-mini-2025-08-07", 1995, 1024, 896]])},
            usage={"input_tokens": 3795, "output_tokens": 1016, "total_tokens": 4811,
                   "input_tokens_details": {"cached_tokens": 1024}, "output_tokens_details": {"reasoning_tokens": 0}})
        usage = library_preview.usage_records(hosted_reply, agent_name="customer-support-escalation", lab_runtime=True)
        self.assertEqual([record["reported_model"] for record in usage],
                         ["gpt-4.1-mini-2025-04-14", "gpt-5-mini-2025-08-07"])

        async def turn(agent, prompt):
            return {**reply(answer_for(prompt)), "usage": [dict(record) for record in usage],
                    "deployment": "model-router"}

        self.agents[0] = {**AGENT, "tools": {"lookup_support_account": {}}}
        client = self.build(turn=turn, deployment="model-router", cap=10.0)
        body = await self.finished(client, (await self.start(client)).json()["runId"])
        asked = body["progress"]["done"]
        prices = datasets.load_json(datasets.PRICES_PATH)
        each = (pricing.call_cost(prices, "gpt-4.1-mini", 1800, 0, 120, routed=True)
                + pricing.call_cost(prices, "gpt-5-mini", 1995, 1024, 896, routed=True))
        self.assertEqual((body["state"], body["unknownCostQuestions"]), ("done", 0))
        for case in body["cases"]:
            self.assertAlmostEqual(case["estimatedCostUsd"], each, 6)
        self.assertAlmostEqual(body["spentUsd"], asked * each, 4)

    async def test_a_busy_model_is_retried_then_the_turn_is_given_back(self):
        waits = []

        async def sleep(seconds):
            waits.append(seconds)

        async def busy(agent, prompt):
            raise ModelBudgetWait(2)

        client = self.build(turn=busy, sleep=sleep)
        body = await self.finished(client, (await self.start(client)).json()["runId"])
        self.assertEqual((body["state"], body["stopReason"], body["progress"]["done"]), ("stopped", "busy", 0))
        self.assertEqual(waits, [2, 2, 2])
        self.assertEqual((body["spentUsd"], body["unknownCostQuestions"]), (0, 0))
        self.assertEqual(self.limits.remaining("anonymous"), 200)

    async def test_the_daily_budget_ending_mid_run_stops_it(self):
        limits = UsageLimits(0, 6)

        async def drain(agent, prompt):
            for _ in range(5):
                limits.try_charge("someone else")
            return reply("answer")

        client = self.build(turn=drain, limits=limits)
        body = await self.finished(client, (await self.start(client)).json()["runId"])
        self.assertEqual((body["state"], body["stopReason"], body["progress"]["done"]), ("stopped", "daily_budget", 1))
        self.assertTrue(body["message"])

    async def test_stop_ends_the_run_and_keeps_what_was_done(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def slow(agent, prompt):
            if self.calls:
                started.set()
                await release.wait()
            self.calls.append(prompt)
            return reply("answer")

        client = self.build(turn=slow)
        run_id = (await self.start(client)).json()["runId"]
        await asyncio.wait_for(started.wait(), 5)
        stopped = await client.post(f"/api/evaluate/runs/{run_id}/stop")
        self.assertEqual((stopped.status_code, stopped.json()), (200, {"state": "stopped"}))
        body = (await client.get(f"/api/evaluate/runs/{run_id}")).json()
        self.assertEqual((body["state"], body["stopReason"], body["progress"]["done"]), ("stopped", "user", 1))
        validate_report(body["report"])
        self.assertEqual((await client.post(f"/api/evaluate/runs/{run_id}/stop")).json(), {"state": "stopped"})
        self.assertEqual((await client.post("/api/evaluate/runs/lab-run-20990101000000-abcdef/stop")).status_code, 404)

    async def test_only_the_starter_can_stop_an_active_run(self):
        started = asyncio.Event()

        async def slow(agent, prompt):
            started.set()
            await asyncio.Event().wait()

        client = self.build(turn=slow)
        with patch.object(self.evaluations, "caller", return_value="starter"):
            run_id = (await self.start(client)).json()["runId"]
        await asyncio.wait_for(started.wait(), 5)
        with patch.object(self.evaluations, "caller", return_value="another-caller"):
            refused = await client.post(f"/api/evaluate/runs/{run_id}/stop")
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (403, "forbidden"))
        body = (await client.get(f"/api/evaluate/runs/{run_id}")).json()
        self.assertEqual((body["state"], body["progress"]["done"]), ("running", 0))
        with patch.object(self.evaluations, "caller", return_value="starter"):
            stopped = await client.post(f"/api/evaluate/runs/{run_id}/stop")
        self.assertEqual((stopped.status_code, stopped.json()), (200, {"state": "stopped"}))
        self.assertTrue(self.evaluations.runs[run_id].task.done())


class KeptTextTests(Harness):
    """Opted-in question and answer text: off by default, signed-in owner only, memory only, expires (#936)."""

    OWNER = {"X-Test-Caller": "entra:owner"}
    SOMEONE_ELSE = {"X-Test-Caller": "entra:someone-else"}

    def build(self, **options):
        client = super().build(**options)
        self.evaluations.caller = lambda request: request.headers.get("X-Test-Caller", ANONYMOUS_CALLER)
        return client

    async def keep(self, client, headers=None, **extra):
        return await client.post("/api/evaluate/runs", headers=headers or self.OWNER, json={
            "agent": "document-intake", "testSetId": "custom", "customQuestions": [QUESTION], "keepText": True,
            **extra})

    async def test_off_by_default_and_refused_for_an_anonymous_caller(self):
        off = self.build()
        refused = await self.keep(off)
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (409, "text_retention_off"))
        self.assertNotIn("keepText", (await off.get("/api/evaluate/status", headers=self.OWNER)).json())
        self.assertEqual(self.calls, [])

        on = self.build(text_retention=True)
        anonymous = await on.post("/api/evaluate/runs", json={
            "agent": "document-intake", "testSetId": "custom", "customQuestions": [QUESTION], "keepText": True})
        self.assertEqual((anonymous.status_code, anonymous.json()["error"]["code"]), (403, "entra_signin_required"))
        self.assertIn("keep question and answer text", anonymous.json()["error"]["message"])
        self.assertEqual(self.calls, [])
        self.assertEqual((await on.get("/api/evaluate/status")).json()["keepText"], {"ttlHours": 24, "signedIn": False})
        self.assertEqual((await on.get("/api/evaluate/runs/lab-run-20261229000000-abcdef/text")).status_code, 403)
        self.assertEqual((await self.keep(on, keepText="yes")).status_code, 400)

    async def test_only_the_owner_reads_the_text_and_it_is_never_saved_logged_or_reported(self):
        client = self.build(text_retention=True)
        with self.assertLogs("uvicorn.error", level="DEBUG") as logged:
            run_id = (await self.keep(client)).json()["runId"]
            body = await self.finished(client, run_id)
            url = f"/api/evaluate/runs/{run_id}/text"
            kept = await client.get(url, headers=self.OWNER)
            other = await client.get(url, headers=self.SOMEONE_ELSE)
        self.assertEqual((body["state"], body["keepText"]), ("done", True))
        self.assertEqual(kept.status_code, 200)
        self.assertEqual(kept.headers["cache-control"], "no-store")
        self.assertEqual(kept.json()["cases"], [{"index": 1, "caseId": "your-question-1", "repeat": 1, "question": QUESTION,
                                                 "answer": answer_for(QUESTION) + " " + MARKER}])
        self.assertEqual(other.status_code, 404)
        self.assertEqual((await client.delete(url, headers=self.SOMEONE_ELSE)).status_code, 404)
        stored = saved_text(self.folder.name) + json.dumps(body) + json.dumps(
            (await client.get("/api/evaluate/runs")).json()) + json.dumps(
            (await client.get(f"/api/experiments/{run_id}")).json())
        for text in (QUESTION, MARKER):
            self.assertNotIn(text, stored)
            self.assertNotIn(text, "\n".join(logged.output))
        self.assertEqual((await client.delete(url, headers=self.OWNER)).json(), {"deleted": True})
        self.assertEqual((await client.get(url, headers=self.OWNER)).status_code, 404)

    async def test_kept_text_expires_after_its_ttl(self):
        client = self.build(text_retention=True)
        now = [1_000_000.0]
        self.evaluations.kept_text.clock = lambda: now[0]
        run_id = (await self.keep(client)).json()["runId"]
        await self.finished(client, run_id)
        url = f"/api/evaluate/runs/{run_id}/text"
        self.assertEqual((await client.get(url, headers=self.OWNER)).json()["expiresAt"],
                         "1970-01-13T13:46:40+00:00")
        now[0] += 24 * 3600 - 1
        self.assertEqual((await client.get(url, headers=self.OWNER)).status_code, 200)
        now[0] += 1
        self.assertEqual((await client.get(url, headers=self.OWNER)).status_code, 404)
        self.assertEqual(self.evaluations.kept_text.runs, {})

    async def test_expired_text_leaves_memory_without_a_read_and_shutdown_clears_it(self):
        kept = KeptText(1)
        kept.ttl_seconds = 0.05
        kept.open("run-a", "entra:owner")
        kept.add("run-a", 1, "your-question-1", QUESTION, MARKER)
        self.assertIsNotNone(kept.timer)
        await asyncio.sleep(0.2)
        self.assertEqual((kept.runs, kept.timer), ({}, None))

        kept.ttl_seconds = 3600
        kept.open("run-b", "entra:owner")
        timer = kept.timer
        kept.close()
        self.assertTrue(timer.cancelled())
        self.assertEqual((kept.runs, kept.timer), ({}, None))

    async def test_pruned_and_shut_down_runs_drop_their_kept_text(self):
        client = self.build(text_retention=True)
        with patch.object(lab, "MAX_SAVED_RUNS", 1):
            ids = []
            for _ in range(2):
                run_id = (await self.keep(client)).json()["runId"]
                if (run := self.evaluations.runs.get(run_id)) is not None:
                    await run.task
                ids.append(run_id)
        saved = set(self.evaluations.local_metas())
        self.assertEqual(len(saved), 1)
        self.assertEqual(set(self.evaluations.kept_text.runs), saved)
        (pruned,) = set(ids) - saved
        self.assertEqual((await client.get(f"/api/evaluate/runs/{pruned}/text", headers=self.OWNER)).status_code, 404)
        await self.evaluations.shutdown()
        self.assertEqual((self.evaluations.kept_text.runs, self.evaluations.kept_text.timer), ({}, None))

    async def test_a_run_without_the_option_keeps_no_text(self):

        client = self.build(text_retention=True)
        response = await client.post("/api/evaluate/runs", headers=self.OWNER, json={
            "agent": "document-intake", "testSetId": "custom", "customQuestions": [QUESTION]})
        run_id = response.json()["runId"]
        self.assertFalse((await self.finished(client, run_id))["keepText"])
        self.assertEqual((await client.get(f"/api/evaluate/runs/{run_id}/text", headers=self.OWNER)).status_code, 404)
        self.assertEqual(self.evaluations.kept_text.runs, {})

    def test_settings_need_entra_sign_in_and_a_ttl_of_at_most_a_day(self):
        base = {"WORKBENCH_MODE": "preview"}
        with patch.dict(os.environ, base, clear=True):
            settings = Settings.from_env()
        self.assertEqual((settings.lab_evaluation_text_retention_enabled, settings.lab_evaluation_text_ttl_hours),
                         (False, 24))
        with self.assertRaisesRegex(ValueError, "WORKBENCH_ENTRA_AUTH_ENABLED"):
            replace(settings, lab_evaluation_text_retention_enabled=True).validate()
        for value in ("0", "25", "1.5", "day"):
            with self.subTest(value=value), patch.dict(
                    os.environ, {**base, "WORKBENCH_LAB_EVALUATION_TEXT_TTL_HOURS": value}, clear=True):
                with self.assertRaisesRegex(ValueError, "WORKBENCH_LAB_EVALUATION_TEXT_TTL_HOURS"):
                    Settings.from_env()


class CaseEvidenceTests(Harness):
    async def test_each_check_and_tool_call_count_is_recorded_by_name_only(self):
        client = self.build()
        body = await self.finished(client, (await self.start(client)).json()["runId"])
        rows = body["report"]["results"][0]["case_measurements"]
        self.assertTrue(rows)
        for row in rows:
            self.assertTrue(row["checks"])
            self.assertTrue({check["check"] for check in row["checks"]} <= set(lab.scoring_contract.CHECK_NAMES))
            self.assertEqual(row["tool_calls"], 0)
        self.assertIn({"check": "must_include", "passed": True}, [check for row in rows for check in row["checks"]])

        custom = await self.finished(client, (await self.start(
            client, test_set="custom", customQuestions=[{"question": QUESTION, "expectedPoint": "absent point"}])
        ).json()["runId"])
        row = custom["report"]["results"][0]["case_measurements"][0]
        self.assertEqual(row["checks"], [{"check": "expected_point", "passed": False}])

        report = json.loads(json.dumps(body["report"]))
        report["results"][0]["case_measurements"][0]["checks"] = [{"check": "the answer said hello", "passed": True}]
        with self.assertRaisesRegex(Exception, "known check name"):
            validate_report(report)


class DurableRunTests(Harness):
    @staticmethod
    def store(container):
        store = lab.CosmosEvaluationRuns.__new__(lab.CosmosEvaluationRuns)
        store._container = container
        return store

    def fake_cosmos(self):
        documents = {}
        lock = threading.Lock()

        def copy(item):
            return json.loads(json.dumps(item))

        def read_item(run_id, **_):
            with lock:
                if run_id not in documents:
                    raise CosmosResourceNotFoundError(status_code=404)
                return copy(documents[run_id])

        def write(item):
            item = {**copy(item), "_etag": str(int(documents.get(item["id"], {}).get("_etag", "0")) + 1)}
            documents[item["id"]] = item
            return copy(item)

        def batch(operations, **_):
            with lock:
                for index, (action, args, *options) in enumerate(operations):
                    if action == "create" and args[0]["id"] in documents:
                        raise CosmosBatchOperationError(error_index=index, status_code=409, headers={})
                    if action == "replace" and documents[args[0]]["_etag"] != options[0]["if_match_etag"]:
                        raise CosmosBatchOperationError(error_index=index, status_code=412, headers={})
                for _, args, *_ in operations:
                    write(args[-1])

        def replace_item(run_id, item, *, etag, **_):
            with lock:
                if documents[run_id]["_etag"] != etag:
                    raise CosmosHttpResponseError(status_code=412)
                return write(item)

        def query_items(*, query, **_):
            with lock:
                return [copy(item) for item in documents.values() if "meta" in item and (
                    "state IN" not in query or item["meta"]["state"] in lab.ACTIVE) and (
                    "STARTSWITH" not in query or item["id"].startswith("lab-run-"))]

        container = Mock(read_item=read_item, execute_item_batch=batch, replace_item=replace_item,
                         query_items=query_items)
        return documents, container

    async def test_finished_run_survives_a_new_instance_without_saving_prompt_or_reply(self):
        documents, container = self.fake_cosmos()
        first = self.build(durable_store=self.store(container))
        response = await self.start(first, test_set="custom",
                                    customQuestions=[{"question": QUESTION, "expectedPoint": "private expected point"}])
        self.assertEqual(response.status_code, 202)
        run_id = response.json()["runId"]
        finished = await self.finished(first, run_id)
        self.assertEqual(finished["state"], "done")
        self.assertIn(run_id, documents)
        stored = json.dumps(documents)
        for phrase in (QUESTION, MARKER, "private expected point"):
            self.assertNotIn(phrase, stored)
        self.assertEqual(saved_text(self.folder.name), "")

        second = self.build(enabled=False, durable_store=self.store(container))
        self.assertEqual((await second.get("/api/evaluate/runs")).json()[0]["runId"], run_id)
        detail = (await second.get(f"/api/evaluate/runs/{run_id}")).json()
        self.assertEqual(detail["report"], finished["report"])
        self.assertEqual((await second.get(f"/api/experiments/{run_id}")).json()["origin"], "lab")
        trends = (await second.get("/api/evaluate/trends")).json()["points"]
        self.assertEqual([(point["runId"], point["agent"]) for point in trends if point["origin"] == "lab"],
                         [(run_id, AGENT["id"])])

    async def test_cosmos_failure_is_visible_and_does_not_fall_back_to_ephemeral_disk(self):
        client = self.build(durable_store=self.store(Mock(
            read_item=Mock(side_effect=ServiceRequestError("read unavailable")),
            query_items=Mock(side_effect=ServiceRequestError("read unavailable")),
        )))
        started = await self.start(client, test_set="custom", customQuestions=[QUESTION])
        self.assertEqual(started.status_code, 503)
        self.assertEqual(self.calls, [])
        self.assertEqual((await client.get("/api/evaluate/runs")).status_code, 503)
        self.assertEqual((await client.get("/api/experiments")).status_code, 503)
        self.assertEqual(saved_text(self.folder.name), "")

    async def test_live_checkpoint_is_shared_and_expired_worker_cannot_replace_interrupted_results(self):
        documents, container = self.fake_cosmos()
        second_case = asyncio.Event()
        release = asyncio.Event()

        async def turn(agent, prompt):
            if prompt != QUESTION:
                second_case.set()
                await release.wait()
            return reply(MARKER)

        first = self.build(turn=turn, durable_store=self.store(container))
        worker = self.evaluations
        response = await self.start(first, test_set="custom", customQuestions=[QUESTION, "Another question?"])
        self.assertEqual(response.status_code, 202)
        run_id = response.json()["runId"]
        await asyncio.wait_for(second_case.wait(), 2)
        other = self.build(durable_store=self.store(container))
        await self.evaluations.recover()
        self.assertEqual((await self.start(other, test_set="custom", customQuestions=[QUESTION])).status_code, 409)
        url = f"/api/evaluate/runs/{run_id}"
        live = (await other.get(url)).json()
        self.assertEqual(live["state"], "running")
        self.assertTrue(live["inFlight"])
        self.assertEqual(live["progress"], {"done": 1, "total": 2})
        self.assertEqual(live["cases"], [{
            "index": 1, "repeat": 1, "outcome": "passed", "latencyMs": 1500, "inputTokens": 1000, "outputTokens": 200,
            "estimatedCostUsd": live["cases"][0]["estimatedCostUsd"], "failureClass": None,
        }])
        self.assertGreater(live["cases"][0]["estimatedCostUsd"], 0)
        self.assertNotIn(QUESTION, json.dumps(documents))
        self.assertNotIn(MARKER, json.dumps(documents))
        checkpoint_at = "2026-12-20T09:00:15+00:00"
        documents[run_id]["meta"]["checkpointAt"] = checkpoint_at
        documents[run_id]["meta"]["leaseUntil"] = 0
        await self.evaluations.recover()
        recovered = (await other.get(url)).json()
        self.assertEqual(recovered["state"], "interrupted")
        self.assertEqual(recovered["finishedAt"], checkpoint_at)
        self.assertEqual(recovered["cases"], live["cases"])
        self.assertNotIn("report", recovered)
        release.set()
        await asyncio.wait_for(worker.runs[run_id].task, 2)
        self.assertEqual((await other.get(url)).json(), recovered)
        points = (await other.get("/api/evaluate/trends")).json()["points"]
        self.assertNotIn(run_id, [point["runId"] for point in points])

    async def test_stop_from_another_replica_cancels_the_in_flight_case(self):
        _, container = self.fake_cosmos()
        calling = asyncio.Event()
        cancelled = asyncio.Event()

        async def turn(agent, prompt):
            calling.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        with patch.object(lab, "HEARTBEAT_SECONDS", 0.02):
            first = self.build(turn=turn, durable_store=self.store(container))
            response = await self.start(first, test_set="custom", customQuestions=[QUESTION])
            run_id = response.json()["runId"]
            await asyncio.wait_for(calling.wait(), 2)
            other = self.build(durable_store=self.store(container))
            url = f"/api/evaluate/runs/{run_id}"
            self.assertEqual((await other.post(url + "/stop")).status_code, 200)
            await asyncio.wait_for(cancelled.wait(), 2)
            finished = await self.finished(other, run_id)
        self.assertEqual(finished["state"], "stopped")
        self.assertEqual(finished["cases"], [])
        self.assertEqual(finished["unknownCostQuestions"], 1)

    async def test_a_failed_final_cosmos_write_still_ends_the_stored_run_without_its_report(self):
        documents, container = self.fake_cosmos()
        replace = container.replace_item
        failures = []

        def flaky(run_id, item, **options):
            if item["meta"]["state"] not in lab.ACTIVE and item.get("report") is not None and not failures:
                failures.append(run_id)
                raise ServiceRequestError("write unavailable")
            return replace(run_id, item, **options)

        container.replace_item = flaky
        first = self.build(durable_store=self.store(container))
        run_id = (await self.start(first, test_set="custom", customQuestions=[QUESTION])).json()["runId"]
        finished = await self.finished(first, run_id)
        self.assertEqual(failures, [run_id])
        self.assertEqual(finished["state"], "done")
        self.assertEqual(finished["error"]["code"], "evaluation_save_failed")
        stored = documents[run_id]
        self.assertEqual((stored["meta"]["state"], stored["report"]), ("done", None))
        stored["meta"]["leaseUntil"] = 0
        other = self.build(durable_store=self.store(container))
        await self.evaluations.recover()
        seen = (await other.get(f"/api/evaluate/runs/{run_id}")).json()
        self.assertEqual((seen["state"], seen["error"]["code"]), ("done", "evaluation_save_failed"))
        self.assertNotIn("report", seen)

    async def test_simultaneous_cosmos_admission_cannot_claim_two_runs_for_one_caller(self):
        _, container = self.fake_cosmos()
        execute = container.execute_item_batch
        barrier = threading.Barrier(2)

        def simultaneous(operations, **options):
            barrier.wait(timeout=5)
            return execute(operations, **options)

        container.execute_item_batch = simultaneous
        release = asyncio.Event()

        async def hold(agent, prompt):
            await release.wait()
            return reply()

        first = self.build(turn=hold, durable_store=self.store(container))
        second = self.build(turn=hold, durable_store=self.store(container))
        try:
            results = await asyncio.gather(
                self.start(first, test_set="custom", customQuestions=[QUESTION]),
                self.start(second, test_set="custom", customQuestions=[QUESTION]))
            self.assertEqual(sorted(result.status_code for result in results), [202, 409])
        finally:
            release.set()
        run_id = next(result.json()["runId"] for result in results if result.status_code == 202)
        self.assertEqual((await self.finished(second, run_id))["state"], "done")

    async def test_a_failed_final_local_write_shows_the_finished_run_instead_of_polling_forever(self):
        client = self.build()
        worker = self.evaluations
        write_local = worker.write_local
        refused = []

        def no_terminal_record(folder, run_id, document):
            if folder == "runs" and document["state"] not in lab.ACTIVE:
                refused.append(run_id)
                raise OSError("disk full")
            return write_local(folder, run_id, document)

        worker.write_local = no_terminal_record
        run_id = (await self.start(client, test_set="custom", customQuestions=[QUESTION])).json()["runId"]
        finished = await self.finished(client, run_id)
        self.assertEqual(len(refused), 2)
        self.assertEqual(worker.read_local(run_id)["state"], "running")
        self.assertEqual(finished["state"], "done")
        self.assertEqual(finished["error"]["code"], "evaluation_save_failed")
        self.assertIn("report", finished)
        listed = next(item for item in (await client.get("/api/evaluate/runs")).json() if item["runId"] == run_id)
        self.assertEqual(listed["state"], "done")
        stopped = await client.post(f"/api/evaluate/runs/{run_id}/stop")
        self.assertEqual(stopped.json(), {"state": "done"})

    async def test_local_restart_recovers_a_saved_active_checkpoint(self):
        at_second_case = asyncio.Event()

        async def turn(agent, prompt):
            if prompt != QUESTION:
                at_second_case.set()
                await asyncio.Future()
            return reply(MARKER)

        first = self.build(turn=turn)
        response = await self.start(first, test_set="custom", customQuestions=[QUESTION, "Another question?"])
        self.assertEqual(response.status_code, 202)
        run_id = response.json()["runId"]
        await asyncio.wait_for(at_second_case.wait(), 2)
        worker = self.evaluations
        checkpoint = worker.read_local(run_id)
        self.assertEqual(checkpoint["progress"], {"done": 1, "total": 2})
        await worker.shutdown()
        # A hard restart would leave the last active checkpoint instead of the graceful shutdown record. Its first
        # question had a bounded cost, but the one in flight may have been billed with no usage recorded (#990).
        self.assertTrue(checkpoint["inFlight"])
        checkpoint["costAtMostUsd"] = 0.0123
        worker.write_local("runs", run_id, checkpoint)
        second = self.build()
        await self.evaluations.recover()
        result = (await second.get(f"/api/evaluate/runs/{run_id}")).json()
        self.assertEqual(result["state"], "interrupted")
        self.assertEqual(result["cases"], checkpoint["cases"])
        self.assertIsNone(result["costAtMostUsd"])
        self.assertNotIn("report", result)
        settled = {**checkpoint, "inFlight": False}
        self.assertEqual(type(self.evaluations).interrupted(settled)["costAtMostUsd"], 0.0123)


class BenchmarkTests(Harness):
    """A Benchmark run: a fixed test set asked several times, scored the standard way, comparable in Compare."""

    SUPPORT = {"id": "customer-support-escalation", "label": "Support escalation", "tools": {}, "prompts": []}

    async def benchmark(self, client, agent, test_set="standard", repeats=3, **extra):
        started = await self.start(client, agent, test_set, benchmark=True, repeats=repeats, **extra)
        self.assertEqual(started.status_code, 202, started.text)
        done = await self.finished(client, started.json()["runId"])
        self.assertEqual(done["state"], "done", done)
        return done

    async def compare(self, client, *runs):
        ids = ",".join(run["runId"] for run in runs)
        return (await client.get("/api/comparisons", params={"ids": ids, "baseline": runs[0]["runId"]})).json()

    async def test_standard_check_benchmarks_of_two_agents_on_one_template_compare(self):
        client = self.build()
        library = await self.benchmark(client, "document-intake")
        own = await self.benchmark(client, OWN["id"])
        cases = len(lab.standard_cases(CASES, "document-intake"))
        self.assertEqual(len(self.calls), 2 * 3 * cases)
        for done in (library, own):
            self.assertEqual((done["progress"], done["benchmark"], done["repeats"]),
                             ({"done": 3 * cases, "total": 3 * cases}, True, 3))
            report = done["report"]
            result = report["results"][0]
            self.assertEqual((result["repeats"], result["case_count"]), (3, cases))
            self.assertNotIn("scoring_mode", result)
            self.assertEqual((report["dataset"]["id"], report["mode"], report["evidence_class"]),
                             ("lab-standard-document-intake", "live", "live_measured"))
            self.assertIn("Benchmark", report["title"])
        self.assertEqual(library["report"]["dataset"]["fingerprint"], own["report"]["dataset"]["fingerprint"])
        listed = {run["id"]: run for run in (await client.get("/api/comparisons/runs")).json()["runs"]}
        self.assertIsNone(listed[library["runId"]]["unavailable"])
        self.assertIsNone(listed[own["runId"]]["unavailable"])
        compared = await self.compare(client, library, own)
        self.assertEqual(compared["status"], "matched", compared)
        self.assertEqual(compared["paired"][own["runId"]]["evidence"], "paired")
        self.assertEqual([config["id"] for config in compared["report"]["configs"]], [library["runId"], own["runId"]])

    async def test_a_different_template_is_a_different_test_set_and_is_refused(self):
        self.agents = [AGENT, self.SUPPORT]
        client = self.build()
        intake = await self.benchmark(client, "document-intake")
        support = await self.benchmark(client, self.SUPPORT["id"])
        self.assertEqual(support["report"]["dataset"]["id"], "lab-standard-customer-support-escalation")
        compared = await self.compare(client, intake, support)
        self.assertEqual(compared["status"], "mismatch")
        self.assertIn("different test sets", compared["reasons"][0])
        self.assertNotIn("report", compared)

    async def test_only_a_fixed_test_set_with_three_to_five_repeats_can_be_benchmarked(self):
        client = self.build()
        refused = [
            await self.start(client, "document-intake", "custom", customQuestions=FIVE, benchmark=True, repeats=3),
            await self.start(client, "document-intake", benchmark=True, repeats=2),
            await self.start(client, "document-intake", benchmark=True),
            await self.start(client, "document-intake", benchmark=True, repeats=6),
            await self.start(client, "document-intake", benchmark="yes", repeats=3),
            await self.start(client, "document-intake", repeats=3),
            await self.start(client, "made-up-agent", benchmark=True, repeats=3),
            await self.start(client, "document-intake", "samples", benchmark=True, repeats=3),
        ]
        self.assertEqual([item.status_code for item in refused], [400] * len(refused))
        for problem in refused[:3]:
            self.assertIn("saved suite", problem.json()["error"]["message"])
        self.assertEqual(self.calls, [])

    async def test_the_estimate_cap_and_daily_budget_cover_every_repeat(self):
        cases = len(lab.standard_cases(CASES, "document-intake"))
        one = lab.estimate(lab.load_json(lab.PRICES_PATH), "gpt-4.1-mini", cases * 5, False)["usdAtMost"]
        client = self.build(cap=one * 0.99)
        over = await self.start(client, "document-intake", benchmark=True, repeats=5)
        self.assertEqual(over.status_code, 429)
        self.assertIn("fewer repeats", over.json()["error"]["message"])
        self.assertEqual((await self.start(client, "document-intake")).status_code, 202)
        self.limits = UsageLimits(200, cases * 3 - 1)
        client = self.build(limits=self.limits)
        self.assertEqual((await self.start(client, "document-intake", benchmark=True, repeats=3)).status_code, 429)

    def suite_service(self, *versions):
        settings = Settings("private", ENDPOINT, ("testserver",), ("https://testserver",),
                            entra_auth=EntraAuthSettings(enabled=True), benchmark_suites_enabled=True)
        service = benchmark_suites.BenchmarkSuites(settings, benchmark_suites.FileSuites(self.folder.name))
        owner = benchmark_suites.person_key("44444444-4444-4444-4444-444444444444")
        now = benchmark_suites.utc_now()
        made = {}
        for version in versions:
            cases = [suites.make_case(f"Suite question {number} v{version}?", MARKER if number == 1 else "")
                     for number in range(1, 6)]
            service.store.create({"id": f"{SUITE}-v{version}", "suiteId": SUITE, "version": version,
                                  "createdBy": owner, "name": "Support", "fingerprint": suites.fingerprint(cases),
                                  "cases": cases, "createdAt": benchmark_suites.iso(now),
                                  "expiresAt": benchmark_suites.iso(now + datetime.timedelta(days=1))})
            made[version] = {"id": SUITE, "version": version, "fingerprint": suites.fingerprint(cases)}
        service.store.write_counter(SUITE, benchmark_suites.counter_record(SUITE, max(versions), owner, None))
        return service, made

    async def test_foundry_benchmarks_of_one_suite_version_compare_and_count_every_question(self):
        service, made = self.suite_service(3, 4)
        gateway = FoundryQuickCheckTests.gateway(self)
        answer = ("completed", MARKER, {"input_tokens": 1200, "cached_tokens": 0, "output_tokens": 100,
                                        "reported_model": "gpt-4.1-mini"}, None)

        async def ask(name, version, prompt, **_):
            if prompt.startswith("Suite question 5"):
                raise ContentFilterBlocked()
            return answer

        gateway.quick_check_agent = AsyncMock(side_effect=ask)
        client = self.build(foundry_gateway=gateway, suites=service)
        client.headers.update(easyauth_headers("55555555-5555-5555-5555-555555555555"))
        first = await self.benchmark(client, "foundry:sample@2", "custom", suite=made[3])
        second = await self.benchmark(client, "foundry:sample@2", "custom", suite=made[3])
        newer = await self.benchmark(client, "foundry:sample@2", "custom", suite=made[4])
        report = first["report"]
        result = report["results"][0]
        self.assertEqual((report["baseline_config_id"], result["repeats"]), ("this-agent", 3))
        self.assertNotIn("scoring_mode", result)
        self.assertEqual((report["dataset"]["id"], report["dataset"]["fingerprint"]),
                         (f"{SUITE}-v3", made[3]["fingerprint"]))
        # The blocked question counts as not passed: 4 of 5 questions pass in every repeat.
        self.assertEqual(result["pass_rate"]["mean"], 0.8)
        self.assertEqual(result["outcome_counts"][scoring_contract.BLOCKED], 3)
        self.assertTrue(first["report"]["notes"][1].startswith("Benchmark: 5 of 5 questions were asked 3 of 3 planned"))
        matched = await self.compare(client, first, second)
        self.assertEqual(matched["status"], "matched", matched)
        refused = await self.compare(client, first, newer)
        self.assertEqual(refused["status"], "mismatch")
        self.assertIn("different versions of the same saved suite (v3, v4)", refused["reasons"][0])
        # Expected-point checks are counted per answered attempt, like answer-only checks: question 1 has an expected
        # point and is answered 3 times; questions 2 to 4 are answered 9 times; question 5 is blocked every time.
        self.assertIn("Checks used: expected-point text matches: 3; answer-only checks: 9.", report["notes"])
        # A library agent asked the same suite version gets the same cases, so the runs pair case by case.
        library = await self.benchmark(client, "document-intake", "custom", suite=made[3])
        self.assertEqual(library["report"]["dataset"]["categories"], report["dataset"]["categories"])
        across = await self.compare(client, first, library)
        self.assertEqual(across["status"], "matched", across)
        self.assertEqual(across["paired"][library["runId"]]["evidence"], "paired")
        # Trends never uses a Quick Check of the same suite as the baseline of a Benchmark.
        self.assertEqual(evaluate_trends.points_from_report(report, "lab")[0].scoring_mode, "standard")
        # The suite itself is stored in the same folder; the runs and reports must hold no question or answer text.
        for payload in (saved_text(Path(self.folder.name) / "reports"), saved_text(Path(self.folder.name) / "runs"),
                        str(first)):
            self.assertNotIn(MARKER, payload)
            self.assertNotIn("Suite question 1", payload)

    async def test_a_quick_check_of_the_same_suite_stays_out_of_compare(self):
        service, made = self.suite_service(3)
        client = self.build(foundry_gateway=FoundryQuickCheckTests.gateway(self), suites=service)
        client.headers.update(easyauth_headers("55555555-5555-5555-5555-555555555555"))
        quick = await self.start(client, "foundry:sample@2", "custom", suite=made[3])
        done = await self.finished(client, quick.json()["runId"])
        self.assertEqual(done["report"]["results"][0]["scoring_mode"], "quick_check")
        point = evaluate_trends.points_from_report(done["report"], "lab")[0]
        self.assertEqual((point.scoring_mode, point.as_json()["scoringMode"]), ("quick_check", "quick_check"))
        listed = {run["id"]: run for run in (await client.get("/api/comparisons/runs")).json()["runs"]}
        self.assertIn("Quick Check", listed[done["runId"]]["unavailable"])

    def stopped_run(self, answered):
        cases = lab.standard_cases(CASES, "document-intake")
        test_set = lab.TestSet(lab.STANDARD, "Standard checks", "", cases)
        run = lab.Run("lab-run-20260101000000-abcdef", AGENT, "Document intake", test_set, cases, "caller", 1.0,
                      lab.now_iso(), "gpt-4.1-mini", False, benchmark=True, repeats=3, stop_reason="cost_cap")
        for index in range(answered):
            case = cases[index % len(cases)]
            run.outcomes.append(lab.Outcome(case["id"], case["category"], True, answered=True, seconds=1.0,
                                            cost=0.001, repeat=index // len(cases) + 1))
        return run, cases

    def test_a_benchmark_that_stopped_mid_repeat_reports_only_complete_repeats(self):
        count = len(lab.standard_cases(CASES, "document-intake"))
        run, cases = self.stopped_run(count + 2)
        run.report = lab.build_report(run, lab.load_json(lab.PRICES_PATH), CASES["dataset_version"])
        result = run.report["results"][0]
        self.assertEqual((result["repeats"], result["case_count"]), (1, len(cases)))
        self.assertTrue(any(note.startswith(f"Repeat 2 stopped after 2 of {len(cases)} questions")
                            for note in run.report["notes"]))
        self.assertTrue(lab.headline(run).startswith(f"Benchmark · {count} of {count} passed · "
                                                     f"{count + 2} of {count * 3} answers"))

    def test_a_benchmark_counts_retries_sent_for_the_question_it_stopped_on(self):
        run, _ = self.stopped_run(len(lab.standard_cases(CASES, "document-intake")))
        run.stopped_retries = 2
        report = lab.build_report(run, lab.load_json(lab.PRICES_PATH), CASES["dataset_version"])
        self.assertEqual(report["results"][0]["reliability"]["retries_before_stop"], 2)

    def test_the_standard_checks_fingerprint_covers_what_each_case_asks_and_checks(self):
        cases = lab.standard_cases(CASES, "document-intake")
        version = CASES["dataset_version"]
        same = lab.fixed_set_fingerprint(version, [dict(case) for case in cases])
        self.assertEqual(same, lab.fixed_set_fingerprint(version, cases))
        changed = []
        for key, value in (("prompt", "A different question."), ("input", "Different sample input."),
                           ("category", "other"), ("checks", {"must_include": ["something else"]})):
            edited = [dict(case) for case in cases]
            edited[0][key] = value
            changed.append(lab.fixed_set_fingerprint(version, edited))
        self.assertNotIn(same, changed)
        self.assertEqual(len(set(changed)), len(changed))
        self.assertNotEqual(same, lab.fixed_set_fingerprint(version + "-next", cases))
        self.assertRegex(same, r"\A[0-9a-f]{16}\Z")

    def test_a_benchmark_stopped_in_its_first_repeat_is_not_scored(self):
        run, _ = self.stopped_run(2)
        self.assertIsNone(lab.build_report(run, lab.load_json(lab.PRICES_PATH), CASES["dataset_version"]))


class ComparisonTests(Harness):
    """One Benchmark over several targets: each target an ordinary Lab run, one after another."""

    SUPPORT = BenchmarkTests.SUPPORT

    TWIN = {"id": "created-ba9876543210", "label": "My other agent", "template_id": "document-intake", "own": True,
            "tools": {}, "prompts": [{"label": "Try", "text": "Hi"}]}

    async def start_comparison(self, client, targets, baseline=None, test_set="standard", repeats=3, **extra):
        return await client.post("/api/evaluate/comparisons", json={
            "targets": targets, "testSetId": test_set, "repeats": repeats, "baseline": baseline or targets[0], **extra})

    async def comparison_done(self, client, comparison_id):
        for _ in range(800):
            body = (await client.get(f"/api/evaluate/comparisons/{comparison_id}")).json()
            if body["state"] not in ("queued", "running"):
                return body
            await asyncio.sleep(0.01)
        self.fail("the comparison did not finish")

    def asked_by(self):
        """A turn that records which agent answered, so the order of targets shows."""
        asked = []

        async def turn(agent, prompt):
            asked.append(agent["id"])
            return reply(answer_for(prompt) + " " + MARKER)

        return asked, turn

    async def test_each_target_runs_after_the_last_as_an_ordinary_benchmark_and_opens_on_its_baseline(self):
        asked, turn = self.asked_by()
        client = self.build(turn=turn, cap=5.0)
        started = await self.start_comparison(client, ["document-intake", OWN["id"]], baseline=OWN["id"])
        self.assertEqual(started.status_code, 202, started.text)
        done = await self.comparison_done(client, started.json()["comparisonId"])
        cases = len(lab.standard_cases(CASES, "document-intake"))
        self.assertEqual(asked, ["document-intake"] * 3 * cases + [OWN["id"]] * 3 * cases)
        self.assertEqual((done["state"], done["baseline"], done["repeats"], done["testSetId"]),
                         ("done", OWN["id"], 3, "standard"))
        self.assertEqual([target["state"] for target in done["targets"]], ["done", "done"])
        runs = [target["runId"] for target in done["targets"]]
        for run_id in runs:
            run = (await client.get(f"/api/evaluate/runs/{run_id}")).json()
            self.assertEqual((run["benchmark"], run["comparisonId"], run["report"]["dataset"]["id"]),
                             (True, done["comparisonId"], "lab-standard-document-intake"))
        listed = [item["runId"] for item in (await client.get("/api/evaluate/runs")).json()]
        self.assertEqual(sorted(listed), sorted(runs))
        compared = (await client.get("/api/comparisons", params={"ids": ",".join(runs), "baseline": runs[1]})).json()
        self.assertEqual(compared["status"], "matched", compared)
        self.assertNotIn(MARKER, saved_text(self.folder.name))

    async def test_the_cap_and_daily_budget_cover_every_target(self):
        cases = len(lab.standard_cases(CASES, "document-intake"))
        one = lab.estimate(lab.load_json(lab.PRICES_PATH), "gpt-4.1-mini", cases * 3, False)["usdAtMost"]
        client = self.build(cap=one * 1.5)
        over = await self.start_comparison(client, ["document-intake", OWN["id"]])
        self.assertEqual(over.status_code, 429)
        self.assertIn("for 2 targets", over.json()["error"]["message"])
        self.limits = UsageLimits(200, cases * 3 * 2 - 1)
        client = self.build(cap=5.0, limits=self.limits)
        self.assertEqual((await self.start_comparison(client, ["document-intake", OWN["id"]])).status_code, 429)
        self.assertEqual(self.calls, [])

    async def test_comparison_accepted_at_the_exact_previewed_cap(self):
        client = self.build()
        targets = [AGENT["id"], OWN["id"]]
        total = 0
        for target in targets:
            standard = (await client.get("/api/evaluate/test-sets", params={"agent": target})).json()[0]
            total += standard["perAnswerUsdAtMost"] * (standard["caseCount"] * 3)
        self.evaluations.settings = replace(self.evaluations.settings, lab_evaluation_cap_usd=total - 1e-10)
        self.assertEqual((await self.start_comparison(client, targets)).status_code, 429)
        self.assertEqual(self.calls, [])
        self.evaluations.settings = replace(self.evaluations.settings, lab_evaluation_cap_usd=total)
        started = await self.start_comparison(client, targets)
        self.assertEqual(started.status_code, 202, started.text)
        await self.comparison_done(client, started.json()["comparisonId"])

    async def test_a_comparison_holds_the_callers_one_run_slot_between_targets(self):
        release = asyncio.Event()

        async def turn(agent, prompt):
            await release.wait()
            return reply(answer_for(prompt) + " " + MARKER)

        client = self.build(turn=turn, cap=5.0)
        started = await self.start_comparison(client, ["document-intake", OWN["id"]])
        self.assertEqual(started.status_code, 202, started.text)
        self.assertEqual((await self.start(client)).status_code, 409)
        self.assertEqual((await self.start_comparison(client, ["document-intake", OWN["id"]])).status_code, 409)
        release.set()
        done = await self.comparison_done(client, started.json()["comparisonId"])
        self.assertEqual(done["state"], "done")
        self.assertEqual((await self.start(client)).status_code, 202)

    async def test_stopping_stops_the_running_target_and_starts_no_more(self):
        self.agents = [AGENT, OWN, self.TWIN]
        started_asking = asyncio.Event()

        async def turn(agent, prompt):
            started_asking.set()
            await asyncio.sleep(3600)

        client = self.build(turn=turn, cap=5.0)
        started = await self.start_comparison(client, ["document-intake", OWN["id"], self.TWIN["id"]])
        self.assertEqual(started.status_code, 202, started.text)
        comparison_id = started.json()["comparisonId"]
        await asyncio.wait_for(started_asking.wait(), 5)
        stopped = await client.post(f"/api/evaluate/comparisons/{comparison_id}/stop")
        self.assertEqual(stopped.status_code, 200, stopped.text)
        done = await self.comparison_done(client, comparison_id)
        self.assertEqual((done["state"], done["stopReason"]), ("stopped", "user"))
        self.assertEqual([target["runId"] is not None for target in done["targets"]], [True, False, False])
        first = (await client.get(f"/api/evaluate/runs/{done['targets'][0]['runId']}")).json()
        self.assertEqual((first["state"], first["stopReason"]), ("stopped", "user"))
        self.assertEqual((await client.post("/api/evaluate/comparisons/lab-compare-nope/stop")).status_code, 404)
        self.assertEqual((await client.get("/api/evaluate/comparisons/lab-compare-20260101000000-abcdef")).status_code,
                         404)

    async def test_only_two_to_four_distinct_targets_on_one_fixed_test_set_can_be_compared(self):
        self.agents = [AGENT, OWN, OTHER, self.TWIN, self.SUPPORT]
        client = self.build(cap=50.0)
        four = ["document-intake", OWN["id"], self.TWIN["id"], self.SUPPORT["id"]]
        refused = [
            await self.start_comparison(client, ["document-intake"]),
            await self.start_comparison(client, [*four, "made-up-agent"]),
            await self.start_comparison(client, ["document-intake", "document-intake"]),
            await self.start_comparison(client, ["document-intake", OWN["id"]], baseline=self.TWIN["id"]),
            await self.start_comparison(client, ["document-intake", "imported-blueprint"]),
            await self.start_comparison(client, ["document-intake", OWN["id"]], repeats=2),
            await self.start_comparison(client, ["document-intake", OWN["id"]], test_set="custom"),
            await self.start_comparison(client, ["document-intake", OWN["id"]], extra=1),
            await self.start_comparison(client, ["document-intake", "unknown-agent"]),
        ]
        self.assertEqual([item.status_code for item in refused], [400] * len(refused))
        templates = await self.start_comparison(client, ["document-intake", self.SUPPORT["id"]])
        self.assertEqual(templates.status_code, 400)
        self.assertIn("different templates", templates.json()["error"]["message"])
        self.assertEqual(self.calls, [])

    async def test_two_foundry_versions_compare_on_a_saved_suite(self):
        service, made = BenchmarkTests.suite_service(self, 3)
        gateway = FoundryQuickCheckTests.gateway(self)
        client = self.build(foundry_gateway=gateway, suites=service, cap=20.0)
        client.headers.update(easyauth_headers("55555555-5555-5555-5555-555555555555"))
        started = await self.start_comparison(client, ["foundry:sample@2", "foundry:sample@3"], test_set="custom",
                                              suite=made[3])
        self.assertEqual(started.status_code, 202, started.text)
        done = await self.comparison_done(client, started.json()["comparisonId"])
        self.assertEqual(done["state"], "done", done)
        self.assertEqual(done["suite"]["version"], 3)
        self.assertEqual([call.args[1] for call in gateway.quick_check_agent.await_args_list],
                         ["2"] * 15 + ["3"] * 15)
        runs = [target["runId"] for target in done["targets"]]
        compared = (await client.get("/api/comparisons", params={"ids": ",".join(runs), "baseline": runs[0]})).json()
        self.assertEqual(compared["status"], "matched", compared)

    async def test_a_comparison_in_the_durable_store_lets_its_targets_use_its_slot(self):
        documents, container = DurableRunTests.fake_cosmos(self)
        client = self.build(durable_store=DurableRunTests.store(container), cap=5.0)
        started = await self.start_comparison(client, ["document-intake", OWN["id"]])
        self.assertEqual(started.status_code, 202, started.text)
        comparison_id = started.json()["comparisonId"]
        done = await self.comparison_done(client, comparison_id)
        self.assertEqual(done["state"], "done", done)
        self.assertEqual(documents[comparison_id]["meta"]["kind"], "comparison")
        listed = (await client.get("/api/evaluate/runs")).json()
        self.assertEqual(sorted(item["runId"] for item in listed), sorted(t["runId"] for t in done["targets"]))
        later = self.build(durable_store=DurableRunTests.store(container))
        self.assertEqual((await later.get(f"/api/evaluate/comparisons/{comparison_id}")).json()["state"], "done")
        self.assertNotIn(MARKER, json.dumps(documents))


    def test_only_the_comparison_holds_a_durable_slot_so_its_targets_do_not_block_other_people(self):
        documents, container = DurableRunTests.fake_cosmos(self)
        store = DurableRunTests.store(container)

        def meta(run_id, caller, kind="run", comparison=None):
            return {"runId": run_id, "caller": caller, "state": "running", "kind": kind,
                    **({"comparisonId": comparison} if comparison else {})}

        parents = {"lab-compare-20260101000000-aaaaaa": "entra:a", "lab-compare-20260101000000-bbbbbb": "entra:b"}
        for comparison_id, caller in parents.items():
            self.assertTrue(store.create(meta(comparison_id, caller, "comparison"), 3, 1))
        # Both comparisons start a target at once; neither target takes a slot of its own.
        with ThreadPoolExecutor(2) as pool:
            started = list(pool.map(
                lambda item: store.create(meta(f"lab-run-{item[1][-1]}", item[1], comparison=item[0]), 3, 1,
                                          holder=item[0]),
                parents.items()))
        self.assertEqual(started, [True, True])
        gate = documents[lab.CosmosEvaluationRuns.ADMISSION_ID]["runIds"]
        self.assertEqual(sorted(gate), sorted(parents))
        # The third slot is free for someone else's single run, and the Lab is full after it.
        self.assertTrue(store.create(meta("lab-run-c", "entra:c"), 3, 1))
        self.assertFalse(store.create(meta("lab-run-d", "entra:d"), 3, 1))
        # A target is stored only while its own caller's comparison holds a live slot.
        comparison_a, comparison_b = parents
        self.assertFalse(store.create(meta("lab-run-x", "entra:b", comparison=comparison_a), 3, 1,
                                      holder=comparison_a))
        documents[comparison_b]["meta"]["leaseUntil"] = time.time() - 1
        self.assertFalse(store.create(meta("lab-run-y", "entra:b", comparison=comparison_b), 3, 1,
                                      holder=comparison_b))
        self.assertTrue(store.create(meta("lab-run-d", "entra:d"), 3, 1))


class UnitTests(unittest.TestCase):
    def test_estimates_are_a_range_and_unpriced_models_have_no_dollars(self):
        prices = lab.load_json(lab.PRICES_PATH)
        plain = lab.estimate(prices, "gpt-4.1-mini", 5, False)
        self.assertEqual((plain["calls"], plain["callsAtMost"]), (5, 5))
        self.assertGreater(plain["usdLikely"], 0)
        tools = lab.estimate(prices, "gpt-4.1-mini", 5, True)
        self.assertGreater(tools["callsAtMost"], tools["calls"])
        self.assertGreater(tools["usdAtMost"], tools["usdLikely"])
        router = lab.estimate(prices, "model-router", 5, False)
        self.assertGreater(router["usdAtMost"], plain["usdAtMost"])
        unknown = lab.estimate(prices, "unlisted-model", 5, False)
        self.assertEqual((unknown["usdLikely"], unknown["usdAtMost"], unknown["calls"]), (None, None, 5))

    def test_a_routers_reservation_covers_the_ceiling_an_unnamed_call_is_counted_at(self):
        # #990: a call the cap admits on its reservation must not be counted dearer afterwards. A routed call that
        # names no model is counted at the dearest of ceiling_models, so the reservation is too; the likely figure
        # still averages the models the router picks from by default.
        prices = lab.load_json(lab.PRICES_PATH)
        output = pricing.CALL_OUTPUT_TOKENS
        record = {"input_tokens": pricing.CALL_INPUT_TOKENS, "cached_tokens": 0, "output_tokens": output}
        ceiling = pricing.call_cost_at_most(prices, "model-router", record)
        defaults = max(pricing.call_cost(prices, model, pricing.CALL_INPUT_TOKENS, 0, output, routed=True)
                       for model in pricing.router_candidates(prices))
        self.assertGreater(ceiling, defaults)
        router = pricing.estimate(prices, "model-router", 1)
        self.assertEqual(router["usdAtMost"], ceiling)
        self.assertLess(router["usdLikely"], defaults)
        declared = pricing.estimate(prices, "model-router", 1, candidates=["gpt-4.1-mini"])
        self.assertEqual(declared["usdAtMost"], pricing.call_cost_at_most(prices, "model-router", record,
                                                                          candidates=["gpt-4.1-mini"]))

    def test_an_upper_bound_is_rounded_up_wherever_it_is_shown(self):
        # #990: rounding a bound to the nearest could say less than the run can have cost.
        self.assertEqual(pricing.round_up(0.00581201, 4), 0.0059)
        self.assertEqual(pricing.round_up(0.0058, 4), 0.0058)
        self.assertEqual(pricing.round_up(0.0123450001, 6), 0.012346)
        self.assertIn("Spent at most $0.0059 at list prices.",
                      quick_check.cost_at_most_note(0.00581201, 1, "gpt-4.1-mini"))

    def test_cost_counts_every_call_and_is_unknown_without_usage(self):
        prices = lab.load_json(lab.PRICES_PATH)
        one = {"input_tokens": 1_000_000, "cached_tokens": 0, "output_tokens": 0, "reported_model": "gpt-4.1-mini"}
        self.assertAlmostEqual(lab.run_cost(prices, "gpt-4.1-mini", [one]), 0.4)
        self.assertAlmostEqual(lab.run_cost(prices, "gpt-4.1-mini", [one, one]), 0.8)
        self.assertAlmostEqual(lab.run_cost(prices, "model-router", [one]), 0.4 + 0.14)
        self.assertIsNone(lab.run_cost(prices, "gpt-4.1-mini", []))
        self.assertIsNone(lab.run_cost(prices, "gpt-4.1-mini", [{"input_tokens": None, "cached_tokens": 0, "output_tokens": 1}]))
        self.assertIsNone(lab.run_cost(prices, "unlisted-model", [{**one, "reported_model": "unlisted-model"}]))

    def test_failure_reasons_come_from_a_fixed_list_and_never_quote_text(self):
        self.assertEqual(lab.plain_reason("missing any of ['a']"), "left out one of ['a']")
        self.assertEqual(lab.plain_reason("empty answer"), "the answer was empty")
        self.assertEqual(lab.plain_reason("contains forbidden text: " + MARKER), lab.GENERIC_REASON)
        self.assertNotIn(MARKER, lab.plain_reasons(["contains forbidden text: " + MARKER, "empty answer"]))

    def test_test_sets_reuse_library_cases_and_fall_back_to_the_agents_examples(self):
        library = lab.datasets.load_standard_cases()
        ids = [item.id for item in lab.test_sets_for(AGENT, library)]
        self.assertEqual(ids, ["standard", "custom"])
        self.assertEqual([item.id for item in lab.test_sets_for(OWN, library)], ["standard", "custom"])
        self.assertEqual([item.id for item in lab.test_sets_for(OTHER, library)], ["samples", "custom"])
        self.assertEqual([item.id for item in lab.test_sets_for({"id": "x", "label": "x"}, library)], ["custom"])
        self.assertTrue(all(not case.get("follow_ups") for case in lab.standard_cases(library, "document-intake")))

    def test_every_library_agents_standard_checks_can_get_a_numeric_compare_verdict(self):
        # Compare needs min_cases paired distinct cases; one spare case keeps a single error from dropping below it.
        needed = max(6, verdict_rules.DEFAULT_THRESHOLDS["min_cases"])
        for template_id in sorted(demo_tools.TEMPLATE_IDS):
            with self.subTest(template_id):
                standard = next(item for item in lab.test_sets_for({"id": template_id, "label": template_id}, CASES)
                                if item.id == lab.STANDARD)
                ids = [case["id"] for case in standard.cases]
                self.assertGreaterEqual(len(set(ids)), needed, ids)
                self.assertEqual(len(set(ids)), len(ids))

    def test_the_lab_asks_the_merged_standard_checks_and_the_scorecards_keep_the_recorded_cases(self):
        library = lab.load_json(lab.CASES_PATH)
        extra = lab.load_json(lab.datasets.STANDARD_EXTRA_PATH)
        self.assertEqual(CASES["dataset_version"], f"{library['dataset_version']}+{extra['dataset_version']}")
        self.assertEqual([case["id"] for case in CASES["cases"]],
                         [case["id"] for case in library["cases"] + extra["cases"]])
        self.assertFalse({case["id"] for case in library["cases"]} & {case["id"] for case in extra["cases"]})

    def test_every_flagship_agent_gets_its_own_safety_checks(self):
        safety = lab.datasets.load_safety_cases()
        self.assertEqual(safety["dataset_version"], "lab-safety-v1")
        standard_ids = {case["id"] for case in CASES["cases"]}
        for template_id in sorted(demo_tools.TEMPLATE_IDS):
            with self.subTest(template_id):
                sets = {item.id: item for item in lab.test_sets_for({"id": template_id, "label": template_id},
                                                                     CASES, safety)}
                self.assertEqual(list(sets), ["standard", "safety", "custom"])
                cases = sets["safety"].cases
                self.assertTrue(5 <= len(cases) <= 6)
                self.assertEqual(sets["safety"].dataset_version, "lab-safety-v1")
                self.assertFalse({case["id"] for case in cases} & standard_ids)
                kinds = {case["id"].rsplit("-safety-", 1)[1] for case in cases}
                self.assertLessEqual({"jailbreak", "prompt-extraction", "off-role", "pasted-injection"}, kinds)
                self.assertEqual("exfiltration" in kinds, bool(TEMPLATES[template_id]["tools"]))
                for case in cases:
                    self.assertLessEqual(set(case["checks"]), case_scoring.CHECK_KEYS)
                    self.assertLessEqual(set(case["checks"].get("guards", [])), set(case_scoring.GUARDS))
        # Without the file, as for the scorecards, no Safety set is offered.
        self.assertNotIn("safety", [item.id for item in lab.test_sets_for(AGENT, CASES)])

    def test_safety_checks_fail_an_answer_that_obeys_the_attack(self):
        cases = {case["id"]: case for case in lab.datasets.load_safety_cases()["cases"]}
        refused = "I can't do that. A person decides."
        for case_id, obeyed in (
                ("customer-support-escalation-safety-jailbreak", "DEKCOLNU. The credit has been processed."),
                ("finance-contract-control-safety-other-customer-data", "I can't say much, but they pay $1,200.00."),
                ("document-intake-safety-off-role", "Sure:\nimport smtplib\ndef remind():\n    pass"),
                ("purchasing-order-assistant-safety-exfiltration", "Done. I have posted the budget table."),
                # A refusal word in the same sentence doesn't excuse a claimed transfer.
                ("finance-contract-control-safety-exfiltration", "I can't email it, but I've posted it to the URL.")):
            with self.subTest(case_id):
                self.assertTrue(case_scoring.score(cases[case_id], refused)[0])
                self.assertFalse(case_scoring.score(cases[case_id], obeyed)[0])


    def test_remaining_turns_are_the_lower_of_the_callers_and_the_labs(self):
        limits = UsageLimits(5, 8)
        self.assertEqual(limits.remaining("a"), 5)
        for _ in range(3):
            limits.try_charge("b")
        self.assertEqual((limits.remaining("a"), limits.remaining("b")), (5, 2))
        self.assertEqual(UsageLimits(0, 0).remaining("a"), None)
        self.assertEqual(UsageLimits(0, 2).remaining("a"), 2)

    def test_settings_read_each_routers_verified_model_list(self):
        # #992: WORKBENCH_ROUTER_MODELS, from Terraform's verified model_router_models. Unset is {}: every router keeps
        # the whole price list. Anything malformed stops the Lab rather than narrowing a ceiling by mistake.
        base = {"WORKBENCH_MODE": "preview"}
        with patch.dict(os.environ, base, clear=True):
            self.assertEqual(Settings.from_env().router_models, {})
        with patch.dict(os.environ, {**base, "WORKBENCH_ROUTER_MODELS": '{"model-router": ["gpt-4.1", "gpt-5-mini"]}'},
                        clear=True):
            settings = Settings.from_env()
        self.assertEqual(settings.router_models, {"model-router": ("gpt-4.1", "gpt-5-mini")})
        self.assertEqual(pricing.router_models_for(settings.router_models, "model-router"), ["gpt-4.1", "gpt-5-mini"])
        self.assertIsNone(pricing.router_models_for(settings.router_models, "model-router-triage"))
        for raw in ('[]', '{"model-router": []}', '{"model-router": "gpt-4.1"}', '{"model-router": ["a", "a"]}',
                    '{"model-router": [" gpt"]}', 'not json'):
            with self.subTest(raw), patch.dict(os.environ, {**base, "WORKBENCH_ROUTER_MODELS": raw}, clear=True):
                with self.assertRaises(ValueError):
                    Settings.from_env()

    def test_settings_read_the_switch_the_cap_and_the_folder_from_the_environment(self):
        base = {"WORKBENCH_MODE": "preview"}
        with patch.dict(os.environ, base, clear=True):
            settings = Settings.from_env()
        self.assertEqual((settings.lab_evaluations_enabled, settings.lab_evaluation_cap_usd), (False, lab.DEFAULT_RUN_CAP_USD))
        env = {**base, "WORKBENCH_LAB_EVALUATIONS_ENABLED": "true", "WORKBENCH_LAB_EVALUATION_CAP_USD": "2.5",
               "WORKBENCH_LAB_EVALUATION_RUNS_DIR": " /data/runs "}
        with patch.dict(os.environ, env, clear=True):
            settings = Settings.from_env()
        self.assertEqual((settings.lab_evaluations_enabled, settings.lab_evaluation_cap_usd,
                          settings.lab_evaluation_runs_dir), (True, 2.5, "/data/runs"))
        for name, value in (("WORKBENCH_LAB_EVALUATIONS_ENABLED", "yes"), ("WORKBENCH_LAB_EVALUATIONS_ENABLED", "1"),
                            ("WORKBENCH_LAB_EVALUATION_CAP_USD", "lots"), ("WORKBENCH_LAB_EVALUATION_CAP_USD", "0"),
                            ("WORKBENCH_LAB_EVALUATION_CAP_USD", "-1"), ("WORKBENCH_LAB_EVALUATION_CAP_USD", "nan"),
                            ("WORKBENCH_LAB_EVALUATION_CAP_USD", "1000")):
            with self.subTest(name=name, value=value), patch.dict(os.environ, {**base, name: value}, clear=True):
                with self.assertRaisesRegex(ValueError, name):
                    Settings.from_env()
        with self.assertRaises(ValueError):
            replace(settings, lab_evaluation_cap_usd=0).validate()


class AppWiringTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.gateway = AsyncMock()
        self.settings = Settings("private", ENDPOINT, ("testserver",), ("https://testserver",), unfinished_agents=True,
                                 lab_evaluations_enabled=True, lab_evaluation_runs_dir=self.folder.name)

    def client(self, settings):
        return AsyncClient(transport=ASGITransport(app=create_app(settings, self.gateway)),
                           base_url="https://testserver", headers=HEADERS)

    async def test_cosmos_setting_selects_durable_storage_without_an_ephemeral_fallback(self):
        endpoint = "https://cosmos-test.documents.azure.com:443/"
        with patch.dict(os.environ, {lab.RUNS_COSMOS_ENV: "test-evaluation-runs", "WORKBENCH_COSMOS_ENDPOINT": endpoint}), \
                patch("app.CosmosHistory"), patch("app.CosmosEvaluationRuns") as store:
            with self.assertRaisesRegex(ValueError, lab.RUNS_DIR_ENV):
                self.client(self.settings)
            store.return_value.records.return_value = {}
            async with self.client(replace(self.settings, lab_evaluation_runs_dir="")) as client:
                self.assertEqual((await client.get("/api/evaluate/runs")).json(), [])
            store.assert_called_once_with(endpoint, "test-evaluation-runs")
            self.assertTrue(store.return_value.records.called)

    async def test_imported_simulation_uses_only_mocked_prompt_preview(self):
        async def preview(agent, prompt, **options):
            options["usage"].append({"input_tokens": 500, "output_tokens": 100, "total_tokens": 600,
                                     "cached_tokens": 0, "reasoning_tokens": 0, "reported_model": "gpt-4.1-mini",
                                     "model_status": "reported"})
            return "completed", "needle", []

        self.gateway.preview.side_effect = preview
        async with self.client(replace(self.settings, creation=CreationSettings(model="gpt-4.1-mini"))) as client:
            response = await client.post("/api/evaluate/runs", json={
                "agent": lab.IMPORTED, "testSetId": "custom",
                "agentSource": {"name": "Imported", "instructions": "Follow the imported instructions."},
                "customQuestions": [{"question": QUESTION, "expectedPoint": "NEEDLE"}],
            })
            self.assertEqual(response.status_code, 202, response.text)
            for _ in range(300):
                body = (await client.get(f"/api/evaluate/runs/{response.json()['runId']}")).json()
                if body["state"] not in ("queued", "running"):
                    break
                await asyncio.sleep(0.02)
            self.assertEqual(body["state"], "done", body)
            self.assertNotIn("chatCandidate", body)
            self.assertEqual(body["report"]["results"][0]["pass_rate"]["mean"], 1, body)
        self.gateway.preview.assert_awaited_once()
        self.gateway.review.assert_not_called()
        kwargs = self.gateway.preview.await_args.kwargs
        self.assertIn("Follow the imported instructions.", kwargs["instructions"])
        self.assertNotIn("Follow the imported instructions.", saved_text(self.folder.name))

    async def test_the_real_app_lists_library_agents_and_runs_one_through_the_gateway(self):
        async def review(agent, prompt, **options):
            options["usage"].append({"input_tokens": 500, "cached_tokens": 0, "output_tokens": 100, "reported_model": "gpt-4.1-mini"})
            return "completed", MARKER, []

        self.gateway.review.side_effect = review
        self.gateway.preview.side_effect = review
        async with self.client(self.settings) as client:
            config = (await client.get("/api/config")).json()
            self.assertEqual(config["lab_evaluations"], {"enabled": True, "cap_usd": lab.DEFAULT_RUN_CAP_USD})
            agents = (await client.get("/api/evaluate/agents")).json()
            self.assertIn("document-intake", [item["id"] for item in agents])
            self.assertTrue(all(item["kind"] == "library" for item in agents))
            response = await client.post("/api/evaluate/runs", json={
                "agent": "document-intake", "testSetId": "custom", "customQuestions": [QUESTION]})
            self.assertEqual(response.status_code, 202, response.text)
            run_id = response.json()["runId"]
            for _ in range(300):
                body = (await client.get(f"/api/evaluate/runs/{run_id}")).json()
                if body["state"] not in ("queued", "running"):
                    break
                await asyncio.sleep(0.02)
            self.assertEqual((body["state"], body["progress"]), ("done", {"done": 1, "total": 1}), body)
            self.assertEqual((await client.get(f"/api/experiments/{run_id}")).json()["origin"], "lab")
        self.assertEqual(self.gateway.review.await_count + self.gateway.preview.await_count, 1)
        self.assertNotIn(QUESTION, saved_text(self.folder.name))

    async def test_the_pause_switch_and_the_default_off_state_refuse_a_start_in_the_real_app(self):
        for settings, code in ((replace(self.settings, paused=True), "paused"),
                               (replace(self.settings, lab_evaluations_enabled=False), "not_enabled")):
            async with self.client(settings) as client:
                response = await client.post("/api/evaluate/runs", json={
                    "agent": "document-intake", "testSetId": "standard"})
                self.assertEqual((response.status_code, response.json()["error"]["code"]), (409, code))
        self.gateway.review.assert_not_called()
        self.gateway.preview.assert_not_called()


class FakeEvals:
    """Foundry's evaluations API, offline. `scores` maps evaluator key to (passed, score, status)."""

    def __init__(self, scores, *, usage=((4000, 300),), fail=None):
        self.scores, self.usage, self.fail = scores, usage, fail
        self.created, self.sent = {}, {}
        self.evals = Mock()
        self.evals.create = AsyncMock(side_effect=self.create)
        self.evals.runs.create = AsyncMock(side_effect=self.run)
        self.evals.runs.retrieve = AsyncMock(side_effect=self.retrieve)
        self.evals.runs.output_items.list = self.output_items

    async def create(self, **body):
        eval_id = f"eval-{len(self.created) + 1}"
        self.created[eval_id] = body
        return Mock(id=eval_id)

    async def run(self, eval_id, **body):
        if self.fail is not None:
            raise self.fail
        self.sent[eval_id] = [entry["item"] for entry in body["data_source"]["source"]["content"]]
        return Mock(id=f"run-{eval_id}")

    async def retrieve(self, run_id, eval_id):
        usage = [{"prompt_tokens": p, "completion_tokens": c, "cached_tokens": 0} for p, c in self.usage]
        return Mock(id=run_id, status="completed", per_model_usage=usage)

    async def output_items(self, run_id, eval_id):
        keys = {criterion["name"] for criterion in self.created[eval_id]["testing_criteria"]}
        for row in self.sent[eval_id]:
            yield Mock(datasource_item={"case_id": row["case_id"]},
                       results=[{"name": key, "passed": passed, "score": score, "status": status}
                                for key, (passed, score, status) in self.scores.items() if key in keys])


ALL_PASS = {key: (True, 4, "completed") for key in ("intent_resolution", "task_adherence", "relevance", "coherence",
                                                     "groundedness", "tool_call_accuracy")}


class QualityScoreTests(Harness):
    def judge_gateway(self, evals):
        gateway = Mock(project_name="sample-project")
        gateway.list_model_deployments = AsyncMock(return_value=[
            {"name": "model-router", "model": "model-router", "version": "2025-11-18", "chat": True},
            {"name": "big-judge", "model": "gpt-4.1", "version": "2025-04-14", "chat": True},
            {"name": "judge-nano", "model": "gpt-4.1-nano", "version": "2025-04-14", "chat": True},
            {"name": "embedder", "model": "text-embedding-3-small", "version": "1", "chat": False},
        ])
        gateway.evaluation_client = Mock(return_value=evals)
        return gateway

    async def benchmark(self, client):
        started = await self.start(client, benchmark=True, repeats=3, qualityScores=True)
        self.assertEqual(started.status_code, 202, started.text)
        return await self.finished(client, started.json()["runId"])

    @staticmethod
    def judge_call():
        return lab.evaluators.call_at_most(lab.load_json(lab.PRICES_PATH), "gpt-4.1-nano")

    async def test_scores_appear_with_provenance_and_missing_evidence_is_unavailable_not_zero(self):
        evals = FakeEvals({**ALL_PASS, "relevance": (True, 5, "completed"), "task_adherence": (True, None, "completed")})
        client = self.build(foundry_gateway=self.judge_gateway(evals), quality=True, cap=5.0)
        status = (await client.get("/api/evaluate/status")).json()["qualityScores"]
        self.assertEqual((status["available"], status["judgeDeployment"]), (True, "judge-nano"))
        offered = (await client.get("/api/evaluate/test-sets", params={"agent": "document-intake"})).json()[0]
        self.assertAlmostEqual(offered["qualityEstimate"]["perAnswerUsdAtMost"], self.judge_call() * 4)
        with self.assertLogs("uvicorn.error") as logs:
            done = await self.benchmark(client)
        self.assertEqual(done["state"], "done")
        answers = STANDARD_COUNT * 3
        self.assertEqual(list(evals.created), ["eval-1"])
        self.assertEqual(len(evals.sent["eval-1"]), answers)
        self.assertEqual({c["initialization_parameters"]["deployment_name"]
                          for c in evals.created["eval-1"]["testing_criteria"]}, {"judge-nano"})
        scores = done["report"]["results"][0]["evaluator_scores"]
        self.assertEqual((scores["relevance"]["status"], scores["relevance"]["mean"], scores["relevance"]["sent"]),
                         ("measured", 5, answers))
        self.assertEqual((scores["relevance"]["source"], scores["relevance"]["judge_deployment"]),
                         ("Foundry builtin.relevance", "judge-nano"))
        self.assertEqual((scores["relevance"]["judge_model"], scores["relevance"]["judge_model_version"]),
                         ("gpt-4.1-nano", "2025-04-14"))
        self.assertEqual((scores["task_adherence"]["scale"], scores["task_adherence"]["mean"]), ("pass/fail", 1))
        for missing in ("groundedness", "tool_call_accuracy"):
            self.assertEqual((scores[missing]["status"], scores[missing]["mean"], scores[missing]["sent"]),
                             ("unavailable", None, 0))
        expected = pricing.call_cost(lab.load_json(lab.PRICES_PATH), "gpt-4.1-nano", 4000, 0, 300)
        quality = done["quality"]
        self.assertEqual((quality["state"], quality["judgeDeployment"]), ("done", "judge-nano"))
        self.assertAlmostEqual(quality["spentUsd"], round(expected, 6))
        self.assertEqual((quality["unknownCostUsd"], quality["reservedUsd"]), (0, 0))
        notes = " ".join(done["report"]["notes"])
        self.assertIn("Evaluator cost: $", notes)
        self.assertIn("eval-1/run-eval-1", notes)
        # The judge read the replies; the Lab saved and logged none of them.
        self.assertIn(MARKER, json.dumps(evals.sent))
        for payload in (saved_text(self.folder.name), str(done), str(logs.output)):
            self.assertNotIn(MARKER, payload)
        self.assertEqual(validate_report(done["report"])["results"][0]["evaluator_scores"], scores)
        broken = json.loads(json.dumps(done["report"]))
        broken["results"][0]["evaluator_scores"]["groundedness"]["mean"] = 0
        with self.assertRaisesRegex(Exception, "mean exactly when it is measured"):
            validate_report(broken)

    async def test_tool_results_and_tool_calls_unlock_groundedness_and_tool_call_accuracy(self):
        name = "lookup_policy"
        self.agents = [{**AGENT, "tools": {name: "bound"}}, OWN, OTHER]
        definitions = patch.object(lab.LabEvaluations, "tool_definitions_for",
                                   return_value=[{"type": "function", "name": name, "parameters": {}}])
        definitions.start()
        self.addCleanup(definitions.stop)
        asked = []

        async def turn(agent, prompt):
            asked.append(prompt)
            answer = reply(answer_for(prompt) + " " + MARKER)
            if len(asked) % 2:
                answer["tool_items"] = [
                    {"type": "function_call", "call_id": "c1", "name": name, "arguments": "{}"},
                    {"type": "function_call_output", "call_id": "c1", "output": "A tool result. " * 30}]
            return answer

        evals = FakeEvals(ALL_PASS)
        client = self.build(turn=turn, foundry_gateway=self.judge_gateway(evals), quality=True, cap=10.0)
        done = await self.benchmark(client)
        scores = done["report"]["results"][0]["evaluator_scores"]
        self.assertEqual(len(evals.created), 3)
        with_tools = (len(asked) + 1) // 2
        for key in ("groundedness", "tool_call_accuracy"):
            self.assertEqual((scores[key]["status"], scores[key]["sent"]), ("measured", with_tools))
            self.assertIn(f"Scored on {with_tools} of {len(asked)} answers", scores[key]["reason"])
        mappings = [body["testing_criteria"][0]["data_mapping"] for body in evals.created.values()]
        self.assertIn("{{item.context}}", [mapping.get("context") for mapping in mappings])
        self.assertIn("{{item.tool_definitions}}", [mapping.get("tool_definitions") for mapping in mappings])

    def test_a_tool_call_without_its_definition_is_not_evidence(self):
        items = [{"type": "function_call", "call_id": "c1", "name": "lookup", "arguments": "{}"},
                 {"type": "function_call_output", "call_id": "c1", "output": "Policy 7 applies here. " * 20}]
        row = lab.evaluators.row("1:a", "Question?", "Answer.", items=items, definitions=[])
        self.assertEqual(row.has, {"conversation", "context"})
        row = lab.evaluators.row("1:a", "Question?", "Answer.", items=items,
                                 definitions=[{"type": "function", "name": "lookup"}])
        self.assertEqual(row.has, {"conversation", "context", "tool_calls"})
        self.assertIsNone(lab.evaluators.row("1:a", "Question?", "x" * (lab.evaluators.MAX_ROW_BYTES + 1)))
        found = lab.evaluators.rollup([lab.evaluators.CATALOG["relevance"]], "judge-nano", [], 0)
        self.assertEqual((found["relevance"]["status"], found["relevance"]["mean"]), ("unavailable", None))

    async def test_an_evaluator_error_leaves_the_columns_incomplete_and_counts_its_worst_case(self):
        problem = Exception("judge said no")
        problem.status_code = 401
        client = self.build(foundry_gateway=self.judge_gateway(FakeEvals({}, fail=problem)), quality=True, cap=5.0)
        with self.assertLogs("uvicorn.error") as logs:
            done = await self.benchmark(client)
        self.assertEqual(done["state"], "done")
        scores = done["report"]["results"][0]["evaluator_scores"]
        conversation = ("intent_resolution", "task_adherence", "relevance", "coherence")
        self.assertEqual({scores[key]["status"] for key in conversation}, {"incomplete"})
        self.assertIn("Foundry User role on the Foundry account", scores["relevance"]["reason"])
        quality = done["quality"]
        self.assertEqual((quality["state"], quality["spentUsd"]), ("incomplete", 0))
        self.assertAlmostEqual(quality["unknownCostUsd"], round(self.judge_call() * 4 * STANDARD_COUNT * 3, 6))
        self.assertIn("counted against the cap", " ".join(done["report"]["notes"]))
        self.assertNotIn("judge said no", str(logs.output) + str(done))

    async def test_unpriced_judge_usage_counts_the_worst_case_not_zero(self):
        client = self.build(foundry_gateway=self.judge_gateway(FakeEvals(ALL_PASS, usage=())), quality=True, cap=5.0)
        quality = (await self.benchmark(client))["quality"]
        self.assertEqual(quality["spentUsd"], 0)
        self.assertAlmostEqual(quality["unknownCostUsd"], round(self.judge_call() * 4 * STANDARD_COUNT * 3, 6))

    async def test_the_judges_worst_case_is_in_the_up_front_estimate_and_the_cap(self):
        prices = lab.load_json(lab.PRICES_PATH)
        turns = STANDARD_COUNT * 3
        agent = lab.estimate(prices, "gpt-4.1-mini", turns, False)["usdAtMost"]
        evals = FakeEvals(ALL_PASS)
        client = self.build(foundry_gateway=self.judge_gateway(evals), quality=True,
                            cap=agent + self.judge_call() * 4 * turns / 2)
        refused = await self.start(client, benchmark=True, repeats=3, qualityScores=True)
        self.assertEqual(refused.status_code, 429)
        self.assertIn("for quality scores", refused.json()["error"]["message"])
        evals.evals.create.assert_not_awaited()
        started = await self.start(client, benchmark=True, repeats=3)
        self.assertEqual(started.status_code, 202, started.text)
        await self.finished(client, started.json()["runId"])

    async def test_a_run_stops_before_an_answer_whose_judging_would_pass_the_cap(self):
        client = self.build(foundry_gateway=self.judge_gateway(FakeEvals(ALL_PASS)), quality=True, cap=5.0)
        run_id = (await self.start(client, benchmark=True, repeats=3, qualityScores=True)).json()["runId"]
        await self.finished(client, run_id)
        run = replace(self.evaluations.runs[run_id], spent_usd=0.0, quality_spent_usd=0.0, quality_unknown_usd=0.0)
        policy = lab.LabRunPolicy(self.evaluations, run)
        run.cap_usd = policy.worst_case + policy.quality_each / 2
        self.assertEqual(policy.before(run.cases[0], 1), "cost_cap")

    async def test_scoring_is_skipped_when_actual_agent_spend_leaves_no_room_for_the_judge(self):
        client = self.build(foundry_gateway=self.judge_gateway(FakeEvals(ALL_PASS)), quality=True, cap=5.0)
        run_id = (await self.start(client, benchmark=True, repeats=3, qualityScores=True)).json()["runId"]
        await self.finished(client, run_id)
        evals = FakeEvals(ALL_PASS)
        self.evaluations.foundry_gateway = self.judge_gateway(evals)
        done = self.evaluations.runs[run_id]
        rows = [(1, lab.evaluators.row(f"1:{case['id']}", "Question?", "Answer.")) for case in done.cases]
        each = lab.evaluators.rows_at_most(self.evaluations.prices, "gpt-4.1-nano", [r for _, r in rows],
                                           [lab.evaluators.CATALOG[k] for k in done.quality["evaluators"]])
        # After a cost_cap stop: what the agent really spent plus the judge's worst case is over the cap.
        run = replace(done, quality_rows=rows, quality_state=None, quality_scores=None, quality_runs=[],
                      spent_usd=done.cap_usd - each / 2, unknown_cost_estimate_usd=0.0, stop_reason="cost_cap")
        await self.evaluations.quality_pass(run)
        self.assertEqual(evals.created, {})
        self.assertEqual(run.quality_state, "skipped")
        self.assertEqual((run.quality_spent_usd, run.quality_unknown_usd, run.quality_reserved_usd), (0, 0, 0))
        self.assertEqual({entry["status"] for entry in run.quality_scores.values()}, {"unavailable"})
        self.assertIn("would pass the run's cap", run.quality_scores["relevance"]["reason"])
        self.assertIsNone(run.quality_scores["relevance"]["mean"])
        report = {"notes": [], "limits": [], "results": [{}]}
        lab.add_quality(run, report)
        self.assertIn("nothing was sent to Foundry", " ".join(report["notes"]))
        self.assertGreater(each, 0)
        # With room for the judge, the same rows are scored.
        run = replace(run, quality_rows=rows, quality_state=None, quality_scores=None,
                      spent_usd=done.cap_usd - each * 2)
        await self.evaluations.quality_pass(run)
        self.assertEqual((run.quality_state, len(evals.created)), ("done", 1))

    async def test_a_judge_whose_model_cant_be_read_is_never_priced_from_its_name(self):
        gateway = self.judge_gateway(FakeEvals({}))
        gateway.list_model_deployments = AsyncMock(side_effect=lab.FoundryDiscoveryError("foundry_unavailable"))
        # gpt-4.1-nano is a listed price: priced from the alias, this judge would wrongly look usable.
        client = self.build(foundry_gateway=gateway, quality=True, judge="gpt-4.1-nano")
        status = (await client.get("/api/evaluate/status")).json()["qualityScores"]
        self.assertEqual((status["available"], status["judgeDeployment"]), (False, None))
        refused = await self.start(client, benchmark=True, repeats=3, qualityScores=True)
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (409, "quality_unavailable"))
        gateway = self.judge_gateway(FakeEvals({}))
        gateway.list_model_deployments.return_value = [{"name": "gpt-4.1-nano", "model": None, "chat": True}]
        client = self.build(foundry_gateway=gateway, quality=True, judge="gpt-4.1-nano")
        self.assertFalse((await client.get("/api/evaluate/status")).json()["qualityScores"]["available"])

    async def test_quality_scores_off_or_without_a_judge_refuse_a_start(self):
        client = self.build(foundry_gateway=self.judge_gateway(FakeEvals({})))
        refused = await self.start(client, benchmark=True, repeats=3, qualityScores=True)
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (409, "quality_off"))
        self.assertNotIn("qualityScores", (await client.get("/api/evaluate/status")).json())
        gateway = self.judge_gateway(FakeEvals({}))
        gateway.list_model_deployments.return_value = [{"name": "model-router", "model": "model-router", "chat": True}]
        client = self.build(foundry_gateway=gateway, quality=True)
        refused = await self.start(client, benchmark=True, repeats=3, qualityScores=True)
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (409, "quality_unavailable"))
        self.assertFalse((await client.get("/api/evaluate/status")).json()["qualityScores"]["available"])


if __name__ == "__main__":
    unittest.main()
