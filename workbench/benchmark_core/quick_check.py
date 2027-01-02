"""Quick Check: up to five questions sent once each to one pinned Foundry agent version.

The one copy of Quick Check's rules. The Lab's Evaluate page (lab_evaluations.py) and the command line
(`evaluations/experiments.py quick`) both build the cases, read each reply, check it and write the report here, so
the same answers give the same outcomes, check rate, notes and limits wherever they were run.

Each answer is checked only for an answer ("Answer present") or for a case-insensitive literal expected point
("Answer contains"). Neither is a check of meaning or correctness. Pure functions: no Azure calls, and the report
holds no question, expected point or reply text. The hosted-session helper at the end takes the caller's SDK calls,
so the Lab (async SDK) and the command line (sync SDK in a thread) verify a hosted version the same way.
"""
from __future__ import annotations

import asyncio
import datetime
import email.utils
import functools
import math
import re
from collections import Counter

import scoring_contract
from benchmark_core import evaluators, pricing
from benchmark_core.results import Attempt, answered, build_result
from request_fields import field_paths
from benchmark_core.targets import BLOCKED_REASON, EMPTY_ANSWER_REASON, INCOMPLETE_REASON, TurnFailed
from foundry_reference import HostedVersionUnverified
from verdict_rules import percentile

CONFIG_ID = scoring_contract.QUICK_CHECK_CONFIG
MAX_QUESTIONS = 5
# Each question can be asked up to this many times, in a new conversation each time, to see whether results hold.
MAX_REPEATS = 5
MAX_QUESTION_CHARACTERS = 1000
# Room for a reasoning model's hidden tokens as well as the answer. The estimate and the cap assume all of it.
OUTPUT_TOKENS = 4096
LIKELY_CALLS_WITH_TOOLS = 2
ANSWER_CONTAINS, ANSWER_PRESENT = "Answer contains", "Answer present"
TITLE = "Quick Check — indicative"
# The hosted-agent setting this repository's publishers use to name the model (agent_publisher.py, hosted-agents).
HOSTED_MODEL_SETTING = "FOUNDRY_MODEL_NAME"
# Version metadata in which this repository's publishers record the digest of the hosted runtime package they
# uploaded: hosted-agents/deployment.py (flagships) and agent_publisher.py (Lab-created agents).
RUNTIME_DIGEST_KEYS = ("source_sha256", "workbench_runtime_hash")
RUNTIME_DIGEST = re.compile(r"[0-9a-f]{64}")
# A service that answers HTTP 429 is asked again at most this many times per question, waiting as it asks within
# these bounds (or BUSY_WAIT_DEFAULT seconds when it doesn't say), before the run stops as busy.
BUSY_RETRIES = 3
BUSY_WAIT_SECONDS = (1.0, 20.0)
BUSY_WAIT_DEFAULT = 5.0
# A reported model name's date suffix (gpt-5-mini-2025-08-07), dropped as experiments_run does.
MODEL_DATE = re.compile(r"-20\d{2}-\d{2}-\d{2}\Z")
# Control and bidirectional-override characters, refused in questions and expected points.
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]")

OUTPUT_LIMIT_REASON = "the reply hit Quick Check's output limit before any answer text was returned"
EXPECTED_POINT_MISSING = "the expected point was not found"
# The only failure codes `check` returns, and their fixed report wording.
PLAIN = {"empty answer": EMPTY_ANSWER_REASON, "expected point not found": EXPECTED_POINT_MISSING}
INCONCLUSIVE_LIMIT = (
    "Inconclusive: {errored} of {attempted} questions got no answer because of a timeout, an incomplete reply or an "
    "unreachable agent. Too few answers are left to read the pass rate as a result, and errors this often can hide "
    "an unreliable agent. Run it again when the agent answers reliably."
)


def _field(value, name):
    getter = getattr(value, "get", None)
    return getter(name) if callable(getter) else getattr(value, name, None)


