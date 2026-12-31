"""Draft benchmark questions with the Lab's model, for a person to approve (roadmap S16, #912).

No route of its own: drafting answers `POST /api/agent-test-cases?for=benchmark` (design_loop.py's existing
case-drafting route), and its status rides on `GET /api/benchmark-suites` as `drafting`. One model call proposes
questions from an agent's instructions and tools, each with a reason, and returns them to the browser. Nothing is
stored and nothing runs: a person approves, edits or rejects each question, and only approved questions are saved, as
a benchmark suite (benchmark_suites.py), which a run then asks by reference.

The model writes cases in draft_cases.py's narrow form (an input, a rubric and literal checks, never patterns), and
draft_cases.py validates them. A proposal's expected point is the first exact string the case's checks expect that
the agent's instructions or the question give, by draft_revision.py's test-fact rule: words containing a digit (an
id, an amount, a date) that appear in neither are a fact the model made up, which no agent could be expected to say.

Drafting is billable and the server accounts for it alone. Each person has a daily drafting allowance equal to the
run cost cap. Before the call is sent, its worst case is priced from the actual request (each UTF-8 byte at most one
input token, and output capped with `max_output_tokens`) and reserved against that allowance, together with
everything already drafted today and any draft still in flight. Afterwards the reservation settles to the measured
cost, or keeps the worst case when the cost can't be known, including a timeout after sending. The ledger is held in
memory and holds amounts only. Logs carry counts, never the instructions, questions or the model's reply.
"""
import asyncio
import datetime
import json
import logging
import threading
import time
from dataclasses import dataclass

from fastapi import Request
from fastapi.responses import JSONResponse

from agent_templates import TEMPLATES
from benchmark_core import datasets, pricing, suites
from customer_endpoints import PREFIX as ENDPOINT_PREFIX
from draft_cases import (CASE_WRITER_INSTRUCTIONS, MAX_CASES, MIN_CASES, CaseDraftError, case_prompt,
                         parse_cases)
from draft_revision import is_test_fact, squash
from lab_evaluations import FOUNDRY_PREFIX, IMPORTED
from library_preview import DESIGNER_ID, preview_agent, summarize_usage
from model_budget import ModelBudgetWait, estimate_input_tokens
from request_fields import field_paths
from request_guard import (RateGate, RequestRejected, is_content_filter_error, read_json_body, record_request_failure,
                           request_allowed)
from usage_limits import Denial, caller_key

LOGGER = logging.getLogger("uvicorn.error")

MAX_BODY_BYTES = 16384
REQUEST_KEYS = frozenset({"agent", "confirmCost", "instructions"})
REQUEST_FIELDS = field_paths(REQUEST_KEYS)
MIN_SOURCE_CHARACTERS, MAX_SOURCE_CHARACTERS = 10, 4000
# Sent as max_output_tokens: a draft's reply, reasoning included, can't be longer, so its cost has a ceiling.
DRAFT_OUTPUT_TOKENS = 4000
# Added to the request's UTF-8 size for message framing the payload's JSON doesn't show.
FRAMING_TOKENS = 256
# For the estimate shown before an agent is chosen: the most tools whose names the prompt lists.
ESTIMATE_TOOL_NAMES = 32
SOURCE_METADATA = "ai-draft"
DRAFTER_NOTE = (
    " These cases become benchmark questions for a person to review. Keep every input under 900 characters. "
    "Each must_include entry is checked as exact words the answer must contain, ignoring capitalization, with no "
    "judge: put first the most important short literal word or phrase (one to five words) that any good answer "
    "would contain word for word, such as 30 days, a ticket id or a product name. Never write a description of "
    "the answer, such as Offers a refund and asks for a photo; a good answer would not contain it and would fail. "
    "If no exact words would fit, leave must_include out. Only use facts, ids, amounts and dates that appear in "
    "the agent's instructions or in the input itself. Write the rubric so it says why a good answer contains those "
    "exact words."
)
GUIDANCE_LABELS = (("input", "What it receives"), ("output", "What it returns"), ("limits", "Its limits"),
                   ("delegation", "What it leaves to people"))
UNGROUNDED = "its expected words are a fact (a number, id or date) the agent's instructions don't give"
MALFORMED = "it is not in the form a question needs"

