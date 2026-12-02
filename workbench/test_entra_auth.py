import asyncio
import base64
import hashlib
import json
import os
import unittest
from copy import deepcopy
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from httpx import ASGITransport, AsyncClient

from agent_creation import CreationSettings
from agent_publisher import resource_name
from agent_templates import TEMPLATES
from app import Settings, create_app
from entra_auth import EntraAuthSettings, parse_easyauth_headers, sanitize_created_by
from log_capture import CapturedLabLogs
from test_agent_creation import FakePublisher, MemoryStore

OPERATOR_KEY = "operator-secret-key-with-at-least-thirty-two-characters"
KEY_HASH = hashlib.sha256(OPERATOR_KEY.encode("utf-8")).hexdigest()
CREATOR_GROUP = "33333333-3333-3333-3333-333333333333"
OTHER_GROUP = "99999999-9999-9999-9999-999999999999"
ALLOWED_USER_OID = "44444444-4444-4444-4444-444444444444"
GROUP_MEMBER_OID = "55555555-5555-5555-5555-555555555555"
READER_OID = "66666666-6666-6666-6666-666666666666"


def encode_easyauth_principal(claims, *, auth_typ="aad"):
    payload = {"auth_typ": auth_typ, "claims": claims}
    return base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")


def easyauth_headers(
    oid,
    *,
    name="Ada Lovelace",
    upn="ada@contoso.com",
    groups=(),
    use_wsfed_uris=False,
    extra_headers=None,
):
    oid_typ = "http://schemas.microsoft.com/identity/claims/objectidentifier" if use_wsfed_uris else "oid"
    group_typ = "http://schemas.microsoft.com/ws/2008/06/identity/claims/groups" if use_wsfed_uris else "groups"
    upn_typ = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/upn" if use_wsfed_uris else "preferred_username"
    claims = [
        {"typ": oid_typ, "val": oid},
        {"typ": upn_typ, "val": upn},
        {"typ": "name", "val": name},
        *[{"typ": group_typ, "val": group} for group in groups],
    ]
    headers = {
        "X-MS-CLIENT-PRINCIPAL": encode_easyauth_principal(claims),
        "X-MS-CLIENT-PRINCIPAL-ID": oid,
        "X-MS-CLIENT-PRINCIPAL-NAME": upn,
        "X-MS-CLIENT-PRINCIPAL-IDP": "aad",
    }
    if extra_headers:
        headers.update(extra_headers)
    return headers


