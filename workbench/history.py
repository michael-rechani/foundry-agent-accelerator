import asyncio
import os
from copy import deepcopy
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlparse
from uuid import uuid4

from azure.core import MatchConditions
from azure.cosmos.aio import CosmosClient
from azure.cosmos.exceptions import CosmosHttpResponseError
from azure.identity.aio import ManagedIdentityCredential
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from entra_auth import SHARED_WORKSPACE, document_owned_by, owner_workspace
from foundry_reference import LINKED_ID
from intent_router import AUTO_AGENT_ID, MAX_MULTI_SPECIALISTS
from library_preview import DESIGNER_ID, MAX_TOOL_ROUNDS, preview_agent
from library_rules import DEPLOYMENT_NAME, REPORTED_MODEL_NAME
from request_guard import MAX_CONVERSATION_BYTES, RateGate, RequestRejected, api_error, cosmos_failure, read_json_body, record_request_failure, request_allowed


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Receipt(StrictModel):
    tool: str = Field(max_length=128)
    call_id: str | None = Field(max_length=256)
    verified: bool
    agent: str | None = Field(max_length=128)
    output: str | None = Field(max_length=100000)


class Usage(StrictModel):
    input_tokens: int | None = Field(ge=0)
    output_tokens: int | None = Field(ge=0)
    total_tokens: int | None = Field(ge=0)
    cached_tokens: int | None = Field(ge=0)
    reasoning_tokens: int | None = Field(ge=0)


class ModelCall(StrictModel):
    reported_model: str | None = Field(max_length=128)
    model_status: Literal["reported", "not_reported", "invalid"]
    usage: Usage | None

    @field_validator("reported_model")
    @classmethod
    def valid_reported_model(cls, value):
        if value is not None and not REPORTED_MODEL_NAME.fullmatch(value):
            raise ValueError("Invalid reported model name")
        return value

    @model_validator(mode="after")
    def consistent_model_status(self):
        if (self.model_status == "reported") != (self.reported_model is not None):
            raise ValueError("Reported model and its status must agree")
        return self


class ModelObservation(StrictModel):
    deployment: str = Field(max_length=128)
    calls: list[ModelCall] = Field(min_length=1, max_length=MAX_TOOL_ROUNDS + 1)

    @field_validator("deployment")
    @classmethod
    def valid_deployment(cls, value):
        if not DEPLOYMENT_NAME.fullmatch(value):
            raise ValueError("Invalid model deployment name")
        return value


MAX_SPECIALIST_LABEL = 128
MAX_ROUTING_LABEL = MAX_MULTI_SPECIALISTS * MAX_SPECIALIST_LABEL + (MAX_MULTI_SPECIALISTS - 1) * len(" + ")


class Routing(StrictModel):
    mode: Literal["auto"] = "auto"
    action: Literal["direct", "multi", "clarify", "fallback"] | None = None
    target_agent_id: str = Field(min_length=1, max_length=64)
    target_label: str = Field(min_length=1, max_length=MAX_ROUTING_LABEL)
    target_agent_ids: list[str] | None = Field(default=None, min_length=2, max_length=MAX_MULTI_SPECIALISTS)
    target_labels: list[str] | None = Field(default=None, min_length=2, max_length=MAX_MULTI_SPECIALISTS)
    fallback: bool
    triage_ms: int = Field(ge=0)


class SpecialistTiming(StrictModel):
    id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=MAX_SPECIALIST_LABEL)
    elapsed_ms: int = Field(ge=0)
    status: Literal["completed", "failed", "incomplete"]


class TurnTimings(StrictModel):
    total_ms: int = Field(ge=0)
    triage_ms: int | None = Field(default=None, ge=0)
    specialist_ms: int | None = Field(default=None, ge=0)
    specialists: list[SpecialistTiming] | None = Field(default=None, min_length=1, max_length=MAX_MULTI_SPECIALISTS)


class Source(StrictModel):
    kind: Literal["knowledge", "web", "tool"]
    title: str = Field(min_length=1, max_length=240)
    source_id: str | None = Field(default=None, max_length=64)
    domain: str | None = Field(default=None, max_length=256)
    classification: Literal["Internal", "Restricted"] | None = None
    index_name: str | None = Field(default=None, max_length=128)
    effective_date: str | None = Field(default=None, max_length=32)
    url: str | None = Field(default=None, max_length=2048)
    tool: str | None = Field(default=None, max_length=128)
    agent: str | None = Field(default=None, max_length=128)
    excerpt: str | None = Field(default=None, max_length=400)

    @field_validator("url")
    @classmethod
    def valid_http_url(cls, value):
        if value is None:
            return value
        parsed = urlparse(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Source URL must use http:// or https://")
        return value


class Result(StrictModel):
    request_id: str = Field(min_length=1, max_length=128)
    status: Literal["completed"] = "completed"
    agent: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=100000)
    receipts: list[Receipt] = Field(max_length=32)
    sources: list[Source] | None = Field(default=None, max_length=32)
    elapsed_ms: int = Field(ge=0)
    usage: Usage | None = None
    model_observation: ModelObservation | None = None
    routing: Routing | None = None
    timings: TurnTimings | None = None


