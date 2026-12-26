import asyncio

from azure.core.exceptions import AzureError
from azure.cosmos.exceptions import CosmosHttpResponseError
from fastapi import Request
from pydantic import BaseModel, ConfigDict, ValidationError

from agent_creation import CREATED_ID
from history import SHARED_WORKSPACE
from intent_router import auto_route_config
from request_guard import RateGate, RequestRejected, api_error, read_json_body, record_request_failure, request_allowed


class AvailabilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool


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

    async def registry(self, enabled=None):
        if self.settings.mode == "preview":
            return self.configured
        if enabled is None:
            document = await self.document()
            enabled = set(document["enabled"]) if document is not None else set()
        registry = {agent_id: agent for agent_id, agent in self.configured.items() if agent_id in enabled}
        if any(CREATED_ID.fullmatch(agent_id) for agent_id in enabled):
            registry.update({
                document["id"]: self.created.runtime_agent(document)
                for document in await self.created.records()
                if document["id"] in enabled and document["status"] == "ready"
            })
        return registry

    async def snapshot(self, request):
        try:
            async with asyncio.timeout(5):
                return await self.registry()
        except (AzureError, TimeoutError, ValueError) as problem:
            record_request_failure(request, problem, "cosmos")
            return None

    def capability(self, request, registry):
        caps = self.created.capabilities(request)
        available = self.created.storage_enabled and registry is not None
        return {
            "enabled_agent_ids": list(registry) if registry is not None else [],
            "storage_available": available,
            "can_manage": available and caps["management_enabled"]
            and (caps["can_manage_agents"] or caps["requires_operator_key"]),
            "requires_operator_key": caps["requires_operator_key"],
        }

    async def update(self, request: Request, agent_id: str):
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
            async with self.write_gate.slots, asyncio.timeout(5):
                current = await self.document()
                enabled = set(current["enabled"]) if current is not None else set()
                if agent_id not in self.configured and (
                        not CREATED_ID.fullmatch(agent_id) or await self.created.resolve_agent(agent_id) is None):
                    return api_error(request, 404, "agent_not_found")
                if update.enabled:
                    enabled.add(agent_id)
                else:
                    enabled.discard(agent_id)
                registry = await self.registry(enabled)
                if update.enabled and agent_id not in registry:
                    return api_error(request, 404, "agent_not_found")
                # Keep previously opted-in hidden built-ins, but discard deleted publications.
                enabled = {item for item in enabled if item in registry or not CREATED_ID.fullmatch(item)}
                if current is None or enabled != set(current["enabled"]):
                    document = {
                        "id": self.identifier, "workspace": SHARED_WORKSPACE, "ttl": -1,
                        "kind": "agent-availability", "project": self.created.project, "enabled": sorted(enabled),
                    }
                    if current is None:
                        await self.created.store.create(document)
                    else:
                        await self.created.store.replace(document, current["_etag"])
        except (AzureError, TimeoutError, ValueError) as problem:
            if isinstance(problem, CosmosHttpResponseError) and problem.status_code in {409, 412}:
                return api_error(request, 409, "availability_conflict")
            record_request_failure(request, problem, "cosmos")
            return api_error(request, 503, "availability_unavailable")
        return {"agent_availability": self.capability(request, registry), "auto_route": auto_route_config(registry)}
