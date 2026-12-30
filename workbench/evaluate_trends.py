"""Trends for the Evaluate page: one point per finished run or reference report, oldest to newest.

Points come from sources that share one small protocol (`TrendSource`):

* the runs saved in this Lab (origin "lab") and the committed reference reports (origin "reference"). Both are
  read with the same checked reader the report pages use, so a number here is the number on the scorecard. A
  command-line Quick Check report in an operator's reports folder has origin "cli" (experiments_api). It is
  "complete" only when it records its plan (`dataset.planned_case_count` and `planned_repeats`) and asked all of it,
  and "partial" when it asked less. An older one without the plan is "unknown", never "complete";
* optionally, the `evaluate.run.completed` events the Lab sends to telemetry (see telemetry.py), read back from a
  Log Analytics workspace. That reader is on only when WORKBENCH_TRENDS_LOG_ANALYTICS_WORKSPACE_ID is set. It has
  a short timeout, and when it fails the answer falls back to the Lab's own runs and says so in `source`.

A value that does not exist is null. Nothing is guessed, filled in or averaged across runs. This module calls no
model and writes nothing. The telemetry events hold counts, timings and ids only, never prompts or replies.
"""
import concurrent.futures
import datetime
import json
import logging
import math
import os
import re
import time
from dataclasses import dataclass, replace
from typing import Literal, Protocol

import scoring_contract
from experiments_api import UNMEASURED_EVIDENCE
from foundry_reference import FOUNDRY_AGENT_ID, LOGGED_ENDPOINT, logged_agent_name

LOGGER = logging.getLogger("uvicorn.error")

WORKSPACE_ENV = "WORKBENCH_TRENDS_LOG_ANALYTICS_WORKSPACE_ID"
COMPONENT_ENV = "WORKBENCH_TRENDS_APPLICATION_INSIGHTS_RESOURCE_ID"
EVENT_NAME = "evaluate.run.completed"
DEFAULT_DAYS, MAX_DAYS = 30, 365
MAX_AGENT_CHARACTERS = 128  # The longest Foundry agent id (foundry_reference.FOUNDRY_AGENT_ID).
LOG_TIMEOUT_SECONDS = 8
LOG_CACHE_SECONDS = 60
MAX_LOGGED_RUNS = 1000

GUID_PATTERN = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
WORKSPACE_ID = re.compile(GUID_PATTERN)
COMPONENT_ID = re.compile(
    rf"/subscriptions/{GUID_PATTERN}/resourceGroups/[a-z0-9._()-]+"
    r"/providers/Microsoft\.Insights/components/[a-z0-9._()-]+",
    re.IGNORECASE | re.ASCII,
)
RUN_ID = re.compile(r"lab-run-[0-9]{14}-[0-9a-f]{6}\Z")
MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}\Z")
INSTRUCTIONS_VERSION = re.compile(r"sha256:[0-9a-f]{12}\Z")
DATASET_FINGERPRINT = re.compile(r"[0-9a-f]{16}\Z")
STANDARD_MODE = "standard"
SCORING_MODES = frozenset({scoring_contract.QUICK_CHECK_MODE, STANDARD_MODE})
TEST_SET_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}\Z")
# A saved suite version's dataset ID (benchmark_suites.DOCUMENT_ID): runs of the same version are comparable.
SUITE_DATASET_ID = re.compile(r"suite-[0-9a-f]{32}-v[0-9]{1,6}\Z")
AGENT_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}\Z")
BLOCKED_REASON = re.compile(r"blocked by the platform content filter", re.IGNORECASE)
CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# The empty leg lets a fresh workspace answer before Application Insights creates its first table.
LOG_QUERY = """
union isfuzzy=true
    (datatable(TimeGenerated:datetime, Name:string, Properties:dynamic, _ResourceId:string)[]),
    AppDependencies, AppRequests
"""
LOG_RUN_PROJECTION = """
| extend p = todynamic(Properties)
| project TimeGenerated,
    RunId = tostring(p["evaluate.run.id"]),
    Agent = tostring(p["gen_ai.agent.name"]),
    TestSet = tostring(p["evaluate.test_set.id"]),
    Cases = toint(p["evaluate.cases"]),
    PlannedCases = toint(p["evaluate.cases.planned"]),
    Outcome = tostring(p["evaluate.run.outcome"]),
    PassRate = todouble(p["evaluate.pass_rate"]),
    TypicalMs = todouble(p["evaluate.reply.typical_ms"]),
    SlowMs = todouble(p["evaluate.reply.slow_ms"]),
    CostPer100 = todouble(p["evaluate.cost_per_100_usd"]),
    Blocked = toint(p["evaluate.blocked"]),
    Errored = toint(p["evaluate.errored"]),
    Inconclusive = tobool(p["evaluate.inconclusive"]),
    Scored = toint(p["evaluate.scored"]),
    Passed = toint(p["evaluate.passed"]),
    Model = tostring(p["gen_ai.request.model"]),
    InstructionsVersion = tostring(p["evaluate.instructions_version"]),
    DatasetFingerprint = tostring(p["evaluate.dataset.fingerprint"]),
    ScoringMode = tostring(p["evaluate.scoring_mode"]),
    FinishedAt = todatetime(p["evaluate.finished_at"])
| where isnotempty(RunId) and isnotnull(FinishedAt)
| summarize arg_max(TimeGenerated, *) by RunId
| order by FinishedAt desc
"""