class Rating(StrictModel):
    value: Literal["up", "down"]
    reason: str | None = Field(default=None, min_length=1, max_length=200)


class Turn(StrictModel):
    question: str = Field(min_length=1, max_length=60000)
    result: Result
    rating: Rating | None = None

    @field_validator("question")
    @classmethod
    def question_has_text(cls, value):
        if not value.strip():
            raise ValueError("Question must not be blank")
        return value


class Conversation(StrictModel):
    agent_id: str = Field(min_length=1, max_length=64)
    turns: list[Turn] = Field(min_length=1, max_length=11)


# Selects exactly what AgentCreations.owned, public, and catalog_agent read; those rows are never written back.
CREATED_AGENTS_QUERY = (
    "SELECT c.id, c.kind, c.project, c.name, c.template_id, c.instructions, c.runtime_name, c.version, c.status, "
    "c.stage, c.created_at, c.updated_at, c._etag, c.error, c.events, c.operation, c.model, c.runtime_hash, "
    "c.model_profile, c.include_encrypted_reasoning, c.agent_kind, c.created_by, c.template FROM c "
    "WHERE c.kind = 'created-agent' AND c.project = @project ORDER BY c.updated_at DESC"
)


class CosmosHistory:
    def __init__(self, endpoint):
        self.credential = ManagedIdentityCredential(client_id=os.getenv("AZURE_CLIENT_ID"))
        self.client = CosmosClient(endpoint, credential=self.credential, connection_timeout=10, timeout=15, retry_total=2)
        self.container = self.client.get_database_client("workbench").get_container_client("conversations")

    async def close(self):
        await self.client.close()
        await self.credential.close()

    async def check(self):
        await self.list([], None)

    async def list(self, agents, cursor, *, owner_id=None):
        parameters = [{"name": "@agents", "value": list(agents)}]
        if owner_id is None:
            partition_key = SHARED_WORKSPACE
            statement = (
                "SELECT c.id, c.title, c.agent_id, c.updated_at FROM c "
                "WHERE NOT IS_DEFINED(c.kind) AND ARRAY_CONTAINS(@agents, c.agent_id) "
                "ORDER BY c.updated_at DESC"
            )
        else:
            normalized = owner_id.strip().lower()
            partition_key = owner_workspace(normalized)
            parameters.append({"name": "@owner_id", "value": normalized})
            statement = (
                "SELECT c.id, c.title, c.agent_id, c.updated_at FROM c "
                "WHERE NOT IS_DEFINED(c.kind) AND ARRAY_CONTAINS(@agents, c.agent_id) "
                "AND c.owner_id = @owner_id ORDER BY c.updated_at DESC"
            )
        query = self.container.query_items(
            query=statement, parameters=parameters, partition_key=partition_key, max_item_count=20)
        pages = query.by_page(continuation_token=cursor)
        page = await anext(pages, None)
        items = [item async for item in page] if page is not None else []
        return {"items": items, "cursor": pages.continuation_token}

    async def list_created_agents(self, project):
        items = self.container.query_items(
            query=CREATED_AGENTS_QUERY, parameters=[{"name": "@project", "value": project}],
            partition_key=SHARED_WORKSPACE, max_item_count=20)
        return [item async for item in items]

    async def get(self, identifier, *, partition_key=SHARED_WORKSPACE):
        return await self.container.read_item(identifier, partition_key=partition_key)

    async def create(self, document):
        return await self.container.create_item(document)

    async def replace(self, document, etag):
        return await self.container.replace_item(document["id"], document, etag=etag, match_condition=MatchConditions.IfNotModified)

    async def delete(self, identifier, etag, *, partition_key=SHARED_WORKSPACE):
        await self.container.delete_item(identifier, partition_key=partition_key, etag=etag, match_condition=MatchConditions.IfNotModified)


def unverified_turns(turns):
    result = deepcopy(turns)
    for turn in result:
        for receipt in turn["result"]["receipts"]:
            receipt["verified"] = False
    return result


def history_error(request, status, code):
    return api_error(request, status, code)