def describe_version(version, *, with_instructions=False):
    """{version, kind (prompt, hosted or unsupported), model, uses_tools} from an SDK agent version or a dict. With
    `with_instructions`, a prompt version also has its own `instructions` (or None), which only question drafting
    shows to the person."""
    definition = _field(version, "definition")
    model = _field(definition, "model")
    kind = _field(definition, "kind")
    if kind == "hosted" and not model:
        # Only the model name is read; no other hosted setting leaves this function.
        model = _field(_field(definition, "environment_variables"), HOSTED_MODEL_SETTING)
    described = {
        "version": str(_field(version, "version") or ""),
        "kind": kind if kind in ("prompt", "hosted") else "unsupported",
        "model": model if isinstance(model, str) and model else None,
        "uses_tools": bool(_field(definition, "tools")),
    }
    if kind == "prompt" and with_instructions:
        instructions = _field(definition, "instructions")
        described["instructions"] = instructions if isinstance(instructions, str) and instructions.strip() else None
    tool_types = (str(_field(tool, key) or "").lower()
                  for tool in _field(definition, "tools") or () for key in ("type", "kind"))
    if any("agent" in tool_type or tool_type == "a2a" for tool_type in tool_types):
        described["delegates"] = True
    definitions = evaluators.tool_definitions(_field(definition, "tools"))
    if definitions:
        # Names, descriptions and parameter schemas only, for the quality evaluators' Tool Call Accuracy.
        described["tool_definitions"] = definitions
    if kind == "hosted":
        # Only a digest-shaped value of these keys is read; no other metadata leaves this function.
        metadata = _field(version, "metadata")
        digests = [_field(metadata, key) for key in RUNTIME_DIGEST_KEYS] if metadata is not None else []
        described["runtime_digest"] = next(
            (value for value in digests if isinstance(value, str) and RUNTIME_DIGEST.fullmatch(value)), None)
    return described


@functools.cache
def lab_runtime_digest():
    """The digest of the hosted runtime package this Lab or checkout builds (agent_package.runtime_package), or None
    when it can't be built here."""
    try:
        from agent_package import runtime_package

        return runtime_package()[1]
    except Exception:
        return None


def runs_lab_runtime(name, version, lab_agents, digest):
    """Whether a hosted version's reply metadata (`lab_model_calls`) can be trusted: the agent is one the Lab
    publishes and calls itself (`lab_agents`, the names review() calls) and the version records the digest of the
    Lab's own runtime build. Anything else, its reply could write that metadata itself (library_preview.usage_records)."""
    # Assumption: the digest is metadata the publisher writes, not proof of provenance. Only identities with write
    # access to the project can publish a version, and the cost cap guards spend, not against project admins; so
    # trust rests on project write access, the same boundary review() relies on. Anything else keeps the ceiling.
    return (_field(version, "kind") == "hosted" and name in lab_agents and isinstance(digest, str)
            and _field(version, "runtime_digest") == digest)


def cost_at_most(spent, unknown_at_most, unknown, unbounded):
    """The most a run can have cost (its priced spend plus each unknown cost's ceiling, pricing.cost_at_most), or
    None when no cost is unknown or any unknown cost had no ceiling (only a worst-case guess)."""
    return None if not unknown or unbounded else spent + unknown_at_most


def cost_at_most_note(at_most, unknown, deployment, candidates=None):
    """Says a run's cost as "at most", for a run whose unknown costs all had a ceiling (`cost_at_most`)."""
    if at_most is None:
        return None
    noun = "answer" if unknown == 1 else "answers"
    note = (f"Spent at most ${pricing.round_up(at_most, 4):,.4f} at list prices. The exact cost of {unknown} {noun} is unknown because "
            "Foundry didn't report the model behind every call, so each counts at the most its reported tokens can "
            "have cost.")
    return f"{note} {pricing.ceiling_note(candidates)}" if pricing.is_router(deployment) else note


QUESTION_KEYS = frozenset({"question", "expectedPoint"})
# A question is a plain string or an object with these keys.
QUESTION_FIELDS = field_paths(QUESTION_KEYS)


def clean_questions(items):
    """`[{question, expectedPoint}]` trimmed, from questions given as strings or dicts. Raises ValueError with why."""
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_QUESTIONS:
        raise ValueError(f"Give between 1 and {MAX_QUESTIONS} questions.")
    cleaned = []
    for number, item in enumerate(items, 1):
        if isinstance(item, str):
            item = {"question": item}
        if not isinstance(item, dict) or not {"question"} <= set(item) <= QUESTION_KEYS:
            raise ValueError(f"Question {number} must have a question and, optionally, an expected point.")
        question, point = item["question"], item.get("expectedPoint", "")
        if not isinstance(question, str) or not question.strip():
            raise ValueError(f"Question {number} is empty.")
        if not isinstance(point, str):
            raise ValueError(f"Question {number}'s expected point must be text.")
        if CONTROL.search(question) or CONTROL.search(point):
            raise ValueError(f"Question {number} contains control characters.")
        if len(question.strip()) > MAX_QUESTION_CHARACTERS or len(point.strip()) > MAX_QUESTION_CHARACTERS:
            raise ValueError(f"Question {number} or its expected point is longer than "
                             f"{MAX_QUESTION_CHARACTERS} characters.")
        cleaned.append({"question": question.strip(), "expectedPoint": point.strip()})
    return cleaned


