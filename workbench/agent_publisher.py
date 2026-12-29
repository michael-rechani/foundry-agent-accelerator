import asyncio
import io
import os
import re
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import timedelta

from azure.core.exceptions import ResourceNotFoundError

from agent_package import runtime_package as build_runtime_package
from benchmark_core import pricing
from agent_runtime.main import demo_policy


class PublicationError(Exception):
    def __init__(self, code, service_error=None):
        self.code = code
        self.service_error = service_error
        super().__init__(code)


def service_error_code(details):
    """Return Foundry's short error code for a failed version, never its free-text message."""
    try:
        error = details.get("error")
    except AttributeError:
        error = getattr(details, "error", None)
    code = error.get("code") if isinstance(error, dict) else getattr(error, "code", None)
    if isinstance(code, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", code):
        return code
    return None


class CodeArchive(io.BytesIO):
    name = "agent.zip"


def runtime_package():
    try:
        return build_runtime_package()
    except (OSError, ValueError) as error:
        raise PublicationError("runtime_unavailable") from error


def deployment_is_router(deployment):
    """Whether a Foundry model deployment serves model-router, read from the deployment's own model name with the
    rule the Lab's pricing uses (benchmark_core.pricing.is_router), never from the deployment name."""
    model = getattr(deployment, "model_name", None)
    if model is None and isinstance(deployment, dict):
        model = deployment.get("model_name")
    return isinstance(model, str) and pricing.is_router(model.strip())


def resource_name(identifier):
    return "lab-demo-" + identifier.removeprefix("created-").replace("-", "")


def encrypted_reasoning_requested(document):
    requested = document.get("include_encrypted_reasoning", False)
    if type(requested) is not bool:
        raise PublicationError("invalid_runtime_settings")
    return requested


AGENT_KINDS = frozenset({"hosted", "prompt"})
# Minutes a hosted session stays allocated with no requests. A copy of hosted-agents/deployment.py
# DEFAULT_IDLE_TIMEOUT_MINUTES (the image can't import it; test_rule_copies keeps them equal). The Lab keeps sessions
# for less than this: see DEFAULT_SESSION_REUSE_SECONDS in app.py.
SESSION_IDLE_TIMEOUT_MINUTES = 30
WEB_SEARCH_DOMAIN_PATTERN = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)
MAX_WEB_SEARCH_ALLOWED_DOMAINS = 20


def agent_kind_of(document):
    if "agent_kind" not in document:
        return "hosted"
    kind = document["agent_kind"]
    if not isinstance(kind, str) or kind not in AGENT_KINDS:
        raise PublicationError("invalid_runtime_settings")
    return kind


def web_search_settings(document):
    """Validate optional public Web Search settings for isolated Prompt Agents (never with private tools)."""
    enabled = document.get("web_search_enabled", False)
    if type(enabled) is not bool:
        raise PublicationError("invalid_runtime_settings")
    raw_domains = document.get("web_search_allowed_domains")
    domains = []
    if raw_domains is not None:
        if not isinstance(raw_domains, (list, tuple)):
            raise PublicationError("invalid_runtime_settings")
        seen = set()
        for entry in raw_domains:
            if not isinstance(entry, str):
                raise PublicationError("invalid_runtime_settings")
            domain = entry.strip().lower().rstrip(".")
            if not domain or len(domain) > 253 or not WEB_SEARCH_DOMAIN_PATTERN.fullmatch(domain):
                raise PublicationError("invalid_runtime_settings")
            if domain not in seen:
                seen.add(domain)
                domains.append(domain)
        if len(domains) > MAX_WEB_SEARCH_ALLOWED_DOMAINS:
            raise PublicationError("invalid_runtime_settings")
    if domains and not enabled:
        raise PublicationError("invalid_runtime_settings")
    if enabled:
        if agent_kind_of(document) != "prompt":
            raise PublicationError("invalid_runtime_settings")
        if document.get("tools"):
            raise PublicationError("invalid_runtime_settings")
    return enabled, tuple(domains)


def ownership(document):
    metadata = {
        "workbench_creation_id": document["id"],
        "workbench_template_id": document["template_id"],
        "workbench_setup_hash": document["setup_hash"],
        "workbench_runtime_hash": document["runtime_hash"],
    }
    if "include_encrypted_reasoning" in document:
        metadata["workbench_encrypted_reasoning"] = str(encrypted_reasoning_requested(document)).lower()
    if "agent_kind" in document:
        metadata["workbench_agent_kind"] = agent_kind_of(document)
    if "web_search_enabled" in document or "web_search_allowed_domains" in document:
        enabled, _ = web_search_settings(document)
        metadata["workbench_web_search"] = str(enabled).lower()
    return metadata


