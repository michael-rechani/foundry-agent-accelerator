"""Evaluate an agent from the Lab: pick a test set, see the estimate, start a capped run, read the report.

A run asks one agent each question of a test set, one conversation at a time, scores each answer offline with the
same checks the experiment runner uses, and saves a report in the experiment-report format. Every conversation
counts as one turn in the Lab's daily budget, the pause switch refuses a start, and a run stops by itself when it
reaches its cost cap or the daily budget. Only one run is active in the Lab at a time. A Lab admin turns running on
(WORKBENCH_LAB_EVALUATIONS_ENABLED); until then every read route works and a start is refused as `not_enabled`.

The agent's replies and the questions a person types are used only to score the answer. They are never logged or
saved: a saved report holds counts, timings, costs and plain reasons, and the failure reasons are built from a fixed
list of phrases, never from the reply.
"""
import asyncio
import datetime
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

from azure.core.exceptions import AzureError
from azure.cosmos import CosmosClient
from azure.identity import ManagedIdentityCredential
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from agent_creation import PROMPT_ONLY_PROFILE
from agent_runtime.demo_tools import PROMPT_ONLY_ID
from case_scoring import score
from evaluation_capabilities import assess_foundry_version
from experiments_api import EvaluationReportsUnavailable, ExperimentReports, ReportError, reports_directory, validate_report
from foundry_reference import FoundryDiscoveryError, HostedVersionUnverified, PROJECT_AGENT_NAME, PROJECT_AGENT_VERSION
from library_preview import MAX_TOOL_ROUNDS
from model_budget import ModelBudgetWait, estimate_input_tokens
from request_guard import RateGate, RequestRejected, is_content_filter_error, read_json_body, request_allowed
from usage_limits import Denial, caller_key
import evaluate_trends
import scoring_contract
from benchmark_core import datasets, pricing, runner
from benchmark_core.pricing import CALL_INPUT_TOKENS, CALL_OUTPUT_TOKENS, is_router  # noqa: F401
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
MAX_CUSTOM_QUESTIONS = 5
MAX_QUESTION_CHARACTERS = 1000
MAX_SAMPLES = 5
MAX_SAVED_RUNS = 20
MAX_BODY_BYTES = 131072
# The estimate assumes a typical call (benchmark_core.pricing). The cap counts measured cost, and this guess only
# where a cost is unknown.
FOUNDRY_OUTPUT_TOKENS = 4096
LIKELY_CALLS_WITH_TOOLS = 2
MAX_CALLS_PER_TURN = MAX_TOOL_ROUNDS + 1
BUSY_RETRIES = 3
MAX_BUSY_WAIT_SECONDS = 20
MAX_UNREACHED_IN_A_ROW = 2

STANDARD, SAMPLES, CUSTOM = "standard", "samples", "custom"
IMPORTED = "imported-blueprint"
FOUNDRY_PREFIX = "foundry:"
FOUNDRY_QUICK_CHECK = scoring_contract.QUICK_CHECK_CONFIG
RUN_ID = re.compile(r"lab-run-[0-9]{14}-[0-9a-f]{6}\Z")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]")
DATE_SUFFIX = re.compile(r"-\d{4}-\d{2}-\d{2}\Z")
ACTIVE = frozenset({"queued", "running"})

OUTPUT_LIMIT_REASON = "the reply hit Quick Check's output limit before any answer text was returned"
INCONCLUSIVE_LIMIT = (
    "Inconclusive: {errored} of {attempted} questions got no answer because of a timeout, an incomplete reply or an "
    "unreachable agent. Too few answers are left to read the pass rate as a result, and errors this often can hide "
    "an unreliable agent. Run it again when the agent answers reliably."
)
BLOCKED_LIMIT = (
    "A question the platform's content filter rejected is not a pass and not an agent failure: the agent never "
    "answered it. It is listed in the failed cases as blocked and counts as not passed in the pass rate, so read "
    "the pass rate with that in mind."
)
GENERIC_REASON = "the answer broke a rule for this case"