def cases(questions):
    """Cases for `[{question, expectedPoint}]`. A case with an expected point checks it; the rest check for an answer."""
    return tuple({"id": f"your-question-{number}",
                  "category": ANSWER_CONTAINS if item["expectedPoint"] else ANSWER_PRESENT,
                  "prompt": item["question"], "expected_point": item["expectedPoint"], "checks": None}
                 for number, item in enumerate(questions, 1))


def estimate(prices, model, turns, uses_tools, *, max_calls_with_tools, candidates=None):
    """Calls and a dollar range for `turns` questions, with None dollars when the model has no list price."""
    return pricing.estimate(prices, model, turns,
                            likely_calls_per_turn=LIKELY_CALLS_WITH_TOOLS if uses_tools else 1,
                            max_calls_per_turn=max_calls_with_tools if uses_tools else 1,
                            output_tokens=OUTPUT_TOKENS, candidates=candidates)


def read_reply(status, text, incomplete_reason):
    """(no_answer, output_limited) for one Responses API reply.

    A reply cut off by the output limit is still checked on the text it returned, and flagged. Any other incomplete
    reply has no answer to check. A status other than completed or incomplete raises TurnFailed("incomplete").
    """
    if status not in ("completed", "incomplete"):
        raise TurnFailed("incomplete")
    output_limited = status == "incomplete" and incomplete_reason == "max_output_tokens"
    if status == "incomplete" and not output_limited:
        return INCOMPLETE_REASON, output_limited
    if not text.strip():
        return (OUTPUT_LIMIT_REASON if output_limited else EMPTY_ANSWER_REASON), output_limited
    return "", output_limited


def check(case, text):
    """(passed, failure codes) for one answer: the literal expected point, or just an answer."""
    if case.get("expected_point"):
        passed = bool(text.strip()) and case["expected_point"].casefold() in text.casefold()
        return passed, [] if passed else ["empty answer" if not text.strip() else "expected point not found"]
    return (True, []) if text.strip() else (False, ["empty answer"])


def summed(records, key):
    """Total of one token count across a question's calls, or None when any call lacks it."""
    if not records or not all(isinstance(record.get(key), int) for record in records):
        return None
    return sum(record[key] for record in records)


def answering_model(usage):
    """The model that wrote the answer: the last call's reported model without its date suffix, or None.

    A router's own name is not an answer model, so a reply that names only the router counts as not reported.
    Only the model name is read.
    """
    names = [MODEL_DATE.sub("", record["reported_model"].strip()) for record in usage
             if isinstance(record.get("reported_model"), str) and record["reported_model"].strip()
             and not pricing.is_router(record["reported_model"].strip())]
    return names[-1] if names else None


def judged(case, text, *, no_answer, output_limited, seconds, usage, cost, first_reply_seconds=None, retries=0,
           repeat=1):
    """The attempt for a question that got a reply. `first_reply_seconds` is set only for a streamed reply."""
    if no_answer:
        passed, reason = False, no_answer
        outcome = scoring_contract.ERROR_INCOMPLETE if no_answer == INCOMPLETE_REASON else scoring_contract.UNANSWERED
    else:
        passed, failures = check(case, text)
        reason = "" if passed else "; ".join(dict.fromkeys(PLAIN[code] for code in failures))
        outcome = scoring_contract.PASSED if passed else scoring_contract.FAILED_CHECK
    return Attempt(case_id=case["id"], category=case["category"], repeat=repeat, passed=passed,
                   failures=(reason,) if reason else (), seconds=seconds, first_reply_seconds=first_reply_seconds,
                   retries=retries, input_tokens=summed(usage, "input_tokens"),
                   output_tokens=summed(usage, "output_tokens"), cost_usd=cost, outcome=outcome,
                   output_limited=output_limited, routed_model=answering_model(usage))


