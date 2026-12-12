"""Pin hosted-agent start-up and hosted_runtime.py contracts, with SDKs stubbed.

The basic-responses agent keeps its own copy of the start-up so it stays one file
to read. hosted_runtime.py provides the reusable start-up and optimizer helpers.
"""

import asyncio
import importlib.util
import os
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zipfile import ZipFile

import deployment

HOSTED = Path(__file__).resolve().parent
ENVIRONMENT = {
    "FOUNDRY_PROJECT_ENDPOINT": "https://example.services.ai.azure.com/api/projects/test",
    "FOUNDRY_MODEL_NAME": "model",
}
MESSAGE = "FOUNDRY_PROJECT_ENDPOINT and FOUNDRY_MODEL_NAME must both be set"
SHARED_MODULES = ("hosted_runtime",)

AGENTS = (
    ("basic-responses-agent", "basic-responses-agent"),
)


def sdk_stubs():
    """Stub the SDK modules a hosted agent imports and return them with the mocks to inspect."""
    credential = MagicMock(name="credential")
    identity = ModuleType("azure.identity")
    identity.DefaultAzureCredential = MagicMock(name="DefaultAzureCredential")
    identity.DefaultAzureCredential.return_value.__enter__.return_value = credential
    async_identity = ModuleType("azure.identity.aio")
    async_credential = MagicMock(name="AsyncDefaultAzureCredential")
    async_credential.return_value.__aenter__ = AsyncMock(return_value=credential)
    async_credential.return_value.__aexit__ = AsyncMock(return_value=None)
    async_identity.DefaultAzureCredential = async_credential
    framework = ModuleType("agent_framework")
    framework.Agent = MagicMock(name="Agent")
    framework.chat_middleware = lambda function: function
    for name in ("ChatResponse", "ChatResponseUpdate", "Content", "Message", "ResponseStream"):
        setattr(framework, name, MagicMock(name=name))
    foundry = ModuleType("agent_framework.foundry")
    foundry.FoundryChatClient = MagicMock(name="FoundryChatClient")
    openai_pkg = ModuleType("agent_framework.openai")
    openai_pkg.OpenAIChatClient = MagicMock(name="OpenAIChatClient")
    hosting = ModuleType("agent_framework_foundry_hosting")
    hosting.ResponsesHostServer = MagicMock(name="ResponsesHostServer")
    hosting.ResponsesHostServer.return_value.run_async = AsyncMock()
    projects = ModuleType("azure.ai.projects.aio")
    projects.AIProjectClient = MagicMock(name="AIProjectClient")
    modules = {
        "agent_framework": framework, "agent_framework.foundry": foundry,
        "agent_framework.openai": openai_pkg,
        "agent_framework_foundry_hosting": hosting, "azure": ModuleType("azure"), "azure.identity": identity,
        "azure.identity.aio": async_identity, "azure.ai": ModuleType("azure.ai"),
        "azure.ai.projects": ModuleType("azure.ai.projects"), "azure.ai.projects.aio": projects,
    }
    built = SimpleNamespace(
        agent=framework.Agent, client=foundry.FoundryChatClient, openai_client=openai_pkg.OpenAIChatClient,
        identity=identity.DefaultAzureCredential,
        async_identity=async_credential, credential=credential, server=hosting.ResponsesHostServer,
    )
    return modules, built


