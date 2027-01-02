import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

from azure.core.exceptions import HttpResponseError
from azure.cosmos.exceptions import CosmosHttpResponseError
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import Field, ValidationError, field_validator

from agent_publisher import (
    FoundryPublisher, PublicationError, agent_kind_of, encrypted_reasoning_requested, resource_name, runtime_package,
)
from agent_runtime.demo_tools import PROMPT_ONLY_ID
from agent_scorecards import SCORECARDS
from agent_templates import (
    MODEL_PROFILES, TEMPLATES, TemplateRequiredError, catalog_facets, is_available, is_listed, list_templates,
    model_profile, prepare_draft,
)
from entra_auth import sanitize_created_by
from foundry_reference import project_key
from history import StrictModel
from library_rules import DEPLOYMENT_NAME, is_int, is_profile_map
from request_guard import MAX_SETUP_BYTES, RateGate, RequestRejected, api_error, cosmos_failure, read_json_body, record_request_failure, request_allowed


LOGGER = logging.getLogger("uvicorn.error")
UUID_PATTERN = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
CREATED_ID = re.compile(r"created-" + UUID_PATTERN + r"\Z")
PROMPT_ONLY_PROFILE = "extraction"
PROMPT_ONLY_SETUP = {
    "id": PROMPT_ONLY_ID, "label": "Prompt-only",
    "description": "Works from the instructions and sample text you send. No tools or external sources.",
    "input": "Example, non-sensitive text",
    "output": "A response based on your instructions and the text you sent",
    "limits": "Cannot retrieve documents, use tools, or take external actions.",
    "delegation": "A person verifies the response and makes decisions.",
    "sample_input": "Tell me what sample input you need for this task.",
    "tools": [],
}


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def boolean_map_from_env(name):
    try:
        return json.loads(os.getenv(name) or "{}")
    except json.JSONDecodeError as problem:
        raise ValueError(f"{name} must be a JSON object") from problem


def valid_deployment_boolean_map(value):
    return isinstance(value, dict) and all(
        isinstance(name, str) and DEPLOYMENT_NAME.fullmatch(name) and type(enabled) is bool
        for name, enabled in value.items()
    )


@dataclass(frozen=True)
class CreationSettings:
    enabled: bool = False
    model: str = ""
    key_sha256: str = ""
    max_agents: int = 5
    timeout_seconds: int = 600
    models: dict = field(default_factory=dict)
    private_presenter_mode: bool = False
    preview_encrypted_reasoning: dict[str, bool] = field(default_factory=dict)
    hosted_encrypted_reasoning: dict[str, bool] = field(default_factory=dict)

    @classmethod
    def from_env(cls):
        flag = os.getenv("WORKBENCH_AGENT_CREATION_ENABLED", "false")
        if flag not in {"true", "false"}:
            raise ValueError("WORKBENCH_AGENT_CREATION_ENABLED must be true or false")
        presenter = os.getenv("WORKBENCH_PRIVATE_PRESENTER_MODE", "false")
        if presenter not in {"true", "false"}:
            raise ValueError("WORKBENCH_PRIVATE_PRESENTER_MODE must be true or false")
        try:
            models = json.loads(os.getenv("WORKBENCH_AGENT_CREATION_MODELS") or "{}")
        except json.JSONDecodeError as problem:
            raise ValueError("WORKBENCH_AGENT_CREATION_MODELS must be a JSON object") from problem
        return cls(
            enabled=flag == "true",
            model=os.getenv("WORKBENCH_AGENT_CREATION_MODEL", ""),
            models=models,
            key_sha256=os.getenv("WORKBENCH_CREATION_KEY_SHA256", ""),
            max_agents=int(os.getenv("WORKBENCH_MAX_CREATED_AGENTS", "5")),
            timeout_seconds=int(os.getenv("WORKBENCH_PUBLICATION_TIMEOUT_SECONDS", "600")),
            private_presenter_mode=presenter == "true",
            preview_encrypted_reasoning=boolean_map_from_env("WORKBENCH_PREVIEW_ENCRYPTED_REASONING"),
            hosted_encrypted_reasoning=boolean_map_from_env("WORKBENCH_HOSTED_ENCRYPTED_REASONING"),
        )

    def validate(self, mode, *, entra_enabled=False):
        if type(self.enabled) is not bool:
            raise ValueError("Agent creation enablement must be a boolean")
        if type(self.private_presenter_mode) is not bool:
            raise ValueError("Private presenter mode must be a boolean")
        if self.private_presenter_mode and mode != "private":
            raise ValueError("Presenter mode requires a private Lab")
        if not is_int(self.max_agents) or not 1 <= self.max_agents <= 20:
            raise ValueError("Configure between one and twenty created agents")
        if not is_int(self.timeout_seconds) or not 30 <= self.timeout_seconds <= 900:
            raise ValueError("Publication timeout must be between 30 and 900 seconds")
        if self.key_sha256 and not re.fullmatch(r"[a-f0-9]{64}", self.key_sha256):
            raise ValueError("Configure a lowercase SHA-256 operator-key verifier")
        if not is_profile_map(self.models, MODEL_PROFILES):
            raise ValueError("Map only known model profiles to model deployment names")
        for name, mapping in (
            ("WORKBENCH_PREVIEW_ENCRYPTED_REASONING", self.preview_encrypted_reasoning),
            ("WORKBENCH_HOSTED_ENCRYPTED_REASONING", self.hosted_encrypted_reasoning),
        ):
            if not valid_deployment_boolean_map(mapping):
                raise ValueError(f"{name} must map deployment names to booleans")
        if self.enabled and (
            mode != "private"
            or not isinstance(self.model, str) or not DEPLOYMENT_NAME.fullmatch(self.model)
            or (not self.private_presenter_mode and not entra_enabled and not re.fullmatch(r"[a-f0-9]{64}", self.key_sha256))
        ):
            raise ValueError("Creation requires private mode, a model deployment, and an operator-key SHA-256 verifier, Microsoft Entra sign-in, or explicit private presenter mode")

    def model_for(self, profile):
        return self.models.get(profile) or self.model

    def preview_includes_encrypted_reasoning(self, profile, deployment=None):
        selected = deployment or self.model_for(profile)
        return self.preview_encrypted_reasoning.get(selected, profile != "tool_calling")

    def hosted_includes_encrypted_reasoning(self, profile):
        return self.hosted_encrypted_reasoning.get(self.model_for(profile), False)


