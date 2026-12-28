import asyncio
import hashlib
import json
import unittest
from copy import deepcopy
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from azure.cosmos.exceptions import CosmosHttpResponseError
from httpx import ASGITransport, AsyncClient

from agent_creation import AgentCreations, CreationSettings
from agent_publisher import PublicationError
from agent_templates import TEMPLATES
from log_capture import CapturedLabLogs
from app import Settings, create_app
from foundry_gateway import collapse_duplicate_prompt_reply


OPERATOR_KEY = "fictional-unit-test-operator-key-not-a-real-secret"
ORIGIN = "https://lab.test"
ENDPOINT = "https://fictional.services.ai.azure.com/api/projects/lab"
KEY_HASH = hashlib.sha256(OPERATOR_KEY.encode()).hexdigest()
FIVE_BULLET_REPLY = (
    "- The fictional library opens at 8:00 on Monday.\n"
    "- The front desk will answer visitor questions.\n"
    "- The upstairs meeting room remains closed.\n"
    "- The sample notice gives no reopening date.\n"
    "- Visitors can still use the ground-floor reading room."
)


class PromptReplyTests(unittest.TestCase):
    def test_exact_whole_bullet_list_is_collapsed(self):
        self.assertEqual(collapse_duplicate_prompt_reply(" \n" + FIVE_BULLET_REPLY * 2 + "\t"), FIVE_BULLET_REPLY)

    def test_other_repetition_and_whitespace_are_preserved(self):
        short_list = "- One distinct topic\n- Another distinct topic\n- A third distinct topic."
        few_distinct_bullets = ("- " + "x" * 60 + "\n") * 3 + "- A different line."
        for text in (
            " \n" + FIVE_BULLET_REPLY + "\t",
            short_list * 2,
            few_distinct_bullets * 2,
            "A long sentence with no list structure. " * 8,
            FIVE_BULLET_REPLY + "\n\n" + FIVE_BULLET_REPLY,
            FIVE_BULLET_REPLY + FIVE_BULLET_REPLY.replace("Monday", "Friday"),
            FIVE_BULLET_REPLY + "\n- The sample notice gives no reopening date.",
        ):
            with self.subTest(text=text):
                self.assertEqual(collapse_duplicate_prompt_reply(text), text)


class MemoryStore:
    def __init__(self):
        self.rows = {}
        self.revision = 0
        self.check = AsyncMock()
        self.close = AsyncMock()

    async def get(self, identifier, *, partition_key="shared"):
        if identifier not in self.rows or self.rows[identifier].get("workspace", "shared") != partition_key:
            raise CosmosHttpResponseError(status_code=404)
        return deepcopy(self.rows[identifier])

    async def create(self, document):
        if document["id"] in self.rows:
            raise CosmosHttpResponseError(status_code=409)
        self.revision += 1
        self.rows[document["id"]] = {**deepcopy(document), "_etag": str(self.revision)}
        return await self.get(document["id"], partition_key=document.get("workspace", "shared"))

    async def replace(self, document, etag):
        partition_key = document.get("workspace", "shared")
        current = await self.get(document["id"], partition_key=partition_key)
        if current["_etag"] != etag:
            raise CosmosHttpResponseError(status_code=412)
        self.revision += 1
        self.rows[document["id"]] = {**deepcopy(document), "_etag": str(self.revision)}
        return await self.get(document["id"], partition_key=partition_key)

    async def delete(self, identifier, etag, *, partition_key="shared"):
        current = await self.get(identifier, partition_key=partition_key)
        if current["_etag"] != etag:
            raise CosmosHttpResponseError(status_code=412)
        del self.rows[identifier]

    async def list_created_agents(self, project):
        return [deepcopy(row) for row in self.rows.values()
                if row.get("kind") == "created-agent" and row["project"] == project]

    async def list(self, agents, cursor, *, owner_id=None):
        workspace = f"owner:{owner_id.strip().lower()}" if owner_id is not None else "shared"
        expected_owner = owner_id.strip().lower() if owner_id is not None else None
        return {"items": [{key: row[key] for key in ("id", "title", "agent_id", "updated_at")}
                          for row in self.rows.values()
                          if "kind" not in row
                          and row["agent_id"] in agents
                          and row.get("workspace", "shared") == workspace
                          and (expected_owner is None or row.get("owner_id") == expected_owner)], "cursor": None}


class FakePublisher:
    def __init__(self, store):
        self.store = store
        self.calls = []
        self.release = asyncio.Event()
        self.release.set()
        self.done = asyncio.Event()
        self.error = None

    async def run(self, operation, document, progress):
        persisted = await self.store.get(document["id"])
        self.calls.append((operation, persisted))
        try:
            if operation == "create":
                await progress("uploading", publication_started=True)
            await self.release.wait()
            if self.error is not None:
                raise self.error
            if operation == "delete":
                await progress("deleted", status="deleted", error=None)
            else:
                await progress("provisioning", version="1")
                await progress("routing")
                await progress("ready", status="ready", error=None)
        finally:
            self.done.set()

    async def create(self, document, progress):
        await self.run("create", document, progress)

    async def resume(self, document, progress):
        await self.run("resume", document, progress)

    async def delete(self, document, progress):
        await self.run("delete", document, progress)


class AgentCreationTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = MemoryStore()
        self.publisher = FakePublisher(self.store)
        self.gateway = AsyncMock()
        self.gateway.review.return_value = ("completed", "Illustrative unit-test answer.", [])
        self.settings = Settings(
            "private", ENDPOINT, ("lab.test",), (ORIGIN,),
            creation=CreationSettings(True, "test-model", KEY_HASH, max_agents=2), unfinished_agents=True,
        )
        self.body = {
            "idempotency_key": str(uuid4()), "template_id": "document-intake",
            "name": "Fictional document helper", "instructions": "Analyze only fictional supplied text.",
            "confirm_cost": True,
        }
        self.client = self.make_client()
        self.operator = {"X-Workbench-Creation-Key": OPERATOR_KEY}

    def make_client(self, settings=None, store=None):
        return AsyncClient(
            transport=ASGITransport(app=create_app(settings or self.settings, self.gateway,
                                                 store or self.store, self.publisher)),
            base_url=ORIGIN, headers={"X-Workbench-Request": "1", "Origin": ORIGIN},
        )

    async def asyncTearDown(self):
        self.publisher.release.set()
        await asyncio.sleep(0)
        await self.client.aclose()

    async def create(self, **changes):
        return await self.client.post("/api/agents", json={**self.body, **changes}, headers=self.operator)

    async def ready(self):
        response = await self.create()
        self.assertEqual(response.status_code, 202, response.text)
        await asyncio.wait_for(self.publisher.done.wait(), 1)
        result = await self.client.get("/api/agents/" + response.json()["id"])
        self.assertEqual(result.json()["status"], "ready", result.text)
        return result.json()

    async def set_chat_availability(self, identifier, enabled=True):
        result = await self.client.put(
            f"/api/agent-availability/{identifier}", json={"enabled": enabled}, headers=self.operator,
        )
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    async def test_chat_availability_defaults_off_and_keeps_auto_route_inside_the_enabled_pool(self):
        self.body["template_id"] = "customer-support-escalation"
        created = await self.ready()
        identifier = created["id"]
        disabled = "customer-support-escalation"
        enabled = "finance-contract-control"

        async def turn(agent_id, headers=None):
            return await self.client.post("/api/reviews", json={
                "agent_id": agent_id, "input": "Review this fictional record.",
            }, headers=headers)

        config = (await self.client.get("/api/config")).json()
        self.assertEqual(config["agent_availability"]["enabled_agent_ids"], [])
        self.assertFalse(config["auto_route"]["enabled"])
        for agent_id in (disabled, identifier):
            result = await turn(agent_id)
            self.assertEqual((result.status_code, result.json()["error"]), (409, "agent_disabled"))
        path = f"/api/agent-availability/{enabled}"
        unauthorized = await self.client.put(path, json={"enabled": True})
        self.assertEqual(unauthorized.status_code, 403)
        invalid = await self.client.put(path, json={"enabled": "true"}, headers=self.operator)
        self.assertEqual(invalid.status_code, 400)
        self.gateway.review.assert_not_awaited()

        config = await self.set_chat_availability(enabled)
        self.assertEqual(config["agent_availability"]["enabled_agent_ids"], [enabled])
        self.assertFalse(config["auto_route"]["enabled"])
        result = await turn("auto")
        self.assertEqual((result.status_code, result.json()["error"]), (409, "auto_route_unavailable"))
        self.assertEqual((await turn(enabled)).status_code, 200)
        self.gateway.classify_intent.assert_not_awaited()

        config = await self.set_chat_availability(identifier)
        self.assertEqual(config["auto_route"]["targets"], [enabled, identifier])
        self.gateway.classify_intent.return_value = json.dumps({
            "agent_id": identifier, "confidence": "high", "readiness": "ready",
        })
        response = await turn("auto")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["routing"]["target_agent_id"], identifier)
        self.assertEqual(self.gateway.review.await_args.args[0]["agent"], created["runtime_name"])
        await self.set_chat_availability(disabled)
        await self.set_chat_availability(disabled, False)
        self.gateway.classify_intent.return_value = json.dumps({
            "agent_id": disabled, "confidence": "high", "readiness": "ready",
        })
        streamed = await turn("auto", {"Accept": "text/event-stream"})
        self.assertEqual(streamed.status_code, 200)
        self.assertIn('"fallback":true', streamed.text)
        self.assertEqual(self.gateway.review.await_args.args[0]["id"], enabled)
        self.assertNotIn(disabled, self.gateway.classify_intent.await_args.args[1])
        self.assertEqual((await turn(disabled)).status_code, 409)
        self.gateway.warm_session = MagicMock(return_value="warming")
        warm = await self.client.post("/api/warm", json={
            "agent_id": disabled, "thread": "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b",
        })
        self.assertEqual((warm.status_code, warm.json()["error"]), (409, "agent_disabled"))
        self.gateway.warm_session.assert_not_called()

        await self.set_chat_availability(identifier, False)
        saved = await self.client.post("/api/conversations", json={
            "agent_id": "auto", "turns": [{"question": "Fictional record", "result": response.json()}],
        })
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual((await turn(identifier)).status_code, 409)
        self.assertEqual([operation for operation, _ in self.publisher.calls], ["create"])

    async def test_chat_availability_fails_closed_when_storage_is_unreachable(self):
        identifier = "customer-support-escalation"
        await self.set_chat_availability(identifier)
        saved = next(row for row in self.store.rows.values() if row["kind"] == "agent-availability")
        self.assertEqual(saved["ttl"], -1)
        with patch.object(self.store, "replace", side_effect=CosmosHttpResponseError(status_code=412)):
            conflict = await self.client.put(f"/api/agent-availability/{identifier}",
                                             json={"enabled": False}, headers=self.operator)
            self.assertEqual((conflict.status_code, conflict.json()["error"]), (409, "availability_conflict"))
        with patch.object(self.store, "get", side_effect=CosmosHttpResponseError(status_code=503)):
            config = (await self.client.get("/api/config")).json()
            self.assertFalse(config["agent_availability"]["storage_available"])
            self.assertEqual(config["agent_availability"]["enabled_agent_ids"], [])
            rejected = await self.client.post("/api/reviews", json={"agent_id": identifier, "input": "Fictional."})
            self.assertEqual((rejected.status_code, rejected.json()["error"]), (503, "availability_unavailable"))
            self.gateway.review.assert_not_awaited()
        async with self.make_client() as restarted:
            config = (await restarted.get("/api/config")).json()
            self.assertEqual(config["agent_availability"]["enabled_agent_ids"], [identifier])

    async def test_saved_record_exposes_runtime_hash_for_offline_export(self):
        record = await self.ready()
        persisted = await self.store.get(record["id"])
        self.assertEqual(record["runtime_hash"], persisted["runtime_hash"])
        self.assertIs(record["include_encrypted_reasoning"], False)
        self.assertIs(persisted["include_encrypted_reasoning"], False)
        self.assertRegex(record["runtime_hash"], r"^[a-f0-9]{64}$")
        self.assertNotIn("setup_hash", record)
        self.assertNotIn("project", record)

    async def test_prompt_only_creation_keeps_exact_instructions_and_recovers_same_id(self):
        self.body.update(template_id="prompt-only", instructions="\n Summarize the fictional notice.\n")
        denied = await self.client.post("/api/agents", json=self.body)
        self.assertEqual(denied.status_code, 403)
        for invalid in ({"confirm_cost": False}, {"instructions": " " * 12}, {"tools": []}):
            with self.subTest(invalid=invalid):
                self.assertEqual((await self.create(**invalid)).status_code, 400)
        self.assertEqual(self.publisher.calls, [])
        self.assertEqual(self.store.rows, {})

        self.publisher.error = PublicationError("publication_unconfirmed")
        self.assertEqual((await self.create()).status_code, 202)
        await asyncio.wait_for(self.publisher.done.wait(), 1)
        identifier = "created-" + self.body["idempotency_key"]
        path = "/api/agents/" + identifier
        interrupted = (await self.client.get(path)).json()
        self.assertEqual(interrupted["status"], "interrupted")
        self.assertIsNone(interrupted["agent"])
        self.assertEqual(interrupted["instructions"], self.body["instructions"])
        self.assertEqual((await self.create()).json()["id"], identifier)
        self.assertEqual((await self.create(instructions="Do something entirely different.")).status_code, 409)
        self.assertEqual([operation for operation, _ in self.publisher.calls], ["create"])

        self.publisher.error = None
        self.publisher.done.clear()
        resumed = await self.client.post(path + "/resume", headers={**self.operator, "If-Match": interrupted["_etag"]})
        self.assertEqual(resumed.status_code, 202)
        await asyncio.wait_for(self.publisher.done.wait(), 1)
        ready = (await self.client.get(path)).json()
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(ready["agent_kind"], "prompt")
        self.assertEqual(ready["agent"]["id"], identifier)
        self.assertEqual(ready["agent"]["agent_kind"], "prompt")
        self.assertEqual(ready["agent"]["tools"], {})
        self.assertEqual(ready["instructions"], self.body["instructions"])
        self.assertEqual([operation for operation, _ in self.publisher.calls], ["create", "resume"])

    async def test_prompt_only_chat_returns_one_copy_of_an_exact_repeated_answer(self):
        self.body["template_id"] = "prompt-only"
        record = await self.ready()
        await self.set_chat_availability(record["id"])
        self.gateway.review.return_value = ("completed", FIVE_BULLET_REPLY * 2, [])
        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            response = await self.client.post("/api/reviews", json={"agent_id": record["id"], "input": "Fictional notice."})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["text"], FIVE_BULLET_REPLY)
        self.assertEqual(response.json()["receipts"], [])
        self.gateway.review.assert_awaited_once()
        events = [json.loads(entry.getMessage()) for entry in logs.records
                  if "workbench_prompt_reply_duplicate_collapsed" in entry.getMessage()]
        self.assertEqual(events, [{"event": "workbench_prompt_reply_duplicate_collapsed"}])

    async def test_created_template_chat_preserves_the_same_exact_repetition(self):
        record = await self.ready()
        await self.set_chat_availability(record["id"])
        repeated = FIVE_BULLET_REPLY * 2
        self.gateway.review.return_value = ("completed", repeated, [])
        response = await self.client.post("/api/reviews", json={"agent_id": record["id"], "input": "Fictional notice."})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["text"], repeated)

    async def test_hosted_reasoning_setting_is_snapshotted_across_retries_and_resume(self):
        settings = replace(self.settings, creation=replace(
            self.settings.creation, models={"tool_calling": "reason-model"},
            hosted_encrypted_reasoning={"reason-model": True},
        ))
        self.body["template_id"] = "customer-support-escalation"
        async with self.make_client(settings) as first:
            response = await first.post("/api/agents", json=self.body, headers=self.operator)
            self.assertEqual(response.status_code, 202, response.text)
            await asyncio.wait_for(self.publisher.done.wait(), 1)
            identifier = response.json()["id"]
            original = (await first.get("/api/agents/" + identifier)).json()
            self.assertEqual(original["model"], "reason-model")
            self.assertIs(original["include_encrypted_reasoning"], True)
            self.assertIs(self.publisher.calls[0][1]["include_encrypted_reasoning"], True)

        changed = replace(settings, creation=replace(
            settings.creation, hosted_encrypted_reasoning={"reason-model": False},
        ))
        async with self.make_client(changed) as later:
            repeated = await later.post("/api/agents", json=self.body, headers=self.operator)
            self.assertEqual(repeated.status_code, 200, repeated.text)
            self.assertIs(repeated.json()["include_encrypted_reasoning"], True)
            self.assertEqual(len(self.publisher.calls), 1)
            self.store.rows[identifier].update(status="creating", stage="provisioning")
            current = (await later.get("/api/agents/" + identifier)).json()
            self.publisher.done.clear()
            resumed = await later.post("/api/agents/" + identifier + "/resume",
                                       headers={**self.operator, "If-Match": current["_etag"]})
            self.assertEqual(resumed.status_code, 202, resumed.text)
            await asyncio.wait_for(self.publisher.done.wait(), 1)
            self.assertEqual(self.publisher.calls[-1][0], "resume")
            self.assertIs(self.publisher.calls[-1][1]["include_encrypted_reasoning"], True)
            self.assertIs((await later.get("/api/agents/" + identifier)).json()["include_encrypted_reasoning"], True)

    async def test_legacy_and_invalid_saved_hosted_reasoning_values(self):
        record = await self.ready()
        identifier = record["id"]
        row = self.store.rows[identifier]
        del row["include_encrypted_reasoning"]
        legacy = await self.client.get("/api/agents/" + identifier)
        self.assertEqual(legacy.status_code, 200, legacy.text)
        self.assertNotIn("include_encrypted_reasoning", legacy.json())
        for invalid in ("true", 1, None):
            with self.subTest(invalid=invalid):
                row["include_encrypted_reasoning"] = invalid
                before = deepcopy(row)
                response = await self.client.post("/api/agents/" + identifier + "/resume",
                                                  headers={**self.operator, "If-Match": row["_etag"]})
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["error"], "invalid_runtime_settings")
                fetched = await self.client.get("/api/agents/" + identifier)
                self.assertEqual(fetched.status_code, 503)
                self.assertEqual(fetched.json()["error"], "invalid_runtime_settings")
                self.assertEqual(row, before)
        self.assertEqual(len(self.publisher.calls), 1)

    async def test_templates_and_drafts_do_not_use_storage_or_models(self):
        templates = await self.client.get("/api/agent-templates")
        self.assertEqual(templates.status_code, 200)
        self.assertEqual(templates.json()["draft_mode"], "template")
        self.assertEqual(templates.json()["schema_version"], 1)
        self.assertEqual(len(templates.json()["templates"]), 4)
        self.assertEqual(
            sum(item["count"] for item in templates.json()["facets"]["sectors"]),
            4,
        )
        response = await self.client.post("/api/agent-drafts", json={
            "goal": "Summarize a fictional policy document.", "template_id": "document-intake",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["source"], "template")
        self.assertEqual(self.store.rows, {})
        self.assertEqual(self.publisher.calls, [])
        self.gateway.review.assert_not_awaited()

    async def test_scorecards_serve_recorded_results_without_storage_or_models(self):
        response = await self.client.get("/api/agent-scorecards")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["schema_version"], 1)
        cards = {card["template_id"]: card for card in body["scorecards"]}
        self.assertEqual(
            set(cards),
            {
                "customer-support-escalation",
                "document-intake",
                "purchasing-order-assistant",
                "finance-contract-control",
            },
        )
        for card in cards.values():
            self.assertEqual(card["summary"]["cases"], len(card["cases"]))
            self.assertEqual(card["signed_off"], card["signed_off_by"] is not None)
        self.assertEqual(self.store.rows, {})
        self.assertEqual(self.publisher.calls, [])
        self.gateway.review.assert_not_awaited()
        blocked = await self.client.get("/api/agent-scorecards", headers={"x-workbench-request": ""})
        self.assertEqual(blocked.status_code, 403)

    async def test_slow_setup_upload_never_starts_publication(self):
        async def stalled(request):
            await asyncio.Event().wait()
            yield b""

        timeout = asyncio.timeout
        with patch("starlette.requests.Request.stream", stalled), patch(
            "request_guard.asyncio.timeout", side_effect=lambda seconds: timeout(0.01 if seconds == 5 else seconds)
        ):
            response = await self.create()
        self.assertEqual(response.status_code, 408)
        self.assertEqual(response.json()["error"], "request_timeout")
        self.assertEqual(self.store.rows, {})
        self.assertEqual(self.publisher.calls, [])

    async def test_error_bodies_carry_the_request_id(self):
        cases = [
            (await self.client.post("/api/agent-drafts", json={"goal": "Help with this generic review."}),
             400, "template_required"),
            (await self.client.post("/api/agents", json=self.body), 403, "operator_access_required"),
            (await self.client.get("/api/agents/not-an-agent"), 404, "agent_not_found"),
            (await self.client.get("/api/agents", headers={"Origin": "https://untrusted.test"}),
             403, "request_not_allowed"),
        ]
        for response, status, code in cases:
            with self.subTest(code=code):
                self.assertEqual(response.status_code, status, response.text)
                body = response.json()
                self.assertEqual(body["error"], code)
                self.assertTrue(body["request_id"])
                self.assertEqual(body["request_id"], response.headers["X-Correlation-ID"])
        self.assertIn("candidates", cases[0][0].json())

    async def test_ambiguous_and_invalid_drafts_are_explicit(self):
        response = await self.client.post("/api/agent-drafts", json={"goal": "Help with this generic review."})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "template_required")
        for body in ({"goal": "short"}, {"goal": "x" * 1201}, {"goal": "x" * 15, "tools": []},
                     {"goal": "x" * 15, "template_id": "not-a-template"}):
            with self.subTest(body=body):
                self.assertEqual((await self.client.post("/api/agent-drafts", json=body)).status_code, 400)

    async def test_preview_can_prepare_but_cannot_publish_or_list_shared_records(self):
        preview = Settings("preview", "", ("localhost",), ("http://localhost",), unfinished_agents=True)
        async with AsyncClient(transport=ASGITransport(app=create_app(preview)),
                               base_url="http://localhost", headers={"X-Workbench-Request": "1"}) as client:
            config = (await client.get("/api/config")).json()
            self.assertFalse(config["agent_creation"]["enabled"])
            self.assertFalse(config["agent_creation"]["storage_enabled"])
            self.assertEqual(config["agent_creation"]["reason"], "local_preview")
            response = await client.post("/api/agent-drafts", json={
                "goal": "Summarize a fictional policy.", "template_id": "document-intake",
            })
            self.assertEqual(response.status_code, 200)
            self.assertEqual((await client.post("/api/agents", json=self.body)).status_code, 503)
            self.assertEqual((await client.get("/api/agents")).status_code, 503)

    async def test_operator_origin_and_marker_are_required_before_storage_mutation(self):
        for headers in (
            {}, {"X-Workbench-Creation-Key": "invalid"},
            {**self.operator, "Origin": "https://untrusted.test"},
            {**self.operator, "Sec-Fetch-Site": "cross-site"},
            {**self.operator, "X-Workbench-Request": "0"},
        ):
            with self.subTest(headers=list(headers)):
                response = await self.client.post("/api/agents", json=self.body, headers=headers)
                self.assertEqual(response.status_code, 403, response.text)
        self.assertEqual(self.store.rows, {})
        self.assertEqual(self.publisher.calls, [])

    async def test_strict_setup_never_accepts_endpoint_tools_model_or_implicit_cost(self):
        invalid = [
            {"endpoint": ENDPOINT}, {"tools": ["write_external_record"]}, {"model": "different-model"},
            {"include_encrypted_reasoning": True},
            {"confirm_cost": False}, {"confirm_cost": 1}, {"confirm_cost": "true"},
            {"idempotency_key": "not-a-uuid"}, {"template_id": "hidden-existing-agent"},
            {"name": "\x7f"}, {"name": " "}, {"name": "a" * 81},
            {"instructions": "short"}, {"instructions": "x" * 6001},
        ]
        for changes in invalid:
            with self.subTest(changes=changes):
                response = await self.create(**changes)
                self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(self.store.rows, {})

    async def test_presenter_mode_keeps_mutation_guards_and_needs_no_key(self):
        settings = replace(self.settings, creation=replace(
            self.settings.creation, key_sha256="", private_presenter_mode=True,
        ))
        async with self.make_client(settings) as client:
            config = (await client.get("/api/config")).json()["agent_creation"]
            self.assertFalse(config["requires_operator_key"])
            self.assertTrue(config["enabled"])
            self.assertTrue(config["management_enabled"])
            for headers in (
                {"Origin": "https://untrusted.test"},
                {"Sec-Fetch-Site": "cross-site"},
                {"X-Workbench-Request": "0"},
            ):
                response = await client.post("/api/agents", json=self.body, headers=headers)
                self.assertEqual(response.status_code, 403, response.text)
            for changes in ({"confirm_cost": False}, {"confirm_cost": 1},
                            {"private_presenter_mode": True}, {"model": "another-model"}):
                response = await client.post("/api/agents", json={**self.body, **changes})
                self.assertEqual(response.status_code, 400, response.text)
            self.assertEqual(self.store.rows, {})
            self.assertEqual(self.publisher.calls, [])
            response = await client.post("/api/agents", json=self.body)
            self.assertEqual(response.status_code, 202, response.text)
            await asyncio.wait_for(self.publisher.done.wait(), 1)
            path = "/api/agents/" + response.json()["id"]
            record = (await client.get(path)).json()
            repeated = await client.post("/api/agents", json=self.body)
            self.assertEqual(repeated.status_code, 200)
            self.assertEqual(len(self.publisher.calls), 1)
            self.assertEqual((await client.delete(path)).status_code, 409)
            self.store.rows[record["id"]].update(project="another-project")
            self.assertEqual((await client.delete(
                path, headers={"If-Match": record["_etag"]},
            )).status_code, 404)
            self.store.rows[record["id"]].update(project=self.publisher.calls[0][1]["project"],
                                                status="creating", stage="provisioning")
            current = (await client.get(path)).json()
            self.publisher.done.clear()
            resumed = await client.post(path + "/resume", headers={"If-Match": current["_etag"]})
            self.assertEqual(resumed.status_code, 202, resumed.text)
            await asyncio.wait_for(self.publisher.done.wait(), 1)
            record = (await client.get(path)).json()
        disabled = replace(settings, creation=replace(settings.creation, enabled=False))
        async with self.make_client(disabled) as client:
            config = (await client.get("/api/config")).json()["agent_creation"]
            self.assertFalse(config["enabled"])
            self.assertTrue(config["management_enabled"])
            self.assertEqual((await client.post("/api/agents", json=self.body)).status_code, 503)
            self.assertEqual((await client.post(path + "/resume",
                                               headers={"If-Match": record["_etag"]})).status_code, 503)
            self.publisher.done.clear()
            deleted = await client.delete(path, headers={"If-Match": record["_etag"]})
            self.assertEqual(deleted.status_code, 202, deleted.text)
            await asyncio.wait_for(self.publisher.done.wait(), 1)
            self.assertEqual((await client.get(path)).json()["status"], "deleted")
            self.assertEqual([operation for operation, _ in self.publisher.calls], ["create", "resume", "delete"])

    async def test_presenter_rollback_restores_existing_operator_verifier(self):
        settings = replace(self.settings, creation=replace(
            self.settings.creation, private_presenter_mode=True,
        ))
        async with self.make_client(settings) as client:
            response = await client.post("/api/agents", json=self.body)
            self.assertEqual(response.status_code, 202)
            await asyncio.wait_for(self.publisher.done.wait(), 1)
            path = "/api/agents/" + response.json()["id"]
            record = (await client.get(path)).json()
        async with self.make_client(self.settings) as client:
            config = (await client.get("/api/config")).json()["agent_creation"]
            self.assertTrue(config["requires_operator_key"])
            self.assertTrue(config["management_enabled"])
            for key_headers in ({}, {"X-Workbench-Creation-Key": "x" * 32}):
                rejected = await client.delete(path, headers={**key_headers, "If-Match": record["_etag"]})
                self.assertEqual(rejected.status_code, 403)
                self.assertEqual(rejected.json()["error"], "operator_access_required")
            self.publisher.done.clear()
            deleted = await client.delete(path, headers={**self.operator, "If-Match": record["_etag"]})
            self.assertEqual(deleted.status_code, 202, deleted.text)
            await asyncio.wait_for(self.publisher.done.wait(), 1)
            self.assertEqual((await client.get(path)).json()["status"], "deleted")

    async def test_presenter_mode_does_not_remove_agent_limit(self):
        settings = replace(self.settings, creation=replace(
            self.settings.creation, key_sha256="", private_presenter_mode=True, max_agents=1,
        ))
        async with self.make_client(settings) as client:
            response = await client.post("/api/agents", json=self.body)
            self.assertEqual(response.status_code, 202)
            await asyncio.wait_for(self.publisher.done.wait(), 1)
            response = await client.post("/api/agents", json={**self.body, "idempotency_key": str(uuid4())})
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()["error"], "agent_limit_reached")

    async def test_request_cannot_enable_presenter_mode(self):
        response = await self.client.post(
            "/api/agents?private_presenter_mode=true", json=self.body,
            headers={"X-Workbench-Private-Presenter-Mode": "true"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"], "operator_access_required")
        self.assertEqual(self.store.rows, {})

    async def test_request_byte_limit_and_json_content_type(self):
        response = await self.client.post("/api/agents", content="x" * 32769,
                                          headers={**self.operator, "Content-Type": "application/json"})
        self.assertEqual(response.status_code, 413)
        response = await self.client.post("/api/agents", content=json.dumps(self.body),
                                          headers={**self.operator, "Content-Type": "text/plain"})
        self.assertEqual(response.status_code, 400)

    async def test_persists_before_cloud_call_then_exposes_ready_agent(self):
        record = await self.ready()
        persisted = self.publisher.calls[0][1]
        self.assertEqual(persisted["status"], "creating")
        self.assertFalse(persisted["publication_started"])
        self.assertEqual(persisted["ttl"], -1)
        self.assertEqual(record["agent"]["id"], record["id"])
        self.assertEqual(record["agent"]["agent"], record["runtime_name"])
        self.assertTrue(record["runtime_name"].startswith("lab-demo-"))
        self.assertNotIn(self.body["name"], record["runtime_name"])
        self.assertEqual(record["agent"]["tools"], {})
        self.assertEqual([event["name"] for event in record["events"]],
                         ["queued", "uploading", "provisioning", "routing", "ready"])
        self.assertNotIn("setup_hash", record)
        self.assertNotIn(KEY_HASH, json.dumps(record))
        self.assertNotIn(OPERATOR_KEY, json.dumps(self.store.rows))

    async def test_duplicate_requests_never_schedule_second_publication(self):
        record = await self.ready()
        response = await self.create()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], record["id"])
        self.assertEqual(len(self.publisher.calls), 1)
        changed = await self.create(instructions="Use a different fictional task.")
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(changed.json()["error"], "agent_changed")

    async def test_operation_is_single_flight_and_quota_counts_existing_agents(self):
        self.publisher.release.clear()
        first = await self.create()
        self.assertEqual(first.status_code, 202)
        second = await self.create(idempotency_key=str(uuid4()))
        self.assertEqual(second.status_code, 429)
        self.assertEqual(second.json()["error"], "agents_busy")
        duplicate = await self.create()
        self.assertEqual(duplicate.status_code, 200)
        self.publisher.release.set()
        await asyncio.wait_for(self.publisher.done.wait(), 1)
        self.publisher.done.clear()
        second = await self.create(idempotency_key=str(uuid4()))
        self.assertEqual(second.status_code, 202)
        await asyncio.wait_for(self.publisher.done.wait(), 1)
        third = await self.create(idempotency_key=str(uuid4()))
        self.assertEqual(third.status_code, 409)
        self.assertEqual(third.json()["error"], "agent_limit_reached")

    async def test_failed_publication_is_saved_and_same_request_does_not_retry(self):
        self.publisher.error = PublicationError("publication_unconfirmed")
        first = await self.create()
        await asyncio.wait_for(self.publisher.done.wait(), 1)
        result = await self.client.get("/api/agents/" + first.json()["id"])
        self.assertEqual(result.json()["status"], "interrupted")
        self.assertEqual(result.json()["error"], "publication_unconfirmed")
        self.assertIsNone(result.json()["agent"])
        self.assertEqual((await self.create()).status_code, 200)
        self.assertEqual(len(self.publisher.calls), 1)

    async def test_failed_runtime_logs_foundry_error_code_without_returning_it(self):
        self.publisher.error = PublicationError("runtime_failed", "CodeError")
        with self.assertLogs("uvicorn.error", level="WARNING") as logs:
            first = await self.create()
            await asyncio.wait_for(self.publisher.done.wait(), 1)
            result = await self.client.get("/api/agents/" + first.json()["id"])
        self.assertEqual(result.json()["status"], "failed")
        self.assertEqual(result.json()["error"], "runtime_failed")
        self.assertNotIn("CodeError", json.dumps(result.json()))
        failures = [json.loads(record.getMessage()) for record in logs.records
                    if "agent_publication_failed" in record.getMessage()]
        self.assertEqual(failures[-1]["service_error"], "CodeError")

    async def test_lost_process_is_reported_interrupted_and_requires_explicit_resume(self):
        record = await self.ready()
        row = self.store.rows[record["id"]]
        row.update(status="creating", stage="provisioning")
        current = (await self.client.get("/api/agents/" + record["id"])).json()
        self.assertEqual(current["status"], "interrupted")
        self.assertIsNone(current["agent"])
        path = "/api/agents/" + record["id"] + "/resume"
        self.assertEqual((await self.client.post(path, headers=self.operator)).status_code, 409)
        self.publisher.done.clear()
        result = await self.client.post(path, headers={**self.operator, "If-Match": current["_etag"]})
        self.assertEqual(result.status_code, 202, result.text)
        await asyncio.wait_for(self.publisher.done.wait(), 1)
        self.assertEqual([operation for operation, _ in self.publisher.calls], ["create", "resume"])

    async def test_resume_cannot_reverse_an_interrupted_deletion(self):
        record = await self.ready()
        self.store.rows[record["id"]].update(status="deleting", stage="deleting", operation="delete")
        response = await self.client.post("/api/agents/" + record["id"] + "/resume",
                                          headers={**self.operator, "If-Match": record["_etag"]})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "agent_not_resumable")

    async def test_deletion_is_conditional_and_leaves_minimal_idempotency_tombstone(self):
        record = await self.ready()
        path = "/api/agents/" + record["id"]
        self.assertEqual((await self.client.delete(path, headers=self.operator)).status_code, 409)
        self.publisher.done.clear()
        result = await self.client.delete(path, headers={**self.operator, "If-Match": record["_etag"]})
        self.assertEqual(result.status_code, 202)
        await asyncio.wait_for(self.publisher.done.wait(), 1)
        deleted = (await self.client.get(path)).json()
        self.assertEqual(deleted["status"], "deleted")
        self.assertEqual(deleted["instructions"], "")
        self.assertEqual(deleted["name"], "Deleted agent")
        self.assertEqual((await self.client.get("/api/agents")).json()["items"], [])
        self.assertEqual(self.store.rows[record["id"]]["ttl"], -1)
        self.assertEqual((await self.create()).status_code, 200)
        self.assertEqual([operation for operation, _ in self.publisher.calls], ["create", "delete"])

    async def test_resume_cannot_reopen_a_deleted_agent_but_repeated_deletion_is_idempotent(self):
        record = await self.ready()
        path = "/api/agents/" + record["id"]
        self.publisher.done.clear()
        await self.client.delete(path, headers={**self.operator, "If-Match": record["_etag"]})
        await asyncio.wait_for(self.publisher.done.wait(), 1)
        deleted = (await self.client.get(path)).json()
        headers = {**self.operator, "If-Match": deleted["_etag"]}
        resumed = await self.client.post(path + "/resume", headers=headers)
        self.assertEqual(resumed.status_code, 409, resumed.text)
        self.assertEqual(resumed.json()["error"], "agent_not_resumable")
        repeated = await self.client.delete(path, headers=headers)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(repeated.json()["status"], "deleted")
        self.assertEqual((await self.client.get(path)).json()["status"], "deleted")
        self.assertEqual([operation for operation, _ in self.publisher.calls], ["create", "delete"])
    async def test_creation_disable_keeps_read_chat_and_operator_deletion_available(self):
        record = await self.ready()
        disabled = replace(self.settings, creation=replace(self.settings.creation, enabled=False))
        async with self.make_client(disabled) as client:
            config = (await client.get("/api/config")).json()["agent_creation"]
            self.assertFalse(config["enabled"])
            self.assertTrue(config["management_enabled"])
            response = await client.post("/api/agents", json=self.body, headers=self.operator)
            self.assertEqual(response.status_code, 503)
            self.assertEqual((await client.get("/api/agents")).json()["items"][0]["id"], record["id"])
            response = await client.delete("/api/agents/" + record["id"],
                                           headers={**self.operator, "If-Match": record["_etag"]})
            self.assertEqual(response.status_code, 202)

    async def test_chat_and_history_resolve_ready_agents_after_application_restart(self):
        record = await self.ready()
        await self.set_chat_availability(record["id"])
        async with self.make_client() as client:
            response = await client.post("/api/reviews", json={"agent_id": record["id"], "input": "Fictional document."})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.gateway.review.call_args.args[0]["agent"], record["runtime_name"])
            saved = await client.post("/api/conversations", json={
                "agent_id": record["id"], "turns": [{"question": "Fictional document.", "result": response.json()}],
            })
            self.assertEqual(saved.status_code, 200, saved.text)
            history = (await client.get("/api/conversations")).json()["items"]
            self.assertEqual(len(history), 1)
            loaded = await client.get("/api/conversations/" + history[0]["id"])
            self.assertEqual(loaded.status_code, 200)
            self.assertEqual(loaded.json()["agent_id"], record["id"])
            config = (await client.get("/api/config")).json()
            self.assertEqual(config["default_agent"], "customer-support-escalation")
            self.assertNotIn(record["id"], [agent["id"] for agent in config["agents"]])
            self.assertEqual(config["agent_availability"]["enabled_agent_ids"], [record["id"]])

    async def test_created_agent_turns_are_budgeted_on_the_model_saved_with_the_record(self):
        record = await self.ready()
        await self.set_chat_availability(record["id"])
        self.assertEqual(set(record["agent"]) & {"model", "template_id"}, set())
        limits = {"test-model": {"requests_per_minute": 1, "tokens_per_minute": 100000}}
        body = {"agent_id": record["id"], "input": "Fictional document."}
        async with self.make_client(replace(self.settings, model_limits=limits)) as client:
            first = await client.post("/api/reviews", json=body)
            second = await client.post("/api/reviews", json=body)
            self.assertEqual((first.status_code, second.status_code), (200, 429))
            self.assertEqual(second.json()["error"], "busy")
            self.assertTrue(1 <= int(second.headers["Retry-After"]) <= 60)
            self.assertEqual(self.gateway.review.await_count, 1)
            self.store.rows[record["id"]]["model"] = "other-model"
            third = await client.post("/api/reviews", json=body)
            self.assertEqual(third.status_code, 200)
            self.assertEqual(self.gateway.review.await_count, 2)

    async def test_not_ready_hidden_foreign_or_forged_agents_cannot_be_invoked(self):
        record = await self.ready()
        await self.set_chat_availability(record["id"])
        for changes in ({"status": "creating"}, {"project": "foreign"},
                        {"runtime_name": "customer-support-escalation-agent"}, {"kind": "review"}):
            original = deepcopy(self.store.rows[record["id"]])
            self.store.rows[record["id"]].update(changes)
            with self.subTest(changes=changes):
                response = await self.client.post("/api/reviews", json={"agent_id": record["id"], "input": "Test only."})
                self.assertEqual((response.status_code, response.json()["error"]), (409, "agent_disabled"))
            self.store.rows[record["id"]] = original
        async with self.make_client(replace(self.settings, visible_agents=("customer-support-escalation",))) as restricted:
            hidden = await restricted.post("/api/reviews", json={"agent_id": "finance-contract-control", "input": "Fictional invoice."})
            self.assertEqual(hidden.status_code, 400)
        self.gateway.review.assert_not_awaited()

    async def test_config_survives_created_agent_storage_outage_but_operations_report_it(self):
        self.store.list_created_agents = AsyncMock(side_effect=CosmosHttpResponseError(status_code=503))
        self.assertEqual((await self.client.get("/api/config")).status_code, 200)
        response = await self.client.get("/api/agents")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"], "agents_unavailable")

    async def test_cosmos_errors_keep_their_status_and_code(self):
        created = await self.ready()
        for failure, status, code in [(404, 404, "agent_not_found"), (409, 409, "agent_changed"), (412, 409, "agent_changed"),
                                      (500, 503, "agents_unavailable")]:
            with self.subTest(failure=failure):
                self.store.get = AsyncMock(side_effect=CosmosHttpResponseError(status_code=failure))
                response = await self.client.get("/api/agents/" + created["id"])
                self.assertEqual((response.status_code, response.json()["error"]), (status, code))

    async def test_no_remote_mutation_when_initial_record_save_fails(self):
        self.store.create = AsyncMock(side_effect=CosmosHttpResponseError(status_code=503))
        response = await self.create()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.publisher.calls, [])

    async def test_lookup_catalogs_report_fixed_local_tools(self):
        expected = {
            "customer-support-escalation": {"lookup_support_account", "lookup_escalation_policy", "calculate_sla_elapsed", "search_policy_guidance"},
            "finance-contract-control": {"lookup_vendor_contract", "lookup_approval_matrix", "calculate_control_math", "search_policy_guidance"},
        }
        for template_id, tools in expected.items():
            with self.subTest(template_id=template_id):
                self.publisher.done.clear()
                self.body.update(idempotency_key=str(uuid4()), template_id=template_id)
                record = await self.ready()
                self.assertEqual(set(record["agent"]["tools"]), tools)
                self.assertEqual(set(record["agent"]["tools"].values()), {record["runtime_name"]})

    async def test_published_guidance_and_model_do_not_drift_when_templates_change(self):
        record = await self.ready()
        changed = deepcopy(TEMPLATES["document-intake"])
        changed.update(description="A later template revision", tools=[{"name": "unpublished_tool"}])
        with patch.dict(TEMPLATES, {"document-intake": changed}):
            loaded = (await self.client.get("/api/agents/" + record["id"])).json()
            self.assertEqual(loaded["agent"], record["agent"])
            self.assertEqual(loaded["model"], "test-model")
        with patch.dict(TEMPLATES, {}, clear=True):
            loaded = await self.client.get("/api/agents/" + record["id"])
            self.assertEqual(loaded.status_code, 200)
            self.assertEqual(loaded.json()["agent"], record["agent"])

    async def test_each_template_gets_the_model_for_its_kind_of_work(self):
        settings = Settings(
            "private", ENDPOINT, ("lab.test",), (ORIGIN,),
            creation=CreationSettings(True, "test-model", KEY_HASH, max_agents=5,
                                      models={"extraction": "fast-model", "tool_calling": "tool-model"}),
            unfinished_agents=True,
        )
        await self.client.aclose()
        self.client = self.make_client(settings)
        config = (await self.client.get("/api/config")).json()["agent_creation"]
        self.assertEqual(config["model"], "test-model")
        self.assertEqual(config["models"], {
            "reasoning": "test-model", "extraction": "fast-model", "tool_calling": "tool-model",
        })
        templates = {item["id"]: item for item in (await self.client.get("/api/agent-templates")).json()["templates"]}
        expected = {
            "document-intake": "fast-model",
            "customer-support-escalation": "tool-model",
            "finance-contract-control": "test-model",
            "purchasing-order-assistant": "tool-model",
        }
        for template_id, model in expected.items():
            with self.subTest(template_id=template_id):
                self.publisher.done.clear()
                self.body.update(idempotency_key=str(uuid4()), template_id=template_id)
                record = await self.ready()
                self.assertEqual(record["model"], model)
                self.assertEqual(record["model_profile"], templates[template_id]["model_profile"])
                self.assertEqual(self.publisher.calls[-1][1]["model"], model)

    async def test_disabled_creation_does_not_advertise_models(self):
        disabled = Settings("private", ENDPOINT, ("lab.test",), (ORIGIN,),
                            creation=CreationSettings(False, "test-model", KEY_HASH, models={"extraction": "fast-model"}))
        async with self.make_client(disabled) as client:
            config = (await client.get("/api/config")).json()["agent_creation"]
        self.assertIsNone(config["model"])
        self.assertIsNone(config["models"])

    async def test_api_query_cannot_turn_a_create_request_into_deletion(self):
        record = await self.ready()
        response = await self.client.post("/api/agents?identifier=" + record["id"],
                                          json=self.body, headers={**self.operator, "If-Match": record["_etag"]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ready")
        self.assertEqual(len(self.publisher.calls), 1)

    async def test_stage_save_failure_prevents_next_publisher_step(self):
        controller = AgentCreations(self.settings, self.store, self.publisher)
        created = await self.ready()
        document = await self.store.get(created["id"])
        self.store.replace = AsyncMock(side_effect=CosmosHttpResponseError(status_code=412))
        await controller.operation_slot.acquire()
        await controller.execute(document, "create")
        self.assertEqual(document["status"], "ready")
        self.assertFalse(controller.operation_slot.locked())


class CreationSettingsTests(unittest.TestCase):
    def test_presenter_mode_is_explicit_private_and_still_requires_a_model(self):
        CreationSettings(True, "model", private_presenter_mode=True).validate("private")
        for settings, mode in (
            (CreationSettings(private_presenter_mode=True), "preview"),
            (CreationSettings(True, "model", private_presenter_mode=True), "preview"),
            (CreationSettings(True, private_presenter_mode=True), "private"),
            (CreationSettings(private_presenter_mode="true"), "private"),
            (CreationSettings(private_presenter_mode=1), "private"),
            (CreationSettings(True, "model", key_sha256="invalid", private_presenter_mode=True), "private"),
        ):
            with self.subTest(settings=settings, mode=mode), self.assertRaises(ValueError):
                settings.validate(mode)
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(CreationSettings.from_env().private_presenter_mode)
        with patch.dict("os.environ", {"WORKBENCH_PRIVATE_PRESENTER_MODE": "true"}):
            self.assertTrue(CreationSettings.from_env().private_presenter_mode)
        for value in ("1", "TRUE", "yes", ""):
            with patch.dict("os.environ", {"WORKBENCH_PRIVATE_PRESENTER_MODE": value}):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    CreationSettings.from_env()

    def test_opt_in_requires_private_mode_model_and_verifier(self):
        for settings, mode in (
            (CreationSettings(True, "model", KEY_HASH), "preview"),
            (CreationSettings(True, "", KEY_HASH), "private"),
            (CreationSettings(True, "model", ""), "private"),
            (CreationSettings(False, max_agents=0), "private"),
            (CreationSettings(False, timeout_seconds=901), "private"),
            (CreationSettings(False, key_sha256="not-a-hash"), "private"),
            (CreationSettings(True, "model", KEY_HASH, models={"creative": "model"}), "private"),
            (CreationSettings(True, "model", KEY_HASH, models={"reasoning": "not a deployment"}), "private"),
            (CreationSettings(True, "model", KEY_HASH, models={"reasoning": 7}), "private"),
            (CreationSettings(True, "model", KEY_HASH, models=["reasoning"]), "private"),
            (CreationSettings(True, "", KEY_HASH, models={"reasoning": "model"}), "private"),
        ):
            with self.subTest(settings=settings, mode=mode), self.assertRaises(ValueError):
                settings.validate(mode)

    def test_model_profiles_are_read_from_json_and_fall_back_to_the_default(self):
        environment = {
            "WORKBENCH_AGENT_CREATION_ENABLED": "true", "WORKBENCH_AGENT_CREATION_MODEL": "default-model",
            "WORKBENCH_CREATION_KEY_SHA256": KEY_HASH,
            "WORKBENCH_AGENT_CREATION_MODELS": '{"reasoning": "reasoning-model"}',
        }
        with patch.dict("os.environ", environment):
            settings = CreationSettings.from_env()
        settings.validate("private")
        self.assertEqual(settings.model_for("reasoning"), "reasoning-model")
        self.assertEqual(settings.model_for("extraction"), "default-model")
        with patch.dict("os.environ", {**environment, "WORKBENCH_AGENT_CREATION_MODELS": ""}):
            self.assertEqual(CreationSettings.from_env().models, {})
        for value in ("not json", "[1"):
            with patch.dict("os.environ", {**environment, "WORKBENCH_AGENT_CREATION_MODELS": value}):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    CreationSettings.from_env()

    def test_preview_reasoning_uses_the_selected_deployment_not_the_work_profile(self):
        settings = CreationSettings(
            False, "model-router",
            models={"reasoning": "reason-model", "tool_calling": "fixed-alias"},
            preview_encrypted_reasoning={"model-router": False, "reason-model": True, "fixed-alias": False},
        )
        settings.validate("private")
        self.assertTrue(settings.preview_includes_encrypted_reasoning("reasoning"))
        self.assertFalse(settings.preview_includes_encrypted_reasoning("extraction"))
        self.assertFalse(settings.preview_includes_encrypted_reasoning("tool_calling"))
        self.assertFalse(settings.preview_includes_encrypted_reasoning("reasoning", deployment="model-router"))
        self.assertTrue(settings.preview_includes_encrypted_reasoning("tool_calling", deployment="reason-model"))
        self.assertTrue(settings.preview_includes_encrypted_reasoning("reasoning", deployment="unlisted-model"))
        self.assertFalse(settings.preview_includes_encrypted_reasoning("tool_calling", deployment="unlisted-model"))
        self.assertTrue(settings.preview_includes_encrypted_reasoning("reasoning", deployment=None))

        unknown = CreationSettings(False, "custom-router")
        self.assertTrue(unknown.preview_includes_encrypted_reasoning("reasoning"))
        self.assertTrue(unknown.preview_includes_encrypted_reasoning("extraction"))
        self.assertFalse(unknown.preview_includes_encrypted_reasoning("tool_calling"))
        overridden = CreationSettings(False, "reason-model", preview_encrypted_reasoning={"reason-model": True})
        self.assertTrue(overridden.preview_includes_encrypted_reasoning("tool_calling"))

    def test_preview_reasoning_environment_requires_a_deployment_to_boolean_map(self):
        with patch.dict("os.environ", {"WORKBENCH_PREVIEW_ENCRYPTED_REASONING": '{"model-router":false,"r":true}'}):
            settings = CreationSettings.from_env()
        settings.validate("private")
        self.assertEqual(settings.preview_encrypted_reasoning, {"model-router": False, "r": True})

        for value in ("not json", "[1"):
            with self.subTest(value=value), patch.dict("os.environ", {"WORKBENCH_PREVIEW_ENCRYPTED_REASONING": value}):
                with self.assertRaisesRegex(ValueError, "WORKBENCH_PREVIEW_ENCRYPTED_REASONING"):
                    CreationSettings.from_env()
        for value in ("null", "[]", '{"model-router":"false"}', '{"model-router":0}', '{"bad name":false}',
                      '{"model-router":null}'):
            with self.subTest(value=value), patch.dict("os.environ", {"WORKBENCH_PREVIEW_ENCRYPTED_REASONING": value}):
                with self.assertRaisesRegex(ValueError, "WORKBENCH_PREVIEW_ENCRYPTED_REASONING"):
                    CreationSettings.from_env().validate("private")

    def test_hosted_reasoning_requires_an_explicit_deployment_to_boolean_map(self):
        with patch.dict("os.environ", {
            "WORKBENCH_HOSTED_ENCRYPTED_REASONING": '{"reason-model":true,"model-router":false}',
        }, clear=True):
            settings = CreationSettings.from_env()
        settings.validate("private")
        self.assertEqual(settings.hosted_encrypted_reasoning, {"reason-model": True, "model-router": False})
        selected = replace(settings, model="model-router", models={"tool_calling": "reason-model"})
        self.assertTrue(selected.hosted_includes_encrypted_reasoning("tool_calling"))
        self.assertFalse(selected.hosted_includes_encrypted_reasoning("reasoning"))
        self.assertFalse(CreationSettings(False, "unknown-model").hosted_includes_encrypted_reasoning("reasoning"))

        for value in ("not json", "[1", "null", "[]", '{"reason-model":"true"}',
                      '{"reason-model":1}', '{"bad name":true}', '{"reason-model":null}'):
            with self.subTest(value=value), patch.dict(
                "os.environ", {"WORKBENCH_HOSTED_ENCRYPTED_REASONING": value}, clear=True,
            ):
                with self.assertRaisesRegex(ValueError, "WORKBENCH_HOSTED_ENCRYPTED_REASONING"):
                    CreationSettings.from_env().validate("private")

    def test_default_is_disabled_and_environment_enablement_is_explicit(self):
        CreationSettings().validate("preview")
        with patch.dict("os.environ", {"WORKBENCH_AGENT_CREATION_ENABLED": "perhaps"}):
            with self.assertRaises(ValueError):
                CreationSettings.from_env()
