import asyncio
from typing import Literal

from azure.core.exceptions import AzureError
from azure.cosmos.exceptions import CosmosHttpResponseError
from fastapi import Request
from pydantic import Field, ValidationError, field_validator

from agent_creation import CREATED_ID
from experiments_api import EvaluationReportsUnavailable
from foundry_reference import FOUNDRY_AGENT_ID, LINKED_ID, FoundryDiscoveryError, linked_id, released_version
from history import SHARED_WORKSPACE, StrictModel
from intent_router import auto_route_config, has_delegates
from library_rules import DEPLOYMENT_NAME
from request_guard import RateGate, RequestRejected, api_error, read_json_body, record_request_failure, request_allowed


class AvailabilityInput(StrictModel):
    enabled: bool
    run_id: str | None = Field(default=None, min_length=1, max_length=40)
    include_in_auto_route: bool | None = None


class FoundryLink(StrictModel):
    """Only server-derived metadata, never a copy of the agent, its instructions or its tool bindings."""

    target: str = Field(pattern=FOUNDRY_AGENT_ID)
    kind: Literal["prompt", "hosted"]
    deployment: str
    run_id: str = Field(min_length=1, max_length=40)
    can_auto_route: bool
    include_in_auto_route: bool = False

    @field_validator("deployment")
    @classmethod
    def valid_deployment(cls, value):
        if not DEPLOYMENT_NAME.fullmatch(value):
            raise ValueError("Invalid model deployment")
        return value

    @property
    def label(self):
        return self.target.removeprefix("foundry:").replace("@", " v")

    def agent(self, identifier):
        return {
            "id": identifier, "label": self.label, "agent": self.target.removeprefix("foundry:"),
            "agent_kind": self.kind, "foundry_target": self.target, "category": "Linked from Foundry",
            "description": "Linked from Foundry. This version uses its own instructions and tools, which can take real actions.",
            "tools": {}, "prompts": [], "can_auto_route": self.can_auto_route,
            "include_in_auto_route": self.include_in_auto_route,
        }


