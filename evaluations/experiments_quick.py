"""Quick Check from the command line: the Lab's Quick Check of one pinned Foundry agent version.

  python evaluations/experiments.py quick --agent NAME --version V --question "..." --expect "..."
  python evaluations/experiments.py quick --agent NAME --version V --questions-file questions.csv --live --max-cost-usd 0.50

Without --live it prints the plan and sends nothing. With --live it reads the version's definition, refuses an
unsupported kind, an unpriced model or an estimate over the cap, then asks each question once (store=False, nothing
republished) and writes a report the Lab's Evaluate page reads. A Prompt agent is asked by agent_reference. A hosted
agent is asked only when its endpoint routes all traffic to the version, each question in a new session pinned to it
that is deleted afterwards, and only a reply that names that session and the configured model counts.

The cases, reply reading, checks, outcomes, notes, limits and report come from workbench/benchmark_core/quick_check.py,
the same code the Lab runs, so the same answers score the same here and there. Questions go through the shared run
loop (workbench/benchmark_core/runner.py); QuickCheckPolicy applies the Lab's stop rules. Question, expected point
and reply text are never written or printed.
"""
from __future__ import annotations

import asyncio
import contextlib
import csv
import datetime
import functools
import json
import math
import secrets
import time
from pathlib import Path

import experiment_report as er
import library_checks  # noqa: F401  (puts workbench/ on sys.path)
import library_runs
import scoring_contract
from benchmark_core import datasets, pricing, quick_check, runner, streaming
from benchmark_core.targets import response_text
from foundry_reference import HostedVersionUnverified, PROJECT_AGENT_NAME, PROJECT_AGENT_VERSION
from library_preview import MAX_TOOL_ROUNDS, usage_records
from safety_errors import ContentFilterBlocked, is_content_filter_error, response_content_filtered

RUNNER = "evaluations/experiments.py quick"
RESULTS = library_runs.HERE / "results" / "quick-check"
MAX_CALLS_WITH_TOOLS = MAX_TOOL_ROUNDS + 1
MAX_UNREACHED_IN_A_ROW = 2
DEFAULT_TIMEOUT_SECONDS = 120.0
SESSION_DELETE_TIMEOUT_SECONDS = 30.0
PRICES_PATH = datasets.PRICES_PATH
EXAMPLE_FILE = "evaluations/experiments/samples/quick-check-questions.csv"
# The Lab's own agents (the names its review() calls), for quick_check.runs_lab_runtime.
LAB_AGENTS_PATH = library_runs.HERE.parent / "workbench" / "agents.json"

STOP_NOTES = {
    "user": "You stopped the run. The report covers the questions answered so far.",
    "cost_cap": "The run reached its cost cap and stopped. The report covers the questions answered so far.",
    "busy": "The model was too busy, so the run stopped. The report covers the questions answered so far.",
    "unavailable": "The agent could not be reached, so the run stopped. The report covers the questions answered so far.",
    "unpriced_usage": ("Foundry did not report usage for the last answer that can be priced or bounded, so the "
                       "cost cap can't hold. No further questions were sent."),
    "permission": "Azure refused a question for this sign-in, so the run stopped. The report covers the questions "
                  "answered so far.",
    "version_unverified": "Quick Check couldn't confirm that the pinned hosted version answered with its configured "
                          "model, so that answer was not scored and no further questions were sent.",
}


class QuestionList:
    """argparse target for --question/--expect, in order: --expect belongs to the --question just before it."""

    def __init__(self):
        self.items = []

    def question(self, text):
        self.items.append({"question": text, "expectedPoint": ""})

    def expect(self, text):
        if not self.items or self.items[-1]["expectedPoint"]:
            raise library_runs.Stop("Put each --expect right after the --question it belongs to, at most once.", 2)
        self.items[-1]["expectedPoint"] = text


