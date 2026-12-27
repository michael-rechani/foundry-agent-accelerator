import json
import sys
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from agent_creation import CreationSettings
from agent_templates import TEMPLATE_METADATA
from app import FoundryGateway, Settings
from fastapi.testclient import TestClient
from log_capture import CapturedLabLogs

from .availability_fixture import create_app_with_enabled_builtins as create_app


class LibraryPreviewTests(CapturedLabLogs, unittest.TestCase):
    def setUp(self):
        self.gateway = AsyncMock()
        self.gateway.review.return_value = ("completed", "Finding APP-1", [])
        self.gateway.preview.return_value = ("completed", "Preview answer", [])
        self.settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                                 ("testserver",), ("https://testserver",), unfinished_agents=True,
                                 creation=CreationSettings(False, "test-model", models={"reasoning": "reason-model"}))
        self.client = TestClient(create_app(self.settings, self.gateway))
        self.headers = {"X-Workbench-Request": "1", "Origin": "https://testserver"}

    def test_configuration_reports_preview_capability(self):
        self.assertEqual(self.client.get("/api/config").json()["library_preview"], {
            "enabled": True, "reason": None, "agent": "lab-library-preview",
            "default_model": "test-model", "benchmark_models": ["test-model", "reason-model"],
        })
        for settings, reason, base_url in (
            (replace(self.settings, library_preview=False, extra_benchmark_models=("gpt-4.1",)),
             "not_enabled", "http://testserver"),
            (replace(self.settings, creation=CreationSettings(),
                     model_limits={"gpt-4.1": {"requests_per_minute": 5, "tokens_per_minute": 10000}}),
             "model_not_configured", "http://testserver"),
            (Settings("preview", "", ("localhost",), ("http://localhost",),
                      creation=CreationSettings(False, "test-model"), extra_benchmark_models=("gpt-4.1",)),
             "local_preview", "http://localhost"),
        ):
            config = TestClient(create_app(settings, self.gateway), base_url=base_url).get("/api/config").json()
            self.assertEqual(config["library_preview"], {
                "enabled": False, "reason": reason, "agent": "lab-library-preview",
                "default_model": None, "benchmark_models": [],
            })

    def test_benchmark_models_allowlist_order_deduplication_and_env_validation(self):
        limit = {"requests_per_minute": 10, "tokens_per_minute": 10000}
        settings = replace(
            self.settings,
            creation=CreationSettings(
                False, "model-router",
                models={"reasoning": "gpt-5.4", "extraction": "model-router", "tool_calling": "gpt-4.1-mini"},
            ),
            model_limits={"zeta-model": limit, "gpt-4.1": limit, "gpt-5.4": limit, "alpha-model": limit},
            extra_benchmark_models=("custom-b", "gpt-4.1", "custom-a"),
        )
        self.assertEqual(
            settings.benchmark_models,
            ("model-router", "gpt-5.4", "gpt-4.1-mini", "alpha-model", "gpt-4.1", "zeta-model", "custom-b", "custom-a"),
        )
        config = TestClient(create_app(settings, self.gateway)).get("/api/config").json()["library_preview"]
        self.assertEqual(config["default_model"], "model-router")
        self.assertEqual(config["benchmark_models"], list(settings.benchmark_models))

        with patch.dict("os.environ", {"WORKBENCH_BENCHMARK_MODELS": " gpt-4.1 , gpt-4.1-mini, gpt-4.1 , "}):
            self.assertEqual(Settings.from_env().extra_benchmark_models, ("gpt-4.1", "gpt-4.1-mini"))
        with patch.dict("os.environ", {"WORKBENCH_BENCHMARK_MODELS": "   "}):
            self.assertEqual(Settings.from_env().extra_benchmark_models, ())
        for bad in ("bad model", "../secret", "-leading", "a" * 129):
            with self.subTest(bad=bad), patch.dict("os.environ", {"WORKBENCH_BENCHMARK_MODELS": bad}):
                with self.assertRaisesRegex(ValueError, "WORKBENCH_BENCHMARK_MODELS"):
                    Settings.from_env()
            with self.subTest(direct=bad), self.assertRaisesRegex(ValueError, "WORKBENCH_BENCHMARK_MODELS"):
                create_app(replace(self.settings, extra_benchmark_models=(bad,)), self.gateway)
        with self.assertRaisesRegex(ValueError, "WORKBENCH_BENCHMARK_MODELS"):
            create_app(replace(self.settings, extra_benchmark_models=["gpt-4.1"]), self.gateway)

    def test_preview_model_override_routes_budgets_reasoning_logs_and_observation(self):
        reply = SimpleNamespace(
            status="completed", output_text="Benchmark answer", model="gpt-4.1-2025-04-14",
            usage={"input_tokens": 12, "output_tokens": 5, "total_tokens": 17},
            model_dump=lambda **_: {"output": []},
        )
        router_reply = SimpleNamespace(
            status="completed", output_text="Router answer", model="gpt-4.1-mini-2025-04-14",
            usage={"input_tokens": 10, "output_tokens": 4, "total_tokens": 14},
            model_dump=lambda **_: {"output": []},
        )
        openai_client, project = MagicMock(), MagicMock()
        openai_client.responses.create = AsyncMock(side_effect=[reply, router_reply, router_reply, router_reply])
        project.get_openai_client.return_value = openai_client
        limits = {
            "model-router": {"requests_per_minute": 3, "tokens_per_minute": 100000},
            "reason-model": {"requests_per_minute": 2, "tokens_per_minute": 100000},
            "gpt-4.1": {"requests_per_minute": 1, "tokens_per_minute": 100000},
        }
        creation = CreationSettings(
            False, "model-router",
            models={"reasoning": "reason-model"},
            preview_encrypted_reasoning={"model-router": False, "reason-model": True, "gpt-4.1": True},
        )
        settings = replace(self.settings, creation=creation, model_limits=limits)
        gateway = FoundryGateway(settings)
        client = TestClient(create_app(settings, gateway))

        with patch.object(gateway, "_review_project", return_value=project), \
                self.assertLogs("uvicorn.error", level="INFO") as logs:
            override = client.post(
                "/api/reviews",
                json={"agent_id": "library-finance-contract-control", "input": "Check MSA-DEMO-310", "model": "gpt-4.1"},
                headers=self.headers,
            )
            blocked = client.post(
                "/api/reviews",
                json={"agent_id": "library-finance-contract-control", "input": "Check again", "model": "gpt-4.1"},
                headers=self.headers,
            )
            router_override = client.post(
                "/api/reviews",
                json={"agent_id": "library-finance-contract-control", "input": "Check with router", "model": "model-router"},
                headers=self.headers,
            )
            default_omitted = client.post(
                "/api/reviews",
                json={"agent_id": "library-finance-contract-control", "input": "Check with default"},
                headers=self.headers,
            )
            default_none = client.post(
                "/api/reviews",
                json={"agent_id": "library-finance-contract-control", "input": "Check with null", "model": None},
                headers=self.headers,
            )

        self.assertEqual(override.status_code, 200, override.text)
        self.assertEqual(override.json()["model_observation"]["deployment"], "gpt-4.1")
        self.assertEqual((blocked.status_code, blocked.json()["error"]), (429, "busy"))
        self.assertEqual(router_override.status_code, 200, router_override.text)
        self.assertEqual(router_override.json()["model_observation"]["deployment"], "model-router")
        self.assertEqual(default_omitted.status_code, 200, default_omitted.text)
        self.assertEqual(default_omitted.json()["model_observation"]["deployment"], "reason-model")
        self.assertEqual(default_none.status_code, 200, default_none.text)
        self.assertEqual(default_none.json()["model_observation"]["deployment"], "reason-model")

        calls = openai_client.responses.create.await_args_list
        self.assertEqual([call.kwargs["model"] for call in calls],
                         ["gpt-4.1", "model-router", "reason-model", "reason-model"])
        self.assertEqual(calls[0].kwargs.get("include"), ["reasoning.encrypted_content"])
        self.assertIsNone(calls[1].kwargs.get("include"))
        self.assertEqual(calls[2].kwargs.get("include"), ["reasoning.encrypted_content"])
        self.assertEqual(calls[3].kwargs.get("include"), ["reasoning.encrypted_content"])

        events = [json.loads(record.getMessage()) for record in logs.records if record.getMessage().startswith("{")]
        preview_events = [event for event in events if event.get("event") == "workbench_library_preview"]
        self.assertEqual([event["deployment"] for event in preview_events],
                         ["gpt-4.1", "model-router", "reason-model", "reason-model"])
        busy_events = [event for event in events if event.get("event") == "workbench_model_busy"]
        self.assertEqual([event["deployment"] for event in busy_events], ["gpt-4.1"])

    def test_model_override_rejects_unlisted_invalid_and_non_preview_requests(self):
        created_id = "created-11111111-2222-3333-4444-555555555555"
        created_agent = {
            "id": created_id, "agent": "hosted-custom", "template_id": "document-intake",
            "model": "test-model", "tools": {},
        }
        with patch("agent_creation.AgentCreations.resolve_agent", new=AsyncMock(return_value=created_agent)):
            for payload in (
                {"agent_id": "library-document-intake", "input": "Summarize", "model": "unlisted-deployment"},
                {"agent_id": "library-document-intake", "input": "Summarize", "model": ""},
                {"agent_id": "library-document-intake", "input": "Summarize", "model": 42},
                {"agent_id": "library-document-intake", "input": "Summarize", "model": True},
                {"agent_id": "library-document-intake", "input": "Summarize", "model": ["test-model"]},
                {"agent_id": "library-document-intake", "input": "Summarize", "model": "bad model!"},
                {"agent_id": "customer-support-escalation", "input": "Triage SUP-DEMO-8841", "model": "test-model"},
                {"agent_id": created_id, "input": "Summarize", "model": "test-model"},
            ):
                with self.subTest(payload=payload):
                    response = self.client.post("/api/reviews", json=payload, headers=self.headers)
                    self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_request"))
        self.gateway.preview.assert_not_called()
        self.gateway.review.assert_not_called()

        allowed = self.client.post(
            "/api/reviews",
            json={"agent_id": "customer-support-escalation", "input": "Triage SUP-DEMO-8841", "model": None},
            headers=self.headers,
        )
        self.assertEqual(allowed.status_code, 200)
        self.gateway.review.assert_awaited_once()

    def test_preview_chat_uses_template_binding_without_publishing(self):
        response = self.client.post("/api/reviews", json={"agent_id": "library-document-intake", "input": "Summarize"},
                                    headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["agent"], "lab-library-preview")
        self.assertEqual(response.json()["text"], "Preview answer")
        agent = self.gateway.preview.call_args.args[0]
        self.assertEqual((agent["template_id"], agent["preview"]), ("document-intake", True))
        self.gateway.review.assert_not_called()

    def test_preview_api_uses_router_and_profile_override_with_separate_budgets(self):
        response = SimpleNamespace(status="completed", output_text="Preview", model_dump=lambda **_: {"output": []})
        openai_client, project = MagicMock(), MagicMock()
        openai_client.responses.create = AsyncMock(return_value=response)
        project.get_openai_client.return_value = openai_client
        limits = {name: {"requests_per_minute": 1, "tokens_per_minute": 100000}
                  for name in ("model-router", "reason-model")}
        settings = replace(self.settings, model_limits=limits,
                           creation=CreationSettings(False, "model-router", models={"reasoning": "reason-model"}))
        gateway = FoundryGateway(settings)
        client = TestClient(create_app(settings, gateway))
        with patch.object(gateway, "_review_project", return_value=project):
            for agent in ("library-document-intake", "library-finance-contract-control"):
                body = {"agent_id": agent, "input": "Summarize"}
                self.assertEqual(client.post("/api/reviews", json=body, headers=self.headers).status_code, 200)
                blocked = client.post("/api/reviews", json=body, headers=self.headers)
                self.assertEqual((blocked.status_code, blocked.json()["error"]), (429, "busy"))
        calls = openai_client.responses.create.await_args_list
        self.assertEqual([call.kwargs["model"] for call in calls], ["model-router", "reason-model"])
        self.assertTrue(all(call.kwargs["store"] is False for call in calls))

    def test_preview_api_uses_selected_deployment_capability_through_the_tool_loop(self):
        call = {
            "type": "function_call", "call_id": "lookup-1", "name": "lookup_vendor_contract",
            "arguments": json.dumps({"contract_id": "MSA-DEMO-310"}),
        }
        cases = (
            ("model-router", False),
            ("fixed-alias", False),
            ("reason-model", True),
            ("unknown-router", True),
        )
        for deployment, include in cases:
            with self.subTest(deployment=deployment):
                first = SimpleNamespace(status="completed", output_text="", model="gpt-4.1",
                                        usage={"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
                                        model_dump=lambda **_: {"output": [call]})
                second = SimpleNamespace(status="completed", output_text="Preview", model="gpt-4.1-mini",
                                         usage={"input_tokens": 20, "output_tokens": 3, "total_tokens": 23},
                                         model_dump=lambda **_: {"output": []})
                openai_client, project = MagicMock(), MagicMock()
                openai_client.responses.create = AsyncMock(side_effect=[first, second])
                project.get_openai_client.return_value = openai_client
                creation = CreationSettings(
                    False, "model-router", models={"reasoning": deployment},
                    preview_encrypted_reasoning={"model-router": False, "fixed-alias": False, "reason-model": True},
                )
                settings = replace(self.settings, creation=creation)
                gateway = FoundryGateway(settings)
                client = TestClient(create_app(settings, gateway))
                with patch.object(gateway, "_review_project", return_value=project):
                    response = client.post(
                        "/api/reviews",
                        json={"agent_id": "library-finance-contract-control", "input": "Check MSA-DEMO-310"},
                        headers=self.headers,
                    )
                self.assertEqual(response.status_code, 200, response.text)
                self.assertTrue(response.json()["receipts"][0]["verified"])
                self.assertEqual(response.json()["model_observation"], {
                    "deployment": deployment,
                    "calls": [
                        {"reported_model": "gpt-4.1", "model_status": "reported",
                         "usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12,
                                   "cached_tokens": None, "reasoning_tokens": None}},
                        {"reported_model": "gpt-4.1-mini", "model_status": "reported",
                         "usage": {"input_tokens": 20, "output_tokens": 3, "total_tokens": 23,
                                   "cached_tokens": None, "reasoning_tokens": None}},
                    ],
                })
                calls = openai_client.responses.create.await_args_list
                self.assertEqual(len(calls), 2)
                for request in calls:
                    self.assertEqual(request.kwargs["model"], deployment)
                    self.assertFalse(request.kwargs["store"])
                    self.assertTrue(request.kwargs["tools"])
                    self.assertEqual(request.kwargs.get("include"), ["reasoning.encrypted_content"] if include else None)
                self.assertTrue(any(item.get("type") == "function_call_output" for item in calls[1].kwargs["input"]))

    def test_agent_designer_chat_uses_the_preview_path(self):
        response = self.client.post("/api/reviews", json={"agent_id": "library-agent-designer", "input": "Good morning"},
                                    headers=self.headers)
        self.assertEqual(response.status_code, 200)
        agent = self.gateway.preview.call_args.args[0]
        self.assertEqual((agent["template_id"], agent["tools"], agent["preview"]), ("agent-designer", {}, True))
        self.gateway.review.assert_not_called()
        disabled = TestClient(create_app(replace(self.settings, library_preview=False), self.gateway))
        response = disabled.post("/api/reviews", json={"agent_id": "library-agent-designer", "input": "Hi"},
                                 headers=self.headers)
        self.assertEqual((response.status_code, response.json()["error"]), (503, "library_preview_disabled"))

    def test_preview_receipts_are_verified_against_the_preview_binding(self):
        output = [{"type": "function_call", "call_id": "one", "name": "lookup_support_account"},
                  {"type": "function_call_output", "call_id": "one", "output": json.dumps(
                      {"status": "succeeded", "agent": "lab-library-preview", "simulation": True,
                       "output": "ACCT-DEMO-4091"})}]
        self.gateway.preview.return_value = ("completed", "Answer", output)
        response = self.client.post("/api/reviews",
                                    json={"agent_id": "library-customer-support-escalation", "input": "Check ACCT-DEMO-4091"},
                                    headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["receipts"][0]["verified"])

    def test_disabled_or_unknown_previews_are_rejected(self):
        body = {"agent_id": "library-document-intake", "input": "Summarize"}
        disabled = TestClient(create_app(replace(self.settings, library_preview=False), self.gateway))
        response = disabled.post("/api/reviews", json=body, headers=self.headers)
        self.assertEqual((response.status_code, response.json()["error"]), (503, "library_preview_disabled"))
        response = self.client.post("/api/reviews", json={**body, "agent_id": "library-missing"}, headers=self.headers)
        self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_request"))
        self.gateway.preview.assert_not_called()

    def test_unfinished_previews_are_refused_unless_the_operator_allows_them(self):
        hidden = TestClient(create_app(replace(self.settings, unfinished_agents=False), self.gateway))
        body = {"agent_id": "library-finance-contract-control", "input": "Summarize"}
        with patch.dict(TEMPLATE_METADATA["finance-contract-control"], {"availability": "preview"}):
            response = hidden.post("/api/reviews", json=body, headers=self.headers)
            self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_request"))
            self.gateway.preview.assert_not_called()
            response = hidden.post("/api/reviews", json={**body, "agent_id": "library-document-intake"}, headers=self.headers)
            self.assertEqual(response.status_code, 200)

    def test_unfinished_flag_must_be_boolean_and_defaults_off(self):
        self.assertFalse(Settings("preview", "", ("localhost",), ("http://localhost",)).unfinished_agents)
        with self.assertRaisesRegex(ValueError, "Unfinished agent"):
            create_app(replace(self.settings, unfinished_agents="yes"), self.gateway)
        with patch.dict("os.environ", {"WORKBENCH_UNFINISHED_AGENTS_ENABLED": "maybe"}):
            with self.assertRaisesRegex(ValueError, "WORKBENCH_UNFINISHED_AGENTS_ENABLED"):
                Settings.from_env()
        with patch.dict("os.environ", {"WORKBENCH_UNFINISHED_AGENTS_ENABLED": "true"}):
            self.assertTrue(Settings.from_env().unfinished_agents)

    def test_preview_flag_must_be_boolean(self):
        with self.assertRaisesRegex(ValueError, "Library preview enablement"):
            create_app(replace(self.settings, library_preview="yes"), self.gateway)
        with patch.dict("os.environ", {"WORKBENCH_LIBRARY_PREVIEW_ENABLED": "maybe"}):
            with self.assertRaisesRegex(ValueError, "WORKBENCH_LIBRARY_PREVIEW_ENABLED"):
                Settings.from_env()

    def test_budget_alert_status_is_reported_in_private_mode_only(self):
        self.assertIs(self.client.get("/api/config").json()["budget_alerts"], False)
        enabled = replace(self.settings, budget_alerts=True)
        self.assertIs(TestClient(create_app(enabled, self.gateway)).get("/api/config").json()["budget_alerts"],
                      enabled.mode == "private")
        with self.assertRaisesRegex(ValueError, "Budget alert status"):
            create_app(replace(self.settings, budget_alerts="yes"), self.gateway)
        with patch.dict("os.environ", {"WORKBENCH_BUDGET_ALERTS_ENABLED": "maybe"}):
            with self.assertRaisesRegex(ValueError, "WORKBENCH_BUDGET_ALERTS_ENABLED"):
                Settings.from_env()
        with patch.dict("os.environ", {"WORKBENCH_BUDGET_ALERTS_ENABLED": "true"}):
            self.assertIs(Settings.from_env().budget_alerts, True)

    def test_session_warm_flag_is_reported_and_parsed(self):
        self.assertIs(self.client.get("/api/config").json()["session_warm"], True)
        for change in ({"session_warm": False}, {"session_reuse_seconds": 0}):
            self.assertIs(TestClient(create_app(replace(self.settings, **change), self.gateway)).get("/api/config")
                          .json()["session_warm"], False, change)
        with self.assertRaisesRegex(ValueError, "Session warm-up enablement"):
            create_app(replace(self.settings, session_warm="yes"), self.gateway)
        self.assertIs(Settings.from_env().session_warm, True)
        with patch.dict("os.environ", {"WORKBENCH_SESSION_WARM_ENABLED": "false"}):
            self.assertIs(Settings.from_env().session_warm, False)
        with patch.dict("os.environ", {"WORKBENCH_SESSION_WARM_ENABLED": "maybe"}):
            with self.assertRaisesRegex(ValueError, "WORKBENCH_SESSION_WARM_ENABLED"):
                Settings.from_env()

    def test_warm_endpoint_starts_a_background_session_for_a_prebuilt_agent(self):
        self.gateway.warm_session = MagicMock(return_value="warming")
        body = {"agent_id": "customer-support-escalation", "thread": "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"}
        response = self.client.post("/api/warm", json=body, headers=self.headers)
        self.assertEqual((response.status_code, response.json()), (202, {"status": "warming"}))
        agent, thread = self.gateway.warm_session.call_args.args
        self.assertEqual((agent["agent"], thread), ("customer-support-escalation-agent", body["thread"]))
        self.gateway.review.assert_not_awaited()

    def test_warm_endpoint_warms_the_fallback_agent_for_auto_route(self):
        self.gateway.warm_session = MagicMock(return_value="warming")
        body = {"agent_id": "auto", "thread": "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"}
        response = self.client.post("/api/warm", json=body, headers=self.headers)
        self.assertEqual((response.status_code, response.json()), (202, {"status": "warming"}))
        agent, thread = self.gateway.warm_session.call_args.args
        self.assertEqual((agent["agent"], thread), ("customer-support-escalation-agent", body["thread"]))
        self.gateway.warm_session.assert_called_once()
        self.gateway.review.assert_not_awaited()
        self.gateway.classify_intent.assert_not_awaited()

    def test_warm_endpoint_rejects_bad_requests_before_touching_foundry(self):
        self.gateway.warm_session = MagicMock(return_value="warming")
        thread = "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"
        good = {"agent_id": "customer-support-escalation", "thread": thread}
        self.assertEqual(self.client.post("/api/warm", json=good, headers={"X-Workbench-Request": "1", "Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.client.post("/api/warm", json=good, headers={"Origin": "https://testserver"}).status_code, 403)
        for body in ({"agent_id": "customer-support-escalation"}, {**good, "input": "x"}, {**good, "thread": "chat"},
                     {**good, "thread": 5}, {**good, "agent_id": "unknown"}, {**good, "agent_id": "preview-case"},
                     {**good, "agent_id": 7}, ["customer-support-escalation"]):
            response = self.client.post("/api/warm", json=body, headers=self.headers)
            self.assertEqual((response.status_code, response.json()["error"]), (400, "invalid_request"), body)
        self.assertEqual(self.client.post("/api/warm", content="{", headers={**self.headers, "Content-Type": "application/json"})
                         .status_code, 400)
        self.gateway.warm_session.assert_not_called()

    def test_warm_endpoint_does_nothing_when_off_and_is_rate_limited(self):
        self.gateway.warm_session = MagicMock(return_value="ready")
        body = {"agent_id": "customer-support-escalation", "thread": "0f8b6c1e-2a3d-4e5f-8a7b-1c2d3e4f5a6b"}
        preview = replace(self.settings, mode="preview", hosts=("localhost",), origins=("http://localhost",))
        for settings in (replace(self.settings, session_warm=False), preview):
            client = TestClient(create_app(settings, self.gateway), base_url=f"http://{settings.hosts[0]}")
            response = client.post("/api/warm", json=body, headers={"X-Workbench-Request": "1", "Origin": settings.origins[0]})
            self.assertEqual((response.status_code, response.json()), (202, {"status": "skipped"}))
        self.gateway.warm_session.assert_not_called()
        statuses = [self.client.post("/api/warm", json=body, headers=self.headers).status_code for _ in range(11)]
        self.assertEqual(statuses, [202] * 10 + [429])
        self.assertEqual(self.gateway.warm_session.call_count, 10)

    def test_foundry_portal_link_is_built_from_the_project_resource_id(self):
        self.assertIsNone(self.client.get("/api/config").json()["foundry_portal"])
        project = ("/subscriptions/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee/resourceGroups/rg-lab"
                   "/providers/Microsoft.CognitiveServices/accounts/example/projects/test")
        linked = replace(self.settings, foundry_project_id=project)
        self.assertEqual(TestClient(create_app(linked, self.gateway)).get("/api/config").json()["foundry_portal"],
                         "https://ai.azure.com/nextgen/r/qqqqqru7TMyN3e7u7u7u7g,rg-lab,,example,test")
        self.assertIsNone(replace(linked, mode="preview", hosts=("localhost",), origins=("http://localhost",)).foundry_portal)
        for invalid in (project.replace("/projects/test", "/projects/other"), project.replace("example", "another"),
                        project.replace("aaaaaaaa-bbbb", "not-a-guid-0000"), project + "/extra", "https://ai.azure.com"):
            with self.assertRaisesRegex(ValueError, "WORKBENCH_FOUNDRY_PROJECT_ID"):
                create_app(replace(self.settings, foundry_project_id=invalid), self.gateway)
        with patch.dict("os.environ", {"WORKBENCH_FOUNDRY_PROJECT_ID": project}):
            self.assertEqual(Settings.from_env().foundry_project_id, project)


class LibraryPreviewGatewayTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    async def test_preview_uses_profile_override_or_default_router(self):
        response = SimpleNamespace(status="completed", output_text="Preview", model_dump=lambda **_: {"output": []})
        openai_client = MagicMock()
        openai_client.responses.create = AsyncMock(return_value=response)
        project, pool = MagicMock(close=AsyncMock()), MagicMock(aclose=AsyncMock())
        project.get_openai_client.return_value = openai_client
        modules = {
            "azure.ai.projects.aio": SimpleNamespace(AIProjectClient=MagicMock(return_value=project)),
            "azure.identity.aio": SimpleNamespace(ManagedIdentityCredential=MagicMock(return_value=MagicMock(close=AsyncMock()))),
            "openai": SimpleNamespace(DefaultAsyncHttpxClient=MagicMock(return_value=pool)),
        }
        settings = Settings("private", "https://example.services.ai.azure.com/api/projects/test",
                            ("testserver",), ("https://testserver",),
                            creation=CreationSettings(False, "model-router", models={"reasoning": "reason-model"}))
        gateway = FoundryGateway(settings)
        agent = {"template_id": "finance-contract-control", "model_profile": "reasoning"}
        with patch.dict(sys.modules, modules):
            self.assertEqual(await gateway.preview(agent, "Summarize"), ("completed", "Preview", []))
            agent["model_profile"] = "extraction"
            self.assertEqual(await gateway.preview(agent, "Summarize"), ("completed", "Preview", []))
        self.assertEqual(project.get_openai_client.call_args.kwargs,
                         {"timeout": settings.timeout, "max_retries": 0, "http_client": pool})
        calls = openai_client.responses.create.await_args_list
        self.assertEqual([call.kwargs["model"] for call in calls], ["reason-model", "model-router"])
        self.assertTrue(all(call.kwargs["store"] is False for call in calls))


if __name__ == "__main__":
    unittest.main()