class TrendSourceUnavailable(Exception):
    """A source could not be read. The message never holds log or request content."""


@dataclass(frozen=True)
class TrendPoint:
    run_id: str
    finished_at: datetime.datetime
    agent: str
    test_set: str
    origin: str
    cases: int
    pass_rate: float | None = None
    typical_reply_ms: float | None = None
    slow_reply_ms: float | None = None
    cost_per_100: float | None = None
    blocked: int = 0
    planned_cases: int | None = None
    completion: Literal["complete", "partial", "unknown"] = "unknown"
    has_report: bool = False
    # Questions that got no answer because of an infrastructure error; None when the run doesn't say.
    errored: int | None = None
    # "legacy" for a Lab run scored before errors were counted apart, when they counted as not passed.
    # A pass rate is never compared across the two definitions.
    scoring: Literal["current", "legacy"] = "current"
    # How answers were scored: "quick_check" leaves blocked and unanswered questions out of the rate, "standard"
    # counts them. None when the run doesn't say. A pass rate is only compared within one mode.
    scoring_mode: str | None = None
    # Too many errors to read the pass rate as a result (scoring_contract.inconclusive). Never compared either.
    inconclusive: bool = False
    # The setup a run measured. Runs are only compared when all three match; None is "not recorded".
    model: str | None = None
    instructions_version: str | None = None
    dataset_fingerprint: str | None = None
    # How the model was called, when that varies within one model: router mode or profile and reasoning effort.
    # None when the config sets neither. Part of the setup, so a pinned router is never averaged with the default.
    variant: str | None = None
    # The answers behind the pass rate (scored) and how many passed, for its confidence interval. None when the
    # run doesn't say.
    scored: int | None = None
    passed: int | None = None

    def as_json(self):
        return {
            "runId": self.run_id,
            "finishedAt": self.finished_at.isoformat(timespec="seconds"),
            "agent": self.agent,
            "testSet": self.test_set,
            "origin": self.origin,
            "cases": self.cases,
            "plannedCases": self.planned_cases,
            "completion": self.completion,
            "hasReport": self.has_report,
            "passRate": self.pass_rate,
            "typicalReplyMs": self.typical_reply_ms,
            "slowReplyMs": self.slow_reply_ms,
            "costPer100": self.cost_per_100,
            "blocked": self.blocked,
            "errored": self.errored,
            "scoring": self.scoring,
            "scoringMode": self.scoring_mode,
            "inconclusive": self.inconclusive,
            "model": self.model,
            "instructionsVersion": self.instructions_version,
            "datasetFingerprint": self.dataset_fingerprint,
            "variant": self.variant,
            "scored": self.scored,
            "passed": self.passed,
        }


class TrendSource(Protocol):
    """Anything that can list points. `days` is the widest window asked for; the caller filters exactly."""

    def points(self, days: int) -> list[TrendPoint]: ...


def aware(value):
    """An aware UTC datetime from an ISO 8601 string or a datetime. A time without a zone is read as UTC."""
    moment = value if isinstance(value, datetime.datetime) else datetime.datetime.fromisoformat(value)
    return (moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)).astimezone(datetime.timezone.utc)


def milliseconds(seconds):
    return None if seconds is None else round(seconds * 1000, 3)


# Reports ---------------------------------------------------------------------------------------------------------