def read_questions_file(path):
    """`[{question, expectedPoint}]` from a CSV with a `question` column and an optional `expected_point` column.

    A row with more or fewer fields than the header is refused rather than repaired: an unquoted comma would
    otherwise cut a question short or turn its end into the expected point. Row text is never echoed.
    """
    rows = []
    try:
        with Path(path).open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            columns = set(reader.fieldnames or ())
            if "question" not in columns or not columns <= {"question", "expected_point"}:
                raise library_runs.Stop(f"{path} needs a header row with a question column and, optionally, an "
                                        f"expected_point column. See {EXAMPLE_FILE}.", 2)
            for row in reader:
                if None in row or None in row.values():
                    raise library_runs.Stop(
                        f"Line {reader.line_num} of {path} has {'more' if None in row else 'fewer'} fields than the "
                        "header. Put a field that contains a comma in double quotes, and give every row the same "
                        f"columns (leave expected_point empty if it has none). See {EXAMPLE_FILE}.", 2)
                rows.append(row)
    except OSError as problem:
        raise library_runs.Stop(f"Could not read {path}: {problem.strerror or problem}.", 2) from None
    except (UnicodeDecodeError, csv.Error):
        raise library_runs.Stop(f"{path} is not a UTF-8 CSV file.", 2) from None
    return [{"question": row["question"] or "", "expectedPoint": row.get("expected_point") or ""} for row in rows]


def gather_questions(args):
    items = [*getattr(args, "quick_questions", QuestionList()).items]
    if args.questions_file:
        items += read_questions_file(args.questions_file)
    if not items:
        raise library_runs.Stop("Give at least one --question, or a --questions-file.", 2)
    try:
        return quick_check.clean_questions(items)
    except ValueError as problem:
        raise library_runs.Stop(str(problem), 2) from None


def check_target(args):
    if not PROJECT_AGENT_NAME.match(args.agent or ""):
        raise library_runs.Stop("--agent must be a Foundry agent name: letters, digits, '-' or '_', "
                                "starting with a letter or digit, at most 64 characters.", 2)
    if not args.version:
        raise library_runs.Stop("Pin the version with --version, so the report says exactly what was checked. "
                                "The Foundry portal lists each agent's versions.", 2)
    if not PROJECT_AGENT_VERSION.match(args.version):
        raise library_runs.Stop("--version must be a Foundry agent version, like 3.", 2)
    if not 1 <= repeats_of(args) <= quick_check.MAX_REPEATS:
        raise library_runs.Stop(f"--repeats must be a whole number from 1 to {quick_check.MAX_REPEATS}.", 2)


def repeats_of(args):
    """How many times to ask each question, each time in a new conversation."""
    return getattr(args, "repeats", 1)


def asked_how(repeats):
    return ("each asked once in its own conversation" if repeats == 1
            else f"each asked {repeats} times, in a new conversation every time")


def worst_case(prices, model, turns, uses_tools, candidates=None):
    return quick_check.estimate(prices, model, turns, uses_tools, max_calls_with_tools=MAX_CALLS_WITH_TOOLS,
                                candidates=candidates)


def router_candidates(args, model):
    """The models `model` may route to, from WORKBENCH_ROUTER_MODELS as the Lab reads it (#992), or None: the whole
    price list (pricing.CEILING_ASSUMPTION)."""
    return pricing.router_models_for(getattr(args, "router_models", None), model)


def money(value):
    """An upper bound in dollars, rounded up so it never says less than the bound."""
    return "no list price" if value is None else f"${pricing.round_up(value, 4):,.4f}"


def plan_lines(args, questions, prices):
    points = sum(bool(item["expectedPoint"]) for item in questions)
    repeats = repeats_of(args)
    lines = [f"Quick Check (indicative): {args.agent}@{args.version}",
             f"{len(questions)} questions, {asked_how(repeats)}: "
             f"answer contains (literal text): {points}; answer present: {len(questions) - points}."]
    if args.model:
        candidates = router_candidates(args, args.model)
        plain, tools = (worst_case(prices, args.model, len(questions) * repeats, uses, candidates)
                        for uses in (False, True))
        lines.append(f"Estimate for {args.model}: at most {money(plain['usdAtMost'])} without agent tools, "
                     f"{money(tools['usdAtMost'])} if the agent uses tools.")
    else:
        lines.append("The price comes from the version's model, read when you add --live. "
                     "Add --model to see an estimate now.")
    lines.append("Nothing was sent. Add --live --max-cost-usd DOLLARS to ask the agent (billable).")
    return lines


def refusals(args, environ):
    reasons = []
    if library_runs.in_ci(environ):
        reasons.append("A Quick Check calls Foundry and costs money, so it never runs in CI.")
    if args.max_cost_usd is None or not math.isfinite(args.max_cost_usd) or args.max_cost_usd <= 0:
        reasons.append("--live needs --max-cost-usd with a positive dollar amount.")
    return reasons


