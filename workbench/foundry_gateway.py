"""Foundry transport, agent sessions, and direct model calls."""

import asyncio
import json
import os
import re
import time
from contextlib import contextmanager

from azure.core.exceptions import AzureError, ClientAuthenticationError, ServiceRequestError

from agent_runtime.mcp_client import (
    AI_GATEWAY_DEFAULT_SCOPE,
    build_async_bearer_token_provider,
    validate_ai_gateway_openai_base_url,
    validate_token_scope,
)
from agent_runtime.router_context import log_lab_routing
from benchmark_core import evaluators, quick_check, streaming
from benchmark_core.targets import response_text as _response_text
from foundry_reference import FoundryDiscoveryError, PROJECT_AGENT_NAME, PROJECT_AGENT_VERSION, released_version
from intent_router import (
    TRIAGE_MAX_OUTPUT_TOKENS,
    TRIAGE_PIN_COOLDOWN_SECONDS,
    TRIAGE_TIMEOUT_SECONDS,
    triage_router_options,
)
from lab_settings import FOUNDRY_SCOPE, LOGGER
from library_preview import (
    StreamTooLargeError,
    consume_response_stream,
    run_preview,
    usage_record,
    usage_records,
)
from mcp_tools import MCPToolPlane
from model_budget import ModelBudgetWait
from request_guard import (
    ContentFilterBlocked,
    failure_fields,
    is_content_filter_error,
    response_content_filtered,
)
from telemetry import LabTelemetry

MAX_REUSED_SESSIONS = 512
WARM_TIMEOUT_SECONDS = 20
WARM_JOIN_SECONDS = 6
SESSION_DELETE_TIMEOUT_SECONDS = 5
MAX_WARMING_SESSIONS = 8
WARM_READY_STATES = quick_check.HOSTED_READY_STATES
# A new session can't fix these: sign-in and permission errors, timeouts, and rate limits.
SESSION_RETRY_EXCLUDED_STATUSES = {401, 403, 408, 429, 504}
REPLY_BULLET = re.compile(r"^[ \t]*[-*+][ \t]+(\S[^\r\n]*)", re.MULTILINE)
AGENT_DISCOVERY_TTL = 60
AGENT_DISCOVERY_TIMEOUT = 10
AGENT_DISCOVERY_CACHE_SIZE = 128


@contextmanager
def timed_step(timings, stage):
    """Record the step in progress and, even if it fails or is cancelled, how long it ran."""
    timings["stage"] = stage
    started = time.monotonic()
    try:
        yield
    finally:
        timings[f"{stage}_ms"] = round((time.monotonic() - started) * 1000)


def _flatten_hosted_history(prompt):
    """Collapse a multi-turn role list into a single string matching single-turn hosted input."""
    if not isinstance(prompt, list) or not prompt:
        return prompt
    if len(prompt) == 1:
        return str(prompt[0].get("content") or "")
    lines = ["Conversation history (previous turns, oldest first):"]
    for item in prompt[:-1]:
        role = "Assistant" if item.get("role") == "assistant" else "User"
        lines.append(f"\n{role}:\n{item.get('content') or ''}")
    lines.append(f"\nCurrent user message:\n{prompt[-1].get('content') or ''}")
    return "\n".join(lines)


def _is_rate_limited_response(response, stream_error_code=None, stream_rate_limited=False):
    if stream_rate_limited:
        return True
    error = getattr(response, "error", None) if response is not None else None
    error_code = error.get("code") if isinstance(error, dict) else getattr(error, "code", None)
    error_message = error.get("message") if isinstance(error, dict) else getattr(error, "message", None)
    combined = f"{stream_error_code or ''} {error_code or ''} {error_message or ''}".lower()
    return any(
        marker in combined
        for marker in ("rate_limit", "rate limit", "too many requests", "429", "tokens per minute")
    )


def _hosted_incomplete_log(
    agent,
    response,
    output,
    *,
    had_history,
    reuse,
    stream_error_code=None,
    rate_limited=False,
    retrying_flattened=False,
):
    """Build a strictly non-PII structured event payload for incomplete hosted responses."""
    status = getattr(response, "status", None) if response is not None else "no_terminal_event"
    incomplete_details = getattr(response, "incomplete_details", None) if response is not None else None
    incomplete_reason = (
        incomplete_details.get("reason")
        if isinstance(incomplete_details, dict)
        else getattr(incomplete_details, "reason", None)
    )
    error = getattr(response, "error", None) if response is not None else None
    error_code = (
        error.get("code") if isinstance(error, dict) else getattr(error, "code", None)
    ) or stream_error_code
    output_types = [
        item["type"]
        for item in (output or ())
        if isinstance(item, dict) and isinstance(item.get("type"), str)
    ][:32]
    return {
        "event": "workbench_hosted_incomplete",
        "agent": agent.get("agent") if isinstance(agent, dict) else None,
        "status": status,
        "incomplete_reason": incomplete_reason,
        "error_code": error_code,
        "rate_limited": bool(rate_limited),
        "output_types": output_types,
        "had_history": bool(had_history),
        "reuse": reuse,
        "retrying_flattened": bool(retrying_flattened),
    }