class DraftInput(StrictModel):
    goal: str = Field(min_length=10, max_length=1200)
    template_id: str | None = Field(default=None, max_length=64)


class CreateInput(StrictModel):
    idempotency_key: str = Field(pattern="^" + UUID_PATTERN + "$")
    template_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    instructions: str = Field(min_length=10, max_length=6000)
    confirm_cost: Literal[True]

    @field_validator("name")
    @classmethod
    def printable_name(cls, value):
        if not value.strip() or not value.isprintable():
            raise ValueError("Agent name must be printable")
        return value.strip()

    @field_validator("confirm_cost", mode="before")
    @classmethod
    def explicit_confirmation(cls, value):
        if value is not True:
            raise ValueError("Explicit cost confirmation is required")
        return value

    @field_validator("instructions")
    @classmethod
    def task_instructions(cls, value):
        if len(value.strip()) < 10 or "\x00" in value:
            raise ValueError("Describe the agent's task")
        return value

    @field_validator("template_id")
    @classmethod
    def known_template(cls, value):
        if value != PROMPT_ONLY_ID and not is_listed(value):
            raise ValueError("Unknown agent template")
        return value


class AgentCreations:
    def __init__(self, settings, store, publisher=None):
        self.settings, self.store = settings, store
        self.config = settings.creation
        self.project = project_key(settings.endpoint)
        self.publisher = publisher or FoundryPublisher(settings.endpoint)
        self.tasks = {}
        self.operation_slot = asyncio.Semaphore(1)
        self.mutation_lock = asyncio.Lock()
        self.read_gate = RateGate(120, 4)
        self.router = APIRouter()
        self.router.add_api_route("/api/agent-templates", self.templates, methods=["GET"])
        self.router.add_api_route("/api/agent-scorecards", self.scorecards, methods=["GET"])
        self.router.add_api_route("/api/agent-drafts", self.draft, methods=["POST"])
        self.router.add_api_route("/api/agents", self.collection, methods=["GET", "POST"])
        self.router.add_api_route("/api/agents/{identifier}", self.detail, methods=["GET", "DELETE"])
        self.router.add_api_route("/api/agents/{identifier}/resume", self.resume, methods=["POST"])

    @property
    def storage_enabled(self):
        return self.settings.mode == "private" and self.store is not None

    @property
    def entra_enabled(self):
        return self.settings.mode == "private" and self.settings.entra_auth.enabled

    @property
    def break_glass_enabled(self):
        return (
            self.entra_enabled
            and self.settings.entra_auth.creation_key_break_glass
            and bool(self.config.key_sha256)
        )

    def _valid_operator_key(self, request):
        if not self.config.key_sha256:
            return False
        key = request.headers.get("x-workbench-creation-key", "")
        return 32 <= len(key) <= 256 and hmac.compare_digest(
            hashlib.sha256(key.encode("utf-8")).hexdigest(), self.config.key_sha256,
        )

    def capabilities(self, request=None):
        presenter = self.settings.mode == "private" and self.config.private_presenter_mode
        entra = self.entra_enabled
        reason = ("local_preview" if self.settings.mode == "preview" else
                  "storage_unavailable" if self.store is None else
                  "not_enabled" if not self.config.enabled else None)
        management_enabled = self.storage_enabled and (presenter or entra or bool(self.config.key_sha256))
        if entra:
            auth_mode = "entra"
            inspection = self.settings.entra_auth.inspect(request)
            authorized = (
                not inspection.malformed
                and self.settings.entra_auth.is_allowed_creator(inspection.principal)
            )
            requires_operator_key = (not authorized) and self.break_glass_enabled
            can_create_agents = reason is None and authorized
            can_manage_agents = management_enabled and authorized
        elif presenter:
            auth_mode = "presenter"
            requires_operator_key = False
            can_create_agents = reason is None
            can_manage_agents = management_enabled
        else:
            auth_mode = "operator_key"
            requires_operator_key = True
            can_create_agents = False
            can_manage_agents = False
        return {
            "enabled": reason is None, "storage_enabled": self.storage_enabled, "reason": reason,
            "management_enabled": management_enabled,
            "requires_operator_key": requires_operator_key,
            "auth_mode": auth_mode,
            "can_create_agents": can_create_agents,
            "can_manage_agents": can_manage_agents,
            "break_glass_enabled": self.break_glass_enabled,
            "max_agents": self.config.max_agents,
            "publication_timeout_seconds": self.config.timeout_seconds,
            "model": self.config.model if self.config.enabled else None,
            "models": {profile: self.config.model_for(profile) for profile in MODEL_PROFILES}
            if self.config.enabled else None,
        }

    def signed_in_user(self, request):
        if not self.entra_enabled:
            return None
        inspection = self.settings.entra_auth.inspect(request)
        if inspection.malformed or inspection.principal is None:
            return None
        caps = self.capabilities(request)
        return {
            **inspection.principal.created_by_record(),
            "can_create_agents": caps["can_create_agents"],
            "can_manage_agents": caps["can_manage_agents"],
            "auth_mode": "entra",
        }

    async def close(self):
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def storage(self, operation):
        async with asyncio.timeout(25):
            return await operation

    def error(self, request, status, code, **extra):
        return api_error(request, status, code, retry_after=60 if status == 429 else None, **extra)

    def admit(self, request):
        if not request_allowed(request, self.settings.origins):
            return self.error(request, 403, "request_not_allowed")
        if not self.read_gate.try_admit():
            return self.error(request, 429, "agents_busy")
        return None

    def authorize(self, request, *, creating):
        capability = "enabled" if creating else "management_enabled"
        if not self.capabilities(request)[capability]:
            return self.error(request, 503, "creation_disabled")
        if self.entra_enabled:
            inspection = self.settings.entra_auth.inspect(request)
            if inspection.malformed:
                return self.error(request, 403, "entra_signin_required")
            if inspection.principal is not None and self.settings.entra_auth.is_allowed_creator(inspection.principal):
                return None
            if self.break_glass_enabled and self._valid_operator_key(request):
                return None
            if inspection.principal is None:
                self.settings.entra_auth.log_rejection(request, inspection)
                return self.error(request, 403, "entra_signin_required")
            return self.error(request, 403, "entra_creator_required")
        if self.settings.mode == "private" and self.config.private_presenter_mode:
            return None
        if not self._valid_operator_key(request):
            return self.error(request, 403, "operator_access_required")
        return None

    async def body(self, request, model):
        body = await read_json_body(request, MAX_SETUP_BYTES, wrong_type=(400, "invalid_setup"))
        return model.model_validate_json(body)

    async def templates(self, request: Request):
        rejection = self.admit(request)
        return rejection if rejection is not None else {
            "schema_version": 1,
            "templates": list_templates(self.settings.unfinished_agents),
            "facets": catalog_facets(self.settings.unfinished_agents),
            "draft_mode": "template",
        }

    async def scorecards(self, request: Request):
        rejection = self.admit(request)
        return rejection if rejection is not None else SCORECARDS

    async def draft(self, request: Request):
        rejection = self.admit(request)
        if rejection is not None:
            return rejection
        try:
            async with self.read_gate.slots:
                data = await self.body(request, DraftInput)
                return prepare_draft(data.goal, data.template_id, self.settings.unfinished_agents)
        except TemplateRequiredError as problem:
            return self.error(request, 400, "template_required", candidates=problem.candidates)
        except (ValidationError, ValueError):
            return self.error(request, 400, "invalid_setup")
        except RequestRejected as problem:
            return self.error(request, problem.status, problem.code)

    def owned(self, document):
        return (
            document.get("kind") in {"created-agent", "deleted-agent"}
            and isinstance(document.get("id"), str) and CREATED_ID.fullmatch(document["id"])
            and document.get("project") == self.project
            and document.get("runtime_name") == resource_name(document["id"])
            and isinstance(document.get("template"), dict)
            and document["template"].get("id") == document.get("template_id")
        )

    def effective_status(self, document):
        if document["status"] in {"creating", "deleting"} and document["id"] not in self.tasks:
            return "interrupted"
        return document["status"]

    def catalog_agent(self, document):
        template = document["template"]
        kind = document.get("agent_kind", "hosted")
        configuration = (
            "This agent uses the saved setup under Made in this Lab, published as a named Foundry hosted version. "
            "Task instructions were chosen before creation; tools and runtime code come from the reviewed "
            "Lab template. A chat message does not edit the deployed setup."
        )
        if kind == "prompt" or document["template_id"] == PROMPT_ONLY_ID:
            configuration = (
                "This shared Foundry Prompt Agent uses the task instructions reviewed before creation "
                "without a hosted container. It has no tools or external sources. A chat message does not edit the deployed setup."
            )
        runtime_tools = {tool["name"]: document["runtime_name"] for tool in template["tools"]}
        if runtime_tools and kind != "prompt":
            runtime_tools["search_policy_guidance"] = document["runtime_name"]
        entry = {
            "id": document["id"], "label": document["name"], "category": "Made in this Lab",
            "description": template["description"], "agent": document["runtime_name"],
            "agent_kind": kind,
            "tools": runtime_tools,
            "prompts": [{"label": "Try the sample", "text": template["sample_input"]}],
            "guidance": {
                "input": template["input"], "output": template["output"],
                "limits": template["limits"], "delegation": template["delegation"],
                "configuration": configuration,
            },
        }
        created_by = sanitize_created_by(document.get("created_by"))
        if created_by is not None:
            entry["created_by"] = created_by
        return entry

    def public(self, document):
        result = {key: deepcopy(document[key]) for key in (
            "id", "name", "template_id", "instructions", "runtime_name", "version", "status", "stage",
            "created_at", "updated_at", "_etag", "error", "events", "operation", "model", "runtime_hash",
        )}
        result["template_label"] = document["template"]["label"]
        result["agent_kind"] = document.get("agent_kind", "hosted")
        result["model_profile"] = deepcopy(document.get("model_profile"))
        result["created_by"] = sanitize_created_by(document.get("created_by"))
        if "include_encrypted_reasoning" in document:
            result["include_encrypted_reasoning"] = encrypted_reasoning_requested(document)
        result["status"] = self.effective_status(document)
        if result["status"] == "interrupted" and document["status"] != "interrupted":
            result.update(stage="interrupted", error="publication_unconfirmed")
        result["agent"] = self.catalog_agent(document) if result["status"] == "ready" else None
        return result

    async def records(self):
        if not self.storage_enabled:
            return []
        documents = await self.storage(self.store.list_created_agents(self.project))
        return [document for document in documents if self.owned(document) and document["status"] != "deleted"]

    async def ready_ids(self):
        return [document["id"] for document in await self.records() if document["status"] == "ready"]

    async def resolve_agent(self, identifier):
        if not CREATED_ID.fullmatch(identifier) or not self.storage_enabled:
            return None
        try:
            document = await self.storage(self.store.get(identifier))
        except CosmosHttpResponseError as problem:
            if problem.status_code == 404:
                return None
            raise
        if not self.owned(document) or document["status"] != "ready":
            return None
        return self.runtime_agent(document)

    def runtime_agent(self, document):
        # The budget needs the deployment and template; catalog_agent is also what the browser sees, so it stays unchanged.
        return {**self.catalog_agent(document), "model": document.get("model"), "template_id": document.get("template_id")}

    async def resume(self, request: Request, identifier: str):
        return await self.handle(request, identifier, resume=True)

    async def collection(self, request: Request):
        return await self.handle(request)

    async def detail(self, request: Request, identifier: str):
        return await self.handle(request, identifier)

    async def handle(self, request, identifier=None, resume=False):
        rejection = self.admit(request)
        if rejection is not None:
            return rejection
        if not self.storage_enabled:
            return self.error(request, 503, "agents_unavailable")
        if identifier and not CREATED_ID.fullmatch(identifier):
            return self.error(request, 404, "agent_not_found")
        if request.method != "GET":
            rejection = self.authorize(request, creating=identifier is None or resume)
            if rejection is not None:
                return rejection
        try:
            async with self.read_gate.slots, asyncio.timeout(35):
                return await self.dispatch(request, identifier, resume)
        except (ValidationError, ValueError):
            return self.error(request, 400, "invalid_setup")
        except RequestRejected as problem:
            return self.error(request, problem.status, problem.code)
        except CosmosHttpResponseError as problem:
            return cosmos_failure(request, problem, missing="agent_not_found", changed="agent_changed", unavailable="agents_unavailable",
                                  conflicts=(409, 412))
        except TimeoutError as problem:
            record_request_failure(request, problem, "cosmos")
            return self.error(request, 504, "agents_timeout")
        except PublicationError as problem:
            record_request_failure(request, problem, "agent_runtime")
            return self.error(request, 503, problem.code)
        except Exception as problem:
            record_request_failure(request, problem, "cosmos")
            return self.error(request, 503, "agents_unavailable")

    async def dispatch(self, request, identifier, resume):
        if request.method == "GET" and identifier is None:
            return {"items": [self.public(document) for document in await self.records()],
                    "limit": self.config.max_agents}
        if request.method == "GET":
            document = await self.storage(self.store.get(identifier))
            if not self.owned(document):
                return self.error(request, 404, "agent_not_found")
            return self.public(document)
        async with self.mutation_lock:
            if identifier is None:
                data = await self.body(request, CreateInput)
                return await self.create(request, data)
            return await self.change(request, identifier, resume)

    async def change(self, request, identifier, resume):
        document = await self.storage(self.store.get(identifier))
        if not self.owned(document):
            return self.error(request, 404, "agent_not_found")
        encrypted_reasoning_requested(document)
        agent_kind_of(document)
        if request.headers.get("if-match") != document["_etag"]:
            return self.error(request, 409, "agent_changed")
        if identifier in self.tasks:
            return self.error(request, 409, "agent_operation_running")
        if document["status"] == "deleted":
            if resume:
                return self.error(request, 409, "agent_not_resumable")
            return self.public(document)
        if resume and (self.effective_status(document) not in {"interrupted", "failed"}
                       or document["operation"] == "delete"):
            return self.error(request, 409, "agent_not_resumable")
        if self.operation_slot.locked():
            return self.error(request, 429, "agents_busy")
        operation = "resume" if resume else "delete"
        await self.operation_slot.acquire()
        try:
            document.update(
                status="creating" if resume else "deleting",
                stage="queued" if resume else "deleting", error=None,
                updated_at=timestamp(), operation=operation,
            )
            document = await self.storage(self.store.replace(document, document["_etag"]))
            self.start(document, operation)
        except BaseException:
            self.operation_slot.release()
            raise
        return JSONResponse(self.public(document), status_code=202)

    async def create(self, request, data):
        identifier = "created-" + data.idempotency_key
        prompt_only = data.template_id == PROMPT_ONLY_ID
        setup = {"template_id": data.template_id, "name": data.name,
                 "instructions": data.instructions if prompt_only else data.instructions.strip()}
        digest = hashlib.sha256(json.dumps(setup, sort_keys=True).encode("utf-8")).hexdigest()
        try:
            existing = await self.storage(self.store.get(identifier))
        except CosmosHttpResponseError as problem:
            if problem.status_code != 404:
                raise
        else:
            if not self.owned(existing) or existing["setup_hash"] != digest:
                return self.error(request, 409, "agent_changed")
            return JSONResponse(self.public(existing))
        if not prompt_only and not is_available(data.template_id, self.settings.unfinished_agents):
            return self.error(request, 400, "invalid_setup")
        if self.operation_slot.locked():
            return self.error(request, 429, "agents_busy")
        if len(await self.records()) >= self.config.max_agents:
            return self.error(request, 409, "agent_limit_reached")
        _, bundle_hash = runtime_package()
        source = PROMPT_ONLY_SETUP if prompt_only else TEMPLATES[data.template_id]
        profile = model_profile(PROMPT_ONLY_PROFILE if prompt_only else source["model_profile"])
        template = {key: deepcopy(source[key]) for key in (
            "id", "label", "description", "input", "output", "limits", "delegation", "sample_input", "tools",
        )}
        now = timestamp()
        inspection = self.settings.entra_auth.inspect(request) if self.entra_enabled else None
        created_by = (
            inspection.principal.created_by_record()
            if inspection is not None and not inspection.malformed and inspection.principal is not None
            else None
        )
        agent_kind = "prompt" if (prompt_only or not source.get("tools")) else "hosted"
        document = {
            **setup, "id": identifier, "kind": "created-agent", "workspace": "shared", "project": self.project,
            "agent_kind": agent_kind,
            "setup_hash": digest, "runtime_hash": bundle_hash, "runtime_name": resource_name(identifier),
            "model": self.config.model_for(profile["id"]), "model_profile": profile, "template": template, "version": None,
            "include_encrypted_reasoning": self.config.hosted_includes_encrypted_reasoning(profile["id"]),
            "created_by": created_by,
            "publication_started": False,
            "status": "creating", "stage": "queued", "operation": "create", "created_at": now, "updated_at": now,
            "error": None, "events": [{"name": "queued", "at": now}], "ttl": -1,
        }
        await self.operation_slot.acquire()
        try:
            saved = await self.storage(self.store.create(document))
            self.start(saved, "create")
        except BaseException:
            self.operation_slot.release()
            raise
        return JSONResponse(self.public(saved), status_code=202)

    def start(self, document, operation):
        self.tasks[document["id"]] = asyncio.create_task(self.execute(document, operation))

    async def execute(self, document, operation):
        identifier = document["id"]

        async def progress(stage, **changes):
            updated = {
                **document, **changes, "stage": stage, "updated_at": timestamp(),
                "events": [*document["events"], {"name": stage, "at": timestamp()}][-32:],
            }
            if changes.get("status") == "deleted":
                updated.update(kind="deleted-agent", name="Deleted agent", instructions="", ttl=-1)
            saved = await self.storage(self.store.replace(updated, document["_etag"]))
            document.clear()
            document.update(saved)

        async def fail(code, status="failed", service_error=None):
            entry = {"event": "agent_publication_failed", "agent_id": identifier,
                     "operation": operation, "error": code}
            if service_error:
                entry["service_error"] = service_error
            LOGGER.warning(json.dumps(entry))
            try:
                await progress(status, status=status, error=code)
            except Exception as problem:
                LOGGER.error(json.dumps({"event": "agent_state_unconfirmed", "agent_id": identifier,
                                         "type": type(problem).__name__}))

        try:
            async with asyncio.timeout(self.config.timeout_seconds):
                await getattr(self.publisher, operation)(document, progress)
        except asyncio.CancelledError:
            await fail("publication_unconfirmed", "interrupted")
            raise
        except TimeoutError:
            await fail("deletion_unconfirmed" if operation == "delete" else "publication_timeout", "interrupted")
        except PublicationError as problem:
            await fail(problem.code, "interrupted" if problem.code in {
                "publication_unconfirmed", "deletion_unconfirmed",
            } else "failed", problem.service_error)
        except HttpResponseError as problem:
            await fail("operator_permissions_required" if problem.status_code in {401, 403}
                       else "publication_unconfirmed", "interrupted")
        except Exception as problem:
            LOGGER.error(json.dumps({"event": "agent_publisher_error", "agent_id": identifier,
                                     "type": type(problem).__name__}))
            await fail("deletion_unconfirmed" if operation == "delete" else "publication_unconfirmed", "interrupted")
        finally:
            self.tasks.pop(identifier, None)
            self.operation_slot.release()