def refused_sign_in(problem):
    """True when Azure turned the sign-in away (401, 403 or no credential): no later question would do better."""
    names = {kind.__name__ for kind in type(problem).__mro__}
    return (getattr(problem, "status_code", None) in (401, 403)
            or bool(names & {"ClientAuthenticationError", "CredentialUnavailableError"}))


def problem_message(problem, agent, version):
    """Plain words for a failed sign-in, permission, network or lookup, or None for anything else."""
    status = getattr(problem, "status_code", None)
    names = {kind.__name__ for kind in type(problem).__mro__}
    if status == 403:
        return ("Azure refused this sign-in for the Foundry project. Ask an owner for the Azure AI User role on the "
                "project (it can read and call agents), then try again.")
    if status == 401 or "ClientAuthenticationError" in names or "CredentialUnavailableError" in names:
        return "Could not sign in to Azure. Run az login (this uses your Azure CLI sign-in), then try again."
    if "ServiceRequestError" in names or isinstance(problem, TimeoutError):
        return "Could not reach the Foundry project. Check the endpoint and your network, then try again."
    if status == 404:
        return (f"There is no agent {agent} with version {version} in this project. Check the name and version in "
                "the Foundry portal.")
    return None


@contextlib.contextmanager
def open_foundry(endpoint):
    """Yield a client with `version(name, version)` and `ask(name, version, prompt)` for one Foundry project.

    The Azure SDK is imported here so the plan and the tests need no Azure packages. Calls run in a thread.
    """
    try:
        from azure.ai.projects import AIProjectClient
        from azure.identity import DefaultAzureCredential
    except ImportError:
        raise library_runs.Stop("A live Quick Check needs the Azure SDK: pip install -r evaluations/requirements.txt",
                                2) from None
    with (
        DefaultAzureCredential() as credential,
        AIProjectClient(endpoint=endpoint, credential=credential, allow_preview=True,
                        retry_total=0, connection_timeout=30, read_timeout=60) as project,
    ):
        yield FoundryClient(project, endpoint=endpoint)