def _worth_a_new_session(problem, *, had_history, rate_limited):
    """True when a call on a reused session failed in a way a new session may fix."""
    if isinstance(problem, (ModelBudgetWait, StreamTooLargeError, TimeoutError)) or is_content_filter_error(problem):
        return False
    if isinstance(problem, RuntimeError):
        # With history, review() already retries this one without a session, using flattened history.
        return str(problem) == "response_stream_error" and not had_history and not rate_limited
    status = getattr(problem, "status_code", None)
    if isinstance(status, int):
        return status not in SESSION_RETRY_EXCLUDED_STATUSES
    # The SDK raises an error sent inside a stream with a body but no HTTP status.
    body = getattr(problem, "body", None)
    if not isinstance(body, dict):
        return False
    code = str(body.get("code") or "").lower()
    return "rate_limit" not in code and code not in {"429", "too_many_requests"}


def _telemetry_error_code(problem):
    """Map an invocation exception to an allowlisted metadata-only telemetry error code."""
    if isinstance(problem, ModelBudgetWait):
        return "busy"
    if isinstance(problem, StreamTooLargeError):
        return "response_too_large"
    if isinstance(problem, TimeoutError):
        return "timeout"
    if isinstance(problem, ContentFilterBlocked) or is_content_filter_error(problem):
        return "content_filtered"
    if getattr(problem, "status_code", None) == 429:
        return "busy"
    return "backend_unavailable"


def _field(value, name):
    getter = getattr(value, "get", None)
    return getter(name) if callable(getter) else getattr(value, name, None)


routed_agent_version = quick_check.routed_agent_version
_project_agent_version = quick_check.describe_version


def discovery_error_code(problem, *, versions):
    """Name the cause of a failed agent listing, so the message can say who fixes what."""
    status = getattr(problem, "status_code", None)
    if status == 403:
        return "foundry_permission_missing"
    # The managed identity endpoint can answer with its own HTTP status (400, 404, 500), so the type decides first.
    if status == 401 or isinstance(problem, ClientAuthenticationError):
        return "foundry_identity_unavailable"
    if isinstance(problem, (TimeoutError, ServiceRequestError)):
        return "foundry_network_unreachable"
    if status == 404 and versions:
        return "foundry_agent_missing"
    return "foundry_discovery_unavailable"