class EasyAuthParserTests(unittest.TestCase):
    def test_parses_oidc_and_wsfed_claims_safely(self):
        oidc = parse_easyauth_headers({
            key.lower(): val for key, val in easyauth_headers(
                GROUP_MEMBER_OID, name="Grace Hopper", upn="grace@contoso.com", groups=(CREATOR_GROUP.upper(),),
            ).items()
        })
        self.assertFalse(oidc.malformed)
        self.assertIsNotNone(oidc.principal)
        self.assertEqual(oidc.principal.principal_id, GROUP_MEMBER_OID)
        self.assertEqual(oidc.principal.display_name, "Grace Hopper")
        self.assertEqual(oidc.principal.principal_name, "grace@contoso.com")
        self.assertEqual(oidc.principal.groups, frozenset({CREATOR_GROUP}))

        wsfed = parse_easyauth_headers({
            key.lower(): val for key, val in easyauth_headers(
                ALLOWED_USER_OID, name="Ada Lovelace", upn="ada@contoso.com", groups=(CREATOR_GROUP,), use_wsfed_uris=True,
            ).items()
        })
        self.assertFalse(wsfed.malformed)
        self.assertEqual(wsfed.principal.principal_id, ALLOWED_USER_OID)
        self.assertEqual(wsfed.principal.groups, frozenset({CREATOR_GROUP}))

    def test_accepts_pairwise_sub_in_principal_id_header(self):
        claims = [
            {"typ": "oid", "val": ALLOWED_USER_OID},
            {"typ": "sub", "val": "pairwise-subject-token-123"},
            {"typ": "preferred_username", "val": "ada@contoso.com"},
            {"typ": "name", "val": "Ada Lovelace"},
        ]
        result = parse_easyauth_headers({
            "x-ms-client-principal": encode_easyauth_principal(claims),
            "x-ms-client-principal-id": "pairwise-subject-token-123",
            "x-ms-client-principal-name": "ada@contoso.com",
        })
        self.assertFalse(result.malformed)
        self.assertEqual(result.principal.principal_id, ALLOWED_USER_OID)

    def test_fails_closed_on_malformed_or_inconsistent_headers(self):
        cases = [
            {"x-ms-client-principal": "not-valid-base64!!!"},
            {"x-ms-client-principal": base64.b64encode(b"{not json").decode("ascii")},
            {"x-ms-client-principal": base64.b64encode(b"[]").decode("ascii")},
            {"x-ms-client-principal": encode_easyauth_principal([{"typ": "oid", "val": ALLOWED_USER_OID}], auth_typ="github")},
            {"x-ms-client-principal": encode_easyauth_principal([{"typ": "name", "val": "No OID"}])},
            {"x-ms-client-principal": encode_easyauth_principal([{"typ": "oid", "val": "not-a-guid"}])},
            {"x-ms-client-principal": encode_easyauth_principal([
                {"typ": "oid", "val": ALLOWED_USER_OID}, {"typ": "oid", "val": READER_OID},
            ])},
            {"x-ms-client-principal": encode_easyauth_principal([
                {"typ": "oid", "val": ALLOWED_USER_OID}, {"typ": "groups", "val": "not-a-guid"},
            ])},
            {
                "x-ms-client-principal": encode_easyauth_principal([{"typ": "oid", "val": ALLOWED_USER_OID}]),
                "x-ms-client-principal-id": READER_OID,
            },
            {
                "x-ms-client-principal-id": ALLOWED_USER_OID,
                "x-ms-client-principal-name": "spoofed@contoso.com",
            },
            {
                "x-ms-client-principal": encode_easyauth_principal([{"typ": "oid", "val": ALLOWED_USER_OID}]),
                "x-ms-client-principal-idp": "google",
            },
            {"x-ms-client-principal": "A" * 40000},
        ]
        for headers in cases:
            with self.subTest(headers=headers):
                result = parse_easyauth_headers(headers)
                self.assertTrue(result.malformed)
                self.assertIsNone(result.principal)

    def test_group_overage_claim_does_not_grant_group_membership(self):
        claims = [
            {"typ": "oid", "val": READER_OID},
            {"typ": "preferred_username", "val": "overage@contoso.com"},
            {"typ": "hasgroups", "val": "true"},
            {"typ": "_claim_names", "val": '{"groups":"src1"}'},
        ]
        result = parse_easyauth_headers({"x-ms-client-principal": encode_easyauth_principal(claims)})
        self.assertFalse(result.malformed)
        self.assertEqual(result.principal.groups, frozenset())

    def test_sanitize_created_by_handles_missing_and_invalid_values(self):
        self.assertIsNone(sanitize_created_by(None))
        self.assertIsNone(sanitize_created_by({}))
        self.assertIsNone(sanitize_created_by({"principal_id": "not-a-guid", "display_name": "Ada"}))
        self.assertEqual(
            sanitize_created_by({
                "principal_id": ALLOWED_USER_OID.upper(),
                "display_name": "Ada Lovelace",
                "principal_name": "ada@contoso.com",
                "extra_token": "should-not-leak",
            }),
            {
                "principal_id": ALLOWED_USER_OID,
                "display_name": "Ada Lovelace",
                "principal_name": "ada@contoso.com",
            },
        )