class FoundryClient:
    def __init__(self, project, *, endpoint=None, async_client=None, async_project=None):
        """`project` is the sync project client (versions, hosted sessions). Streamed asks use the async SDK: pass
        `async_client` (an AsyncOpenAI-like client) and, for streamed hosted asks, `async_project` (whose
        get_openai_client(agent_name=...) opens one), or `endpoint` to open both inside the loop."""
        self.project, self.endpoint = project, endpoint
        self.async_client, self.async_project, self.async_stack = async_client, async_project, None

    async def version(self, name, version):
        details = await asyncio.to_thread(self.project.agents.get_version, agent_name=name, agent_version=version)
        return quick_check.describe_version(details)

    async def routed_version(self, name):
        """The version a hosted agent's endpoint sends new sessions to, or None when it splits traffic. Never cached."""
        return quick_check.routed_agent_version(await asyncio.to_thread(self.project.agents.get, name))

    async def ask_hosted(self, name, version, prompt, *, lab_runtime=False):
        """Like `ask`, through a new session pinned to the hosted version (see quick_check.pinned_session_reply).
        `lab_runtime` (quick_check.runs_lab_runtime) lets the reply's per-call model list be read."""
        from azure.ai.projects.models import VersionRefIndicator

        agents = self.project.agents

        options = {"input": prompt, "store": False, "max_output_tokens": quick_check.OUTPUT_TOKENS}

        def respond(session_id):
            with self.project.get_openai_client(agent_name=name, timeout=DEFAULT_TIMEOUT_SECONDS,
                                                max_retries=0) as client:
                return client.responses.create(**options, extra_body={"agent_session_id": session_id}), None

        async def respond_streamed(session_id):
            # On the async SDK, like `ask`, so a stopped question closes its stream at once.
            await self._async_responses()
            async with self.async_project.get_openai_client(agent_name=name, timeout=DEFAULT_TIMEOUT_SECONDS,
                                                            max_retries=0) as client:
                started = streaming.CLOCK()
                stream = await client.responses.create(**options, stream=True,
                                                       extra_body={"agent_session_id": session_id})
                return await streaming.read_stream(stream, started=started)

        async def delete(session_id):
            try:
                async with asyncio.timeout(SESSION_DELETE_TIMEOUT_SECONDS):
                    await asyncio.to_thread(agents.delete_session, name, session_id)
            except Exception as problem:  # noqa: BLE001 - best effort; the run goes on
                library_runs.say(f"  Could not delete a hosted session ({type(problem).__name__}). If the Foundry portal "
                                 "still lists it, delete it there.", error=True)

        response = await quick_check.pinned_session_reply(
            version,
            # A plain executor future, not a task, so asyncio.run's shutdown can't cancel it and lose the session it
            # makes; pinned_session_reply waits for it and deletes that session after a stop.
            create=lambda: asyncio.get_running_loop().run_in_executor(None, functools.partial(
                agents.create_session, name, version_indicator=VersionRefIndicator(agent_version=version))),
            refresh=lambda session_id: asyncio.to_thread(agents.get_session, name, session_id),
            respond=respond_streamed if quick_check.HOSTED_STREAMING
            else lambda session_id: asyncio.to_thread(respond, session_id),
            delete=delete)
        response, first_token_seconds = response
        return (*self._read(response, name, lab_runtime=lab_runtime), first_token_seconds)

    async def _async_responses(self):
        """The async OpenAI client for streamed asks, opened inside the running loop on first use; `aclose` closes it.

        Streaming runs on the async SDK, not in a thread, so cancelling a question (a timeout or Ctrl+C) closes its
        stream at once instead of leaving a worker thread reading the rest of the reply.
        """
        if self.async_client is None:
            from azure.ai.projects.aio import AIProjectClient
            from azure.identity.aio import DefaultAzureCredential

            stack = contextlib.AsyncExitStack()
            try:
                credential = await stack.enter_async_context(DefaultAzureCredential())
                project = await stack.enter_async_context(AIProjectClient(
                    endpoint=self.endpoint, credential=credential, allow_preview=True, retry_total=0,
                    connection_timeout=30, read_timeout=60))
                self.async_project = project
                self.async_client = await stack.enter_async_context(
                    project.get_openai_client(timeout=DEFAULT_TIMEOUT_SECONDS, max_retries=0))
            except BaseException:
                await stack.aclose()
                raise
            self.async_stack = stack
        return self.async_client

    async def aclose(self):
        stack, self.async_stack, self.async_client = self.async_stack, None, None
        if stack is not None:
            self.async_project = None
        if stack is not None:
            await stack.aclose()

    async def ask(self, name, version, prompt):
        """(status, text, usage records, incomplete reason, seconds to first token) for one question, like the Lab's
        quick_check_agent. The reply is streamed so its time to first token is measured (benchmark_core.streaming)."""
        client = await self._async_responses()
        started = streaming.CLOCK()
        stream = await client.responses.create(
            input=prompt, store=False, max_output_tokens=quick_check.OUTPUT_TOKENS, stream=True,
            extra_body={"agent_reference": {"type": "agent_reference", "name": name, "version": version}})
        response, first_token_seconds = await streaming.read_stream(stream, started=started)
        return (*self._read(response, name), first_token_seconds)

    @staticmethod
    def _read(response, name, *, lab_runtime=False):
        if response_content_filtered(response):
            raise ContentFilterBlocked()
        details = getattr(response, "incomplete_details", None)
        return (response.status, response_text(response, response.output),
                usage_records(response, agent_name=name, lab_runtime=lab_runtime), getattr(details, "reason", None))


class Tally:
    def __init__(self):
        self.attempts, self.spent, self.unknown_worst, self.unknown_count = [], 0.0, 0.0, 0
        # Of the unknown costs, those counted at a worst-case guess rather than a ceiling from reported tokens.
        self.unbounded_count = 0
        self.stop_reason = None
        # Retries sent for the question the run stopped on, which got no attempt (runner.Policy.stopped_retries).
        self.stopped_retries = 0

    @property
    def counted(self):
        """Measured spend plus the worst case of each answer whose cost is unknown, as in the Lab."""
        return self.spent + self.unknown_worst

    def add_cost(self, cost, worst, at_most=None):
        """As the Lab: an unknown cost counts its upper bound from the reported tokens, or else the worst case."""
        if cost is None:
            self.unknown_count += 1
            self.unbounded_count += at_most is None
            self.unknown_worst += worst if at_most is None else at_most
        else:
            self.spent += cost

    @property
    def at_most(self):
        """The most the run can have cost, when every unknown cost had a ceiling (quick_check.cost_at_most)."""
        return quick_check.cost_at_most(self.spent, self.unknown_worst, self.unknown_count, self.unbounded_count)