MESSAGES = {
    "request_not_allowed": "This request was not allowed.",
    "not_enabled": "Drafting questions is not turned on in this Lab. A Lab admin can turn it on.",
    "paused": "The Lab is paused, so nothing can be drafted right now.",
    "entra_signin_required": "Sign in to draft questions.",
    "invalid": "Choose an agent and confirm the cost to draft questions.",
    "needs_instructions": ("The Lab can't read this agent's instructions. Paste them (10 to 4000 characters) to "
                           "draft questions."),
    "unknown_agent": "That agent can't be found. Choose it again.",
    "no_list_price": "The drafting model has no list price, so its cost can't be capped. Nothing was sent.",
    "over_budget": "This draft could take your drafting spend today over its daily allowance. Nothing was sent.",
    "busy": "The Lab is busy. Try again in a minute.",
    "daily_budget": "Today's turn budget is used up, so nothing was drafted.",
    "timeout": "Drafting took too long. Nothing was saved. Its cost still counts. Try again.",
    "content_filtered": "The model's content filter stopped this draft. Nothing was saved.",
    "backend_unavailable": "The model could not be reached. Nothing was saved. Try again.",
    "incomplete_response": "The model's reply was incomplete. Nothing was saved. Try again.",
    "response_too_large": "The model's reply was too large to use. Nothing was saved.",
    "cases_unusable": "The model's reply had too few usable questions. Its cost still counts. Try again.",
}


def utc_today():
    return datetime.datetime.now(datetime.timezone.utc).date()


@dataclass
class Reservation:
    caller: str
    day: datetime.date
    usd: float


class DraftLedger:
    """Each person's drafting spend today: settled drafts plus the worst case of drafts in flight. Amounts only.

    `reserve` checks and holds a draft's worst case in one step, so drafts at the same moment can't each see room
    the other is about to use. `settle` replaces the hold with what the draft counts."""

    def __init__(self, today=utc_today):
        self.today, self.lock, self.days = today, threading.Lock(), {}

    def _bucket(self, caller):
        day = self.today()
        if self.days.get("day") != day:
            self.days = {"day": day, "callers": {}}
        return day, self.days["callers"].setdefault(caller, {"settled": 0.0, "held": 0.0})

    def used(self, caller):
        with self.lock:
            _, bucket = self._bucket(caller)
            return round(bucket["settled"] + bucket["held"], 6)

    def reserve(self, caller, usd, allowance):
        """A Reservation, or None when `usd` more would go over `allowance` today."""
        with self.lock:
            day, bucket = self._bucket(caller)
            if bucket["settled"] + bucket["held"] + usd > allowance + 1e-12:
                return None
            bucket["held"] += usd
            return Reservation(caller, day, usd)

    def settle(self, reservation, usd):
        """Count `usd` (0 when nothing was sent) in place of the reservation's hold."""
        with self.lock:
            day, bucket = self._bucket(reservation.caller)
            if reservation.day == day:
                bucket["held"] = max(0.0, bucket["held"] - reservation.usd)
                bucket["settled"] += usd


class DraftRefused(Exception):
    """Raised before the model call is sent; nothing was dispatched."""

    def __init__(self, code, **extra):
        super().__init__(code)
        self.code, self.extra = code, extra


def input_token_bound(payload):
    """At most this many input tokens: a token is at least one UTF-8 byte, and the JSON only adds bytes."""
    return len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) + FRAMING_TOKENS


def worst_case_usd(prices, deployment, input_tokens, output_tokens=DRAFT_OUTPUT_TOKENS, candidates=None):
    """The most one call could cost at list price, or None when a model it could use has no price.

    A router is bounded by the same models a routed call's ceiling uses (`pricing.ceiling_models`): its verified
    model list when configured (WORKBENCH_ROUTER_MODELS, #992), else every model in the price list."""
    routed = pricing.is_router(deployment)
    models = pricing.ceiling_models(prices, candidates) if routed else [deployment]
    costs = [pricing.call_cost(prices, model, input_tokens, 0, output_tokens, routed=routed) for model in models]
    return max(costs) if costs and None not in costs else None


def request_payload(prompt):
    """What run_preview sends the designer model, which has no tools."""
    return {"instructions": CASE_WRITER_INSTRUCTIONS + DRAFTER_NOTE, "input": [{"role": "user", "content": prompt}],
            "tools": []}


def tool_names(agent):
    tools = agent.get("tools") or {}
    names = tools.keys() if isinstance(tools, dict) else [tool.get("name") for tool in tools if isinstance(tool, dict)]
    return sorted(name for name in names if isinstance(name, str) and name and name != "search_policy_guidance")


