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
from entra_auth import (
    SHARED_WORKSPACE,
    EntraAuthSettings,
    document_owned_by,
    owner_workspace,
    parse_easyauth_headers,
    sanitize_created_by,
)
from history import CosmosHistory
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

    def test_accepts_container_apps_easyauth_legacy_sid_and_unhyphenated_oid_headers(self):
        user_hash = "753743B535D376E446EC63401A948783"
        base_claims = [
            {"typ": "http://schemas.microsoft.com/identity/claims/objectidentifier", "val": ALLOWED_USER_OID},
            {"typ": "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/nameidentifier", "val": "pairwise-sub-123"},
            {"typ": "preferred_username", "val": "ada@contoso.com"},
            {"typ": "name", "val": "Ada Lovelace"},
        ]
        valid_cases = [
            # Unhyphenated 32-hex OID in X-MS-CLIENT-PRINCIPAL-ID
            (base_claims, ALLOWED_USER_OID.replace("-", "").upper(), "aad", "aad"),
            # Legacy 32-hex UserHash with matching stable_sid claim
            ([*base_claims, {"typ": "stable_sid", "val": f"sid:{user_hash.lower()}"}], user_hash, "aad", "aad"),
            ([*base_claims, {"typ": "stable_sid", "val": f"sid:{user_hash.lower()}"}], f"sid:{user_hash.lower()}", "aad", "aad"),
            # Legacy 32-hex UserHash with matching sid: nameidentifier claim
            (
                [
                    {"typ": "http://schemas.microsoft.com/identity/claims/objectidentifier", "val": ALLOWED_USER_OID},
                    {"typ": "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/nameidentifier", "val": f"sid:{user_hash.lower()}"},
                    {"typ": "preferred_username", "val": "ada@contoso.com"},
                ],
                user_hash.lower(),
                "aad",
                "aad",
            ),
            # Legacy 32-hex UserHash or sid:<hex> without explicit stable_sid claim
            (base_claims, user_hash, "aad", "aad"),
            (base_claims, f"sid:{user_hash.lower()}", "aad", "aad"),
            # Cookie session auth_typ=AuthenticationTypes.Federation / Federation with aad IDP header or claim
            (base_claims, user_hash.lower(), "AuthenticationTypes.Federation", "aad"),
            (base_claims, ALLOWED_USER_OID, "Federation", "aad"),
            (
                [*base_claims, {"typ": "http://schemas.microsoft.com/identity/claims/identityprovider", "val": "aad"}],
                ALLOWED_USER_OID,
                "AuthenticationTypes.Federation",
                None,
            ),
            # Container Apps http-auth v1.14 / MISEv1 scheme auth_typ with aad IDP header and Entra tid + oid claims
            (
                [*base_claims, {"typ": "http://schemas.microsoft.com/identity/claims/tenantid", "val": CREATOR_GROUP}],
                ALLOWED_USER_OID,
                "MISE",
                "aad",
            ),
            (
                [*base_claims, {"typ": "tid", "val": CREATOR_GROUP}],
                ALLOWED_USER_OID,
                "Cookies",
                "aad",
            ),
            # B2B guest user with Entra auth_typ=aad and federated home idp claim
            (
                [*base_claims, {"typ": "http://schemas.microsoft.com/identity/claims/identityprovider", "val": "live.com"}],
                ALLOWED_USER_OID,
                "aad",
                "aad",
            ),
        ]
        for claims, header_id, auth_typ, header_idp in valid_cases:
            with self.subTest(header_id=header_id, auth_typ=auth_typ, header_idp=header_idp):
                headers = {
                    "x-ms-client-principal": encode_easyauth_principal(claims, auth_typ=auth_typ),
                    "x-ms-client-principal-id": header_id,
                    "x-ms-client-principal-name": "ada@contoso.com",
                }
                if header_idp is not None:
                    headers["x-ms-client-principal-idp"] = header_idp
                result = parse_easyauth_headers(headers)
                self.assertFalse(result.malformed, result)
                self.assertIsNotNone(result.principal)
                self.assertEqual(result.principal.principal_id, ALLOWED_USER_OID)
                self.assertEqual(result.principal.principal_name, "ada@contoso.com")

    def test_rejects_conflicting_stable_sid_or_unconfirmed_federation_auth_type(self):
        base_claims = [
            {"typ": "oid", "val": ALLOWED_USER_OID},
            {"typ": "stable_sid", "val": "sid:753743b535d376e446ec63401a948783"},
        ]
        invalid_cases = [
            (
                {
                    "x-ms-client-principal": encode_easyauth_principal(base_claims),
                    "x-ms-client-principal-id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                },
                "principal_id_mismatch",
            ),
            (
                {
                    "x-ms-client-principal": encode_easyauth_principal(base_claims),
                    "x-ms-client-principal-id": "arbitrary-spoofed-id",
                },
                "principal_id_mismatch",
            ),
            (
                {
                    "x-ms-client-principal": encode_easyauth_principal(
                        [{"typ": "oid", "val": ALLOWED_USER_OID}],
                        auth_typ="AuthenticationTypes.Federation",
                    ),
                },
                "unsupported_auth_type",
            ),
            (
                {
                    "x-ms-client-principal": encode_easyauth_principal(
                        [
                            {"typ": "oid", "val": ALLOWED_USER_OID},
                            {"typ": "http://schemas.microsoft.com/identity/claims/identityprovider", "val": "b2c_ropc"},
                        ],
                        auth_typ="AuthenticationTypes.Federation",
                    ),
                },
                "unsupported_auth_type",
            ),
            (
                {
                    "x-ms-client-principal": encode_easyauth_principal(
                        [
                            {"typ": "oid", "val": ALLOWED_USER_OID},
                            {"typ": "tid", "val": CREATOR_GROUP},
                        ],
                        auth_typ="github",
                    ),
                    "x-ms-client-principal-idp": "aad",
                },
                "unsupported_auth_type",
            ),
            (
                {
                    "x-ms-client-principal": encode_easyauth_principal(
                        [
                            {"typ": "oid", "val": ALLOWED_USER_OID},
                            {"typ": "tid", "val": CREATOR_GROUP},
                        ],
                        auth_typ="b2c_1_signin",
                    ),
                    "x-ms-client-principal-idp": "aad",
                },
                "unsupported_auth_type",
            ),
            (
                {
                    "x-ms-client-principal": encode_easyauth_principal(
                        [{"typ": "oid", "val": ALLOWED_USER_OID}],
                        auth_typ="MISE",
                    ),
                    "x-ms-client-principal-idp": "aad",
                },
                "unsupported_auth_type",
            ),
            (
                {
                    "x-ms-client-principal": encode_easyauth_principal(
                        [
                            {"typ": "oid", "val": ALLOWED_USER_OID},
                            {"typ": "tid", "val": CREATOR_GROUP},
                        ],
                        auth_typ="MISE",
                    ),
                },
                "unsupported_auth_type",
            ),
            (
                {
                    "x-ms-client-principal": encode_easyauth_principal(
                        [
                            {"typ": "oid", "val": ALLOWED_USER_OID},
                            {"typ": "tid", "val": "not-a-guid"},
                        ],
                        auth_typ="MISE",
                    ),
                    "x-ms-client-principal-idp": "aad",
                },
                "invalid_tid",
            ),
            (
                {
                    "x-ms-client-principal": encode_easyauth_principal(
                        [
                            {"typ": "oid", "val": ALLOWED_USER_OID},
                            {"typ": "tid", "val": CREATOR_GROUP},
                            {"typ": "tid", "val": OTHER_GROUP},
                        ],
                        auth_typ="MISE",
                    ),
                    "x-ms-client-principal-idp": "aad",
                },
                "multiple_tids",
            ),
        ]
        for headers, expected_reason in invalid_cases:
            with self.subTest(expected_reason=expected_reason, headers=headers):
                result = parse_easyauth_headers(headers)
                self.assertTrue(result.malformed)
                self.assertIsNone(result.principal)
                self.assertEqual(result.reason, expected_reason)

        # Diagnostic labels keep safe non-PII scheme tokens while scrubbing emails/names/GUIDs.
        scheme_reject = parse_easyauth_headers({
            "x-ms-client-principal": encode_easyauth_principal([{"typ": "oid", "val": ALLOWED_USER_OID}], auth_typ="MISE"),
        })
        self.assertEqual(scheme_reject.diagnostics["auth_typ"], "mise")
        for sensitive in ("alice@contoso.com", "Alice Example", ALLOWED_USER_OID):
            pii_reject = parse_easyauth_headers({
                "x-ms-client-principal": encode_easyauth_principal([{"typ": "oid", "val": ALLOWED_USER_OID}], auth_typ=sensitive),
            })
            self.assertEqual(pii_reject.diagnostics["auth_typ"], "other")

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


class EntraOwnerHelperTests(unittest.TestCase):
    def test_owner_workspace_normalizes_guid_and_rejects_invalid_values(self):
        self.assertEqual(owner_workspace(ALLOWED_USER_OID.upper()), f"owner:{ALLOWED_USER_OID}")
        for invalid in ("", "shared", "not-a-guid", None, 123):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    owner_workspace(invalid)

    def test_document_owned_by_requires_matching_owner_partition_and_created_by(self):
        valid_doc = {
            "id": "conv-1",
            "workspace": f"owner:{ALLOWED_USER_OID}",
            "owner_id": ALLOWED_USER_OID,
            "created_by": {
                "display_name": "Ada Lovelace",
                "principal_name": "ada@contoso.com",
                "principal_id": ALLOWED_USER_OID,
            },
        }
        self.assertTrue(document_owned_by(valid_doc, ALLOWED_USER_OID))
        self.assertTrue(document_owned_by(valid_doc, ALLOWED_USER_OID.upper()))
        self.assertFalse(document_owned_by(valid_doc, READER_OID))
        self.assertFalse(document_owned_by({**valid_doc, "workspace": SHARED_WORKSPACE}, ALLOWED_USER_OID))
        self.assertFalse(document_owned_by({k: v for k, v in valid_doc.items() if k != "owner_id"}, ALLOWED_USER_OID))
        self.assertFalse(document_owned_by(
            {**valid_doc, "created_by": {**valid_doc["created_by"], "principal_id": READER_OID}},
            ALLOWED_USER_OID,
        ))
        self.assertFalse(document_owned_by(
            {**valid_doc, "created_by": {"display_name": "Ada", "principal_id": "bad-guid"}},
            ALLOWED_USER_OID,
        ))
        self.assertFalse(document_owned_by(None, ALLOWED_USER_OID))
        self.assertFalse(document_owned_by(valid_doc, "not-a-guid"))


class EntraOwnerScopedHistoryAndReviewTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = MemoryStore()
        self.gateway = AsyncMock()
        self.review_result = {
            "summary": "Budget missing",
            "findings": [{"criterion_id": "CRIT-1", "assessment": "gap", "explanation": "No budget supplied.", "citations": []}],
            "questions": ["What is the budget?"],
        }
        self.review_output = [
            {"type": "function_call", "call_id": "call-1", "name": "inspect_application"},
            {"type": "function_call_output", "call_id": "call-1", "output": json.dumps({
                "status": "succeeded", "agent": "application-review-agent", "output": "Budget missing",
            })},
        ]
        self.gateway.review.return_value = ("completed", json.dumps(self.review_result), self.review_output)
        self.publisher = FakePublisher(self.store)
        self.base_headers = {"X-Workbench-Request": "1", "Origin": "https://testserver"}
        self.creator_headers = {
            **self.base_headers,
            **easyauth_headers(ALLOWED_USER_OID, name="Ada Lovelace", upn="ada@contoso.com", groups=(CREATOR_GROUP,)),
        }
        self.reader_headers = {
            **self.base_headers,
            **easyauth_headers(
                READER_OID, name="Read Only User", upn="reader@contoso.com", groups=(),
                extra_headers={"X-MS-CLIENT-PRINCIPAL": encode_easyauth_principal([
                    {"typ": "oid", "val": READER_OID},
                    {"typ": "preferred_username", "val": "reader@contoso.com"},
                    {"typ": "name", "val": "Read Only User"},
                    {"typ": "_claim_names", "val": json.dumps({"groups": "src1"})},
                ])},
            ),
        }
        self.review_body = {
            "title": "Synthetic Entra review",
            "agent_id": "customer-review",
            "criteria": ["Budget supplied"],
            "evidence": [{"id": "SRC-1", "text": "No budget supplied."}],
        }

    def _make_client(self, *, entra_auth=None, key_sha256=""):
        settings = Settings(
            "private",
            "https://example.services.ai.azure.com/api/projects/test",
            ("testserver",),
            ("https://testserver",),
            creation=CreationSettings(enabled=True, key_sha256=key_sha256, model="gpt-5-mini"),
            entra_auth=entra_auth
            or EntraAuthSettings(
                enabled=True,
                allowed_creator_group_ids=(CREATOR_GROUP,),
                allowed_creator_principal_ids=(ALLOWED_USER_OID,),
            ),
            unfinished_agents=True,
        )
        app = create_app(settings, self.gateway, self.store, self.publisher)
        return AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver")

    async def _wait_for_agent(self, client, identifier, headers):
        for _ in range(40):
            response = await client.get(f"/api/agents/{identifier}", headers=headers)
            if response.json()["status"] == "ready":
                return response.json()
            await asyncio.sleep(0.01)
        self.fail("Created agent did not reach ready")

    async def _finish_review_tasks(self):
        for task in list(asyncio.all_tasks()):
            if task.get_coro().__qualname__ == "ReviewRuns.execute":
                await task

    async def test_config_reports_owner_history_scope_only_when_entra_enabled(self):
        async with self._make_client() as client:
            self.assertEqual((await client.get("/api/config", headers=self.creator_headers)).json()["history_scope"], "owner")
        async with self._make_client(entra_auth=EntraAuthSettings(enabled=False), key_sha256=KEY_HASH) as client:
            self.assertEqual((await client.get("/api/config", headers=self.base_headers)).json()["history_scope"], "shared")

    async def test_creator_and_read_only_users_isolate_conversations_including_created_agents(self):
        async with self._make_client() as client:
            created = await client.post("/api/agents", json={
                "idempotency_key": str(uuid4()),
                "name": "Shared Helper",
                "template_id": "document-analyst",
                "instructions": "Review supplied sample text for missing budget details.",
                "confirm_cost": True,
            }, headers=self.creator_headers)
            self.assertEqual(created.status_code, 202, created.text)
            ready = await self._wait_for_agent(client, created.json()["id"], self.creator_headers)

            conv_body = {
                "agent_id": ready["id"],
                "turns": [{"question": "Check APP-99", "result": {
                    "request_id": "req-1", "agent": ready["agent"]["agent"], "text": "Checked.",
                    "elapsed_ms": 500, "receipts": [],
                }}],
            }
            saved_a = (await client.post("/api/conversations", json=conv_body, headers=self.creator_headers)).json()
            saved_b = (await client.post("/api/conversations", json=conv_body, headers=self.reader_headers)).json()

            self.assertEqual(
                [item["id"] for item in (await client.get("/api/conversations", headers=self.creator_headers)).json()["items"]],
                [saved_a["id"]],
            )
            self.assertEqual(
                [item["id"] for item in (await client.get("/api/conversations", headers=self.reader_headers)).json()["items"]],
                [saved_b["id"]],
            )

            # Even an allowed creator cannot open, update, or delete another user's saved conversation.
            path_b = f"/api/conversations/{saved_b['id']}"
            self.assertEqual((await client.get(path_b, headers=self.creator_headers)).status_code, 404)
            self.assertEqual(
                (await client.put(path_b, json=conv_body, headers={**self.creator_headers, "If-Match": saved_b["_etag"]})).status_code,
                404,
            )
            self.assertEqual(
                (await client.delete(path_b, headers={**self.creator_headers, "If-Match": saved_b["_etag"]})).status_code,
                404,
            )

            # Read-only user can open and delete their own conversation, and cannot access creator's conversation.
            self.assertEqual((await client.get(f"/api/conversations/{saved_a['id']}", headers=self.reader_headers)).status_code, 404)
            self.assertEqual((await client.get(path_b, headers=self.reader_headers)).status_code, 200)
            self.assertEqual(
                (await client.delete(path_b, headers={**self.reader_headers, "If-Match": saved_b["_etag"]})).status_code,
                200,
            )

    async def test_saved_reviews_are_owner_scoped_and_fail_closed_across_users_and_unauthenticated_requests(self):
        entra = EntraAuthSettings(
            enabled=True,
            allowed_creator_group_ids=(CREATOR_GROUP,),
            creation_key_break_glass=True,
        )
        # Seed a legacy unowned review in the shared partition.
        legacy_review_id = f"review-{uuid4()}"
        await self.store.create({
            **deepcopy(self.review_body),
            "id": legacy_review_id,
            "kind": "review",
            "workspace": SHARED_WORKSPACE,
            "status": "draft",
            "runs": [],
            "updated_at": "2026-01-01T00:00:00+00:00",
            "ttl": 2592000,
        })

        async with self._make_client(entra_auth=entra, key_sha256=KEY_HASH) as client:
            # Missing, malformed, or break-glass-only headers fail closed with 403 entra_signin_required.
            for headers in (
                self.base_headers,
                {**self.base_headers, "X-MS-CLIENT-PRINCIPAL": "invalid-base64"},
                {**self.base_headers, "X-Workbench-Creation-Key": OPERATOR_KEY},
            ):
                for method, path, kwargs in (
                    ("get", "/api/review-runs", {}),
                    ("post", "/api/review-runs", {"json": self.review_body}),
                    ("get", f"/api/review-runs/{legacy_review_id}", {}),
                ):
                    resp = await getattr(client, method)(path, headers=headers, **kwargs)
                    self.assertEqual((resp.status_code, resp.json()["error"]), (403, "entra_signin_required"))

            # User A creates, lists, opens, executes, and adds evidence to their own review.
            created = await client.post("/api/review-runs", json=self.review_body, headers=self.creator_headers)
            self.assertEqual(created.status_code, 201, created.text)
            review = created.json()
            review_id = review["id"]
            self.assertNotIn("owner_id", review)
            self.assertNotIn("workspace", review)
            persisted = self.store.rows[review_id]
            self.assertEqual(persisted["workspace"], f"owner:{ALLOWED_USER_OID}")
            self.assertEqual(persisted["owner_id"], ALLOWED_USER_OID)
            self.assertEqual(persisted["created_by"]["principal_id"], ALLOWED_USER_OID)

            # User A sees only their own review (not the legacy unowned review).
            listed_a = (await client.get("/api/review-runs", headers=self.creator_headers)).json()["items"]
            self.assertEqual([item["id"] for item in listed_a], [review_id])
            self.assertEqual((await client.get(f"/api/review-runs/{legacy_review_id}", headers=self.creator_headers)).status_code, 404)

            # Execute User A's review; background persistence preserves ownership metadata.
            started = await client.post(
                f"/api/review-runs/{review_id}/execute",
                headers={**self.creator_headers, "If-Match": review["_etag"]},
            )
            self.assertEqual(started.status_code, 202, started.text)
            await self._finish_review_tasks()
            waiting = (await client.get(f"/api/review-runs/{review_id}", headers=self.creator_headers)).json()
            self.assertEqual(waiting["status"], "waiting_input")
            self.assertEqual(self.store.rows[review_id]["owner_id"], ALLOWED_USER_OID)
            self.assertEqual(self.store.rows[review_id]["workspace"], f"owner:{ALLOWED_USER_OID}")

            # User B cannot list, open, execute, resume, or add evidence to User A's review (404).
            self.assertEqual((await client.get("/api/review-runs", headers=self.reader_headers)).json()["items"], [])
            for method, path, kwargs in (
                ("get", f"/api/review-runs/{review_id}", {}),
                ("post", f"/api/review-runs/{review_id}/execute", {"headers": {**self.reader_headers, "If-Match": waiting["_etag"]}}),
                ("post", f"/api/review-runs/{review_id}/resume", {
                    "headers": {**self.reader_headers, "If-Match": waiting["_etag"]},
                    "json": {"confirm_cost": True},
                }),
                ("post", f"/api/review-runs/{review_id}/evidence", {
                    "headers": {**self.reader_headers, "If-Match": waiting["_etag"]},
                    "json": {"id": "SRC-2", "text": "Budget is $12000."},
                }),
            ):
                headers = kwargs.pop("headers", self.reader_headers)
                resp = await getattr(client, method)(path, headers=headers, **kwargs)
                self.assertEqual((resp.status_code, resp.json()["error"]), (404, "not_found"))

            # User A can add evidence to their own waiting review.
            added = await client.post(
                f"/api/review-runs/{review_id}/evidence",
                headers={**self.creator_headers, "If-Match": waiting["_etag"]},
                json={"id": "SRC-2", "text": "Budget is $12000."},
            )
            self.assertEqual(added.status_code, 200, added.text)
            self.assertEqual(added.json()["status"], "draft")

    async def test_cosmos_list_reviews_scopes_by_owner_partition_and_parameter(self):
        from test_history import FakeContainer

        container = FakeContainer([
            {
                "id": "review-a", "kind": "review", "workspace": f"owner:{ALLOWED_USER_OID}",
                "owner_id": ALLOWED_USER_OID, "title": "Ada review", "agent_id": "customer-review",
                "status": "draft", "updated_at": "2026-01-02T00:00:00+00:00",
            },
            {
                "id": "review-b", "kind": "review", "workspace": f"owner:{READER_OID}",
                "owner_id": READER_OID, "title": "Bob review", "agent_id": "customer-review",
                "status": "draft", "updated_at": "2026-01-03T00:00:00+00:00",
            },
            {
                "id": "review-legacy", "kind": "review", "workspace": SHARED_WORKSPACE,
                "title": "Legacy review", "agent_id": "customer-review",
                "status": "draft", "updated_at": "2026-01-04T00:00:00+00:00",
            },
        ])
        store = CosmosHistory.__new__(CosmosHistory)
        store.container = container

        owner_page = await store.list_reviews(["customer-review"], None, owner_id=ALLOWED_USER_OID)
        self.assertEqual([item["id"] for item in owner_page["items"]], ["review-a"])
        query, params = container.queries[-1]
        self.assertEqual(container.partition_keys[-1], f"owner:{ALLOWED_USER_OID}")
        self.assertIn("c.owner_id = @owner_id", query)
        self.assertIn({"name": "@owner_id", "value": ALLOWED_USER_OID}, params)

        shared_page = await store.list_reviews(["customer-review"], None)
        self.assertEqual([item["id"] for item in shared_page["items"]], ["review-legacy"])
        self.assertEqual(container.partition_keys[-1], SHARED_WORKSPACE)

    async def test_easyauth_rejection_logs_once_per_request_without_pii(self):
        secret_upn = "sensitive-user@contoso.example"
        secret_name = "Sensitive Person"
        bad_headers = {
            **self.base_headers,
            "X-MS-CLIENT-PRINCIPAL": encode_easyauth_principal([
                {"typ": "preferred_username", "val": secret_upn},
                {"typ": "name", "val": secret_name},
                {"typ": "stable_sid", "val": "sid:753743b535d376e446ec63401a948783"},
            ]),
            "X-MS-CLIENT-PRINCIPAL-ID": "753743b535d376e446ec63401a948783",
            "X-MS-CLIENT-PRINCIPAL-NAME": secret_upn,
            "X-MS-CLIENT-PRINCIPAL-IDP": "aad",
        }
        async with self._make_client() as client:
            # /api/config inspects EasyAuth multiple times; malformed headers must log exactly once without PII.
            with self.assertLogs("uvicorn.error", level="INFO") as captured:
                response = await client.get("/api/config", headers=bad_headers)
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.json()["user"])
            rejections = [
                json.loads(record.getMessage())
                for record in captured.records
                if '"workbench_easyauth_rejected"' in record.getMessage()
            ]
            self.assertEqual(len(rejections), 1)
            event = rejections[0]
            self.assertEqual(event["reason"], "missing_oid")
            self.assertTrue(event["malformed"])
            self.assertTrue(event["has_principal"])
            self.assertEqual(event["header_id_kind"], "hex32")
            self.assertEqual(event["idp"], "aad")
            self.assertEqual(event["auth_typ"], "aad")
            self.assertEqual(event["oid_count"], 0)
            self.assertIn("stable_sid", event["claim_types"])
            serialized = json.dumps(event)
            for pii in (secret_upn, secret_name, "753743b535d376e446ec63401a948783"):
                self.assertNotIn(pii, serialized)

            # Unauthenticated /api/conversations with no headers logs missing_headers once.
            with self.assertLogs("uvicorn.error", level="INFO") as captured:
                denied = await client.get("/api/conversations", headers=self.base_headers)
            self.assertEqual((denied.status_code, denied.json()["error"]), (403, "entra_signin_required"))
            rejections = [
                json.loads(record.getMessage())
                for record in captured.records
                if '"workbench_easyauth_rejected"' in record.getMessage()
            ]
            self.assertEqual(len(rejections), 1)
            self.assertEqual(rejections[0]["reason"], "missing_headers")
            self.assertFalse(rejections[0]["malformed"])

            # Unauthenticated /api/config without headers does not emit a rejection warning.
            with self.assertLogs("uvicorn.error", level="INFO") as captured:
                ok_config = await client.get("/api/config", headers=self.base_headers)
            self.assertEqual(ok_config.status_code, 200)
            self.assertEqual(
                [r for r in captured.records if '"workbench_easyauth_rejected"' in r.getMessage()],
                [],
            )

            # Valid EasyAuth headers emit no rejection warning.
            with self.assertLogs("uvicorn.error", level="INFO") as captured:
                ok_conv = await client.get("/api/conversations", headers=self.creator_headers)
            self.assertEqual(ok_conv.status_code, 200)
            self.assertEqual(
                [r for r in captured.records if '"workbench_easyauth_rejected"' in r.getMessage()],
                [],
            )