class QuickCheckPolicy(runner.Policy):
    """The command line's rules on the shared loop (benchmark_core.runner), matching the Lab's LabRunPolicy: the cost
    cap, a refused sign-in, a target that stops answering, unpriced usage, hosted replies it can't attribute, and a
    throttled service asked again a bounded number of times."""

    busy_retries = quick_check.BUSY_RETRIES

    def __init__(self, client, args, model, uses_tools, prices, cap, *, clock, seconds_allowed, hosted,
                 lab_runtime=False):
        self.ask_target = (functools.partial(client.ask_hosted, lab_runtime=True) if hosted and lab_runtime
                           else client.ask_hosted if hosted else client.ask)
        self.args, self.model, self.prices, self.cap = args, model, prices, cap
        self.clock, self.seconds_allowed, self.hosted = clock, seconds_allowed, hosted
        self.blocked = is_content_filter_error
        self.tally = Tally()
        self.candidates = router_candidates(args, model)
        self.worst = worst_case(prices, model, 1, uses_tools, self.candidates)["usdAtMost"]
        self.uses_tools = uses_tools
        self.repeats = repeats_of(args)
        self.unreached, self.asking = 0, False

    async def ask(self, case, repeat):
        # Set just before each send, retries included, so a stop counts this question's worst case only once it may
        # have reached the model.
        self.asking = True
        started = self.clock()
        async with asyncio.timeout(self.seconds_allowed):
            status, text, usage, incomplete, *timing = await self.ask_target(
                self.args.agent, self.args.version, case["prompt"])
        if self.hosted:
            quick_check.check_hosted_model(self.prices, self.model, usage)
        no_answer, output_limited = quick_check.read_reply(status, text, incomplete)
        return {"text": text, "usage": quick_check.usage_list(usage), "no_answer": no_answer, "output_limited": output_limited,
                "seconds": self.clock() - started, "first_token_s": timing[0] if timing else None}

    def score(self, attempt):
        if not attempt.answered:
            return quick_check.failed(attempt.case, attempt.failure, retries=attempt.retries, repeat=attempt.repeat)
        reply = attempt.reply
        cost = pricing.conversation_cost(self.prices, self.model, reply["usage"], require_reported_model=True)
        return quick_check.judged(attempt.case, reply["text"], no_answer=reply["no_answer"],
                                  output_limited=reply["output_limited"], seconds=reply["seconds"],
                                  usage=reply["usage"], cost=cost, first_reply_seconds=reply["first_token_s"],
                                  retries=attempt.retries, repeat=attempt.repeat)

    def before(self, case, repeat):
        if self.tally.counted + self.worst > self.cap:
            return "cost_cap"
        return None

    def after(self, attempt):
        tally, scored = self.tally, attempt.scored
        unreached = not attempt.answered and attempt.failure.outcome not in (scoring_contract.BLOCKED,
                                                                             scoring_contract.UNANSWERED)
        self.unreached = self.unreached + 1 if unreached else 0
        self.asking = False
        tally.attempts.append(scored)
        at_most = (pricing.cost_at_most(self.prices, self.model, attempt.reply["usage"], require_reported_model=True,
                                        candidates=self.candidates)
                   if attempt.answered else None)
        tally.add_cost(scored.cost_usd, self.worst, at_most)
        place = sum(item.repeat == scored.repeat for item in tally.attempts)
        where = f"repeat {scored.repeat}, question {place}" if self.repeats > 1 else f"question {place}"
        library_runs.say(f"  {where}: {scored.outcome.replace('_', ' ')}")
        # As the Lab: an answer whose cost has a ceiling counts it and the run goes on; one with none stops it.
        if scored.seconds is not None and scored.cost_usd is None and at_most is None:
            return "unpriced_usage"
        if tally.counted >= self.cap:
            return "cost_cap"
        if self.unreached >= MAX_UNREACHED_IN_A_ROW:
            return "unavailable"
        return None

    def stop_for(self, problem):
        if refused_sign_in(problem):
            return "permission"
        if isinstance(problem, quick_check.HostedModelMismatch):
            # Not the configuration priced at start, so not scored; the call was still billed, so count it.
            self.asking = False
            self.tally.add_cost(problem.cost, self.worst)
            return "version_unverified"
        if isinstance(problem, HostedVersionUnverified):
            # The reply, if any, can't be attributed to this version; `asking` keeps its worst case counted.
            return "version_unverified"
        return None

    def retry_after(self, problem):
        # A throttled question is asked again only when no billed call can be repeated (quick_check.busy_wait).
        return quick_check.busy_wait(problem, uses_tools=self.uses_tools)

    def busy(self, problem):
        # A 429 to a target without tools came before anything was billed; with tools it may follow billed calls.
        self.asking = self.uses_tools
        return "busy"

    async def sleep(self, seconds):
        # Nothing is in flight while waiting to retry a throttled question, so a stop now charges no worst case.
        self.asking = False
        await super().sleep(seconds)


