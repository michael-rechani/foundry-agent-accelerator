import hashlib
import io
import json
import time
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from deployment import (
    AgentProfile, create_package, deploy, recovery_endpoint, smoke_test as real_smoke_test,
)

try:
    import requests
    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import (
        AgentEndpointConfig, AgentIdentity, AgentVersionDetails, EntraAuthorizationScheme,
        FixedRatioVersionSelectionRule, McpProtocolConfiguration, ProtocolConfiguration,
        ResponsesProtocolConfiguration, VersionSelector,
    )
    from azure.core.credentials import AccessToken
    from azure.core.exceptions import AzureError, ResourceNotFoundError
except ImportError:
    SDK_AVAILABLE = False
else:
    SDK_AVAILABLE = True


@unittest.skipUnless(SDK_AVAILABLE, "Install requirements-deploy.txt for the real deployment SDK models")
class DeploymentSDKTests(unittest.TestCase):
    def setUp(self):
        self.profile = AgentProfile(
            Path(__file__).resolve().parents[1] / "basic-responses-agent", "basic-responses-agent",
            "Fictional baseline", "Answer using supplied fictional evidence.", "Summarize a fictional record.",
        )
        self.args = SimpleNamespace(
            endpoint="https://fictional.services.ai.azure.com/api/projects/demo",
            model="model", agent_name=self.profile.name, cpu="0.5", memory="1Gi",
            runtime="python_3_14", instructions=self.profile.instructions,
            smoke_test_prompt=self.profile.smoke_test_prompt, poll_seconds=1, max_polls=1,
        )
        project = self.enterContext(patch("azure.ai.projects.AIProjectClient"))
        self.project = project
        self.identity_cls = self.enterContext(patch("azure.identity.DefaultAzureCredential"))
        self.smoke = self.enterContext(patch("deployment.smoke_test"))
        self.client = project.return_value.__enter__.return_value
        self.endpoint = self.route("1")
        self.original = deepcopy(self.endpoint)
        self.events = []
        self.missing = False
        self.identity = None
        self.client.agents.get.side_effect = self.get
        self.client.agents.create_version_from_code.side_effect = self.create
        self.client.agents.update_details.side_effect = self.update
        self.client.agents.get_version.return_value = {"status": "active"}

    def route(self, version):
        return AgentEndpointConfig(
            version_selector=VersionSelector(version_selection_rules=[
                FixedRatioVersionSelectionRule(agent_version=version, traffic_percentage=100),
            ]),
            protocol_configuration=ProtocolConfiguration(
                responses=ResponsesProtocolConfiguration(), mcp=McpProtocolConfiguration(),
            ),
            authorization_schemes=[EntraAuthorizationScheme()],
        )

    def get(self, **kwargs):
        self.events.append("read")
        if self.missing:
            raise ResourceNotFoundError()
        return SimpleNamespace(agent_endpoint=deepcopy(self.endpoint))

    def create(self, **kwargs):
        self.events.append("create")
        self.uploaded = kwargs["code"].read()
        if self.missing:
            self.endpoint = self.route("@latest")
            self.missing = False
        return SimpleNamespace(version="2", instance_identity=self.identity)

    @staticmethod
    def merge_patch(current, patch):
        if not isinstance(patch, dict):
            return deepcopy(patch)
        result = deepcopy(current) if isinstance(current, dict) else {}
        for key, value in patch.items():
            if value is None:
                result.pop(key, None)
            else:
                result[key] = DeploymentSDKTests.merge_patch(result.get(key), value)
        return result

    def update(self, **kwargs):
        self.events.append("update")
        current = self.endpoint.as_dict() if self.endpoint is not None else {}
        patch = kwargs["agent_endpoint"].as_dict(exclude_readonly=True)
        self.endpoint = AgentEndpointConfig(self.merge_patch(current, patch))

    def test_pins_archive_integrity_preserves_authorization_and_reads_final_route(self):
        deploy(self.profile, self.args)
        self.assertLess(self.events.index("read"), self.events.index("create"))
        self.assertEqual(self.events[-1], "read")
        self.assertEqual(self.endpoint.authorization_schemes, self.original.authorization_schemes)
        self.assertEqual(self.endpoint.protocol_configuration.mcp, self.original.protocol_configuration.mcp)
        self.assertEqual(self.endpoint.version_selector.version_selection_rules[0].agent_version, "2")
        uploaded = self.client.agents.create_version_from_code.call_args.kwargs
        self.assertEqual(uploaded["code_zip_sha256"], hashlib.sha256(self.uploaded).hexdigest())
        self.assertEqual(uploaded["metadata"]["source_sha256"], uploaded["code_zip_sha256"])
        self.client.deployments.get.assert_called_once_with(name="model")
        self.client.agents.delete_version.assert_not_called()

    def test_the_router_flag_comes_from_the_deployments_model_not_its_name(self):
        # #991: a renamed router deployment is a router; a pinned model whose name contains "router" isn't.
        for model, flag in (("model-router", "true"), ("Model-Router", "true"), ("gpt-4.1", "false"), (None, "false")):
            with self.subTest(model=model):
                self.client.deployments.get.return_value = SimpleNamespace(model_name=model)
                deploy(self.profile, self.args)
                definition = self.client.agents.create_version_from_code.call_args.kwargs["definition"]
                self.assertEqual(definition.environment_variables["FOUNDRY_MODEL_IS_ROUTER"], flag)

    def test_memory_snapshot_is_requested_only_when_enabled(self):
        deploy(self.profile, self.args)
        default_definition = self.client.agents.create_version_from_code.call_args.kwargs["definition"]
        self.assertNotIn("enable_memory_snapshot", default_definition.as_dict())

        self.args.enable_memory_snapshot = True
        deploy(self.profile, self.args)
        enabled_definition = self.client.agents.create_version_from_code.call_args.kwargs["definition"]
        self.assertIs(enabled_definition.as_dict()["enable_memory_snapshot"], True)

    def test_foundry_client_sets_explicit_timeouts_and_no_retries(self):
        deploy(self.profile, self.args)
        self.project.assert_called_once()
        options = dict(self.project.call_args.kwargs)
        self.assertEqual(options.pop("endpoint"), self.args.endpoint)
        options.pop("credential")
        self.assertEqual(options, {
            "allow_preview": True, "retry_total": 0, "connection_timeout": 30, "read_timeout": 60,
        })

    def test_hosted_version_sets_the_idle_timeout_as_whole_seconds(self):
        for overrides, seconds in (({}, 1800), ({"idle_timeout_minutes": 2}, 120), ({"idle_timeout_minutes": 240}, 14400)):
            with self.subTest(overrides=overrides):
                deploy(self.profile, SimpleNamespace(**{**vars(self.args), **overrides}))
                definition = self.client.agents.create_version_from_code.call_args.kwargs["definition"]
                self.assertEqual(definition.session_configuration.idle_timeout_seconds, timedelta(seconds=seconds))
                self.assertEqual(definition.as_dict()["session_configuration"], {"idle_timeout_seconds": seconds})

    def test_first_deployment_pins_default_latest_route(self):
        self.missing = True
        deploy(self.profile, self.args)
        self.assertEqual(self.endpoint.version_selector.version_selection_rules[0].agent_version, "2")
        self.assertEqual(len(self.endpoint.authorization_schemes), 1)

    def test_first_deployment_can_create_a_missing_endpoint(self):
        self.missing = True

        def create_without_endpoint(**kwargs):
            created = self.create(**kwargs)
            self.endpoint = None
            return created

        self.client.agents.create_version_from_code.side_effect = create_without_endpoint
        deploy(self.profile, self.args)
        self.assertEqual(self.endpoint.version_selector.version_selection_rules[0].agent_version, "2")
        self.assertIsNotNone(self.endpoint.protocol_configuration.responses)

    def test_symbolic_existing_route_is_rejected_before_creating_version(self):
        self.endpoint = self.route("@latest")
        with self.assertRaisesRegex(RuntimeError, "Pin the existing"):
            deploy(self.profile, self.args)
        self.client.agents.create_version_from_code.assert_not_called()
        self.client.agents.update_details.assert_not_called()

    def test_model_preflight_failure_never_uploads(self):
        self.client.deployments.get.side_effect = ResourceNotFoundError()
        with self.assertRaises(ResourceNotFoundError):
            deploy(self.profile, self.args)
        self.client.agents.create_version_from_code.assert_not_called()

    def test_inventory_failure_is_not_treated_as_a_missing_agent(self):
        self.client.agents.get.side_effect = RuntimeError("inventory unavailable")
        with self.assertRaisesRegex(RuntimeError, "inventory unavailable"):
            deploy(self.profile, self.args)
        self.client.agents.create_version_from_code.assert_not_called()

    def test_inactive_or_draft_recovery_version_prevents_version_creation(self):
        for details in ({"status": "creating"}, {"status": "failed"}, {"status": "active", "draft": True}):
            with self.subTest(details=details):
                self.client.agents.get_version.return_value = AgentVersionDetails(details)
                with self.assertRaisesRegex(RuntimeError, "not an active release"):
                    deploy(self.profile, self.args)
                self.client.agents.create_version_from_code.assert_not_called()
                self.client.agents.update_details.assert_not_called()

    def test_missing_recovery_version_is_not_treated_as_a_missing_agent(self):
        self.client.agents.get_version.side_effect = ResourceNotFoundError()
        with self.assertRaises(ResourceNotFoundError):
            deploy(self.profile, self.args)
        self.client.agents.create_version_from_code.assert_not_called()
        self.client.agents.update_details.assert_not_called()

    def test_recovery_version_lost_during_build_prevents_promotion_and_retains_candidate(self):
        reads = {"recovery": 0}

        def read_version(*, agent_version, **kwargs):
            if agent_version == "1":
                reads["recovery"] += 1
                status = "active" if reads["recovery"] == 1 else "failed"
            else:
                status = "active"
            return AgentVersionDetails({"status": status, "draft": False})

        self.client.agents.get_version.side_effect = read_version
        with self.assertRaisesRegex(RuntimeError, "not an active release"):
            deploy(self.profile, self.args)
        self.client.agents.create_version_from_code.assert_called_once()
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_not_called()
        self.assertEqual(self.endpoint, self.original)

    def test_route_changed_during_recovery_status_check_prevents_promotion(self):
        reads = {"recovery": 0}

        def read_version(*, agent_version, **kwargs):
            if agent_version == "1":
                reads["recovery"] += 1
                if reads["recovery"] == 2:
                    self.endpoint = self.route("3")
            return AgentVersionDetails({"status": "active", "draft": False})

        self.client.agents.get_version.side_effect = read_version
        with self.assertRaisesRegex(RuntimeError, "changed during deployment"):
            deploy(self.profile, self.args)
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_not_called()
        self.assertEqual(self.endpoint.version_selector.version_selection_rules[0].agent_version, "3")

    def test_first_deployment_route_changed_before_promotion_is_not_overwritten(self):
        self.missing = True
        reads = 0

        def read_with_route_change(**kwargs):
            nonlocal reads
            reads += 1
            if reads == 3:
                self.endpoint = self.route("3")
            return self.get(**kwargs)

        self.client.agents.get.side_effect = read_with_route_change
        with self.assertRaisesRegex(RuntimeError, "changed during deployment"):
            deploy(self.profile, self.args)
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_not_called()
        self.assertEqual(self.endpoint.version_selector.version_selection_rules[0].agent_version, "3")

    def test_failed_or_interrupted_smoke_restores_exact_endpoint_before_deletion(self):
        for error in (RuntimeError("smoke failed"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                self.endpoint = deepcopy(self.original)
                self.client.agents.delete_version.reset_mock()
                self.smoke.side_effect = error
                with self.assertRaises(type(error)):
                    deploy(self.profile, self.args)
                self.assertEqual(self.endpoint, self.original)
                self.client.agents.delete_version.assert_called_once_with(
                    agent_name=self.profile.name, agent_version="2", force=True,
                )

    def test_restore_removes_only_the_responses_protocol_added_by_promotion(self):
        for protocols in (ProtocolConfiguration(mcp=McpProtocolConfiguration()), None):
            with self.subTest(protocols=protocols):
                route = self.route("1")
                if protocols is None:
                    self.endpoint = AgentEndpointConfig(
                        version_selector=route.version_selector,
                        authorization_schemes=route.authorization_schemes,
                    )
                else:
                    route.protocol_configuration = protocols
                    self.endpoint = route
                self.original = deepcopy(self.endpoint)
                self.client.agents.delete_version.reset_mock()
                self.smoke.side_effect = RuntimeError("smoke failed")
                with self.assertRaisesRegex(RuntimeError, "smoke failed"):
                    deploy(self.profile, self.args)
                self.assertEqual(self.endpoint, self.original)
                restore = self.client.agents.update_details.call_args.kwargs["agent_endpoint"].as_dict(
                    exclude_readonly=True,
                )
                if protocols is None:
                    self.assertIsNone(restore["protocol_configuration"])
                else:
                    self.assertIsNone(restore["protocol_configuration"]["responses"])
                    self.assertEqual(restore["protocol_configuration"]["mcp"], {})
                self.client.agents.delete_version.assert_called_once()

    def test_existing_responses_configuration_is_preserved_during_recovery(self):
        self.endpoint.protocol_configuration.responses["extra_setting"] = "preserved"
        self.endpoint.version_selector["extra_setting"] = "preserved"
        self.original = deepcopy(self.endpoint)
        self.smoke.side_effect = RuntimeError("smoke failed")
        with self.assertRaisesRegex(RuntimeError, "smoke failed"):
            deploy(self.profile, self.args)
        self.assertEqual(self.endpoint, self.original)
        self.client.agents.delete_version.assert_called_once()

    def test_split_route_is_restored_exactly_after_smoke_failure(self):
        self.endpoint.version_selector.version_selection_rules = [
            FixedRatioVersionSelectionRule(agent_version="1", traffic_percentage=60),
            FixedRatioVersionSelectionRule(agent_version="4", traffic_percentage=40),
        ]
        self.original = deepcopy(self.endpoint)
        self.smoke.side_effect = RuntimeError("smoke failed")
        with self.assertRaisesRegex(RuntimeError, "smoke failed"):
            deploy(self.profile, self.args)
        self.assertEqual(self.endpoint, self.original)
        self.client.agents.delete_version.assert_called_once()

    def test_recovery_version_lost_after_promotion_leaves_candidate_untouched(self):
        state = {"recovery_active": True}

        def read_version(*, agent_version, **kwargs):
            status = "active" if agent_version != "1" or state["recovery_active"] else "failed"
            return AgentVersionDetails({"status": status, "draft": False})

        def fail_smoke(*args):
            state["recovery_active"] = False
            raise RuntimeError("smoke failed")

        self.client.agents.get_version.side_effect = read_version
        self.smoke.side_effect = fail_smoke
        with self.assertRaisesRegex(RuntimeError, "smoke failed"):
            deploy(self.profile, self.args)
        self.assertEqual(self.endpoint.version_selector.version_selection_rules[0].agent_version, "2")
        self.assertEqual(self.client.agents.update_details.call_count, 1)
        self.client.agents.delete_version.assert_not_called()

    def test_server_populated_endpoint_fields_are_preserved_during_recovery(self):
        state = self.endpoint.as_dict()
        state["publish_approval_status"] = "approved"
        self.endpoint = AgentEndpointConfig(state)
        self.original = deepcopy(self.endpoint)
        self.smoke.side_effect = RuntimeError("smoke failed")
        with self.assertRaisesRegex(RuntimeError, "smoke failed"):
            deploy(self.profile, self.args)
        self.assertEqual(self.endpoint, self.original)
        self.client.agents.delete_version.assert_called_once()

    def test_promotion_timeout_after_server_update_restores_the_original_route(self):
        def accepted_then_failed(**kwargs):
            self.update(**kwargs)
            if self.client.agents.update_details.call_count == 1:
                raise RuntimeError("promotion response lost")

        self.client.agents.update_details.side_effect = accepted_then_failed
        with self.assertRaisesRegex(RuntimeError, "promotion response lost"):
            deploy(self.profile, self.args)
        self.assertEqual(self.endpoint, self.original)
        self.assertEqual(self.client.agents.update_details.call_count, 2)
        self.client.agents.delete_version.assert_called_once()
        self.smoke.assert_not_called()

    def test_prompt_agent_deploys_with_prompt_definition_without_uploading_code(self):
        prompt_profile = AgentProfile(
            Path(__file__).resolve().parents[1] / "basic-responses-agent",
            "document-intake-prompt-agent",
            "Flagship Lab prompt agent: Document Assistant (document-intake)",
            "Answer strictly from supplied text.",
            "Pull fields from Form 1.",
            agent_kind="prompt",
        )
        prompt_args = deepcopy(self.args)
        prompt_args.agent_name = prompt_profile.name
        prompt_args.instructions = prompt_profile.instructions
        prompt_args.smoke_test_prompt = prompt_profile.smoke_test_prompt
        self.missing = True

        def create_prompt_version(**kwargs):
            self.events.append("create_prompt")
            if self.missing:
                self.endpoint = self.route("@latest")
                self.missing = False
            return SimpleNamespace(version="1", instance_identity=None)

        self.client.agents.create_version.side_effect = create_prompt_version
        deploy(prompt_profile, prompt_args)

        self.client.agents.create_version_from_code.assert_not_called()
        self.client.agents.create_version.assert_called_once()
        submitted = self.client.agents.create_version.call_args.kwargs
        self.assertEqual(submitted["agent_name"], "document-intake-prompt-agent")
        self.assertEqual(submitted["metadata"]["agent_kind"], "prompt")
        self.assertEqual(
            submitted["metadata"]["instructions_sha256"],
            hashlib.sha256(prompt_profile.instructions.encode("utf-8")).hexdigest(),
        )
        definition_dict = submitted["definition"].as_dict()
        self.assertEqual(definition_dict["kind"], "prompt")
        self.assertEqual(definition_dict["model"], "model")
        self.assertEqual(definition_dict["instructions"], prompt_profile.instructions)
        self.assertNotIn("tools", definition_dict)
        self.assertEqual(self.endpoint.version_selector.version_selection_rules[0].agent_version, "1")
        self.smoke.assert_called_once_with(self.client, "document-intake-prompt-agent", "Pull fields from Form 1.")

    def test_prompt_agent_with_web_search_builds_ga_web_search_tool_and_blocks_hosted_agents(self):
        prompt_profile = AgentProfile(
            Path(__file__).resolve().parents[1] / "basic-responses-agent",
            "document-intake-prompt-agent",
            "Flagship Lab prompt agent: Document Assistant (document-intake)",
            "Answer from supplied text and public docs.",
            "Pull fields from Form 1.",
            agent_kind="prompt",
            web_search_enabled=True,
            web_search_allowed_domains=("Learn.Microsoft.com", "azure.microsoft.com"),
            web_search_context_size="medium",
        )
        prompt_args = deepcopy(self.args)
        prompt_args.agent_name = prompt_profile.name
        prompt_args.instructions = prompt_profile.instructions
        prompt_args.smoke_test_prompt = prompt_profile.smoke_test_prompt
        self.missing = True

        def create_prompt_version(**kwargs):
            self.events.append("create_prompt_web")
            if self.missing:
                self.endpoint = self.route("@latest")
                self.missing = False
            return SimpleNamespace(version="1", instance_identity=None)

        self.client.agents.create_version.side_effect = create_prompt_version
        deploy(prompt_profile, prompt_args)

        submitted = self.client.agents.create_version.call_args.kwargs
        self.assertEqual(submitted["metadata"]["web_search_enabled"], "true")
        self.assertEqual(
            submitted["metadata"]["web_search_allowed_domains"],
            "learn.microsoft.com,azure.microsoft.com",
        )
        definition_dict = submitted["definition"].as_dict()
        self.assertEqual(len(definition_dict["tools"]), 1)
        tool = definition_dict["tools"][0]
        self.assertEqual(tool["type"], "web_search")
        self.assertIs(tool["external_web_access"], True)
        self.assertEqual(tool["search_context_size"], "medium")
        self.assertEqual(tool["filters"]["allowed_domains"], ["learn.microsoft.com", "azure.microsoft.com"])

        # Hosted agents MUST never combine public Web Search with container code / private tools.
        hosted_bad = AgentProfile(
            Path(__file__).resolve().parents[1] / "basic-responses-agent",
            "customer-support-escalation-agent",
            "Hosted agent",
            "Support agent.",
            "Test",
            agent_kind="hosted",
            web_search_enabled=True,
        )
        with self.assertRaisesRegex(ValueError, "isolated prompt agents"):
            deploy(hosted_bad, self.args)

    def test_attempted_route_is_snapshotted_before_the_sdk_call(self):
        def accepted_then_mutated(**kwargs):
            self.update(**kwargs)
            if self.client.agents.update_details.call_count == 1:
                kwargs["agent_endpoint"].authorization_schemes = []
                raise RuntimeError("promotion response lost")

        self.client.agents.update_details.side_effect = accepted_then_mutated
        with self.assertRaisesRegex(RuntimeError, "promotion response lost"):
            deploy(self.profile, self.args)
        self.assertEqual(self.endpoint, self.original)
        self.client.agents.delete_version.assert_called_once()

    def test_failure_after_another_operator_changes_the_route_does_not_overwrite_it(self):
        def change_route(*args):
            self.endpoint = self.route("3")
            raise RuntimeError("smoke failed")

        self.smoke.side_effect = change_route
        with self.assertRaisesRegex(RuntimeError, "smoke failed"):
            deploy(self.profile, self.args)
        self.assertEqual(self.endpoint, self.route("3"))
        self.assertEqual(self.client.agents.update_details.call_count, 1)
        self.client.agents.delete_version.assert_not_called()

    def test_failure_after_endpoint_authorization_changes_does_not_overwrite_it(self):
        def change_authorization(*args):
            self.endpoint.authorization_schemes = []
            raise RuntimeError("smoke failed")

        self.smoke.side_effect = change_authorization
        with self.assertRaisesRegex(RuntimeError, "smoke failed"):
            deploy(self.profile, self.args)
        self.assertEqual(self.endpoint.authorization_schemes, [])
        self.assertEqual(self.endpoint.version_selector.version_selection_rules[0].agent_version, "2")
        self.assertEqual(self.client.agents.update_details.call_count, 1)
        self.client.agents.delete_version.assert_not_called()

    def run_with_delegation_check(self, response):
        tool = "run_specialist"
        profile = AgentProfile(
            self.profile.source_directory, self.profile.name, self.profile.description,
            self.profile.instructions, self.profile.smoke_test_prompt, (("Check specialist", tool),),
        )
        general = self.reply([])
        create = self.client.get_openai_client.return_value.__enter__.return_value.responses.create
        create.side_effect = [general, response]
        self.smoke.side_effect = real_smoke_test
        self.endpoint = deepcopy(self.original)
        with redirect_stdout(io.StringIO()):
            try:
                deploy(profile, self.args)
            except RuntimeError as error:
                return create.call_count, error
        return create.call_count, None

    def reply(self, items):
        return SimpleNamespace(status="completed", output_text="reply", model_dump=lambda: {"output": items})

    def tool_reply(self, tool="run_specialist"):
        receipt = {"status": "succeeded", "agent": "specialist-agent", "output": "passage"}
        return self.reply([
            {"type": "function_call", "name": tool, "call_id": "call-1"},
            {"type": "function_call_output", "call_id": "call-1", "output": json.dumps(receipt)},
        ])

    def assert_rolled_back_and_deleted(self):
        self.assertEqual(self.endpoint, self.original)
        self.client.agents.delete_version.assert_called_once_with(
            agent_name=self.profile.name, agent_version="2", force=True,
        )

    def test_a_passing_delegation_check_keeps_the_new_version_promoted(self):
        calls, error = self.run_with_delegation_check(self.tool_reply())
        self.assertIsNone(error)
        self.assertEqual(calls, 2)
        self.assertEqual(self.endpoint.version_selector.version_selection_rules[0].agent_version, "2")
        self.client.agents.delete_version.assert_not_called()

    def test_a_wrong_tool_fails_on_the_first_attempt_and_rolls_back_and_deletes_the_new_version(self):
        calls, error = self.run_with_delegation_check(self.tool_reply(tool="other_tool"))
        self.assertIsInstance(error, RuntimeError)
        self.assertEqual(calls, 2)
        self.assert_rolled_back_and_deleted()

    def test_failed_first_deployment_retains_candidate_without_recovery_target(self):
        self.missing = True
        self.smoke.side_effect = RuntimeError("smoke failed")
        with self.assertRaises(RuntimeError):
            deploy(self.profile, self.args)
        self.client.agents.delete_version.assert_not_called()

    def test_changed_route_before_promotion_is_not_overwritten(self):
        def creating(**kwargs):
            result = self.create(**kwargs)
            self.endpoint = self.route("3")
            return result

        self.client.agents.create_version_from_code.side_effect = creating
        with self.assertRaisesRegex(RuntimeError, "changed during deployment"):
            deploy(self.profile, self.args)
        self.client.agents.update_details.assert_not_called()
        self.client.agents.delete_version.assert_not_called()
        self.assertEqual(self.endpoint.version_selector.version_selection_rules[0].agent_version, "3")

    def test_route_readback_failure_does_not_claim_success(self):
        def ignored_update(**kwargs):
            self.events.append("ignored-update")

        self.client.agents.update_details.side_effect = ignored_update
        with self.assertRaisesRegex(RuntimeError, "route was not confirmed"):
            deploy(self.profile, self.args)
        self.smoke.assert_not_called()

    def test_final_route_readback_is_not_replaced_by_successful_smoke(self):
        self.smoke.side_effect = lambda *args: setattr(self, "endpoint", self.route("@latest"))
        with self.assertRaisesRegex(RuntimeError, "route was not confirmed"):
            deploy(self.profile, self.args)
        self.assertEqual(self.endpoint.version_selector.version_selection_rules[0].agent_version, "@latest")
        self.assertEqual(self.client.agents.update_details.call_count, 1)
        self.client.agents.delete_version.assert_not_called()

    def test_reports_agent_identity_principal_for_role_assignments(self):
        self.identity = AgentIdentity(principal_id="11111111-2222-3333-4444-555555555555", client_id="client")
        output = io.StringIO()
        with redirect_stdout(output):
            deploy(self.profile, self.args)
        self.assertIn("Agent identity principal ID: 11111111-2222-3333-4444-555555555555", output.getvalue())
        self.assertNotIn("client", output.getvalue())

    def test_missing_agent_identity_is_reported_without_failing(self):
        output = io.StringIO()
        with redirect_stdout(output):
            deploy(self.profile, self.args)
        self.assertIn("No agent instance identity was reported", output.getvalue())
        self.assertNotIn("principal ID:", output.getvalue())

    def test_portable_archive_is_uploaded_without_repackaging_local_source(self):
        package = io.BytesIO()
        create_package(self.profile.source_directory, package)
        profile = AgentProfile(
            Path("not-present"), "exported", "Exported sample", "Review supplied evidence.", "",
            code_archive=package.getvalue(),
        )
        deploy(profile, self.args)
        self.assertEqual(self.uploaded, package.getvalue())

    def test_invalid_deploy_arguments_fail_before_opening_credentials(self):
        invalid_overrides = (
            {"endpoint": "http://fictional.services.ai.azure.com/api/projects/demo"},
            {"endpoint": "https://attacker.example/api/projects/demo"},
            {"model": "bad model"},
            {"agent_name": "../bad"},
            {"instructions": "   "},
            {"idle_timeout_minutes": 1},
            {"idle_timeout_minutes": 241},
            {"idle_timeout_minutes": "30"},
        )
        for overrides in invalid_overrides:
            with self.subTest(overrides=overrides):
                bad_args = SimpleNamespace(**{**vars(self.args), **overrides})
                with self.assertRaises(ValueError):
                    deploy(self.profile, bad_args)
                self.identity_cls.assert_not_called()
                self.project.assert_not_called()


@unittest.skipUnless(SDK_AVAILABLE, "Install requirements-deploy.txt for the real deployment SDK")
class DeploymentTimeoutTests(unittest.TestCase):
    class Credential:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def get_token(self, *scopes, **kwargs):
            return AccessToken("test-only", int(time.time()) + 3600)

    def deploy_against_failing_transport(self, error):
        attempts = []

        def failing(adapter, request, stream=False, timeout=None, **kwargs):
            attempts.append(timeout)
            raise error(request=request)

        profile = AgentProfile(
            Path(__file__).resolve().parents[1] / "basic-responses-agent", "basic-responses-agent",
            "Fictional baseline", "Answer using supplied fictional evidence.", "",
        )
        args = SimpleNamespace(
            endpoint="https://fictional.services.ai.azure.com/api/projects/demo",
            model="model", agent_name=profile.name, cpu="0.5", memory="1Gi",
            runtime="python_3_14", instructions=profile.instructions,
            smoke_test_prompt="", poll_seconds=1, max_polls=1,
        )
        with (
            patch("azure.identity.DefaultAzureCredential", self.Credential),
            patch("time.sleep"),
            patch.object(requests.adapters.HTTPAdapter, "send", failing),
            self.assertRaises(AzureError),
        ):
            deploy(profile, args)
        return attempts

    def test_a_stalled_foundry_call_fails_once_on_the_clients_own_deadline(self):
        attempts = self.deploy_against_failing_transport(requests.exceptions.ReadTimeout)
        self.assertEqual(attempts, [(30, 60)])

    def test_a_failed_foundry_connection_is_not_retried(self):
        attempts = self.deploy_against_failing_transport(requests.exceptions.ConnectionError)
        self.assertEqual(attempts, [(30, 60)])

    def test_recovery_patch_serializes_protocol_removal_through_the_real_sdk(self):
        selector = VersionSelector(version_selection_rules=[
            FixedRatioVersionSelectionRule(agent_version="1", traffic_percentage=100),
        ])
        for protocols in (ProtocolConfiguration(mcp=McpProtocolConfiguration()), None):
            with self.subTest(protocols=protocols):
                original = AgentEndpointConfig(version_selector=selector)
                if protocols is not None:
                    original.protocol_configuration = protocols
                requests_sent = []

                def respond(adapter, request, requests_sent=requests_sent, **kwargs):
                    requests_sent.append((request.method, request.headers["Content-Type"], json.loads(request.body)))
                    response = requests.Response()
                    response.status_code = 200
                    response._content = b"{}"
                    response.raw = io.BytesIO(b"{}")
                    response.headers["Content-Type"] = "application/json"
                    response.request = request
                    return response

                with patch.object(requests.adapters.HTTPAdapter, "send", respond):
                    with AIProjectClient(
                        endpoint="https://fictional.services.ai.azure.com/api/projects/demo",
                        credential=self.Credential(), allow_preview=True, retry_total=0,
                    ) as client:
                        client.agents.update_details(agent_name="agent", agent_endpoint=recovery_endpoint(original))
                self.assertEqual(len(requests_sent), 1)
                self.assertEqual(requests_sent[0][0], "PATCH")
                self.assertEqual(requests_sent[0][1], "application/merge-patch+json")
                body = requests_sent[0][2]["agent_endpoint"]
                if protocols is None:
                    self.assertIsNone(body["protocol_configuration"])
                else:
                    self.assertIsNone(body["protocol_configuration"]["responses"])
                    self.assertEqual(body["protocol_configuration"]["mcp"], {})


if __name__ == "__main__":
    unittest.main()