def failed(case, failure, *, retries=0, repeat=1):
    """The attempt for a question that raised, from benchmark_core.targets.classify_failure."""
    blocked = failure.outcome == scoring_contract.BLOCKED
    return Attempt(case_id=case["id"], category=case["category"], repeat=repeat, passed=False,
                   failures=(BLOCKED_REASON if blocked else failure.reason,), blocked=blocked, outcome=failure.outcome,
                   retries=retries)


def answered_by(attempts):
    """(replies, {model: replies it wrote}, replies with no model reported). A reply is an attempt that came back."""
    replies = [attempt for attempt in attempts if attempt.seconds is not None]
    models = Counter(attempt.routed_model for attempt in replies if attempt.routed_model)
    return len(replies), dict(sorted(models.items())), len(replies) - sum(models.values())


def answered_by_line(attempts):
    """"Answered by: gpt-5-mini (2 of 3), not reported (1 of 3)", or None when no reply came back."""
    replies, models, missing = answered_by(attempts)
    if not replies:
        return None
    parts = [f"{model} ({count} of {replies})" for model, count in sorted(models.items(), key=lambda item: -item[1])]
    if missing:
        parts.append(f"not reported ({missing} of {replies})")
    return "Answered by: " + ", ".join(parts) + "."


def first_token_line(attempts):
    """"Time to first token: 0.5 s typical (2 of 4 replies streamed)", or None when no reply came back.

    Only a streamed reply has a time to first token. The others are named as not measured, never counted as 0.
    """
    replies = [attempt for attempt in attempts if attempt.seconds is not None]
    if not replies:
        return None
    timed = sorted(attempt.first_reply_seconds for attempt in replies if attempt.first_reply_seconds is not None)
    if not timed:
        return "Time to first token: not measured (no reply was streamed)."
    typical = percentile(timed, 50)
    return (f"Time to first token: {typical:.1f} s typical ({len(timed)} of {len(replies)} replies streamed"
            + ("; the rest were not measured)." if len(timed) < len(replies) else ")."))


def models_reported(attempts):
    """`provenance.models_reported` for a Quick Check: the models that wrote its answers, or None when none named one."""
    _, models, _ = answered_by(attempts)
    return {CONFIG_ID: sorted(models)} if models else None


def provenance(attempts, runner):
    """The report's provenance: who ran it and which models answered. Build details the caller can't know stay None."""
    return {"built_with_commit": None, "built_with_dirty_tree": None, "model_revision": None,
            "models_reported": models_reported(attempts), "runner": runner}


def checked_line(attempts):
    """"P of C checked": passes over answers that were checked. Blocked and errored questions are not in C."""
    checked = sum(answered(attempt) for attempt in attempts)
    passed = sum(attempt.passed for attempt in attempts)
    return f"{passed} of {checked} checked" if checked else "No answers checked"


def complete_repeats(attempts, case_ids, repeats=1):
    """(the attempts to score, the attempts of a repeat cut short, which are left out of the scores).

    With one repeat, every question asked is scored. With more, a run asks every planned question (`case_ids`) once
    per repeat, in order, and only a repeat that asked all of them is scored, so each question counts the same number
    of times, which the pass rate and case agreement need. When no repeat finished, nothing is scored; the spend of
    the attempts left out still counts.
    """
    attempts = list(attempts)
    if repeats <= 1:
        return attempts, []
    planned = set(case_ids)
    asked = {}
    for attempt in attempts:
        asked.setdefault(attempt.repeat, set()).add(attempt.case_id)
    whole = {repeat for repeat, ids in asked.items() if ids == planned}
    return ([attempt for attempt in attempts if attempt.repeat in whole],
            [attempt for attempt in attempts if attempt.repeat not in whole])


def scored_attempts(attempts, cases, repeats=1):
    """The attempts a report scores (complete_repeats), for summaries that must agree with the report's counts."""
    return complete_repeats(attempts, [case["id"] for case in cases], repeats)[0]