class FoundryGateway:
    def __init__(
        self,
        settings,
        *,
        mcp_plane: MCPToolPlane | None = None,
        telemetry: LabTelemetry | None = None,
        ai_gateway_openai_base_url: str | None = None,
        ai_gateway_token_scope: str | None = None,
    ):
        self.settings = settings
        self.mcp_plane = mcp_plane
        self._telemetry = telemetry if telemetry is not None else LabTelemetry.disabled()
        raw_gateway_url = (
            getattr(settings, "ai_gateway_openai_base_url", "")
            if ai_gateway_openai_base_url is None else ai_gateway_openai_base_url
        )
        raw_gateway_scope = (
            getattr(settings, "ai_gateway_token_scope", "")
            if ai_gateway_token_scope is None else ai_gateway_token_scope
        )
        self._ai_gateway_openai_base_url = (
            validate_ai_gateway_openai_base_url(raw_gateway_url) if raw_gateway_url else ""
        )
        self._ai_gateway_token_scope = (
            validate_token_scope(raw_gateway_scope, setting_name="AI_GATEWAY_TOKEN_SCOPE")
            if raw_gateway_scope else ""
        )
        if self._ai_gateway_token_scope and not self._ai_gateway_openai_base_url:
            raise ValueError("AI_GATEWAY_TOKEN_SCOPE requires AI_GATEWAY_OPENAI_BASE_URL")
        self._credential = self._project = self._http_client = None
        self._sessions = {}
        self._triage_pin_resume_at = 0.0
        self._warming = {}
        self._discarding = set()
        self._agent_discovery = {}
        self._agent_discovery_lock = asyncio.Lock()

    async def check(self, agents, timings=None):
        """Sign in, then read each agent. `timings` gets the step in progress, durations (ms), and per-agent results."""
        from azure.ai.projects.aio import AIProjectClient
        from azure.identity.aio import ManagedIdentityCredential

        timings = {} if timings is None else timings
        async with ManagedIdentityCredential(client_id=os.getenv("AZURE_CLIENT_ID")) as credential, AIProjectClient(
            endpoint=self.settings.endpoint, credential=credential, allow_preview=True,
            connection_timeout=5, read_timeout=5, retry_total=0,
        ) as project:
            # The client asks for the same scope, so the reads below reuse this token and are timed on its own.
            with timed_step(timings, "token"):
                await credential.get_token(FOUNDRY_SCOPE)
            agent_results = []
            first_error = None
            with timed_step(timings, "read"):
                for agent in agents:
                    agent_started = time.monotonic()
                    entry = {
                        "id": agent.get("id") or agent["agent"],
                        "agent": agent["agent"],
                        "kind": agent.get("agent_kind", "hosted"),
                    }
                    try:
                        await project.agents.get(agent["agent"])
                    except Exception as problem:
                        entry["status"] = "unavailable"
                        entry["elapsed_ms"] = round((time.monotonic() - agent_started) * 1000)
                        entry["error_type"] = type(problem).__name__
                        if first_error is None:
                            first_error = problem
                    else:
                        entry["status"] = "ready"
                        entry["elapsed_ms"] = round((time.monotonic() - agent_started) * 1000)
                    agent_results.append(entry)
                timings["agents"] = agent_results
            if first_error is not None:
                raise first_error

    def _ensure_transport(self):
        if self._credential is None:
            from azure.identity.aio import ManagedIdentityCredential

            self._credential = ManagedIdentityCredential(client_id=os.getenv("AZURE_CLIENT_ID"))
        if self._http_client is None:
            from openai import DefaultAsyncHttpxClient

            self._http_client = DefaultAsyncHttpxClient()

    def _review_project(self):
        if self._project is None:
            from azure.ai.projects.aio import AIProjectClient

            self._ensure_transport()
            self._project = AIProjectClient(endpoint=self.settings.endpoint, credential=self._credential, allow_preview=True)
        return self._project

    async def _discover(self, key, load):
        async with self._agent_discovery_lock:
            cached = self._agent_discovery.get(key)
            if cached and cached[0] > time.monotonic():
                return cached[1]
            result = await self._read(load, versions=bool(key))
            if key not in self._agent_discovery and len(self._agent_discovery) >= AGENT_DISCOVERY_CACHE_SIZE:
                del self._agent_discovery[next(iter(self._agent_discovery))]
            self._agent_discovery[key] = (time.monotonic() + AGENT_DISCOVERY_TTL, result)
            return result

    @staticmethod
    async def _read(load, *, versions):
        try:
            async with asyncio.timeout(AGENT_DISCOVERY_TIMEOUT):
                return await load()
        except (AzureError, TimeoutError) as problem:
            code = discovery_error_code(problem, versions=versions)
            LOGGER.warning(json.dumps({"event": "workbench_foundry_discovery_failed", "code": code,
                                       "error_type": type(problem).__name__}))
            raise FoundryDiscoveryError(code) from None

    @property
    def project_name(self):
        """The connected project's name, from the last segment of its endpoint."""
        return (self.settings.endpoint or "").rstrip("/").rpartition("/")[2] or None

    async def list_project_agents(self):
        async def load():
            agents = []
            async for item in self._review_project().agents.list(logging_enable=False):
                name = _field(item, "name")
                if not isinstance(name, str) or not PROJECT_AGENT_NAME.fullmatch(name):
                    continue
                latest = _project_agent_version(_field(_field(item, "versions"), "latest"))
                agents.append({"name": name, "latestVersion": latest["version"], "kind": latest["kind"]})
            return sorted(agents, key=lambda agent: agent["name"].casefold())

        return await self._discover("", load)

    async def list_agent_versions(self, name, *, with_instructions=False, fresh=False):
        """The agent's published versions as safe metadata. `with_instructions` adds each prompt version's own
        instructions, for question drafting only; they are cached apart from the metadata-only listing."""
        if not PROJECT_AGENT_NAME.fullmatch(name):
            raise FoundryDiscoveryError("foundry_agent_missing")

        async def load():
            project = self._review_project()
            versions = []
            async for item in project.agents.list_versions(
                agent_name=name, include_drafts=False, logging_enable=False,
            ):
                version = _project_agent_version(item, with_instructions=with_instructions)
                if not _field(item, "draft") and PROJECT_AGENT_VERSION.fullmatch(version["version"]):
                    versions.append(version)
            if any(version["kind"] == "hosted" for version in versions):
                served = routed_agent_version(await project.agents.get(name, logging_enable=False))
                for version in versions:
                    if version["kind"] == "hosted":
                        version["endpoint_version"] = served
            return versions

        if fresh:
            return await self._read(load, versions=True)
        return await self._discover(f"{name}#instructions" if with_instructions else name, load)

    async def hosted_endpoint_version(self, name):
        """A fresh read of the version a hosted endpoint serves, or None when it splits traffic."""
        if not PROJECT_AGENT_NAME.fullmatch(name):
            raise FoundryDiscoveryError("foundry_agent_missing")

        async def load():
            return routed_agent_version(await self._review_project().agents.get(name, logging_enable=False))

        return await self._read(load, versions=True)

    async def quick_check_hosted(self, name, version, prompt, *, max_output_tokens, lab_runtime=False, evidence=None):
        """Call one hosted version through a new session pinned to it, then delete the session.

        Raises HostedVersionUnverified when the session isn't pinned to `version` or the reply doesn't name this
        session, so an answer is never attributed to a version that may not have produced it. `lab_runtime`
        (quick_check.runs_lab_runtime) lets the reply's per-call model list be read. Returns (status, text,
        usage records, incomplete reason, seconds to first token or None); the reply is streamed and timed only when
        quick_check.HOSTED_STREAMING is on, from asking the question (after the session is ready).
        """
        from azure.ai.projects.models import VersionRefIndicator

        project = self._review_project()

        async def respond(session_id):
            client = project.get_openai_client(
                agent_name=name, timeout=self.settings.timeout, max_retries=0, http_client=self._http_client,
            )
            options = {"input": prompt, "store": False, "max_output_tokens": max_output_tokens,
                       "extra_body": {"agent_session_id": session_id}}
            if not quick_check.HOSTED_STREAMING:
                return await client.responses.create(**options), None
            started = streaming.CLOCK()
            return await streaming.read_stream(await client.responses.create(**options, stream=True), started=started)

        response, first_token_seconds = await quick_check.pinned_session_reply(
            version,
            create=lambda: project.agents.create_session(name, version_indicator=VersionRefIndicator(agent_version=version)),
            refresh=lambda session_id: project.agents.get_session(name, session_id),
            respond=respond,
            delete=lambda session_id: self._delete_session(name, session_id),
        )
        if response_content_filtered(response):
            raise ContentFilterBlocked()
        if evidence is not None:
            evidence.extend(evaluators.tool_items(response.output))
        return (response.status, _response_text(response, response.output),
                usage_records(response, agent_name=name, lab_runtime=lab_runtime),
                _field(response.incomplete_details, "reason"), first_token_seconds)

    async def quick_check_agent(self, name, version, prompt, *, max_output_tokens, evidence=None, on_event=None):
        """Call one pinned Prompt agent, without a stored response or client-side tool execution.

        The reply is streamed so its time to first token is measured (benchmark_core.streaming). Returns (status,
        text, usage records, incomplete reason, seconds to first token or None). When `evidence` is a list, the
        reply's tool-call items are added to it for the quality evaluators; they stay in memory.
        """
        client = self._review_project().get_openai_client(
            timeout=self.settings.timeout, max_retries=0, http_client=self._http_client,
        )
        started = streaming.CLOCK()
        stream = await client.responses.create(
            input=prompt, store=False, max_output_tokens=max_output_tokens, stream=True,
            extra_body={"agent_reference": {"type": "agent_reference", "name": name, "version": version}},
        )
        if on_event is None:
            response, first_token_seconds = await streaming.read_stream(stream, started=started)
        else:
            response, _ = await consume_response_stream(stream, on_event=on_event)
            if response is None:
                return "incomplete", "", [], None, None
            first_token_seconds = None
        if response_content_filtered(response):
            raise ContentFilterBlocked()
        if evidence is not None:
            evidence.extend(evaluators.tool_items(response.output))
        return (response.status, _response_text(response, response.output), usage_records(response, agent_name=name),
                _field(response.incomplete_details, "reason"), first_token_seconds)

    def evaluation_client(self):
        """The project's async OpenAI client for Foundry evaluations (benchmark_core.evaluators.score)."""
        self._ensure_transport()
        return self._review_project().get_openai_client(
            timeout=60, max_retries=0, http_client=self._http_client,
        )

    async def list_model_deployments(self):
        """The project's model deployments: [{name, model, version, publisher, chat}], names and flags only."""
        # SDK models answer get() with the wire's camelCase names only, so read either spelling.
        def read(item, snake, camel):
            return _field(item, snake) or _field(item, camel)

        async def load():
            found = []
            async for item in self._review_project().deployments.list(logging_enable=False):
                name, model = _field(item, "name"), read(item, "model_name", "modelName")
                version = read(item, "model_version", "modelVersion")
                if isinstance(name, str) and name:
                    capabilities = _field(item, "capabilities") or {}
                    found.append({"name": name, "model": model if isinstance(model, str) and model else None,
                                  "version": version if isinstance(version, str) and version else None,
                                  "publisher": read(item, "model_publisher", "modelPublisher"),
                                  "chat": str(read(capabilities, "chat_completion", "chatCompletion")).lower()
                                  == "true"})
            return found

        return await self._read(load, versions=False)

    def _direct_model_client(self, *, timeout):
        """Return the Responses client for direct model calls (library preview and auto-route triage).

        When ``AI_GATEWAY_OPENAI_BASE_URL`` is configured, direct model calls route through
        the APIM AI Gateway with Entra bearer authentication while ``review()`` continues
        calling Foundry Agent Service directly for managed sessions and agent orchestration.
        """
        if not self._ai_gateway_openai_base_url:
            return self._review_project().get_openai_client(
                timeout=timeout, max_retries=0, http_client=self._http_client,
            )
        from openai import AsyncOpenAI

        self._ensure_transport()
        return AsyncOpenAI(
            base_url=self._ai_gateway_openai_base_url,
            api_key=build_async_bearer_token_provider(
                self._credential,
                self._ai_gateway_token_scope or AI_GATEWAY_DEFAULT_SCOPE,
            ),
            timeout=timeout,
            max_retries=0,
            http_client=self._http_client,
        )

    async def _review_link(self, agent, prompt, on_event):
        """Reuse the Quick Check pin, never the unversioned Chat client, retries or session cache."""
        target = agent["foundry_target"]
        selected = await released_version(self, target, fresh=True)
        if (selected["model"] != agent["model"] or selected["kind"] != agent["agent_kind"]
                or (agent["include_in_auto_route"] and selected.get("delegates"))):
            raise FoundryDiscoveryError("foundry_version_unavailable")
        name, version = target.removeprefix("foundry:").split("@")
        if selected["kind"] == "hosted":
            status, text, records, _, _ = await self.quick_check_hosted(
                name, version, _flatten_hosted_history(prompt), max_output_tokens=quick_check.OUTPUT_TOKENS)
            # Don't show any hosted text before the terminal response has proved which session answered.
            if on_event is not None and status == "completed" and text and len(text) <= 100000:
                await on_event({"type": "delta", "text": text})
        else:
            status, text, records, _, _ = await self.quick_check_agent(
                name, version, prompt, max_output_tokens=quick_check.OUTPUT_TOKENS, on_event=on_event)
        return status, text, quick_check.usage_list(records)

    async def review(self, agent, prompt, thread=None, usage=None, on_event=None, *, routing_mode=None):
        with self._telemetry.trace_agent_invocation(
            agent_name=agent["agent"],
            agent_kind=agent.get("agent_kind") or "hosted",
            routing_mode=routing_mode,
        ) as trace_recorder:
            # The leased session, unless a completed turn puts it back in the cache. Any other end leaves it unused
            # (failure, cancel, incomplete, replaced), so it is deleted rather than left allocated until it idles out.
            abandoned = None
            try:
                if "foundry_target" in agent:
                    status, text, records = await self._review_link(agent, prompt, on_event)
                    if usage is not None:
                        usage.extend(records)
                    trace_recorder.record_usage(records)
                    # The linked runtime owns its tools. No Lab tool outputs can be attested here.
                    return status, text, []
                # Reuses the cached token and open connections. The per-agent client shares the pool, so closing it would close the pool.
                client = self._review_project().get_openai_client(
                    agent_name=agent["agent"], timeout=self.settings.timeout, max_retries=0, http_client=self._http_client,
                )
                # A chat thread reuses its Foundry session to skip a hosted sandbox cold start. Prompt agents have no sandbox container.
                key = self._session_key(agent, thread)
                leased = await self._lease_session(key)
                reuse = "hit" if leased else "miss" if key else "disabled"
                if leased and time.monotonic() - leased[1] >= self.settings.session_reuse_seconds:
                    self._discard_session(key, leased)
                    leased = None
                    reuse = "expired"
                abandoned = (key, leased) if leased else None
                LOGGER.info(json.dumps({"event": "workbench_session", "reuse": reuse, "cached_sessions": len(self._sessions)}))
                had_history = isinstance(prompt, list)
                options = {"extra_body": {"agent_session_id": leased[0]}} if leased else {}
                emitted = False
                retried = False

                async def _forward(payload):
                    nonlocal emitted
                    emitted = True
                    await on_event(payload)

                async def _invoke(input_payload, call_options, diagnostics=None):
                    diagnostics = {} if diagnostics is None else diagnostics
                    saw_text = False
                    if on_event is not None:
                        stream = await client.responses.create(input=input_payload, store=False, stream=True, **call_options)
                        response, saw_text = await consume_response_stream(
                            stream, on_event=_forward, diagnostics=diagnostics,
                        )
                    else:
                        response = await client.responses.create(input=input_payload, store=False, stream=False, **call_options)
                    output = response.model_dump().get("output", []) if response is not None else []
                    if agent.get("agent_kind") == "prompt":
                        # Hosted agents log their own routing choice inside the runtime.
                        log_lab_routing(response)
                    text = _response_text(response, output)
                    return response, output, text, saw_text, diagnostics.get("error_code")

                async def _invoke_first(diagnostics):
                    nonlocal leased, reuse, retried
                    try:
                        return await _invoke(prompt, options, diagnostics)
                    except Exception as problem:
                        # A new session alone doesn't change the rejected history payload.
                        rejected_history = (
                            had_history and agent.get("agent_kind") != "prompt"
                            and getattr(problem, "status_code", None) == 400
                            and getattr(problem, "code", None) == "invalid_value"
                        )
                        # Once anything reached the page, a second call would repeat text or tool activity.
                        if emitted or (not leased and not rejected_history) or not _worth_a_new_session(
                            problem, had_history=had_history, rate_limited=bool(diagnostics.get("rate_limited")),
                        ):
                            raise
                        LOGGER.warning(json.dumps({
                            "event": "workbench_session_retry", "agent": agent.get("agent"), **failure_fields(problem),
                            **({"retry_input": "flattened_history"} if rejected_history else {}),
                        }))
                    leased = None
                    retried = True
                    reuse = "retry_flattened" if rejected_history else "retry_new_session"
                    diagnostics.clear()
                    retry_prompt = _flatten_hosted_history(prompt) if rejected_history else prompt
                    return await _invoke(retry_prompt, {}, diagnostics)

                first_diagnostics = {}
                try:
                    response, output, text, saw_text, stream_error_code = await _invoke_first(first_diagnostics)
                except RuntimeError as problem:
                    if str(problem) != "response_stream_error" or not had_history or first_diagnostics.get("saw_text"):
                        raise
                    response, output, text, saw_text = None, [], "", False
                    stream_error_code = first_diagnostics.get("error_code") or "response_stream_error"

                if response is not None and response_content_filtered(response):
                    raise ContentFilterBlocked("content_filter")
                if response is not None:
                    # review() calls only the Lab's configured agents, which it publishes with its own runtime.
                    usage_entries = usage_records(response, agent_name=agent.get("agent"), lab_runtime=True)
                    if usage is not None:
                        usage.extend(usage_entries)
                    trace_recorder.record_usage(usage_entries)

                incomplete = response is None or response.status != "completed" or not text.strip()
                rate_limited = _is_rate_limited_response(
                    response, stream_error_code, bool(first_diagnostics.get("rate_limited")),
                )
                if incomplete and rate_limited:
                    LOGGER.warning(json.dumps(_hosted_incomplete_log(
                        agent, response, output,
                        had_history=had_history, reuse=reuse,
                        stream_error_code=stream_error_code, rate_limited=True, retrying_flattened=False,
                    )))
                    raise ModelBudgetWait(15)

                if incomplete and had_history and not saw_text and not retried:
                    LOGGER.warning(json.dumps(_hosted_incomplete_log(
                        agent, response, output,
                        had_history=had_history, reuse=reuse,
                        stream_error_code=stream_error_code, rate_limited=False, retrying_flattened=True,
                    )))
                    if on_event is not None:
                        await on_event({"type": "reset"})
                    leased = None
                    reuse = "retry_flattened"
                    retry_diagnostics = {}
                    response, output, text, _, stream_error_code = await _invoke(
                        _flatten_hosted_history(prompt), {}, retry_diagnostics,
                    )
                    if response is not None and response_content_filtered(response):
                        raise ContentFilterBlocked("content_filter")
                    if response is not None:
                        usage_entries = usage_records(response, agent_name=agent.get("agent"), lab_runtime=True)
                        if usage is not None:
                            usage.extend(usage_entries)
                        trace_recorder.record_usage(usage_entries)
                    incomplete = response is None or response.status != "completed" or not text.strip()
                    rate_limited = _is_rate_limited_response(
                        response, stream_error_code, bool(retry_diagnostics.get("rate_limited")),
                    )
                    if incomplete and rate_limited:
                        LOGGER.warning(json.dumps(_hosted_incomplete_log(
                            agent, response, output,
                            had_history=had_history, reuse=reuse,
                            stream_error_code=stream_error_code, rate_limited=True, retrying_flattened=False,
                        )))
                        raise ModelBudgetWait(15)

                if incomplete:
                    trace_recorder.mark_error("incomplete_response")
                    LOGGER.warning(json.dumps(_hosted_incomplete_log(
                        agent, response, output,
                        had_history=had_history, reuse=reuse,
                        stream_error_code=stream_error_code, rate_limited=rate_limited, retrying_flattened=False,
                    )))
                    if response is None:
                        return "incomplete", "", []

                if key and not incomplete:
                    session_id = (getattr(response, "model_extra", None) or {}).get("agent_session_id") or (leased and leased[0])
                    # The window slides: the session was just used, so it counts from now (it is idle only from here).
                    self._keep_session(key, session_id, time.monotonic())
                    if leased and session_id == leased[0]:
                        abandoned = None
                if isinstance(text, str):
                    cleaned = collapse_duplicate_hosted_reply(text, output)
                    if cleaned != text:
                        LOGGER.info(json.dumps({
                            "event": "workbench_hosted_reply_duplicate_collapsed",
                            "agent": agent.get("agent"),
                        }))
                        text = cleaned
                return response.status, text, output
            except Exception as problem:
                trace_recorder.mark_error(_telemetry_error_code(problem))
                raise
            finally:
                if abandoned is not None:
                    self._discard_session(*abandoned)

    async def preview(self, agent, prompt, thread=None, usage=None, admit_model_call=None, instructions=None,
                      model=None, on_event=None, *, routing_mode=None, max_output_tokens=None):
        # A library preview calls the model deployment directly; there is no hosted agent or session to reuse.
        call_usage = usage if usage is not None else []
        usage_start = len(call_usage)
        with self._telemetry.trace_agent_invocation(
            agent_name=agent.get("agent") or agent["template_id"],
            agent_kind="preview",
            routing_mode=routing_mode,
        ) as trace_recorder:
            try:
                deployment = model or self.settings.creation.model_for(agent["model_profile"])
                client = self._direct_model_client(timeout=self.settings.timeout)
                preview_options = {
                    "template_id": agent["template_id"], "model": deployment, "prompt": prompt,
                    "reasoning": self.settings.creation.preview_includes_encrypted_reasoning(
                        agent["model_profile"], deployment=deployment,
                    ),
                    "usage": call_usage, "admit_model_call": admit_model_call, "instructions": instructions,
                    "mcp_plane": self.mcp_plane,
                }
                if on_event is not None:
                    preview_options["on_event"] = on_event
                if max_output_tokens is not None:
                    preview_options["max_output_tokens"] = max_output_tokens
                status, text, output = await run_preview(client, **preview_options)
                if status != "completed" or not isinstance(text, str) or not text.strip():
                    trace_recorder.mark_error("incomplete_response")
                LOGGER.info(json.dumps({"event": "workbench_library_preview", "template_id": agent["template_id"],
                                        "deployment": deployment, "status": status,
                                        "tool_calls": sum(item.get("type") == "function_call" for item in output)}))
                return status, text, output
            except Exception as problem:
                trace_recorder.mark_error(_telemetry_error_code(problem))
                raise
            finally:
                trace_recorder.record_usage(call_usage[usage_start:])

    async def classify_intent(
        self,
        model,
        instructions,
        excerpt,
        *,
        timeout_seconds=TRIAGE_TIMEOUT_SECONDS,
        max_output_tokens=TRIAGE_MAX_OUTPUT_TOKENS,
        usage=None,
    ):
        with self._telemetry.trace_agent_invocation(
            agent_name="auto-route-triage",
            agent_kind="triage",
        ) as trace_recorder:
            try:
                client = self._direct_model_client(timeout=timeout_seconds)
                request = {
                    "model": model,
                    "instructions": instructions,
                    "input": excerpt,
                    "max_output_tokens": max_output_tokens,
                    "store": False,
                    "stream": False,
                }
                pin = {}
                if time.monotonic() >= self._triage_pin_resume_at:
                    pin = triage_router_options(model, getattr(self.settings, "triage_router_models", ()))
                try:
                    response = await client.responses.create(**request, **pin)
                except Exception as problem:
                    # A 400 with the pin sent usually means none of the pinned models is deployed.
                    # Retry once with the router's own choice, and skip the pin for a while.
                    if not pin or getattr(problem, "status_code", None) != 400 or is_content_filter_error(problem):
                        raise
                    self._triage_pin_resume_at = time.monotonic() + TRIAGE_PIN_COOLDOWN_SECONDS
                    LOGGER.warning(json.dumps({
                        "event": "workbench_triage_router_pin_rejected",
                        "deployment": model,
                        "router_models": pin["extra_body"]["routing_config"]["models"],
                        "retry": "without_routing_config",
                        "cooldown_seconds": TRIAGE_PIN_COOLDOWN_SECONDS,
                    }))
                    response = await client.responses.create(**request)
                if response_content_filtered(response):
                    raise ContentFilterBlocked("content_filter")
                if response is not None:
                    usage_entry = usage_record(response)
                    if usage is not None:
                        usage.append(usage_entry)
                    trace_recorder.record_usage([usage_entry])
                    log_lab_routing(response)
                response_status = getattr(response, "status", None)
                if response is None or (response_status is not None and response_status != "completed"):
                    trace_recorder.mark_error("incomplete_response")
                return getattr(response, "output_text", "") or ""
            except Exception as problem:
                trace_recorder.mark_error(_telemetry_error_code(problem))
                raise

    def _session_key(self, agent, thread):
        if ("foundry_target" in agent or agent.get("agent_kind") == "prompt"
                or not thread or self.settings.session_reuse_seconds <= 0):
            return None
        return (thread, agent["agent"])

    def _fresh_session(self, key):
        cached = self._sessions.get(key)
        return bool(cached) and time.monotonic() - cached[1] < self.settings.session_reuse_seconds

    async def _lease_session(self, key):
        """Take the cached session for this key, first waiting briefly for a warm-up that is already running."""
        if not key:
            return None
        warming = self._warming.get(key)
        if warming is not None and not warming.done():
            try:
                await asyncio.wait_for(asyncio.shield(warming), WARM_JOIN_SECONDS)
            except asyncio.CancelledError:
                if not warming.cancelled():
                    raise
            except Exception as problem:
                LOGGER.info(json.dumps({"event": "workbench_session_warm_join", "error_type": type(problem).__name__}))
        return self._sessions.pop(key, None)

    def warm_session(self, agent, thread):
        """Start creating the thread's hosted session in the background. Returns skipped, ready or warming at once."""
        key = self._session_key(agent, thread)
        if key is None or not self.settings.session_warm or self.settings.mode != "private":
            return "skipped"
        if self._fresh_session(key):
            return "ready"
        task = self._warming.get(key)
        if task is not None and not task.done():
            return "warming"
        if len(self._warming) >= MAX_WARMING_SESSIONS:
            return "skipped"
        task = asyncio.create_task(self._warm(key, agent))
        self._warming[key] = task
        task.add_done_callback(lambda done: self._warming.get(key) is done and self._warming.pop(key, None))
        return "warming"

    async def _warm(self, key, agent):
        """Create the hosted session with no model call and cache it for the thread's first turn. Never raises."""
        started, outcome, error_type, session_id = time.monotonic(), "failed", None, None
        try:
            async with asyncio.timeout(WARM_TIMEOUT_SECONDS):
                project = self._review_project()
                version = routed_agent_version(await project.agents.get(agent["agent"]))
                if version is None:
                    outcome = "unrouted"
                    return
                from azure.ai.projects.models import VersionRefIndicator

                session = await project.agents.create_session(
                    agent["agent"], version_indicator=VersionRefIndicator(agent_version=version))
                session_id = _field(session, "agent_session_id")
                while _field(session, "status") not in WARM_READY_STATES and isinstance(session_id, str):
                    if _field(session, "status") != "creating":
                        outcome = "not_ready"
                        return
                    await asyncio.sleep(0.5)
                    session = await project.agents.get_session(agent["agent"], session_id)
                if not isinstance(session_id, str) or not session_id:
                    return
                if self._fresh_session(key):
                    outcome = "superseded"
                else:
                    self._keep_session(key, session_id, started)
                    outcome = "ready"
        except Exception as problem:
            error_type = type(problem).__name__
        finally:
            elapsed_ms = round((time.monotonic() - started) * 1000)
            # Only a cached session is reused later; every other created session would idle until Foundry expires it.
            if outcome != "ready" and isinstance(session_id, str) and session_id:
                await self._delete_session(agent["agent"], session_id)
            fields = {"event": "workbench_session_warm", "agent": agent.get("agent"), "outcome": outcome,
                      "elapsed_ms": elapsed_ms}
            if error_type:
                fields["error_type"] = error_type
            LOGGER.info(json.dumps(fields))

    async def _delete_session(self, agent_name, session_id):
        """Best-effort delete of a hosted session this gateway no longer tracks. Logs only the error type."""
        project = self._project
        if project is None:
            return
        try:
            async with asyncio.timeout(SESSION_DELETE_TIMEOUT_SECONDS):
                await project.agents.delete_session(agent_name, session_id)
        except Exception as problem:
            LOGGER.info(json.dumps({"event": "workbench_session_delete", "error_type": type(problem).__name__}))

    def _discard_session(self, key, entry):
        """Delete a dropped cache entry in the background. Without a running loop the session is left to expire."""
        try:
            task = asyncio.get_running_loop().create_task(self._delete_session(key[1], entry[0]))
        except RuntimeError:
            return
        self._discarding.add(task)
        task.add_done_callback(self._discarding.discard)

    def _keep_session(self, key, session_id, last_used):
        now, reuse = time.monotonic(), self.settings.session_reuse_seconds
        if not isinstance(session_id, str) or not session_id:
            return
        if now - last_used >= reuse:
            self._discard_session(key, (session_id, last_used))
            return
        replaced = self._sessions.get(key)
        if replaced is not None and replaced[0] != session_id:
            self._discard_session(key, replaced)
        self._sessions[key] = (session_id, last_used)
        expired = [item for item, (_, since) in self._sessions.items() if now - since >= reuse]
        for stale in expired:
            self._discard_session(stale, self._sessions.pop(stale))
        evicted = 0
        while len(self._sessions) > MAX_REUSED_SESSIONS:
            oldest = next(iter(self._sessions))
            self._discard_session(oldest, self._sessions.pop(oldest))
            evicted += 1
        if expired or evicted:
            LOGGER.info(json.dumps({"event": "workbench_session_eviction", "expired": len(expired),
                                   "capacity": evicted, "cached_sessions": len(self._sessions)}))

    async def close(self):
        cached, self._sessions = list(self._sessions.items()), {}
        warming, self._warming = list(self._warming.values()), {}
        for task in warming:
            task.cancel()
        await asyncio.gather(*warming, return_exceptions=True)
        for key, entry in cached:
            self._discard_session(key, entry)
        await asyncio.gather(*self._discarding, return_exceptions=True)
        http_client, project, credential = self._http_client, self._project, self._credential
        self._credential = self._project = self._http_client = None
        if http_client is not None:
            await http_client.aclose()
        if project is not None:
            await project.close()
        if credential is not None:
            await credential.close()


