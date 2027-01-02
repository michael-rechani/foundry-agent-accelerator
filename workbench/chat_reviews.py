"""Chat admission, agent routing, and streamed or buffered review replies."""

import asyncio
import json
import math
import re
import time

from agent_creation import CREATED_ID
from agent_runtime.demo_tools import PROMPT_ONLY_ID
from agent_runtime.main import demo_policy
from agent_templates import TEMPLATES
from benchmark_core import evaluators
from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse
from foundry_gateway import (
    FoundryGateway,
    collapse_duplicate_hosted_reply,
    collapse_duplicate_prompt_reply,
)
from foundry_reference import LINKED_ID, FoundryDiscoveryError, HostedVersionUnverified
from intent_router import (
    AUTO_AGENT_ID,
    auto_route_enabled,
    classify_and_route,
    eligible_specialists,
    fallback_target,
)
from lab_evaluations import (
    EvaluationTurnFailed,
)
from lab_settings import LOGGER, MAX_CHARACTERS, MAX_HISTORY_TURNS
from library_preview import (
    PREVIEW_ID,
    StreamTooLargeError,
    model_observation,
    preview_agent,
    summarize_usage,
)
from library_rules import DEPLOYMENT_NAME
from model_budget import ModelBudgetWait, estimate_input_tokens
from request_fields import field_paths
from request_guard import (
    MAX_REQUEST_BYTES,
    RateGate,
    RequestRejected,
    api_error,
    is_content_filter_error,
    read_json_body,
    record_request_failure,
    request_allowed,
)
from starlette.background import BackgroundTask
from tool_receipts import execution_receipts, extract_sources, merge_sources
from usage_limits import (
    PAUSED_CODE,
    Denial,
    UsageLimits,
    caller_key,
)

THREAD = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\Z")


CHAT_KEYS = frozenset({"agent_id", "input", "history", "thread", "model"})
HISTORY_KEYS = frozenset({"role", "content"})
WARM_KEYS = frozenset({"agent_id", "thread"})
REQUEST_FIELDS = field_paths(CHAT_KEYS, {"history": HISTORY_KEYS})
WARM_FIELDS = field_paths(WARM_KEYS)


def chat_prompt(data, registry):
    """Return the Responses input for a valid chat request body, or None when it is invalid."""
    if (not isinstance(data, dict)
            or not {"agent_id", "input"} <= set(data) <= CHAT_KEYS or
            not isinstance(data["agent_id"], str) or
            (data["agent_id"] not in registry
             and data["agent_id"] != AUTO_AGENT_ID
             and not CREATED_ID.fullmatch(data["agent_id"])
             and not LINKED_ID.fullmatch(data["agent_id"])
             and not PREVIEW_ID.fullmatch(data["agent_id"])) or
            not isinstance(data["input"], str) or not data["input"].strip() or len(data["input"]) > MAX_CHARACTERS):
        return None
    if "thread" in data and (not isinstance(data["thread"], str) or not THREAD.fullmatch(data["thread"])):
        return None
    if "model" in data and data["model"] is not None and (
            not isinstance(data["model"], str) or not DEPLOYMENT_NAME.fullmatch(data["model"])):
        return None
    history = data.get("history", [])
    if not isinstance(history, list) or len(history) > MAX_HISTORY_TURNS * 2 or len(history) % 2:
        return None
    for index, message in enumerate(history):
        if (not isinstance(message, dict) or set(message) != HISTORY_KEYS or
                message["role"] != ("user" if index % 2 == 0 else "assistant") or
                not isinstance(message["content"], str) or not message["content"].strip()):
            return None
    if sum(len(message["content"]) for message in history) + len(data["input"]) > MAX_CHARACTERS:
        return None
    return history + [{"role": "user", "content": data["input"]}] if history else data["input"]


def retry_after_seconds(problem):
    """Seconds to wait after a model rate limit: its Retry-After hint, kept between 1 and 60, else 60."""
    headers = getattr(getattr(problem, "response", None), "headers", None) or {}
    try:
        return min(60, max(1, math.ceil(float(headers.get("retry-after")))))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return 60


def effective_tool_bindings(agent):
    """Return explicit tool bindings, or derive fixed flagship template bindings when agents.json omits them."""
    tools = agent.get("tools") or {}
    if tools or agent.get("preview"):
        return tools
    template_id = agent.get("template_id") or agent.get("id")
    template = TEMPLATES.get(template_id)
    if template and template.get("tools") and agent.get("agent"):
        bindings = {tool["name"]: agent["agent"] for tool in template["tools"]}
        if agent.get("agent_kind", "hosted") != "prompt":
            bindings["search_policy_guidance"] = agent["agent"]
        return bindings
    return tools


def wants_event_stream(request):
    """True when the caller accepts Server-Sent Events in its Accept header."""
    for part in request.headers.get("accept", "").split(","):
        media, *params = part.split(";")
        if media.strip().lower() != "text/event-stream":
            continue
        for param in params:
            key, _, value = param.partition("=")
            if key.strip().lower() == "q":
                try:
                    if float(value.strip()) <= 0:
                        return False
                except ValueError:
                    pass
        return True
    return False


