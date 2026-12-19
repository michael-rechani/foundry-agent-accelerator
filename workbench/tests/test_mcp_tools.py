"""Unit tests for the unified private MCP tool plane and Knowledge Search tool."""

import hashlib
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from agent_runtime import mcp_client
from agent_runtime.demo_tools import create_demo_tools, create_knowledge_tools
from agent_runtime.main import build_agent, read_configuration
from agent_runtime.mcp_client import (
    MCP_PROTOCOL_VERSION,
    list_mcp_tools,
    search_policy_guidance_data,
    validate_mcp_server_url,
    validate_search_endpoint,
    wrap_tools_with_mcp,
)
from app import Settings, create_app
from log_capture import CapturedLabLogs
from mcp_tools import MCPToolPlane


class _FakeHttpResponse:
    def __init__(self, body: dict):
        self._raw = json.dumps(body).encode("utf-8")

    def read(self, _limit: int = -1) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class KnowledgeSearchTests(unittest.TestCase):
    def test_curated_corpus_ranks_matching_policy_and_rejects_unmatched_or_traversal(self):
        support = search_policy_guidance_data(
            "credit approval escalation",
            template_id="customer-support-escalation",
            search_endpoint="",
        )
        self.assertEqual(support["retrieval_mode"], "curated_policy_corpus")
        self.assertGreaterEqual(support["match_count"], 1)
        self.assertEqual(support["matches"][0]["source_id"], "KB-SUP-001")

        purchasing = search_policy_guidance_data(
            "split order three quotes competitive bidding",
            template_id="purchasing-order-assistant",
            search_endpoint="",
        )
        self.assertEqual(purchasing["matches"][0]["source_id"], "KB-PRC-001")

        slash_query = search_policy_guidance_data(
            "SEV-1/SEV-2 escalation",
            template_id="customer-support-escalation",
            search_endpoint="",
        )
        self.assertEqual(slash_query["matches"][0]["source_id"], "KB-SUP-001")

        for bad in ("", " ", "bad\x00query", "zzznotapolicyterm"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                search_policy_guidance_data(bad, search_endpoint="")

    def test_azure_ai_search_uses_keyless_bearer_auth_fixed_select_and_ssrf_validation(self):
        captured = {}

        def fake_opener(request, timeout=10.0):
            captured["url"] = request.full_url
            captured["auth"] = request.get_header("Authorization")
            captured["body"] = json.loads(request.data.decode("utf-8"))
            captured["timeout"] = timeout
            return _FakeHttpResponse({
                "value": [
                    {
                        "id": "POL-LIVE-01",
                        "title": "Enterprise Credit Governance",
                        "category": "Support",
                        "content": "Credits above $500 require VP Customer Success sign-off.",
                        "source_url": "https://intranet.example.internal/policies/credit",
                    }
                ]
            })

        credential = MagicMock()
        credential.get_token.return_value = MagicMock(token="entra-search-token")

        result = search_policy_guidance_data(
            "credit threshold",
            top=99,
            search_endpoint="https://srch-demo-eastus2.search.windows.net/",
            search_index="policy-guidance",
            credential=credential,
            opener=fake_opener,
        )
        self.assertEqual(result["retrieval_mode"], "azure_ai_search")
        self.assertEqual(
            captured["url"],
            "https://srch-demo-eastus2.search.windows.net/indexes('policy-guidance')/docs/search?api-version=2024-07-01",
        )
        self.assertEqual(captured["auth"], "Bearer entra-search-token")
        self.assertEqual(captured["body"]["top"], 5)
        self.assertEqual(captured["body"]["select"], "id,title,content,source_url,category")
        self.assertEqual(result["matches"][0]["source_id"], "POL-LIVE-01")

        for untrusted in (
            "http://srch-demo.search.windows.net",
            "https://evil.example.com",
            "https://srch-demo.search.windows.net:8443",
            "https://user:pass@srch-demo.search.windows.net",
        ):
            with self.subTest(untrusted=untrusted), self.assertRaises(ValueError):
                validate_search_endpoint(untrusted)

    def test_two_tier_rbac_isolates_restricted_policies_to_finance_and_blocks_document_intake(self):
        # 1) Document Assistant is strictly isolated from private knowledge search.
        with self.assertRaisesRegex(ValueError, "not authorized"):
            search_policy_guidance_data(
                "variance override approval",
                template_id="document-intake",
                search_endpoint="",
                restricted_search_index="finance-restricted",
            )
        self.assertEqual(
            create_knowledge_tools(
                "document-intake",
                "document-intake-prompt-agent",
                restricted_search_index="finance-restricted",
            ),
            [],
        )

        # 2) Finance can retrieve Restricted entries (KB-FIN-R01 / KB-FIN-R02) alongside Internal entries.
        finance = search_policy_guidance_data(
            "executive variance override dual signature audit hold",
            template_id="finance-contract-control",
            search_endpoint="",
            restricted_search_index="finance-restricted",
        )
        self.assertEqual(finance["authorized_tiers"], ["Internal", "Restricted"])
        self.assertEqual(finance["indexes_queried"], ["policy-guidance", "finance-restricted"])
        restricted_hits = [m for m in finance["matches"] if m["classification"] == "Restricted"]
        self.assertGreaterEqual(len(restricted_hits), 1)
        self.assertIn(restricted_hits[0]["source_id"], {"KB-FIN-R01", "KB-FIN-R02"})
        self.assertEqual(restricted_hits[0]["index_name"], "finance-restricted")
        self.assertTrue(restricted_hits[0]["effective_date"])

        # 3) Support and Purchasing NEVER receive Restricted entries even if restricted_search_index is passed.
        for template_id in ("customer-support-escalation", "purchasing-order-assistant"):
            with self.subTest(template_id=template_id):
                res = search_policy_guidance_data(
                    "approval audit escalation credit variance",
                    template_id=template_id,
                    search_endpoint="",
                    restricted_search_index="finance-restricted",
                )
                self.assertEqual(res["authorized_tiers"], ["Internal"])
                self.assertEqual(res["indexes_queried"], ["policy-guidance"])
                self.assertTrue(all(m["classification"] == "Internal" for m in res["matches"]))
                self.assertTrue(
                    all(m["source_id"] not in {"KB-FIN-R01", "KB-FIN-R02"} for m in res["matches"])
                )

    def test_two_tier_live_azure_ai_search_queries_restricted_index_only_for_finance(self):
        queried_urls: list[str] = []

        def fake_opener(request, timeout=10.0):
            queried_urls.append(request.full_url)
            if "finance-restricted" in request.full_url:
                return _FakeHttpResponse({
                    "value": [
                        {
                            "id": "KB-FIN-R01",
                            "title": "Executive Variance Override & Dual-Signature Thresholds",
                            "category": "Finance",
                            "content": "Overbilling variances above $25,000 require VP Finance dual sign-off.",
                            "@search.score": 8.4,
                        }
                    ]
                })
            return _FakeHttpResponse({
                "value": [
                    {
                        "id": "KB-FIN-001",
                        "title": "Billing Dispute and Invoice Audit Standards",
                        "category": "Finance",
                        "content": "Compare billed rates against signed rate schedules.",
                        "@search.score": 4.2,
                    }
                ]
            })

        credential = MagicMock()
        credential.get_token.return_value = MagicMock(token="entra-token")

        finance_res = search_policy_guidance_data(
            "variance override dual signature",
            template_id="finance-contract-control",
            search_endpoint="https://srch-demo.search.windows.net",
            search_index="policy-guidance",
            restricted_search_index="finance-restricted",
            credential=credential,
            opener=fake_opener,
        )
        self.assertEqual(len(queried_urls), 2)
        self.assertEqual(finance_res["matches"][0]["source_id"], "KB-FIN-R01")
        self.assertEqual(finance_res["matches"][0]["classification"], "Restricted")
        self.assertEqual(finance_res["matches"][0]["index_name"], "finance-restricted")
        self.assertEqual(finance_res["matches"][1]["classification"], "Internal")

        queried_urls.clear()
        support_res = search_policy_guidance_data(
            "variance override dual signature",
            template_id="customer-support-escalation",
            search_endpoint="https://srch-demo.search.windows.net",
            search_index="policy-guidance",
            restricted_search_index="finance-restricted",
            credential=credential,
            opener=fake_opener,
        )
        self.assertEqual(len(queried_urls), 1)
        self.assertIn("indexes('policy-guidance')", queried_urls[0])
        self.assertTrue(all(m["classification"] == "Internal" for m in support_res["matches"]))


class MCPServerAndClientTests(CapturedLabLogs, unittest.TestCase):
    def setUp(self):
        self.token = "mcp-shared-secret-token-for-unit-tests"
        self.token_sha256 = hashlib.sha256(self.token.encode("utf-8")).hexdigest()
        self.settings = Settings(
            mode="preview",
            endpoint="",
            hosts=("localhost", "127.0.0.1"),
            origins=("http://localhost:8080", "http://127.0.0.1:8080"),
            mcp_token_sha256=self.token_sha256,
        )
        self.plane = MCPToolPlane(bearer_token_sha256=self.token_sha256)
        self.client = TestClient(create_app(self.settings, mcp_plane=self.plane), base_url="http://localhost:8080")
        self.origin_headers = {"Origin": "http://localhost:8080"}
        self.bearer_headers = {"Authorization": f"Bearer {self.token}"}

    def test_config_exposes_mcp_summary_and_tools_endpoint_lists_registry(self):
        config = self.client.get("/api/config").json()
        self.assertEqual(config["mcp"]["endpoint"], "/api/mcp")
        self.assertEqual(config["mcp"]["protocol_version"], MCP_PROTOCOL_VERSION)
        self.assertEqual(config["mcp"]["knowledge_search_mode"], "curated_policy_corpus")

        listed = self.client.get("/api/mcp/tools?template_id=customer-support-escalation")
        self.assertEqual(listed.status_code, 200)
        names = {item["name"] for item in listed.json()["tools"]}
        self.assertEqual(
            names,
            {"lookup_support_account", "lookup_escalation_policy", "calculate_sla_elapsed", "search_policy_guidance"},
        )

    def test_mcp_jsonrpc_lifecycle_template_scoping_and_auth_boundaries(self):
        # Missing bearer token is rejected even with X-Workbench-Request or Origin when a token hash is set.
        for extra_headers in ({}, {"X-Workbench-Request": "1"}, self.origin_headers):
            with self.subTest(headers=extra_headers):
                unauth = self.client.post(
                    "/api/mcp",
                    headers=extra_headers,
                    json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                )
                self.assertEqual(unauth.status_code, 403)

        # Cross-site browser requests are rejected even with Origin.
        cross_site = self.client.post(
            "/api/mcp",
            headers={**self.origin_headers, "Sec-Fetch-Site": "cross-site"},
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        )
        self.assertEqual(cross_site.status_code, 403)

        # Initialize succeeds with bearer token (hosted agent / APIM path without browser Origin).
        init = self.client.post(
            "/api/mcp",
            headers=self.bearer_headers,
            json={"jsonrpc": "2.0", "id": "init-1", "method": "initialize", "params": {}},
        )
        self.assertEqual(init.status_code, 200)
        self.assertEqual(init.headers["mcp-protocol-version"], MCP_PROTOCOL_VERSION)
        self.assertEqual(init.json()["result"]["protocolVersion"], MCP_PROTOCOL_VERSION)

        # Notification returns 202 Accepted with empty body.
        notif = self.client.post(
            "/api/mcp",
            headers=self.bearer_headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        self.assertEqual(notif.status_code, 202)

        # Template-scoped tools/call enforces per-template allowlist and permits slash-containing policy phrases.
        call_ok = self.client.post(
            "/api/mcp",
            headers={**self.bearer_headers, "X-MCP-Template-Id": "customer-support-escalation"},
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "search_policy_guidance", "arguments": {"query": "SEV-1/SEV-2 credit approval"}},
            },
        )
        self.assertEqual(call_ok.status_code, 200)
        result = call_ok.json()["result"]
        self.assertFalse(result["isError"])
        payload = json.loads(result["content"][0]["text"])
        self.assertEqual(payload["status"], "succeeded")
        self.assertIn("KB-SUP-001", payload["output"])

        # Same tool + valid arguments succeeds under its owning template and is refused cross-template.
        call_owner = self.client.post(
            "/api/mcp",
            headers={**self.bearer_headers, "X-MCP-Template-Id": "purchasing-order-assistant"},
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "lookup_catalog_item", "arguments": {"item_query": "CAT-DEMO-101"}},
            },
        )
        self.assertEqual(call_owner.status_code, 200)
        self.assertFalse(call_owner.json()["result"]["isError"])

        call_blocked = self.client.post(
            "/api/mcp",
            headers={**self.bearer_headers, "X-MCP-Template-Id": "customer-support-escalation"},
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "lookup_catalog_item", "arguments": {"item_query": "CAT-DEMO-101"}},
            },
        )
        self.assertEqual(call_blocked.status_code, 200)
        blocked_result = call_blocked.json()["result"]
        self.assertTrue(blocked_result["isError"])
        self.assertEqual(json.loads(blocked_result["content"][0]["text"])["error"], "Invalid tool call")

        # Unknown template scopes fail closed with JSON-RPC -32602.
        unknown_scope = self.client.post(
            "/api/mcp",
            headers={**self.bearer_headers, "X-MCP-Template-Id": "unknown-template"},
            json={"jsonrpc": "2.0", "id": 5, "method": "tools/list", "params": {}},
        )
        self.assertEqual(unknown_scope.status_code, 200)
        self.assertEqual(unknown_scope.json()["error"]["code"], -32602)

    def test_wrap_tools_with_mcp_proxies_calls_over_streamable_http_and_validates_urls(self):
        tools = [
            *create_demo_tools("customer-support-escalation", "lab-mcp-test"),
            *create_knowledge_tools("customer-support-escalation", "lab-mcp-test"),
        ]

        def testclient_opener(request, timeout=15.0):
            headers = {key: value for key, value in request.header_items()}
            response = self.client.post("/api/mcp", content=request.data, headers=headers)
            return _FakeHttpResponse(response.json())

        wrapped = wrap_tools_with_mcp(
            tools,
            mcp_server_url="http://127.0.0.1:8080/api/mcp",
            agent_name="lab-mcp-test",
            template_id="customer-support-escalation",
            token_provider=lambda: self.token,
            opener=testclient_opener,
            allow_localhost=True,
        )
        by_name = {tool.__name__: tool for tool in wrapped}
        raw = by_name["search_policy_guidance"]("escalation credit approval")
        parsed = json.loads(raw)
        self.assertEqual(parsed["status"], "succeeded")
        self.assertIn("KB-SUP-001", parsed["output"])

        # Untrusted MCP endpoints are rejected fail-closed.
        for bad_url in (
            "http://evil.example.com/api/mcp",
            "https://evil.example.com/api/mcp",
            "https://lab.internal.eastus2.azurecontainerapps.io/other-path",
        ):
            with self.subTest(bad_url=bad_url), self.assertRaises(ValueError):
                validate_mcp_server_url(bad_url)

        # Valid private Azure Container Apps and APIM URLs pass validation.
        self.assertEqual(
            validate_mcp_server_url("https://lab.internal.eastus2.azurecontainerapps.io/api/mcp"),
            "https://lab.internal.eastus2.azurecontainerapps.io/api/mcp",
        )
        self.assertEqual(
            validate_mcp_server_url("https://apim-demo.azure-api.net/mcp"),
            "https://apim-demo.azure-api.net/mcp",
        )
        self.assertEqual(
            validate_mcp_server_url("https://apim-demo.azure-api.net/ai-gateway/mcp"),
            "https://apim-demo.azure-api.net/ai-gateway/mcp",
        )

    def test_hosted_runtime_configuration_validates_optional_mcp_and_search_vars(self):
        base = {
            "FOUNDRY_PROJECT_ENDPOINT": "https://demo.services.ai.azure.com/api/projects/demo",
            "FOUNDRY_MODEL_NAME": "gpt-5.4",
            "AGENT_NAME": "demo-agent",
            "AGENT_INSTRUCTIONS": "Help review support issues.",
            "DEMO_TEMPLATE_ID": "customer-support-escalation",
            "AGENT_STORE_RESPONSES": "false",
        }
        raw_env = {
            **base,
            "WORKBENCH_MCP_SERVER_URL": "https://lab.internal.eastus2.azurecontainerapps.io/api/mcp",
            "KNOWLEDGE_SEARCH_ENDPOINT": "https://srch-demo.search.windows.net",
            "KNOWLEDGE_SEARCH_INDEX": "policy-guidance",
        }
        parsed = read_configuration(raw_env)
        self.assertEqual(
            parsed["WORKBENCH_MCP_SERVER_URL"],
            "https://lab.internal.eastus2.azurecontainerapps.io/api/mcp",
        )
        self.assertEqual(parsed["KNOWLEDGE_SEARCH_ENDPOINT"], "https://srch-demo.search.windows.net")

        credential = MagicMock()
        with patch("agent_framework.Agent") as constructor:
            build_agent(credential, raw_env)
            self.assertEqual(len(constructor.call_args.kwargs["tools"]), 4)
        credential.get_token.assert_not_called()

        # Restricted search index is rejected for non-finance templates and accepted for finance.
        with self.assertRaisesRegex(ValueError, "restricted to authorized finance templates"):
            read_configuration({**raw_env, "KNOWLEDGE_SEARCH_RESTRICTED_INDEX": "finance-restricted"})

        finance_parsed = read_configuration({
            **raw_env,
            "DEMO_TEMPLATE_ID": "finance-contract-control",
            "KNOWLEDGE_SEARCH_RESTRICTED_INDEX": "finance-restricted",
        })
        self.assertEqual(finance_parsed["KNOWLEDGE_SEARCH_RESTRICTED_INDEX"], "finance-restricted")

    def test_mcp_probe_reports_two_tier_restricted_index_and_summary(self):
        probed_urls: list[str] = []

        def ok_opener(request, timeout=5.0):
            probed_urls.append(request.full_url)
            return _FakeHttpResponse({"value": []})

        credential = MagicMock()
        credential.get_token.return_value = MagicMock(token="search-probe-token")
        two_tier_plane = MCPToolPlane(
            search_endpoint="https://srch-demo-eastus2.search.windows.net",
            search_index="policy-guidance",
            restricted_search_index="finance-restricted",
            credential=credential,
            search_opener=ok_opener,
        )
        timings = {}
        two_tier_plane.probe_sync(timings)
        self.assertEqual(len(probed_urls), 2)
        self.assertEqual(timings["search_status"], "ready")
        self.assertEqual(timings["restricted_search_status"], "ready")
        self.assertGreaterEqual(timings["restricted_search_ms"], 0)
        summary = two_tier_plane.summary()
        self.assertEqual(summary["knowledge_tiers"]["general"]["classification"], "Internal")
        self.assertEqual(summary["knowledge_tiers"]["restricted"]["classification"], "Restricted")
        self.assertEqual(summary["knowledge_tiers"]["restricted"]["index"], "finance-restricted")
        self.assertTrue(summary["knowledge_tiers"]["restricted"]["configured"])
        self.assertEqual(summary["knowledge_tiers"]["restricted"]["templates"], ["finance-contract-control"])

    def test_mcp_probe_reports_curated_mode_and_live_azure_ai_search_health(self):
        # 1) Curated policy corpus mode (no search_endpoint configured).
        curated_timings = {}
        self.plane.probe_sync(curated_timings)
        self.assertGreaterEqual(curated_timings["tool_count"], 1)
        self.assertEqual(curated_timings["knowledge_mode"], "curated_policy_corpus")
        self.assertEqual(curated_timings["search_status"], "disabled")
        self.assertNotIn("search_ms", curated_timings)

        # 2) Configured Azure AI Search endpoint: lightweight top=0 read-only probe succeeds.
        captured = {}

        def ok_opener(request, timeout=5.0):
            captured["url"] = request.full_url
            captured["auth"] = request.get_header("Authorization")
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return _FakeHttpResponse({"value": []})

        credential = MagicMock()
        credential.get_token.return_value = MagicMock(token="search-probe-token")
        search_plane = MCPToolPlane(
            search_endpoint="https://srch-demo-eastus2.search.windows.net",
            search_index="policy-guidance",
            credential=credential,
            search_opener=ok_opener,
        )
        search_timings = {}
        search_plane.probe_sync(search_timings)
        self.assertEqual(search_timings["knowledge_mode"], "azure_ai_search")
        self.assertEqual(search_timings["search_status"], "ready")
        self.assertGreaterEqual(search_timings["search_ms"], 0)
        self.assertEqual(captured["auth"], "Bearer search-probe-token")
        self.assertEqual(captured["body"], {"search": "*", "top": 0, "count": False})

        # 3) Failing Azure AI Search endpoint surfaces safe error_type without leaking exception message.
        def failing_opener(request, timeout=5.0):
            raise TimeoutError("secret private-dns internal details")

        broken_plane = MCPToolPlane(
            search_endpoint="https://srch-demo-eastus2.search.windows.net",
            search_index="policy-guidance",
            credential=credential,
            search_opener=failing_opener,
        )
        fail_timings = {}
        with self.assertRaises(TimeoutError):
            broken_plane.probe_sync(fail_timings)
        self.assertEqual(fail_timings["search_status"], "unavailable")
        self.assertEqual(fail_timings["error_type"], "TimeoutError")
        self.assertNotIn("secret", json.dumps(fail_timings))

        # 4) /api/health/dependencies degrades cleanly when the MCP probe fails.
        private_settings = Settings(
            mode="private",
            endpoint="https://example.services.ai.azure.com/api/projects/test",
            hosts=("testserver",),
            origins=("https://testserver",),
        )
        gateway = MagicMock()
        gateway.check = AsyncMock()
        gateway.close = AsyncMock()
        with TestClient(create_app(private_settings, gateway=gateway, mcp_plane=broken_plane)) as client:
            health = client.get("/api/health/dependencies")
            self.assertEqual(health.status_code, 503)
            body = health.json()
            self.assertEqual(body["status"], "degraded")
            self.assertEqual(body["foundry"], "ready")
            self.assertEqual(body["mcp"], "unavailable")
            self.assertEqual(body["mcp_detail"]["search_status"], "unavailable")
            self.assertEqual(body["mcp_detail"]["error_type"], "TimeoutError")
            self.assertNotIn("secret", health.text)