def report(*, run_id, label, model, cases, attempts, prices, created_at, origin_note, dataset_id, price_file,
           stop_note=None, uses_tools=False, hosted=False, tools=(), extra_notes=(), runner=None,
           dataset_fingerprint=None, stopped_retries=0, repeats=1):
    """The experiment-report-format report for the questions asked so far, or None when none were.

    `cases` are every case the run meant to ask (with their expected points, which are only counted here). The
    provenance names `runner` and the models that wrote the answers (never any text). The caller adds evidence_class
    if its contract needs it, may add build details to provenance, and validates the result.
    `dataset_fingerprint` names the exact question set when it is a saved suite version; None for one-off questions.
    `stopped_retries` are retries sent for the question the run stopped on (runner.LoopResult.stopped_retries).
    `repeats` is how many times the run meant to ask each question. A last repeat cut short is left out of the scores
    and named in the notes (complete_repeats); when no repeat finished there is nothing to score, so this is None.
    """
    attempts, cut_short = complete_repeats(attempts, [case["id"] for case in cases], repeats)
    if not attempts:
        return None
    attempted = len(attempts)
    finished = len({attempt.repeat for attempt in attempts})
    # With repeats, a count is of attempts (a question asked once), not of questions.
    noun = "questions" if finished == 1 else "attempts"
    # router_picks: which model wrote each answer, when the target is a model router.
    result, _ = build_result(CONFIG_ID, attempts, routed=pricing.is_router(model),
                             scoring_mode=scoring_contract.QUICK_CHECK_MODE, stopped_retries=stopped_retries)
    counts = result["outcome_counts"]
    excluded = scoring_contract.NOT_CHECKED
    scored = scoring_contract.scored(counts, excluded)
    errored = scoring_contract.errored(counts)
    blocked = counts[scoring_contract.BLOCKED]
    checked = [attempt for attempt in attempts if answered(attempt)]
    asked = result["case_count"]
    if repeats <= 1:
        notes = [origin_note, f"{asked} of {len(cases)} questions were asked, one conversation each, one time."]
    else:
        notes = [origin_note, f"{asked} of {len(cases)} questions were asked {finished} of {repeats} planned times "
                              "each, in a new conversation every time."]
    if stop_note:
        notes.append(stop_note)
    if cut_short:
        one = len(cut_short) == 1
        notes.append(f"Repeat {cut_short[0].repeat} stopped after {len(cut_short)} of {asked} questions. "
                     f"{'That answer is' if one else 'Those answers are'} left out of the scores so every question "
                     f"counts the same number of times, but {'its' if one else 'their'} cost is in the run's spend.")
    notes.extend(extra_notes)
    answered_line = answered_by_line(attempts)
    if answered_line:
        notes.append(answered_line)
    first_token = first_token_line(attempts)
    if first_token:
        notes.append(first_token)
    notes.append(f"{TITLE}: live run against {label}. This is not a simulation, a benchmark, or a release decision.")
    if blocked:
        notes.append(f"{blocked} of {attempted} {noun} were blocked by the platform content filter, so the agent "
                     "did not answer them. They are not included in the check rate.")
    limits = [
        "These questions are checked only for an answer: the agent replied. Nothing here checks that the answer is "
        "correct.",
        "Speed is the time the agent took to answer. It does not include the time to open the page.",
        "Cost is at list prices and ignores any discount. It counts tokens only.",
        f"{scored} scored {'conversation is' if scored == 1 else 'conversations is'} a small sample, "
        "so a few answers can move the pass rate a lot.",
    ]
    if uses_tools:
        limits.append("Agent-managed tools may have their own costs. Those are not included in this estimate.")
    if hosted:
        limits.append("Each question ran in a new session pinned to this hosted version. Container compute and model "
                      "calls the agent didn't report are not included in cost.")
    if any(attempt.output_limited for attempt in attempts):
        limits.append("Replies that hit Quick Check's output limit are checked only on the text returned. "
                      "If no text was returned, there is no answer to check.")
    expects = {case["id"]: bool(case.get("expected_point")) for case in cases}
    points = sum(expects.get(attempt.case_id, False) for attempt in checked)
    notes.append(f"Checks used: answer contains (literal text): {points}; answer present: {len(checked) - points}.")
    if points:
        limits[0] = ("Expected points use case-insensitive literal text matches, not a check of meaning or "
                     "correctness. Questions without an expected point are checked only for an answer.")
    if len(checked) < attempted:
        notes.append(f"{attempted - len(checked)} {noun} had no answer to check.")
    notes.append(f"Outcomes: {scoring_contract.describe(counts)}.")
    if not checked:
        limits[0] = "No answers were available to check."
    if result["cost_per_100_conversations_usd"] is None:
        limits.append("The cost could not be worked out for every answer, so cost per 100 conversations is not shown.")
    if scoring_contract.inconclusive(counts, excluded):
        # First, because it changes how everything after it reads.
        limits.insert(0, INCONCLUSIVE_LIMIT.format(errored=errored, attempted=attempted))
    return {
        "schema_version": 1,
        "experiment_id": run_id,
        "title": f"{label}: {TITLE}",
        "created_at": created_at,
        "mode": "live",
        "notes": notes,
        "dataset": {"id": dataset_id, "fingerprint": dataset_fingerprint, "case_count": asked,
                    "categories": dict(Counter(attempt.category for attempt in attempts if attempt.repeat == 1)),
                    # What the run meant to ask, so Trends can tell a finished run from one stopped early (#946).
                    "planned_case_count": len(cases), "planned_repeats": max(1, repeats)},
        "baseline_config_id": CONFIG_ID,
        "configs": [{
            "id": CONFIG_ID, "label": label, "agent": label, "model": model or "unknown", "router": None,
            "reasoning_effort": None, "instructions_version": None, "tools": list(tools), "snapshots": None,
            "idle_timeout_minutes": None,
        }],
        "results": [result],
        "comparisons": [],
        "limits": limits,
        "provenance": provenance(attempts, runner),
        "price_table": {key: prices.get(key) for key in ("retrieved_on", "currency", "unit", "region", "deployment_type")}
        | {"file": price_file},
    }