def custom_test_set(run_id):
    """Custom Lab runs are standalone, identified by run id rather than by private question text."""
    return run_id.replace("lab-run-", "custom-", 1)


def lab_test_set(test_set, run_id, dataset_id=None):
    """The Trends test set of a Lab run: a saved suite's versioned dataset ID, so runs of one suite version compare;
    the run's own ID for unsaved custom questions; otherwise `test_set` unchanged."""
    if isinstance(dataset_id, str) and SUITE_DATASET_ID.fullmatch(dataset_id):
        return dataset_id
    if test_set == "custom" or (isinstance(dataset_id, str) and dataset_id.startswith("lab-custom-")):
        return custom_test_set(run_id)
    return test_set


def describe_saved_run(meta):
    """Project only the metadata needed to identify and compare a stored Lab run."""
    progress = meta.get("progress")
    total = _count(progress.get("total")) if isinstance(progress, dict) else None
    # Progress counts every time a question is asked; a Quick Check with repeats asks each one `repeats` times.
    repeats = _count(meta.get("repeats")) or 1
    return {
        "agent": meta["agent"], "test_set": meta["testSetId"], "outcome": meta.get("state"),
        "planned_cases": None if total is None else total // repeats,
    }


def run_completion(attempted, planned, outcome) -> Literal["complete", "partial", "unknown"]:
    if outcome in ("stopped", "failed") or (attempted is not None and planned is not None and attempted < planned):
        return "partial"
    if outcome == "done" and attempted and (planned is None or attempted == planned):
        return "complete"
    return "unknown"


def cli_plan(report, result):
    """(planned questions, outcome) of a command-line Quick Check result: (None, None) when the report predates the
    plan fields. A run that finished fewer repeats than planned was stopped, even if it asked every question."""
    dataset = report["dataset"]
    planned = dataset.get("planned_case_count")
    if planned is None:
        return None, None
    repeats = dataset.get("planned_repeats", 1)
    return planned, "stopped" if result["repeats"] < repeats else "done"


def measured_evidence(report, origin):
    """Whether a report's numbers were measured. Copied or made-up numbers, and a reference report that doesn't say,
    are never plotted. The Lab writes its own runs live, so a Lab report without a class is a measured one."""
    evidence = report.get("evidence_class")
    if evidence is None:
        return origin == "lab"
    return evidence not in UNMEASURED_EVIDENCE


def points_from_report(report, origin, *, agent=None, test_set=None, planned_cases=None, outcome=None,
                       has_report=False):
    """The trend points of one checked report: one per result. `agent` and `test_set` override what the report names.
    A report whose numbers were not measured gives none (see measured_evidence)."""
    if not measured_evidence(report, origin):
        return []
    configs = {config["id"]: config for config in report["configs"]}
    found = []
    for result in report["results"]:
        config = configs[result["config_id"]]
        spread, latency = result["pass_rate"], result["latency_s"]
        attempted = result["case_count"]
        planned = report["dataset"]["case_count"] if origin == "reference" else planned_cases
        ended = "done" if origin == "reference" else outcome
        if origin == "cli":
            planned, ended = cli_plan(report, result)
        run_id = report["experiment_id"]
        if len(report["results"]) > 1:
            run_id = f"{run_id}:{result['config_id']}"
        found.append(TrendPoint(
            run_id=run_id,
            finished_at=aware(report["created_at"]),
            agent=agent or config["agent"],
            test_set=test_set or report["dataset"]["id"],
            origin=origin,
            cases=attempted,
            planned_cases=planned if planned is not None else (attempted if ended == "done" else None),
            completion=run_completion(attempted, planned, ended),
            has_report=has_report,
            pass_rate=None if spread is None else spread["mean"],
            typical_reply_ms=milliseconds(None if latency is None else latency["p50"]),
            slow_reply_ms=milliseconds(None if latency is None else latency["p95"]),
            cost_per_100=result["cost_per_100_conversations_usd"],
            blocked=blocked_count(result),
            **error_fields(result, origin),
            scoring_mode=result_scoring_mode(report, result),
            **setup_fields(config, report["dataset"]),
            **answer_counts(result, origin),
        ))
    return found


def result_scoring_mode(report, result):
    """The scoring mode of one result: its recorded mode, or Quick Check for a report saved before modes were
    recorded that experiment_report recognizes as one; otherwise standard scoring."""
    mode = result.get("scoring_mode")
    if mode in SCORING_MODES:
        return mode
    return scoring_contract.QUICK_CHECK_MODE if scoring_contract.legacy_quick_check(report) else STANDARD_MODE