def lab_agent_source(agent):
    """What the drafter reads about a Lab agent: a library template's instructions, or the agent's published role."""
    template = TEMPLATES.get(agent.get("template_id"))
    if str(agent.get("id", "")).startswith("library-") and template and template.get("instructions"):
        return template["instructions"].strip()
    guidance = agent.get("guidance") if isinstance(agent.get("guidance"), dict) else {}
    lines = [f"{agent.get('label', 'The agent')}: {agent.get('description', '')}".strip()]
    lines += [f"{label}: {guidance[key].strip()}" for key, label in GUIDANCE_LABELS
              if isinstance(guidance.get(key), str) and guidance[key].strip()]
    text = "\n".join(lines)
    return text if len(text) >= MIN_SOURCE_CHARACTERS else None


def proposals_from(cases, source):
    """Draft cases as suite questions with a reason each. Returns (proposals, rejected).

    A case in the wrong shape is rejected, never raised. Its expected point is the first word or phrase the checks
    expect that isn't a made-up fact (draft_revision.is_test_fact) missing from both the source and the question, and
    doesn't open with a verb describing the answer (suites.starts_by_describing), since it's matched literally. A
    case whose only expected words are such descriptions keeps its question with no expected point. Long phrases
    that only might be descriptions are kept; the review page warns about them."""
    known = squash(source)
    proposals, rejected = [], []
    for case in cases:
        identifier = case.get("id") if isinstance(case, dict) and isinstance(case.get("id"), str) else "case"
        checks = case.get("checks") if isinstance(case, dict) else None
        expected = checks.get("must_include", []) if isinstance(checks, dict) else None
        if (not isinstance(case, dict) or not all(isinstance(case.get(key), str) for key in ("input", "rubric",
                                                                                              "category"))
                or not isinstance(expected, list) or not all(isinstance(item, str) for item in expected)):
            rejected.append({"id": identifier, "problems": [MALFORMED]})
            continue
        question = case["input"].strip()
        points = [item.strip() for item in expected if item.strip()]
        grounded = [point for point in points
                    if not is_test_fact(point) or squash(point) in known or squash(point) in squash(question)]
        if points and not grounded:
            rejected.append({"id": identifier, "problems": [UNGROUNDED]})
            continue
        point = next((item for item in grounded if not suites.starts_by_describing(item)), "")
        candidate = suites.make_case(question, point, {"category": case["category"], "source": SOURCE_METADATA})
        try:
            suites.check_cases([candidate])
        except suites.SuiteError:
            rejected.append({"id": identifier, "problems": ["it does not fit a benchmark suite's limits"]})
            continue
        proposals.append({"id": identifier, "category": case["category"], "question": candidate["inputs"]["question"],
                          "expectedPoint": point, "reason": case["rubric"].strip()})
    return proposals, rejected