def load_and_run(path):
    spec = importlib.util.spec_from_file_location(f"startup_under_test_{path.parent.name.replace('-', '_')}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    asyncio.run(module.main())


def optimizer_stubs(source, instructions="Candidate instructions.", model="candidate-model", skills=""):
    """Stub azure.ai.agentserver.optimization so load_config() returns a candidate from the given source."""
    config = SimpleNamespace(source=source, model=model, compose_instructions=lambda: instructions + skills)
    package = ModuleType("azure.ai.agentserver.optimization")
    package.load_config = MagicMock(name="load_config", return_value=config)
    return {"azure.ai.agentserver": ModuleType("azure.ai.agentserver"), "azure.ai.agentserver.optimization": package}


def run_main(folder, environ, extra_modules=None):
    """Run a hosted agent's main() against stubbed SDKs and return what it built."""
    modules, built = sdk_stubs()
    modules.update(extra_modules or {})
    with patch.dict(sys.modules, modules), patch.dict(os.environ, environ, clear=True):
        load_and_run(HOSTED / folder / "main.py")
    return built


def run_packaged(files, environ):
    """Run a built package's main() with only the package's own files importable."""
    modules, built = sdk_stubs()
    with tempfile.TemporaryDirectory() as folder:
        for name, content in files.items():
            (Path(folder) / name).write_bytes(content)
        elsewhere = [entry for entry in sys.path if Path(entry or ".").resolve() != HOSTED]
        with (patch.dict(sys.modules, modules), patch.dict(os.environ, environ, clear=True),
              patch.object(sys, "path", [folder, *elsewhere])):
            for name in SHARED_MODULES:
                sys.modules.pop(name, None)
            load_and_run(Path(folder) / "main.py")
    return built


def packaged_files(folder):
    output = BytesIO()
    deployment.create_package(HOSTED / folder, output)
    with ZipFile(output) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


class HostedStartupTests(unittest.TestCase):
    def test_both_settings_are_required_before_anything_is_opened(self):
        partial = (
            {}, {"FOUNDRY_PROJECT_ENDPOINT": ENVIRONMENT["FOUNDRY_PROJECT_ENDPOINT"]},
            {"FOUNDRY_MODEL_NAME": "model"}, {**ENVIRONMENT, "FOUNDRY_MODEL_NAME": ""},
            {**ENVIRONMENT, "FOUNDRY_PROJECT_ENDPOINT": ""},
        )
        for folder, _ in AGENTS:
            for environ in partial:
                with self.subTest(agent=folder, environ=sorted(environ)):
                    with self.assertRaisesRegex(RuntimeError, MESSAGE):
                        run_main(folder, environ)

    def test_a_missing_setting_opens_no_credential(self):
        for folder, _ in AGENTS:
            with self.subTest(agent=folder):
                modules, built = sdk_stubs()
                with patch.dict(sys.modules, modules), patch.dict(os.environ, {}, clear=True):
                    with self.assertRaisesRegex(RuntimeError, MESSAGE):
                        load_and_run(HOSTED / folder / "main.py")
                built.identity.assert_not_called()
                built.agent.assert_not_called()

    def test_defaults_build_one_agent_and_serve_it(self):
        for folder, name in AGENTS:
            with self.subTest(agent=folder):
                built = run_main(folder, ENVIRONMENT)
                built.identity.assert_called_once_with()
                built.identity.return_value.__exit__.assert_called_once()
                built.client.assert_called_once_with(
                    project_endpoint=ENVIRONMENT["FOUNDRY_PROJECT_ENDPOINT"],
                    model="model",
                    credential=built.credential,
                    allow_preview=True,
                )
                instructions = (HOSTED / folder / "instructions.md").read_text(encoding="utf-8")
                built.agent.assert_called_once_with(
                    client=built.client.return_value, name=name, instructions=instructions,
                    default_options={"store": False},
                )
                built.server.assert_called_once_with(built.agent.return_value)
                built.server.return_value.run_async.assert_awaited_once_with()

    def test_name_and_instructions_can_be_overridden(self):
        environ = {**ENVIRONMENT, "AGENT_NAME": "renamed-agent", "AGENT_INSTRUCTIONS": "Use only supplied text."}
        for folder, _ in AGENTS:
            with self.subTest(agent=folder):
                kwargs = run_main(folder, environ).agent.call_args.kwargs
                self.assertEqual((kwargs["name"], kwargs["instructions"]), ("renamed-agent", "Use only supplied text."))

    def test_responses_are_stored_only_when_the_setting_is_true(self):
        for value, stored in (("true", True), ("TRUE", True), ("True", True), ("false", False), ("", False),
                              ("yes", False), ("1", False), ("truee", False)):
            for folder, _ in AGENTS:
                with self.subTest(agent=folder, value=value):
                    environ = {**ENVIRONMENT, "AGENT_STORE_RESPONSES": value}
                    options = run_main(folder, environ).agent.call_args.kwargs["default_options"]
                    self.assertEqual(options, {"store": stored})


class PackagedStartupTests(unittest.TestCase):
    def test_basic_responses_package_stays_standalone(self):
        files = packaged_files("basic-responses-agent")
        self.assertEqual(set(files), {"main.py", "requirements.txt", "instructions.md"})
        built = run_packaged(files, ENVIRONMENT)
        self.assertNotIn("middleware", built.client.call_args.kwargs)


class HostedRuntimeTests(unittest.TestCase):
    def load_runtime(self):
        modules, built = sdk_stubs()
        with patch.dict(sys.modules, modules):
            sys.modules.pop("hosted_runtime", None)
            import hosted_runtime
        return hosted_runtime, built

    def test_settings_apply_the_defaults_and_overrides(self):
        runtime, _ = self.load_runtime()
        settings = runtime.agent_settings("default-name", "Default text.", ENVIRONMENT)
        self.assertEqual(tuple(settings), (ENVIRONMENT["FOUNDRY_PROJECT_ENDPOINT"], "model", "default-name",
                                           "Default text.", False, "", ""))
        settings = runtime.agent_settings("default-name", "Default text.", {
            **ENVIRONMENT, "AGENT_NAME": "named", "AGENT_INSTRUCTIONS": "Other.", "AGENT_STORE_RESPONSES": "TRUE",
        })
        self.assertEqual((settings.name, settings.instructions, settings.store_responses), ("named", "Other.", True))

    def test_settings_require_both_foundry_values(self):
        runtime, _ = self.load_runtime()
        for environ in (
            {}, {"FOUNDRY_MODEL_NAME": "model"}, {**ENVIRONMENT, "FOUNDRY_PROJECT_ENDPOINT": ""},
            {**ENVIRONMENT, "FOUNDRY_PROJECT_ENDPOINT": "   "}, {**ENVIRONMENT, "FOUNDRY_MODEL_NAME": "   "},
        ):
            with self.subTest(environ=environ), self.assertRaisesRegex(RuntimeError, MESSAGE):
                runtime.agent_settings("name", "text", environ)

    def test_settings_validate_endpoint_model_and_fall_back_on_blank_overrides(self):
        runtime, _ = self.load_runtime()
        for bad_env in (
            {**ENVIRONMENT, "FOUNDRY_PROJECT_ENDPOINT": "http://example.services.ai.azure.com/api/projects/test"},
            {**ENVIRONMENT, "FOUNDRY_PROJECT_ENDPOINT": "https://evil.example/api/projects/test"},
            {**ENVIRONMENT, "FOUNDRY_MODEL_NAME": "invalid model"},
            {**ENVIRONMENT, "AGENT_NAME": "bad\x00name"},
            {**ENVIRONMENT, "AGENT_INSTRUCTIONS": "bad\x00instructions"},
        ):
            with self.subTest(bad_env=bad_env), self.assertRaises(ValueError):
                runtime.agent_settings("default-name", "Default text.", bad_env)

        settings = runtime.agent_settings("default-name", "Default text.", {
            "FOUNDRY_PROJECT_ENDPOINT": f"  {ENVIRONMENT['FOUNDRY_PROJECT_ENDPOINT']}  ",
            "FOUNDRY_MODEL_NAME": "  model-router  ",
            "AGENT_NAME": "   ",
            "AGENT_INSTRUCTIONS": "   ",
            "AGENT_STORE_RESPONSES": "  true  ",
        })
        self.assertEqual(
            tuple(settings),
            (ENVIRONMENT["FOUNDRY_PROJECT_ENDPOINT"], "model-router", "default-name", "Default text.", True, "", ""),
        )

    def test_settings_read_the_process_environment_by_default(self):
        runtime, _ = self.load_runtime()
        with patch.dict(os.environ, {**ENVIRONMENT, "AGENT_NAME": "from-process"}, clear=True):
            self.assertEqual(runtime.agent_settings("name", "text").name, "from-process")

    def test_optimizer_candidate_replaces_instructions_and_model_only_for_active_sources(self):
        runtime, _ = self.load_runtime()
        base = runtime.agent_settings("name", "Deployed instructions.", ENVIRONMENT)
        for source in ("env:OPTIMIZATION_CONFIG", "api:candidate:c1"):
            with self.subTest(source=source), patch.dict(sys.modules, optimizer_stubs(source, skills="\n- skill")):
                updated = runtime.apply_optimization(base, runtime.load_optimization_config())
                self.assertEqual(updated.instructions, "Candidate instructions.\n- skill")
                self.assertEqual(updated.model, "candidate-model")
        for label, extra in (("baseline", optimizer_stubs("local:/agent/.agent_configs/baseline")),
                             ("none", optimizer_stubs(""))):
            with self.subTest(config=label), patch.dict(sys.modules, extra):
                self.assertIsNone(runtime.load_optimization_config())
                self.assertEqual(runtime.apply_optimization(base, None), base)
        for instructions, model in (("", None), ("   ", "   "), ("bad\x00text", "bad model")):
            with self.subTest(instructions=instructions, model=model):
                with patch.dict(sys.modules, optimizer_stubs("env:OPTIMIZATION_CONFIG", instructions, model)):
                    updated = runtime.apply_optimization(base, runtime.load_optimization_config())
                    self.assertEqual(updated.instructions, "Deployed instructions.")
                    self.assertEqual(updated.model, "model")

    def test_middleware_and_tools_are_passed_only_when_given(self):
        runtime, built = self.load_runtime()
        settings = runtime.agent_settings("name", "text", ENVIRONMENT)
        runtime.build_agent(built.credential, settings)
        self.assertNotIn("middleware", built.client.call_args.kwargs)
        self.assertNotIn("tools", built.agent.call_args.kwargs)
        built.client.reset_mock()
        built.agent.reset_mock()
        tool = object()
        runtime.build_agent(built.credential, settings, middleware=("check",), tools=[tool])
        self.assertEqual(built.client.call_args.kwargs["middleware"], ["check"])
        self.assertEqual(built.agent.call_args.kwargs["tools"], [tool])

    def test_serve_runs_the_responses_server(self):
        runtime, built = self.load_runtime()
        asyncio.run(runtime.serve("agent"))
        built.server.assert_called_once_with("agent")
        built.server.return_value.run_async.assert_awaited_once_with()

    def test_ai_gateway_settings_validation_and_openai_chat_client_routing(self):
        modules, built = sdk_stubs()
        with patch.dict(sys.modules, modules):
            sys.modules.pop("hosted_runtime", None)
            import hosted_runtime as runtime

            for bad_env in (
                {**ENVIRONMENT, "AI_GATEWAY_OPENAI_BASE_URL": "http://apim.azure-api.net/ai-gateway/openai/v1"},
                {**ENVIRONMENT, "AI_GATEWAY_OPENAI_BASE_URL": "https://apim.azure-api.net/ai-gateway/openai/v1/responses"},
                {**ENVIRONMENT, "AI_GATEWAY_OPENAI_BASE_URL": "https://user:pw@apim.azure-api.net/ai-gateway/openai/v1"},
                {**ENVIRONMENT, "AI_GATEWAY_OPENAI_BASE_URL": "https://apim.azure-api.net/ai-gateway/openai/v1?x=1"},
                {**ENVIRONMENT, "AI_GATEWAY_TOKEN_SCOPE": "api://00000000-0000-0000-0000-000000000001/.default"},
                {
                    **ENVIRONMENT,
                    "AI_GATEWAY_OPENAI_BASE_URL": "https://apim.azure-api.net/ai-gateway/openai/v1",
                    "AI_GATEWAY_TOKEN_SCOPE": "https://cognitiveservices.azure.com",
                },
            ):
                with self.subTest(bad_env=bad_env), self.assertRaises(ValueError):
                    runtime.agent_settings("name", "text", bad_env)

            settings = runtime.agent_settings(
                "name",
                "text",
                {
                    **ENVIRONMENT,
                    "AI_GATEWAY_OPENAI_BASE_URL": "https://apim.azure-api.net/ai-gateway/openai/v1/",
                    "AI_GATEWAY_TOKEN_SCOPE": "api://00000000-0000-0000-0000-000000000001/.default",
                },
            )
            self.assertEqual(settings.ai_gateway_openai_base_url, "https://apim.azure-api.net/ai-gateway/openai/v1")
            self.assertEqual(
                settings.ai_gateway_token_scope,
                "api://00000000-0000-0000-0000-000000000001/.default",
            )
            built.credential.get_token.return_value = SimpleNamespace(token="gateway-token")
            runtime.build_agent(built.credential, settings, middleware=("check",))
            built.client.assert_not_called()
            built.openai_client.assert_called_once()
            kwargs = built.openai_client.call_args.kwargs
            self.assertEqual(kwargs["model"], "model")
            self.assertEqual(kwargs["base_url"], "https://apim.azure-api.net/ai-gateway/openai/v1")
            self.assertEqual(kwargs["middleware"], ["check"])
            token = asyncio.run(kwargs["api_key"]())
            self.assertEqual(token, "gateway-token")
            built.credential.get_token.assert_called_once_with(
                "api://00000000-0000-0000-0000-000000000001/.default"
            )


if __name__ == "__main__":
    unittest.main()