def collapse_duplicate_prompt_reply(text):
    """Keep one copy of a substantial list when two identical answers are glued together."""
    stripped = text.strip()
    midpoint, remainder = divmod(len(stripped), 2)
    if remainder or midpoint < 120:
        return text
    half = stripped[:midpoint]
    if half != stripped[midpoint:] or not REPLY_BULLET.match(half):
        return text
    if len({item.rstrip() for item in REPLY_BULLET.findall(half)}) < 3:
        return text
    return half


def collapse_duplicate_hosted_reply(text, output=None):
    """Collapse an exact doubled reply from a hosted agent (e.g. duplicated output_text.done replay)."""
    if not isinstance(text, str):
        return text
    stripped = text.strip()
    if len(stripped) < 80:
        return text
    if isinstance(output, list):
        parts = []
        for item in output:
            if not isinstance(item, dict) or item.get("type") != "message":
                continue
            for content in item.get("content") or ():
                if isinstance(content, dict) and content.get("type") == "output_text":
                    part_text = content.get("text")
                    if isinstance(part_text, str) and part_text.strip():
                        parts.append(part_text.strip())
        if len(parts) >= 2 and len(parts[0]) >= 40 and all(part == parts[0] for part in parts):
            for sep in ("", "\n", "\n\n"):
                if stripped == sep.join(parts):
                    return parts[0]
    midpoint, remainder = divmod(len(stripped), 2)
    if remainder == 0 and midpoint >= 40 and stripped[:midpoint] == stripped[midpoint:]:
        return stripped[:midpoint]
    for sep in ("\r\n\r\n", "\n\n", "\r\n", "\n"):
        remaining = len(stripped) - len(sep)
        if remaining >= 160 and remaining % 2 == 0:
            half_len = remaining // 2
            if stripped[half_len:half_len + len(sep)] == sep and stripped[:half_len] == stripped[half_len + len(sep):]:
                return stripped[:half_len]
    return text