class BenchmarkDrafts:
    """Answers design_loop's `POST /api/agent-test-cases?for=benchmark` and the suite list's `drafting` status."""

    def __init__(self, settings, gateway, gate, budgets, limits, *, resolve_agent, retry_after_seconds,
                 ledger=None, prices=None):
        self.settings, self.gateway, self.gate, self.budgets, self.limits = settings, gateway, gate, budgets, limits
        self.resolve_agent, self.retry_after_seconds = resolve_agent, retry_after_seconds
        self.ledger = ledger or DraftLedger()
        self.prices = prices if prices is not None else datasets.load_json(datasets.PRICES_PATH)
        self.writer = preview_agent(DESIGNER_ID, include_unfinished=False)

    @staticmethod
    def fail(request, status, code, *, retry_after=None, **extra):
        request.state.error_code = code
        return JSONResponse(
            {"error": {"code": code, "message": MESSAGES[code], **extra}, "request_id": request.state.request_id},
            status_code=status, headers=None if retry_after is None else {"Retry-After": str(retry_after)})

    @property
    def enabled(self):
        return self.settings.benchmark_drafting_enabled and not self.settings.paused

    @property
    def allowance(self):
        """Each person's drafting spend per UTC day, the same as one run's cost cap."""
        return self.settings.lab_evaluation_cap_usd

    def deployment(self):
        return self.settings.creation.model_for(self.writer["model_profile"])

    def worst_case(self, deployment, input_tokens):
        """`worst_case_usd` bounded by the deployment's verified router model list, when configured (#992)."""
        candidates = pricing.router_models_for(getattr(self.settings, "router_models", None), deployment)
        return worst_case_usd(self.prices, deployment, input_tokens, candidates=candidates)

    def estimate(self):
        """One draft's cost before an agent is chosen: likely, and at most for the largest request the Lab sends."""
        largest = case_prompt("\U0001F600" * MAX_SOURCE_CHARACTERS,
                              {"tools": [{"name": "t" * 64} for _ in range(ESTIMATE_TOOL_NAMES)]})
        likely = pricing.estimate(self.prices, self.deployment(), 1, output_tokens=DRAFT_OUTPUT_TOKENS,
                                  candidates=pricing.router_models_for(getattr(self.settings, "router_models", None),
                                                                       self.deployment()))
        return {"calls": 1, "usdLikely": likely["usdLikely"],
                "usdAtMost": self.worst_case(self.deployment(), input_token_bound(request_payload(largest))),
                "maxOutputTokens": DRAFT_OUTPUT_TOKENS}

    def caller(self, request):
        """The signed-in person's caller key, or None. Never the shared anonymous caller."""
        if not self.settings.entra_auth.enabled or self.settings.entra_auth.authenticated_principal(request) is None:
            return None
        return caller_key(self.settings.entra_auth, request)

    def status_for(self, request):
        """The suite list's `drafting` object: whether the Lab offers drafting, and what a draft could cost."""
        result = {"enabled": self.enabled, "configured": self.settings.benchmark_drafting_enabled,
                  "allowanceUsd": self.allowance, "maxProposals": MAX_CASES,
                  "maxInstructionCharacters": MAX_SOURCE_CHARACTERS}
        if self.enabled:
            result["estimate"] = self.estimate()
            caller = self.caller(request)
            if caller is not None:
                result["todayUsd"] = self.ledger.used(caller)
        else:
            result["reason"] = MESSAGES["not_enabled" if not self.settings.benchmark_drafting_enabled else "paused"]
        return result

    async def source_for(self, data):
        """(instructions, tool names) the drafter reads, or an error code."""
        agent_id, pasted = data["agent"], data.get("instructions")
        if pasted is not None:
            if (not isinstance(pasted, str) or not MIN_SOURCE_CHARACTERS <= len(pasted.strip()) <= MAX_SOURCE_CHARACTERS
                    or suites.CONTROL.search(pasted)):
                return None, "needs_instructions"
        if agent_id == IMPORTED or agent_id.startswith((FOUNDRY_PREFIX, ENDPOINT_PREFIX)):
            # The Lab holds no instructions for these, so the person supplies them. Their tools aren't known.
            return ((pasted.strip(), ()), None) if pasted is not None else (None, "needs_instructions")
        if pasted is not None:
            return None, "invalid"
        try:
            agent = await self.resolve_agent(agent_id)
        except Exception:
            agent = None
        if not agent:
            return None, "unknown_agent"
        source = lab_agent_source(agent)
        if source is None:
            return None, "needs_instructions"
        return (source[:MAX_SOURCE_CHARACTERS], tuple(tool_names(agent))), None

    def spend(self, caller, measured, counted):
        return {"usd": None if measured is None else round(measured, 6), "countedUsd": round(counted, 6),
                "todayUsd": self.ledger.used(caller), "allowanceUsd": self.allowance}

    async def draft(self, request: Request):
        if not request_allowed(request, self.settings.origins):
            return self.fail(request, 403, "request_not_allowed")
        if self.settings.paused:
            return self.fail(request, 409, "paused")
        if not self.settings.benchmark_drafting_enabled:
            return self.fail(request, 409, "not_enabled")
        caller = self.caller(request)
        if caller is None:
            # The allowance and the turn belong to one signed-in person.
            return self.fail(request, 403, "entra_signin_required")
        try:
            data = json.loads(await read_json_body(request, MAX_BODY_BYTES, wrong_type=(400, "invalid")))
        except (RequestRejected, ValueError, UnicodeError):
            return self.fail(request, 400, "invalid")
        if (not isinstance(data, dict) or not {"agent", "confirmCost"} <= set(data) <= REQUEST_KEYS
                or not isinstance(data["agent"], str) or not 1 <= len(data["agent"]) <= 200
                or data["confirmCost"] is not True):
            return self.fail(request, 400, "invalid")
        found, problem = await self.source_for(data)
        if problem is not None:
            return self.fail(request, 400 if problem != "unknown_agent" else 404, problem)
        instructions, tools = found
        prompt = case_prompt(instructions, {"tools": [{"name": name} for name in tools]})
        if self.worst_case(self.deployment(), input_token_bound(request_payload(prompt))) is None:
            return self.fail(request, 409, "no_list_price")
        denial = self.limits.check(caller)
        if denial is not None:
            return self.fail(request, 429, "daily_budget", retry_after=denial.retry_after)
        if not self.gate.try_admit():
            return self.fail(request, 429, "busy", retry_after=60)
        async with self.gate.slots:
            charge = self.limits.try_charge(caller)
            if isinstance(charge, Denial):
                return self.fail(request, 429, "daily_budget", retry_after=charge.retry_after)
            held, usage, started = [], [], time.monotonic()
            try:
                reply, problem, retry = await self.ask(request, prompt, usage, caller, held)
            finally:
                # Whatever happened, a sent call counts: measured, or its worst case when the cost is unknown.
                measured = pricing.conversation_cost(self.prices, self.deployment(), usage) if usage else None
                counted = None
                if held:
                    counted = measured if measured is not None else held[0].usd
                    self.ledger.settle(held[0], counted)
            if not held:
                # Nothing was sent, so the turn goes back to the day's budget.
                self.limits.refund(charge)
            elapsed = round((time.monotonic() - started) * 1000)
        spend = self.spend(caller, measured, counted) if held else None
        if problem is not None:
            LOGGER.info(json.dumps({"event": "workbench_benchmark_draft_failed", "error_code": problem.code,
                                    "billed": bool(held)}))
            status = {"busy": 429, "over_budget": 429, "no_list_price": 409, "content_filtered": 400,
                      "timeout": 504}.get(problem.code, 502)
            extra = {**problem.extra, **({"spend": spend} if spend else {})}
            return self.fail(request, status, problem.code, retry_after=retry, **extra)
        try:
            cases, dropped = parse_cases(reply, tools, allow_empty_checks=True)
            proposals, unfit = proposals_from(cases, instructions)
        except (CaseDraftError, TypeError, AttributeError, KeyError, ValueError):
            proposals, dropped, unfit = [], [], []
        if len(proposals) < MIN_CASES:
            LOGGER.info(json.dumps({"event": "workbench_benchmark_draft_failed", "error_code": "cases_unusable",
                                    "billed": True, "proposals": len(proposals)}))
            return self.fail(request, 502, "cases_unusable", spend=spend)
        LOGGER.info(json.dumps({"event": "workbench_benchmark_drafted", "proposals": len(proposals),
                                "dropped": len(dropped) + len(unfit), "tools": len(tools),
                                "cost_known": measured is not None}))
        return {"requestId": request.state.request_id, "proposals": proposals,
                "dropped": [{"id": item["id"], "problems": item["problems"]} for item in dropped + unfit],
                "spend": spend, "usage": summarize_usage(usage), "elapsedMs": elapsed}

    async def ask(self, request, prompt, usage, caller, held):
        """(reply text, None, None) or (None, DraftRefused, retry after) for one model call by the drafting model.

        The worst case is reserved inside the gateway's last step before sending, from the request it sends; a
        reservation in `held` means the call was dispatched."""
        deployment = self.deployment()

        def admit_model_call(payload):
            if held:
                raise DraftRefused("incomplete_response")  # The designer has no tools: never a second call.
            wait = self.budgets.try_admit(deployment, self.writer["template_id"],
                                          input_tokens=estimate_input_tokens(payload))
            if wait:
                raise ModelBudgetWait(wait)
            worst = self.worst_case(deployment, input_token_bound(payload))
            if worst is None:
                raise DraftRefused("no_list_price")
            reservation = self.ledger.reserve(caller, worst, self.allowance)
            if reservation is None:
                raise DraftRefused("over_budget", worstCaseUsd=pricing.round_up(worst, 6), todayUsd=self.ledger.used(caller),
                                   allowanceUsd=self.allowance)
            held.append(reservation)

        try:
            async with asyncio.timeout(self.settings.timeout):
                status, text, output = await self.gateway.preview(
                    self.writer, prompt, usage=usage, admit_model_call=admit_model_call,
                    instructions=CASE_WRITER_INSTRUCTIONS + DRAFTER_NOTE, max_output_tokens=DRAFT_OUTPUT_TOKENS)
        except DraftRefused as problem:
            return None, problem, None
        except ModelBudgetWait as problem:
            return None, DraftRefused("busy"), problem.retry_after
        except TimeoutError as problem:
            record_request_failure(request, problem, "foundry")
            return None, DraftRefused("timeout"), None
        except Exception as problem:
            record_request_failure(request, problem, "foundry")
            if is_content_filter_error(problem):
                return None, DraftRefused("content_filtered"), None
            if getattr(problem, "status_code", None) == 429:
                return None, DraftRefused("busy"), self.retry_after_seconds(problem)
            return None, DraftRefused("backend_unavailable"), None
        if status != "completed" or not isinstance(text, str) or not text.strip():
            return None, DraftRefused("incomplete_response"), None
        if len(text) > 100000 or len(json.dumps(output).encode("utf-8")) > 524288:
            return None, DraftRefused("response_too_large"), None
        return text, None, None


def drafting_gate():
    """Drafting has its own small gate, apart from chat's: six calls a minute, two at a time per replica."""
    return RateGate(6, 2)