def setup_fields(config, dataset):
    """The model, instructions and question set a result measured. The Lab writes "unknown" for a model it doesn't know."""
    model = config.get("model")
    return {"model": model if isinstance(model, str) and model and model != "unknown" else None,
            "instructions_version": config.get("instructions_version") or None,
            "dataset_fingerprint": dataset.get("fingerprint") or None,
            "variant": config_variant(config)}


def config_variant(config):
    """The router mode or profile and the reasoning effort of a config, as one short label, or None when unset."""
    router = config.get("router") if isinstance(config.get("router"), dict) else {}
    parts = [f"router {value}" for value in (router.get("mode"), router.get("profile"))
             if isinstance(value, str) and value]
    effort = config.get("reasoning_effort")
    if isinstance(effort, str) and effort:
        parts.append(f"{effort} reasoning")
    return ", ".join(parts)[:80] or None


def answer_counts(result, origin):
    """scored and passed for one result. With outcome counts they are exact. An offline experiment without them stopped
    on any error, so every run was scored and the passes follow from the pass rate; a Lab report without them is
    legacy and gives none."""
    counts = result.get("outcome_counts")
    if counts is not None:
        scored = scoring_contract.scored(counts, scoring_contract.excluded_for(result.get("scoring_mode")))
        return {"scored": scored, "passed": counts[scoring_contract.PASSED]}
    spread = result.get("pass_rate")
    runs = (result.get("case_count") or 0) * (result.get("repeats") or 0)
    if origin != "reference" or spread is None or spread.get("mean") is None or runs <= 0:
        return {}
    passed = spread["mean"] * runs
    # The rate is rounded, so the passes are only taken when they come back as a whole number.
    if abs(passed - round(passed)) > 0.01:
        return {}
    return {"scored": runs, "passed": round(passed)}


def error_fields(result, origin):
    """errored, scoring and inconclusive for one result. Offline experiments stop on an error, so a reference report
    without outcome counts had none; a Lab report without them counted its errors as not passed (legacy)."""
    counts = result.get("outcome_counts")
    if counts is None:
        return {"errored": 0} if origin == "reference" else {"errored": None, "scoring": "legacy"}
    excluded = scoring_contract.excluded_for(result.get("scoring_mode"))
    return {"errored": scoring_contract.errored(counts),
            "inconclusive": scoring_contract.inconclusive(counts, excluded)}


def blocked_count(result):
    """Content-filter blocks from the typed outcome counts. Older reports have only the reason text to go on."""
    counts = result.get("outcome_counts")
    if counts is not None:
        return counts[scoring_contract.BLOCKED] + result.get("safety_filter_stops", 0)
    return sum(1 for case in result["failed_cases"] if BLOCKED_REASON.match(case["reason"].strip()))


class ReportTrendSource:
    """The points of the reports in one checked store. `describe(report)` may name the agent and test set to use."""

    def __init__(self, store, origin, describe=None, *, entries=None):
        self.store, self.origin, self.describe, self.entries = store, origin, describe, entries

    def report_entries(self):
        if self.entries is not None:
            yield from self.entries()
        else:
            for report in self.store.reports().values():
                yield report, self.describe(report) if self.describe else None

    def points(self, days):
        found = []
        for report, description in self.report_entries():
            named = description or {}
            origin = self.store.origin_of(report) if self.origin == "reference" else self.origin
            # The Lab detail route needs both the saved report and its run metadata.
            has_report = origin != "lab" or (
                bool(description) and named.get("outcome") not in ("queued", "running")
            )
            if origin == "lab":
                named["test_set"] = lab_test_set(named.get("test_set"), report["experiment_id"],
                                                 report["dataset"]["id"])
            found.extend(points_from_report(report, origin, **named, has_report=has_report))
        return found


# Telemetry --------------------------------------------------------------------------------------------------------