# Hosted agents. A hosted endpoint routes new sessions by its version rules, so a hosted version is asked only through
# a session pinned to it, and only an answer that names that session counts.
HOSTED_READY_STATES = frozenset({"active", "idle"})
SESSION_POLL_SECONDS = 0.5
# Stream hosted replies, so they are timed to their first token (#949). Off until a live check confirms that a
# streamed reply's final Response still names its session (`agent_session_id`); until then hosted replies aren't
# streamed and their time to first token is not measured. Either way a reply that doesn't name its session is never
# scored (pinned_session_reply), so turning this on can only cost answers, never attribute one to the wrong version.
HOSTED_STREAMING = False


class HostedModelMismatch(Exception):
    """A hosted reply reported a different model than the one priced at start. Carries its list-price cost, if any."""

    def __init__(self, cost):
        super().__init__("version_unverified")
        self.cost = cost


def routed_agent_version(record):
    """Return the agent version that new sessions run on, or None when the endpoint splits traffic."""
    rules = _field(_field(_field(record, "agent_endpoint"), "version_selector"), "version_selection_rules")
    if rules:
        version = _field(rules[0], "agent_version") if len(rules) == 1 else None
    else:
        version = _field(_field(_field(record, "versions"), "latest"), "version")
    return str(version) if version else None


def _seconds(value, scale, now=None):
    """A header's wait in seconds: a number in `scale` units, or (for Retry-After) an HTTP date. None when unreadable."""
    try:
        seconds = float(value) / scale
    except (TypeError, ValueError):
        seconds = _until(value, now) if scale == 1.0 else None
    return seconds if seconds is not None and math.isfinite(seconds) and seconds >= 0 else None


def _until(value, now):
    """Seconds from `now` (UTC) until an HTTP-date Retry-After, 0 when it has passed, or None when it isn't a date."""
    if not isinstance(value, str):
        return None
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return max((when - now).total_seconds(), 0.0)


def busy_wait(problem, *, uses_tools, now=None):
    """Seconds to wait before asking a question again after an HTTP 429, or None when it must not be asked again.

    The wait honors the service's retry-after-ms or Retry-After header (seconds or an HTTP date, timed from `now`
    in UTC) within BUSY_WAIT_SECONDS. A question to an agent
    that uses tools isn't asked again: its 429 may follow model calls already billed in the same reply, which a retry
    would pay for twice and the cost cap's one reservation per question doesn't cover. Only the header is read.
    """
    if getattr(problem, "status_code", None) != 429 or uses_tools:
        return None
    headers = getattr(getattr(problem, "response", None), "headers", None) or {}
    hint = None
    for name, scale in (("retry-after-ms", 1000.0), ("retry-after", 1.0)):
        hint = _seconds(headers.get(name), scale, now)
        if hint is not None:
            break
    low, high = BUSY_WAIT_SECONDS
    return BUSY_WAIT_DEFAULT if hint is None else min(max(hint, low), high)


def usage_list(usage):
    """A reply's usage records as a list: one record, or one per model when a hosted reply carries its runtime's
    per-call breakdown (library_preview.usage_records)."""
    return list(usage) if isinstance(usage, (list, tuple)) else [usage]