class EntraSettingsValidationTests(unittest.TestCase):
    def _base_settings(self, *, mode="private", creation=None, entra_auth=None):
        return Settings(
            mode,
            "https://example.services.ai.azure.com/api/projects/test" if mode == "private" else "",
            ("testserver",) if mode == "private" else ("localhost",),
            ("https://testserver",) if mode == "private" else ("http://localhost:8080",),
            creation=creation or CreationSettings(enabled=True, model="gpt-5-mini"),
            entra_auth=entra_auth or EntraAuthSettings(enabled=True, allowed_creator_group_ids=(CREATOR_GROUP,)),
        )

    def test_entra_auth_env_parsing_and_validation(self):
        env = {
            "WORKBENCH_ENTRA_AUTH_ENABLED": "true",
            "WORKBENCH_ALLOWED_CREATOR_GROUP_IDS": f" {CREATOR_GROUP.upper()}, {CREATOR_GROUP} ",
            "WORKBENCH_ALLOWED_CREATOR_PRINCIPAL_IDS": ALLOWED_USER_OID,
            "WORKBENCH_CREATION_KEY_BREAK_GLASS": "false",
        }
        with patch.dict(os.environ, env, clear=False):
            parsed = EntraAuthSettings.from_env()
        self.assertTrue(parsed.enabled)
        self.assertEqual(parsed.allowed_creator_group_ids, (CREATOR_GROUP,))
        self.assertEqual(parsed.allowed_creator_principal_ids, (ALLOWED_USER_OID,))
        self.assertFalse(parsed.creation_key_break_glass)

    def test_entra_auth_rejects_preview_presenter_and_unbacked_break_glass(self):
        self._base_settings().validate()
        with self.assertRaises(ValueError):
            self._base_settings(mode="preview").validate()
        with self.assertRaises(ValueError):
            self._base_settings(
                creation=CreationSettings(enabled=True, model="gpt-5-mini", private_presenter_mode=True),
            ).validate()
        with self.assertRaises(ValueError):
            self._base_settings(
                entra_auth=EntraAuthSettings(enabled=True, creation_key_break_glass=True),
            ).validate()
        with self.assertRaises(ValueError):
            self._base_settings(
                creation=CreationSettings(enabled=True, model="gpt-5-mini", key_sha256=KEY_HASH),
                entra_auth=EntraAuthSettings(enabled=False, creation_key_break_glass=True),
            ).validate()
        with patch.dict(os.environ, {"WORKBENCH_ALLOWED_CREATOR_GROUP_IDS": "not-a-guid"}, clear=False):
            with self.assertRaises(ValueError):
                EntraAuthSettings.from_env()


class EntraAgentManagementTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = MemoryStore()
        self.gateway = AsyncMock()
        self.gateway.review.return_value = ("completed", "Ready to chat with this agent.", [])
        self.publisher = FakePublisher(self.store)
        self.base_headers = {"X-Workbench-Request": "1", "Origin": "https://testserver"}

    def _create_body(self):
        return {
            "idempotency_key": str(uuid4()),
            "name": "Entra Checklist",
            "template_id": "document-analyst",
            "instructions": "Review the submitted package for missing budget approvals and risks.",
            "confirm_cost": True,
        }

    def _make_client(self, *, entra_auth=None, key_sha256="", enabled=True):
        settings = Settings(
            "private",
            "https://example.services.ai.azure.com/api/projects/test",
            ("testserver",),
            ("https://testserver",),
            creation=CreationSettings(enabled=enabled, key_sha256=key_sha256, model="gpt-5-mini"),
            entra_auth=entra_auth
            or EntraAuthSettings(
                enabled=True,
                allowed_creator_group_ids=(CREATOR_GROUP,),
                allowed_creator_principal_ids=(ALLOWED_USER_OID,),
                creation_key_break_glass=False,
            ),
            unfinished_agents=True,
        )
        app = create_app(settings, self.gateway, self.store, self.publisher)
        return AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver")

    async def _wait_for_status(self, client, identifier, expected, headers=None):
        for _ in range(40):
            response = await client.get(f"/api/agents/{identifier}", headers=headers or {})
            if response.json()["status"] == expected:
                return response.json()
            await asyncio.sleep(0.01)
        self.fail(f"Agent did not reach {expected}")

    async def test_allowed_entra_user_creates_and_deletes_without_operator_key_and_records_created_by(self):
        headers = {
            **self.base_headers,
            **easyauth_headers(ALLOWED_USER_OID, name="Ada Lovelace", upn="ada@contoso.com"),
        }
        async with self._make_client() as client:
            config = (await client.get("/api/config", headers=headers)).json()
            self.assertEqual(config["agent_creation"]["auth_mode"], "entra")
            self.assertTrue(config["agent_creation"]["can_create_agents"])
            self.assertTrue(config["agent_creation"]["can_manage_agents"])
            self.assertFalse(config["agent_creation"]["requires_operator_key"])
            self.assertFalse(config["agent_creation"]["break_glass_enabled"])
            self.assertEqual(config["user"], {
                "display_name": "Ada Lovelace",
                "principal_name": "ada@contoso.com",
                "principal_id": ALLOWED_USER_OID,
                "can_create_agents": True,
                "can_manage_agents": True,
                "auth_mode": "entra",
            })

            created = await client.post("/api/agents", json=self._create_body(), headers=headers)
            self.assertEqual(created.status_code, 202, created.text)
            record = created.json()
            expected_owner = {
                "display_name": "Ada Lovelace",
                "principal_name": "ada@contoso.com",
                "principal_id": ALLOWED_USER_OID,
            }
            self.assertEqual(record["created_by"], expected_owner)
            ready = await self._wait_for_status(client, record["id"], "ready", headers=headers)
            self.assertEqual(ready["created_by"], expected_owner)
            self.assertEqual(ready["agent"]["created_by"], expected_owner)

            listed = (await client.get("/api/agents", headers=headers)).json()["items"]
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["created_by"], expected_owner)

            deleted = await client.delete(
                f"/api/agents/{record['id']}",
                headers={**headers, "If-Match": ready["_etag"]},
            )
            self.assertEqual(deleted.status_code, 202, deleted.text)
            await self._wait_for_status(client, record["id"], "deleted", headers=headers)

    async def test_allowed_entra_group_member_creates_and_deletes_without_operator_key(self):
        headers = {
            **self.base_headers,
            **easyauth_headers(
                GROUP_MEMBER_OID, name="Grace Hopper", upn="grace@contoso.com", groups=(OTHER_GROUP, CREATOR_GROUP),
                use_wsfed_uris=True,
            ),
        }
        async with self._make_client() as client:
            config = (await client.get("/api/config", headers=headers)).json()
            self.assertTrue(config["user"]["can_create_agents"])
            self.assertFalse(config["agent_creation"]["requires_operator_key"])
            self.assertNotIn("groups", config["user"])

            created = await client.post("/api/agents", json=self._create_body(), headers=headers)
            self.assertEqual(created.status_code, 202, created.text)
            record = created.json()
            self.assertEqual(record["created_by"]["display_name"], "Grace Hopper")
            self.assertEqual(record["created_by"]["principal_id"], GROUP_MEMBER_OID)
            ready = await self._wait_for_status(client, record["id"], "ready", headers=headers)

            deleted = await client.delete(
                f"/api/agents/{record['id']}",
                headers={**headers, "If-Match": ready["_etag"]},
            )
            self.assertEqual(deleted.status_code, 202, deleted.text)

    async def test_unauthorized_signed_in_user_can_read_and_chat_but_gets_403_on_create_resume_and_delete(self):
        creator_headers = {
            **self.base_headers,
            **easyauth_headers(ALLOWED_USER_OID, name="Ada Lovelace", upn="ada@contoso.com"),
        }
        reader_headers = {
            **self.base_headers,
            **easyauth_headers(READER_OID, name="Read Only User", upn="reader@contoso.com", groups=(OTHER_GROUP,)),
        }
        async with self._make_client() as client:
            # Creator creates an agent first so the reader can inspect and chat with it.
            created = await client.post("/api/agents", json=self._create_body(), headers=creator_headers)
            self.assertEqual(created.status_code, 202, created.text)
            ready = await self._wait_for_status(client, created.json()["id"], "ready", headers=creator_headers)

            config = (await client.get("/api/config", headers=reader_headers)).json()
            self.assertEqual(config["agent_creation"]["auth_mode"], "entra")
            self.assertFalse(config["agent_creation"]["can_create_agents"])
            self.assertFalse(config["agent_creation"]["can_manage_agents"])
            self.assertFalse(config["agent_creation"]["requires_operator_key"])
            self.assertEqual(config["user"], {
                "display_name": "Read Only User",
                "principal_name": "reader@contoso.com",
                "principal_id": READER_OID,
                "can_create_agents": False,
                "can_manage_agents": False,
                "auth_mode": "entra",
            })

            # Read endpoints succeed for signed-in non-creators.
            listed = await client.get("/api/agents", headers=reader_headers)
            self.assertEqual(listed.status_code, 200)
            self.assertEqual(len(listed.json()["items"]), 1)

            # Chat endpoint succeeds for signed-in non-creators.
            chat = await client.post(
                "/api/reviews",
                json={"agent_id": ready["id"], "input": "Check APP-42 for missing approvals."},
                headers=reader_headers,
            )
            self.assertEqual(chat.status_code, 200)

            # Create, resume, and delete return 403 Forbidden.
            create_denied = await client.post("/api/agents", json=self._create_body(), headers=reader_headers)
            self.assertEqual(create_denied.status_code, 403)
            self.assertEqual(create_denied.json()["error"], "entra_creator_required")

            resume_denied = await client.post(
                f"/api/agents/{ready['id']}/resume",
                headers={**reader_headers, "If-Match": ready["_etag"]},
            )
            self.assertEqual(resume_denied.status_code, 403)
            self.assertEqual(resume_denied.json()["error"], "entra_creator_required")

            delete_denied = await client.delete(
                f"/api/agents/{ready['id']}",
                headers={**reader_headers, "If-Match": ready["_etag"]},
            )
            self.assertEqual(delete_denied.status_code, 403)
            self.assertEqual(delete_denied.json()["error"], "entra_creator_required")

    async def test_shared_operator_key_is_rejected_by_default_under_entra_mode(self):
        reader_headers = {
            **self.base_headers,
            **easyauth_headers(READER_OID, name="Read Only User", upn="reader@contoso.com"),
            "X-Workbench-Creation-Key": OPERATOR_KEY,
        }
        # Even if a key verifier hash exists in config, break-glass defaults to false so the key must not grant access.
        async with self._make_client(key_sha256=KEY_HASH) as client:
            response = await client.post("/api/agents", json=self._create_body(), headers=reader_headers)
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json()["error"], "entra_creator_required")

    async def test_break_glass_operator_key_works_only_when_explicitly_enabled(self):
        entra = EntraAuthSettings(
            enabled=True,
            allowed_creator_group_ids=(CREATOR_GROUP,),
            creation_key_break_glass=True,
        )
        reader_headers = {
            **self.base_headers,
            **easyauth_headers(READER_OID, name="On Call Engineer", upn="oncall@contoso.com"),
        }
        async with self._make_client(entra_auth=entra, key_sha256=KEY_HASH) as client:
            config = (await client.get("/api/config", headers=reader_headers)).json()
            self.assertTrue(config["agent_creation"]["break_glass_enabled"])
            self.assertTrue(config["agent_creation"]["requires_operator_key"])
            self.assertFalse(config["user"]["can_create_agents"])

            without_key = await client.post("/api/agents", json=self._create_body(), headers=reader_headers)
            self.assertEqual(without_key.status_code, 403)

            wrong_key = await client.post(
                "/api/agents",
                json=self._create_body(),
                headers={**reader_headers, "X-Workbench-Creation-Key": "wrong-key-value-that-is-over-thirty-two-chars"},
            )
            self.assertEqual(wrong_key.status_code, 403)

            with_key = await client.post(
                "/api/agents",
                json=self._create_body(),
                headers={**reader_headers, "X-Workbench-Creation-Key": OPERATOR_KEY},
            )
            self.assertEqual(with_key.status_code, 202, with_key.text)
            self.assertEqual(with_key.json()["created_by"]["principal_id"], READER_OID)
            ready = await self._wait_for_status(client, with_key.json()["id"], "ready", headers=reader_headers)

            # Malformed EasyAuth header fails closed even when break-glass key is valid.
            malformed = await client.delete(
                f"/api/agents/{ready['id']}",
                headers={
                    **self.base_headers,
                    "X-MS-CLIENT-PRINCIPAL": "!!!not-base64!!!",
                    "X-Workbench-Creation-Key": OPERATOR_KEY,
                    "If-Match": ready["_etag"],
                },
            )
            self.assertEqual(malformed.status_code, 403)
            self.assertEqual(malformed.json()["error"], "entra_signin_required")

    async def test_malformed_and_missing_easyauth_headers_fail_closed(self):
        async with self._make_client() as client:
            malformed_headers = {**self.base_headers, "X-MS-CLIENT-PRINCIPAL": "not-valid-base64"}
            config = (await client.get("/api/config", headers=malformed_headers)).json()
            self.assertIsNone(config["user"])
            self.assertFalse(config["agent_creation"]["can_create_agents"])

            for headers in (self.base_headers, malformed_headers):
                response = await client.post("/api/agents", json=self._create_body(), headers=headers)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()["error"], "entra_signin_required")

    async def test_easyauth_headers_are_ignored_when_entra_auth_is_disabled(self):
        spoofed = {
            **self.base_headers,
            **easyauth_headers(ALLOWED_USER_OID, name="Spoofed", upn="spoof@contoso.com", groups=(CREATOR_GROUP,)),
        }
        async with self._make_client(
            entra_auth=EntraAuthSettings(enabled=False, allowed_creator_group_ids=(CREATOR_GROUP,)),
            key_sha256=KEY_HASH,
        ) as client:
            config = (await client.get("/api/config", headers=spoofed)).json()
            self.assertIsNone(config["user"])
            self.assertEqual(config["agent_creation"]["auth_mode"], "operator_key")
            self.assertTrue(config["agent_creation"]["requires_operator_key"])

            denied = await client.post("/api/agents", json=self._create_body(), headers=spoofed)
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(denied.json()["error"], "operator_access_required")

    async def test_preexisting_agent_without_created_by_lists_and_reads_gracefully(self):
        legacy_id = f"created-{uuid4()}"
        endpoint = "https://example.services.ai.azure.com/api/projects/test"
        template = {key: deepcopy(TEMPLATES["document-analyst"][key]) for key in (
            "id", "label", "description", "input", "output", "limits", "delegation", "sample_input", "tools")}
        legacy_doc = {
            "id": legacy_id,
            "kind": "created-agent",
            "workspace": "shared",
            "project": hashlib.sha256(endpoint.encode("utf-8")).hexdigest(),
            "name": "Legacy Checklist",
            "template_id": "document-analyst",
            "instructions": "Review submissions for missing approvals.",
            "runtime_name": resource_name(legacy_id),
            "version": "1",
            "status": "ready",
            "stage": "ready",
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
            "error": None,
            "events": [{"name": "ready", "at": "2026-01-01T00:00:00Z"}],
            "operation": None,
            "model": "gpt-5-mini",
            "runtime_hash": "0" * 64,
            "model_profile": None,
            "template": template,
        }
        await self.store.create(legacy_doc)

        headers = {
            **self.base_headers,
            **easyauth_headers(READER_OID, name="Read Only User", upn="reader@contoso.com"),
        }
        async with self._make_client() as client:
            listed = await client.get("/api/agents", headers=headers)
            self.assertEqual(listed.status_code, 200)
            items = listed.json()["items"]
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["id"], legacy_id)
            self.assertIsNone(items[0]["created_by"])
            self.assertNotIn("created_by", items[0]["agent"])

            detail = await client.get(f"/api/agents/{legacy_id}", headers=headers)
            self.assertEqual(detail.status_code, 200)
            self.assertIsNone(detail.json()["created_by"])
