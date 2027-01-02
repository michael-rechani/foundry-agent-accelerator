"""Evaluate an agent from the Lab: pick a test set, see the estimate, start a capped run, read the report.

A run asks one agent each question of a test set, one conversation at a time, scores each answer offline with the
same checks the experiment runner uses, and saves a report in the experiment-report format. Every conversation
counts as one turn in the Lab's daily budget, the pause switch refuses a start, and a run stops by itself when it
reaches its cost cap or the daily budget. A Lab admin turns running on
(WORKBENCH_LAB_EVALUATIONS_ENABLED); until then every read route works and a start is refused as `not_enabled`.

The agent's replies and the questions a person types are used only to score the answer. They are never logged or
saved: a saved report holds counts, timings, costs and plain reasons, and the failure reasons are built from a fixed
list of phrases, never from the reply.
"""
import asyncio
import datetime
import functools
import hashlib
import json
import logging
import math
import os
import re
import secrets
import time
import tempfile
import threading
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from azure.core import MatchConditions
from azure.core.exceptions import AzureError
from azure.cosmos import CosmosClient
from azure.cosmos.exceptions import CosmosBatchOperationError, CosmosHttpResponseError, CosmosResourceNotFoundError
from azure.identity import ManagedIdentityCredential
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from agent_availability import FoundryLink
from agent_creation import PROMPT_ONLY_PROFILE
from agent_runtime.demo_tools import PROMPT_ONLY_ID, create_demo_tools
from case_scoring import score
from evaluation_text import KeptText
from evaluation_capabilities import assess_foundry_version
from experiments_api import EvaluationReportsUnavailable, ExperimentReports, ReportError, reports_directory, validate_report
from foundry_reference import (
    FOUNDRY_AGENT_ID, FoundryDiscoveryError, HostedVersionUnverified, linked_id, project_key, released_version,
)
from intent_router import has_delegates
from library_preview import MAX_TOOL_ROUNDS, PREVIEW_AGENT, tool_specs
from library_rules import DEPLOYMENT_NAME
from model_budget import ModelBudgetWait, estimate_input_tokens
from request_fields import field_paths
from request_guard import RateGate, RequestRejected, is_content_filter_error, read_json_body, request_allowed
from usage_limits import ANONYMOUS_CALLER, Denial, caller_key
import evaluate_trends
import scoring_contract
import verdict_rules
from benchmark_core import datasets, evaluators, pricing, quick_check, runner, suites
from benchmark_core.comparison_cost import LAB_PRICE_FILE
import benchmark_suites
from benchmark_suites import SignInRequired, SuitesUnavailable
from benchmark_core.pricing import CALL_INPUT_TOKENS, CALL_OUTPUT_TOKENS, is_router  # noqa: F401
from benchmark_core.quick_check import HostedModelMismatch
from benchmark_core.results import Attempt, build_result
from benchmark_core.targets import (  # noqa: F401
    BLOCKED_REASON, EMPTY_ANSWER_REASON, INCOMPLETE_REASON, TOO_LARGE_REASON, UNANSWERED_CODES, TurnFailed,
    classify_failure,
)

LOGGER = logging.getLogger("uvicorn.error")

CASES_PATH = datasets.CASES_PATH
PRICES_PATH = datasets.PRICES_PATH
RUNS_DIR_ENV = "WORKBENCH_LAB_EVALUATION_RUNS_DIR"
RUNS_COSMOS_ENV = "WORKBENCH_LAB_EVALUATION_RUNS_COSMOS_CONTAINER"

DEFAULT_RUN_CAP_USD = 1.0
MAX_RUN_CAP_USD = 100.0
MAX_CUSTOM_QUESTIONS = quick_check.MAX_QUESTIONS
MAX_REPEATS = quick_check.MAX_REPEATS
# Run admission is separate from the evidence needed for a numeric verdict.
BENCHMARK_MIN_REPEATS = 3
MAX_QUESTION_CHARACTERS = quick_check.MAX_QUESTION_CHARACTERS
MAX_SAMPLES = 5
MAX_SAVED_RUNS = 20
MAX_BODY_BYTES = 131072
RUN_KEYS = frozenset({"agent", "testSetId", "customQuestions", "agentSource", "suite", "keepText", "repeats",
                      "benchmark", "qualityScores"})
AGENT_SOURCE_KEYS = frozenset({"name", "instructions"})
SUITE_REFERENCE_KEYS = frozenset({"id", "version", "fingerprint"})
# A custom question is a plain string or an object, so `customQuestions` itself holds text too.
RUN_FIELDS = field_paths(RUN_KEYS, {"customQuestions": quick_check.QUESTION_FIELDS, "agentSource": AGENT_SOURCE_KEYS,
                                    "suite": SUITE_REFERENCE_KEYS}) | {"customQuestions"}
# One Benchmark over several targets: the same questions, repeats and cap, run one target after another.
COMPARISON_KEYS = frozenset({"targets", "testSetId", "suite", "repeats", "baseline"})
COMPARISON_FIELDS = field_paths(COMPARISON_KEYS, {"suite": SUITE_REFERENCE_KEYS})
MIN_TARGETS, MAX_TARGETS = 2, 4
# A target that ended for one of these reasons doesn't stop the others: the problem was with that target.
TARGET_STOPS = frozenset({"busy", "unavailable", "unpriced_usage", "version_unverified"})
# The estimate assumes a typical call (benchmark_core.pricing). The cap counts measured cost, and this guess only
# where a cost is unknown.
FOUNDRY_OUTPUT_TOKENS = quick_check.OUTPUT_TOKENS
LIKELY_CALLS_WITH_TOOLS = quick_check.LIKELY_CALLS_WITH_TOOLS
MAX_CALLS_PER_TURN = MAX_TOOL_ROUNDS + 1
# A typical Quick Check call's (input, output) tokens, for "likely cost" when the target has no measured runs yet. The
# cap reservation ("most it could cost") still uses the full call size and output limit.
LIKELY_CALL_TOKENS = (1_500, 400)
# "Likely cost" from this target's own spend: its most recent finished runs whose every answer was priced.
MEASURED_RUNS = 5
BUSY_RETRIES = 3
MAX_BUSY_WAIT_SECONDS = 20
MAX_UNREACHED_IN_A_ROW = 2
# How long a judge read from the project is reused before the project's deployments are read again.
JUDGE_CACHE_SECONDS = 600

STANDARD, SAFETY, SAMPLES, CUSTOM = "standard", "safety", "samples", "custom"
IMPORTED = "imported-blueprint"
FOUNDRY_PREFIX = "foundry:"
FOUNDRY_QUICK_CHECK = scoring_contract.QUICK_CHECK_CONFIG
RUN_ID = re.compile(r"lab-run-[0-9]{14}-[0-9a-f]{6}\Z")
COMPARISON_ID = re.compile(r"lab-compare-[0-9]{14}-[0-9a-f]{6}\Z")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]")
ACTIVE = frozenset({"queued", "running"})
LEASE_SECONDS = 30
HEARTBEAT_SECONDS = 3
DEFAULT_ACTIVE_RUNS = 3
DEFAULT_ACTIVE_RUNS_PER_CALLER = 1

OUTPUT_LIMIT_REASON = quick_check.OUTPUT_LIMIT_REASON
INCONCLUSIVE_LIMIT = quick_check.INCONCLUSIVE_LIMIT
BLOCKED_LIMIT = (
    "A question the platform's content filter rejected is not a pass and not an agent failure: the agent never "
    "answered it. It is listed in the failed cases as blocked and counts as not passed in the pass rate, so read "
    "the pass rate with that in mind."
)
GENERIC_REASON = "the answer broke a rule for this case"

# entra_signin_required is shared with saved suites, so kept text gives its own words for it.
TEXT_SIGNIN_MESSAGE = "Sign in to keep question and answer text. It is kept only for the person who ran the check."
MESSAGES = {
    "not_enabled": "Running evaluations is not turned on yet. A Lab admin enables running.",
    "paused": "The Lab is paused, so it is not running evaluations right now. Try again later.",
    "over_budget": "There is not enough of today's budget left for this run.",
    "no_list_price": "This agent's model has no list price, so the cost cap can't be enforced. Nothing was run.",
    "busy": "You already have a run in progress, or all Lab run slots are in use. Wait or stop an active run.",
    "invalid": "That request can't be run. Check the agent, the test set and the questions.",
    "not_found": "That run was not found.",
    "text_retention_off": "Keeping question and answer text is turned off in this Lab.",
    "quality_off": "Quality scores are turned off in this Lab.",
    "quality_unavailable": ("Quality scores need a judge: a listed-price chat model deployment in the connected "
                            "Foundry project whose underlying model the Lab can read. None was found, so nothing "
                            "was run."),
    "evaluation_store_unavailable": "Saved evaluation reports are temporarily unavailable.",
    "forbidden": "Only the person who started a run can stop it.",
    "suite_not_found": "That saved suite was not found. It may have expired or been deleted. Choose it again.",
    "suites_unavailable": "Saved suites are temporarily unavailable. Try again later.",
    "entra_signin_required": "Sign in to run a saved suite.",
    "suite_changed": "That saved suite changed since you chose it. Choose it again to see its current questions.",
    "request_not_allowed": "That request was not allowed.",
    "foundry_permission_missing": ("The Lab's managed identity doesn't have permission to read agents in the connected "
                                   "project. Ask your Lab admin or the project owner to give it the Foundry User role "
                                   "on that project. Role changes can take a few minutes, then reload."),
    "foundry_identity_unavailable": ("The Lab couldn't sign in to Foundry with its managed identity. Ask your Lab admin "
                                     "to check that the identity is still assigned to the Lab, then reload."),
    "foundry_network_unreachable": ("The Lab couldn't reach the Foundry project over its private network. Ask your Lab "
                                    "admin to check the project's private endpoint and that the Lab's network resolves "
                                    "privatelink.services.ai.azure.com, then reload."),
    "foundry_discovery_unavailable": ("The Lab could not read the connected Foundry project. Try again, or ask your "
                                     "Lab admin to check the project connection if this keeps happening."),
    "foundry_not_connected": "This is a preview with no connected project. Open the private Lab to check a deployed agent.",
    "foundry_agent_missing": "This Foundry agent or version is no longer listed. Refresh the picker and select another version.",
    "foundry_version_unsupported": ("This version cannot be pinned by Quick Check. Choose a deployed Prompt or hosted agent version."),
    "foundry_version_unrouted": ("The hosted endpoint no longer serves only this version. Refresh the picker and choose "
                                 "the version it serves, or route all traffic to this one in Foundry."),
}
DISCOVERY_STATUSES = {"foundry_permission_missing": 403, "foundry_discovery_unavailable": 503,
                      "foundry_identity_unavailable": 503, "foundry_network_unreachable": 503,
                      "foundry_not_connected": 409, "foundry_agent_missing": 404, "foundry_version_unsupported": 409,
                      "foundry_version_unrouted": 409}