class FoundryPublisher:
    def __init__(self, endpoint, *, poll_seconds=5, client_factory=None):
        self.endpoint = endpoint
        self.poll_seconds, self.client_factory = poll_seconds, client_factory

    @asynccontextmanager
    async def client(self):
        if self.client_factory is not None:
            async with self.client_factory() as client:
                yield client
            return
        from azure.ai.projects.aio import AIProjectClient
        from azure.identity.aio import ManagedIdentityCredential

        async with ManagedIdentityCredential(client_id=os.getenv("AZURE_CLIENT_ID")) as credential:
            async with AIProjectClient(
                endpoint=self.endpoint, credential=credential, allow_preview=True,
                retry_total=0, connection_timeout=10, read_timeout=60,
            ) as client:
                yield client

    def verify_version(self, document, version):
        if (version.name != document["runtime_name"]
                or not isinstance(version.metadata, dict)
                or any(version.metadata.get(key) != value for key, value in ownership(document).items())
                or (document["version"] is not None and str(version.version) != document["version"])):
            raise PublicationError("resource_changed")

    async def only_owned_version(self, client, document):
        versions = []
        async for version in client.agents.list_versions(
            agent_name=document["runtime_name"], include_drafts=True, limit=2,
        ):
            versions.append(version)
            if len(versions) > 1:
                raise PublicationError("resource_changed")
        if not versions:
            raise PublicationError("publication_unconfirmed")
        self.verify_version(document, versions[0])
        return versions[0]

    @staticmethod
    def route_matches(endpoint, version):
        selector = getattr(endpoint, "version_selector", None)
        rules = getattr(selector, "version_selection_rules", None)
        protocols = getattr(endpoint, "protocol_configuration", None)
        return (
            getattr(protocols, "responses", None) is not None
            and isinstance(rules, list) and len(rules) == 1
            and str(rules[0].agent_version) == version
            and type(rules[0].traffic_percentage) in (int, float)
            and rules[0].traffic_percentage == 100
        )

    @staticmethod
    def default_route(endpoint):
        selector = getattr(endpoint, "version_selector", None)
        rules = getattr(selector, "version_selection_rules", None)
        return (
            isinstance(rules, list) and len(rules) == 1
            and getattr(rules[0], "agent_version", None) == "@latest"
            and getattr(rules[0], "traffic_percentage", None) == 100
        )

    async def finish(self, client, document, progress):
        from azure.ai.projects.models import (
            AgentEndpointConfig, FixedRatioVersionSelectionRule, ProtocolConfiguration,
            ResponsesProtocolConfiguration, VersionSelector,
        )

        version = await self.only_owned_version(client, document)
        identifier = str(version.version)
        await progress("provisioning", version=identifier)
        while True:
            details = await client.agents.get_version(
                agent_name=document["runtime_name"], agent_version=identifier,
            )
            self.verify_version(document, details)
            if getattr(details, "draft", False):
                raise PublicationError("runtime_failed")
            if details.status == "active":
                break
            if details.status not in (None, "creating"):
                raise PublicationError("runtime_failed", service_error_code(details))
            await asyncio.sleep(self.poll_seconds)

        await self.only_owned_version(client, document)
        existing = await client.agents.get(agent_name=document["runtime_name"])
        selector = getattr(existing.agent_endpoint, "version_selector", None)
        rules = getattr(selector, "version_selection_rules", None)
        if (rules not in (None, [])
                and not self.default_route(existing.agent_endpoint)
                and not self.route_matches(existing.agent_endpoint, identifier)):
            raise PublicationError("resource_changed")
        await progress("routing")
        protocols = deepcopy(getattr(existing.agent_endpoint, "protocol_configuration", None))
        if protocols is None:
            protocols = ProtocolConfiguration()
        protocols.responses = ResponsesProtocolConfiguration()
        configuration = AgentEndpointConfig(
            version_selector=VersionSelector(version_selection_rules=[
                FixedRatioVersionSelectionRule(agent_version=identifier, traffic_percentage=100),
            ]),
            protocol_configuration=protocols,
        )
        authorization = getattr(existing.agent_endpoint, "authorization_schemes", None)
        if authorization is not None:
            configuration.authorization_schemes = deepcopy(authorization)
        await client.agents.update_details(
            agent_name=document["runtime_name"],
            agent_endpoint=configuration,
        )
        endpoint = (await client.agents.get(agent_name=document["runtime_name"])).agent_endpoint
        details = await client.agents.get_version(
            agent_name=document["runtime_name"], agent_version=identifier,
        )
        self.verify_version(document, details)
        if (details.status != "active" or getattr(details, "draft", False)
                or not self.route_matches(endpoint, identifier)):
            raise PublicationError("publication_unconfirmed")
        await progress("ready", status="ready", error=None)

    async def create(self, document, progress):
        from azure.ai.projects.models import (
            CodeConfiguration, CodeDependencyResolution, HostedAgentDefinition,
            PromptAgentDefinition, ProtocolVersionRecord, SessionConfiguration, WebSearchTool, WebSearchToolFilters,
        )

        kind = agent_kind_of(document)
        include_encrypted_reasoning = encrypted_reasoning_requested(document)
        web_search_enabled, web_search_domains = web_search_settings(document)
        package = digest = None
        if kind == "hosted":
            package, digest = runtime_package()
            if digest != document["runtime_hash"]:
                raise PublicationError("runtime_changed")
        async with self.client() as client:
            try:
                await client.agents.get(agent_name=document["runtime_name"])
            except ResourceNotFoundError:
                pass
            else:
                raise PublicationError("resource_changed")
            try:
                deployment = await client.deployments.get(name=document["model"])
            except ResourceNotFoundError as problem:
                raise PublicationError("model_unavailable") from problem
            routed = deployment_is_router(deployment)

            if kind == "prompt":
                await progress("publishing", publication_started=True)
                prompt_kwargs = {
                    "model": document["model"],
                    "instructions": demo_policy(document["template_id"]) + document["instructions"],
                }
                if web_search_enabled:
                    tool_kwargs = {"external_web_access": True, "search_context_size": "medium"}
                    if web_search_domains:
                        tool_kwargs["filters"] = WebSearchToolFilters(
                            allowed_domains=list(web_search_domains),
                        )
                    prompt_kwargs["tools"] = [WebSearchTool(**tool_kwargs)]
                created = await client.agents.create_version(
                    agent_name=document["runtime_name"],
                    description="Lab prompt agent: " + document["template_id"],
                    metadata=ownership(document),
                    definition=PromptAgentDefinition(**prompt_kwargs),
                )
            else:
                await progress("uploading", publication_started=True)
                with CodeArchive(package) as code:
                    created = await client.agents.create_version_from_code(
                        agent_name=document["runtime_name"],
                        description="Lab demonstration with sample data: " + document["template_id"],
                        metadata=ownership(document),
                        definition=HostedAgentDefinition(
                            cpu="0.5", memory="1Gi",
                            code_configuration=CodeConfiguration(
                                runtime="python_3_14", entry_point=["python", "main.py"],
                                dependency_resolution=CodeDependencyResolution.REMOTE_BUILD,
                            ),
                            environment_variables={
                                "FOUNDRY_PROJECT_ENDPOINT": self.endpoint,
                                "FOUNDRY_MODEL_NAME": document["model"],
                                # The runtime asks a router for one tool call per step (#985, #991).
                                "FOUNDRY_MODEL_IS_ROUTER": str(routed).lower(),
                                "AGENT_NAME": document["runtime_name"],
                                "AGENT_INSTRUCTIONS": document["instructions"],
                                "AGENT_STORE_RESPONSES": "false",
                                "AGENT_INCLUDE_ENCRYPTED_REASONING": str(include_encrypted_reasoning).lower(),
                                "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "false",
                                "ENABLE_SENSITIVE_DATA": "false",
                                "AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED": "false",
                                "APPLICATIONINSIGHTS_AUTH_MODE": "entra",
                                "APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL": "true",
                                "DEMO_TEMPLATE_ID": document["template_id"],
                            },
                            protocol_versions=[ProtocolVersionRecord(protocol="responses", version="2.0.0")],
                            session_configuration=SessionConfiguration(
                                idle_timeout_seconds=timedelta(minutes=SESSION_IDLE_TIMEOUT_MINUTES),
                            ),
                        ),
                        code=code, code_zip_sha256=digest,
                    )
            self.verify_version(document, created)
            await progress("provisioning", version=str(created.version))
            await self.finish(client, document, progress)

    async def resume(self, document, progress):
        if not document["publication_started"]:
            await self.create(document, progress)
            return
        async with self.client() as client:
            try:
                await self.finish(client, document, progress)
            except ResourceNotFoundError as problem:
                raise PublicationError("publication_unconfirmed") from problem

    async def delete(self, document, progress):
        if not document["publication_started"]:
            await progress("deleted", status="deleted", error=None)
            return
        async with self.client() as client:
            try:
                await client.agents.get(agent_name=document["runtime_name"])
            except ResourceNotFoundError as problem:
                if document["version"] is None:
                    raise PublicationError("deletion_unconfirmed") from problem
                await progress("deleted", status="deleted", error=None)
                return
            version = await self.only_owned_version(client, document)
            await progress("deleting", version=str(version.version))
            await client.agents.delete(agent_name=document["runtime_name"], force=True)
            while True:
                try:
                    await client.agents.get(agent_name=document["runtime_name"])
                except ResourceNotFoundError:
                    await progress("deleted", status="deleted", error=None)
                    return
                await asyncio.sleep(self.poll_seconds)