def format_sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


class _SlotLease:
    """Guarantees an acquired RateGate concurrency slot is released at most once."""

    def __init__(self, slots):
        self._slots = slots
        self._released = False

    def release(self):
        if not self._released:
            self._released = True
            self._slots.release()


class ChatReviews:
    """Stateless chat turns: POST /api/reviews admission, validation, and one bounded Foundry Responses call."""

    STREAM_KEEPALIVE_SECONDS = 15.0

    def __init__(self, settings, registry, gateway, created_agents, gate, budgets, limits=None, *, availability):
        self.settings, self.registry, self.gateway = settings, registry, gateway
        self.created_agents, self.gate, self.budgets = created_agents, gate, budgets
        self.availability = availability
        self.limits = limits or UsageLimits(settings.daily_turns_per_caller, settings.daily_turns_per_lab)
        # Warm-ups make no model call, so they have their own small budget instead of taking chat slots.
        self.warm_gate = RateGate(per_minute=10, concurrent=1)

    def deployment_for(self, agent):
        """The model deployment a turn will use, or None for a prebuilt agent that doesn't declare one in agents.json."""
        if agent.get("preview"):
            return self.settings.creation.model_for(agent["model_profile"])
        return agent.get("model")

    async def admit(self, request: Request):
        # Checked before taking a rate slot so forged or cross-site requests cannot use up the global budget.
        if not request_allowed(request, self.settings.origins):
            return self.error(request, 403, "request_not_allowed")
        # Paused or out of daily turns: refuse before the rate gate so a refused caller doesn't use up its window.
        if self.settings.paused:
            return self.error(request, 503, PAUSED_CODE)
        denial = self.limits.check(caller_key(self.settings.entra_auth, request))
        if denial is not None:
            return self.limit_error(request, denial)
        if not self.gate.try_admit():
            return self.busy(request)
        await self.gate.slots.acquire()
        lease = _SlotLease(self.gate.slots)
        try:
            response = await self.execute(request, lease)
        except BaseException:
            lease.release()
            raise
        if not isinstance(response, StreamingResponse):
            lease.release()
        return response

    @staticmethod
    def busy(request, retry_after=60):
        # A busy answer means no model call ran, so the turn goes back to the day's budget.
        ChatReviews.refund_turn(request)
        return api_error(request, 429, "busy", retry_after=retry_after)

    @staticmethod
    def error(request, status, code):
        return api_error(request, status, code)

    @staticmethod
    def limit_error(request, denial):
        return api_error(request, 429, denial.code, retry_after=denial.retry_after)

    def charge_turn(self, request):
        """Count this turn in the daily budget after it passed validation. Returns a refusal response, or None."""
        charge = self.limits.try_charge(caller_key(self.settings.entra_auth, request))
        if isinstance(charge, Denial):
            return self.limit_error(request, charge)
        request.state.turn_charge = (self.limits, charge)
        return None

    @staticmethod
    def refund_turn(request):
        held = getattr(getattr(request, "state", None), "turn_charge", None)
        if isinstance(held, tuple):
            request.state.turn_charge = None
            limits, charge = held
            limits.refund(charge)

    async def read_json(self, request):
        """Return (data, None) for a bounded JSON body, or (None, error response)."""
        try:
            body = await read_json_body(request, MAX_REQUEST_BYTES)
        except RequestRejected as problem:
            return None, self.error(request, problem.status, problem.code)
        try:
            return json.loads(body), None
        except (ValueError, UnicodeError):
            return None, self.error(request, 400, "invalid_request")

    async def resolve(self, request, agent_id):
        """Return (agent, None) for a configured or ready created agent, or (None, error response)."""
        if PREVIEW_ID.fullmatch(agent_id):
            if not self.settings.library_preview_enabled:
                return None, self.error(request, 503, "library_preview_disabled")
            agent = preview_agent(agent_id, self.settings.unfinished_agents)
            return (agent, None) if agent is not None else (None, self.error(request, 400, "invalid_request"))
        registry, _ = await self.availability.snapshot(request)
        if registry is None:
            return None, self.error(request, 503, "availability_unavailable")
        agent = registry.get(agent_id)
        return (agent, None) if agent is not None else (None, self.error(request, 409, "agent_disabled"))

    async def routing_registry(self, request):
        registry, _ = await self.availability.snapshot(request)
        if registry is None:
            return None, self.error(request, 503, "availability_unavailable")
        specialists = eligible_specialists(registry)
        if len(specialists) < 2:
            return None, self.error(request, 409, "auto_route_unavailable")
        return {agent["id"]: agent for agent in specialists}, None

    async def warm(self, request: Request):
        """POST /api/warm: start a hosted agent's session in the background so the chat's first turn skips the cold start."""
        if not request_allowed(request, self.settings.origins):
            return self.error(request, 403, "request_not_allowed")
        data, rejection = await self.read_json(request)
        if rejection is not None:
            return rejection
        if (not isinstance(data, dict) or set(data) != WARM_KEYS
                or not isinstance(data["agent_id"], str) or not isinstance(data["thread"], str)
                or not THREAD.fullmatch(data["thread"])):
            return self.error(request, 400, "invalid_request")
        agent_id = data["agent_id"]
        if LINKED_ID.fullmatch(agent_id):
            return JSONResponse({"status": "skipped"}, status_code=202)
        if agent_id != AUTO_AGENT_ID and agent_id not in self.registry:
            return self.error(request, 400, "invalid_request")
        if self.settings.mode == "preview" and agent_id == AUTO_AGENT_ID and not auto_route_enabled(self.registry):
            return self.error(request, 400, "invalid_request")
        warm_session = getattr(self.gateway, "warm_session", None)
        if self.settings.mode != "private" or not self.settings.session_warm or warm_session is None or self.settings.paused:
            return JSONResponse({"status": "skipped"}, status_code=202)
        if not self.warm_gate.try_admit():
            return self.busy(request, 60)
        async with self.warm_gate.slots:
            if agent_id == AUTO_AGENT_ID:
                registry, rejection = await self.routing_registry(request)
                if rejection is not None:
                    return rejection
                target = fallback_target(registry)
            else:
                target, rejection = await self.resolve(request, agent_id)
                if rejection is not None:
                    return rejection
            status = "skipped" if "foundry_target" in target else warm_session(target, data["thread"])
            return JSONResponse({"status": status}, status_code=202)

    async def execute(self, request: Request, lease=None):
        data, rejection = await self.read_json(request)
        if rejection is not None:
            return rejection
        prompt = chat_prompt(data, self.registry)
        if prompt is None:
            return self.error(request, 400, "invalid_request")
        if self.settings.mode == "preview":
            if data["agent_id"] == AUTO_AGENT_ID and not auto_route_enabled(self.registry):
                return self.error(request, 400, "invalid_request")
            return self.error(request, 503, "preview_only")
        if data["agent_id"] == AUTO_AGENT_ID:
            if data.get("model") is not None:
                return self.error(request, 400, "invalid_request")
            registry, rejection = await self.routing_registry(request)
            if rejection is not None:
                return rejection
            if (refusal := self.charge_turn(request)) is not None:
                return refusal
            if wants_event_stream(request):
                request_id = request.state.request_id
                return StreamingResponse(
                    self.stream_respond(request, None, prompt, data.get("thread"), lease=lease, registry=registry),
                    media_type="text/event-stream",
                    headers={"X-Correlation-ID": request_id, "X-Accel-Buffering": "no"},
                    background=BackgroundTask(lease.release) if lease is not None else None,
                )
            return await self.respond_auto(request, prompt, data.get("thread"), registry=registry)
        requested_model = data.get("model")
        if requested_model is not None and (
                not PREVIEW_ID.fullmatch(data["agent_id"]) or requested_model not in self.settings.benchmark_models):
            return self.error(request, 400, "invalid_request")
        agent, rejection = await self.resolve(request, data["agent_id"])
        if rejection is not None:
            return rejection
        if (refusal := self.charge_turn(request)) is not None:
            return refusal
        deployment, template_id = self.deployment_for(agent), agent.get("template_id")
        if not agent.get("preview"):
            wait = self.budgets.try_admit(deployment, template_id, input_tokens=estimate_input_tokens(prompt))
            if wait:
                LOGGER.info(json.dumps({"event": "workbench_model_busy", "deployment": deployment,
                                        "template_id": template_id, "retry_after": wait}))
                return self.busy(request, wait)
        if wants_event_stream(request):
            request_id = request.state.request_id
            return StreamingResponse(
                self.stream_respond(request, agent, prompt, data.get("thread"), model=requested_model, lease=lease),
                media_type="text/event-stream",
                headers={"X-Correlation-ID": request_id, "X-Accel-Buffering": "no"},
                background=BackgroundTask(lease.release) if lease is not None else None,
            )
        return await self.respond(request, agent, prompt, data.get("thread"), model=requested_model)

    def _call_options(self, agent, deployment, thread, usage, model=None, on_event=None, routing_mode=None):
        options = {"thread": thread, "usage": usage}
        if on_event is not None:
            options["on_event"] = on_event
        if routing_mode is not None and isinstance(self.gateway, FoundryGateway):
            options["routing_mode"] = routing_mode
        if agent.get("preview"):
            if model is not None:
                options["model"] = model

            def admit_model_call(payload):
                wait = self.budgets.try_admit(
                    deployment, agent["template_id"],
                    input_tokens=estimate_input_tokens(payload),
                )
                if wait:
                    LOGGER.info(json.dumps({
                        "event": "workbench_model_busy", "deployment": deployment,
                        "template_id": agent["template_id"], "retry_after": wait,
                    }))
                    raise ModelBudgetWait(wait)

            options["admit_model_call"] = admit_model_call
        return options

    @staticmethod
    def _build_timings(total_ms, *, triage_ms=None, specialist_ms=None, specialists=None):
        timings = {"total_ms": max(0, int(total_ms))}
        if triage_ms is not None:
            timings["triage_ms"] = max(0, int(triage_ms))
        if specialist_ms is not None:
            timings["specialist_ms"] = max(0, int(specialist_ms))
        if specialists:
            timings["specialists"] = specialists
        return timings

    @staticmethod
    def _record_turn_timings(request, *, triage_ms=None, specialist_ms=None):
        if request is None or not hasattr(request, "state"):
            return
        fields = dict(getattr(request.state, "turn_timings", None) or {})
        if triage_ms is not None:
            fields["triage_ms"] = max(0, int(triage_ms))
        if specialist_ms is not None:
            fields["specialist_ms"] = max(0, int(specialist_ms))
        if fields:
            request.state.turn_timings = fields

    @staticmethod
    def _record_turn_agent(request, agent):
        """Name the agent that answers this turn in the request log, so per-agent health can be queried (#742)."""
        if request is None or not hasattr(request, "state") or not isinstance(agent, dict) or not agent.get("agent"):
            return
        kind = "preview" if agent.get("preview") else agent.get("agent_kind") or "hosted"
        request.state.turn_agent = {"agent": agent["agent"], "agent_kind": kind}

    @staticmethod
    def _finalize_result(
        request_id, started, agent, deployment, usage, status, text, output,
        *, routing=None, triage_ms=None, specialist_ms=None,
    ):
        if status != "completed" or not isinstance(text, str) or not text.strip():
            return None, "incomplete_response"
        if len(text) > 100000 or len(json.dumps(output).encode("utf-8")) > 524288:
            return None, "response_too_large"
        receipts = execution_receipts(output, effective_tool_bindings(agent))
        if len(receipts) > 32 or any(len(receipt["output"] or "") > 100000 for receipt in receipts):
            return None, "response_too_large"
        sources = extract_sources(output, receipts)
        if agent.get("template_id") == PROMPT_ONLY_ID and CREATED_ID.fullmatch(agent["id"]):
            cleaned = collapse_duplicate_prompt_reply(text)
            if cleaned != text:
                LOGGER.info(json.dumps({"event": "workbench_prompt_reply_duplicate_collapsed"}))
                text = cleaned
        elif not agent.get("preview") and "foundry_target" not in agent and not CREATED_ID.fullmatch(agent["id"]):
            cleaned = collapse_duplicate_hosted_reply(text, output)
            if cleaned != text:
                LOGGER.info(json.dumps({
                    "event": "workbench_hosted_reply_duplicate_collapsed",
                    "agent": agent.get("agent"),
                }))
                text = cleaned
        elapsed_ms = max(0, round((time.monotonic() - started) * 1000))
        effective_triage_ms = triage_ms
        if effective_triage_ms is None and isinstance(routing, dict) and isinstance(routing.get("triage_ms"), int):
            effective_triage_ms = routing["triage_ms"]
        result = {"request_id": request_id, "status": status, "agent": agent["agent"],
                  "text": text, "receipts": receipts, "sources": sources, "elapsed_ms": elapsed_ms,
                  "timings": ChatReviews._build_timings(
                      elapsed_ms, triage_ms=effective_triage_ms, specialist_ms=specialist_ms,
                  ),
                  "usage": summarize_usage(usage)}
        if routing is not None:
            result["routing"] = routing
        if deployment and usage:
            result["model_observation"] = model_observation(deployment, usage)
        return result, None

    @staticmethod
    def _classify_failure(request, problem):
        if isinstance(problem, ModelBudgetWait):
            ChatReviews.refund_turn(request)
            return 429, "busy", problem.retry_after
        if isinstance(problem, StreamTooLargeError):
            return 502, "response_too_large", None
        if isinstance(problem, TimeoutError):
            record_request_failure(request, problem, "foundry")
            return 504, "timeout", None
        record_request_failure(request, problem, "foundry")
        if isinstance(problem, (FoundryDiscoveryError, HostedVersionUnverified)):
            return 409, "foundry_version_unavailable", None
        if is_content_filter_error(problem):
            return 400, "content_filtered", None
        if getattr(problem, "status_code", None) == 429:
            ChatReviews.refund_turn(request)
            return 429, "busy", retry_after_seconds(problem)
        return 502, "backend_unavailable", None

    @staticmethod
    def _clarify_result(request_id, started, decision):
        triage_usage = list(decision.usage)
        elapsed_ms = max(0, round((time.monotonic() - started) * 1000))
        result = {
            "request_id": request_id,
            "status": "completed",
            "agent": AUTO_AGENT_ID,
            "text": decision.clarify_text,
            "receipts": [],
            "elapsed_ms": elapsed_ms,
            "timings": ChatReviews._build_timings(elapsed_ms, triage_ms=decision.elapsed_ms),
            "usage": summarize_usage(triage_usage),
            "routing": decision.public_payload(),
        }
        if decision.triage_model and triage_usage:
            result["model_observation"] = model_observation(decision.triage_model, triage_usage)
        return result

    @staticmethod
    def _join_labels(labels):
        if len(labels) <= 1:
            return labels[0] if labels else ""
        if len(labels) == 2:
            return f"**{labels[0]}** and **{labels[1]}**"
        head = ", ".join(f"**{label}**" for label in labels[:-1])
        return f"{head}, and **{labels[-1]}**"

    @staticmethod
    def _join_plain_labels(labels):
        if len(labels) <= 1:
            return labels[0] if labels else ""
        if len(labels) == 2:
            return f"{labels[0]} and {labels[1]}"
        return f"{', '.join(labels[:-1])}, and {labels[-1]}"

    @classmethod
    def _scope_multi_prompt(cls, prompt, target, targets):
        others = [item["label"] for item in targets if item["id"] != target["id"]]
        if not others:
            return prompt
        other_labels = cls._join_plain_labels(others)
        verb = "is" if len(others) == 1 else "are"
        directive = (
            f"[Parallel specialist coordination: You are {target['label']}. "
            f"{other_labels} {verb} handling the other domain(s) of this request in parallel. "
            f"Answer ONLY the parts within {target['label']}'s scope; do not triage issues or draft a full reply for "
            f"the other specialist's domain(s).]"
        )
        if isinstance(prompt, str):
            return f"{directive}\n\n{prompt}"
        if isinstance(prompt, list):
            scoped = [dict(item) if isinstance(item, dict) else item for item in prompt]
            for index in range(len(scoped) - 1, -1, -1):
                entry = scoped[index]
                if isinstance(entry, dict) and entry.get("role") == "user" and isinstance(entry.get("content"), str):
                    scoped[index] = {**entry, "content": f"{directive}\n\n{entry['content']}"}
                    return scoped
            scoped.append({"role": "user", "content": directive})
            return scoped
        return prompt

    def _admit_multi_targets(self, targets, prompt):
        estimated_tokens = estimate_input_tokens(prompt)
        requests = [
            (self.deployment_for(target), target.get("template_id"), estimated_tokens)
            for target in targets
        ]
        wait = self.budgets.try_admit_many(requests)
        if wait:
            deployments = sorted({dep for dep, _, _ in requests if dep})
            LOGGER.info(json.dumps({"event": "workbench_model_busy", "deployments": deployments,
                                    "template_ids": [target.get("template_id") for target in targets],
                                    "retry_after": wait}))
            return wait
        return 0

    async def _run_multi_specialists(self, request_id, started, decision, prompt, thread=None):
        targets = decision.targets or (decision.target,)

        async def run_branch(target):
            branch_started = time.monotonic()
            branch_usage = []
            deployment = self.deployment_for(target)
            call = self.gateway.preview if target.get("preview") else self.gateway.review
            options = self._call_options(target, deployment, thread, branch_usage, routing_mode="multi")
            scoped_prompt = self._scope_multi_prompt(prompt, target, targets)
            try:
                status, text, output = await call(target, scoped_prompt, **options)
            except Exception as problem:
                branch_elapsed_ms = max(0, round((time.monotonic() - branch_started) * 1000))
                return target, deployment, branch_usage, None, None, None, branch_elapsed_ms, problem
            branch_elapsed_ms = max(0, round((time.monotonic() - branch_started) * 1000))
            return target, deployment, branch_usage, status, text, output, branch_elapsed_ms, None

        specialist_started = time.monotonic()
        async with asyncio.timeout(self.settings.timeout):
            outcomes = await asyncio.gather(*(run_branch(target) for target in targets), return_exceptions=True)
        specialist_ms = max(0, round((time.monotonic() - specialist_started) * 1000))

        sections = []
        merged_receipts = []
        merged_source_groups = []
        merged_usage = []
        deployments = set()
        specialist_timings = []
        succeeded = 0
        first_error = None
        for target, outcome in zip(targets, outcomes, strict=True):
            if isinstance(outcome, BaseException):
                # gather(return_exceptions=True) also returns a cancelled branch as a result rather than raising it.
                problem = outcome if isinstance(outcome, Exception) else RuntimeError("specialist_cancelled")
                LOGGER.warning(json.dumps({"event": "workbench_multi_specialist_failed", "specialist": target["id"],
                                           "error_type": type(outcome).__name__}))
                if first_error is None:
                    first_error = problem
                specialist_timings.append({
                    "id": target["id"],
                    "label": target["label"],
                    "elapsed_ms": specialist_ms,
                    "status": "failed",
                })
                sections.append(
                    f"### {target['label']}\n\n_Unavailable during this turn; ask this specialist directly if needed._"
                )
                continue
            _, deployment, branch_usage, status, text, output, branch_elapsed_ms, branch_error = outcome
            if branch_error is not None:
                LOGGER.warning(json.dumps({"event": "workbench_multi_specialist_failed", "specialist": target["id"],
                                           "error_type": type(branch_error).__name__}))
                if first_error is None:
                    first_error = branch_error
                specialist_timings.append({
                    "id": target["id"],
                    "label": target["label"],
                    "elapsed_ms": branch_elapsed_ms,
                    "status": "failed",
                })
                sections.append(
                    f"### {target['label']}\n\n_Unavailable during this turn; ask this specialist directly if needed._"
                )
                continue
            if deployment:
                deployments.add(deployment)
            merged_usage.extend(branch_usage)
            if status != "completed" or not isinstance(text, str) or not text.strip():
                specialist_timings.append({
                    "id": target["id"],
                    "label": target["label"],
                    "elapsed_ms": branch_elapsed_ms,
                    "status": "incomplete",
                })
                sections.append(
                    f"### {target['label']}\n\n_Did not return a complete answer during this turn._"
                )
                continue
            if len(json.dumps(output).encode("utf-8")) > 524288:
                return None, "response_too_large"
            branch_receipts = execution_receipts(output, effective_tool_bindings(target))
            merged_receipts.extend(branch_receipts)
            merged_source_groups.append(extract_sources(output, branch_receipts))
            if not target.get("preview") and "foundry_target" not in target and not CREATED_ID.fullmatch(target["id"]):
                cleaned = collapse_duplicate_hosted_reply(text, output)
                if cleaned != text:
                    text = cleaned
            specialist_timings.append({
                "id": target["id"],
                "label": target["label"],
                "elapsed_ms": branch_elapsed_ms,
                "status": "completed",
            })
            sections.append(f"### {target['label']}\n\n{text.strip()}")
            succeeded += 1

        if succeeded == 0:
            if first_error is not None:
                raise first_error
            return None, "incomplete_response"

        labels = [target["label"] for target in targets]
        header = f"**Multi-specialist review** — coordinated across {self._join_labels(labels)}."
        combined_text = header + "\n\n" + "\n\n---\n\n".join(sections)
        if (
            len(combined_text) > 100000
            or len(merged_receipts) > 32
            or any(len(receipt["output"] or "") > 100000 for receipt in merged_receipts)
        ):
            return None, "response_too_large"

        elapsed_ms = max(0, round((time.monotonic() - started) * 1000))
        result = {
            "request_id": request_id,
            "status": "completed",
            "agent": AUTO_AGENT_ID,
            "text": combined_text,
            "receipts": merged_receipts,
            "sources": merge_sources(merged_source_groups),
            "elapsed_ms": elapsed_ms,
            "timings": self._build_timings(
                elapsed_ms,
                triage_ms=decision.elapsed_ms,
                specialist_ms=specialist_ms,
                specialists=specialist_timings,
            ),
            "usage": summarize_usage(merged_usage),
            "routing": decision.public_payload(),
        }
        if len(deployments) == 1 and merged_usage:
            result["model_observation"] = model_observation(next(iter(deployments)), merged_usage)
        return result, None

    async def respond_auto(self, request, prompt, thread=None, *, registry):
        request_id = request.state.request_id
        started = time.monotonic()
        decision = await classify_and_route(
            prompt, registry=registry, settings=self.settings,
            gateway=self.gateway, budgets=self.budgets, request_id=request_id,
            timeout_seconds=self.settings.triage_timeout,
        )
        self._record_turn_timings(request, triage_ms=decision.elapsed_ms)
        if decision.action == "clarify":
            return JSONResponse(
                self._clarify_result(request_id, started, decision),
                headers={"X-Correlation-ID": request_id},
            )
        if decision.action == "multi":
            wait = self._admit_multi_targets(decision.targets, prompt)
            if wait:
                return self.busy(request, wait)
            try:
                result, error_code = await self._run_multi_specialists(request_id, started, decision, prompt, thread)
                if error_code is not None:
                    return self.error(request, 502, error_code)
                self._record_turn_timings(
                    request,
                    triage_ms=decision.elapsed_ms,
                    specialist_ms=result["timings"].get("specialist_ms"),
                )
                return JSONResponse(result, headers={"X-Correlation-ID": request_id})
            except Exception as problem:
                status_code, code, retry_after = self._classify_failure(request, problem)
                if retry_after is not None:
                    return self.busy(request, retry_after)
                return self.error(request, status_code, code)
        target = decision.target
        deployment, template_id = self.deployment_for(target), target.get("template_id")
        wait = self.budgets.try_admit(deployment, template_id, input_tokens=estimate_input_tokens(prompt))
        if wait:
            LOGGER.info(json.dumps({"event": "workbench_model_busy", "deployment": deployment,
                                    "template_id": template_id, "retry_after": wait}))
            return self.busy(request, wait)
        return await self.respond(
            request, target, prompt, thread,
            routing=decision.public_payload(), started=started, triage_ms=decision.elapsed_ms,
        )

    async def evaluation_agent(self, agent_id):
        """The configured or ready created agent a Lab evaluation may call, or None. Auto-route is not an agent."""
        agent = self.registry.get(agent_id)
        if agent is not None:
            return agent
        try:
            return await self.created_agents.resolve_agent(agent_id)
        except Exception:
            return None

    async def evaluation_turn(self, agent, prompt):
        """One fresh single-turn call for a Lab evaluation. Returns the reply and its usage records.

        The model-busy check runs first (a ModelBudgetWait means no call was made). Failures other than
        ModelBudgetWait are raised as they are; the caller classifies them and never logs their text.
        """
        deployment = self.deployment_for(agent)
        if not agent.get("preview"):
            wait = self.budgets.try_admit(deployment, agent.get("template_id"), input_tokens=estimate_input_tokens(prompt))
            if wait:
                raise ModelBudgetWait(wait)
        usage, started = [], time.monotonic()
        async with asyncio.timeout(self.settings.timeout):
            call = self.gateway.preview if agent.get("preview") else self.gateway.review
            options = self._call_options(agent, deployment, None, usage, routing_mode="single")
            if agent.get("simulation"):
                options["instructions"] = demo_policy(PROMPT_ONLY_ID) + agent["instructions"]
            status, text, output = await call(agent, prompt, **options)
        if status == "completed" and (not isinstance(text, str) or not text.strip()):
            # The agent finished and said nothing: its answer, not an incomplete call.
            raise EvaluationTurnFailed("empty_response")
        result, error_code = self._finalize_result("evaluation", started, agent, deployment, usage, status, text, output)
        if error_code is not None:
            raise EvaluationTurnFailed(error_code)
        return {"text": result["text"], "receipts": result["receipts"], "elapsed_s": result["elapsed_ms"] / 1000,
                "usage": usage, "deployment": deployment,
                # In memory only, for optional quality scores (benchmark_core.evaluators); never logged or saved.
                "tool_items": evaluators.tool_items(output)}

    async def respond(
        self, request, agent, prompt, thread=None, model=None,
        *, routing=None, started=None, triage_ms=None,
    ):
        request_id = request.state.request_id
        started = time.monotonic() if started is None else started
        usage = []
        deployment = model if model is not None else self.deployment_for(agent)
        self._record_turn_agent(request, agent)
        specialist_started = time.monotonic()
        routing_mode = routing.get("action") if isinstance(routing, dict) else "single"
        try:
            async with asyncio.timeout(self.settings.timeout):
                call = self.gateway.preview if agent.get("preview") else self.gateway.review
                options = self._call_options(agent, deployment, thread, usage, model=model, routing_mode=routing_mode)
                status, text, output = await call(agent, prompt, **options)
            specialist_ms = max(0, round((time.monotonic() - specialist_started) * 1000))
            self._record_turn_timings(request, triage_ms=triage_ms, specialist_ms=specialist_ms)
            result, error_code = self._finalize_result(
                request_id, started, agent, deployment, usage, status, text, output,
                routing=routing, triage_ms=triage_ms, specialist_ms=specialist_ms,
            )
            if error_code is not None:
                return self.error(request, 502, error_code)
            return JSONResponse(result, headers={"X-Correlation-ID": request_id})
        except Exception as problem:
            self._record_turn_timings(
                request,
                triage_ms=triage_ms,
                specialist_ms=max(0, round((time.monotonic() - specialist_started) * 1000)),
            )
            status_code, code, retry_after = self._classify_failure(request, problem)
            if retry_after is not None:
                return self.busy(request, retry_after)
            return self.error(request, status_code, code)

    async def stream_respond(self, request, agent, prompt, thread=None, model=None, lease=None, *, registry=None):
        request_id = request.state.request_id
        started = time.monotonic()
        usage = []
        queue = asyncio.Queue()
        done_sentinel = object()
        outcome = "cancelled"
        chunks = 0

        streamed_deltas = []
        active_preview = bool(agent.get("preview")) if isinstance(agent, dict) else False

        async def on_event(payload):
            event_type = payload.get("type") if isinstance(payload, dict) else None
            if event_type == "reset":
                streamed_deltas.clear()
            elif event_type == "delta" and isinstance(payload.get("text"), str):
                chunk = payload["text"]
                if not active_preview and streamed_deltas and len(chunk) >= 24:
                    accumulated = "".join(streamed_deltas)
                    if chunk == accumulated or (chunk.strip() and chunk.strip() == accumulated.strip()):
                        return
                streamed_deltas.append(chunk)
            await queue.put(("event", payload))

        async def run_turn():
            nonlocal active_preview
            triage_ms = None
            specialist_started = None
            try:
                target = agent
                routing = None
                if registry is not None:
                    await on_event({"type": "status", "phase": "routing", "detail": "Choosing the best specialist..."})
                    decision = await classify_and_route(
                        prompt, registry=registry, settings=self.settings,
                        gateway=self.gateway, budgets=self.budgets, request_id=request_id,
                        timeout_seconds=self.settings.triage_timeout,
                    )
                    triage_ms = decision.elapsed_ms
                    self._record_turn_timings(request, triage_ms=triage_ms)
                    routing = decision.public_payload()
                    await on_event({"type": "status", **decision.status_payload()})
                    if decision.action == "clarify":
                        clarify_result = self._clarify_result(request_id, started, decision)
                        await on_event({"type": "delta", "text": clarify_result["text"]})
                        await queue.put(("done", clarify_result))
                        return
                    if decision.action == "multi":
                        wait = self._admit_multi_targets(decision.targets, prompt)
                        if wait:
                            raise ModelBudgetWait(wait)
                        multi_result, error_code = await self._run_multi_specialists(
                            request_id, started, decision, prompt, thread,
                        )
                        if error_code is not None:
                            await queue.put(("error", {"error": error_code, "request_id": request_id, "status": 502}))
                        else:
                            self._record_turn_timings(
                                request,
                                triage_ms=triage_ms,
                                specialist_ms=multi_result["timings"].get("specialist_ms"),
                            )
                            await on_event({"type": "delta", "text": multi_result["text"]})
                            await queue.put(("done", multi_result))
                        return
                    target = decision.target
                    active_preview = bool(target.get("preview"))
                    deployment = self.deployment_for(target)
                    template_id = target.get("template_id")
                    wait = self.budgets.try_admit(deployment, template_id, input_tokens=estimate_input_tokens(prompt))
                    if wait:
                        LOGGER.info(json.dumps({"event": "workbench_model_busy", "deployment": deployment,
                                                "template_id": template_id, "retry_after": wait}))
                        raise ModelBudgetWait(wait)
                else:
                    active_preview = bool(target.get("preview"))
                    deployment = model if model is not None else self.deployment_for(target)
                self._record_turn_agent(request, target)
                specialist_started = time.monotonic()
                routing_mode = routing.get("action") if isinstance(routing, dict) else "single"
                async with asyncio.timeout(self.settings.timeout):
                    call = self.gateway.preview if target.get("preview") else self.gateway.review
                    options = self._call_options(
                        target, deployment, thread, usage, model=model, on_event=on_event, routing_mode=routing_mode,
                    )
                    status, text, output = await call(target, prompt, **options)
                specialist_ms = max(0, round((time.monotonic() - specialist_started) * 1000))
                self._record_turn_timings(request, triage_ms=triage_ms, specialist_ms=specialist_ms)
                result, error_code = self._finalize_result(
                    request_id, started, target, deployment, usage, status, text, output,
                    routing=routing, triage_ms=triage_ms, specialist_ms=specialist_ms,
                )
                if error_code is not None:
                    await queue.put(("error", {"error": error_code, "request_id": request_id, "status": 502}))
                else:
                    if not target.get("preview") and streamed_deltas:
                        streamed_text = "".join(streamed_deltas)
                        if (
                            streamed_text.strip() != result["text"].strip()
                            and collapse_duplicate_hosted_reply(streamed_text) == result["text"]
                        ):
                            await queue.put(("event", {"type": "reset"}))
                            await queue.put(("event", {"type": "delta", "text": result["text"]}))
                    await queue.put(("done", result))
            except Exception as problem:
                if specialist_started is not None:
                    self._record_turn_timings(
                        request,
                        triage_ms=triage_ms,
                        specialist_ms=max(0, round((time.monotonic() - specialist_started) * 1000)),
                    )
                status_code, code, retry_after = self._classify_failure(request, problem)
                payload = {"error": code, "request_id": request_id, "status": status_code}
                if retry_after is not None:
                    payload["retry_after"] = retry_after
                await queue.put(("error", payload))
            finally:
                await queue.put((done_sentinel, None))

        worker = asyncio.create_task(run_turn())
        try:
            yield format_sse("start", {"request_id": request_id})
            while True:
                try:
                    kind, payload = await asyncio.wait_for(queue.get(), timeout=self.STREAM_KEEPALIVE_SECONDS)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if kind is done_sentinel:
                    break
                if kind == "event":
                    event_type = payload["type"]
                    if event_type == "delta":
                        chunks += 1
                        yield format_sse("delta", {"text": payload["text"]})
                    elif event_type == "status":
                        yield format_sse("status", {k: v for k, v in payload.items() if k != "type"})
                    elif event_type == "reset":
                        yield format_sse("reset", {})
                elif kind == "done":
                    outcome = "completed"
                    yield format_sse("done", payload)
                elif kind == "error":
                    outcome = payload["error"]
                    yield format_sse("error", payload)
        finally:
            if not worker.done():
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
            if lease is not None:
                lease.release()
            LOGGER.info(json.dumps({
                "event": "workbench_review_stream",
                "request_id": request_id,
                "outcome": outcome,
                "chunks": chunks,
                **getattr(request.state, "turn_agent", {}),
                **getattr(request.state, "failure", {}),
                **getattr(request.state, "turn_timings", {}),
                "elapsed_ms": round((time.monotonic() - started) * 1000),
            }))