class AgentAvailability:
    """Project-scoped Lab chat settings, kept apart from Foundry deployments and saved chats."""

    def __init__(self, settings, configured, created):
        self.settings, self.configured, self.created = settings, configured, created
        self.identifier = f"agent-availability-{created.project}"
        self.write_gate = RateGate(per_minute=60, concurrent=4)

    async def document(self):
        if not self.created.storage_enabled:
            return None
        try:
            document = await self.created.store.get(self.identifier)
        except CosmosHttpResponseError as problem:
            if problem.status_code == 404:
                return None
            raise
        if (document.get("kind") != "agent-availability"
                or document.get("project") != self.created.project
                or not isinstance(document.get("_etag"), str)
                or not isinstance(document.get("enabled"), list)
                or not all(isinstance(agent_id, str) for agent_id in document["enabled"])):
            raise ValueError("Invalid Lab availability record")
        return document

    def links(self, document):
        stored = document.get("links", {}) if document else {}
        if not isinstance(stored, dict):
            raise ValueError("Invalid Foundry Chat links")
        links = {}
        for identifier, raw in stored.items():
            link = FoundryLink.model_validate(raw)
            if (identifier != linked_id(self.created.project, link.target)
                    or (link.include_in_auto_route and (not link.can_auto_route or identifier not in document["enabled"]))):
                raise ValueError("Invalid Foundry Chat link")
            links[identifier] = link
        return links

    async def history_agents(self):
        # Like a disabled built-in, a disabled link keeps its saved conversations readable.
        return {key: link.agent(key) for key, link in self.links(await self.document()).items()}

    async def registry(self, enabled, links):
        registry = {agent_id: agent for agent_id, agent in self.configured.items() if agent_id in enabled}
        if any(CREATED_ID.fullmatch(agent_id) for agent_id in enabled):
            registry.update({
                document["id"]: self.created.runtime_agent(document)
                for document in await self.created.records()
                if document["id"] in enabled and document["status"] == "ready"
            })
        for identifier, link in links.items():
            if identifier in enabled:
                registry[identifier] = {**link.agent(identifier), "model": link.deployment}
        return registry

    async def snapshot(self, request):
        if self.settings.mode == "preview":
            return self.configured, {}
        try:
            async with asyncio.timeout(5):
                document = await self.document()
                links = self.links(document)
                return await self.registry(set(document["enabled"]) if document else set(), links), links
        except (AzureError, TimeoutError, ValueError) as problem:
            record_request_failure(request, problem, "cosmos")
            return None, {}

    def capability(self, request, registry, links):
        caps = self.created.capabilities(request)
        available = self.created.storage_enabled and registry is not None
        return {
            "enabled_agent_ids": list(registry) if registry is not None else [],
            "linked_agents": [link.agent(key) for key, link in links.items()],
            "storage_available": available,
            "can_manage": available and caps["management_enabled"]
            and (caps["can_manage_agents"] or caps["requires_operator_key"]),
            "requires_operator_key": caps["requires_operator_key"],
        }

    async def update_link(self, request, agent_id, update, evaluations, enabled, links):
        link = links.get(agent_id)
        if update.run_id is not None:
            if not update.enabled:
                return api_error(request, 400, "invalid_availability")
            candidate = await evaluations.link_for_run(request, update.run_id)
            if candidate is None or linked_id(self.created.project, candidate.target) != agent_id:
                return api_error(request, 409, "quick_check_required")
            if link:
                # A stale result page must not overwrite another operator's availability or routing choice.
                return api_error(request, 409, "availability_conflict")
            link = candidate
        elif link is None:
            return api_error(request, 404, "agent_not_found")
        elif update.include_in_auto_route is not None and (not update.enabled or agent_id not in enabled):
            return api_error(request, 409, "availability_conflict")

        include = link.include_in_auto_route if update.include_in_auto_route is None else update.include_in_auto_route
        if update.enabled and (update.run_id is not None or agent_id not in enabled
                               or (include and not link.include_in_auto_route)):
            version = await released_version(evaluations.project_gateway(), link.target, fresh=True)
            if (version["kind"] != link.kind or version["model"] != link.deployment or not evaluations.priced(version)):
                return api_error(request, 409, "foundry_version_unavailable")
            name = link.target.removeprefix("foundry:").partition("@")[0]
            if include and (not link.can_auto_route or version.get("delegates")
                            or any(item["agent"] == name and has_delegates(item) for item in self.configured.values())):
                return api_error(request, 409, "not_a_specialist")
        link.include_in_auto_route = update.enabled and include
        links[agent_id] = link
        return None

    async def update(self, request: Request, agent_id: str, evaluations):
        if not request_allowed(request, self.settings.origins):
            return api_error(request, 403, "request_not_allowed")
        if not self.created.storage_enabled:
            return api_error(request, 503, "availability_unavailable")
        if (rejection := self.created.authorize(request, creating=False)) is not None:
            return rejection
        if not self.write_gate.try_admit():
            return api_error(request, 429, "agents_busy", retry_after=60)
        try:
            body = await read_json_body(request, 256)
            update = AvailabilityInput.model_validate_json(body)
        except RequestRejected as problem:
            return api_error(request, problem.status, problem.code)
        except ValidationError:
            return api_error(request, 400, "invalid_availability")
        try:
            async with self.write_gate.slots, asyncio.timeout(15 if LINKED_ID.fullmatch(agent_id) else 5):
                current = await self.document()
                enabled = set(current["enabled"]) if current is not None else set()
                links = self.links(current)
                if LINKED_ID.fullmatch(agent_id):
                    rejection = await self.update_link(request, agent_id, update, evaluations, enabled, links)
                    if rejection is not None:
                        return rejection
                elif update.run_id is not None or update.include_in_auto_route is not None:
                    return api_error(request, 400, "invalid_availability")
                elif agent_id not in self.configured and (
                        not CREATED_ID.fullmatch(agent_id) or await self.created.resolve_agent(agent_id) is None):
                    return api_error(request, 404, "agent_not_found")
                if update.enabled:
                    enabled.add(agent_id)
                else:
                    enabled.discard(agent_id)
                registry = await self.registry(enabled, links)
                if update.enabled and agent_id not in registry:
                    return api_error(request, 404, "agent_not_found")
                # Keep previously opted-in hidden built-ins, but discard deleted publications.
                enabled = {item for item in enabled if item in registry or not CREATED_ID.fullmatch(item)}
                stored_links = {key: link.model_dump() for key, link in links.items()}
                if current is None or enabled != set(current["enabled"]) or stored_links != current.get("links", {}):
                    document = {
                        "id": self.identifier, "workspace": SHARED_WORKSPACE, "ttl": -1,
                        "kind": "agent-availability", "project": self.created.project, "enabled": sorted(enabled),
                        "links": stored_links,
                    }
                    if current is None:
                        await self.created.store.create(document)
                    else:
                        await self.created.store.replace(document, current["_etag"])
        except FoundryDiscoveryError as problem:
            record_request_failure(request, problem, "foundry")
            return api_error(request, 409, "foundry_version_unavailable")
        except (AzureError, TimeoutError, ValueError, EvaluationReportsUnavailable) as problem:
            if isinstance(problem, CosmosHttpResponseError) and problem.status_code in {409, 412}:
                return api_error(request, 409, "availability_conflict")
            record_request_failure(request, problem, "cosmos")
            return api_error(request, 503, "availability_unavailable")
        return {"agent_availability": self.capability(request, registry, links), "auto_route": auto_route_config(registry)}