def _number(value, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= high:
        return None
    return float(value)


def _count(value):
    number = _number(value, 1_000_000)
    return None if number is None or number != int(number) else int(number)


def _logged_agent(value):
    return isinstance(value, str) and any(
        pattern.fullmatch(value) for pattern in (AGENT_ID, FOUNDRY_AGENT_ID, LOGGED_ENDPOINT))


def logged_point(row):
    """A point from one log row, or None when the row is not a well-formed event. The log is not trusted."""
    run_id, agent, test_set = row.get("RunId"), row.get("Agent"), row.get("TestSet")
    if not (isinstance(run_id, str) and RUN_ID.fullmatch(run_id) and _logged_agent(agent)
            and isinstance(test_set, str) and TEST_SET_ID.fullmatch(test_set)):
        return None
    try:
        finished = aware(row.get("FinishedAt"))
    except (TypeError, ValueError):
        return None
    attempted, planned, outcome = _count(row.get("Cases")), _count(row.get("PlannedCases")), row.get("Outcome")
    errored = _count(row.get("Errored"))
    return TrendPoint(
        run_id=run_id, finished_at=finished, agent=agent,
        test_set=lab_test_set(test_set, run_id), origin="lab",
        cases=attempted or 0,
        planned_cases=planned if planned is not None else (attempted if outcome == "done" else None),
        completion=run_completion(attempted, planned, outcome),
        pass_rate=_number(row.get("PassRate"), 1.0),
        typical_reply_ms=_number(row.get("TypicalMs"), 1e9),
        slow_reply_ms=_number(row.get("SlowMs"), 1e9),
        cost_per_100=_number(row.get("CostPer100"), 1e9),
        blocked=_count(row.get("Blocked")) or 0,
        # An event from before errors were counted apart has no error count: its pass rate is the legacy one.
        errored=errored,
        scoring="current" if errored is not None else "legacy",
        inconclusive=row.get("Inconclusive") is True,
        model=_matching(MODEL, row.get("Model")),
        instructions_version=_matching(INSTRUCTIONS_VERSION, row.get("InstructionsVersion")),
        dataset_fingerprint=_matching(DATASET_FINGERPRINT, row.get("DatasetFingerprint")),
        # Events from before the mode was logged don't say; they are never compared with ones that do.
        scoring_mode=row.get("ScoringMode") if row.get("ScoringMode") in SCORING_MODES else None,
        **_logged_counts(row),
    )


def _matching(pattern, value):
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _logged_counts(row):
    """scored and passed from a log row, only when both are there and make sense together."""
    scored, passed = _count(row.get("Scored")), _count(row.get("Passed"))
    if scored is None or passed is None or passed > scored:
        return {}
    return {"scored": scored, "passed": passed}


class LogAnalyticsTrendSource:
    """Reads the Lab's `evaluate.run.completed` events from a Log Analytics workspace.

    The query client (azure-monitor-query) is loaded only when the workspace setting is on.
    It signs in with the Lab's managed identity.
    """

    def __init__(self, workspace_id, *, component_id=None, client=None, timeout_seconds=LOG_TIMEOUT_SECONDS):
        self.workspace_id, self.client, self.timeout_seconds = workspace_id, client, timeout_seconds
        self.component_id = component_id

    def make_client(self):
        try:
            from azure.identity import DefaultAzureCredential, ManagedIdentityCredential
            from azure.monitor.query import LogsQueryClient
        except ImportError as problem:
            raise TrendSourceUnavailable("the log query client is not installed") from problem
        client_id = (os.getenv("AZURE_CLIENT_ID") or "").strip()
        return LogsQueryClient(ManagedIdentityCredential(client_id=client_id) if client_id else DefaultAzureCredential())

    def query(self, days):
        if self.client is None:
            self.client = self.make_client()
        query = LOG_QUERY + f'| where Name == "{EVENT_NAME}"\n'
        if self.component_id:
            query += f"| where _ResourceId =~ {json.dumps(self.component_id)}\n"
        query += LOG_RUN_PROJECTION + f"| take {MAX_LOGGED_RUNS}"
        return self.client.query_workspace(
            self.workspace_id, query, timespan=datetime.timedelta(days=days), server_timeout=self.timeout_seconds)

    def points(self, days):
        # The thread bounds the wait even when the client's own timeout does not hold.
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            result = pool.submit(self.query, days).result(timeout=self.timeout_seconds + 2)
        except concurrent.futures.TimeoutError as problem:
            raise TrendSourceUnavailable("the log query timed out") from problem
        except TrendSourceUnavailable:
            raise
        except Exception as problem:
            raise TrendSourceUnavailable(f"the log query failed: {type(problem).__name__}") from problem
        finally:
            pool.shutdown(wait=False)
        if getattr(result, "partial_error", None) is not None:
            raise TrendSourceUnavailable("the log query returned incomplete results")
        tables = result.tables
        found = []
        for table in tables:
            names = [getattr(column, "name", column) for column in table.columns]
            for row in table.rows:
                point = logged_point(dict(zip(names, row, strict=False)))
                if point is not None:
                    found.append(point)
        return found


def log_source_from_env(environ=None, client=None):
    """The log reader when its workspace setting is on, otherwise None. A malformed setting is ignored and named in the log."""
    env = os.environ if environ is None else environ
    configured = env.get(WORKSPACE_ENV, "").strip()
    if not configured:
        return None
    if not WORKSPACE_ID.fullmatch(configured):
        LOGGER.warning(json.dumps({"event": "workbench_trends_log_setting_invalid", "setting": WORKSPACE_ENV}))
        return None
    component_id = env.get(COMPONENT_ENV, "").strip()
    if component_id and not COMPONENT_ID.fullmatch(component_id):
        LOGGER.warning(json.dumps({"event": "workbench_trends_log_setting_invalid", "setting": COMPONENT_ENV}))
        return None
    return LogAnalyticsTrendSource(configured, component_id=component_id or None, client=client)


# The answer -------------------------------------------------------------------------------------------------------

def parse_params(agent, days, include_partial="false"):
    """(agent or None, days, include_partial), or None when a parameter is not allowed."""
    if not isinstance(days, str) or not re.fullmatch(r"[0-9]{1,3}", days) or not 1 <= int(days) <= MAX_DAYS:
        return None
    if not isinstance(agent, str) or len(agent) > MAX_AGENT_CHARACTERS or CONTROL.search(agent):
        return None
    if include_partial not in ("true", "false"):
        return None
    return agent or None, int(days), include_partial == "true"


class TrendService:
    """Puts the sources together. The Lab's runs and the reference reports are always read; the log reader is optional."""

    def __init__(self, lab, reference, logged=None, *, clock=None, monotonic=time.monotonic):
        self.lab, self.reference, self.logged = lab, reference, logged
        self.clock = clock or (lambda: datetime.datetime.now(datetime.timezone.utc))
        self.monotonic = monotonic
        self.cache = None

    def read_log(self, days):
        """The logged points, or None when the log is unavailable. The outcome is kept briefly so a down workspace is not hit on every page view."""
        cached = self.cache
        if cached is not None and cached[0] == days and self.monotonic() - cached[1] < LOG_CACHE_SECONDS:
            return cached[2]
        try:
            points = self.logged.points(days)
        except TrendSourceUnavailable as problem:
            LOGGER.warning(json.dumps({"event": "workbench_trends_log_unavailable", "reason": str(problem)}))
            points = None
        self.cache = (days, self.monotonic(), points)
        return points

    def collect(self, agent, days, include_partial=False):
        """The points of the range. Runs not known to be complete (stopped, failed, or of unknown completion) are left
        out unless `include_partial` asks for them; they are never comparable, so a caller has to opt in to see them."""
        now = self.clock()
        since = now - datetime.timedelta(days=days)
        # A run is counted once: the Lab's own copy of a run wins over its logged copy, and a run the log
        # has not received yet still appears from the Lab.
        by_run = {point.run_id: point for point in self.lab.points(days)}
        source = "lab"
        telemetry_status = "not_configured"
        if self.logged is not None:
            logged = self.read_log(days)
            if logged is None:
                telemetry_status = "unavailable"
            else:
                source = "telemetry"
                telemetry_status = "connected"
                # The log holds a hash for a customer endpoint. Use the id the Lab's own runs show, so its runs stay
                # one series.
                names = {logged_agent_name(point.agent): point.agent for point in by_run.values()}
                for point in logged:
                    by_run.setdefault(point.run_id, replace(point, agent=names.get(point.agent, point.agent)))
        points = [point for point in (*by_run.values(), *self.reference.points(days)) if point.finished_at >= since
                  and (include_partial or point.completion == "complete")]
        agents = sorted({point.agent for point in points})
        if agent:
            points = [point for point in points if point.agent == agent]
        points.sort(key=lambda point: (point.finished_at, point.run_id))
        return {"source": source, "telemetryStatus": telemetry_status, "asOf": now.isoformat(timespec="seconds"), "agents": agents,
                "points": [point.as_json() for point in points]}