class OutboundRequestHardeningTests(unittest.TestCase):
    def serve(self, handler):
        server = HTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_authorized_mcp_calls_do_not_follow_redirects_with_the_bearer_token(self):
        received = []

        class Target(BaseHTTPRequestHandler):
            def do_GET(self):
                received.append(self.headers.get("Authorization"))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_POST = do_GET

            def log_message(self, *_args):
                pass

        target = self.serve(Target)
        destination = f"http://127.0.0.1:{target.server_port}/api/mcp"

        class Redirector(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(302)
                self.send_header("Location", destination)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_args):
                pass

        origin = self.serve(Redirector)
        with self.assertRaisesRegex(ValueError, r"unavailable \(HTTPError\)"):
            list_mcp_tools(
                f"http://127.0.0.1:{origin.server_port}/api/mcp",
                bearer_token="secret-token",
                allow_localhost=True,
                timeout=5,
            )
        self.assertEqual(received, [])

    def test_default_credential_is_created_once_and_reused(self):
        credential = MagicMock()
        credential.get_token.return_value = MagicMock(token="shared-token")
        with patch.object(mcp_client, "_DEFAULT_CREDENTIAL", None), patch(
            "azure.identity.DefaultAzureCredential", return_value=credential,
        ) as factory:
            tokens = [mcp_client._acquire_bearer_token(mcp_client.SEARCH_SCOPE) for _ in range(3)]
        self.assertEqual(tokens, ["shared-token"] * 3)
        factory.assert_called_once_with()
        self.assertEqual(credential.get_token.call_count, 3)

if __name__ == "__main__":
    unittest.main()