async def ask_all(client, args, cases, model, uses_tools, prices, cap, *, clock, seconds_allowed, hosted=False,
                  lab_runtime=False):
    """Ask each case once on the shared loop with the Lab's stop rules. Returns the Tally; Ctrl+C stops it with
    stop reason 'user'."""
    policy = QuickCheckPolicy(client, args, model, uses_tools, prices, cap, clock=clock,
                              seconds_allowed=seconds_allowed, hosted=hosted, lab_runtime=lab_runtime)
    try:
        ended = await runner.run_cases(cases, policy.ask, policy.score, policy=policy, repeats=policy.repeats)
        policy.tally.stop_reason = ended.stop_reason
    except (asyncio.CancelledError, KeyboardInterrupt):
        policy.tally.stop_reason = policy.tally.stop_reason or "user"
    policy.tally.stopped_retries = policy.stopped_retries
    if policy.asking:
        # The run ended during a question that may already have reached the model.
        policy.tally.add_cost(None, policy.worst)
    return policy.tally


def build(args, cases, model, uses_tools, prices, tally, *, run_id, created_at, hosted=False):
    """The validated report, with evidence class and provenance, or None when no question was asked."""
    report = quick_check.report(
        run_id=run_id, label=f"{args.agent}@{args.version}", model=model, cases=cases, attempts=tally.attempts,
        prices=prices, created_at=created_at,
        origin_note="Run from the command line (evaluations/experiments.py quick). It is not one of the committed "
                    "reference reports.",
        dataset_id=f"cli-custom-{run_id}", price_file=library_runs.shown(PRICES_PATH),
        stop_note=STOP_NOTES.get(tally.stop_reason), uses_tools=uses_tools, hosted=hosted, runner=RUNNER,
        stopped_retries=tally.stopped_retries, repeats=repeats_of(args),
        extra_notes=[note for note in (quick_check.cost_at_most_note(
            tally.at_most, tally.unknown_count, model, router_candidates(args, model)),) if note])
    if report is None:
        return None
    result = report["results"][0]
    # The shared core writes null when nothing was measured; this report contract keeps the object with null values.
    if result["pass_rate"] is None:
        result["pass_rate"] = {"mean": None, "min": None, "max": None, "per_repeat": None}
    if result["latency_s"] is None:
        result["latency_s"] = {"p50": None, "p95": None, "first_reply_p50": None}
    report["evidence_class"] = "live_measured"
    # The same provenance as the Lab's, plus the build details only a checkout knows.
    report["provenance"] = er.provenance(RUNNER, models_reported=report["provenance"]["models_reported"])
    er.validate(report)
    return report