def check_hosted_model(prices, configured, usage):
    """Raise HostedModelMismatch when a hosted reply names a model other than `configured` (case and date aside).

    `usage` is one usage record or a list of them; each is checked.

    A reply that names no model passes here: its cost is unknown, so the run's unpriced-usage stop applies instead.
    When `configured` is a model router, the model it picked is the answering model, not a mismatch: the reply is
    priced as that model plus the router fee, and recorded as its pick, as for a Prompt agent behind a router. A reply
    that names only the router counts as not reported and is unpriced.
    """
    records = usage_list(usage)
    for record in records:
        reported = record.get("reported_model")
        if not isinstance(reported, str) or not reported or pricing.is_router(configured):
            continue
        if MODEL_DATE.sub("", reported.lower()) != MODEL_DATE.sub("", str(configured or "").lower()):
            raise HostedModelMismatch(pricing.conversation_cost(prices, None, records, require_reported_model=True))


def _session_id(session):
    session_id = _field(session, "agent_session_id")
    return session_id if isinstance(session_id, str) and session_id else None


async def _through_cancels(future):
    """Wait until `future` is done even if this task is cancelled meanwhile; returns the first cancel, or None.

    Cleanup must outlast a stop: `asyncio.run` cancels every task again at shutdown, and a further Ctrl+C cancels
    once more, so a single shielded wait would give up while the call is still running. The wait is bounded by the
    call itself, and the caller re-raises the cancel once its cleanup is done.
    """
    cancelled = None
    while not future.done():
        try:
            await asyncio.shield(future)
        except asyncio.CancelledError as error:
            cancelled = cancelled or error
        except Exception:  # noqa: BLE001 - the caller reads the outcome from `future`
            break
    return cancelled


async def _interrupted_session_id(creating):
    """(the id of the session an interrupted `create()` goes on to make, or None; the cancel to re-raise, or None).

    Cancelling the wait doesn't stop the call itself (a thread, or a request already sent), so its session may still
    be made; this waits for it through further cancels so it can be deleted.
    """
    cancelled = await _through_cancels(creating)
    if creating.cancelled() or creating.exception() is not None:
        return None, cancelled  # Nothing was made, or `creating` itself was cancelled and its result is lost.
    return _session_id(creating.result()), cancelled


async def pinned_session_reply(version, *, create, refresh, respond, delete, poll_seconds=SESSION_POLL_SECONDS):
    """The reply to one question asked in a new session pinned to a hosted `version`; the session is always deleted.

    `create()` makes the pinned session, `refresh(session_id)` reads it again, `respond(session_id)` asks the question
    in it and returns (the final Response, seconds to first token or None), and `delete(session_id)` removes a
    session (best effort, never raising); all are awaitable. Returns what `respond` returned. Raises
    HostedVersionUnverified when the session isn't pinned to `version` or the reply doesn't name this session, so an
    answer is never attributed to a version that may not have produced it. A session the reply names instead is
    deleted too, and so is a session whose creation was interrupted by a timeout or a stop, so nothing is left
    allocated.
    """
    creating = asyncio.ensure_future(create())
    session_id = foreign = None
    try:
        session = await asyncio.shield(creating)
        session_id = _session_id(session)
        if session_id is None:
            raise HostedVersionUnverified()
        while _field(session, "status") not in HOSTED_READY_STATES:
            if _field(session, "status") != "creating":
                raise HostedVersionUnverified()
            await asyncio.sleep(poll_seconds)
            session = await refresh(session_id)
        if str(_field(_field(session, "version_indicator"), "agent_version")) != version:
            raise HostedVersionUnverified()
        response, first_token_seconds = await respond(session_id)
        answered_in = (getattr(response, "model_extra", None) or {}).get("agent_session_id")
        if answered_in != session_id:
            if isinstance(answered_in, str) and answered_in:
                foreign = answered_in
            raise HostedVersionUnverified()
        return response, first_token_seconds
    finally:
        interrupted = None
        if session_id is None:
            session_id, interrupted = await _interrupted_session_id(creating)
        for stale in dict.fromkeys(item for item in (session_id, foreign) if isinstance(item, str) and item):
            cancelled = await _through_cancels(asyncio.ensure_future(delete(stale)))
            interrupted = interrupted or cancelled
        if interrupted is not None:
            raise interrupted
