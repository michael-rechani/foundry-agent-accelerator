import hashlib
import io
import stat
import unittest
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zipfile import ZipFile

from azure.ai.projects.models import (
    AgentEndpointConfig, AgentVersionDetails, EntraAuthorizationScheme, FixedRatioVersionSelectionRule,
    ProtocolConfiguration, ResponsesProtocolConfiguration, VersionSelector,
)
from azure.core.exceptions import ResourceNotFoundError

from agent_publisher import FoundryPublisher, PublicationError, ownership, runtime_package, service_error_code
from agent_runtime.main import build_agent, demo_policy
from log_capture import CapturedLabLogs


def endpoint(version="1", percentage=100):
    return AgentEndpointConfig(
        version_selector=VersionSelector(version_selection_rules=[
            FixedRatioVersionSelectionRule(agent_version=version, traffic_percentage=percentage),
        ]),
        protocol_configuration=ProtocolConfiguration(responses=ResponsesProtocolConfiguration()),
    )


class FakeAgents:
    def __init__(self, document):
        self.document = document
        self.exists = False
        self.version = SimpleNamespace(name=document["runtime_name"], version="1",
                                       metadata=ownership(document), status="active", draft=False)
        self.endpoint = None
        self.created = []
        self.promotions = []
        self.deleted = []
        self.extra_versions = []
        self.get_version = AsyncMock(side_effect=self.read_version)
        self.preserve_after_delete = False

    async def get(self, *, agent_name):
        if not self.exists:
            raise ResourceNotFoundError()
        return SimpleNamespace(name=agent_name, agent_endpoint=self.endpoint)

    async def create_version_from_code(self, **kwargs):
        self.exists = True
        self.created.append({**kwargs, "zip": kwargs["code"].read(), "zip_name": kwargs["code"].name})
        return self.version

    async def create_version(self, **kwargs):
        self.exists = True
        self.created.append({**kwargs, "zip": None, "zip_name": None})
        return self.version

    async def list_versions(self, **kwargs):
        if not self.exists:
            raise ResourceNotFoundError()
        for version in [self.version, *self.extra_versions]:
            yield version

    async def read_version(self, **kwargs):
        return self.version

    async def update_details(self, **kwargs):
        self.promotions.append(kwargs)
        self.endpoint = kwargs["agent_endpoint"]

    async def delete(self, **kwargs):
        self.deleted.append(kwargs)
        if not self.preserve_after_delete:
            self.exists = False


class FakeDeployments:
    def __init__(self, names, models=None):
        self.names = set(names)
        self.models = dict(models or {})
        self.reads = []

    async def get(self, *, name):
        self.reads.append(name)
        if name not in self.names:
            raise ResourceNotFoundError()
        return SimpleNamespace(name=name, model_name=self.models.get(name, name))


class PublisherTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        _, digest = runtime_package()
        self.document = {
            "id": "created-11111111-2222-4333-8444-555555555555",
            "runtime_name": "lab-demo-11111111222243338444555555555555",
            "template_id": "document-intake", "instructions": "Summarize only fictional supplied documents.",
            "model": "configured-model", "setup_hash": "setup-hash", "runtime_hash": digest,
            "publication_started": False, "version": None,
        }
        self.agents = FakeAgents(self.document)
        self.deployments = FakeDeployments({"configured-model"})
        self.events = []

        @asynccontextmanager
        async def client():
            yield SimpleNamespace(agents=self.agents, deployments=self.deployments)

        self.publisher = FoundryPublisher(
            "https://fictional.services.ai.azure.com/api/projects/lab",
            poll_seconds=0, client_factory=client,
        )

    async def progress(self, stage, **changes):
        self.events.append((stage, deepcopy(changes)))
        self.document.update(changes)

    async def assert_code(self, code, operation):
        with self.assertRaises(PublicationError) as raised:
            await operation(self.document, self.progress)
        self.assertEqual(raised.exception.code, code)

    async def test_real_sdk_definition_and_named_integrity_checked_source_zip(self):
        await self.publisher.create(self.document, self.progress)
        self.assertEqual(len(self.agents.created), 1)
        submitted = self.agents.created[0]
        definition = submitted["definition"]
        serialized = definition.as_dict()
        self.assertEqual(definition.code_configuration.runtime, "python_3_14")
        self.assertEqual(definition.code_configuration.entry_point, ["python", "main.py"])
        self.assertEqual(definition.code_configuration.dependency_resolution, "remote_build")
        self.assertEqual(definition.environment_variables["AGENT_STORE_RESPONSES"], "false")
        self.assertEqual(definition.environment_variables["AGENT_INCLUDE_ENCRYPTED_REASONING"], "false")
        self.assertNotIn("workbench_encrypted_reasoning", submitted["metadata"])
        for key in (
            "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT",
            "ENABLE_SENSITIVE_DATA",
            "AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED",
        ):
            self.assertEqual(definition.environment_variables[key], "false")
        self.assertEqual(definition.environment_variables["APPLICATIONINSIGHTS_AUTH_MODE"], "entra")
        self.assertEqual(definition.environment_variables["APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL"], "true")
        self.assertEqual(definition.environment_variables["AGENT_INSTRUCTIONS"], self.document["instructions"])
        self.assertEqual(definition.environment_variables["DEMO_TEMPLATE_ID"], "document-intake")
        self.assertEqual(definition.environment_variables["FOUNDRY_MODEL_NAME"], "configured-model")
        self.assertEqual(definition.cpu, "0.5")
        self.assertEqual(definition.memory, "1Gi")
        self.assertEqual(serialized["kind"], "hosted")
        self.assertEqual(submitted["zip_name"], "agent.zip")
        self.assertEqual(hashlib.sha256(submitted["zip"]).hexdigest(), submitted["code_zip_sha256"])
        with ZipFile(io.BytesIO(submitted["zip"])) as archive:
            self.assertEqual(set(archive.namelist()), {"main.py", "demo_tools.py", "mcp_client.py", "router_context.py", "requirements.txt"})
        self.assertEqual(submitted["metadata"], ownership(self.document))
        self.assertTrue(self.document["publication_started"])
        self.assertEqual(self.events[0][0], "uploading")
        self.assertEqual(self.document["status"], "ready")
        self.assertTrue(self.publisher.route_matches(self.agents.endpoint, "1"))

    async def test_hosted_version_sets_the_session_idle_timeout_of_the_deployment_script(self):
        await self.publisher.create(self.document, self.progress)
        definition = self.agents.created[0]["definition"]
        self.assertEqual(definition.session_configuration.idle_timeout_seconds, timedelta(minutes=30))
        self.assertEqual(definition.as_dict()["session_configuration"], {"idle_timeout_seconds": 1800})

    async def test_saved_reasoning_setting_reaches_hosted_sdk_and_owned_metadata(self):
        self.document.update(template_id="customer-support-escalation", include_encrypted_reasoning=True)
        self.agents.version.metadata = ownership(self.document)
        await self.publisher.create(self.document, self.progress)
        submitted = self.agents.created[0]
        variables = submitted["definition"].environment_variables
        self.assertEqual(variables["AGENT_INCLUDE_ENCRYPTED_REASONING"], "true")
        self.assertEqual(submitted["metadata"]["workbench_encrypted_reasoning"], "true")

        credential = MagicMock()
        agent = build_agent(credential, variables)
        response = MagicMock(id="response_1", model="fixture", created_at=1000000000, metadata={},
                             output_parsed=None, output=[], usage=None, finish_reason=None,
                             conversation=None, status="completed")
        raw_response = MagicMock(headers={})
        raw_response.parse.return_value = response
        try:
            target = agent.client.client.responses.with_raw_response
            with patch.object(target, "create", new_callable=AsyncMock, return_value=raw_response) as create:
                await agent.run("Review the sample request.")
                request = create.await_args.kwargs
                self.assertEqual(request["model"], "configured-model")
                self.assertIs(request["store"], False)
                self.assertTrue(request["tools"])
                self.assertEqual(request["include"], ["reasoning.encrypted_content"])
        finally:
            await agent.client.close()
        credential.get_token.assert_not_called()

    async def test_invalid_saved_reasoning_never_begins_publication(self):
        for value in ("true", 1, None, [], {}):
            with self.subTest(value=value):
                self.document["include_encrypted_reasoning"] = value
                await self.assert_code("invalid_runtime_settings", self.publisher.create)
        self.assertEqual(self.deployments.reads, [])
        self.assertEqual(self.agents.created, [])
        self.assertEqual(self.events, [])

    async def test_packaging_is_deterministic_and_does_not_include_other_workspace_files(self):
        first, digest = runtime_package()
        second, other_digest = runtime_package()
        self.assertEqual(first, second)
        self.assertEqual(digest, other_digest)
        with ZipFile(io.BytesIO(first)) as archive:
            for info in archive.infolist():
                name = info.filename
                self.assertNotIn("\\", name)
                self.assertNotIn("/", name)
                self.assertNotIn(".env", name)
                self.assertEqual(info.create_system, 3)
                self.assertTrue(stat.S_ISREG(info.external_attr >> 16))
                self.assertEqual(stat.S_IMODE(info.external_attr >> 16), 0o644)

    async def test_missing_or_invalid_runtime_package_is_an_explicit_publication_error(self):
        for error in (OSError("missing source"), ValueError("oversized source")):
            with self.subTest(error=type(error).__name__):
                with patch("agent_publisher.build_runtime_package", side_effect=error):
                    with self.assertRaises(PublicationError) as raised:
                        runtime_package()
                self.assertEqual(raised.exception.code, "runtime_unavailable")

    async def test_new_agent_default_latest_route_is_pinned_to_the_owned_version(self):
        original = self.agents.create_version_from_code

        async def create_with_default_route(**kwargs):
            created = await original(**kwargs)
            self.agents.endpoint = endpoint(version="@latest")
            self.agents.endpoint.authorization_schemes = [EntraAuthorizationScheme()]
            return created

        self.agents.create_version_from_code = create_with_default_route
        await self.publisher.create(self.document, self.progress)
        self.assertEqual(self.document["status"], "ready")
        self.assertTrue(self.publisher.route_matches(self.agents.endpoint, "1"))
        self.assertEqual(len(self.agents.endpoint.authorization_schemes), 1)

    async def test_partial_latest_route_is_not_overwritten(self):
        self.document["publication_started"] = True
        self.agents.exists = True
        self.agents.endpoint = endpoint(version="@latest", percentage=50)
        await self.assert_code("resource_changed", self.publisher.resume)
        self.assertEqual(self.agents.promotions, [])

    async def test_saved_model_deployment_is_used_and_must_exist_before_upload(self):
        self.document["model"] = "extraction-model"
        await self.assert_code("model_unavailable", self.publisher.create)
        self.assertEqual(self.deployments.reads, ["extraction-model"])
        self.assertEqual(self.agents.created, [])
        self.assertEqual(self.events, [])
        self.assertFalse(self.document["publication_started"])
        self.deployments.names.add("extraction-model")
        await self.publisher.create(self.document, self.progress)
        variables = self.agents.created[0]["definition"].environment_variables
        self.assertEqual(variables["FOUNDRY_MODEL_NAME"], "extraction-model")
        self.assertEqual(variables["FOUNDRY_MODEL_IS_ROUTER"], "false")

    async def test_the_router_flag_comes_from_the_deployments_model_not_its_name(self):
        # #991: a renamed router deployment is a router; a pinned model whose name contains "router" isn't.
        for deployment, model, flag in (("production-balanced", "model-router", "true"),
                                        ("gpt-4.1-router-fallback", "gpt-4.1", "false")):
            with self.subTest(deployment=deployment):
                await self.asyncSetUp()
                self.document["model"] = deployment
                self.deployments.names.add(deployment)
                self.deployments.models[deployment] = model
                await self.publisher.create(self.document, self.progress)
                variables = self.agents.created[0]["definition"].environment_variables
                self.assertEqual(variables["FOUNDRY_MODEL_IS_ROUTER"], flag)

    async def test_existing_name_is_never_given_a_new_version(self):
        self.agents.exists = True
        await self.assert_code("resource_changed", self.publisher.create)
        self.assertEqual(self.agents.created, [])
        self.assertEqual(self.events, [])

    async def test_changed_runtime_is_not_published_from_old_setup(self):
        self.document["runtime_hash"] = "old-code"
        await self.assert_code("runtime_changed", self.publisher.create)
        self.assertEqual(self.agents.created, [])

    async def test_started_legacy_publication_reconciles_after_runtime_changes(self):
        self.document.update(runtime_hash="old-code", publication_started=True)
        self.agents.version.metadata = ownership(self.document)
        self.agents.exists = True
        await self.publisher.resume(self.document, self.progress)
        self.assertEqual(self.agents.created, [])
        self.assertEqual(self.document["status"], "ready")

    async def test_resume_rejects_changed_saved_reasoning_metadata(self):
        self.document.update(include_encrypted_reasoning=True, publication_started=True)
        self.agents.exists = True
        self.agents.version.metadata = {**ownership(self.document), "workbench_encrypted_reasoning": "false"}
        await self.assert_code("resource_changed", self.publisher.resume)
        await self.assert_code("resource_changed", self.publisher.delete)
        self.assertEqual(self.agents.created, [])
        self.assertEqual(self.agents.promotions, [])
        self.assertEqual(self.agents.deleted, [])

    async def test_publication_started_is_persisted_before_external_mutation(self):
        async def fail_to_save(stage, **changes):
            raise RuntimeError("Simulated storage outage")

        with self.assertRaises(RuntimeError):
            await self.publisher.create(self.document, fail_to_save)
        self.assertEqual(self.agents.created, [])

    async def test_resume_reconciles_existing_version_without_second_upload(self):
        self.document["publication_started"] = True
        self.agents.exists = True
        await self.publisher.resume(self.document, self.progress)
        self.assertEqual(self.agents.created, [])
        self.assertEqual(self.document["version"], "1")
        self.assertEqual(self.document["status"], "ready")

    async def test_resume_can_perform_first_submission_when_nothing_was_ever_started(self):
        await self.publisher.resume(self.document, self.progress)
        self.assertEqual(len(self.agents.created), 1)

    async def test_uncertain_creation_is_not_retried_just_because_resource_is_absent(self):
        self.document["publication_started"] = True
        await self.assert_code("publication_unconfirmed", self.publisher.resume)
        self.assertEqual(self.agents.created, [])
        self.assertEqual(self.agents.promotions, [])

    async def test_failed_runtime_is_not_routed(self):
        self.agents.version.status = "failed"
        await self.assert_code("runtime_failed", self.publisher.create)
        self.assertEqual(self.agents.promotions, [])

    async def test_failed_runtime_reports_only_a_safe_foundry_error_code(self):
        self.agents.version.status = "failed"
        self.agents.version.error = {"code": "CodeError", "message": "No Python dependency manifest found"}
        with self.assertRaises(PublicationError) as raised:
            await self.publisher.create(self.document, self.progress)
        self.assertEqual(raised.exception.code, "runtime_failed")
        self.assertEqual(raised.exception.service_error, "CodeError")
        self.assertEqual(service_error_code(AgentVersionDetails({"error": {"code": "CodeError"}})), "CodeError")
        for error in (None, {}, {"code": "free text with spaces"}, {"code": 7}, "CodeError"):
            with self.subTest(error=error):
                self.assertIsNone(service_error_code(SimpleNamespace(error=error)))

    async def test_activation_is_polled_before_routing(self):
        creating = deepcopy(self.agents.version)
        creating.status = "creating"
        self.agents.get_version.side_effect = [creating, self.agents.version, self.agents.version]
        await self.publisher.create(self.document, self.progress)
        self.assertEqual(self.agents.get_version.await_count, 3)
        self.assertEqual(len(self.agents.promotions), 1)

    async def test_missing_optional_status_is_pending_not_a_false_runtime_failure(self):
        pending = deepcopy(self.agents.version)
        pending.status = None
        self.agents.get_version.side_effect = [pending, self.agents.version, self.agents.version]
        await self.publisher.create(self.document, self.progress)
        self.assertEqual(self.agents.get_version.await_count, 3)
        self.assertEqual(self.document["status"], "ready")

    async def test_draft_version_is_not_routed_even_when_marked_active(self):
        self.agents.version.draft = True
        await self.assert_code("runtime_failed", self.publisher.create)
        self.assertEqual(self.agents.promotions, [])

    async def test_unrouted_endpoint_can_be_connected_without_changing_authorization(self):
        self.document["publication_started"] = True
        self.agents.exists = True
        for rules in (None, []):
            with self.subTest(rules=rules):
                self.agents.endpoint = AgentEndpointConfig(
                    version_selector=VersionSelector(version_selection_rules=rules),
                    authorization_schemes=[EntraAuthorizationScheme()],
                )
                authorization = deepcopy(self.agents.endpoint.authorization_schemes)
                await self.publisher.resume(self.document, self.progress)
                self.assertEqual(self.agents.endpoint.authorization_schemes, authorization)
                self.assertTrue(self.publisher.route_matches(self.agents.endpoint, "1"))
        self.assertEqual(self.agents.created, [])

    async def test_foreign_missing_metadata_or_extra_versions_block_promotion_and_deletion(self):
        self.agents.exists = True
        self.document["publication_started"] = True
        original = deepcopy(self.agents.version.metadata)
        for metadata in (None, {}, {**original, "workbench_creation_id": "someone-else"}):
            self.agents.version.metadata = metadata
            with self.subTest(metadata=metadata):
                await self.assert_code("resource_changed", self.publisher.resume)
                await self.assert_code("resource_changed", self.publisher.delete)
        self.agents.version.metadata = original
        self.agents.extra_versions = [deepcopy(self.agents.version)]
        await self.assert_code("resource_changed", self.publisher.resume)
        await self.assert_code("resource_changed", self.publisher.delete)
        self.assertEqual(self.agents.promotions, [])

    async def test_prompt_agent_kind_uses_prompt_definition_without_zip_upload(self):
        self.document.update(
            template_id="prompt-only",
            agent_kind="prompt",
            runtime_hash="ignored-for-prompt-agents",
        )
        self.agents.version.metadata = ownership(self.document)
        await self.publisher.create(self.document, self.progress)
        self.assertEqual(len(self.agents.created), 1)
        submitted = self.agents.created[0]
        self.assertIsNone(submitted["zip"])
        serialized = submitted["definition"].as_dict()
        self.assertEqual(serialized["kind"], "prompt")
        self.assertEqual(serialized["model"], "configured-model")
        self.assertEqual(serialized["instructions"], demo_policy("prompt-only") + self.document["instructions"])
        self.assertEqual(submitted["metadata"]["workbench_agent_kind"], "prompt")
        self.assertEqual(self.events[0][0], "publishing")
        self.assertEqual(self.document["status"], "ready")
        self.assertTrue(self.publisher.route_matches(self.agents.endpoint, "1"))

    async def test_prompt_agent_web_search_attaches_ga_tool_and_blocks_private_tools_or_hosted(self):
        self.document.update(
            template_id="document-intake",
            agent_kind="prompt",
            runtime_hash="ignored-for-prompt-agents",
            web_search_enabled=True,
            web_search_allowed_domains=["learn.microsoft.com", "nist.gov"],
        )
        self.agents.version.metadata = ownership(self.document)
        await self.publisher.create(self.document, self.progress)
        submitted = self.agents.created[0]
        serialized = submitted["definition"].as_dict()
        self.assertEqual(serialized["kind"], "prompt")
        self.assertEqual(len(serialized["tools"]), 1)
        self.assertEqual(serialized["tools"][0]["type"], "web_search")
        self.assertIs(serialized["tools"][0]["external_web_access"], True)
        self.assertEqual(serialized["tools"][0]["filters"]["allowed_domains"], ["learn.microsoft.com", "nist.gov"])
        self.assertEqual(submitted["metadata"]["workbench_web_search"], "true")

        # Never allow public web search on hosted agents or alongside private tools.
        self.agents.created.clear()
        for bad_patch in (
            {"agent_kind": "hosted", "web_search_enabled": True, "web_search_allowed_domains": []},
            {"agent_kind": "prompt", "web_search_enabled": True, "tools": ["lookup_support_account"]},
            {"agent_kind": "prompt", "web_search_enabled": False, "web_search_allowed_domains": ["nist.gov"]},
        ):
            with self.subTest(bad_patch=bad_patch):
                doc = {**self.document, **bad_patch}
                with self.assertRaises(PublicationError) as raised:
                    await self.publisher.create(doc, self.progress)
                self.assertEqual(raised.exception.code, "invalid_runtime_settings")
        self.assertEqual(self.agents.created, [])

    async def test_invalid_agent_kind_fails_closed(self):
        self.document["agent_kind"] = "voice"
        await self.assert_code("invalid_runtime_settings", self.publisher.create)
        self.assertEqual(self.agents.created, [])
        self.assertEqual(self.agents.deleted, [])

    async def test_changed_endpoint_is_not_overwritten(self):
        self.document["publication_started"] = True
        self.agents.exists = True
        self.agents.endpoint = endpoint(version="other-version")
        await self.assert_code("resource_changed", self.publisher.resume)
        self.assertEqual(self.agents.promotions, [])

    async def test_route_readback_is_required_before_ready(self):
        async def ignore_route(**kwargs):
            self.agents.endpoint = endpoint(percentage=50)

        self.agents.update_details = ignore_route
        await self.assert_code("publication_unconfirmed", self.publisher.create)
        self.assertNotIn("ready", [stage for stage, _ in self.events])

    async def test_delete_verifies_ownership_records_version_and_confirms_absence(self):
        self.document["publication_started"] = True
        self.agents.exists = True
        await self.publisher.delete(self.document, self.progress)
        self.assertEqual(self.document["version"], "1")
        self.assertEqual(self.agents.deleted, [{"agent_name": self.document["runtime_name"], "force": True}])
        self.assertEqual(self.document["status"], "deleted")
        self.assertEqual(self.events[0][0], "deleting")

    async def test_delete_after_uncertain_create_does_not_treat_404_as_confirmation(self):
        self.document["publication_started"] = True
        await self.assert_code("deletion_unconfirmed", self.publisher.delete)
        self.assertEqual(self.agents.deleted, [])
        self.assertNotIn("deleted", [stage for stage, _ in self.events])

    async def test_known_version_already_absent_can_be_confirmed_deleted(self):
        self.document.update(publication_started=True, version="1")
        await self.publisher.delete(self.document, self.progress)
        self.assertEqual(self.document["status"], "deleted")
        self.assertEqual(self.agents.deleted, [])

    async def test_never_submitted_record_can_be_retired_without_cloud_mutation(self):
        await self.publisher.delete(self.document, self.progress)
        self.assertEqual(self.document["status"], "deleted")
        self.assertEqual(self.agents.deleted, [])

    async def test_delete_does_not_claim_success_until_resource_disappears(self):
        self.document["publication_started"] = True
        self.agents.exists = True
        self.agents.preserve_after_delete = True
        with patch("agent_publisher.asyncio.sleep", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                await self.publisher.delete(self.document, self.progress)
        self.assertNotIn("deleted", [stage for stage, _ in self.events])