def command_quick(args, *, open_client=None, environ, clock=time.perf_counter, now=None):
    check_target(args)
    questions = gather_questions(args)
    prices = datasets.load_json(PRICES_PATH)
    try:
        args.router_models = pricing.parse_router_models(environ.get(pricing.ROUTER_MODELS_ENV))
    except ValueError as problem:
        raise library_runs.Stop(f"{problem}. Nothing was sent.", 2) from None
    if not args.live:
        for line in plan_lines(args, questions, prices):
            library_runs.say(line)
        return 0
    reasons = refusals(args, environ)
    if reasons:
        for reason in reasons:
            library_runs.say(f"Refused: {reason}", error=True)
        return 2
    endpoint = library_runs.validate_endpoint(args.endpoint or environ.get(library_runs.ENV_ENDPOINT))
    cases = quick_check.cases(questions)
    now = now or (lambda: datetime.datetime.now(datetime.timezone.utc))
    run_id = f"quick-check-{now():%Y%m%d%H%M%S}-{secrets.token_hex(3)}"
    output = args.output or RESULTS / f"{run_id}.json"
    if output.exists() and not args.overwrite:
        raise library_runs.Stop(f"{library_runs.shown(output)} already exists. Pass --overwrite to replace it.", 2)
    with (open_client or open_foundry)(endpoint) as client:
        tally, model, uses_tools, hosted = asyncio.run(_live(client, args, cases, prices, clock=clock))
    report = build(args, cases, model, uses_tools, prices, tally, run_id=run_id, created_at=er.now_utc(), hosted=hosted)
    if report is None:
        if tally.attempts:
            library_runs.say(f"No repeat finished, so nothing was scored and no report was written. Spent about "
                             f"${tally.spent:,.4f} at list prices.", error=True)
        if tally.stop_reason:
            library_runs.say(STOP_NOTES[tally.stop_reason], error=True)
        elif not tally.attempts:
            library_runs.say("No questions were asked.", error=True)
        return 1
    er.write_report(report, output, overwrite=args.overwrite)
    result = report["results"][0]
    cost = result["cost_per_100_conversations_usd"]
    # The same attempts the report scores: a repeat cut short is left out of both, but its cost is in the spend.
    scored = quick_check.scored_attempts(tally.attempts, cases, repeats_of(args))
    library_runs.say(f"{quick_check.checked_line(scored)}. Outcomes: "
                     f"{scoring_contract.describe(result['outcome_counts'])}. "
                     + ("Cost unknown." if cost is None else f"${cost:.2f} per 100 conversations."))
    answered = quick_check.answered_by_line(scored)
    if answered:
        library_runs.say(answered)
    first_token = quick_check.first_token_line(scored)
    if first_token:
        library_runs.say(first_token)
    if tally.stop_reason:
        library_runs.say(STOP_NOTES[tally.stop_reason])
    spent = (f"at most {money(tally.at_most)}" if tally.at_most is not None else f"about ${tally.spent:,.4f}")
    library_runs.say(f"Spent {spent} at list prices. Report: {library_runs.shown(output)}")
    return 0 if len(tally.attempts) == len(cases) * repeats_of(args) else 1


def lab_agents():
    """The Foundry names of the Lab's own agents in this checkout, or none when the catalog can't be read."""
    try:
        return {entry["agent"] for entry in json.loads(LAB_AGENTS_PATH.read_text(encoding="utf-8"))
                if isinstance(entry, dict) and isinstance(entry.get("agent"), str)}
    except (OSError, ValueError, TypeError):
        return set()