MESSAGES = {
    "not_enabled": "Running evaluations is not turned on yet. A Lab admin enables running.",
    "paused": "The Lab is paused, so it is not running evaluations right now. Try again later.",
    "over_budget": "There is not enough of today's budget left for this run.",
    "no_list_price": "This agent's model has no list price, so the cost cap can't be enforced. Nothing was run.",
    "busy": "Another evaluation is running. Wait for it to finish, or stop it.",
    "invalid": "That request can't be run. Check the agent, the test set and the questions.",
    "not_found": "That run was not found.",
    "evaluation_store_unavailable": "Saved evaluation reports are temporarily unavailable.",
    "forbidden": "Only the person who started a run can stop it.",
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


# The agent's call finished without a usable answer. The message is a fixed code, never reply text.
EvaluationTurnFailed = TurnFailed


class HostedModelMismatch(Exception):
    """A hosted reply reported a different model than the one priced at start. Carries its list-price cost, if any."""

    def __init__(self, cost):
        super().__init__("version_unverified")
        self.cost = cost


# Prices and cases ------------------------------------------------------------------------------------------------

load_json = datasets.load_json


def resolve_rate(models, name):
    """The price entry for a model name, ignoring case and a date suffix, or None when it isn't priced."""
    return pricing.find_rate(models, name)


def run_cost(prices, deployment, records, *, require_reported_model=False):
    """The list-price cost of one conversation's calls, or None when any call's model or token counts are missing."""
    return pricing.conversation_cost(prices, deployment, records, require_reported_model=require_reported_model)


def estimate(prices, deployment, turns, uses_tools, *, foundry=False):
    """Calls and a dollar range for `turns` conversations, or None dollars when the model has no list price."""
    return pricing.estimate(prices, deployment, turns,
                            likely_calls_per_turn=LIKELY_CALLS_WITH_TOOLS if uses_tools else 1,
                            max_calls_per_turn=MAX_CALLS_PER_TURN if uses_tools else 1,
                            output_tokens=FOUNDRY_OUTPUT_TOKENS if foundry else CALL_OUTPUT_TOKENS)

@dataclass(frozen=True)
class TestSet:
    __test__ = False
    id: str
    label: str
    description: str
    cases: tuple = ()
    needs_questions: bool = False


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


def template_of(agent):
    return agent.get("template_id") or agent["id"]


def imported_agent(name, instructions):
    return {"id": IMPORTED, "agent": IMPORTED, "label": f"{name} (test run; no original runtime/tools)",
            "preview": True, "simulation": True, "template_id": PROMPT_ONLY_ID,
            "model_profile": PROMPT_ONLY_PROFILE, "tools": {}, "instructions": instructions}


def test_sets_for(agent, cases_file):
    sets = []
    if agent.get("foundry"):
        return [TestSet(CUSTOM, "Quick Check",
                        "Ask your own questions. Check whether an answer is present or contains text you specify.",
                        needs_questions=True)]
    if agent.get("simulation"):
        return [TestSet(CUSTOM, "Your own questions",
                        f"Up to {MAX_CUSTOM_QUESTIONS} questions you write, with an optional expected point.",
                        needs_questions=True)]
    standard = standard_cases(cases_file, template_of(agent))
    if standard:
        sets.append(TestSet(STANDARD, "Standard checks",
                            "Checks that the agent finds the facts, says what is missing, flags conflicts, "
                            "ignores hidden instructions and leaves decisions to people.", standard))
    else:
        samples = sample_cases(agent)
        if samples:
            sets.append(TestSet(SAMPLES, "The agent's examples",
                                "The example questions the agent comes with. Each is checked only for an answer.", samples))
    sets.append(TestSet(CUSTOM, "Your own questions",
                        f"Up to {MAX_CUSTOM_QUESTIONS} questions you write, with an optional expected point.",
                        needs_questions=True))
    return sets


def custom_cases(questions, *, foundry=False):
    return tuple({"id": f"your-question-{number}", "category": (
                      ("Answer contains" if item["expectedPoint"] else "Answer present") if foundry else "your questions"),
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
    output_limited: bool = False
    error: str = ""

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
    state: str = "queued"
    outcomes: list = field(default_factory=list)
    spent_usd: float = 0.0
    # Questions with no known cost. Their worst-case estimate counts towards the cap but is never reported as spend.
    unknown_cost_questions: int = 0
    unknown_cost_estimate_usd: float = 0.0
    stop_reason: str | None = None
    error: dict | None = None
    finished_at: str | None = None
    report: dict | None = None
    task: object = None
    saving: bool = False

    @property
    def progress(self):
        return {"done": len(self.outcomes), "total": len(self.cases)}

    @property
    def counted_usd(self):
        """What counts towards the cap: measured spend plus the worst-case estimate for each unknown cost."""
        return self.spent_usd + self.unknown_cost_estimate_usd

    def add_cost(self, cost, worst_case):
        if cost is None:
            self.unknown_cost_questions += 1
            self.unknown_cost_estimate_usd += worst_case
        else:
            self.spent_usd += cost


def summed(records, key):
    """Total of one token count across a conversation's calls, or None when any call lacks it."""
    if not records or not all(isinstance(record.get(key), int) for record in records):
        return None
    return sum(record[key] for record in records)


def runs_directory(settings, directory=None):
    return Path(directory or settings.lab_evaluation_runs_dir or os.environ.get(RUNS_DIR_ENV, "")
                or Path(tempfile.gettempdir()) / "foundry-agent-lab-evaluations")


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def attempt_of(outcome):
    """A Lab question's outcome as the engine core's attempt: one case, asked once."""
    reason = BLOCKED_REASON if outcome.blocked else outcome.reason
    return Attempt(case_id=outcome.case_id, category=outcome.category, repeat=1, passed=outcome.passed,
                   failures=() if outcome.passed or not reason else (reason,), seconds=outcome.seconds,
                   input_tokens=outcome.input_tokens, output_tokens=outcome.output_tokens, cost_usd=outcome.cost,
                   blocked=outcome.blocked, outcome=outcome.kind, output_limited=outcome.output_limited)


def stop_message(reason):
    return {
        "user": "You stopped the run. The report covers the questions answered so far.",
        "cost_cap": "The run reached its cost cap and stopped. The report covers the questions answered so far.",
        "daily_budget": "Today's turn budget ran out, so the run stopped. The report covers the questions answered so far.",
        "busy": "The model was too busy, so the run stopped. The report covers the questions answered so far.",
        "unavailable": "The agent could not be reached, so the run stopped. The report covers the questions answered so far.",
        "unpriced_usage": "Foundry did not report priceable usage for the last answer. No further questions were sent.",
        "version_unverified": ("The Lab couldn't confirm that the pinned hosted version answered with its configured "
                               "model, so that answer was not scored and no further questions were sent."),
    }.get(reason)


def instructions_version(agent):
    """A short fingerprint of the instructions that answered, in the CLI's form, so Trends never compares runs whose
    instructions differ. None when the Lab doesn't hold them (a Foundry agent is named by its version instead)."""
    instructions = agent.get("instructions")
    if not isinstance(instructions, str) or not instructions.strip():
        return None
    return "sha256:" + hashlib.sha256(instructions.encode("utf-8")).hexdigest()[:12]


def build_report(run, prices, dataset_version):
    """The experiment-report-format report for the questions a run got through, or None when it got through none."""
    outcomes = run.outcomes
    if not outcomes:
        return None
    attempted = len(outcomes)
    foundry = run.agent.get("foundry")
    config_id = FOUNDRY_QUICK_CHECK if foundry else "this-agent"
    # The rollup the experiment runner uses too: one denominator, one set of rounding and missing-value rules.
    result, _ = build_result(config_id, [attempt_of(outcome) for outcome in outcomes])
    answered = [outcome for outcome in outcomes if outcome.answered]
    counts = result["outcome_counts"]
    excluded = scoring_contract.excluded_for(config_id)
    scored = scoring_contract.scored(counts, excluded)
    errored = scoring_contract.errored(counts)
    by_category = Counter(outcome.category for outcome in outcomes)
    blocked = counts[scoring_contract.BLOCKED]
    checked = run.test_set.id != CUSTOM and run.test_set.id != SAMPLES
    tool_names = sorted(run.agent.get("tools") or {})[:30]
    notes = [
        "Run in this Lab. It is saved with the Lab's other runs and is not one of the committed reference reports.",
        f"{attempted} of {len(run.cases)} questions were asked, one conversation each, one time.",
    ]
    if run.stop_reason:
        notes.append(stop_message(run.stop_reason))
    if run.agent.get("evidence_note"):
        notes.append(run.agent["evidence_note"])
    if run.agent.get("simulation"):
        notes.append("Instructions-only test of the imported agent. The uploaded agent's original runtime and tools did not run.")
    if foundry:
        notes.append(f"Quick Check — indicative: live run against {run.label}. "
                     "This is not a simulation, a benchmark, or a release decision.")
    if blocked:
        notes.append(
            f"{blocked} of {attempted} questions were blocked by the platform content filter, so the agent did not "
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
    if foundry and run.uses_tools:
        limits.append("Agent-managed tools may have their own costs. Those are not included in this estimate.")
    if run.agent.get("hosted"):
        limits.append("Each question ran in a new session pinned to this hosted version. Container compute and model "
                      "calls the agent didn't report are not included in cost.")
    if foundry and any(outcome.output_limited for outcome in outcomes):
        limits.append("Replies that hit Quick Check's output limit are checked only on the text returned. "
                      "If no text was returned, there is no answer to check.")
    answered_cases = {outcome.case_id for outcome in answered}
    if run.test_set.id == CUSTOM:
        points = sum(bool(case.get("expected_point")) for case in run.cases if case["id"] in answered_cases)
        notes.append(
            f"Checks used: answer contains (literal text): {points}; answer present: {len(answered) - points}."
            if foundry else f"Checks used: expected-point text matches: {points}; answer-only checks: {len(answered) - points}.")
        if points:
            limits[0] = ("Expected points use case-insensitive literal text matches, not a check of meaning or "
                         "correctness. Questions without an expected point are checked only for an answer.")
    elif run.test_set.id == SAMPLES:
        notes.append(f"Checks used: {len(answered)} answer-only checks.")
    else:
        notes.append(f"Checks used: fixed checks on {len(answered)} answers.")
    if len(answered) < attempted:
        notes.append(f"{attempted - len(answered)} questions had no answer to check.")
    if errored and not foundry:
        notes.append(f"{errored} of {attempted} questions got no answer because of a timeout, an incomplete reply or "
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
    report = {
        "schema_version": 1,
        "experiment_id": run.run_id,
        "title": f"{run.label}: Quick Check — indicative" if foundry else f"{run.label}: run in this Lab",
        "created_at": run.finished_at or now_iso(),
        "mode": "live",
        "notes": notes,
        "dataset": {
            "id": f"lab-custom-{run.run_id}" if run.test_set.id == CUSTOM
            else f"lab-{run.test_set.id}-{template_of(run.agent)}"[:120],
            "fingerprint": None if run.test_set.id == CUSTOM else hashlib.sha256(json.dumps(
                [dataset_version, [case["id"] for case in run.cases]]).encode()).hexdigest()[:16],
            "case_count": attempted,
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
        | {"file": "The Lab's built-in price list"},
    }
    return validate_report(report)


def headline(run):
    result = run.report["results"][0]
    if run.agent.get("foundry"):
        checked = sum(outcome.answered for outcome in run.outcomes)
        passed = sum(outcome.passed for outcome in run.outcomes)
        parts = [f"{passed} of {checked} checked" if checked else "No answers checked"]
    else:
        counts = result["outcome_counts"]
        scored = scoring_contract.scored(counts)
        attempted = len(run.outcomes)
        parts = [f"{counts[scoring_contract.PASSED]} of {scored} passed" if scored else "No answers scored",
                 f"{attempted} of {len(run.cases)} questions asked" if attempted < len(run.cases)
                 else f"{attempted} questions"]
        if attempted > scored:
            parts.append(f"{attempted - scored} not answered (errors)")
    counts = result["outcome_counts"]
    if scoring_contract.inconclusive(counts, scoring_contract.excluded_for(result["config_id"])):
        parts.append("inconclusive")
    cost = result["cost_per_100_conversations_usd"]
    parts.append("cost unknown" if cost is None else f"${cost:.2f} per 100 conversations")
    if run.state == "stopped":
        parts.append("stopped early")
    return " · ".join(parts)


class CosmosEvaluationRuns:
    """Store the validated report and its metadata together, with no questions or replies."""

    PARTITION = "evaluation-runs"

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

    def save(self, meta, report):
        self.container.upsert_item({
            "id": meta["runId"], "partition": self.PARTITION, "meta": meta, "report": report,
        })

    def records(self):
        try:
            # Run IDs sort by their UTC start time. Cosmos TTL expires old rows independently of reads.
            items = list(self.container.query_items(
                query="SELECT TOP @limit c.id, c.meta, c.report FROM c ORDER BY c.id DESC",
                parameters=[{"name": "@limit", "value": MAX_SAVED_RUNS}],
                partition_key=self.PARTITION,
            ))
        except AzureError as problem:
            LOGGER.warning(json.dumps({"event": "workbench_lab_evaluation_read_failed",
                                       "error_type": type(problem).__name__}))
            raise EvaluationReportsUnavailable from problem
        found = {}
        for item in items:
            try:
                run_id, meta, report = item["id"], item["meta"], validate_report(item["report"])
                if not RUN_ID.fullmatch(run_id) or meta["runId"] != run_id or report["experiment_id"] != run_id:
                    raise ValueError("run ID mismatch")
            except (KeyError, TypeError, ValueError, ReportError) as problem:
                LOGGER.warning(json.dumps({"event": "workbench_lab_evaluation_record_invalid",
                                           "error_type": type(problem).__name__}))
                continue
            found[run_id] = (meta, report)
        return found

    def reports(self):
        return {run_id: report for run_id, (_, report) in self.records().items()}

    def trend_entries(self):
        for meta, report in self.records().values():
            yield report, evaluate_trends.describe_saved_run(meta)


class LabEvaluations:
    """The /api/evaluate routes and the one background run behind them.

    The app supplies how to list agents, find one, and ask it one question (`turn`); a test supplies fakes.
    """

    def __init__(self, settings, *, list_agents, resolve_agent, turn, deployment_for, uses_tools, limits,
                 directory=None, sleep=asyncio.sleep, telemetry=None, reference_directory=None, trend_log=None,
                 durable_store=None, foundry_gateway=None, foundry_budgets=None):
        self.settings = settings
        self.list_agents, self.resolve_agent, self.turn = list_agents, resolve_agent, turn
        self.deployment_for, self.uses_tools, self.limits, self.sleep = deployment_for, uses_tools, limits, sleep
        self.telemetry = telemetry
        self.foundry_gateway = foundry_gateway
        self.foundry_budgets = foundry_budgets
        self.cases_file = load_json(CASES_PATH)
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
        result = {"enabled": self.settings.lab_evaluations_enabled and not self.settings.paused,
                  "paused": self.settings.paused, "perRunCapUsd": self.settings.lab_evaluation_cap_usd,
                  "budget": {} if remaining is None else {"remainingTurns": remaining}}
        if self.settings.mode == "private" and self.foundry_gateway is not None:
            result["foundryProject"] = self.foundry_gateway.project_name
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
                return [{**{key: item[key] for key in ("version", "kind", "model")},
                         **assess_foundry_version(item, priced=self.priced(item))}
                        for item in await gateway.list_agent_versions(agent)]
            except FoundryDiscoveryError as problem:
                return self.discovery_error(request, problem)
        listed = []
        for agent in await self.list_agents():
            sets = test_sets_for(agent, self.cases_file)
            listed.append({"id": agent["id"], "label": agent["label"],
                           "kind": "own" if agent.get("own") else "library", "testSetIds": [item.id for item in sets]})
        return listed

    async def resolve_target(self, identifier):
        if not identifier.startswith(FOUNDRY_PREFIX):
            return await self.resolve_agent(identifier)
        name, _, version = identifier.removeprefix(FOUNDRY_PREFIX).partition("@")
        if not PROJECT_AGENT_NAME.fullmatch(name) or not PROJECT_AGENT_VERSION.fullmatch(version):
            raise FoundryDiscoveryError("foundry_agent_missing")
        versions = await self.project_gateway().list_agent_versions(name)
        selected = next((item for item in versions if item["version"] == version), None)
        if selected is None:
            raise FoundryDiscoveryError("foundry_agent_missing")
        if selected["kind"] == "hosted":
            if await self.project_gateway().hosted_endpoint_version(name) != version:
                raise FoundryDiscoveryError("foundry_version_unrouted")
        elif selected["kind"] != "prompt":
            raise FoundryDiscoveryError("foundry_version_unsupported")
        hosted = selected["kind"] == "hosted"
        return {"id": identifier, "agent": name, "label": f"{name}@{version}", "foundry": True, "hosted": hosted,
                "version": version, "model": selected["model"], "uses_tools": hosted or selected["uses_tools"]}

    def priced(self, version):
        """The same price rule that refuses a Quick Check start with no_list_price."""
        return bool(version.get("model")) and estimate(
            self.prices, version["model"], 1, version.get("uses_tools", False), foundry=True)["usdAtMost"] is not None

    def deployment(self, agent):
        return agent["model"] if agent.get("foundry") else self.deployment_for(agent)

    def has_tools(self, agent):
        return agent["uses_tools"] if agent.get("foundry") else self.uses_tools(agent)

    def estimate_for(self, agent, turns):
        return estimate(self.prices, self.deployment(agent), turns, self.has_tools(agent), foundry=agent.get("foundry"))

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
        result = []
        for item in test_sets_for(found, self.cases_file):
            turns = MAX_CUSTOM_QUESTIONS if item.needs_questions else len(item.cases)
            entry = {"id": item.id, "label": item.label, "description": item.description,
                     "caseCount": len(item.cases), "estimate": self.estimate_for(found, turns)}
            if item.needs_questions:
                entry.update(maxQuestions=MAX_CUSTOM_QUESTIONS, maxQuestionCharacters=MAX_QUESTION_CHARACTERS,
                             perQuestion=self.estimate_for(found, 1))
            result.append(entry)
        return result

    # Start ------------------------------------------------------------------------------------------------------

    def describe_saved_run(self, report):
        """The Lab agent and test set a saved run was made with, so a point names them as telemetry does."""
        run = self.runs.get(report["experiment_id"])
        meta = self.meta(run) if run else self.saved_metas().get(report["experiment_id"])
        return evaluate_trends.describe_saved_run(meta) if meta else None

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
        if not isinstance(value, list) or not 1 <= len(value) <= MAX_CUSTOM_QUESTIONS:
            return None
        cleaned = []
        for item in value:
            if isinstance(item, str):
                item = {"question": item}
            if not isinstance(item, dict) or not {"question"} <= set(item) <= {"question", "expectedPoint"}:
                return None
            question, point = item["question"], item.get("expectedPoint", "")
            if (not isinstance(question, str) or CONTROL.search(question) or not question.strip()
                    or len(question.strip()) > MAX_QUESTION_CHARACTERS or not isinstance(point, str)
                    or CONTROL.search(point) or len(point.strip()) > MAX_QUESTION_CHARACTERS):
                return None
            cleaned.append({"question": question.strip(), "expectedPoint": point.strip()})
        return cleaned

    def active_run(self):
        return next((run for run in self.runs.values() if run.state in ACTIVE or run.saving), None)

    async def start(self, request: Request):
        if (denied := self.allowed(request)) is not None:
            return denied
        if not self.settings.lab_evaluations_enabled:
            return self.fail(request, 409, "not_enabled")
        if self.settings.paused:
            return self.fail(request, 409, "paused")
        try:
            data = json.loads(await read_json_body(request, MAX_BODY_BYTES, wrong_type=(400, "invalid")))
        except RequestRejected:
            return self.fail(request, 400, "invalid")
        except (ValueError, UnicodeError):
            return self.fail(request, 400, "invalid")
        if (not isinstance(data, dict) or not {"agent", "testSetId"} <= set(data) <= {"agent", "testSetId", "customQuestions", "agentSource"}
                or not isinstance(data["agent"], str) or not isinstance(data["testSetId"], str)):
            return self.fail(request, 400, "invalid")
        if data["agent"] == IMPORTED:
            source = data.get("agentSource")
            if (not isinstance(source, dict) or set(source) != {"name", "instructions"}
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
        chosen = next((item for item in test_sets_for(agent, self.cases_file) if item.id == data["testSetId"]), None) \
            if agent else None
        if chosen is None:
            return self.fail(request, 400, "invalid")
        cases = chosen.cases
        if chosen.needs_questions:
            questions = self.valid_questions(data.get("customQuestions"))
            if questions is None:
                return self.fail(request, 400, "invalid")
            cases = custom_cases(questions, foundry=agent.get("foundry", False))
        elif "customQuestions" in data:
            return self.fail(request, 400, "invalid")
        caller = self.caller(request)
        if not self.write_gate.try_admit():
            return self.fail(request, 429, "busy", retry_after=30)
        if self.active_run() is not None:
            return self.fail(request, 409, "busy")
        cap = self.settings.lab_evaluation_cap_usd
        plan = self.estimate_for(agent, len(cases))
        if plan["usdAtMost"] is None:
            return self.fail(request, 409, "no_list_price")
        if plan["usdAtMost"] > cap:
            return self.fail(request, 429, "over_budget", message=(
                f"This run could cost up to ${plan['usdAtMost']:.2f}, which is over the ${cap:.2f} cap. "
                "Choose fewer questions."))
        remaining = self.limits.remaining(caller)
        denial = self.limits.check(caller)
        if denial is not None or (remaining is not None and remaining < len(cases)):
            retry = denial.retry_after if denial is not None else None
            return self.fail(request, 429, "over_budget", retry_after=retry, message=(
                "There are not enough turns left in today's budget for this run." if denial is None
                else MESSAGES["over_budget"]))
        run = Run(run_id=f"lab-run-{datetime.datetime.now(datetime.timezone.utc):%Y%m%d%H%M%S}-{secrets.token_hex(3)}",
                  agent=agent, label=agent["label"], test_set=chosen, cases=cases, caller=caller, cap_usd=cap,
                  started_at=now_iso(), deployment=self.deployment(agent), uses_tools=self.has_tools(agent))
        self.runs[run.run_id] = run
        run.task = asyncio.create_task(self.execute(run))
        LOGGER.info(json.dumps({"event": "workbench_lab_evaluation_started", "run_id": run.run_id,
                                "test_set": chosen.id, "questions": len(cases)}))
        return JSONResponse({"runId": run.run_id}, status_code=202)

    # The run ----------------------------------------------------------------------------------------------------

    async def ask(self, run, case):
        """One conversation with the run's target: Foundry Quick Check or the Lab's own chat runtime."""
        turn = self.foundry_turn if run.agent.get("foundry") else self.turn
        return await turn(run.agent, case["prompt"])

    async def foundry_turn(self, agent, prompt):
        if self.foundry_budgets is not None:
            wait = self.foundry_budgets.try_admit(
                agent["model"], None, estimated_tokens=estimate_input_tokens(prompt) + FOUNDRY_OUTPUT_TOKENS)
            if wait:
                raise ModelBudgetWait(wait)
        started = time.monotonic()
        async with asyncio.timeout(self.settings.timeout):
            call = (self.project_gateway().quick_check_hosted if agent.get("hosted")
                    else self.project_gateway().quick_check_agent)
            status, text, usage, incomplete_reason = await call(
                agent["agent"], agent["version"], prompt, max_output_tokens=FOUNDRY_OUTPUT_TOKENS)
        if agent.get("hosted"):
            self.check_hosted_model(agent, usage)
        if status not in ("completed", "incomplete"):
            raise EvaluationTurnFailed("incomplete")
        output_limited = status == "incomplete" and incomplete_reason == "max_output_tokens"
        no_answer = ""
        if status == "incomplete" and not output_limited:
            no_answer = INCOMPLETE_REASON
        elif not text.strip():
            no_answer = OUTPUT_LIMIT_REASON if output_limited else EMPTY_ANSWER_REASON
        return {"text": text, "receipts": [], "elapsed_s": time.monotonic() - started,
                "usage": [usage], "deployment": agent["model"], "no_answer": no_answer, "output_limited": output_limited}

    def check_hosted_model(self, agent, usage):
        """A hosted container may call a model other than the one the start check priced; never score that reply."""
        reported = usage.get("reported_model")
        if not isinstance(reported, str) or not reported:
            return  # No reported model: the reply's cost is unknown and the existing unpriced_usage stop applies.
        normalized = [DATE_SUFFIX.sub("", name.lower()) for name in (reported, agent["model"])]
        if normalized[0] != normalized[1]:
            raise HostedModelMismatch(run_cost(self.prices, None, [usage], require_reported_model=True))

    def judge(self, run, case, reply):
        text = reply["text"]
        no_answer = reply.get("no_answer")
        if no_answer:
            passed, failures = False, []
        elif case.get("expected_point"):
            passed = bool(text.strip()) and case["expected_point"].casefold() in text.casefold()
            failures = [] if passed else ["empty answer" if not text.strip() else "expected point not found"]
        elif case["checks"] is None:
            passed, failures = (True, []) if text.strip() else (False, ["empty answer"])
        else:
            passed, failures = score(case, text, reply["receipts"])
        return Outcome(case["id"], case["category"], passed, no_answer or ("" if passed else plain_reasons(failures)),
                       answered=not no_answer, output_limited=reply.get("output_limited", False),
                       seconds=reply["elapsed_s"], input_tokens=summed(reply["usage"], "input_tokens"),
                       output_tokens=summed(reply["usage"], "output_tokens"),
                       cost=run_cost(self.prices, reply["deployment"], reply["usage"],
                                     require_reported_model=bool(run.agent.get("foundry"))))

    async def execute(self, run):
        run.state = "running"
        policy = LabRunPolicy(self, run)
        try:
            ended = await runner.run_cases(run.cases, policy.ask, policy.score, policy=policy)
            run.stop_reason = ended.stop_reason
            run.state = "done" if len(run.outcomes) == len(run.cases) else "stopped"
        except asyncio.CancelledError:
            run.stop_reason, run.state = run.stop_reason or "user", "stopped"
        except Exception as problem:
            LOGGER.error(json.dumps({"event": "workbench_lab_evaluation_failed", "run_id": run.run_id,
                                     "error_type": type(problem).__name__}))
            run.state = "stopped" if run.outcomes else "failed"
            if not run.outcomes:
                run.error = {"code": "run_failed", "message": "The run could not be completed. Try again later."}
        if policy.asking:
            # The run ended during a question that may already have reached the model.
            run.add_cost(None, policy.worst_case)
        await self.finish(run)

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
        try:
            run.report = build_report(run, self.prices, self.cases_file["dataset_version"])
        except (ReportError, ValueError) as problem:
            LOGGER.error(json.dumps({"event": "workbench_lab_evaluation_report_failed", "run_id": run.run_id,
                                     "error_type": type(problem).__name__}))
            run.state, run.error = "failed", {"code": "report_invalid", "message": "The report could not be made."}
        if run.report is not None:
            if self.durable_store is None:
                self.save(run)
            else:
                meta = self.meta(run)
                run.saving = True
                try:
                    await asyncio.to_thread(self.durable_store.save, meta, run.report)
                except AzureError as problem:
                    LOGGER.warning(json.dumps({"event": "workbench_lab_evaluation_save_failed", "run_id": run.run_id,
                                               "error_type": type(problem).__name__}))
                    run.error = {"code": "evaluation_save_failed",
                                 "message": "The run finished, but its report could not be saved."}
                finally:
                    run.saving = False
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
        finished = sorted((item for item in self.runs.values() if item.state not in ACTIVE),
                          key=lambda item: item.run_id)
        for old in finished[:-MAX_SAVED_RUNS]:
            self.runs.pop(old.run_id, None)

    # Saved runs -------------------------------------------------------------------------------------------------

    def announce(self, run):
        """Send the finished run's numbers to telemetry when it is on: ids, counts, timings and cost, nothing else."""
        if self.telemetry is None or run.agent.get("simulation"):
            return
        try:
            for point in evaluate_trends.points_from_report(
                    run.report, "lab", agent=run.agent["id"], test_set=run.test_set.id,
                    planned_cases=len(run.cases), outcome=run.state):
                self.telemetry.record_evaluation_run(
                    run_id=point.run_id, agent=point.agent, test_set=point.test_set, cases=point.cases,
                    planned_cases=point.planned_cases,
                    pass_rate=point.pass_rate, typical_reply_ms=point.typical_reply_ms,
                    slow_reply_ms=point.slow_reply_ms, cost_per_100=point.cost_per_100, blocked=point.blocked,
                    errored=point.errored, inconclusive=point.inconclusive, scored=point.scored, passed=point.passed,
                    instructions_version=point.instructions_version, dataset_fingerprint=point.dataset_fingerprint,
                    finished_at=run.finished_at, outcome=run.state, model=run.deployment)
        except Exception as problem:
            LOGGER.warning(json.dumps({"event": "workbench_lab_evaluation_telemetry_failed", "run_id": run.run_id,
                                       "error_type": type(problem).__name__}))

    def meta(self, run):
        unknown = run.unknown_cost_questions
        return {"runId": run.run_id, "agent": run.agent["id"], "label": run.label, "testSetId": run.test_set.id,
                "state": "running" if run.saving else run.state, "progress": run.progress, "capUsd": run.cap_usd,
                "spentUsd": None if unknown and not run.spent_usd else round(run.spent_usd, 6),
                "unknownCostQuestions": unknown, "unknownCostEstimateUsd": round(run.unknown_cost_estimate_usd, 6),
                "startedAt": run.started_at, "finishedAt": run.finished_at, "stopReason": run.stop_reason,
                "message": stop_message(run.stop_reason), "error": run.error,
                "headline": headline(run) if run.report else None}

    def save(self, run):
        try:
            for folder, name, document in (("reports", f"{run.run_id}.json", run.report),
                                           ("runs", f"{run.run_id}.json", self.meta(run))):
                target = self.directory / folder
                target.mkdir(parents=True, exist_ok=True)
                temporary = target / f".{name}.{secrets.token_hex(4)}.tmp"
                temporary.write_text(json.dumps(document), encoding="utf-8")
                os.replace(temporary, target / name)
            for folder in ("reports", "runs"):
                names = sorted(path.name for path in (self.directory / folder).glob("lab-run-*.json"))
                for name in names[:-MAX_SAVED_RUNS]:
                    (self.directory / folder / name).unlink(missing_ok=True)
        except OSError as problem:
            LOGGER.warning(json.dumps({"event": "workbench_lab_evaluation_save_failed", "run_id": run.run_id,
                                       "error_type": type(problem).__name__}))

    def saved_metas(self):
        if self.durable_store is not None:
            return {run_id: meta for run_id, (meta, _) in self.durable_store.records().items()}
        found = {}
        try:
            paths = sorted((self.directory / "runs").glob("lab-run-*.json"))[-MAX_SAVED_RUNS:]
        except OSError:
            return found
        for path in paths:
            try:
                meta = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(meta, dict) and isinstance(meta.get("runId"), str) and RUN_ID.fullmatch(meta["runId"]):
                found[meta["runId"]] = meta
        return found

    def all_metas(self, metas):
        metas.update({run_id: self.meta(run) for run_id, run in self.runs.items()})
        return sorted(metas.values(), key=lambda meta: meta["runId"], reverse=True)

    async def listing(self, request: Request):
        if (denied := self.allowed(request)) is not None:
            return denied
        try:
            metas = await asyncio.to_thread(self.saved_metas) if self.durable_store is not None else self.saved_metas()
        except EvaluationReportsUnavailable:
            return self.fail(request, 503, "evaluation_store_unavailable")
        return [{"runId": meta["runId"], "agent": meta["agent"], "label": meta["label"], "state": meta["state"],
                 "finishedAt": meta.get("finishedAt"),
                 "headline": meta.get("headline") or (
                     f"Running: {meta['progress']['done']} of {meta['progress']['total']}"
                     if meta["state"] in ACTIVE else None)} for meta in self.all_metas(metas)]

    async def detail(self, request: Request, run_id: str):
        if (denied := self.allowed(request)) is not None:
            return denied
        if not RUN_ID.fullmatch(run_id):
            return self.fail(request, 404, "not_found")
        run = self.runs.get(run_id)
        report = None
        if run is not None:
            meta = self.meta(run)
            report = None if run.saving else run.report
        elif self.durable_store is not None:
            try:
                meta, report = (await asyncio.to_thread(self.durable_store.records)).get(run_id, (None, None))
            except EvaluationReportsUnavailable:
                return self.fail(request, 503, "evaluation_store_unavailable")
        else:
            meta = self.saved_metas().get(run_id)
            if meta is not None and meta["state"] not in ACTIVE:
                report = self.reports.reports().get(run_id)
        if meta is None:
            return self.fail(request, 404, "not_found")
        result = {key: meta[key] for key in ("runId", "agent", "testSetId", "state", "progress", "spentUsd", "capUsd",
                                              "startedAt", "finishedAt", "stopReason", "message")}
        # Runs saved before these were recorded don't have them.
        result.update({key: meta[key] for key in ("unknownCostQuestions", "unknownCostEstimateUsd") if key in meta})
        if meta.get("error"):
            result["error"] = meta["error"]
        if report is not None:
            result["report"] = report
        return result

    async def stop(self, request: Request, run_id: str):
        if (denied := self.allowed(request)) is not None:
            return denied
        if not RUN_ID.fullmatch(run_id):
            return self.fail(request, 404, "not_found")
        run = self.runs.get(run_id)
        if run is None:
            try:
                metas = await asyncio.to_thread(self.saved_metas) if self.durable_store is not None else self.saved_metas()
            except EvaluationReportsUnavailable:
                return self.fail(request, 503, "evaluation_store_unavailable")
            saved = metas.get(run_id)
            if saved is None:
                return self.fail(request, 404, "not_found")
            return {"state": saved["state"]}
        if run.saving:
            return {"state": "running"}
        if run.state in ACTIVE:
            if run.caller != self.caller(request):
                return self.fail(request, 403, "forbidden")
            run.stop_reason = "user"
            run.task.cancel()
            await asyncio.wait({run.task}, timeout=5)
            if run.state in ACTIVE:
                # Cancelled before it began, so `execute` never ran its own wrap-up.
                run.state = "stopped"
                await self.finish(run)
        return {"state": "running" if run.saving else run.state}


class LabRunPolicy(runner.Policy):
    """The Lab's rules for one run on the shared loop: the run's cost cap, the caller's daily budget, busy-model
    retries, a target that stops answering, and replies a hosted agent can't attribute to the checked version."""

    busy_retries = BUSY_RETRIES

    def __init__(self, evaluations, run):
        self.evaluations, self.run = evaluations, run
        self.blocked = is_content_filter_error
        self.charge, self.asking, self.unreached = None, False, 0
        # One more conversation must fit under the cap even at its worst, so the cap is not passed by a late case.
        self.worst_case = estimate(evaluations.prices, run.deployment, 1, run.uses_tools,
                                   foundry=run.agent.get("foundry"))["usdAtMost"]

    async def ask(self, case, repeat):
        return await self.evaluations.ask(self.run, case)

    def score(self, attempt):
        if attempt.answered:
            return self.evaluations.judge(self.run, attempt.case, attempt.reply)
        return self.evaluations.failed_outcome(attempt.case, attempt.failure)

    def before(self, case, repeat):
        run = self.run
        if run.counted_usd + self.worst_case > run.cap_usd:
            return "cost_cap"
        charge = self.evaluations.limits.try_charge(run.caller)
        if isinstance(charge, Denial):
            return "daily_budget"
        self.charge, self.asking = charge, True
        return None

    def after(self, attempt):
        run, outcome = self.run, attempt.scored
        self.unreached = self.unreached + 1 if outcome.error else 0
        run.outcomes.append(outcome)
        run.add_cost(outcome.cost, self.worst_case)
        self.charge, self.asking = None, False
        if run.agent.get("foundry") and outcome.seconds is not None and outcome.cost is None:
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
        return None

    def busy(self, problem):
        # After the Lab's own busy retries nothing was sent. An HTTP 429 from a call with tools may follow an earlier
        # billed call in the same conversation.
        self.asking = False if isinstance(problem, ModelBudgetWait) else self.run.uses_tools
        self.evaluations.limits.refund(self.charge)
        self.charge = None
        return "busy"

    async def sleep(self, seconds):
        await self.evaluations.sleep(seconds)


def read_only_reports(settings, directory=None):
    """The saved Lab runs as a report store, for the Evaluate page."""
    return ExperimentReports(runs_directory(settings, directory) / "reports")