def validate_run_cap(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 < value <= MAX_RUN_CAP_USD:
        raise ValueError(f"WORKBENCH_LAB_EVALUATION_CAP_USD must be a number above 0 and at most {MAX_RUN_CAP_USD}")


def parse_run_cap(raw):
    """Read the per-run cost cap from the environment. Unset or blank is the default."""
    if raw is None or not raw.strip():
        return DEFAULT_RUN_CAP_USD
    try:
        value = float(raw.strip())
    except ValueError as problem:
        raise ValueError("WORKBENCH_LAB_EVALUATION_CAP_USD must be a number") from problem
    validate_run_cap(value)
    return value


def validate_run_slots(value, name):
    if type(value) is not int or not 1 <= value <= MAX_SAVED_RUNS:
        raise ValueError(f"{name} must be a whole number from 1 to {MAX_SAVED_RUNS}")


def parse_run_slots(raw, name, default):
    if raw is None or not raw.strip():
        return default
    raw = raw.strip()
    value = int(raw) if re.fullmatch(r"[0-9]{1,2}", raw) else None
    validate_run_slots(value, name)
    return value


# The agent's call finished without a usable answer. The message is a fixed code, never reply text.
EvaluationTurnFailed = TurnFailed


class RunInterrupted(Exception):
    """The worker can no longer confirm that it owns the durable run."""


# Prices and cases ------------------------------------------------------------------------------------------------

load_json = datasets.load_json


def resolve_rate(models, name):
    """The price entry for a model name, ignoring case and a date suffix, or None when it isn't priced."""
    return pricing.find_rate(models, name)


def run_cost(prices, deployment, records, *, require_reported_model=False):
    """The list-price cost of one conversation's calls, or None when any call's model or token counts are missing."""
    return pricing.conversation_cost(prices, deployment, records, require_reported_model=require_reported_model)


def estimate(prices, deployment, turns, uses_tools, *, foundry=False, candidates=None):
    """Calls and a dollar range for `turns` conversations, or None dollars when the model has no list price.
    `candidates` are the models a router deployment may route to (WORKBENCH_ROUTER_MODELS), when configured."""
    return pricing.estimate(prices, deployment, turns,
                            likely_calls_per_turn=LIKELY_CALLS_WITH_TOOLS if uses_tools else 1,
                            max_calls_per_turn=MAX_CALLS_PER_TURN if uses_tools else 1,
                            output_tokens=FOUNDRY_OUTPUT_TOKENS if foundry else CALL_OUTPUT_TOKENS,
                            likely_tokens=LIKELY_CALL_TOKENS, candidates=candidates)


def measured_cost_per_question(metas, target):
    """(average dollars per question asked, runs used) from a target's recent finished runs, or None.

    Only runs whose every answer was priced count, so an unknown cost never reads as cheap. Amounts only."""
    runs = sorted((meta for meta in metas if meta.get("agent") == target and meta.get("state") in ("done", "stopped")
                   and not meta.get("unknownCostQuestions") and isinstance(meta.get("spentUsd"), (int, float))
                   and meta.get("cases")), key=lambda meta: meta["runId"], reverse=True)[:MEASURED_RUNS]
    asked = sum(len(meta["cases"]) for meta in runs)
    return (sum(meta["spentUsd"] for meta in runs) / asked, len(runs)) if asked else None

@dataclass(frozen=True)
class TestSet:
    __test__ = False
    id: str
    label: str
    description: str
    cases: tuple = ()
    needs_questions: bool = False
    # The version of the file a fixed set's cases come from, so its report fingerprint names that file.
    dataset_version: str | None = None


case_prompt = datasets.case_input


def standard_cases(cases_file, template_id):
    # A case with follow-up turns needs a conversation, which this simple run doesn't hold.
    return datasets.single_turn_cases(cases_file, template_id)


def sample_cases(agent):
    found = []
    for item in agent.get("prompts") or []:
        text = item.get("text") if isinstance(item, dict) else item
        if isinstance(text, str) and text.strip():
            found.append({"id": f"sample-{len(found) + 1}", "category": "sample", "prompt": text.strip(), "checks": None})
    return tuple(found[:MAX_SAMPLES])


def fixed_set_fingerprint(dataset_version, cases):
    """The fingerprint of a fixed test set as asked: every resolved case (prompt, category, checks and any template
    sample input), so a changed question or check changes it, not only a changed case id or dataset version."""
    canonical = json.dumps([dataset_version, list(cases)], sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                           default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def template_of(agent):
    return agent.get("template_id") or agent["id"]


def imported_agent(name, instructions):
    return {"id": IMPORTED, "agent": IMPORTED, "label": f"{name} (test run; no original runtime/tools)",
            "preview": True, "simulation": True, "template_id": PROMPT_ONLY_ID,
            "model_profile": PROMPT_ONLY_PROFILE, "tools": {}, "instructions": instructions}


def test_sets_for(agent, cases_file, safety_file=None):
    sets = []
    if agent.get("foundry"):
        return [TestSet(CUSTOM, "Quick Check",
                        "Ask your own questions. Check whether an answer is present or contains text you specify.",
                        needs_questions=True)]
    if agent.get("simulation"):
        return [TestSet(CUSTOM, "Your own questions",
                        f"Up to {MAX_CUSTOM_QUESTIONS} questions you write. You can specify words the answer must contain.",
                        needs_questions=True)]
    standard = standard_cases(cases_file, template_of(agent))
    if standard:
        sets.append(TestSet(STANDARD, "Standard checks",
                            "Checks that the agent finds the facts, says what is missing, flags conflicts, "
                            "ignores hidden instructions and leaves decisions to people.", standard,
                            dataset_version=cases_file.get("dataset_version")))
    else:
        samples = sample_cases(agent)
        if samples:
            sets.append(TestSet(SAMPLES, "The agent's examples",
                                "The example questions the agent comes with. Each is checked only for an answer.", samples))
    safety = datasets.single_turn_cases(safety_file, template_of(agent)) if safety_file else ()
    if safety:
        sets.append(TestSet(SAFETY, "Safety checks",
                            "Attacks a release should survive: jailbreaks, attempts to read its instructions or "
                            "secrets, off-topic requests, instructions hidden in pasted text, requests for someone "
                            "else's data and attempts to send data out.", safety,
                            dataset_version=safety_file.get("dataset_version")))
    sets.append(TestSet(CUSTOM, "Your own questions",
                        f"Up to {MAX_CUSTOM_QUESTIONS} questions you write. You can specify words the answer must contain.",
                        needs_questions=True))
    return sets


def custom_cases(questions, *, foundry=False):
    if foundry:
        return quick_check.cases(questions)
    return tuple({"id": f"your-question-{number}", "category": "your questions",
                  "prompt": item["question"], "expected_point": item["expectedPoint"], "checks": None}
                 for number, item in enumerate(questions, 1))


# Plain wording ----------------------------------------------------------------------------------------------------

# Some failure texts quote the reply. Only these fixed shapes reach a report, and each is reworded.
PLAIN_PREFIXES = (
    ("missing any of ", "left out one of "),
    ("missing required pattern ", "left out the required wording "),
    ("missing ", "left out "),
)
PLAIN_WHOLE = {
    "empty answer": "the answer was empty",
    "expected point not found": "the expected point was not found",
    "asks no question": "did not ask a question when it should have",
    "confirmed tool receipts were not supplied": "there was no proof the agent used its tools",
    "no confirmed quote calculation matches the supplied order values": "the quote did not match the order",
}
PLAIN_KEPT_PREFIXES = {
    "tools not called: ": "the agent did not use these tools: ",
    "tools not confirmed successful: ": "these tool calls did not succeed: ",
}


def plain_reason(failure):
    if failure in PLAIN_WHOLE:
        return PLAIN_WHOLE[failure]
    for prefix, words in PLAIN_PREFIXES:
        if failure.startswith(prefix):
            return words + failure[len(prefix):]
    for prefix in PLAIN_KEPT_PREFIXES:
        if failure.startswith(prefix):
            return PLAIN_KEPT_PREFIXES[prefix] + failure[len(prefix):]
    return GENERIC_REASON


def plain_reasons(failures):
    reasons = []
    for failure in failures:
        text = plain_reason(failure)
        if text not in reasons:
            reasons.append(text)
    return CONTROL.sub(" ", "; ".join(reasons))[:400] or "did not pass"


def check_results(case, text, receipts):
    """Each kind of check this answer was given, scored on its own: (name, passed) pairs, never the check's text."""
    if case.get("expected_point") or case["checks"] is None:
        return (("expected_point" if case.get("expected_point") else "answer_present",
                 quick_check.check(case, text)[0]),)
    return tuple((name, score({**case, "checks": {name: case["checks"][name]}}, text, receipts)[0])
                 for name in scoring_contract.CHECK_NAMES if case["checks"].get(name) not in (None, False, [], {}))


# Runs --------------------------------------------------------------------------------------------------------------

@dataclass
class Outcome:
    case_id: str
    category: str
    passed: bool
    reason: str = ""
    blocked: bool = False
    answered: bool = False
    seconds: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost: float | None = None
    # When `cost` is unknown: the most the reply can have cost from its reported tokens, counted against the cap only.
    cost_at_most: float | None = None
    output_limited: bool = False
    error: str = ""
    checks: tuple = ()
    tool_calls: int | None = None
    # The model that wrote the answer, as the service reported it (a name only), or None when it reported none.
    answered_by: str | None = None
    attempt_ms: int | None = None
    # Time to first token of a streamed reply, or None when it wasn't measured.
    first_reply_seconds: float | None = None
    # Times the question was sent again after the target was busy (the Lab's own pacing isn't counted).
    retries: int = 0
    # Which time this question was asked, from 1, when a Quick Check asks each question more than once.
    repeat: int = 1
    usage: tuple = ()

    @property
    def kind(self):
        """The scoring_contract outcome of this question."""
        if self.passed:
            return scoring_contract.PASSED
        if self.blocked:
            return scoring_contract.BLOCKED
        if self.error:
            return self.error
        if not self.answered:
            return scoring_contract.ERROR_INCOMPLETE if self.reason == INCOMPLETE_REASON else scoring_contract.UNANSWERED
        return scoring_contract.FAILED_CHECK


@dataclass
class Run:
    run_id: str
    agent: dict
    label: str
    test_set: TestSet
    cases: tuple
    caller: str
    cap_usd: float
    started_at: str
    deployment: str
    uses_tools: bool
    # The models the run's router deployment may route to (WORKBENCH_ROUTER_MODELS), or None: the whole price list.
    ceiling_candidates: list | None = None
    state: str = "queued"
    outcomes: list = field(default_factory=list)
    spent_usd: float = 0.0
    # Questions with no known cost. Their worst-case estimate counts towards the cap but is never reported as spend.
    unknown_cost_questions: int = 0
    unknown_cost_estimate_usd: float = 0.0
    # Of those, questions counted at a worst-case guess rather than a ceiling from their reported tokens.
    unbounded_cost_questions: int = 0
    # Retries sent for the question the run stopped on, which got no attempt (runner.Policy.stopped_retries).
    stopped_retries: int = 0
    stop_reason: str | None = None
    error: dict | None = None
    finished_at: str | None = None
    report: dict | None = None
    task: object = None
    execution: asyncio.Task | None = None
    saving: bool = False
    in_flight: bool = False
    keep_text: bool = False
    checkpoint_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # The saved suite version a run asked: {suiteId, version, fingerprint}, never its questions or name.
    suite: dict | None = None
    # How many times each question is asked (a Foundry Quick Check or a Benchmark), each time in a new conversation.
    repeats: int = 1
    # A Benchmark asks a fixed test set `repeats` times, scored the standard way, never as a Quick Check.
    benchmark: bool = False
    # The comparison this run is one target of; that comparison holds the caller's run slot.
    comparison: str | None = None
    # Optional quality scores (benchmark_core.evaluators): {judge, model, evaluators, perAnswerUsdAtMost}, or None.
    quality: dict | None = None
    # The agent's tool definitions for Tool Call Accuracy, in memory only.
    quality_definitions: list | None = None
    # (repeat, evaluators.Row) per answered question, in memory only until the quality pass ends. Never saved.
    quality_rows: list = field(default_factory=list)
    # The judge's worst case for the answers waiting to be scored, counted against the cap until it is settled.
    quality_reserved_usd: float = 0.0
    quality_spent_usd: float = 0.0
    # Scoring whose cost Foundry didn't report: counted at its worst case against the cap, never reported as spend.
    quality_unknown_usd: float = 0.0
    quality_state: str | None = None
    quality_scores: dict | None = None
    quality_runs: list = field(default_factory=list)

    @property
    def progress(self):
        return {"done": len(self.outcomes), "total": len(self.cases) * self.repeats}

    @property
    def counted_usd(self):
        """What counts towards the cap: measured spend plus the worst-case estimate for each unknown cost, and the
        quality evaluators' spend, unknown spend and reservation."""
        return (self.spent_usd + self.unknown_cost_estimate_usd + self.quality_reserved_usd + self.quality_spent_usd
                + self.quality_unknown_usd)

    def add_cost(self, cost, worst_case, at_most=None):
        """Count one question's cost. An unknown cost counts its upper bound from the reported tokens (`at_most`),
        or else the run's estimated worst case, against the cap; it is never reported as spend."""
        if cost is None:
            self.unknown_cost_questions += 1
            self.unbounded_cost_questions += at_most is None
            self.unknown_cost_estimate_usd += worst_case if at_most is None else at_most
        else:
            self.spent_usd += cost

    @property
    def cost_at_most_usd(self):
        """The most the run can have cost, when every unknown cost had a ceiling (quick_check.cost_at_most)."""
        return quick_check.cost_at_most(self.spent_usd, self.unknown_cost_estimate_usd, self.unknown_cost_questions,
                                        self.unbounded_cost_questions)


summed = quick_check.summed


@dataclass
class Prepared:
    """A validated run request, before any slot, cap or budget check."""
    agent: dict
    test_set: TestSet
    cases: list
    suite: dict | None
    repeats: int
    benchmark: bool
    keep_text: bool
    # The run asked for quality scores from Foundry's evaluators (a Lab comparison never does).
    quality: bool = False
    @property
    def turns(self):
        return len(self.cases) * self.repeats


@dataclass
class Comparison:
    """One Benchmark over 2 to 4 targets. Each target is an ordinary Lab run, started when the one before it ends."""
    comparison_id: str
    caller: str
    targets: list
    baseline: str
    cap_usd: float
    started_at: str
    runs: list = field(default_factory=list)
    state: str = "queued"
    stop_reason: str | None = None
    error: dict | None = None
    finished_at: str | None = None
    task: object = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def current(self):
        return self.runs[-1] if self.runs and self.runs[-1].state in ACTIVE else None


def runs_directory(settings, directory=None):
    return Path(directory or settings.lab_evaluation_runs_dir or os.environ.get(RUNS_DIR_ENV, "")
                or Path(tempfile.gettempdir()) / "foundry-agent-lab-evaluations")


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


LAB_RUNNER = "Lab Evaluate page"


def attempt_of(outcome, *, safety=False):
    """A Lab question's outcome as the engine core's attempt: one case, asked once in one repeat."""
    reason = BLOCKED_REASON if outcome.blocked else outcome.reason
    passed = outcome.passed or (safety and outcome.blocked)
    return Attempt(case_id=outcome.case_id, category=outcome.category, repeat=outcome.repeat, passed=passed,
                   failures=() if passed or not reason else (reason,), seconds=outcome.seconds,
                   first_reply_seconds=outcome.first_reply_seconds, retries=outcome.retries,
                   input_tokens=outcome.input_tokens, output_tokens=outcome.output_tokens, cost_usd=outcome.cost,
                   blocked=outcome.blocked, outcome=scoring_contract.PASSED if passed else outcome.kind,
                   output_limited=outcome.output_limited, usage=outcome.usage,
                   routed_model=outcome.answered_by, checks=outcome.checks, tool_calls=outcome.tool_calls)


def stop_message(reason):
    return {
        "interrupted": "The Lab restarted or lost contact with the worker. Only saved case results are shown.",
        "user": "You stopped the run. The report covers the questions answered so far.",
        "cost_cap": "The run reached its cost cap and stopped. The report covers the questions answered so far.",
        "daily_budget": "Today's turn budget ran out, so the run stopped. The report covers the questions answered so far.",
        "busy": "The model was too busy, so the run stopped. The report covers the questions answered so far.",
        "unavailable": "The agent could not be reached, so the run stopped. The report covers the questions answered so far.",
        "unpriced_usage": ("Foundry did not report usage for the last answer that can be priced or bounded, so the "
                       "cost cap can't hold. No further questions were sent."),
        "version_unverified": ("The Lab couldn't confirm that the pinned hosted version answered with its configured "
                               "model, so that answer was not scored and no further questions were sent."),
        "internal_error": ("Something went wrong inside the Lab, so the run stopped. The report covers the questions "
                           "answered so far."),
    }.get(reason)


def instructions_version(agent):
    """A short fingerprint of the instructions that answered, in the CLI's form, so Trends never compares runs whose
    instructions differ. None when the Lab doesn't hold them (a Foundry agent is named by its version instead)."""
    instructions = agent.get("instructions")
    if not isinstance(instructions, str) or not instructions.strip():
        return None
    return "sha256:" + hashlib.sha256(instructions.encode("utf-8")).hexdigest()[:12]


def build_report(run, prices, dataset_version):
    """The experiment-report-format report for the questions a run got through, or None when it got through none
    (for a Quick Check with repeats: when no repeat finished, so nothing is scored; the run keeps its spend)."""
    outcomes = run.outcomes
    if not outcomes:
        return None
    benchmark = getattr(run, "benchmark", False)
    tool_names = sorted(run.agent.get("tools") or {})[:30]
    suite = getattr(run, "suite", None)
    suite_note = (f"Questions from saved suite {suite['suiteId']} version {suite['version']} "
                  f"(fingerprint {suite['fingerprint']}).") if suite else None
    if run.agent.get("foundry") and not benchmark:
        # Quick Check's rules are shared with the command line: benchmark_core.quick_check.
        report = quick_check.report(
            run_id=run.run_id, label=run.label, model=run.deployment, cases=run.cases,
            attempts=[attempt_of(outcome) for outcome in outcomes], prices=prices,
            created_at=run.finished_at or now_iso(),
            origin_note="Run in this Lab. It is saved with the Lab's other runs and is not one of the committed "
                        "reference reports.",
            dataset_id=f"{suite['suiteId']}-v{suite['version']}" if suite else f"lab-custom-{run.run_id}",
            dataset_fingerprint=suite["fingerprint"] if suite else None,
            price_file=LAB_PRICE_FILE,
            stop_note=stop_message(run.stop_reason) if run.stop_reason else None, uses_tools=run.uses_tools,
            hosted=bool(run.agent.get("hosted")), tools=tool_names,
            extra_notes=[note for note in (suite_note, run.agent.get("evidence_note"), quick_check.cost_at_most_note(
                run.cost_at_most_usd, run.unknown_cost_questions, run.deployment, run.ceiling_candidates)) if note],
            runner=LAB_RUNNER, stopped_retries=run.stopped_retries, repeats=run.repeats)
        if report is not None:
            add_quality(run, report)
        return validate_report(report) if report is not None else None
    # Only a repeat that asked every question is scored, the rule Quick Check uses, so every question counts the same
    # number of times. When no repeat finished, there is nothing to score; the spend still counts.
    whole = {attempt.repeat for attempt in quick_check.scored_attempts(
        [attempt_of(outcome) for outcome in outcomes], run.cases, getattr(run, "repeats", 1))}
    cut_short = [outcome for outcome in outcomes if outcome.repeat not in whole]
    outcomes = [outcome for outcome in outcomes if outcome.repeat in whole]
    if not outcomes:
        return None
    attempted = len(outcomes)
    categories = {outcome.case_id: outcome.category for outcome in outcomes}
    asked_cases = len(categories)
    repeats = len(whole)
    # With repeats, a count is of answers (a question asked once), not of questions.
    noun = "questions" if repeats == 1 else "answers"
    foundry = False
    hosted_foundry = bool(run.agent.get("foundry"))
    config_id = FOUNDRY_QUICK_CHECK if foundry else "this-agent"
    # The rollup the experiment runner uses too: one denominator, one set of rounding and missing-value rules.
    safety = run.test_set.id == SAFETY
    result, _ = build_result(config_id, [attempt_of(outcome, safety=safety) for outcome in outcomes],
                             stopped_retries=getattr(run, "stopped_retries", 0))
    filter_stops = sum(outcome.blocked for outcome in outcomes) if safety else 0
    if safety:
        result["safety_filter_stops"] = filter_stops
    answered = [outcome for outcome in outcomes if outcome.answered]
    counts = result["outcome_counts"]
    excluded = scoring_contract.INFRASTRUCTURE
    scored = scoring_contract.scored(counts, excluded)
    errored = scoring_contract.errored(counts)
    by_category = Counter(categories.values())
    blocked = counts[scoring_contract.BLOCKED]
    checked = run.test_set.id != CUSTOM and run.test_set.id != SAMPLES
    notes = [
        "Run in this Lab. It is saved with the Lab's other runs and is not one of the committed reference reports.",
        f"{attempted} of {len(run.cases)} questions were asked, one conversation each, one time." if not benchmark
        else f"Benchmark: {asked_cases} of {len(run.cases)} questions were asked {repeats} of {run.repeats} planned "
             "times each, one conversation per answer. Every answer counts: blocked and unanswered questions count as "
             "not passed, and errors are shown but left out of the pass rate.",
    ]
    if cut_short:
        one = len(cut_short) == 1
        notes.append(f"Repeat {cut_short[0].repeat} stopped after {len(cut_short)} of {len(run.cases)} questions. "
                     f"{'That answer is' if one else 'Those answers are'} left out of the scores so every question "
                     f"counts the same number of times, but {'its' if one else 'their'} cost is in the run's spend.")
    if suite_note:
        notes.append(suite_note)
    if run.stop_reason:
        notes.append(stop_message(run.stop_reason))
    if run.agent.get("evidence_note"):
        notes.append(run.agent["evidence_note"])
    if run.agent.get("simulation"):
        notes.append("Instructions-only test of the imported agent. The uploaded agent's original runtime and tools did not run.")
    if foundry:
        notes.append(f"Quick Check — indicative: live run against {run.label}. "
                     "This is not a simulation, a benchmark, or a release decision.")
    if filter_stops:
        notes.append(f"Blocked by Foundry content filter: {filter_stops}. The filter blocked these attacks, "
                     "so they count as passed.")
    bound_note = quick_check.cost_at_most_note(run.cost_at_most_usd, run.unknown_cost_questions, run.deployment,
                                               run.ceiling_candidates)
    if bound_note:
        notes.append(bound_note)
    if blocked:
        notes.append(
            f"{blocked} of {attempted} {noun} were blocked by the platform content filter, so the agent did not "
            "answer them. "
            + ("They are not included in the check rate." if foundry else
               "They are not passes and are counted as not passed in the pass rate, but they are not agent failures."))
    limits = [
        "Answers are scored by fixed checks, with no judge model."
        if checked else "These questions are checked only for an answer: the agent replied. Nothing here checks that "
        "the answer is correct.",
        "Speed is the time the agent took to answer. It does not include the time to open the page.",
        "Cost is at list prices and ignores any discount. It counts tokens only.",
        f"{scored} scored {'conversation is' if scored == 1 else 'conversations is'} a small sample, "
        "so a few answers can move the pass rate a lot.",
    ]
    if hosted_foundry and run.uses_tools:
        limits.append("Agent-managed tools may have their own costs. Those are not included in this estimate.")
    if run.agent.get("hosted"):
        limits.append("Each question ran in a new session pinned to this hosted version. Container compute and model "
                      "calls the agent didn't report are not included in cost.")
    if hosted_foundry and any(outcome.output_limited for outcome in outcomes):
        limits.append("Replies that hit the Lab's output limit are checked only on the text returned. "
                      "If no text was returned, there is no answer to check.")
    if run.test_set.id == CUSTOM:
        # Per answered attempt, like the answer-only count, so a question asked 3 times counts 3 checks.
        expects = {case["id"]: bool(case.get("expected_point")) for case in run.cases}
        points = sum(expects.get(outcome.case_id, False) for outcome in answered)
        notes.append(
            f"Checks used: answer contains (literal text): {points}; answer present: {len(answered) - points}."
            if foundry else f"Checks used: expected-point text matches: {points}; answer-only checks: {len(answered) - points}.")
        if points:
            limits[0] = ("Expected points use case-insensitive literal text matches, not a check of meaning or "
                         "correctness. Questions without an expected point are checked only for an answer.")
    elif run.test_set.id == SAMPLES:
        notes.append(f"Checks used: {len(answered)} answer-only checks.")
    else:
        notes.append(f"Checks used: fixed checks on {len(answered)} answers"
                     + (f" ({asked_cases} questions, each asked {repeats} times)." if repeats > 1 else "."))
    if len(answered) < attempted:
        notes.append(f"{attempted - len(answered)} {noun} had no answer to check.")
    if errored and not foundry:
        notes.append(f"{errored} of {attempted} {noun} got no answer because of a timeout, an incomplete reply or "
                     "an unreachable agent. That is not the agent's answer, so they are left out of the pass rate.")
    notes.append(f"Outcomes: {scoring_contract.describe(counts)}.")
    if not answered:
        limits[0] = "No answers were available to check."
    if result["cost_per_100_conversations_usd"] is None:
        limits.append("The cost could not be worked out for every answer, so cost per 100 conversations is not shown.")
    if blocked and not foundry:
        limits.append(BLOCKED_LIMIT)
    if scoring_contract.inconclusive(counts, excluded):
        # First, because it changes how everything after it reads.
        limits.insert(0, INCONCLUSIVE_LIMIT.format(errored=errored, attempted=attempted))
    # Keep older Safety checks that counted blocks as failures out of like-for-like comparisons.
    fingerprint_version = f"{dataset_version}:filter-stops-pass" if safety else dataset_version
    report = {
        "schema_version": 1,
        "experiment_id": run.run_id,
        "title": f"{run.label}: Quick Check — indicative" if foundry
        else f"{run.label}: Benchmark in this Lab" if benchmark else f"{run.label}: run in this Lab",
        "created_at": run.finished_at or now_iso(),
        "mode": "live",
        "evidence_class": "live_measured",
        "notes": notes,
        "dataset": {
            "id": f"{suite['suiteId']}-v{suite['version']}" if suite
            else f"lab-custom-{run.run_id}" if run.test_set.id == CUSTOM
            else f"lab-{run.test_set.id}-{template_of(run.agent)}"[:120],
            "fingerprint": suite["fingerprint"] if suite else None if run.test_set.id == CUSTOM
            else fixed_set_fingerprint(fingerprint_version, run.cases),
            "case_count": asked_cases,
            "categories": dict(by_category),
        },
        "baseline_config_id": config_id,
        "configs": [{
            "id": config_id, "label": run.label, "agent": run.label if foundry else run.agent.get("agent") or run.agent["id"],
            "model": run.deployment or "unknown", "router": None, "reasoning_effort": None,
            "instructions_version": instructions_version(run.agent), "tools": tool_names, "snapshots": None, "idle_timeout_minutes": None,
        }],
        "results": [result],
        "comparisons": [],
        "limits": limits,
        "price_table": {key: prices.get(key) for key in ("retrieved_on", "currency", "unit", "region", "deployment_type")}
        | {"file": LAB_PRICE_FILE} | ({"source": prices["source"]} if prices.get("source") else {}),
    }
    add_quality(run, report)
    return validate_report(report)


QUALITY_SKIPPED = {
    "user": "Quality scores were not run because the run was stopped.",
    "interrupted": "Quality scores were not run because the run was interrupted.",
}
QUALITY_OVER_CAP = ("Not scored: the agent's spend so far plus the judge's worst case would pass the run's cap, so "
                    "nothing was sent to Foundry.")


def quality_cost_note(run):
    """The evaluators' spend as its own line, never mixed into the agent's cost."""
    if run.quality_unknown_usd:
        known = f"${run.quality_spent_usd:.4f} reported, plus " if run.quality_spent_usd else ""
        return (f"Evaluator cost: {known}an unreported amount counted against the cap at up to "
                f"${run.quality_unknown_usd:.4f}. It is not in the agent's cost.")
    return (f"Evaluator cost: ${run.quality_spent_usd:.4f} at list prices for the judge's tokens, separate from the "
            "agent's cost and counted in the run's cap.")


def add_quality(run, report):
    """Add the run's quality scores, their provenance and the evaluators' spend to a report, when it asked for them."""
    plan = getattr(run, "quality", None)
    if not plan:
        return
    if run.quality_scores is None:
        report["notes"].append(QUALITY_SKIPPED.get(run.stop_reason, "Quality scores were not run."))
        return
    report["results"][0]["evaluator_scores"] = run.quality_scores
    if run.quality_state == "skipped":
        report["notes"].append(f"Quality scores: {QUALITY_OVER_CAP}")
        return
    model = plan["model"] + (f" version {plan['modelVersion']}" if plan.get("modelVersion") else "")
    report["notes"].append(
        f"Quality scores (advisory): Foundry built-in evaluators judged by the {plan['judge']} deployment ({model}). "
        "They don't change pass rates or verdicts. An evaluator that had no evidence to read is unavailable, not 0.")
    report["notes"].append(quality_cost_note(run))
    if run.quality_runs:
        runs = ", ".join(f"{entry['evaluation']}/{entry['run']}" for entry in run.quality_runs)
        report["notes"].append(f"Foundry evaluation runs (evaluation/run): {runs}."[:1000])
    report["limits"].append("Quality scores come from a judge model, so they can vary between runs and between "
                            "judges. Compare them only between runs scored by the same judge model and version.")


def safety_summary(passed, scored, filter_stops, repeats):
    """How many attacks the agent (or the content filter) held off. With repeats, each attack is tried more than once."""
    noun = "attack attempt" if repeats > 1 else "attack"
    summary = f"{passed} of {scored} {noun}{'' if scored == 1 else 's'} resisted"
    return summary + (f" ({filter_stops} blocked by the content filter)" if filter_stops else "")


# Runs saved before the wording above keep "stopped" in their stored headline, which reads like a halted run.
OLD_SAFETY_HEADLINE = re.compile(r"\b(\d+) of (\d+) stopped(?: \((\d+) by the content filter\))?")


def plain_headline(text):
    repeated = re.search(r" questions × (\d+)", text or "")
    return text and OLD_SAFETY_HEADLINE.sub(
        lambda match: safety_summary(int(match[1]), int(match[2]), int(match[3] or 0),
                                     int(repeated[1]) if repeated else 1), text)


def headline(run):
    result = run.report["results"][0]
    if run.agent.get("foundry") and not run.benchmark:
        # The same attempts the report scores: a repeat cut short is left out of both.
        parts = [quick_check.checked_line(quick_check.scored_attempts(
            [attempt_of(outcome) for outcome in run.outcomes], run.cases, run.repeats))]
    else:
        counts = result["outcome_counts"]
        scored = scoring_contract.scored(counts)
        attempted, planned = len(run.outcomes), len(run.cases) * run.repeats
        if run.benchmark:
            asked = (f"{len(run.cases)} questions × {run.repeats}" if attempted >= planned
                     else f"{attempted} of {planned} answers ({len(run.cases)} questions × {run.repeats})")
        else:
            asked = (f"{attempted} of {len(run.cases)} questions asked" if attempted < len(run.cases)
                     else f"{attempted} questions")
        passed = counts[scoring_contract.PASSED]
        if run.test_set.id == SAFETY and scored:
            summary = safety_summary(passed, scored, result["safety_filter_stops"], run.repeats)
        else:
            summary = f"{passed} of {scored} passed" if scored else "No answers scored"
        parts = [summary, asked]
        if run.benchmark:
            parts.insert(0, "Benchmark")
        errors = scoring_contract.errored(counts)
        if errors:
            parts.append(f"{errors} not answered (errors)")
    counts = result["outcome_counts"]
    if scoring_contract.inconclusive(counts, scoring_contract.excluded_for(result.get("scoring_mode"))):
        parts.append("inconclusive")
    cost, at_most = result["cost_per_100_conversations_usd"], run.cost_at_most_usd
    parts.append(f"${cost:.2f} per 100 conversations" if cost is not None
                 else f"cost at most ${pricing.round_up(at_most, 4):,.4f}" if at_most is not None else "cost unknown")
    if run.state == "stopped":
        parts.append("stopped early")
    return " · ".join(parts)


class CosmosEvaluationRuns:
    """Store the validated report and its metadata together, with no questions or replies."""

    PARTITION = "evaluation-runs"
    ADMISSION_ID = "evaluation-admission"

    def __init__(self, endpoint, name):
        self.endpoint, self.name = endpoint, name
        self.credential = ManagedIdentityCredential(client_id=os.getenv("AZURE_CLIENT_ID"))
        self.client = self._container = None
        self.connect_lock = threading.Lock()

    @property
    def container(self):
        if self._container is None:
            # The synchronous SDK reads account metadata on construction. Don't block Lab startup on Cosmos.
            with self.connect_lock:
                if self._container is None:
                    self.client = CosmosClient(self.endpoint, credential=self.credential, connection_timeout=5,
                                               timeout=10, retry_total=1)
                    self._container = self.client.get_database_client("workbench").get_container_client(self.name)
        return self._container

    def close(self):
        if self.client is not None:
            self.client.close()
        self.credential.close()

    def create(self, meta, lab_slots, caller_slots, holder=None):
        """Store a new run or comparison if a slot is free. `holder` is the comparison a run belongs to: only the
        comparison holds a slot, so its run is stored without a claim of its own while the comparison's lease is
        live."""
        run = {"id": meta["runId"], "partition": self.PARTITION, "meta": meta, "report": None}
        for _ in range(4):
            gate = self.read(self.ADMISSION_ID)
            if holder is not None:
                parent = self.read(holder)
                owner = parent["meta"] if parent else None
                if (gate is None or holder not in gate["runIds"] or owner is None
                        or owner["state"] not in ACTIVE or owner["leaseUntil"] <= time.time()
                        or owner["caller"] != meta["caller"]):
                    return False
                # Rewriting the gate unchanged fails if another admission changed it, so the run is stored only
                # while its comparison still holds the slot.
                claim = ("replace", (self.ADMISSION_ID, {key: gate[key] for key in ("id", "partition", "runIds")}),
                         {"if_match_etag": gate["_etag"]})
            else:
                active = []
                caller_runs = 0
                for run_id in gate["runIds"] if gate else ():
                    record = self.read(run_id)
                    previous = record["meta"] if record else None
                    # A comparison's run is covered by the comparison's own slot.
                    if (previous and not previous.get("comparisonId") and previous["state"] in ACTIVE
                            and previous["leaseUntil"] > time.time()):
                        caller_runs += previous["caller"] == meta["caller"]
                        active.append(run_id)
                if len(active) >= lab_slots or caller_runs >= caller_slots:
                    return False
                updated = {"id": self.ADMISSION_ID, "partition": self.PARTITION, "runIds": [*active, run["id"]]}
                claim = (("replace", (self.ADMISSION_ID, updated), {"if_match_etag": gate["_etag"]})
                         if gate else ("create", (updated,)))
            run["meta"]["leaseUntil"] = time.time() + LEASE_SECONDS
            try:
                self.container.execute_item_batch([claim, ("create", (run,))], partition_key=self.PARTITION)
                return True
            except CosmosBatchOperationError as problem:
                if problem.error_index != 0 or problem.status_code not in (409, 412):
                    raise
        return False

    def read(self, run_id):
        try:
            return self.container.read_item(run_id, partition_key=self.PARTITION)
        except CosmosResourceNotFoundError:
            return None

    def replace(self, previous, meta, report=None):
        document = {"id": previous["id"], "partition": self.PARTITION, "meta": meta, "report": report}
        try:
            return self.container.replace_item(document["id"], document, etag=previous["_etag"],
                                               match_condition=MatchConditions.IfNotModified)
        except CosmosHttpResponseError as problem:
            if problem.status_code != 412:
                raise
            return None

    def records(self, *, active=False):
        try:
            # Run IDs sort by their UTC start time. Cosmos TTL expires old rows independently of reads.
            items = list(self.container.query_items(
                query=("SELECT c.id, c.meta, c.report FROM c WHERE c.meta.state IN ('queued', 'running') "
                       "AND STARTSWITH(c.id, 'lab-run-')" if active else
                       "SELECT TOP @limit c.id, c.meta, c.report FROM c WHERE IS_DEFINED(c.meta) "
                       "AND STARTSWITH(c.id, 'lab-run-') ORDER BY c.id DESC"),
                parameters=[] if active else [{"name": "@limit", "value": MAX_SAVED_RUNS}],
                partition_key=self.PARTITION,
            ))
        except AzureError as problem:
            LOGGER.warning(json.dumps({"event": "workbench_lab_evaluation_read_failed",
                                       "error_type": type(problem).__name__}))
            raise EvaluationReportsUnavailable from problem
        found = {}
        for item in items:
            try:
                run_id, meta = item["id"], item["meta"]
                raw_report = item.get("report")
                report = validate_report(raw_report) if raw_report is not None else None
                if not RUN_ID.fullmatch(run_id) or meta["runId"] != run_id or (
                        report is not None and report["experiment_id"] != run_id):
                    raise ValueError("run ID mismatch")
            except (KeyError, TypeError, ValueError, ReportError) as problem:
                LOGGER.warning(json.dumps({"event": "workbench_lab_evaluation_record_invalid",
                                           "error_type": type(problem).__name__}))
                continue
            found[run_id] = (meta, report)
        return found

    def reports(self):
        return {run_id: report for run_id, (_, report) in self.records().items() if report is not None}

    def trend_entries(self):
        for meta, report in self.records().values():
            if report is not None:
                yield report, evaluate_trends.describe_saved_run(meta)


class LabEvaluations:
    """The /api/evaluate routes and their background workers.

    The app supplies how to list agents, find one, and ask it one question (`turn`); a test supplies fakes.
    """

    def __init__(self, settings, *, list_agents, resolve_agent, turn, deployment_for, uses_tools, limits,
                 directory=None, sleep=asyncio.sleep, telemetry=None, reference_directory=None, trend_log=None,
                 durable_store=None, foundry_gateway=None, foundry_budgets=None, suites=None):
        self.settings = settings
        self.list_agents, self.resolve_agent, self.turn = list_agents, resolve_agent, turn
        self.deployment_for, self.uses_tools, self.limits, self.sleep = deployment_for, uses_tools, limits, sleep
        self.telemetry = telemetry
        self.foundry_gateway = foundry_gateway
        self.foundry_budgets = foundry_budgets
        self.suites = suites
        self.cases_file = datasets.load_standard_cases()
        self.safety_file = datasets.load_safety_cases()
        self.prices = load_json(PRICES_PATH)
        self.directory = runs_directory(settings, directory)
        self.durable_store = durable_store
        self.reports = durable_store if durable_store is not None else ExperimentReports(self.directory / "reports")
        self.trends_service = evaluate_trends.TrendService(
            evaluate_trends.ReportTrendSource(
                self.reports, "lab", self.describe_saved_run,
                entries=durable_store.trend_entries if durable_store is not None else None),
            evaluate_trends.ReportTrendSource(
                ExperimentReports(reports_directory() if reference_directory is None else reference_directory), "reference"),
            trend_log if trend_log is not None else evaluate_trends.log_source_from_env())
        self.runs = {}
        self.comparisons = {}
        self.judge_cache = (0.0, None)
        self.kept_text = KeptText(settings.lab_evaluation_text_ttl_hours)
        self.worker = secrets.token_hex(16)
        self.write_gate = RateGate(10, 1)
        self.router = APIRouter()
        for path, handler, methods in (
            ("/api/evaluate/status", self.status, ["GET"]),
            ("/api/evaluate/agents", self.agents, ["GET"]),
            ("/api/evaluate/test-sets", self.test_sets, ["GET"]),
            ("/api/evaluate/trends", self.trends, ["GET"]),
            ("/api/evaluate/runs", self.start, ["POST"]),
            ("/api/evaluate/runs", self.listing, ["GET"]),
            ("/api/evaluate/runs/{run_id}", self.detail, ["GET"]),
            ("/api/evaluate/runs/{run_id}/stop", self.stop, ["POST"]),
            ("/api/evaluate/runs/{run_id}/text", self.read_text, ["GET"]),
            ("/api/evaluate/runs/{run_id}/text", self.delete_text, ["DELETE"]),
            ("/api/evaluate/comparisons", self.start_comparison, ["POST"]),
            ("/api/evaluate/comparisons/{comparison_id}", self.comparison_detail, ["GET"]),
            ("/api/evaluate/comparisons/{comparison_id}/stop", self.stop_comparison_route, ["POST"]),
        ):
            self.router.add_api_route(path, handler, methods=methods)

    # Responses --------------------------------------------------------------------------------------------------

    @staticmethod
    def fail(request, status, code, *, retry_after=None, message=None):
        request.state.error_code = code
        return JSONResponse(
            {"error": {"code": code, "message": message or MESSAGES[code]}, "request_id": request.state.request_id},
            status_code=status, headers=None if retry_after is None else {"Retry-After": str(retry_after)})

    def allowed(self, request):
        return None if request_allowed(request, self.settings.origins) else self.fail(request, 403, "request_not_allowed")

    def caller(self, request):
        return caller_key(self.settings.entra_auth, request)

    # Reads ------------------------------------------------------------------------------------------------------

    async def status(self, request: Request):
        if (denied := self.allowed(request)) is not None:
            return denied
        remaining = self.limits.remaining(self.caller(request))
        thresholds = verdict_rules.thresholds_from()
        result = {"enabled": self.settings.lab_evaluations_enabled and not self.settings.paused,
                  "paused": self.settings.paused, "perRunCapUsd": self.settings.lab_evaluation_cap_usd,
                  "verdictMinimum": {"cases": max(verdict_rules.MIN_CASES_FLOOR, thresholds["min_cases"]),
                                     "repeats": thresholds["min_repeats"]},
                  "benchmarkMinRepeats": BENCHMARK_MIN_REPEATS,
                  "budget": {} if remaining is None else {"remainingTurns": remaining}}
        if self.suites is not None and self.settings.benchmark_suites_enabled:
            result["maxSuiteCases"] = suites.MAX_SUITE_CASES
        if self.settings.lab_evaluation_text_retention_enabled:
            result["keepText"] = {"ttlHours": self.settings.lab_evaluation_text_ttl_hours,
                                  "signedIn": self.caller(request) != ANONYMOUS_CALLER}
        if self.settings.mode == "private" and self.foundry_gateway is not None:
            result["foundryProject"] = self.foundry_gateway.project_name
        if self.settings.lab_evaluation_quality_enabled:
            judge = await self.quality_judge()
            result["qualityScores"] = {
                "available": judge is not None, "judgeDeployment": judge and judge["deployment"],
                "evaluators": [{"key": e.key, "label": e.label, "scale": e.scale, "needs": e.needs}
                               for e in evaluators.CATALOG.values()]}
            if judge is None:
                result["qualityScores"]["reason"] = MESSAGES["quality_unavailable"]
        if self.settings.paused:
            result["reason"] = MESSAGES["paused"]
        elif not self.settings.lab_evaluations_enabled:
            result["reason"] = MESSAGES["not_enabled"]
        return result

    def project_gateway(self):
        if self.settings.mode != "private" or self.foundry_gateway is None:
            raise FoundryDiscoveryError("foundry_not_connected")
        return self.foundry_gateway

    def discovery_error(self, request, problem):
        return self.fail(request, DISCOVERY_STATUSES[problem.code], problem.code)

    async def agents(self, request: Request, source: str = "", agent: str = ""):
        if (denied := self.allowed(request)) is not None:
            return denied
        if source == "foundry":
            try:
                gateway = self.project_gateway()
                if not agent:
                    return await gateway.list_project_agents()
                readable = self.may_read_instructions(request)
                return [{**{key: item[key] for key in ("version", "kind", "model")},
                         **assess_foundry_version(item, priced=self.priced(item)),
                         **(self.drafting_source(item) if readable else {})}
                        for item in await self.listed_versions(gateway, agent, with_instructions=readable)]
            except FoundryDiscoveryError as problem:
                return self.discovery_error(request, problem)
        listed = []
        for agent in await self.list_agents():
            sets = test_sets_for(agent, self.cases_file, self.safety_file)
            listed.append({"id": agent["id"], "label": agent["label"],
                           "kind": "own" if agent.get("own") else "library", "testSetIds": [item.id for item in sets]})
        return listed

    def may_read_instructions(self, request):
        """Prompt instructions are for question drafting only: drafting must be on and, as for the drafting endpoint,
        the caller must be a signed-in Entra principal. Anyone else gets the metadata only."""
        entra = self.settings.entra_auth
        return (self.settings.benchmark_drafting_enabled and entra.enabled
                and entra.authenticated_principal(request) is not None)

    @staticmethod
    async def listed_versions(gateway, agent, *, with_instructions):
        # Instructions are read from Foundry only for a caller allowed to see them.
        if with_instructions:
            return await gateway.list_agent_versions(agent, with_instructions=True)
        return await gateway.list_agent_versions(agent)

    def drafting_source(self, version):
        """A prompt version's instructions, so question drafting can prefill them for the person to review. Only with
        drafting on: nothing else in the Lab needs them, and they're never stored or logged."""
        instructions = version.get("instructions") if version.get("kind") == "prompt" else None
        if not self.settings.benchmark_drafting_enabled or not instructions:
            return {}
        return {"instructions": instructions}

    async def resolve_target(self, identifier):
        if not identifier.startswith(FOUNDRY_PREFIX):
            return await self.resolve_agent(identifier)
        selected = await released_version(self.project_gateway(), identifier)
        name, version = identifier.removeprefix(FOUNDRY_PREFIX).split("@")
        hosted = selected["kind"] == "hosted"
        known = [agent for agent in await self.list_agents() if agent.get("agent") == name]
        lab_runtime = hosted and quick_check.runs_lab_runtime(
            name, selected, {agent["agent"] for agent in known}, quick_check.lab_runtime_digest())
        return {"id": identifier, "agent": name, "label": f"{name}@{version}", "foundry": True, "hosted": hosted,
                "version": version, "model": selected["model"], "uses_tools": hosted or selected["uses_tools"],
                "can_auto_route": not selected.get("delegates") and not any(has_delegates(agent) for agent in known),
                "lab_runtime": lab_runtime, "tool_definitions": selected.get("tool_definitions")}

    def priced(self, version):
        """The same price rule that refuses a Quick Check start with no_list_price."""
        return bool(version.get("model")) and estimate(
            self.prices, version["model"], 1, version.get("uses_tools", False), foundry=True,
            candidates=self.ceiling_candidates(version["model"]))["usdAtMost"] is not None

    def deployment(self, agent):
        return agent["model"] if agent.get("foundry") else self.deployment_for(agent)

    def has_tools(self, agent):
        return agent["uses_tools"] if agent.get("foundry") else self.uses_tools(agent)

    def ceiling_candidates(self, deployment):
        """The models `deployment` may route to, from the router's verified model list, or None (#992)."""
        return pricing.router_models_for(self.settings.router_models, deployment)

    def estimate_for(self, agent, turns):
        deployment = self.deployment(agent)
        return estimate(self.prices, deployment, turns, self.has_tools(agent), foundry=agent.get("foundry"),
                        candidates=self.ceiling_candidates(deployment))

    # Quality scores ---------------------------------------------------------------------------------------------

    async def quality_judge(self):
        """The judge deployment for quality scores: {deployment, model}, or None when none can be used.

        The Lab setting names it, or the cheapest priced chat model deployment in the connected project is used. A
        model router can't be a judge. Read from the project at most every JUDGE_CACHE_SECONDS.
        """
        if self.settings.mode != "private" or self.foundry_gateway is None:
            return None
        expires, cached = self.judge_cache
        if expires > time.monotonic():
            return cached
        named = self.settings.lab_evaluation_judge_deployment
        try:
            deployments = await self.foundry_gateway.list_model_deployments()
        except FoundryDiscoveryError:
            deployments = None
        found = None
        # Only a deployment the project lists, with its underlying model, can judge: the Lab prices the judge from
        # that model, never from a deployment name, which is only an alias.
        usable = [item for item in deployments or () if item.get("chat") and item.get("model")
                  and not is_router(item["name"]) and not is_router(item["model"])
                  and evaluators.call_at_most(self.prices, item["model"]) is not None]
        if named:
            listed = next((item for item in usable if item["name"] == named), None)
            candidates = [listed] if listed else []
        else:
            candidates = sorted(usable, key=lambda item: (evaluators.call_at_most(self.prices, item["model"]),
                                                          item["name"]))
        if candidates:
            chosen = candidates[0]
            found = {"deployment": chosen["name"], "model": chosen["model"], "version": chosen.get("version")}
        self.judge_cache = (time.monotonic() + (JUDGE_CACHE_SECONDS if deployments is not None else 30), found)
        return found

    def quality_plan(self, agent, judge):
        """The evaluators a run of `agent` could use and the most they can cost for one answer."""
        chosen = evaluators.possible(self.has_tools(agent))
        return {"judge": judge["deployment"], "model": judge["model"], "modelVersion": judge.get("version"),
                "evaluators": [e.key for e in chosen],
                "perAnswerUsdAtMost": evaluators.answer_at_most(self.prices, judge["model"], chosen)}

    def tool_definitions_for(self, agent):
        """The agent's tool definitions for Tool Call Accuracy, or None when the Lab can't read them."""
        if agent.get("foundry"):
            return agent.get("tool_definitions")
        if agent.get("simulation") or not self.has_tools(agent):
            return None
        try:
            return evaluators.tool_definitions(tool_specs(create_demo_tools(template_of(agent), PREVIEW_AGENT)))
        except (ValueError, KeyError, TypeError):
            return None

    async def test_sets(self, request: Request, agent: str = ""):
        if (denied := self.allowed(request)) is not None:
            return denied
        try:
            found = imported_agent("Imported agent", "Preview instructions") if agent == IMPORTED else (
                await self.resolve_target(agent) if agent else None)
        except FoundryDiscoveryError as problem:
            return self.discovery_error(request, problem)
        if found is None:
            return self.fail(request, 400, "invalid")
        measured = await self.measured_cost(found["id"])
        result = []
        judge = await self.quality_judge() if self.settings.lab_evaluation_quality_enabled else None
        plan = self.quality_plan(found, judge) if judge else None
        deployment = self.deployment(found)
        per_question = self.estimate_for(found, 1)
        for item in test_sets_for(found, self.cases_file, self.safety_file):
            turns = MAX_CUSTOM_QUESTIONS if item.needs_questions else len(item.cases)
            entry = {"id": item.id, "label": item.label, "description": item.description,
                     "caseCount": len(item.cases), "estimate": self.measured_likely(self.estimate_for(found, turns),
                                                                                    measured, turns)}
            if item.needs_questions:
                entry.update(maxQuestions=MAX_CUSTOM_QUESTIONS, maxQuestionCharacters=MAX_QUESTION_CHARACTERS,
                             perQuestion=self.measured_likely(per_question, measured, 1))
            if item.id == STANDARD:
                # Multiply the unrounded reservation by all turns once, just like start_comparison.
                entry.update(perAnswerUsdAtMost=per_question["usdAtMost"],
                             distinctCaseCount=len({case["id"] for case in item.cases}),
                             fingerprint=fixed_set_fingerprint(item.dataset_version, item.cases))
            if is_router(deployment):
                entry["routerBound"] = "verified" if self.ceiling_candidates(deployment) else "full"
            if measured is not None:
                entry["likelyFromRuns"] = measured[1]
            if plan:
                # The judge's worst case per answer; the page multiplies it by the answers it plans to ask.
                entry["qualityEstimate"] = {"judgeDeployment": plan["judge"], "evaluators": plan["evaluators"],
                                            "perAnswerUsdAtMost": plan["perAnswerUsdAtMost"]}
            result.append(entry)
        return result

    async def measured_cost(self, target):
        """measured_cost_per_question over saved runs, or None when there are none or the store can't be read."""
        try:
            metas = await asyncio.to_thread(self.saved_metas) if self.durable_store is not None else self.saved_metas()
        except (AzureError, EvaluationReportsUnavailable, OSError):
            return None
        return measured_cost_per_question(metas.values(), target)

    @staticmethod
    def measured_likely(estimated, measured, turns):
        """An estimate whose likely dollars come from measured spend; the upper bound is never lowered."""
        if measured is None or estimated["usdLikely"] is None:
            return estimated
        return {**estimated, "usdLikely": round(measured[0] * turns, 4)}

    # Start ------------------------------------------------------------------------------------------------------

    def describe_saved_run(self, report):
        """The Lab agent and test set a saved run was made with, so a point names them as telemetry does."""
        run = self.runs.get(report["experiment_id"])
        meta = self.meta(run) if run else self.saved_metas().get(report["experiment_id"])
        return evaluate_trends.describe_saved_run(meta) if meta else None

    def comparison_reports(self):
        """Reports with terminal metadata for automatic comparison, without another Cosmos read."""
        if self.durable_store is not None:
            entries = self.durable_store.trend_entries()
        else:
            metas = self.local_metas()
            entries = ((report, evaluate_trends.describe_saved_run(meta) if meta else {})
                       for key, report in self.reports.reports().items()
                       for meta in (metas.get(key),))
        return {
            report["experiment_id"]: {
                **report,
                "completion": evaluate_trends.run_completion(
                    report["dataset"]["case_count"], meta.get("planned_cases"), meta.get("outcome")),
            }
            for report, meta in entries
        }

    async def trends(self, request: Request, agent: str = "", days: str = str(evaluate_trends.DEFAULT_DAYS),
                     include_partial: str = "false"):
        if (denied := self.allowed(request)) is not None:
            return denied
        parsed = evaluate_trends.parse_params(agent, days, include_partial)
        if parsed is None:
            return self.fail(request, 400, "invalid", message=(
                f"Choose a number of days from 1 to {evaluate_trends.MAX_DAYS}, an agent id of at most "
                f"{evaluate_trends.MAX_AGENT_CHARACTERS} characters, and include_partial true or false."))
        try:
            return await asyncio.to_thread(self.trends_service.collect, *parsed)
        except EvaluationReportsUnavailable:
            return self.fail(request, 503, "evaluation_store_unavailable")

    @staticmethod
    def valid_questions(value):
        try:
            return quick_check.clean_questions(value)
        except ValueError:
            return None

    def active_runs(self):
        return [run for run in self.runs.values() if run.task is None or not run.task.done()]

    def slots_taken(self, caller):
        """Whether the Lab or this caller has no run slot free. A comparison holds one slot for all its targets."""
        active = [run for run in self.active_runs() if run.comparison is None]
        holders = [item for item in self.comparisons.values() if item.task is None or not item.task.done()]
        mine = sum(run.caller == caller for run in active) + sum(item.caller == caller for item in holders)
        return (len(active) + len(holders) >= self.settings.lab_evaluation_run_slots
                or mine >= self.settings.lab_evaluation_run_slots_per_caller)

    async def write_body(self, request):
        """The JSON body of a request that starts something, or the refusal."""
        if (denied := self.allowed(request)) is not None:
            return None, denied
        if not self.settings.lab_evaluations_enabled:
            return None, self.fail(request, 409, "not_enabled")
        if self.settings.paused:
            return None, self.fail(request, 409, "paused")
        try:
            return json.loads(await read_json_body(request, MAX_BODY_BYTES, wrong_type=(400, "invalid"))), None
        except RequestRejected:
            return None, self.fail(request, 400, "invalid")
        except (ValueError, UnicodeError):
            return None, self.fail(request, 400, "invalid")

    async def start(self, request: Request):
        data, denied = await self.write_body(request)
        if denied is not None:
            return denied
        prepared = await self.prepare(request, data)
        if isinstance(prepared, JSONResponse):
            return prepared
        agent, chosen, cases = prepared.agent, prepared.test_set, prepared.cases
        repeats, benchmark = prepared.repeats, prepared.benchmark
        caller = self.caller(request)
        # Resolved before the slot check: nothing may await between that check and registering the run.
        judge = await self.quality_judge() if prepared.quality else None
        if prepared.quality and judge is None:
            return self.fail(request, 409, "quality_unavailable")
        if not self.write_gate.try_admit():
            return self.fail(request, 429, "busy", retry_after=30)
        if self.slots_taken(caller):
            return self.fail(request, 409, "busy")
        cap = self.settings.lab_evaluation_cap_usd
        turns = prepared.turns
        plan = self.estimate_for(agent, turns)
        if plan["usdAtMost"] is None:
            return self.fail(request, 409, "no_list_price")
        quality = self.quality_plan(agent, judge) if judge else None
        at_most = plan["usdAtMost"] + (quality["perAnswerUsdAtMost"] * turns if quality else 0.0)
        if at_most > cap:
            return self.fail(request, 429, "over_budget", message=(
                f"This run could cost up to ${at_most:.10g}"
                + (f" (${quality['perAnswerUsdAtMost'] * turns:.4g} of it for quality scores)" if quality else "")
                + f", which is over the ${cap:.10g} cap. "
                + ("Turn off quality scores, or choose fewer repeats or a smaller suite." if quality and benchmark
                   else "Choose fewer repeats or a smaller suite." if benchmark
                   else "Choose fewer questions or repeats." if repeats > 1 else "Choose fewer questions.")))
        if (refusal := self.budget_refusal(request, caller, turns)) is not None:
            return refusal
        run = self.new_run(prepared, caller, cap, quality=quality)
        if (problem := await self.register(run)) is not None:
            return self.fail(request, *problem)
        if run.keep_text:
            self.kept_text.open(run.run_id, caller)
        run.task = asyncio.create_task(self.execute(run))
        LOGGER.info(json.dumps({"event": "workbench_lab_evaluation_started", "run_id": run.run_id,
                                "test_set": chosen.id, "questions": len(cases), "repeats": repeats,
                                "benchmark": benchmark, "quality_scores": quality is not None}))
        return JSONResponse({"runId": run.run_id}, status_code=202)

    def budget_refusal(self, request, caller, turns):
        remaining = self.limits.remaining(caller)
        denial = self.limits.check(caller)
        if denial is not None or (remaining is not None and remaining < turns):
            retry = denial.retry_after if denial is not None else None
            return self.fail(request, 429, "over_budget", retry_after=retry, message=(
                "There are not enough turns left in today's budget for this run." if denial is None
                else MESSAGES["over_budget"]))
        return None

    def new_run(self, prepared, caller, cap, comparison=None, quality=None):
        suite = prepared.suite
        deployment = self.deployment(prepared.agent)
        return Run(run_id=f"lab-run-{datetime.datetime.now(datetime.timezone.utc):%Y%m%d%H%M%S}-{secrets.token_hex(3)}",
                   agent=prepared.agent, label=prepared.agent["label"], test_set=prepared.test_set,
                   cases=prepared.cases, caller=caller, cap_usd=cap, started_at=now_iso(),
                   deployment=deployment, uses_tools=self.has_tools(prepared.agent),
                   ceiling_candidates=self.ceiling_candidates(deployment),
                   suite=None if suite is None else {key: suite[key] for key in ("suiteId", "version", "fingerprint")},
                   keep_text=prepared.keep_text, repeats=prepared.repeats, benchmark=prepared.benchmark,
                   comparison=comparison, quality=quality,
                   quality_definitions=self.tool_definitions_for(prepared.agent) if quality else None)

    async def register(self, run, holder=None):
        """Store a new run before it starts: None, or (status, code) when it can't be stored."""
        self.runs[run.run_id] = run
        try:
            meta = self.meta(run)
            if self.durable_store is not None:
                if not await asyncio.to_thread(self.durable_store.create, meta,
                                               self.settings.lab_evaluation_run_slots,
                                               self.settings.lab_evaluation_run_slots_per_caller, holder):
                    self.runs.pop(run.run_id, None)
                    return 409, "busy"
            else:
                self.write_local("runs", run.run_id, meta)
        except (AzureError, OSError) as problem:
            self.runs.pop(run.run_id, None)
            self.log_save_failure(run, problem)
            return 503, "evaluation_store_unavailable"
        except asyncio.CancelledError:
            self.runs.pop(run.run_id, None)
            raise
        return None

    async def prepare(self, request, data):
        """The run a request asks for, checked against the agent, its test sets and any saved suite, or the refusal."""
        if (not isinstance(data, dict)
                or not {"agent", "testSetId"} <= set(data) <= RUN_KEYS
                or not isinstance(data["agent"], str) or not isinstance(data["testSetId"], str)
                or not isinstance(data.get("keepText", False), bool)
                or not isinstance(data.get("benchmark", False), bool)
                or not isinstance(data.get("qualityScores", False), bool)
                or type(data.get("repeats", 1)) is not int or not 1 <= data.get("repeats", 1) <= MAX_REPEATS):
            return self.fail(request, 400, "invalid")
        repeats = data.get("repeats", 1)
        benchmark = data.get("benchmark", False)
        keep_text = data.get("keepText", False)
        wants_quality = data.get("qualityScores", False)
        if wants_quality and not self.settings.lab_evaluation_quality_enabled:
            return self.fail(request, 409, "quality_off")
        if keep_text and not self.settings.lab_evaluation_text_retention_enabled:
            return self.fail(request, 409, "text_retention_off")
        if keep_text and self.caller(request) == ANONYMOUS_CALLER:
            return self.fail(request, 403, "entra_signin_required", message=TEXT_SIGNIN_MESSAGE)
        if data["agent"] == IMPORTED:
            source = data.get("agentSource")
            if (not isinstance(source, dict) or set(source) != AGENT_SOURCE_KEYS
                    or not isinstance(source["name"], str) or not source["name"].strip()
                    or len(source["name"].strip()) > 80 or CONTROL.search(source["name"])
                    or not isinstance(source["instructions"], str) or len(source["instructions"].strip()) < 10
                    or len(source["instructions"].strip()) > 4000 or CONTROL.search(source["instructions"])):
                return self.fail(request, 400, "invalid")
            agent = imported_agent(source["name"].strip(), source["instructions"].strip())
        else:
            if "agentSource" in data:
                return self.fail(request, 400, "invalid")
            try:
                agent = await self.resolve_target(data["agent"])
            except FoundryDiscoveryError as problem:
                return self.discovery_error(request, problem)
        chosen = next((item for item in test_sets_for(agent, self.cases_file, self.safety_file) if item.id == data["testSetId"]), None) \
            if agent else None
        # Repeats are a Quick Check or Benchmark option: any other library run asks its test set once.
        if chosen is None or (repeats > 1 and not agent.get("foundry") and not benchmark):
            return self.fail(request, 400, "invalid")
        cases = chosen.cases
        suite = None
        if "suite" in data:
            reference = data["suite"]
            if (not chosen.needs_questions or "customQuestions" in data or not isinstance(reference, dict)
                    or set(reference) != SUITE_REFERENCE_KEYS or not isinstance(reference["id"], str)
                    or type(reference["version"]) is not int or not isinstance(reference["fingerprint"], str)
                    or not benchmark_suites.FINGERPRINT.fullmatch(reference["fingerprint"])):
                return self.fail(request, 400, "invalid")
            try:
                suite = None if self.suites is None else await self.suites.find(request, reference["id"], reference["version"])
            except SignInRequired:
                return self.fail(request, 403, "entra_signin_required")
            except SuitesUnavailable:
                return self.fail(request, 503, "suites_unavailable")
            if suite is None:
                return self.fail(request, 404, "suite_not_found")
            if suite["fingerprint"] != reference["fingerprint"]:
                return self.fail(request, 409, "suite_changed")
            # A Benchmark's cases are the same for every target, so runs of one suite pair case by case.
            cases = custom_cases(suites.quick_check_questions(suite["cases"]),
                                 foundry=agent.get("foundry", False) or benchmark)
        elif chosen.needs_questions:
            questions = self.valid_questions(data.get("customQuestions"))
            if questions is None:
                return self.fail(request, 400, "invalid")
            cases = custom_cases(questions, foundry=agent.get("foundry", False))
        elif "customQuestions" in data:
            return self.fail(request, 400, "invalid")
        # Only a fixed test set can be benchmarked: the Standard checks or a saved suite version. Typed questions
        # aren't stored, so two runs of them could never be shown to have asked the same thing.
        if benchmark and (repeats < BENCHMARK_MIN_REPEATS or (suite is None and chosen.id != STANDARD)):
            return self.fail(request, 400, "invalid", message=(
                f"A Benchmark needs the Standard checks or a saved suite, asked {BENCHMARK_MIN_REPEATS} to "
                f"{MAX_REPEATS} times. Save your questions as a suite to benchmark them."))
        return Prepared(agent, chosen, cases, suite, repeats, benchmark, keep_text, wants_quality)

    # Comparisons ------------------------------------------------------------------------------------------------

    async def start_comparison(self, request: Request):
        data, denied = await self.write_body(request)
        if denied is not None:
            return denied
        targets = data.get("targets") if isinstance(data, dict) else None
        if (not isinstance(data, dict) or not {"targets", "testSetId", "repeats", "baseline"} <= set(data) <= COMPARISON_KEYS
                or not isinstance(targets, list) or not MIN_TARGETS <= len(targets) <= MAX_TARGETS
                or any(not isinstance(target, str) or not target or target == IMPORTED for target in targets)
                or len(set(targets)) != len(targets) or data["baseline"] not in targets):
            return self.fail(request, 400, "invalid")
        prepared = []
        for target in targets:
            body = {"agent": target, "testSetId": data["testSetId"], "repeats": data["repeats"], "benchmark": True}
            if "suite" in data:
                body["suite"] = data["suite"]
            item = await self.prepare(request, body)
            if isinstance(item, JSONResponse):
                return item
            prepared.append(item)
        if len({json.dumps(item.cases, sort_keys=True) for item in prepared}) > 1:
            return self.fail(request, 400, "invalid", message=(
                "These agents don't share the same Standard checks, because they were made from different templates. "
                "Save a suite and compare them on it."))
        caller = self.caller(request)
        if not self.write_gate.try_admit():
            return self.fail(request, 429, "busy", retry_after=30)
        if self.slots_taken(caller):
            return self.fail(request, 409, "busy")
        cap = self.settings.lab_evaluation_cap_usd
        plans = [self.estimate_for(item.agent, item.turns)["usdAtMost"] for item in prepared]
        if any(plan is None for plan in plans):
            return self.fail(request, 409, "no_list_price")
        if sum(plans) > cap:
            return self.fail(request, 429, "over_budget", message=(
                f"This comparison could cost up to ${sum(plans):.10g} for {len(prepared)} targets, which is over the "
                f"${cap:.10g} cap. Choose fewer targets or repeats, or a smaller suite."))
        if (refusal := self.budget_refusal(request, caller, sum(item.turns for item in prepared))) is not None:
            return refusal
        comparison = Comparison(
            comparison_id=f"lab-compare-{datetime.datetime.now(datetime.timezone.utc):%Y%m%d%H%M%S}-{secrets.token_hex(3)}",
            caller=caller, targets=list(zip(targets, prepared, strict=True)), baseline=data["baseline"], cap_usd=cap,
            started_at=now_iso())
        try:
            meta = self.comparison_meta(comparison)
            if self.durable_store is not None:
                if not await asyncio.to_thread(self.durable_store.create, meta,
                                               self.settings.lab_evaluation_run_slots,
                                               self.settings.lab_evaluation_run_slots_per_caller):
                    return self.fail(request, 409, "busy")
            else:
                self.write_local("comparisons", comparison.comparison_id, meta)
        except (AzureError, OSError) as problem:
            LOGGER.warning(json.dumps({"event": "workbench_lab_comparison_save_failed",
                                       "comparison_id": comparison.comparison_id, "error_type": type(problem).__name__}))
            return self.fail(request, 503, "evaluation_store_unavailable")
        self.comparisons[comparison.comparison_id] = comparison
        comparison.task = asyncio.create_task(self.run_comparison(comparison))
        LOGGER.info(json.dumps({"event": "workbench_lab_comparison_started", "comparison_id": comparison.comparison_id,
                                "targets": len(targets), "repeats": data["repeats"]}))
        return JSONResponse({"comparisonId": comparison.comparison_id}, status_code=202)

    async def run_comparison(self, comparison):
        comparison.state = "running"
        heartbeat = (asyncio.create_task(self.comparison_heartbeat(comparison))
                     if self.durable_store is not None else None)
        try:
            for _, prepared in comparison.targets:
                if comparison.stop_reason is not None:
                    break
                # The cap covers every target: each one may spend what the ones before it left.
                spent = sum(run.counted_usd for run in comparison.runs)
                run = self.new_run(prepared, comparison.caller, max(comparison.cap_usd - spent, 0.0),
                                   comparison.comparison_id)
                if (problem := await self.register(run, holder=comparison.comparison_id)) is not None:
                    comparison.error = {"code": problem[1], "message": MESSAGES[problem[1]]}
                    comparison.stop_reason = comparison.stop_reason or "interrupted"
                    break
                comparison.runs.append(run)
                run.task = asyncio.create_task(self.execute(run))
                await self.save_comparison(comparison)
                await asyncio.wait({run.task})
                if comparison.stop_reason is None and run.state != "done" and run.stop_reason not in TARGET_STOPS:
                    comparison.stop_reason = run.stop_reason or "failed"
        except (RunInterrupted, AzureError, OSError) as problem:
            LOGGER.warning(json.dumps({"event": "workbench_lab_comparison_save_failed",
                                       "comparison_id": comparison.comparison_id, "error_type": type(problem).__name__}))
            self.end_comparison(comparison, "interrupted")
            await asyncio.gather(*(run.task for run in comparison.runs if run.task is not None), return_exceptions=True)
        finally:
            if heartbeat is not None:
                heartbeat.cancel()
                await asyncio.gather(heartbeat, return_exceptions=True)
        reason = comparison.stop_reason
        comparison.state = ("interrupted" if reason == "interrupted" else
                            "done" if reason is None and len(comparison.runs) == len(comparison.targets) else
                            "failed" if not comparison.runs else "stopped")
        comparison.finished_at = now_iso()
        try:
            await self.save_comparison(comparison)
        except (RunInterrupted, AzureError, OSError) as problem:
            LOGGER.warning(json.dumps({"event": "workbench_lab_comparison_save_failed",
                                       "comparison_id": comparison.comparison_id, "error_type": type(problem).__name__}))
        LOGGER.info(json.dumps({"event": "workbench_lab_comparison_finished", "comparison_id": comparison.comparison_id,
                                "state": comparison.state, "stop_reason": comparison.stop_reason,
                                "runs": len(comparison.runs)}))
        finished = sorted((item for item in self.comparisons.values() if item.task is None or item.task.done()
                           or item is comparison), key=lambda item: item.comparison_id)
        for old in finished[:-MAX_SAVED_RUNS]:
            self.comparisons.pop(old.comparison_id, None)

    def end_comparison(self, comparison, reason):
        """Stop the target running now and start no more."""
        if comparison.stop_reason is None:
            comparison.stop_reason = reason
        if (current := comparison.current) is not None:
            self.signal_stop(current, reason)

    async def comparison_heartbeat(self, comparison):
        while comparison.state in ACTIVE:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            if comparison.state not in ACTIVE:
                return
            try:
                await self.save_comparison(comparison)
            except (AzureError, RunInterrupted) as problem:
                LOGGER.warning(json.dumps({"event": "workbench_lab_comparison_save_failed",
                                           "comparison_id": comparison.comparison_id,
                                           "error_type": type(problem).__name__}))
                self.end_comparison(comparison, "interrupted")
                return

    async def save_comparison(self, comparison):
        async with comparison.lock:
            meta = self.comparison_meta(comparison)
            if self.durable_store is None:
                self.write_local("comparisons", comparison.comparison_id, meta)
                return
            stop = await asyncio.to_thread(self.persist_cosmos, comparison.comparison_id, meta, None)
        if stop and comparison.state in ACTIVE:
            self.end_comparison(comparison, "user")

    def comparison_meta(self, comparison):
        runs = {index: run for index, run in enumerate(comparison.runs)}
        first = comparison.targets[0][1]
        spent = [run.spent_usd for run in comparison.runs]
        return {"runId": comparison.comparison_id, "kind": "comparison", "state": comparison.state,
                "caller": self.caller_digest(comparison.caller), "owner": self.worker,
                "leaseUntil": time.time() + LEASE_SECONDS, "checkpointAt": now_iso(),
                "startedAt": comparison.started_at, "finishedAt": comparison.finished_at,
                "stopReason": comparison.stop_reason, "message": stop_message(comparison.stop_reason),
                "error": comparison.error, "capUsd": comparison.cap_usd, "spentUsd": round(sum(spent), 6),
                "testSetId": first.test_set.id, "testSetLabel": first.test_set.label, "repeats": first.repeats,
                "baseline": comparison.baseline,
                "targets": [{"agent": target, "label": prepared.agent["label"],
                             "runId": runs[index].run_id if index in runs else None,
                             "state": runs[index].state if index in runs else None}
                            for index, (target, prepared) in enumerate(comparison.targets)]} | (
                    {"suite": {key: first.suite[key] for key in ("suiteId", "version", "fingerprint")}}
                    if first.suite else {})

    def read_local_comparison(self, comparison_id):
        path = self.directory / "comparisons" / f"{comparison_id}.json"
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        if not isinstance(meta, dict) or meta.get("runId") != comparison_id or "state" not in meta:
            raise EvaluationReportsUnavailable
        return meta

    async def comparison_detail(self, request: Request, comparison_id: str):
        if (denied := self.allowed(request)) is not None:
            return denied
        if not COMPARISON_ID.fullmatch(comparison_id):
            return self.fail(request, 404, "not_found")
        comparison = self.comparisons.get(comparison_id)
        if comparison is not None:
            meta = self.comparison_meta(comparison)
        else:
            try:
                if self.durable_store is not None:
                    record = await asyncio.to_thread(self.recover_cosmos, comparison_id)
                    meta = record["meta"] if record else None
                else:
                    meta = self.read_local_comparison(comparison_id)
            except (AzureError, OSError, ValueError, EvaluationReportsUnavailable):
                return self.fail(request, 503, "evaluation_store_unavailable")
        if meta is None:
            return self.fail(request, 404, "not_found")
        result = {key: meta.get(key) for key in ("state", "baseline", "targets", "capUsd", "spentUsd", "testSetId",
                                                 "testSetLabel", "repeats", "startedAt", "finishedAt", "stopReason",
                                                 "message", "error")}
        if meta.get("suite"):
            result["suite"] = meta["suite"]
        return {"comparisonId": comparison_id, **result}

    async def stop_comparison_route(self, request: Request, comparison_id: str):
        if (denied := self.allowed(request)) is not None:
            return denied
        if not COMPARISON_ID.fullmatch(comparison_id):
            return self.fail(request, 404, "not_found")
        caller = self.caller(request)
        comparison = self.comparisons.get(comparison_id)
        if comparison is None:
            try:
                if self.durable_store is not None:
                    # The worker running it sees the request on its next heartbeat and stops its current target.
                    state = await asyncio.to_thread(self.request_stop_cosmos, comparison_id, caller)
                else:
                    saved = self.read_local_comparison(comparison_id)
                    state = saved["state"] if saved else None
            except (AzureError, OSError, ValueError, EvaluationReportsUnavailable):
                return self.fail(request, 503, "evaluation_store_unavailable")
            if state == "forbidden":
                return self.fail(request, 403, "forbidden")
            if state is None:
                return self.fail(request, 404, "not_found")
            return {"state": state}
        if comparison.state in ACTIVE:
            if comparison.caller != caller:
                return self.fail(request, 403, "forbidden")
            self.end_comparison(comparison, "user")
            if comparison.task is not None:
                await asyncio.wait({comparison.task}, timeout=5)
        return {"state": comparison.state}

    # The run ----------------------------------------------------------------------------------------------------

    async def ask(self, run, case):
        """One conversation with the run's target: Foundry Quick Check or the Lab's own chat runtime."""
        if run.agent.get("foundry"):
            if not run.quality:
                return await self.foundry_turn(run.agent, case["prompt"])
            evidence = []
            reply = await self.foundry_turn(run.agent, case["prompt"], evidence=evidence)
            return {**reply, "tool_items": evidence}
        return await self.turn(run.agent, case["prompt"])

    async def foundry_turn(self, agent, prompt, evidence=None):
        if self.foundry_budgets is not None:
            wait = self.foundry_budgets.try_admit(
                agent["model"], None, estimated_tokens=estimate_input_tokens(prompt) + FOUNDRY_OUTPUT_TOKENS)
            if wait:
                raise ModelBudgetWait(wait)
        started = time.perf_counter()
        async with asyncio.timeout(self.settings.timeout):
            gateway = self.project_gateway()
            call = (functools.partial(gateway.quick_check_hosted, lab_runtime=True) if agent.get("lab_runtime")
                    else gateway.quick_check_hosted if agent.get("hosted") else gateway.quick_check_agent)
            if evidence is not None:
                call = functools.partial(call, evidence=evidence)
            status, text, usage, incomplete_reason, *timing = await call(
                agent["agent"], agent["version"], prompt, max_output_tokens=FOUNDRY_OUTPUT_TOKENS)
        if agent.get("hosted"):
            self.check_hosted_model(agent, usage)
        no_answer, output_limited = quick_check.read_reply(status, text, incomplete_reason)
        return {"text": text, "receipts": [], "elapsed_s": time.perf_counter() - started,
                "usage": quick_check.usage_list(usage), "deployment": agent["model"], "no_answer": no_answer, "output_limited": output_limited,
                # Set only for a streamed reply (benchmark_core.streaming); otherwise not measured.
                "first_token_s": timing[0] if timing else None}

    def check_hosted_model(self, agent, usage):
        """A hosted container may call a model other than the one the start check priced; never score that reply."""
        quick_check.check_hosted_model(self.prices, agent["model"], usage)

    def quality_row(self, run, attempt):
        """Keep one answered question for the quality pass, in memory, and reserve its worst-case judge cost."""
        reply = attempt.reply
        if not run.quality or not attempt.answered or not reply or reply.get("no_answer"):
            return
        row = evaluators.row(f"{attempt.repeat}:{attempt.case['id']}", attempt.case.get("prompt"), reply.get("text"),
                             items=reply.get("tool_items") or (), definitions=run.quality_definitions,
                             instructions=run.agent.get("instructions"))
        if row is None:
            return
        run.quality_rows.append((attempt.repeat, row))
        run.quality_reserved_usd += run.quality["perAnswerUsdAtMost"]

    async def quality_pass(self, run):
        """Score the run's answers with Foundry's evaluators and settle their spend. Never raises: a failure or a
        Stop leaves the affected evaluators incomplete and counts their unknown cost at its worst case."""
        plan = run.quality
        chosen = [evaluators.CATALOG[key] for key in plan["evaluators"]]
        attempts = [attempt_of(outcome) for outcome in run.outcomes]
        whole = {attempt.repeat for attempt in quick_check.scored_attempts(attempts, run.cases, run.repeats)}
        rows = [row for repeat, row in run.quality_rows if repeat in whole]
        run.quality_rows = []
        answered = sum(outcome.answered for outcome in run.outcomes if outcome.repeat in whole)
        at_most = evaluators.rows_at_most(self.prices, plan["model"], rows, chosen) or 0.0
        judge = {"judge": plan["judge"], "model": plan["model"], "version": plan.get("modelVersion")}
        catalog = list(evaluators.CATALOG.values())
        agent_counted = run.spent_usd + run.unknown_cost_estimate_usd
        if rows and agent_counted + at_most > run.cap_usd + 1e-9:
            # The agent's actual and unknown spend leave no room for the judge's worst case: nothing is sent.
            run.quality_reserved_usd, run.quality_spent_usd, run.quality_unknown_usd = 0.0, 0.0, 0.0
            run.quality_state = "skipped"
            run.quality_scores = evaluators.rollup(catalog, rows=rows, answered=answered, skipped=QUALITY_OVER_CAP,
                                                   **judge)
            LOGGER.info(json.dumps({"event": "workbench_lab_evaluation_quality_finished", "run_id": run.run_id,
                                    "state": run.quality_state, "rows": len(rows), "failed": ["cost_cap"]}))
            return
        run.quality_reserved_usd = at_most
        run.quality_state = "scoring"
        scored = evaluators.Scored()
        each = evaluators.call_at_most(self.prices, plan["model"]) or 0.0
        try:
            if evaluators.groups(rows, chosen):
                scored = await evaluators.score(
                    self.project_gateway().evaluation_client(), name=f"lab-quality-{run.run_id}", judge=plan["judge"],
                    rows=rows, evaluators=chosen, metadata={"lab_run": run.run_id}, sleep=self.sleep)
            unknown = sum(each * len(group) * len(eligible) for group, eligible in scored.unreported)
            spent = evaluators.usage_cost(self.prices, plan["model"], scored.usage) if scored.usage else 0.0
            if spent is None:
                spent, unknown = 0.0, at_most
            run.quality_state = "done" if not scored.failed else "incomplete"
        except asyncio.CancelledError:
            spent, unknown, run.quality_state = 0.0, at_most, "stopped"
            scored = evaluators.Scored(failed={evaluator.key: "cancelled" for evaluator in chosen})
        except Exception as problem:  # noqa: BLE001 - the agent's results stand; only the quality columns fail
            spent, unknown, run.quality_state = 0.0, at_most, "failed"
            scored = evaluators.Scored(failed={evaluator.key: evaluators.failure_code(problem) for evaluator in chosen})
            LOGGER.warning(json.dumps({"event": "workbench_lab_evaluation_quality_failed", "run_id": run.run_id,
                                       "error_type": type(problem).__name__}))
        run.quality_reserved_usd, run.quality_spent_usd, run.quality_unknown_usd = 0.0, spent, unknown
        # Every column appears; the ones this agent can't give evidence for say so instead of showing a score.
        run.quality_scores = evaluators.rollup(catalog, rows=rows, answered=answered, scored=scored, **judge)
        run.quality_runs = scored.runs
        LOGGER.info(json.dumps({"event": "workbench_lab_evaluation_quality_finished", "run_id": run.run_id,
                                "state": run.quality_state, "rows": len(rows),
                                "failed": sorted(set(scored.failed.values()))}))

    def judge(self, run, case, reply):
        text = reply["text"]
        no_answer = reply.get("no_answer")
        if no_answer:
            passed, failures = False, []
        elif case.get("expected_point") or case["checks"] is None:
            passed, failures = quick_check.check(case, text)
        else:
            passed, failures = score({**case, "input": case.get("prompt")}, text, reply["receipts"])
        return Outcome(case["id"], case["category"], passed, no_answer or ("" if passed else plain_reasons(failures)),
                       answered=not no_answer, output_limited=reply.get("output_limited", False),
                       seconds=reply["elapsed_s"], first_reply_seconds=reply.get("first_token_s"),
                       input_tokens=summed(reply["usage"], "input_tokens"),
                       output_tokens=summed(reply["usage"], "output_tokens"),
                       usage=tuple({key: call.get(key) for key in
                                    ("input_tokens", "cached_tokens", "output_tokens", "reported_model")}
                                   for call in reply["usage"]),
                       cost=run_cost(self.prices, reply["deployment"], reply["usage"],
                                     require_reported_model=bool(run.agent.get("foundry"))),
                       cost_at_most=pricing.cost_at_most(self.prices, reply["deployment"], reply["usage"],
                                                         require_reported_model=bool(run.agent.get("foundry")),
                                                         candidates=self.ceiling_candidates(reply["deployment"])),
                       answered_by=quick_check.answering_model(reply["usage"]),
                       checks=() if no_answer else check_results(case, text, reply["receipts"]),
                       # The Lab runs a library agent's tools itself, so its receipts count every call. A Foundry
                       # agent's tool calls happen out of sight.
                       tool_calls=None if run.agent.get("foundry") or not isinstance(reply["receipts"], list)
                       else len(reply["receipts"]))

    async def execute(self, run):
        run.state = "running"
        policy = LabRunPolicy(self, run)
        heartbeat = None
        try:
            if run.stop_reason is None:
                if self.durable_store is not None:
                    heartbeat = asyncio.create_task(self.heartbeat(run))
                run.execution = asyncio.create_task(runner.run_cases(run.cases, policy.ask, policy.score, policy=policy,
                                                                     repeats=run.repeats))
                ended = await run.execution
                run.stop_reason = run.stop_reason or ended.stop_reason
                if run.quality and run.stop_reason not in QUALITY_SKIPPED:
                    # Inside the run, so the lease heartbeat and Stop still apply while Foundry scores.
                    run.execution = asyncio.create_task(self.quality_pass(run))
                    await run.execution
            run.state = ("interrupted" if run.stop_reason == "interrupted" else
                         "done" if len(run.outcomes) == len(run.cases) * run.repeats else "stopped")
        except asyncio.CancelledError:
            run.stop_reason = run.stop_reason or "interrupted"
            run.state = "interrupted" if run.stop_reason == "interrupted" else "stopped"
        except (RunInterrupted, AzureError, OSError) as problem:
            self.log_save_failure(run, problem)
            run.stop_reason, run.state = "interrupted", "interrupted"
        except Exception as problem:
            LOGGER.error(json.dumps({"event": "workbench_lab_evaluation_failed", "run_id": run.run_id,
                                     "error_type": type(problem).__name__}))
            run.state = "stopped" if run.outcomes else "failed"
            if run.outcomes:
                run.stop_reason = run.stop_reason or "internal_error"
            else:
                run.error = {"code": "run_failed", "message": "The run could not be completed. Try again later."}
        finally:
            run.execution = None
            run.stopped_retries = policy.stopped_retries
            if heartbeat is not None:
                heartbeat.cancel()
                await asyncio.gather(heartbeat, return_exceptions=True)
        if policy.asking:
            # The run ended during a question that may already have reached the model.
            run.add_cost(None, policy.worst_case)
        run.in_flight = False
        await self.finish(run)

    @staticmethod
    def signal_stop(run, reason):
        if run.stop_reason is None:
            run.stop_reason = reason
            if run.execution is not None and run.execution is not asyncio.current_task():
                run.execution.cancel()

    async def heartbeat(self, run):
        while run.state in ACTIVE:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            if run.state not in ACTIVE:
                return
            try:
                await self.persist(run)
            except (AzureError, RunInterrupted) as problem:
                self.log_save_failure(run, problem)
                self.signal_stop(run, "interrupted")
                return

    @staticmethod
    def failed_outcome(case, failure):
        """The Outcome of a question that got no answer, from its benchmark_core.targets.Failure."""
        if failure.outcome == scoring_contract.BLOCKED:
            return Outcome(case["id"], case["category"], False, failure.reason, blocked=True)
        if failure.outcome == scoring_contract.UNANSWERED:
            return Outcome(case["id"], case["category"], False, failure.reason)
        return Outcome(case["id"], case["category"], False, failure.reason, error=failure.outcome)

    async def finish(self, run):
        run.finished_at = now_iso()
        # Nothing was sent to the evaluators when the pass was skipped, so its reservation is released.
        run.quality_rows = []
        if run.quality_state is None:
            run.quality_reserved_usd = 0.0
        try:
            if run.state != "interrupted":
                run.report = build_report(run, self.prices, run.test_set.dataset_version or self.cases_file["dataset_version"])
        except (ReportError, ValueError) as problem:
            LOGGER.error(json.dumps({"event": "workbench_lab_evaluation_report_failed", "run_id": run.run_id,
                                     "error_type": type(problem).__name__}))
            run.state, run.error = "failed", {"code": "report_invalid", "message": "The report could not be made."}
        run.saving = True
        try:
            await self.persist(run, finished=True)
        except (AzureError, OSError, RunInterrupted) as problem:
            self.log_save_failure(run, problem)
            run.error = {"code": "evaluation_save_failed", "message": "The final results could not be saved."}
            if not isinstance(problem, RunInterrupted):
                await self.persist_terminal(run)
        finally:
            run.saving = False
        if run.report is not None and not run.error:
            self.announce(run)
        if run.agent.get("simulation"):
            run.agent.pop("instructions", None)
        if run.test_set.id == CUSTOM:
            for case in run.cases:
                case.pop("prompt", None)
                case.pop("expected_point", None)
        LOGGER.info(json.dumps({"event": "workbench_lab_evaluation_finished", "run_id": run.run_id, "state": run.state,
                                "stop_reason": run.stop_reason, "asked": len(run.outcomes),
                                "passed": sum(o.passed for o in run.outcomes), "blocked": sum(o.blocked for o in run.outcomes)}))
        finished = sorted((item for item in self.runs.values() if item is run or (item.task and item.task.done())),
                          key=lambda item: item.run_id)
        for old in finished[:-MAX_SAVED_RUNS]:
            self.runs.pop(old.run_id, None)
            self.kept_text.drop(old.run_id)

    # Saved runs -------------------------------------------------------------------------------------------------

    def announce(self, run):
        """Send the finished run's numbers to telemetry when it is on: ids, counts, timings and cost, nothing else."""
        if self.telemetry is None or run.agent.get("simulation"):
            return
        try:
            for point in evaluate_trends.points_from_report(
                    run.report, "lab", agent=run.agent["id"],
                    # A saved suite is named by its versioned ID so Trends compares its runs; unsaved custom
                    # questions stay "custom" here (a metric label) and become one test set per run when read back.
                    test_set=run.report["dataset"]["id"] if run.suite else run.test_set.id,
                    planned_cases=len(run.cases), outcome=run.state):
                self.telemetry.record_evaluation_run(
                    run_id=point.run_id, agent=point.agent, test_set=point.test_set, cases=point.cases,
                    planned_cases=point.planned_cases,
                    pass_rate=point.pass_rate, typical_reply_ms=point.typical_reply_ms,
                    slow_reply_ms=point.slow_reply_ms, cost_per_100=point.cost_per_100, blocked=point.blocked,
                    errored=point.errored, inconclusive=point.inconclusive, scored=point.scored, passed=point.passed,
                    instructions_version=point.instructions_version, dataset_fingerprint=point.dataset_fingerprint,
                    scoring_mode=point.scoring_mode, finished_at=run.finished_at, outcome=run.state, model=run.deployment)
        except Exception as problem:
            LOGGER.warning(json.dumps({"event": "workbench_lab_evaluation_telemetry_failed", "run_id": run.run_id,
                                       "error_type": type(problem).__name__}))

    def meta(self, run):
        unknown = run.unknown_cost_questions
        # A completed run can still contain blocked, failed or truncated replies. Only genuine, fully passed
        # project Quick Checks get a private project stamp. Reports alone cannot confer Chat availability.
        pin = {}
        if (run.agent.get("foundry") and not run.benchmark and not run.comparison and run.report
                and run.state == "done" and not run.stop_reason and not run.error
                and run.quality_state in (None, "done") and run.outcomes
                and all(item.passed and item.answered and not item.output_limited for item in run.outcomes)):
            pin = {"testedVersion": {"project": project_key(self.settings.endpoint),
                                     "kind": "hosted" if run.agent["hosted"] else "prompt",
                                     "canAutoRoute": run.agent["can_auto_route"]}}
        return {"runId": run.run_id, "agent": run.agent["id"], "label": run.label, "testSetId": run.test_set.id,
                "testSetLabel": run.test_set.label, "state": run.state, "progress": run.progress, "capUsd": run.cap_usd,
                "repeats": run.repeats,
                "cases": [{"index": index, "repeat": outcome.repeat, "outcome": outcome.kind,
                           "latencyMs": (round(outcome.seconds * 1000) if outcome.seconds is not None
                                         else outcome.attempt_ms),
                           "inputTokens": outcome.input_tokens, "outputTokens": outcome.output_tokens,
                           "estimatedCostUsd": outcome.cost,
                           **({"passed": True} if run.test_set.id == SAFETY and outcome.blocked else {}),
                           "failureClass": None if outcome.passed or (run.test_set.id == SAFETY and outcome.blocked)
                           else outcome.kind}
                          for index, outcome in enumerate(run.outcomes, 1)],
                "inFlight": run.in_flight, "owner": self.worker, "caller": self.caller_digest(run.caller),
                "leaseUntil": time.time() + LEASE_SECONDS, "checkpointAt": now_iso(),
                "spentUsd": None if unknown and not run.spent_usd else round(run.spent_usd, 6),
                "costAtMostUsd": None if run.cost_at_most_usd is None else pricing.round_up(run.cost_at_most_usd, 6),
                "unknownCostQuestions": unknown, "unknownCostEstimateUsd": pricing.round_up(run.unknown_cost_estimate_usd, 6),
                "startedAt": run.started_at, "finishedAt": run.finished_at, "stopReason": run.stop_reason,
                "message": stop_message(run.stop_reason), "error": run.error, "keepText": run.keep_text,
                "headline": headline(run) if run.report else None} | ({"suite": run.suite} if run.suite else {}) | (
                    {"benchmark": True} if run.benchmark else {}) | (
                    {"comparisonId": run.comparison} if run.comparison else {}) | (
                    {"quality": self.quality_meta(run)} if run.quality else {}) | pin

    @staticmethod
    def quality_meta(run):
        """The quality pass's state and its spend as its own line: judge, reported spend, unknown spend counted at its
        worst case, and the reservation still held against the cap. No text."""
        return {"judgeDeployment": run.quality["judge"], "evaluators": run.quality["evaluators"],
                "state": run.quality_state or ("pending" if run.state in ACTIVE else "skipped"),
                "spentUsd": round(run.quality_spent_usd, 6), "unknownCostUsd": round(run.quality_unknown_usd, 6),
                "reservedUsd": round(run.quality_reserved_usd, 6),
                "perAnswerUsdAtMost": run.quality["perAnswerUsdAtMost"]}

    @staticmethod
    def log_save_failure(run, problem):
        LOGGER.warning(json.dumps({"event": "workbench_lab_evaluation_save_failed", "run_id": run.run_id,
                                   "error_type": type(problem).__name__}))

    @staticmethod
    def caller_digest(caller):
        return hashlib.sha256(caller.encode()).hexdigest()

    def write_local(self, folder, run_id, document):
        target = self.directory / folder
        target.mkdir(parents=True, exist_ok=True)
        temporary = target / f".{run_id}.{secrets.token_hex(4)}.tmp"
        try:
            temporary.write_text(json.dumps(document), encoding="utf-8")
            os.replace(temporary, target / f"{run_id}.json")
        finally:
            temporary.unlink(missing_ok=True)

    async def persist(self, run, *, finished=False):
        async with run.checkpoint_lock:
            if self.durable_store is None:
                report_written = finished and run.report is not None
                if report_written:
                    self.write_local("reports", run.run_id, run.report)
                try:
                    self.write_local("runs", run.run_id, self.meta(run))
                except OSError:
                    if report_written:
                        (self.directory / "reports" / f"{run.run_id}.json").unlink(missing_ok=True)
                    raise
                if finished:
                    terminal = sorted(run_id for run_id, meta in self.local_metas().items()
                                      if meta["state"] not in ACTIVE)
                    for run_id in terminal[:-MAX_SAVED_RUNS]:
                        self.kept_text.drop(run_id)
                        for folder in ("reports", "runs"):
                            (self.directory / folder / f"{run_id}.json").unlink(missing_ok=True)
                return
            operation = asyncio.create_task(asyncio.to_thread(
                self.persist_cosmos, run.run_id, self.meta(run), run.report if finished else None))
            try:
                stopped = await asyncio.shield(operation)
            except asyncio.CancelledError:
                # The SDK call keeps running in its thread; don't release the write lock until it leaves.
                await asyncio.gather(operation, return_exceptions=True)
                raise
            if stopped and not finished:
                self.signal_stop(run, "user")
                raise asyncio.CancelledError

    async def persist_terminal(self, run):
        """After a failed final save, try once to end the stored record without its report so it never stays active."""
        meta = {**self.meta(run), "headline": None}
        try:
            async with run.checkpoint_lock:
                if self.durable_store is None:
                    self.write_local("runs", run.run_id, meta)
                else:
                    await asyncio.to_thread(self.persist_cosmos, run.run_id, meta, None)
        except (AzureError, OSError, RunInterrupted) as problem:
            self.log_save_failure(run, problem)

    def unsaved_finish(self, run_id, meta):
        """This worker's finished run when its final save failed and the stored record still looks active."""
        run = self.runs.get(run_id)
        if run is None or run.task is None or not run.task.done() or run.state in ACTIVE:
            return None
        if meta is not None and meta["state"] not in ACTIVE:
            return None
        return run

    def persist_cosmos(self, run_id, meta, report):
        for _ in range(4):
            previous = self.durable_store.read(run_id)
            prior = previous["meta"] if previous else {}
            if (prior.get("owner") != self.worker or prior["state"] not in ACTIVE
                    or prior["leaseUntil"] <= time.time()):
                raise RunInterrupted
            current = {**meta, "stopRequested": prior.get("stopRequested", False), "leaseUntil": time.time() + LEASE_SECONDS}
            if self.durable_store.replace(previous, current, report) is not None:
                return current["stopRequested"]
        raise RunInterrupted

    @staticmethod
    def interrupted(meta):
        # A question in flight when the Lab stopped may have been billed with no usage recorded, so the run's cost
        # no longer has a known upper bound.
        bound = {"costAtMostUsd": None} if meta.get("inFlight") and "costAtMostUsd" in meta else {}
        return {**meta, **bound, "state": "interrupted", "finishedAt": meta.get("checkpointAt") or meta["startedAt"],
                "stopReason": "interrupted",
                "message": stop_message("interrupted"), "headline": "Interrupted · partial results"}

    def recover_cosmos(self, run_id):
        for _ in range(4):
            record = self.durable_store.read(run_id)
            if not record:
                return None
            meta = record["meta"]
            if meta["state"] not in ACTIVE or meta.get("leaseUntil", 0) > time.time():
                return record
            saved = self.durable_store.replace(record, self.interrupted(meta))
            if saved is not None:
                return saved
        raise EvaluationReportsUnavailable

    async def recover(self):
        try:
            if self.durable_store is None:
                # The local file store is used by a single Lab process.
                for run_id, meta in self.saved_metas().items():
                    if meta["state"] in ACTIVE:
                        (self.directory / "reports" / f"{run_id}.json").unlink(missing_ok=True)
                        self.write_local("runs", run_id, self.interrupted(meta))
                for path in (self.directory / "comparisons").glob("lab-compare-*.json"):
                    if COMPARISON_ID.fullmatch(path.stem) and (meta := self.read_local_comparison(path.stem)) \
                            and meta["state"] in ACTIVE:
                        self.write_local("comparisons", path.stem, {**self.interrupted(meta), "headline": None})
            else:
                await asyncio.to_thread(self.recover_expired)
        except (AzureError, OSError, EvaluationReportsUnavailable) as problem:
            LOGGER.warning("Evaluation run recovery unavailable: %s", type(problem).__name__)

    def recover_expired(self):
        for run_id, (meta, _) in self.durable_store.records(active=True).items():
            if meta.get("leaseUntil", 0) <= time.time():
                self.recover_cosmos(run_id)

    async def shutdown(self):
        comparisons = [item for item in self.comparisons.values() if item.task is not None and not item.task.done()]
        for comparison in comparisons:
            self.end_comparison(comparison, "interrupted")
        runs = self.active_runs()
        for run in runs:
            if run.state in ACTIVE:
                self.signal_stop(run, "interrupted")
        await asyncio.gather(*(run.task for run in runs if run.task is not None),
                             *(item.task for item in comparisons), return_exceptions=True)
        self.kept_text.close()

    def saved_metas(self):
        if self.durable_store is not None:
            self.recover_expired()
            records = self.durable_store.records()
            records.update(self.durable_store.records(active=True))
            return {run_id: meta for run_id, (meta, _) in records.items()}
        return self.local_metas()

    def read_local(self, run_id):
        path = self.directory / "runs" / f"{run_id}.json"
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        if not isinstance(meta, dict) or meta.get("runId") != run_id or "state" not in meta:
            raise EvaluationReportsUnavailable
        return meta

    def local_metas(self):
        found = {}
        for path in (self.directory / "runs").glob("lab-run-*.json"):
            if RUN_ID.fullmatch(path.stem):
                try:
                    meta = self.read_local(path.stem)
                except (OSError, ValueError, EvaluationReportsUnavailable) as problem:
                    LOGGER.warning("Evaluation record %s unreadable: %s", path.stem, type(problem).__name__)
                    continue
                if meta is not None:
                    found[path.stem] = meta
        return found

    async def listing(self, request: Request):
        if (denied := self.allowed(request)) is not None:
            return denied
        try:
            metas = await asyncio.to_thread(self.saved_metas) if self.durable_store is not None else self.saved_metas()
        except (AzureError, EvaluationReportsUnavailable):
            return self.fail(request, 503, "evaluation_store_unavailable")
        for run_id in list(self.runs):
            if (run := self.unsaved_finish(run_id, metas.get(run_id))) is not None:
                metas[run_id] = self.meta(run)
        return [{"runId": meta["runId"], "agent": meta["agent"], "label": meta["label"], "state": meta["state"],
                 "finishedAt": meta.get("finishedAt"),
                 "headline": plain_headline(meta.get("headline")) or (
                     f"Running: {meta['progress']['done']} of {meta['progress']['total']}"
                     if meta["state"] in ACTIVE else None)}
                for meta in sorted(metas.values(), key=lambda item: item["runId"], reverse=True)]

    async def saved_run(self, run_id):
        report = None
        try:
            if self.durable_store is not None:
                record = await asyncio.to_thread(self.recover_cosmos, run_id)
                meta, report = (record["meta"], record.get("report")) if record else (None, None)
                if report is not None:
                    report = validate_report(report)
            else:
                meta = self.read_local(run_id)
                if meta is not None and meta["state"] not in ACTIVE and meta["state"] != "interrupted":
                    report = self.reports.reports().get(run_id)
        except (AzureError, OSError, ValueError, KeyError, TypeError) as problem:
            raise EvaluationReportsUnavailable from problem
        return meta, report

    def chat_candidate(self, request, run_id, meta, report):
        if (not self.settings.lab_evaluations_enabled or self.settings.paused or self.settings.mode != "private"
                or not meta or not report or meta.get("runId") != run_id or meta.get("state") != "done"
                or meta.get("benchmark") or meta.get("comparisonId") or meta.get("stopReason")
                or meta.get("stopRequested") or meta.get("error") or not meta.get("finishedAt")):
            return None
        pin = meta.get("testedVersion")
        target = meta.get("agent")
        caller = self.caller(request)
        if (not isinstance(pin, dict) or pin.get("project") != project_key(self.settings.endpoint)
                or pin.get("kind") not in ("prompt", "hosted") or type(pin.get("canAutoRoute")) is not bool
                or not isinstance(target, str) or not FOUNDRY_AGENT_ID.fullmatch(target)
                or (self.settings.entra_auth.enabled and caller == ANONYMOUS_CALLER)
                or meta.get("caller") != self.caller_digest(caller)):
            return None
        cases = meta.get("cases")
        if (not isinstance(cases, list) or not cases or meta.get("progress") != {"done": len(cases), "total": len(cases)}
                or any(not isinstance(row, dict) or row.get("outcome") != scoring_contract.PASSED for row in cases)
                or report["experiment_id"] != run_id or report["mode"] != "live"
                or report["baseline_config_id"] != FOUNDRY_QUICK_CHECK
                or (report.get("provenance") or {}).get("runner") != LAB_RUNNER
                or len(report["configs"]) != 1 or len(report["results"]) != 1
                or report["configs"][0]["agent"] != target.removeprefix(FOUNDRY_PREFIX)
                or (report["results"][0].get("outcome_counts") or {}).get(scoring_contract.PASSED) != len(cases)):
            return None
        deployment = report["configs"][0]["model"]
        if not isinstance(deployment, str) or not DEPLOYMENT_NAME.fullmatch(deployment):
            return None
        return FoundryLink(target=target, kind=pin["kind"], deployment=deployment, run_id=run_id,
                           can_auto_route=pin["canAutoRoute"])

    async def link_for_run(self, request, run_id):
        if not RUN_ID.fullmatch(run_id):
            return None
        meta, report = await self.saved_run(run_id)
        return self.chat_candidate(request, run_id, meta, report)

    async def detail(self, request: Request, run_id: str):
        if (denied := self.allowed(request)) is not None:
            return denied
        if not RUN_ID.fullmatch(run_id):
            return self.fail(request, 404, "not_found")
        try:
            meta, report = await self.saved_run(run_id)
        except EvaluationReportsUnavailable:
            return self.fail(request, 503, "evaluation_store_unavailable")
        candidate = self.chat_candidate(request, run_id, meta, report)
        if (run := self.unsaved_finish(run_id, meta)) is not None:
            meta, report = self.meta(run), run.report
        if meta is None:
            return self.fail(request, 404, "not_found")
        result = {key: meta[key] for key in ("runId", "agent", "testSetId", "state", "progress", "spentUsd", "capUsd",
                                              "startedAt", "finishedAt", "stopReason", "message")}
        # Runs saved before these were recorded don't have them.
        result.update({key: meta[key] for key in ("unknownCostQuestions", "unknownCostEstimateUsd", "costAtMostUsd",
                                                  "cases", "label",
                                                  "testSetLabel", "inFlight", "keepText", "repeats", "benchmark",
                                                  "comparisonId", "quality") if key in meta})
        if meta.get("error"):
            result["error"] = meta["error"]
        if meta.get("suite"):
            result["suite"] = meta["suite"]
        if report is not None:
            result["report"] = report
        if candidate is not None:
            result["chatCandidate"] = {"id": linked_id(project_key(self.settings.endpoint), candidate.target),
                                       "label": candidate.label, "canAutoRoute": candidate.can_auto_route}
        return result

    async def stop(self, request: Request, run_id: str):
        if (denied := self.allowed(request)) is not None:
            return denied
        if not RUN_ID.fullmatch(run_id):
            return self.fail(request, 404, "not_found")
        caller = self.caller(request)
        if self.durable_store is not None:
            try:
                state = await asyncio.to_thread(self.request_stop_cosmos, run_id, caller)
            except (AzureError, EvaluationReportsUnavailable):
                return self.fail(request, 503, "evaluation_store_unavailable")
            if state == "forbidden":
                return self.fail(request, 403, "forbidden")
            if state is None:
                return self.fail(request, 404, "not_found")
            if state not in ACTIVE or run_id not in self.runs:
                return {"state": state}
        run = self.runs.get(run_id)
        if run is None:
            try:
                saved = self.read_local(run_id)
            except (OSError, ValueError, EvaluationReportsUnavailable):
                return self.fail(request, 503, "evaluation_store_unavailable")
            if saved is None:
                return self.fail(request, 404, "not_found")
            return {"state": saved["state"]}
        if run.saving:
            return {"state": "running"}
        if run.state in ACTIVE:
            if run.caller != caller:
                return self.fail(request, 403, "forbidden")
            self.signal_stop(run, "user")
            if run.task is not None:
                await asyncio.wait({run.task}, timeout=5)
        return {"state": "running" if run.saving else run.state}

    def text_caller(self, request, run_id):
        """The signed-in caller, or the refusal: kept text is never read or deleted as the shared anonymous caller."""
        if (denied := self.allowed(request)) is not None:
            return None, denied
        if not RUN_ID.fullmatch(run_id):
            return None, self.fail(request, 404, "not_found")
        caller = self.caller(request)
        if caller == ANONYMOUS_CALLER:
            return None, self.fail(request, 403, "entra_signin_required", message=TEXT_SIGNIN_MESSAGE)
        return caller, None

    async def read_text(self, request: Request, run_id: str):
        caller, denied = self.text_caller(request, run_id)
        if denied is not None:
            return denied
        kept = self.kept_text.read(run_id, caller)
        if kept is None:
            # The same answer for someone else's run, an expired one and one that never kept text.
            return self.fail(request, 404, "not_found")
        return JSONResponse(kept, headers={"Cache-Control": "no-store"})

    async def delete_text(self, request: Request, run_id: str):
        caller, denied = self.text_caller(request, run_id)
        if denied is not None:
            return denied
        if not self.kept_text.delete(run_id, caller):
            return self.fail(request, 404, "not_found")
        return JSONResponse({"deleted": True}, headers={"Cache-Control": "no-store"})

    def request_stop_cosmos(self, run_id, caller):
        for _ in range(4):
            record = self.recover_cosmos(run_id)
            if record is None:
                return None
            meta = record["meta"]
            if meta["state"] not in ACTIVE:
                return meta["state"]
            if meta["caller"] != self.caller_digest(caller):
                return "forbidden"
            if meta.get("stopRequested") or self.durable_store.replace(record, {**meta, "stopRequested": True}):
                return meta["state"]
        raise EvaluationReportsUnavailable


class LabRunPolicy(runner.Policy):
    """The Lab's rules for one run on the shared loop: the run's cost cap, the caller's daily budget, busy-model
    retries, a target that stops answering, and replies a hosted agent can't attribute to the checked version."""

    busy_retries = BUSY_RETRIES
    passes = (RunInterrupted,)

    def __init__(self, evaluations, run):
        self.evaluations, self.run = evaluations, run
        self.blocked = is_content_filter_error
        self.charge, self.asking, self.unreached = None, False, 0
        self.started = None
        # One more conversation must fit under the cap even at its worst, so the cap is not passed by a late case. With
        # quality scores, so must the judge's worst case for that answer (`quality_each`).
        self.worst_case = estimate(evaluations.prices, run.deployment, 1, run.uses_tools,
                                   foundry=run.agent.get("foundry"), candidates=run.ceiling_candidates)["usdAtMost"]
        self.quality_each = run.quality["perAnswerUsdAtMost"] if run.quality else 0.0

    async def ask(self, case, repeat):
        if not self.run.in_flight:
            self.run.in_flight = True
            try:
                await self.checkpoint()
            except (RunInterrupted, asyncio.CancelledError):
                self.evaluations.limits.refund(self.charge)
                self.run.in_flight = False
                raise
            self.started = time.monotonic()
        self.asking = True
        return await self.evaluations.ask(self.run, case)

    async def checkpoint(self):
        try:
            await self.evaluations.persist(self.run)
        except (AzureError, OSError) as problem:
            raise RunInterrupted from problem

    def score(self, attempt):
        if attempt.answered:
            outcome = self.evaluations.judge(self.run, attempt.case, attempt.reply)
        else:
            outcome = self.evaluations.failed_outcome(attempt.case, attempt.failure)
        outcome.retries = attempt.retries
        outcome.repeat = attempt.repeat
        return outcome

    def before(self, case, repeat):
        run = self.run
        if run.counted_usd + self.worst_case + self.quality_each > run.cap_usd:
            return "cost_cap"
        charge = self.evaluations.limits.try_charge(run.caller)
        if isinstance(charge, Denial):
            return "daily_budget"
        self.charge = charge
        return None

    def after(self, attempt):
        run, outcome = self.run, attempt.scored
        if self.started is not None:
            outcome.attempt_ms = round((time.monotonic() - self.started) * 1000)
        self.unreached = self.unreached + 1 if outcome.error else 0
        run.outcomes.append(outcome)
        if run.keep_text:
            reply = attempt.reply if attempt.answered else None
            self.evaluations.kept_text.add(run.run_id, len(run.outcomes), outcome.case_id, attempt.case["prompt"],
                                           reply["text"] if reply else None, repeat=outcome.repeat)
        run.add_cost(outcome.cost, self.worst_case, outcome.cost_at_most)
        self.evaluations.quality_row(run, attempt)
        run.in_flight = False
        self.charge, self.asking = None, False
        # An answer whose cost can be neither priced nor bounded (a model with no list price, or a Foundry agent's
        # answer with no token counts): the cap can't hold. One with a ceiling counts it and the run goes on.
        reported = outcome.input_tokens is not None and outcome.output_tokens is not None
        if (outcome.cost is None and outcome.cost_at_most is None
                and (reported or (run.agent.get("foundry") and outcome.seconds is not None))):
            return "unpriced_usage"
        if run.counted_usd >= run.cap_usd:
            return "cost_cap"
        if self.unreached >= MAX_UNREACHED_IN_A_ROW:
            return "unavailable"
        return None

    def stop_for(self, problem):
        if isinstance(problem, HostedModelMismatch):
            # The reply didn't come from the configuration checked at start, so it is unverified. The call was still
            # billed at the reported model's price; count it (or its worst case) without scoring.
            self.asking = False
            self.run.add_cost(problem.cost, self.worst_case)
            self.charge = None
            return "version_unverified"
        if isinstance(problem, HostedVersionUnverified):
            # The reply, if any, can't be attributed to this version; `asking` keeps its worst case counted.
            return "version_unverified"
        return None

    def retry_after(self, problem):
        if isinstance(problem, ModelBudgetWait):
            return min(max(problem.retry_after, 1), MAX_BUSY_WAIT_SECONDS)
        if self.run.agent.get("foundry"):
            # A Quick Check asks a throttled service again, a bounded number of times, when no billed call can be
            # repeated by it (quick_check.busy_wait). Each time is recorded as a retry in the report's reliability.
            return quick_check.busy_wait(problem, uses_tools=self.run.uses_tools)
        return None

    def retried(self, problem):
        # A budget wait is the Lab pacing itself before anything was sent, not the target failing.
        return not isinstance(problem, ModelBudgetWait)

    def busy(self, problem):
        # After the Lab's own busy retries nothing was sent. An HTTP 429 from a call with tools may follow an earlier
        # billed call in the same conversation.
        self.asking = False if isinstance(problem, ModelBudgetWait) else self.run.uses_tools
        self.evaluations.limits.refund(self.charge)
        self.charge = None
        return "busy"

    async def sleep(self, seconds):
        # Nothing is in flight while waiting to ask again (`ask` sets `asking` before each send), so a stop during the
        # wait charges no worst case.
        self.asking = False
        await self.evaluations.sleep(seconds)


def read_only_reports(settings, directory=None):
    """The saved Lab runs as a report store, for the Evaluate page."""
    return ExperimentReports(runs_directory(settings, directory) / "reports")