async def _live(client, args, cases, prices, *, clock):
    try:
        version = await client.version(args.agent, args.version)
        hosted = version["kind"] == "hosted"
        served = await client.routed_version(args.agent) if hosted else None
    except Exception as problem:  # noqa: BLE001 - mapped to plain words, else re-raised
        message = problem_message(problem, args.agent, args.version)
        if message is None:
            raise
        raise library_runs.Stop(message, 2) from None
    if version["kind"] == "unsupported":
        raise library_runs.Stop(
            f"{args.agent}@{args.version} can't be pinned by Quick Check. Choose a Prompt or hosted agent version.", 2)
    if hosted and served != args.version:
        where = "splits its traffic between versions" if served is None else f"sends new sessions to version {served}"
        raise library_runs.Stop(
            f"The {args.agent} endpoint {where}, so Quick Check can't be sure version {args.version} answers. Route all "
            f"traffic to version {args.version} in the Foundry portal and try again. Nothing was sent.", 2)
    if hosted and not version["model"]:
        raise library_runs.Stop(
            f"{args.agent}@{args.version} is a hosted agent that doesn't name its model in "
            f"{quick_check.HOSTED_MODEL_SETTING}, so its cost can't be checked against your cap. Nothing was sent.", 2)
    model = version["model"]
    # A hosted container may call tools the definition doesn't list, so it is budgeted as tool-using, as in the Lab.
    uses_tools = hosted or version["uses_tools"]
    if args.model and model and args.model.lower() != model.lower():
        raise library_runs.Stop(f"{args.agent}@{args.version} uses {model}, not {args.model}. Nothing was sent.", 2)
    repeats = repeats_of(args)
    estimate = worst_case(prices, model, len(cases) * repeats, uses_tools, router_candidates(args, model))
    if estimate["usdAtMost"] is None:
        raise library_runs.Stop(f"{model or 'The version model'} has no list price in "
                                f"{library_runs.shown(PRICES_PATH)}, so the cost cap can't be checked. Nothing was sent.", 2)
    if estimate["usdAtMost"] > args.max_cost_usd:
        raise library_runs.Stop(f"The worst case (about ${estimate['usdAtMost']:.10g}) is over your cap of "
                                f"${args.max_cost_usd:.10g}. Ask fewer questions{' or repeats' if repeats > 1 else ''} or raise the cap. "
                                "Nothing was sent.", 2)
    library_runs.say(f"Quick Check (indicative): {args.agent}@{args.version} ({model}"
                     f"{', hosted, a new pinned session per question' if hosted else ''}), {len(cases)} questions"
                     f"{f' x {repeats} repeats' if repeats > 1 else ''}, at most {money(estimate['usdAtMost'])}. "
                     "Press Ctrl+C to stop.")
    lab_runtime = hosted and quick_check.runs_lab_runtime(args.agent, version, lab_agents(),
                                                          quick_check.lab_runtime_digest())
    try:
        tally = await ask_all(client, args, cases, model, uses_tools, prices, args.max_cost_usd,
                              clock=clock, seconds_allowed=args.timeout, hosted=hosted, lab_runtime=lab_runtime)
    finally:
        aclose = getattr(client, "aclose", None)
        if aclose is not None:
            await aclose()
    return tally, model, uses_tools, hosted


def add_parser(commands):
    import argparse

    quick = commands.add_parser(
        "quick", allow_abbrev=False,
        help="Quick Check one pinned Foundry Prompt or hosted agent version with up to 5 questions (offline plan; --live to ask)")
    questions = QuestionList()
    quick.set_defaults(quick_questions=questions)

    class Add(argparse.Action):
        def __call__(self, parser, namespace, value, option_string=None):
            try:
                getattr(questions, self.dest)(value)
            except library_runs.Stop as stop:
                parser.error(str(stop))

    quick.add_argument("--agent", required=True, help="the Foundry agent name")
    quick.add_argument("--version", help="the agent version to check (required: the report names it)")
    quick.add_argument("--question", dest="question", action=Add, metavar="TEXT", default=argparse.SUPPRESS,
                       help=f"a question to ask; repeat for up to {quick_check.MAX_QUESTIONS}")
    quick.add_argument("--expect", dest="expect", action=Add, metavar="TEXT", default=argparse.SUPPRESS,
                       help="literal text the answer to the previous --question must contain (case-insensitive)")
    quick.add_argument("--questions-file", type=Path, metavar="CSV",
                       help=f"questions from a CSV with question and expected_point columns (see {EXAMPLE_FILE})")
    quick.add_argument("--model", help="the model you expect the version to use: prices the plan, and --live refuses "
                                       "a version that uses another")
    quick.add_argument("--repeats", type=int, default=1, metavar="N",
                       help=f"ask each question N times (1 to {quick_check.MAX_REPEATS}, default 1), each in a new "
                            "conversation; 2 or more measure whether results hold. Cost scales with N")
    quick.add_argument("--live", action="store_true", help="BILLABLE: ask the agent. Without it, only the plan.")
    quick.add_argument("--max-cost-usd", type=float, metavar="DOLLARS",
                       help="required with --live: refuse to start above this worst case, and stop when this much is spent")
    quick.add_argument("--endpoint", help=f"Foundry project URL (default: {library_runs.ENV_ENDPOINT})")
    quick.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS, metavar="SECONDS",
                       help=f"seconds to wait for each answer (default: {DEFAULT_TIMEOUT_SECONDS:g})")
    quick.add_argument("--output", type=Path,
                       help="where to write the report (default: evaluations/results/quick-check/<id>.json)")
    quick.add_argument("--overwrite", action="store_true", help="replace the report file if it exists")
    return quick