# Retired prebuilt agent IDs mapped to their visible replacement so existing Cosmos records stay
# readable/deletable when the replacement is in the visible catalog without leaking across restricted scopes.
RETIRED_AGENT_REPLACEMENTS = {"field-ops-copilot": "purchasing-order-assistant"}


class ConversationHistory:
    """Explicitly saved chat conversations under /api/conversations (owner-scoped when Entra sign-in is enabled)."""

    def __init__(self, settings, registry, store, created_agents=None, availability=None):
        self.settings, self.registry, self.store, self.created_agents = settings, registry, store, created_agents
        self.availability = availability
        self.gate = RateGate(60, 4)
        self.router = APIRouter()
        self.router.add_api_route("/api/conversations", self.conversations, methods=["GET", "POST"])
        self.router.add_api_route("/api/conversations/{identifier}", self.conversations, methods=["GET", "PUT", "DELETE"])

    @property
    def entra_enabled(self):
        return self.settings.mode == "private" and self.settings.entra_auth.enabled

    def _visible_retired_ids(self):
        return [
            retired_id
            for retired_id, replacement_id in sorted(RETIRED_AGENT_REPLACEMENTS.items())
            if replacement_id in self.registry
        ]

    async def resolve(self, identifier, *, allow_retired=False):
        if identifier in self.registry:
            return self.registry[identifier]
        if identifier == AUTO_AGENT_ID:
            return {"id": AUTO_AGENT_ID, "auto": True}
        if identifier == DESIGNER_ID and self.settings.library_preview_enabled:
            return preview_agent(identifier)
        if self.availability and LINKED_ID.fullmatch(identifier):
            return (await self.availability.history_agents()).get(identifier)
        if allow_retired and identifier in RETIRED_AGENT_REPLACEMENTS and RETIRED_AGENT_REPLACEMENTS[identifier] in self.registry:
            return {"id": identifier, "retired": True}
        return await self.created_agents.resolve_agent(identifier) if self.created_agents is not None else None

    async def conversations(self, request: Request, identifier: str | None = None):
        # Checked before taking a rate slot so forged or cross-site requests cannot use up the shared budget.
        if not request_allowed(request, self.settings.origins):
            return history_error(request, 403, "request_not_allowed")
        if not self.gate.try_admit():
            return api_error(request, 429, "history_busy", retry_after=60)
        async with self.gate.slots:
            try:
                async with asyncio.timeout(35):
                    return await self.execute(request, identifier)
            except TimeoutError as problem:
                record_request_failure(request, problem, "cosmos")
                return api_error(request, 504, "history_timeout")

    async def execute(self, request: Request, identifier: str | None):
        if self.store is None:
            return history_error(request, 503, "history_disabled")
        principal = None
        if self.entra_enabled:
            principal = self.settings.entra_auth.authenticated_principal(request)
            if principal is None:
                return history_error(request, 403, "entra_signin_required")
        if identifier is not None and (len(identifier) != 36 or any(char not in "0123456789abcdef-" for char in identifier)):
            return history_error(request, 400, "invalid_conversation")
        try:
            return await self.dispatch(request, identifier, principal)
        except ValidationError:
            return history_error(request, 400, "invalid_conversation")
        except CosmosHttpResponseError as problem:
            return cosmos_failure(request, problem, missing="conversation_not_found", changed="conversation_changed", unavailable="history_unavailable")
        except TimeoutError:
            raise
        except Exception as problem:
            record_request_failure(request, problem, "cosmos")
            return history_error(request, 503, "history_unavailable")

    async def dispatch(self, request, identifier, principal):
        if request.method == "GET" and identifier is None:
            return await self.list_conversations(request, principal)
        if identifier is not None:
            existing = (
                await self.store.get(identifier, partition_key=owner_workspace(principal.principal_id))
                if principal is not None
                else await self.store.get(identifier)
            )
            if (
                not isinstance(existing, dict)
                or existing.get("kind") is not None
                or (principal is not None and not document_owned_by(existing, principal.principal_id))
                or (principal is None and existing.get("workspace", SHARED_WORKSPACE) != SHARED_WORKSPACE)
                or not await self.resolve(existing["agent_id"], allow_retired=request.method in {"GET", "DELETE"})
            ):
                return history_error(request, 404, "conversation_not_found")
        else:
            existing = None
        if request.method == "GET":
            document = {key: existing[key] for key in ("id", "title", "agent_id", "turns", "updated_at", "_etag")}
            document["turns"] = unverified_turns(document["turns"])
            return document
        if existing and request.headers.get("if-match") != existing["_etag"]:
            return history_error(request, 409, "conversation_changed")
        if request.method == "DELETE":
            if principal is not None:
                await self.store.delete(identifier, existing["_etag"], partition_key=owner_workspace(principal.principal_id))
            else:
                await self.store.delete(identifier, existing["_etag"])
            return {"deleted": True}
        return await self.save_conversation(request, identifier, existing, principal)

    async def list_conversations(self, request, principal):
        cursor = request.query_params.get("cursor")
        if cursor and len(cursor) > 8192:
            return history_error(request, 400, "invalid_cursor")
        identifiers = [*self.registry, AUTO_AGENT_ID]
        if self.settings.library_preview_enabled:
            identifiers.append(DESIGNER_ID)
        if self.created_agents is not None:
            identifiers.extend(await self.created_agents.ready_ids())
        if self.availability:
            identifiers.extend(await self.availability.history_agents())
        for retired_id in self._visible_retired_ids():
            if retired_id not in identifiers:
                identifiers.append(retired_id)
        if principal is not None:
            return await self.store.list(identifiers, cursor, owner_id=principal.principal_id)
        return await self.store.list(identifiers, cursor)

    def _valid_auto_turn(self, turn, catalog):
        routing = turn.result.routing
        if routing is not None and routing.action == "clarify":
            return turn.result.agent == AUTO_AGENT_ID and routing.target_agent_id == AUTO_AGENT_ID
        if routing is not None and routing.action == "multi":
            ids = routing.target_agent_ids or []
            return (
                turn.result.agent == AUTO_AGENT_ID
                and len(ids) >= 2
                and len(set(ids)) == len(ids)
                and all(agent_id in catalog for agent_id in ids)
                and routing.target_agent_id == ids[0]
            )
        if routing is not None:
            return catalog.get(routing.target_agent_id) == turn.result.agent
        return turn.result.agent in catalog.values()

    async def save_conversation(self, request, identifier, existing, principal):
        try:
            body = await read_json_body(request, MAX_CONVERSATION_BYTES, too_large="conversation_too_large")
        except RequestRejected as problem:
            return history_error(request, problem.status, problem.code)
        conversation = Conversation.model_validate_json(body)
        agent = await self.resolve(conversation.agent_id)
        if agent is None:
            return history_error(request, 400, "invalid_conversation")
        if agent.get("auto"):
            # History can still be saved after an operator disables a target; this path does not execute it.
            catalog = {identifier: item["agent"] for identifier, item in self.registry.items()}
            if self.created_agents is not None:
                catalog.update({
                    document["id"]: document["runtime_name"]
                    for document in await self.created_agents.records()
                    if document["status"] == "ready"
                })
            if self.availability:
                catalog.update({key: item["agent"] for key, item in (await self.availability.history_agents()).items()})
            if any(
                not self._valid_auto_turn(turn, catalog)
                for turn in conversation.turns
            ):
                return history_error(request, 400, "invalid_conversation")
        elif any(
            turn.result.agent != agent["agent"]
            or turn.result.routing is not None
            for turn in conversation.turns
        ):
            return history_error(request, 400, "invalid_conversation")
        if existing and existing["agent_id"] != conversation.agent_id:
            return history_error(request, 400, "invalid_conversation")
        ownership = (
            {
                "workspace": owner_workspace(principal.principal_id),
                "owner_id": principal.principal_id,
                "created_by": principal.created_by_record(),
            }
            if principal is not None
            else {"workspace": SHARED_WORKSPACE}
        )
        document = {**conversation.model_dump(), "id": identifier or str(uuid4()), **ownership,
                    "title": conversation.turns[0].question.strip()[:80],
                    "updated_at": datetime.now(timezone.utc).isoformat(), "ttl": 2592000}
        document["turns"] = unverified_turns(document["turns"])
        for turn in document["turns"]:
            if turn["result"]["model_observation"] is None:
                del turn["result"]["model_observation"]
            if turn["result"]["routing"] is None:
                del turn["result"]["routing"]
            timings = turn["result"].pop("timings")
            if timings is not None:
                turn["result"]["timings"] = {key: value for key, value in timings.items() if value is not None}
            rating = turn.pop("rating")
            if rating is not None:
                turn["rating"] = {key: value for key, value in rating.items() if value is not None}
        saved = await self.store.replace(document, existing["_etag"]) if existing else await self.store.create(document)
        return {"id": saved["id"], "_etag": saved["_etag"], "updated_at": saved["updated_at"]}


def history_router(settings, registry, store, created_agents=None, availability=None):
    return ConversationHistory(settings, registry, store, created_agents, availability).router
