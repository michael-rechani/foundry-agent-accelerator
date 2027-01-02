import asyncio
import hashlib
import json
import re
import unittest
from copy import deepcopy
from dataclasses import replace
from unittest.mock import AsyncMock, patch
from uuid import UUID

from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from azure.cosmos.exceptions import CosmosHttpResponseError

from agent_publisher import resource_name
from agent_creation import CreationSettings
from agent_templates import TEMPLATES
from app import Settings, create_app
from entra_auth import EntraAuthSettings
from history import CosmosHistory
from library_preview import DESIGNER_ID, MAX_TOOL_ROUNDS, PREVIEW_AGENT
from log_capture import CapturedLabLogs
from request_guard import RateGate
from .test_entra_auth import ALLOWED_USER_OID, CREATOR_GROUP, KEY_HASH, OPERATOR_KEY, READER_OID, easyauth_headers

CREATED_AGENT_FIELDS = {
    "id", "kind", "project", "name", "template_id", "instructions", "runtime_name", "version", "status", "stage",
    "created_at", "updated_at", "_etag", "error", "events", "operation", "model", "runtime_hash", "model_profile",
    "template", "include_encrypted_reasoning", "created_by",
}


class HistoryTests(CapturedLabLogs, unittest.TestCase):
    def setUp(self):
        self.store = AsyncMock()
        self.store.list_created_agents.return_value = []
        self.settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test", ("testserver",), ("https://testserver",))
        self.client = TestClient(create_app(self.settings, AsyncMock(), self.store))
        self.headers = {"X-Workbench-Request": "1", "Origin": "https://testserver"}
        self.identifier = "a" * 8 + "-" + "b" * 4 + "-" + "c" * 4 + "-" + "d" * 4 + "-" + "e" * 12
        self.body = {"agent_id": "customer-support-escalation", "turns": [{"question": "Review SUP-1", "result": {
            "request_id": "request", "agent": "customer-support-escalation-agent", "text": "Missing timestamp",
            "elapsed_ms": 1000, "receipts": []}}]}
        self.document = {**self.body, "id": self.identifier, "_etag": '"one"', "title": "Review SUP-1", "updated_at": "now"}
        def read_item(identifier):
            if identifier.startswith("agent-availability-"):
                raise CosmosHttpResponseError(status_code=404)
            return self.store.get.return_value

        self.store.get.side_effect = read_item
        self.store.get.return_value = self.document
        self.store.create.side_effect = lambda document: {**document, "_etag": '"one"'}
        self.store.replace.side_effect = lambda document, etag: {**document, "_etag": '"two"'}

    def test_save_uses_shared_partition_and_retention(self):
        response = self.client.post("/api/conversations", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        saved = self.store.create.call_args.args[0]
        self.assertEqual(saved["workspace"], "shared")
        self.assertEqual(saved["ttl"], 2592000)
        self.assertEqual(saved["title"], "Review SUP-1")

    def test_designer_conversation_can_be_saved_listed_reopened_updated_and_deleted(self):
        settings = replace(self.settings, creation=CreationSettings(False, "test-model"))
        client = TestClient(create_app(settings, AsyncMock(), self.store))
        body = deepcopy(self.body)
        body["agent_id"] = DESIGNER_ID
        body["turns"][0]["question"] = "Design a fictional policy Q&A agent."
        body["turns"][0]["result"].update(agent=PREVIEW_AGENT, text='Draft.\n```agent-spec\n{"name":"Policy Q&A"}\n```')
        response = client.post("/api/conversations", json=body, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        saved = self.store.create.call_args.args[0]
        self.assertEqual((saved["workspace"], saved["ttl"]), ("shared", 2592000))
        self.store.get.return_value = {**saved, "_etag": response.json()["_etag"]}
        self.store.list.return_value = {"items": [{
            key: saved[key] for key in ("id", "title", "agent_id", "updated_at")
        }], "cursor": None}

        listing = client.get("/api/conversations", headers=self.headers)
        self.assertEqual(listing.json()["items"][0]["agent_id"], DESIGNER_ID)
        self.assertEqual(
            self.store.list.call_args.args[0],
            [
                "customer-support-escalation",
                "finance-contract-control",
                "document-intake",
                "purchasing-order-assistant",
                "auto",
                DESIGNER_ID,
                "field-ops-copilot",
            ],
        )
        path = f"/api/conversations/{saved['id']}"
        reopened = client.get(path, headers=self.headers).json()["turns"]
        self.assertEqual(reopened, saved["turns"])
        self.assertEqual(reopened[0]["result"]["text"], body["turns"][0]["result"]["text"])
        body["turns"].append({**deepcopy(body["turns"][0]), "question": "Support several fictional policies."})
        self.assertEqual(client.put(path, json=body, headers=self.headers).status_code, 409)
        updated = client.put(path, json=body, headers={**self.headers, "If-Match": '"one"'})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.store.get.return_value = {**self.store.replace.call_args.args[0], "_etag": updated.json()["_etag"]}
        self.assertEqual(len(client.get(path, headers=self.headers).json()["turns"]), 2)
        self.assertEqual(client.delete(path, headers={**self.headers, "If-Match": '"one"'}).status_code, 409)
        self.assertEqual(client.delete(path, headers={**self.headers, "If-Match": '"two"'}).status_code, 200)

    def test_designer_history_requires_the_designer_capability(self):
        body = deepcopy(self.body)
        body["agent_id"] = DESIGNER_ID
        body["turns"][0]["result"]["agent"] = PREVIEW_AGENT
        self.store.get.return_value = {**self.document, **body}
        self.store.list.return_value = {"items": [], "cursor": None}
        for settings in (self.settings, replace(self.settings, library_preview=False,
                                                creation=CreationSettings(False, "test-model"))):
            with self.subTest(settings=settings):
                client = TestClient(create_app(settings, AsyncMock(), self.store))
                self.assertEqual(client.post("/api/conversations", json=body, headers=self.headers).status_code, 400)
                self.assertEqual(client.get(f"/api/conversations/{self.identifier}", headers=self.headers).status_code, 404)
                self.assertEqual(client.get("/api/conversations", headers=self.headers).status_code, 200)
                self.assertNotIn(DESIGNER_ID, self.store.list.call_args.args[0])
        self.store.create.assert_not_called()

    def test_designer_history_does_not_allow_other_previews_or_mismatched_runtime_names(self):
        settings = replace(self.settings, creation=CreationSettings(False, "test-model"))
        client = TestClient(create_app(settings, AsyncMock(), self.store))
        for identifier, runtime in ((DESIGNER_ID, "unconfigured-agent"),
                                    ("library-document-intake", PREVIEW_AGENT),
                                    ("library-missing-template", PREVIEW_AGENT)):
            with self.subTest(identifier=identifier, runtime=runtime):
                body = deepcopy(self.body)
                body["agent_id"] = identifier
                body["turns"][0]["result"]["agent"] = runtime
                self.assertEqual(client.post("/api/conversations", json=body, headers=self.headers).status_code, 400)
        self.store.create.assert_not_called()

    def test_saved_replies_may_include_bounded_token_usage(self):
        usage = {"input_tokens": 40, "output_tokens": 10, "total_tokens": 50, "cached_tokens": None, "reasoning_tokens": 0}
        self.body["turns"][0]["result"]["usage"] = usage
        response = self.client.post("/api/conversations", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.store.create.call_args.args[0]["turns"][0]["result"]["usage"], usage)
        self.store.create.reset_mock()
        for bad in ({**usage, "input_tokens": -1}, {**usage, "cost": 1}, {**usage, "total_tokens": "50"}):
            self.body["turns"][0]["result"]["usage"] = bad
            response = self.client.post("/api/conversations", json=self.body, headers=self.headers)
            self.assertEqual(response.status_code, 400, bad)
        self.store.create.assert_not_called()

    def test_designer_model_observations_round_trip_as_unverified_saved_values(self):
        settings = replace(self.settings, creation=CreationSettings(False, "model-router"))
        client = TestClient(create_app(settings, AsyncMock(), self.store))
        body = deepcopy(self.body)
        body["agent_id"] = DESIGNER_ID
        result = body["turns"][0]["result"]
        result["agent"] = PREVIEW_AGENT
        observation = {"deployment": "model-router", "calls": [
            {"reported_model": "gpt-4.1", "model_status": "reported",
             "usage": {"input_tokens": 40, "output_tokens": 10, "total_tokens": 50,
                       "cached_tokens": None, "reasoning_tokens": 0}},
            {"reported_model": None, "model_status": "not_reported", "usage": None},
            {"reported_model": None, "model_status": "invalid", "usage": None},
        ]}
        result["model_observation"] = observation
        response = client.post("/api/conversations", json=body, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        saved = self.store.create.call_args.args[0]
        self.assertEqual(saved["turns"][0]["result"]["model_observation"], observation)
        self.store.get.return_value = {**saved, "_etag": response.json()["_etag"]}
        reopened = client.get(f"/api/conversations/{saved['id']}", headers=self.headers)
        self.assertEqual(reopened.json()["turns"][0]["result"]["model_observation"], observation)

    def test_model_observations_are_bounded_and_round_trip_for_hosted_and_auto_agents(self):
        settings = replace(self.settings, creation=CreationSettings(False, "model-router"))
        client = TestClient(create_app(settings, AsyncMock(), self.store))
        body = deepcopy(self.body)
        body["agent_id"] = DESIGNER_ID
        result = body["turns"][0]["result"]
        result["agent"] = PREVIEW_AGENT
        call = {"reported_model": "gpt-4.1", "model_status": "reported", "usage": None}
        valid = {"deployment": "model-router", "calls": [call]}
        malformed = (
            {**valid, "deployment": "bad\nname"},
            {**valid, "deployment": "model-router\n"},
            {**valid, "deployment": "x" * 129},
            {**valid, "calls": []},
            {**valid, "calls": [call] * (MAX_TOOL_ROUNDS + 2)},
            {**valid, "calls": [{**call, "reported_model": "bad\nname"}]},
            {**valid, "calls": [{**call, "reported_model": "gpt-4.1\n"}]},
            {**valid, "calls": [{**call, "reported_model": None}]},
            {**valid, "calls": [{**call, "model_status": "not_reported"}]},
            {**valid, "calls": [{**call, "model_status": "unknown"}]},
            {**valid, "calls": [{**call, "usage": {"input_tokens": 3}}]},
            {**valid, "calls": [{**call, "extra": "not allowed"}]},
            {**valid, "extra": "not allowed"},
        )
        for observation in malformed:
            with self.subTest(observation=observation):
                result["model_observation"] = observation
                response = client.post("/api/conversations", json=body, headers=self.headers)
                self.assertEqual(response.status_code, 400, response.text)
        # Malformed model_observation on a hosted agent is also rejected.
        bad_hosted = deepcopy(self.body)
        bad_hosted["turns"][0]["result"]["model_observation"] = {**valid, "calls": []}
        self.assertEqual(client.post("/api/conversations", json=bad_hosted, headers=self.headers).status_code, 400)
        self.store.create.assert_not_called()

        # Hosted flagship conversations persist and reopen valid model_observation cleanly.
        hosted_obs = {
            "deployment": "model-router",
            "calls": [{"reported_model": None, "model_status": "not_reported", "usage": None}],
        }
        hosted = deepcopy(self.body)
        hosted["turns"][0]["result"]["model_observation"] = hosted_obs
        saved_hosted = client.post("/api/conversations", json=hosted, headers=self.headers)
        self.assertEqual(saved_hosted.status_code, 200, saved_hosted.text)
        stored_hosted = self.store.create.call_args.args[0]
        self.assertEqual(stored_hosted["turns"][0]["result"]["model_observation"], hosted_obs)
        self.store.get.return_value = {**stored_hosted, "_etag": saved_hosted.json()["_etag"]}
        reopened_hosted = client.get(f"/api/conversations/{stored_hosted['id']}", headers=self.headers)
        self.assertEqual(reopened_hosted.json()["turns"][0]["result"]["model_observation"], hosted_obs)

        # Auto-routed hosted conversations also persist valid model_observation alongside routing metadata.
        auto_body = deepcopy(self.body)
        auto_body["agent_id"] = "auto"
        auto_body["turns"][0]["result"]["model_observation"] = valid
        auto_body["turns"][0]["result"]["routing"] = {
            "mode": "auto",
            "target_agent_id": "customer-support-escalation",
            "target_label": "Customer Support Escalation",
            "fallback": False,
            "triage_ms": 42,
        }
        saved_auto = client.post("/api/conversations", json=auto_body, headers=self.headers)
        self.assertEqual(saved_auto.status_code, 200, saved_auto.text)
        stored_auto = self.store.create.call_args.args[0]
        self.assertEqual(stored_auto["turns"][0]["result"]["model_observation"], valid)

    def test_legacy_replies_do_not_gain_an_empty_model_observation_when_saved(self):
        self.assertEqual(self.client.post("/api/conversations", json=self.body, headers=self.headers).status_code, 200)
        saved = self.store.create.call_args.args[0]["turns"][0]["result"]
        self.assertNotIn("model_observation", saved)
        reopened = self.client.get(f"/api/conversations/{self.identifier}", headers=self.headers)
        self.assertNotIn("model_observation", reopened.json()["turns"][0]["result"])

    def test_saved_replies_may_include_a_bounded_rating(self):
        turn = self.body["turns"][0]
        self.assertEqual(self.client.post("/api/conversations", json=self.body, headers=self.headers).status_code, 200)
        self.assertNotIn("rating", self.store.create.call_args.args[0]["turns"][0])
        for rating in ({"value": "up"}, {"value": "down", "reason": "Wrong total"}, {"value": "down", "reason": "x" * 200}):
            with self.subTest(rating=rating):
                turn["rating"] = rating
                response = self.client.post("/api/conversations", json=self.body, headers=self.headers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.store.create.call_args.args[0]["turns"][0]["rating"], rating)
        self.store.create.reset_mock()
        for bad in ({"value": "meh"}, {"value": "up", "reason": "x" * 201}, {"value": "up", "reason": ""},
                    {"value": "up", "reason": 5}, {"value": "up", "extra": 1}, {"reason": "no value"}, "up", None):
            with self.subTest(bad=bad):
                turn["rating"] = bad
                response = self.client.post("/api/conversations", json=self.body, headers=self.headers)
                self.assertEqual(response.status_code, 200 if bad is None else 400)
        self.assertEqual(self.store.create.call_count, 1)

    def test_reopened_conversations_return_their_ratings(self):
        self.document["turns"][0]["rating"] = {"value": "down", "reason": "Wrong total"}
        response = self.client.get(f"/api/conversations/{self.identifier}", headers=self.headers)
        self.assertEqual(response.json()["turns"][0]["rating"], {"value": "down", "reason": "Wrong total"})

    def test_stored_receipts_cannot_claim_live_verification(self):
        receipt = {"tool": "invented", "call_id": "one", "verified": True,
                   "agent": "unconfigured-agent", "output": "Synthetic receipt"}
        self.body["turns"][0]["result"]["receipts"] = [receipt]
        response = self.client.post("/api/conversations", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.store.create.call_args.args[0]["turns"][0]["result"]["receipts"][0]["verified"])
        response = self.client.get(f"/api/conversations/{self.identifier}", headers=self.headers)
        self.assertFalse(response.json()["turns"][0]["result"]["receipts"][0]["verified"])
        self.assertTrue(receipt["verified"])

    def test_reopen_update_and_delete_require_current_etag(self):
        path = f"/api/conversations/{self.identifier}"
        self.assertEqual(self.client.get(path, headers=self.headers).json()["turns"], self.body["turns"])
        self.assertEqual(self.client.put(path, json=self.body, headers=self.headers).status_code, 409)
        headers = {**self.headers, "If-Match": '"one"'}
        self.assertEqual(self.client.put(path, json=self.body, headers=headers).json()["_etag"], '"two"')
        self.assertEqual(self.client.delete(path, headers=headers).status_code, 200)

    def test_catalog_and_pagination_are_server_scoped(self):
        self.store.list.return_value = {"items": [], "cursor": "next"}
        response = self.client.get("/api/conversations?cursor=first", headers=self.headers)
        self.assertEqual(response.json()["cursor"], "next")
        self.assertEqual(
            list(self.store.list.call_args.args[0]),
            [
                "customer-support-escalation",
                "finance-contract-control",
                "document-intake",
                "purchasing-order-assistant",
                "auto",
                "field-ops-copilot",
            ],
        )
        restricted = TestClient(
            create_app(replace(self.settings, visible_agents=("customer-support-escalation",)), AsyncMock(), self.store)
        )
        restricted.get("/api/conversations?cursor=second", headers=self.headers)
        self.assertEqual(list(self.store.list.call_args.args[0]), ["customer-support-escalation", "auto"])

    def test_retired_agent_history_stays_readable_and_deletable_but_blocks_new_saves(self):
        retired_id = "22222222-2222-4222-8222-222222222222"
        retired_doc = {
            **deepcopy(self.body),
            "id": retired_id,
            "workspace": "shared",
            "title": "Pump #4 safety check",
            "agent_id": "field-ops-copilot",
            "updated_at": "2026-10-01T00:00:00Z",
            "_etag": '"legacy-1"',
        }
        retired_doc["turns"][0]["result"]["agent"] = "field-ops-copilot-agent"
        retired_doc["turns"][0]["result"]["receipts"] = [
            {"tool": "lookup_equipment_record", "call_id": "call-1", "verified": True, "agent": "field-ops-copilot-agent", "output": "ok"}
        ]
        self.store.get.return_value = retired_doc

        path = f"/api/conversations/{retired_id}"
        reopened = self.client.get(path, headers=self.headers)
        self.assertEqual(reopened.status_code, 200, reopened.text)
        self.assertEqual(reopened.json()["agent_id"], "field-ops-copilot")
        self.assertFalse(reopened.json()["turns"][0]["result"]["receipts"][0]["verified"])

        # New saves and updates against retired agent IDs are rejected.
        create_retired = self.client.post(
            "/api/conversations",
            json={"agent_id": "field-ops-copilot", "turns": retired_doc["turns"]},
            headers=self.headers,
        )
        self.assertEqual((create_retired.status_code, create_retired.json()["error"]), (400, "invalid_conversation"))
        update_retired = self.client.put(
            path,
            json={"agent_id": "field-ops-copilot", "turns": retired_doc["turns"]},
            headers={**self.headers, "If-Match": '"legacy-1"'},
        )
        self.assertEqual((update_retired.status_code, update_retired.json()["error"]), (404, "conversation_not_found"))

        # Existing retired conversation can still be deleted with a valid ETag.
        deleted = self.client.delete(path, headers={**self.headers, "If-Match": '"legacy-1"'})
        self.assertEqual(deleted.status_code, 200, deleted.text)

        # Restricted visible_agents scope without purchasing-order-assistant hides retired field-ops-copilot records.
        restricted = TestClient(
            create_app(replace(self.settings, visible_agents=("customer-support-escalation",)), AsyncMock(), self.store)
        )
        self.assertEqual(restricted.get(path, headers=self.headers).status_code, 404)

    def test_cross_origin_invalid_and_oversize_are_rejected(self):
        with patch.object(RateGate, "try_admit") as admit:
            self.assertEqual(self.client.post("/api/conversations", json=self.body).status_code, 403)
            self.assertEqual(self.client.get("/api/conversations").status_code, 403)
        admit.assert_not_called()
        self.assertEqual(self.client.post("/api/conversations", json={**self.body, "agent_id": "finance-contract-control"}, headers=self.headers).status_code, 400)
        oversize = self.client.post("/api/conversations", content="x" * 524289, headers={**self.headers, "Content-Type": "application/json"})
        self.assertEqual((oversize.status_code, oversize.json()["error"]), (413, "conversation_too_large"))
        self.store.create.assert_not_called()

    def test_blank_questions_are_rejected_instead_of_saving_an_empty_title(self):
        for question in (" ", "\n\t "):
            with self.subTest(question=question):
                body = deepcopy(self.body)
                body["turns"][0]["question"] = question
                response = self.client.post("/api/conversations", json=body, headers=self.headers)
                self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_conversation"))
        self.store.create.assert_not_called()
        body = deepcopy(self.body)
        body["turns"][0]["question"] = "  Padded question  "
        self.assertEqual(self.client.post("/api/conversations", json=body, headers=self.headers).status_code, 200)
        self.assertEqual(self.store.create.call_args.args[0]["title"], "Padded question")

    def test_json_content_type_matches_the_other_routers(self):
        content = json.dumps(self.body)
        for value in ("Application/JSON ; charset=utf-8", "application/json"):
            with self.subTest(value=value):
                response = self.client.post("/api/conversations", content=content, headers={**self.headers, "Content-Type": value})
                self.assertEqual(response.status_code, 200, response.text)
        for value in ("text/plain", "application/jsonp"):
            with self.subTest(value=value):
                response = self.client.post("/api/conversations", content=content, headers={**self.headers, "Content-Type": value})
                self.assertEqual((response.status_code, response.json()["error"]), (415, "json_required"))

    def test_reads_and_deletes_without_origin_need_the_lab_header(self):
        self.store.list.return_value = {"items": [], "cursor": None}
        path = f"/api/conversations/{self.identifier}"
        lab_header = {"X-Workbench-Request": "1", "If-Match": '"one"'}
        for method, target in (("get", "/api/conversations"), ("get", path), ("delete", path)):
            request = getattr(self.client, method)
            self.assertEqual(request(target, headers=lab_header).status_code, 200, (method, target))
            self.assertEqual(request(target).status_code, 403, (method, target))
            self.assertEqual(request(target, headers={**lab_header, "Origin": "https://evil.example"}).status_code, 403)

    def test_cosmos_errors_keep_their_status_and_code(self):
        for failure, status, code in [(404, 404, "conversation_not_found"), (412, 409, "conversation_changed"),
                                      (409, 503, "history_unavailable"), (500, 503, "history_unavailable")]:
            with self.subTest(failure=failure):
                self.store.get.side_effect = CosmosHttpResponseError(status_code=failure)
                response = self.client.get(f"/api/conversations/{self.identifier}", headers=self.headers)
                self.assertEqual((response.status_code, response.json()["error"]), (status, code))

    def test_errors_are_sanitized_and_conflicts_preserved(self):
        self.store.get.side_effect = CosmosHttpResponseError(status_code=412, message="secret")
        response = self.client.get(f"/api/conversations/{self.identifier}", headers=self.headers)
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("secret", response.text)
        self.store.get.side_effect = RuntimeError("secret")
        with self.assertLogs("uvicorn.error", level="ERROR") as logs:
            response = self.client.get(f"/api/conversations/{self.identifier}", headers=self.headers)
        self.assertEqual(response.status_code, 503)
        event = json.loads(logs.records[-1].getMessage())
        self.assertEqual(event["dependency"], "cosmos")
        self.assertEqual(event["error_type"], "RuntimeError")
        self.assertEqual(event["request_id"], response.headers["X-Correlation-ID"])
        self.assertEqual(event["route"], "/api/conversations/{identifier}")
        self.assertNotIn(self.identifier, " ".join(logs.output))
        self.assertNotIn("secret", " ".join(logs.output))

    def test_stalled_history_upload_is_rejected_without_saving(self):
        async def stalled(request):
            await asyncio.Event().wait()
            yield b""

        timeout = asyncio.timeout
        with patch("starlette.requests.Request.stream", stalled), patch(
            "request_guard.asyncio.timeout", side_effect=lambda seconds: timeout(0.01 if seconds == 5 else seconds)
        ):
            response = self.client.post("/api/conversations", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 408)
        self.assertEqual(response.json()["error"], "request_timeout")
        self.store.create.assert_not_called()

    def test_history_rate_limit_blocks_store_and_expires(self):
        self.store.list.return_value = {"items": [], "cursor": None}
        with patch("request_guard.time.monotonic", return_value=100):
            for _ in range(60):
                self.assertEqual(self.client.get("/api/conversations", headers=self.headers).status_code, 200)
            response = self.client.get("/api/conversations", headers=self.headers)
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["Retry-After"], "60")
        self.assertEqual(self.store.list.await_count, 60)
        with patch("request_guard.time.monotonic", return_value=161):
            self.assertEqual(self.client.get("/api/conversations", headers=self.headers).status_code, 200)

    def test_history_deadline_cancels_store_and_releases_capacity(self):
        cancelled = []

        async def stalled(*args):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.append(True)

        timeout = asyncio.timeout
        self.store.list.side_effect = stalled
        with patch("history.asyncio.timeout", side_effect=lambda seconds: timeout(0.01)):
            for _ in range(5):
                response = self.client.get("/api/conversations", headers=self.headers)
                self.assertEqual(response.status_code, 504)
                self.assertEqual(response.json()["error"], "history_timeout")
        self.assertEqual(len(cancelled), 5)

    def test_fifth_concurrent_history_request_is_rejected(self):
        async def scenario():
            release = asyncio.Event()
            full = asyncio.Event()
            active = 0

            async def stalled(*args):
                nonlocal active
                active += 1
                if active == 4:
                    full.set()
                await release.wait()
                return {"items": [], "cursor": None}

            self.store.list.side_effect = stalled
            async with AsyncClient(transport=ASGITransport(app=create_app(self.settings, AsyncMock(), self.store)),
                                   base_url="https://testserver") as client:
                tasks = [asyncio.create_task(client.get("/api/conversations", headers=self.headers)) for _ in range(4)]
                try:
                    await asyncio.wait_for(full.wait(), timeout=2)
                    response = await client.get("/api/conversations", headers=self.headers)
                    self.assertEqual(response.status_code, 429)
                    self.assertEqual(self.store.list.await_count, 4)
                finally:
                    release.set()
                    await asyncio.gather(*tasks)
                self.assertEqual((await client.get("/api/conversations", headers=self.headers)).status_code, 200)

        asyncio.run(scenario())


class FakeQueryResult:
    def __init__(self, items):
        self._items = items

    def __aiter__(self):
        async def iterator():
            for item in self._items:
                yield item

        return iterator()

    def by_page(self, continuation_token=None):
        items = self._items

        class PageIterator:
            def __init__(self):
                self.continuation_token = None
                self._yielded = False

            def __aiter__(self):
                return self

            async def __anext__(self):
                if self._yielded:
                    raise StopAsyncIteration
                self._yielded = True

                async def page():
                    for item in items:
                        yield item

                return page()

        return PageIterator()


class FakeContainer:
    """Applies supported Cosmos queries, partition-key isolation, ordering, and field projection."""

    def __init__(self, rows):
        self.rows = {row["id"]: row for row in rows}
        self.queries = []
        self.partition_keys = []
        self.revision = 0

    def query_items(self, query, parameters=None, partition_key=None, max_item_count=None):
        self.queries.append((query, parameters))
        self.partition_keys.append(partition_key)
        match = re.fullmatch(r"SELECT (.+) FROM c WHERE (.+) ORDER BY c\.updated_at DESC", query)
        assert match, query
        fields = [field.strip() for field in match[1].split(",")]
        assert all(re.fullmatch(r"c\.[a-z_]+", field) for field in fields), match[1]
        values = {parameter["name"]: parameter["value"] for parameter in parameters or []}
        conditions = {
            "c.kind = 'created-agent'": lambda row: row.get("kind") == "created-agent",
            "c.project = @project": lambda row: row.get("project") == values["@project"],
            "NOT IS_DEFINED(c.kind)": lambda row: "kind" not in row,
            "ARRAY_CONTAINS(@agents, c.agent_id)": lambda row: row.get("agent_id") in values["@agents"],
            "c.owner_id = @owner_id": lambda row: row.get("owner_id") == values["@owner_id"],
        }
        assert isinstance(partition_key, str) and (partition_key == "shared" or partition_key.startswith("owner:")), partition_key
        tests = [conditions[condition] for condition in match[2].split(" AND ")]
        rows = sorted(
            (row for row in self.rows.values() if row.get("workspace") == partition_key and all(test(row) for test in tests)),
            key=lambda row: row["updated_at"], reverse=True,
        )
        projected = [{field[2:]: deepcopy(row[field[2:]]) for field in fields if field[2:] in row} for row in rows]
        return FakeQueryResult(projected)

    async def read_item(self, identifier, partition_key):
        row = self.rows.get(identifier)
        if row is None or row.get("workspace") != partition_key:
            raise CosmosHttpResponseError(status_code=404)
        return deepcopy(row)

    async def create_item(self, document):
        self.revision += 1
        self.rows[document["id"]] = {**deepcopy(document), "_etag": f'"{self.revision}"'}
        return deepcopy(self.rows[document["id"]])

    async def replace_item(self, identifier, document, etag, match_condition):
        partition_key = document.get("workspace", "shared")
        if (await self.read_item(identifier, partition_key))["_etag"] != etag:
            raise CosmosHttpResponseError(status_code=412)
        return await self.create_item(document)

    async def delete_item(self, identifier, partition_key, etag, match_condition):
        if (await self.read_item(identifier, partition_key))["_etag"] != etag:
            raise CosmosHttpResponseError(status_code=412)
        del self.rows[identifier]


ENDPOINT = "https://example.services.ai.azure.com/api/projects/test"
MINE = hashlib.sha256(ENDPOINT.encode()).hexdigest()
THEIRS = hashlib.sha256(b"https://other.services.ai.azure.com/api/projects/other").hexdigest()


def created_agent(project, number, updated_at, *, kind="created-agent", status="ready"):
    identifier = f"created-{UUID(int=number)}"
    template = {key: deepcopy(TEMPLATES["document-intake"][key]) for key in (
        "id", "label", "description", "input", "output", "limits", "delegation", "sample_input", "tools")}
    return {
        "id": identifier, "kind": kind, "workspace": "shared", "project": project, "template_id": template["id"],
        "name": f"Fictional helper {number}", "instructions": "Analyze only fictional supplied text.",
        "setup_hash": "a" * 64, "runtime_hash": "b" * 64, "runtime_name": resource_name(identifier),
        "model": "test-model", "model_profile": {"id": "standard"}, "template": template, "version": "1",
        "publication_started": True, "include_encrypted_reasoning": True, "created_by": None,
        "status": status, "stage": status, "operation": "create",
        "created_at": updated_at, "updated_at": updated_at, "error": None, "events": [], "ttl": -1,
        "_etag": f'"{number}"', "_ts": 1,
    }


class CreatedAgentQueryTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.rows = [
            created_agent(MINE, 1, "2026-01-01T00:00:00+00:00"),
            created_agent(THEIRS, 2, "2026-01-02T00:00:00+00:00"),
            created_agent(MINE, 3, "2026-01-03T00:00:00+00:00", status="failed"),
            created_agent(THEIRS, 4, "2026-01-04T00:00:00+00:00"),
            created_agent(MINE, 5, "2026-01-05T00:00:00+00:00", kind="deleted-agent", status="deleted"),
        ]
        self.container = FakeContainer(self.rows)
        self.store = CosmosHistory.__new__(CosmosHistory)
        self.store.container = self.container
        self.headers = {"X-Workbench-Request": "1", "Origin": "https://testserver"}

    def make_client(self):
        settings = Settings("private", ENDPOINT, ("testserver",), ("https://testserver",))
        return AsyncClient(transport=ASGITransport(app=create_app(settings, AsyncMock(), self.store, AsyncMock())),
                           base_url="https://testserver")

    async def test_each_project_gets_only_its_own_agents_newest_first(self):
        mine = await self.store.list_created_agents(MINE)
        self.assertEqual([item["id"] for item in mine], [self.rows[2]["id"], self.rows[0]["id"]])
        self.assertEqual({item["project"] for item in mine}, {MINE})
        theirs = await self.store.list_created_agents(THEIRS)
        self.assertEqual([item["id"] for item in theirs], [self.rows[3]["id"], self.rows[1]["id"]])
        self.assertEqual(await self.store.list_created_agents("unknown"), [])

    async def test_project_is_a_query_parameter_and_only_needed_fields_are_selected(self):
        items = await self.store.list_created_agents(MINE)
        query, parameters = self.container.queries[0]
        self.assertEqual(parameters, [{"name": "@project", "value": MINE}])
        self.assertIn("c.project = @project", query)
        self.assertNotIn(MINE, query)
        self.assertNotIn("*", query)
        self.assertEqual(set(items[0]), CREATED_AGENT_FIELDS)
        for unused in ("setup_hash", "workspace", "publication_started", "ttl", "_ts"):
            self.assertNotIn(unused, items[0])

    async def test_agents_api_lists_only_the_callers_agents_from_the_selected_fields(self):
        async with self.make_client() as client:
            response = await client.get("/api/agents", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual({item["id"]: item["status"] for item in response.json()["items"]},
                         {self.rows[0]["id"]: "ready", self.rows[2]["id"]: "failed"})
        self.assertEqual(len(self.container.queries), 1)

    async def test_legacy_record_without_reasoning_setting_survives_the_query(self):
        del self.container.rows[self.rows[0]["id"]]["include_encrypted_reasoning"]
        async with self.make_client() as client:
            response = await client.get("/api/agents", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        records = {item["id"]: item for item in response.json()["items"]}
        self.assertNotIn("include_encrypted_reasoning", records[self.rows[0]["id"]])
        self.assertIs(records[self.rows[2]["id"]]["include_encrypted_reasoning"], True)

    async def test_conversation_of_a_republished_agent_updates_once_it_is_ready_again(self):
        agent = self.rows[0]
        body = {"agent_id": agent["id"], "turns": [{"question": "Summarize APP-1", "result": {
            "request_id": "request", "agent": agent["runtime_name"], "text": "Missing budget",
            "elapsed_ms": 1000, "receipts": []}}]}
        async with self.make_client() as client:
            saved = (await client.post("/api/conversations", json=body, headers=self.headers)).json()
            path = f"/api/conversations/{saved['id']}"
            update = {**self.headers, "If-Match": saved["_etag"]}
            body["turns"].append({**body["turns"][0], "question": "And APP-2?"})

            self.container.rows[agent["id"]].update(status="creating", operation="resume", version=None)
            self.assertEqual((await client.put(path, json=body, headers=update)).status_code, 404)

            self.container.rows[agent["id"]].update(status="ready", version="2")
            response = await client.put(path, json=body, headers=update)
            self.assertEqual(response.status_code, 200)
            self.assertNotEqual(response.json()["_etag"], saved["_etag"])
            self.assertEqual(len((await client.get(path, headers=self.headers)).json()["turns"]), 2)


class OwnerScopedHistoryTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.container = FakeContainer([])
        self.store = CosmosHistory.__new__(CosmosHistory)
        self.store.container = self.container
        self.base_headers = {"X-Workbench-Request": "1", "Origin": "https://testserver"}
        self.user_a = {
            **self.base_headers,
            **easyauth_headers(ALLOWED_USER_OID, name="Ada Lovelace", upn="ada@contoso.com", groups=(CREATOR_GROUP,)),
        }
        self.user_b = {
            **self.base_headers,
            **easyauth_headers(READER_OID, name="Bob Reader", upn="bob@contoso.com"),
        }
        self.body = {"agent_id": "customer-support-escalation", "turns": [{"question": "Review SUP-1", "result": {
            "request_id": "request", "agent": "customer-support-escalation-agent", "text": "Missing timestamp",
            "elapsed_ms": 1000, "receipts": []}}]}

    def _make_client(self, *, entra_auth=None, creation=None, store=None):
        settings = Settings(
            "private",
            ENDPOINT,
            ("testserver",),
            ("https://testserver",),
            creation=creation or CreationSettings(),
            entra_auth=entra_auth or EntraAuthSettings(enabled=True, allowed_creator_group_ids=(CREATOR_GROUP,)),
        )
        return AsyncClient(
            transport=ASGITransport(app=create_app(settings, AsyncMock(), store if store is not None else self.store)),
            base_url="https://testserver",
        )

    async def test_user_a_saves_lists_opens_updates_and_deletes_own_history_with_owner_partition(self):
        async with self._make_client() as client:
            created = await client.post("/api/conversations", json=self.body, headers=self.user_a)
            self.assertEqual(created.status_code, 200, created.text)
            saved = created.json()
            path = f"/api/conversations/{saved['id']}"

            persisted = self.container.rows[saved["id"]]
            self.assertEqual(persisted["workspace"], f"owner:{ALLOWED_USER_OID}")
            self.assertEqual(persisted["owner_id"], ALLOWED_USER_OID)
            self.assertEqual(persisted["created_by"], {
                "display_name": "Ada Lovelace",
                "principal_name": "ada@contoso.com",
                "principal_id": ALLOWED_USER_OID,
            })
            for sensitive in ("groups", "x-ms-client-principal", "token"):
                self.assertNotIn(sensitive, json.dumps(persisted).lower())

            listed = await client.get("/api/conversations", headers=self.user_a)
            self.assertEqual(listed.status_code, 200)
            self.assertEqual([item["id"] for item in listed.json()["items"]], [saved["id"]])
            query, parameters = self.container.queries[-1]
            self.assertEqual(self.container.partition_keys[-1], f"owner:{ALLOWED_USER_OID}")
            self.assertIn("c.owner_id = @owner_id", query)
            self.assertNotIn(ALLOWED_USER_OID, query)
            self.assertIn({"name": "@owner_id", "value": ALLOWED_USER_OID}, parameters)

            opened = await client.get(path, headers=self.user_a)
            self.assertEqual(opened.status_code, 200)
            self.assertEqual(set(opened.json()), {"id", "title", "agent_id", "turns", "updated_at", "_etag"})
            self.assertEqual(opened.json()["turns"], persisted["turns"])

            updated_body = deepcopy(self.body)
            updated_body["turns"].append({**deepcopy(self.body["turns"][0]), "question": "Follow up"})
            updated = await client.put(path, json=updated_body, headers={**self.user_a, "If-Match": saved["_etag"]})
            self.assertEqual(updated.status_code, 200, updated.text)
            self.assertEqual(self.container.rows[saved["id"]]["workspace"], f"owner:{ALLOWED_USER_OID}")
            self.assertEqual(self.container.rows[saved["id"]]["owner_id"], ALLOWED_USER_OID)

            deleted = await client.delete(path, headers={**self.user_a, "If-Match": updated.json()["_etag"]})
            self.assertEqual(deleted.status_code, 200)
            self.assertEqual(deleted.json(), {"deleted": True})
            self.assertEqual((await client.get("/api/conversations", headers=self.user_a)).json()["items"], [])

    async def test_user_b_cannot_list_open_update_or_delete_user_a_history(self):
        async with self._make_client() as client:
            saved = (await client.post("/api/conversations", json=self.body, headers=self.user_a)).json()
            path = f"/api/conversations/{saved['id']}"

            listed_b = await client.get("/api/conversations", headers=self.user_b)
            self.assertEqual(listed_b.status_code, 200)
            self.assertEqual(listed_b.json()["items"], [])

            # Cross-user GET, PUT, and DELETE fail closed with 404 (not 409) even with missing or matching If-Match.
            self.assertEqual((await client.get(path, headers=self.user_b)).status_code, 404)
            for etag_headers in (self.user_b, {**self.user_b, "If-Match": saved["_etag"]}):
                put_resp = await client.put(path, json=self.body, headers=etag_headers)
                self.assertEqual((put_resp.status_code, put_resp.json()["error"]), (404, "conversation_not_found"))
                del_resp = await client.delete(path, headers=etag_headers)
                self.assertEqual((del_resp.status_code, del_resp.json()["error"]), (404, "conversation_not_found"))

            # User A's record remains intact.
            self.assertEqual((await client.get(path, headers=self.user_a)).status_code, 200)

    async def test_legacy_unowned_records_are_invisible_and_inaccessible_to_entra_users(self):
        legacy_id = "11111111-2222-3333-4444-555555555555"
        self.container.rows[legacy_id] = {
            **deepcopy(self.body),
            "id": legacy_id,
            "workspace": "shared",
            "title": "Legacy shared chat",
            "updated_at": "2026-01-01T00:00:00+00:00",
            "_etag": '"legacy-1"',
        }
        async with self._make_client() as client:
            listed = await client.get("/api/conversations", headers=self.user_a)
            self.assertEqual(listed.status_code, 200)
            self.assertEqual(listed.json()["items"], [])

            path = f"/api/conversations/{legacy_id}"
            self.assertEqual((await client.get(path, headers=self.user_a)).status_code, 404)
            self.assertEqual(
                (await client.put(path, json=self.body, headers={**self.user_a, "If-Match": '"legacy-1"'})).status_code,
                404,
            )
            self.assertEqual(
                (await client.delete(path, headers={**self.user_a, "If-Match": '"legacy-1"'})).status_code,
                404,
            )
            self.assertIn(legacy_id, self.container.rows)

    async def test_app_layer_defense_in_depth_rejects_unowned_or_cross_user_docs_even_if_store_returns_them(self):
        doc_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        malformed_docs = (
            # Legacy record without owner_id
            {**deepcopy(self.body), "id": doc_id, "workspace": "shared", "title": "Legacy", "updated_at": "now", "_etag": '"1"'},
            # Another user's record
            {**deepcopy(self.body), "id": doc_id, "workspace": f"owner:{READER_OID}", "owner_id": READER_OID,
             "title": "Bob", "updated_at": "now", "_etag": '"1"'},
            # Owner partition with mismatched created_by.principal_id
            {**deepcopy(self.body), "id": doc_id, "workspace": f"owner:{ALLOWED_USER_OID}", "owner_id": ALLOWED_USER_OID,
             "created_by": {"display_name": "Bob", "principal_name": "bob@contoso.com", "principal_id": READER_OID},
             "title": "Tampered", "updated_at": "now", "_etag": '"1"'},
        )
        for bad_doc in malformed_docs:
            with self.subTest(title=bad_doc["title"]):
                naive_store = AsyncMock()
                naive_store.get.return_value = bad_doc
                async with self._make_client(store=naive_store) as client:
                    path = f"/api/conversations/{doc_id}"
                    self.assertEqual((await client.get(path, headers=self.user_a)).status_code, 404)
                    self.assertEqual(
                        (await client.put(path, json=self.body, headers={**self.user_a, "If-Match": '"1"'})).status_code,
                        404,
                    )
                    self.assertEqual(
                        (await client.delete(path, headers={**self.user_a, "If-Match": '"1"'})).status_code,
                        404,
                    )
                naive_store.replace.assert_not_called()
                naive_store.delete.assert_not_called()

    async def test_missing_malformed_or_inconsistent_easyauth_headers_fail_closed_even_with_break_glass_key(self):
        entra = EntraAuthSettings(
            enabled=True,
            allowed_creator_group_ids=(CREATOR_GROUP,),
            creation_key_break_glass=True,
        )
        creation = CreationSettings(enabled=True, key_sha256=KEY_HASH, model="gpt-5-mini")
        mock_store = AsyncMock()
        inconsistent = {
            **self.base_headers,
            **easyauth_headers(ALLOWED_USER_OID, name="Ada", upn="ada@contoso.com"),
            "X-MS-CLIENT-PRINCIPAL-ID": READER_OID,
        }
        malformed = {**self.base_headers, "X-MS-CLIENT-PRINCIPAL": "!!!not-base64!!!"}
        break_glass_only = {**self.base_headers, "X-Workbench-Creation-Key": OPERATOR_KEY}
        path = "/api/conversations/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

        async with self._make_client(entra_auth=entra, creation=creation, store=mock_store) as client:
            for headers in (self.base_headers, malformed, inconsistent, break_glass_only):
                for method, target, kwargs in (
                    ("get", "/api/conversations", {}),
                    ("post", "/api/conversations", {"json": self.body}),
                    ("get", path, {}),
                    ("put", path, {"json": self.body}),
                    ("delete", path, {}),
                ):
                    response = await getattr(client, method)(target, headers=headers, **kwargs)
                    self.assertEqual(
                        (response.status_code, response.json()["error"]),
                        (403, "entra_signin_required"),
                        (method, target, headers),
                    )
        mock_store.list.assert_not_called()
        mock_store.get.assert_not_called()
        mock_store.create.assert_not_called()
        mock_store.replace.assert_not_called()
        mock_store.delete.assert_not_called()

    async def test_client_cannot_spoof_ownership_fields_in_conversation_payload(self):
        async with self._make_client() as client:
            for extra in (
                {"owner_id": READER_OID},
                {"workspace": f"owner:{READER_OID}"},
                {"created_by": {"display_name": "Bob", "principal_name": "bob@contoso.com", "principal_id": READER_OID}},
            ):
                response = await client.post("/api/conversations", json={**self.body, **extra}, headers=self.user_a)
                self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_conversation"))
        self.assertEqual(self.container.rows, {})

    async def test_non_entra_mode_preserves_shared_behavior_and_ignores_owner_partition_records(self):
        entra_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        self.container.rows[entra_id] = {
            **deepcopy(self.body),
            "id": entra_id,
            "workspace": f"owner:{ALLOWED_USER_OID}",
            "owner_id": ALLOWED_USER_OID,
            "title": "Entra private chat",
            "updated_at": "2026-01-01T00:00:00+00:00",
            "_etag": '"1"',
        }
        async with self._make_client(entra_auth=EntraAuthSettings(enabled=False)) as client:
            saved = (await client.post("/api/conversations", json=self.body, headers=self.user_a)).json()
            persisted = self.container.rows[saved["id"]]
            self.assertEqual(persisted["workspace"], "shared")
            self.assertNotIn("owner_id", persisted)
            self.assertNotIn("created_by", persisted)

            listed = (await client.get("/api/conversations", headers=self.base_headers)).json()["items"]
            self.assertEqual([item["id"] for item in listed], [saved["id"]])
            self.assertEqual((await client.get(f"/api/conversations/{entra_id}", headers=self.base_headers)).status_code, 404)


if __name__ == "__main__":
    unittest.main()