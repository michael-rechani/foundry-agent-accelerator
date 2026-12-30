import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "workbench"))

import publish_flagship  # noqa: E402
from agent_runtime.main import demo_policy, read_configuration  # noqa: E402


class PublishFlagshipTests(unittest.TestCase):
    ENDPOINT = "https://fictional.services.ai.azure.com/api/projects/demo"

    def test_support_and_finance_package_their_customer_clarification_questions(self) -> None:
        catalog = {entry["id"]: entry for entry in publish_flagship.load_flagship_catalog()}
        for agent_id, customer_wording in (
            ("customer-support-escalation", (
                "We can't promise a fix time until engineering confirms it.",
                "Can you confirm the account name or ID?",
            )),
            ("finance-contract-control", ("Does a signed written addendum cover the temporary seats?",)),
        ):
            with self.subTest(agent_id=agent_id):
                profile = publish_flagship.build_flagship_profile(catalog[agent_id])
                for phrase in customer_wording:
                    self.assertIn(phrase, profile.instructions)

    def test_catalog_loads_all_four_flagships_with_valid_runtime_config(self) -> None:
        catalog = publish_flagship.load_flagship_catalog()
        ids = [entry["id"] for entry in catalog]
        self.assertEqual(
            ids,
            [
                "customer-support-escalation",
                "finance-contract-control",
                "document-intake",
                "purchasing-order-assistant",
            ],
        )

        for entry in catalog:
            profile = publish_flagship.build_flagship_profile(entry)
            self.assertEqual(profile.name, entry["agent"])
            if entry["id"] == "document-intake":
                self.assertEqual(entry["agent"], "document-intake-prompt-agent")
                self.assertEqual(entry["agent_kind"], "prompt")
                self.assertEqual(profile.agent_kind, "prompt")
                self.assertEqual(profile.instructions, demo_policy(entry["id"]) + entry["instructions"])
                self.assertIsNone(profile.code_archive)
                self.assertEqual(profile.environment_variables, ())
                continue

            self.assertEqual(entry["agent_kind"], "hosted")
            self.assertEqual(profile.agent_kind, "hosted")
            self.assertIsNotNone(profile.code_archive)
            with ZipFile(io.BytesIO(profile.code_archive)) as archive:
                self.assertEqual(set(archive.namelist()), {"main.py", "demo_tools.py", "mcp_client.py", "router_context.py", "requirements.txt"})

            env = {
                **dict(profile.environment_variables),
                "FOUNDRY_PROJECT_ENDPOINT": self.ENDPOINT,
                "FOUNDRY_MODEL_NAME": "model-router",
                "AGENT_NAME": profile.name,
                "AGENT_INSTRUCTIONS": profile.instructions,
                "AGENT_STORE_RESPONSES": "false",
            }
            config = read_configuration(env)
            self.assertEqual(config["DEMO_TEMPLATE_ID"], entry["id"])
            self.assertFalse(config["AGENT_INCLUDE_ENCRYPTED_REASONING"])

    def test_resolve_flagship_entries_accepts_ids_agent_names_all_and_deduplicates(self) -> None:
        catalog = publish_flagship.load_flagship_catalog()
        resolved = publish_flagship.resolve_flagship_entries(
            ["customer-support-escalation", "customer-support-escalation-agent", "document-intake"],
            catalog,
        )
        self.assertEqual([item["id"] for item in resolved], ["customer-support-escalation", "document-intake"])

        resolved_all = publish_flagship.resolve_flagship_entries(["flagship"], catalog)
        self.assertEqual(len(resolved_all), 4)

        with self.assertRaisesRegex(ValueError, "Unknown flagship agent"):
            publish_flagship.resolve_flagship_entries(["not-a-flagship"], catalog)

    def test_parse_args_requires_selection_and_honors_env_defaults(self) -> None:
        env = {
            "FOUNDRY_PROJECT_ENDPOINT": f"  {self.ENDPOINT}  ",
            "FOUNDRY_MODEL_NAME": "  model-router  ",
        }
        with patch.dict(os.environ, env, clear=True):
            args = publish_flagship.parse_args(["--all", "--skip-smoke-test"])
        self.assertEqual(args.endpoint, self.ENDPOINT)
        self.assertEqual(args.model, "model-router")
        self.assertEqual(args.agent, ["all"])
        self.assertTrue(args.skip_smoke_test)

        with patch.dict(os.environ, env, clear=True), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                publish_flagship.parse_args([])

    def test_main_dispatches_validated_profiles_to_deploy(self) -> None:
        dispatched = []

        def fake_deploy(profile, deploy_args) -> None:
            dispatched.append((profile, deploy_args))

        with (
            patch.object(publish_flagship, "deploy", side_effect=fake_deploy),
            redirect_stdout(io.StringIO()),
        ):
            publish_flagship.main(
                [
                    "--endpoint",
                    self.ENDPOINT,
                    "--model",
                    "model-router",
                    "--agent",
                    "customer-support-escalation",
                    "--agent",
                    "purchasing-order-assistant-agent",
                    "--skip-smoke-test",
                ]
            )

        self.assertEqual(len(dispatched), 2)
        self.assertEqual(dispatched[0][0].name, "customer-support-escalation-agent")
        self.assertEqual(dispatched[0][1].smoke_test_prompt, "")
        self.assertEqual(dispatched[1][0].name, "purchasing-order-assistant-agent")
        self.assertEqual(dict(dispatched[1][0].environment_variables)["DEMO_TEMPLATE_ID"], "purchasing-order-assistant")
        self.assertEqual([deploy_args.idle_timeout_minutes for _, deploy_args in dispatched], [30, 30])

    def test_idle_timeout_option_reaches_deploy_and_rejects_out_of_range_values(self) -> None:
        dispatched = []
        base = ["--endpoint", self.ENDPOINT, "--model", "model-router", "--agent", "customer-support-escalation"]
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(publish_flagship, "deploy", side_effect=lambda profile, args: dispatched.append(args)),
            redirect_stdout(io.StringIO()),
        ):
            publish_flagship.main([*base, "--idle-timeout-minutes", "45"])
            for minutes in ("1", "241"):
                with self.subTest(minutes=minutes), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    publish_flagship.main([*base, "--idle-timeout-minutes", minutes])
        self.assertEqual([args.idle_timeout_minutes for args in dispatched], [45])

    def test_memory_snapshot_is_off_unless_the_flag_is_given(self) -> None:
        dispatched = []
        base = ["--endpoint", self.ENDPOINT, "--model", "model-router", "--agent", "customer-support-escalation", "--skip-smoke-test"]

        with (
            patch.object(publish_flagship, "deploy", side_effect=lambda profile, args: dispatched.append(args)),
            redirect_stdout(io.StringIO()),
        ):
            publish_flagship.main(base)
            publish_flagship.main([*base, "--memory-snapshot"])

        self.assertEqual([args.enable_memory_snapshot for args in dispatched], [False, True])

    def test_integration_flags_inject_into_hosted_profiles_only_and_leave_prompt_agent_untouched(self) -> None:
        dispatched = []

        def fake_deploy(profile, deploy_args) -> None:
            dispatched.append((profile, deploy_args))

        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(publish_flagship, "deploy", side_effect=fake_deploy),
            redirect_stdout(io.StringIO()),
        ):
            publish_flagship.main(
                [
                    "--endpoint",
                    self.ENDPOINT,
                    "--model",
                    "model-router",
                    "--all",
                    "--skip-smoke-test",
                    "--knowledge-search-endpoint",
                    "https://demo-search.search.windows.net/",
                    "--mcp-server-url",
                    "https://apim-demo.azure-api.net/ai-gateway/mcp",
                    "--mcp-token-scope",
                    "api://00000000-0000-0000-0000-000000000001/.default",
                    "--ai-gateway-openai-url",
                    "https://apim-demo.azure-api.net/ai-gateway/openai/v1/",
                    "--ai-gateway-token-scope",
                    "api://00000000-0000-0000-0000-000000000002/.default",
                ]
            )

        self.assertEqual(len(dispatched), 4)
        for profile, _ in dispatched:
            if profile.agent_kind == "prompt":
                self.assertEqual(profile.name, "document-intake-prompt-agent")
                self.assertEqual(profile.environment_variables, ())
                continue
            env_map = dict(profile.environment_variables)
            self.assertEqual(env_map["KNOWLEDGE_SEARCH_ENDPOINT"], "https://demo-search.search.windows.net")
            self.assertEqual(env_map["KNOWLEDGE_SEARCH_INDEX"], "policy-guidance")
            self.assertNotIn("KNOWLEDGE_SEARCH_RESTRICTED_INDEX", env_map)
            self.assertEqual(env_map["WORKBENCH_MCP_SERVER_URL"], "https://apim-demo.azure-api.net/ai-gateway/mcp")
            self.assertEqual(
                env_map["WORKBENCH_MCP_TOKEN_SCOPE"],
                "api://00000000-0000-0000-0000-000000000001/.default",
            )
            self.assertEqual(
                env_map["AI_GATEWAY_OPENAI_BASE_URL"],
                "https://apim-demo.azure-api.net/ai-gateway/openai/v1",
            )
            self.assertEqual(
                env_map["AI_GATEWAY_TOKEN_SCOPE"],
                "api://00000000-0000-0000-0000-000000000002/.default",
            )
            config = read_configuration(
                {
                    **env_map,
                    "FOUNDRY_PROJECT_ENDPOINT": self.ENDPOINT,
                    "FOUNDRY_MODEL_NAME": "model-router",
                    "AGENT_NAME": profile.name,
                    "AGENT_INSTRUCTIONS": profile.instructions,
                    "AGENT_STORE_RESPONSES": "false",
                }
            )
            self.assertEqual(config["AI_GATEWAY_OPENAI_BASE_URL"], "https://apim-demo.azure-api.net/ai-gateway/openai/v1")
            self.assertEqual(config["KNOWLEDGE_SEARCH_INDEX"], "policy-guidance")

    def test_integration_env_var_fallbacks_and_custom_search_index(self) -> None:
        env = {
            "FOUNDRY_PROJECT_ENDPOINT": self.ENDPOINT,
            "FOUNDRY_MODEL_NAME": "model-router",
            "KNOWLEDGE_SEARCH_ENDPOINT": "https://corp-kb.search.windows.net",
            "KNOWLEDGE_SEARCH_INDEX": "custom-policies-v2",
            "WORKBENCH_MCP_SERVER_URL": "https://lab-app.internal.blue.eastus2.azurecontainerapps.io/api/mcp",
            "AI_GATEWAY_OPENAI_BASE_URL": "https://apim-demo.azure-api.net/ai-gateway/openai/v1",
        }
        with patch.dict(os.environ, env, clear=True):
            args = publish_flagship.parse_args(["--agent", "customer-support-escalation", "--skip-smoke-test"])
        self.assertEqual(args.knowledge_search_endpoint, "https://corp-kb.search.windows.net")
        self.assertEqual(args.knowledge_search_index, "custom-policies-v2")
        self.assertEqual(
            args.mcp_server_url,
            "https://lab-app.internal.blue.eastus2.azurecontainerapps.io/api/mcp",
        )
        self.assertIsNone(args.mcp_token_scope)
        self.assertEqual(args.ai_gateway_openai_url, "https://apim-demo.azure-api.net/ai-gateway/openai/v1")
        self.assertIsNone(args.ai_gateway_token_scope)

    def test_restricted_search_index_is_injected_only_into_finance_contract_control(self) -> None:
        dispatched = []

        def fake_deploy(profile, deploy_args) -> None:
            dispatched.append((profile, deploy_args))

        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(publish_flagship, "deploy", side_effect=fake_deploy),
            redirect_stdout(io.StringIO()),
        ):
            publish_flagship.main(
                [
                    "--endpoint",
                    self.ENDPOINT,
                    "--model",
                    "model-router",
                    "--all",
                    "--skip-smoke-test",
                    "--knowledge-search-endpoint",
                    "https://demo-search.search.windows.net",
                    "--knowledge-search-restricted-index",
                    "finance-restricted",
                ]
            )

        by_name = {profile.name: dict(profile.environment_variables) for profile, _ in dispatched}
        self.assertEqual(by_name["finance-contract-control-agent"]["KNOWLEDGE_SEARCH_RESTRICTED_INDEX"], "finance-restricted")
        self.assertNotIn("KNOWLEDGE_SEARCH_RESTRICTED_INDEX", by_name["customer-support-escalation-agent"])
        self.assertNotIn("KNOWLEDGE_SEARCH_RESTRICTED_INDEX", by_name["purchasing-order-assistant-agent"])
        self.assertEqual(by_name["document-intake-prompt-agent"], {})

        # Reject restricted index without endpoint or colliding with general index.
        for bad_extra in (
            ["--knowledge-search-restricted-index", "finance-restricted"],
            [
                "--knowledge-search-endpoint",
                "https://demo-search.search.windows.net",
                "--knowledge-search-index",
                "policy-guidance",
                "--knowledge-search-restricted-index",
                "policy-guidance",
            ],
        ):
            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(publish_flagship, "deploy", side_effect=AssertionError("must not deploy")),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                publish_flagship.main([
                    "--endpoint",
                    self.ENDPOINT,
                    "--model",
                    "model-router",
                    "--agent",
                    "finance-contract-control",
                    "--skip-smoke-test",
                    *bad_extra,
                ])

    def test_web_search_flags_apply_strictly_to_document_intake_prompt_agent(self) -> None:
        dispatched = []

        def fake_deploy(profile, deploy_args) -> None:
            dispatched.append((profile, deploy_args))

        out = io.StringIO()
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(publish_flagship, "deploy", side_effect=fake_deploy),
            redirect_stdout(out),
        ):
            publish_flagship.main(
                [
                    "--endpoint",
                    self.ENDPOINT,
                    "--model",
                    "model-router",
                    "--all",
                    "--skip-smoke-test",
                    "--web-search",
                    "--web-search-allowed-domains",
                    "learn.microsoft.com, azure.microsoft.com",
                ]
            )

        by_name = {profile.name: profile for profile, _ in dispatched}
        doc_profile = by_name["document-intake-prompt-agent"]
        self.assertTrue(doc_profile.web_search_enabled)
        self.assertEqual(doc_profile.web_search_allowed_domains, ("learn.microsoft.com", "azure.microsoft.com"))
        for hosted_name in (
            "customer-support-escalation-agent",
            "finance-contract-control-agent",
            "purchasing-order-assistant-agent",
        ):
            self.assertFalse(by_name[hosted_name].web_search_enabled)
            self.assertEqual(by_name[hosted_name].web_search_allowed_domains, ())
        self.assertIn("public_web_search=enabled, allowed_domains=learn.microsoft.com,azure.microsoft.com", out.getvalue())

        # Env-var defaults work and invalid combinations are rejected before deploy.
        env = {
            "FOUNDRY_PROJECT_ENDPOINT": self.ENDPOINT,
            "FOUNDRY_MODEL_NAME": "model-router",
            "DOCUMENT_ASSISTANT_WEB_SEARCH_ENABLED": "true",
            "DOCUMENT_ASSISTANT_WEB_SEARCH_ALLOWED_DOMAINS": "nist.gov",
        }
        with patch.dict(os.environ, env, clear=True):
            parsed = publish_flagship.parse_args(["--agent", "document-intake", "--skip-smoke-test"])
        self.assertTrue(parsed.web_search)
        self.assertEqual(parsed.web_search_allowed_domains, ("nist.gov",))

        for bad_extra in (
            ["--web-search-allowed-domains", "learn.microsoft.com"],
            ["--web-search", "--web-search-allowed-domains", "https://learn.microsoft.com/path"],
        ):
            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(publish_flagship, "deploy", side_effect=AssertionError("must not deploy")),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                publish_flagship.main([
                    "--endpoint",
                    self.ENDPOINT,
                    "--model",
                    "model-router",
                    "--agent",
                    "document-intake",
                    "--skip-smoke-test",
                    *bad_extra,
                ])

    def test_invalid_integration_flags_fail_before_deploy(self) -> None:
        base = [
            "--endpoint",
            self.ENDPOINT,
            "--model",
            "model-router",
            "--agent",
            "customer-support-escalation",
            "--skip-smoke-test",
        ]
        bad_flag_sets = (
            ["--knowledge-search-endpoint", "https://example.com"],
            ["--knowledge-search-index", "policy-guidance"],
            ["--knowledge-search-endpoint", "https://demo.search.windows.net", "--knowledge-search-index", "UPPER_BAD"],
            ["--mcp-server-url", "http://apim-demo.azure-api.net/ai-gateway/mcp"],
            ["--mcp-token-scope", "api://00000000-0000-0000-0000-000000000001/.default"],
            ["--ai-gateway-openai-url", "https://apim-demo.azure-api.net/ai-gateway/openai/v1/responses"],
            ["--ai-gateway-token-scope", "https://cognitiveservices.azure.com/.default"],
            [
                "--ai-gateway-openai-url",
                "https://apim-demo.azure-api.net/ai-gateway/openai/v1",
                "--ai-gateway-token-scope",
                "https://cognitiveservices.azure.com",
            ],
        )
        for extra in bad_flag_sets:
            with self.subTest(extra=extra):
                with (
                    patch.dict(os.environ, {}, clear=True),
                    patch.object(publish_flagship, "deploy", side_effect=AssertionError("deploy must not run")),
                    redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit),
                ):
                    publish_flagship.main([*base, *extra])


if __name__ == "__main__":
    unittest.main()
