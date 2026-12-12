import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "workbench"))

import publish_flagship  # noqa: E402
from agent_runtime.main import demo_policy, read_configuration  # noqa: E402


class PublishFlagshipTests(unittest.TestCase):
    ENDPOINT = "https://fictional.services.ai.azure.com/api/projects/demo"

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
                self.assertEqual(set(archive.namelist()), {"main.py", "demo_tools.py", "mcp_client.py", "requirements.txt"})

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


if __name__ == "__main__":
    unittest.main()
