"""Foundry's built-in quality evaluators, shared by the Lab and the experiment runner.

The evaluators are advisory: they add quality columns to a result and never set pass/fail or a verdict.

- `CATALOG`: Intent Resolution, Task Adherence, Relevance and Coherence read the conversation. Groundedness also
  needs the context the answer was built from (tool results), and Tool Call Accuracy needs the agent's tool calls
  and the definitions of its tools. An answer without that evidence is never sent to that evaluator, and an
  evaluator no answer had evidence for is `unavailable`, never 0.
- `row`: one answer as an evaluation item: the question, the reply with any tool calls, and the evidence found.
  Rows are kept small (MAX_ROW_BYTES) so the cost estimate is an upper bound.
- `score`: runs the evaluators in the Foundry project (one evaluation per evidence group, so an answer is billed
  only by evaluators that can read it) and returns the scores and the judge's reported usage.
- `rollup`: one result's `evaluator_scores`, with each evaluator's status, source and judge deployment.
- `call_at_most`, `usage_cost`: the judge's spend, priced with `pricing` like every other model call.

Nothing here logs or saves text. Foundry keeps the inline evaluation items with the evaluation in the project.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import statistics
import time
from dataclasses import dataclass, field

from benchmark_core import pricing

log = logging.getLogger("uvicorn.error")

SCALE = "1-5"
BINARY_SCALE = "pass/fail"
MEASURED, INCOMPLETE, UNAVAILABLE = "measured", "incomplete", "unavailable"
CONVERSATION, CONTEXT, TOOL_CALLS = "conversation", "context", "tool_calls"
# One judge call at its largest: the evaluator's own prompt plus one row of at most MAX_ROW_BYTES (a token is at
# least one UTF-8 byte), and the judge's reasoning and score.
PROMPT_TOKENS = 3_000
MAX_ROW_BYTES = 12_000
MAX_CONTEXT_BYTES = 6_000
MAX_TOOL_RESULT_BYTES = 1_500
INPUT_TOKENS = PROMPT_TOKENS + MAX_ROW_BYTES
OUTPUT_TOKENS = 2_000
TIMEOUT_SECONDS = 600
POLL_SECONDS = 5
MAX_ROWS = 200
# How long giving up on a Foundry run may wait for Foundry to take the request to cancel it.
CANCEL_SECONDS = 5


@dataclass(frozen=True)
class Evaluator:
    """One Foundry built-in evaluator. `needs` is the evidence an answer must have to be sent to it."""
    key: str
    label: str
    service_name: str
    scale: str
    needs: str = CONVERSATION

    def unavailable_reason(self, captured=frozenset({CONVERSATION})):
        """Why this evaluator can't run when only `captured` kinds of evidence are collected, or None."""
        if self.needs in captured:
            return None
        return MISSING[self.needs]


MISSING = {
    CONTEXT: "needs the context the answer was built from (tool results), and none was captured",
    TOOL_CALLS: "needs the agent's tool calls and its tool definitions, and none were captured",
    CONVERSATION: "needs an answer to read, and there was none",
}

CATALOG = {evaluator.key: evaluator for evaluator in (
    Evaluator("intent_resolution", "Intent Resolution", "builtin.intent_resolution", SCALE),
    Evaluator("task_adherence", "Task Adherence", "builtin.task_adherence", BINARY_SCALE),
    Evaluator("relevance", "Relevance", "builtin.relevance", SCALE),
    Evaluator("coherence", "Coherence", "builtin.coherence", SCALE),
    Evaluator("groundedness", "Groundedness", "builtin.groundedness", SCALE, needs=CONTEXT),
    Evaluator("tool_call_accuracy", "Tool Call Accuracy", "builtin.tool_call_accuracy", SCALE, needs=TOOL_CALLS),
)}


def possible(uses_tools):
    """The evaluators that could find evidence for an agent: context and tool calls come only from tools."""
    return [evaluator for evaluator in CATALOG.values() if uses_tools or evaluator.needs == CONVERSATION]


# Evidence ---------------------------------------------------------------------------------------------------------

TOOL_ITEM_TYPES = frozenset({"function_call", "function_call_output", "custom_tool_call", "custom_tool_call_output",
                             "mcp_call", "file_search_call"})
ITEM_KEYS = ("type", "call_id", "id", "name", "arguments", "input", "output", "results", "error", "server_label")


def _plain(value):
    if hasattr(value, "model_dump"):
        try:
            return value.model_dump(mode="json")
        except TypeError:
            return value.model_dump()
    return value


def tool_items(output):
    """Only the tool-call items of a Responses API output, as plain dicts. Used for evaluators, kept in memory."""
    found = []
    for item in output or ():
        item = _plain(item)
        if isinstance(item, dict) and item.get("type") in TOOL_ITEM_TYPES:
            found.append({key: _plain(item[key]) for key in ITEM_KEYS if item.get(key) is not None})
    return found


def tool_definitions(tools):
    """Evaluator tool definitions from an agent's tool list (Responses tool objects or Lab tool specs)."""
    definitions = []
    for tool in tools or ():
        tool = _plain(tool)
        if not isinstance(tool, dict):
            continue
        kind = tool.get("type") or "function"
        if kind == "function" and isinstance(tool.get("name"), str):
            definitions.append({"type": "function", "name": tool["name"],
                                "description": tool.get("description") or "",
                                "parameters": tool.get("parameters") or {"type": "object", "properties": {}}})
        elif isinstance(kind, str) and kind != "function":
            definitions.append({"type": kind})
    return definitions


def _json_or_text(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _clip(text, limit):
    data = text.encode("utf-8")
    return text if len(data) <= limit else data[:limit].decode("utf-8", "ignore") + " [cut]"


def _text_of(value):
    value = _json_or_text(value)
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = [part.get("text") for part in value if isinstance(part, dict) and isinstance(part.get("text"), str)]
        if parts:
            return "".join(parts)
    return json.dumps(value, ensure_ascii=False, default=str)


def _results_text(item):
    if item.get("type") == "file_search_call":
        return "\n".join(result.get("text") for result in item.get("results") or ()
                         if isinstance(result, dict) and isinstance(result.get("text"), str))
    return _text_of(item.get("output")) if item.get("output") is not None else ""


def to_messages(items):
    """Tool-call items as the agent messages the evaluators read: each call, then its clipped result."""
    messages = []
    for item in items:
        kind = item.get("type")
        if kind in ("function_call", "custom_tool_call", "mcp_call"):
            arguments = _json_or_text(item.get("arguments") if "arguments" in item else item.get("input"))
            messages.append({"role": "assistant", "content": [{
                "type": "tool_call", "tool_call_id": item.get("call_id") or item.get("id"), "name": item.get("name"),
                "arguments": arguments if isinstance(arguments, dict) else {"raw": arguments}}]})
        if kind in ("function_call_output", "custom_tool_call_output", "mcp_call") and item.get("output") is not None:
            messages.append({"role": "tool", "tool_call_id": item.get("call_id") or item.get("id"), "content": [{
                "type": "tool_result",
                "tool_result": {"output": _clip(_text_of(item.get("output")), MAX_TOOL_RESULT_BYTES)}}]})
    return messages


def _size(value):
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


@dataclass
class Row:
    """One answer to evaluate. `item` is sent to Foundry; `has` names the evidence it carries."""
    row_id: str
    item: dict
    has: frozenset = field(default_factory=frozenset)


def row(row_id, prompt, text, *, items=(), definitions=None, instructions=None):
    """The evaluation row for one answer, or None when its question and answer alone are too long to judge within
    the estimate. Context and tool results are clipped to fit; evidence that doesn't fit is left out."""
    if not isinstance(text, str) or not text.strip() or not isinstance(prompt, str):
        return None
    query = [{"role": "user", "content": prompt}]
    if isinstance(instructions, str) and instructions.strip():
        query.insert(0, {"role": "system", "content": _clip(instructions.strip(), MAX_CONTEXT_BYTES // 2)})
    final = {"role": "assistant", "content": [{"type": "text", "text": text}]}
    item = {"case_id": row_id, "query": query, "response": [final]}
    if _size(item) > MAX_ROW_BYTES:
        query = query[-1:]
        item = {"case_id": row_id, "query": query, "response": [final]}
        if _size(item) > MAX_ROW_BYTES:
            return None
    has = {CONVERSATION}
    items = list(items or ())
    calls = to_messages(items)
    defined = {entry.get("name") for entry in definitions or () if entry.get("name")}
    called = {item.get("name") for item in items if item.get("type") in ("function_call", "custom_tool_call", "mcp_call")}
    # Tool Call Accuracy needs a definition for every tool called, or it would judge calls it can't see the tool for.
    if calls and called and called <= defined:
        candidate = {**item, "response": [*calls, final], "tool_definitions": list(definitions)}
        if _size(candidate) <= MAX_ROW_BYTES:
            item = candidate
            has.add(TOOL_CALLS)
    context = "\n\n".join(text for text in (_results_text(entry) for entry in items
                                             if entry.get("type") in ("function_call_output", "custom_tool_call_output",
                                                                      "mcp_call", "file_search_call"))
                          if text and text.strip())
    if context:
        room = min(MAX_CONTEXT_BYTES, MAX_ROW_BYTES - _size(item) - 64)
        if room > 200:
            item = {**item, "context": _clip(context, room)}
            has.add(CONTEXT)
    return Row(row_id, item, frozenset(has))


def groups(rows, evaluators):
    """(evaluators, rows) per evidence kind, leaving out evaluators with no row to read."""
    found = []
    for need in (CONVERSATION, CONTEXT, TOOL_CALLS):
        chosen = [evaluator for evaluator in evaluators if evaluator.needs == need]
        eligible = [entry for entry in rows if need in entry.has]
        if chosen and eligible:
            found.append((need, chosen, eligible))
    return found


# Cost -------------------------------------------------------------------------------------------------------------

def call_at_most(prices, judge_model):
    """The most one judge call on one row can cost at list prices, or None when the judge has no price."""
    return pricing.call_cost(prices, judge_model, INPUT_TOKENS, 0, OUTPUT_TOKENS)


def answer_at_most(prices, judge_model, evaluators):
    """The most all `evaluators` can cost for one answer, or None when the judge has no price."""
    each = call_at_most(prices, judge_model)
    return None if each is None else each * len(evaluators)


def rows_at_most(prices, judge_model, rows, evaluators):
    """The most scoring `rows` can cost: one call per row per evaluator that can read it."""
    each = call_at_most(prices, judge_model)
    if each is None:
        return None
    return sum(each * len(chosen) * len(eligible) for _, chosen, eligible in groups(rows, evaluators))


def usage_cost(prices, judge_model, usage):
    """The judge's reported usage (Foundry's per_model_usage) at list prices, or None when it can't be priced."""
    if not usage:
        return None
    total = 0.0
    for entry in usage:
        prompt, completion, cached = (entry.get(key) for key in ("prompt_tokens", "completion_tokens", "cached_tokens"))
        cached = 0 if cached is None else cached
        if not all(type(number) is int and number >= 0 for number in (prompt, completion, cached)) or cached > prompt:
            return None
        cost = pricing.call_cost(prices, judge_model, prompt, cached, completion)
        if cost is None:
            return None
        total += cost
    return total


# Foundry ----------------------------------------------------------------------------------------------------------

MESSAGES = {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "object"}}]}
ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "case_id": {"type": "string"},
        "query": MESSAGES,
        "response": MESSAGES,
        "context": {"type": "string"},
        "tool_definitions": {"type": "array", "items": {"type": "object"}},
    },
    "required": ["case_id", "query", "response"],
}
MAPPINGS = {
    CONVERSATION: {"query": "{{item.query}}", "response": "{{item.response}}"},
    CONTEXT: {"query": "{{item.query}}", "response": "{{item.response}}", "context": "{{item.context}}"},
    TOOL_CALLS: {"query": "{{item.query}}", "response": "{{item.response}}",
                 "tool_definitions": "{{item.tool_definitions}}"},
}


def criteria(evaluators, judge):
    """Foundry testing criteria for `evaluators` judged by the `judge` deployment."""
    return [{"type": "azure_ai_evaluator", "name": evaluator.key, "evaluator_name": evaluator.service_name,
             "initialization_parameters": {"deployment_name": judge}, "data_mapping": dict(MAPPINGS[evaluator.needs])}
            for evaluator in evaluators]


def _dump(value):
    value = _plain(value)
    return dict(value) if isinstance(value, dict) else {}


def _norm(text):
    return re.sub(r"[^a-z]", "", str(text).lower())


def read_results(items, evaluators):
    """{row id: {evaluator key: {passed, score, status, reason, threshold}}} from a run's output items."""
    by_name = {_norm(e.key): e.key for e in evaluators}
    found = {}
    for item in items:
        source = getattr(item, "datasource_item", None)
        if source is None and isinstance(item, dict):
            source = item.get("datasource_item")
        source = _plain(source) or {}
        row_id = source.get("case_id") if isinstance(source, dict) else None
        entry = found.setdefault(row_id, {})
        results = getattr(item, "results", None)
        if results is None and isinstance(item, dict):
            results = item.get("results")
        for result in results or ():
            data = _dump(result)
            key = by_name.get(_norm(data.get("name"))) or by_name.get(_norm(data.get("metric")))
            if key is not None:
                entry[key] = {name: data.get(name) for name in ("passed", "score", "status", "reason", "threshold")}
    return found


def score_of(result, evaluator):
    """One evaluator's score for one answer, or None when Foundry errored or returned something off its scale.
    A pass/fail evaluator scores 1 for pass and 0 for fail, so its mean is the share that passed."""
    if result is None or str(result.get("status") or "completed").lower() not in {"completed", "succeeded"}:
        return None
    if evaluator.scale == BINARY_SCALE:
        passed = result.get("passed")
        return float(passed) if isinstance(passed, bool) else None
    score = result.get("score")
    return score if type(score) in (int, float) and 1 <= score <= 5 else None


class EvaluationFailed(Exception):
    """A Foundry evaluation that ended without results. `code` is a fixed phrase, never the service's text."""

    def __init__(self, code, status=None):
        super().__init__(code)
        self.code, self.status = code, status


@dataclass
class Scored:
    """What `score` got back: scores per row and evaluator, the judge's usage, and the runs it made."""
    scores: dict = field(default_factory=dict)
    usage: list = field(default_factory=list)
    # A group with no usage report (failed, or Foundry didn't say): its cost is unknown.
    unreported: list = field(default_factory=list)
    runs: list = field(default_factory=list)
    failed: dict = field(default_factory=dict)


def failure_code(problem):
    """A fixed phrase for why an evaluation failed, from the HTTP status or exception type, never its message."""
    if isinstance(problem, EvaluationFailed):
        return problem.code
    status = getattr(problem, "status_code", None)
    if status in (401, 403, 424):
        return "permission"
    if status == 429:
        return "busy"
    if isinstance(problem, TimeoutError):
        return "timeout"
    return "error"


_canceling = set()


async def _cancel_run(client, eval_id, creating):
    """Ask Foundry to stop a run nobody will read, so the judge stops spending. Best effort: it takes at most
    CANCEL_SECONDS and never raises a problem of its own. A Stop while it waits is passed on, and the request goes on
    in the background. `creating` is the request that made the run: a Stop can come before its id is known."""
    async def ask():
        try:
            async with asyncio.timeout(CANCEL_SECONDS):
                run = await creating
                await client.evals.runs.cancel(run.id, eval_id=eval_id, timeout=CANCEL_SECONDS)
        except Exception as problem:  # noqa: BLE001 - the caller's own reason for giving up is the one to report
            log.warning("A Foundry evaluation run could not be canceled (%s); it may still finish.",
                        type(problem).__name__)

    task = asyncio.create_task(ask())
    _canceling.add(task)
    task.add_done_callback(_canceling.discard)
    # Its own limit: the request can be slow to give up when `ask` runs out of time. `wait` never cancels the task.
    await asyncio.wait({task}, timeout=CANCEL_SECONDS)


async def _run_group(client, *, name, judge, chosen, eligible, metadata, clock, sleep, wait_seconds, poll):
    evaluation = await client.evals.create(
        name=name, metadata=metadata,
        data_source_config={"type": "custom", "item_schema": ITEM_SCHEMA, "include_sample_schema": False},
        testing_criteria=criteria(chosen, judge))
    creating = asyncio.ensure_future(client.evals.runs.create(
        eval_id=evaluation.id, name=name, metadata=metadata,
        data_source={"type": "jsonl", "source": {"type": "file_content",
                                                 "content": [{"item": row.item} for row in eligible]}}))
    ended = False
    try:
        run = await asyncio.shield(creating)
        deadline = clock() + wait_seconds
        while True:
            run = await client.evals.runs.retrieve(eval_id=evaluation.id, run_id=run.id)
            ended = run.status not in ("queued", "in_progress")
            if run.status == "completed":
                break
            if ended:
                raise EvaluationFailed("ended", None)
            if clock() + poll > deadline:
                raise EvaluationFailed("timeout")
            await sleep(poll)
    except (asyncio.CancelledError, Exception):
        if not ended:
            await _cancel_run(client, evaluation.id, creating)
        raise
    usage = [_dump(entry) for entry in getattr(run, "per_model_usage", None) or ()]
    items = [item async for item in client.evals.runs.output_items.list(eval_id=evaluation.id, run_id=run.id)]
    return evaluation.id, run.id, usage, read_results(items, chosen)


async def score(client, *, name, judge, rows, evaluators, metadata=None, clock=time.monotonic, sleep=asyncio.sleep,
                wait_seconds=TIMEOUT_SECONDS, poll=POLL_SECONDS):
    """Run `evaluators` over `rows` in the Foundry project behind the async OpenAI `client`, with the `judge`
    deployment. One evaluation and run per evidence group, run at the same time. A group that fails is recorded in
    `failed` and its usage is unknown; the others still count. Canceling, or running out of time, also asks Foundry to
    cancel the run, waiting at most CANCEL_SECONDS."""
    rows = list(rows)
    metadata = {"purpose": "advisory quality scores", **(metadata or {})}
    found = Scored()
    # A group larger than MAX_ROWS goes to Foundry as several runs.
    plan = [(need if start == 0 else f"{need}-{start // MAX_ROWS + 1}", chosen, eligible[start:start + MAX_ROWS])
            for need, chosen, eligible in groups(rows, evaluators) for start in range(0, len(eligible), MAX_ROWS)]

    async def one(need, chosen, eligible):
        try:
            eval_id, run_id, usage, results = await _run_group(
                client, name=f"{name}-{need}"[:100], judge=judge, chosen=chosen, eligible=eligible,
                metadata=metadata, clock=clock, sleep=sleep, wait_seconds=wait_seconds, poll=poll)
        except asyncio.CancelledError:
            found.unreported.append((chosen, eligible))
            raise
        except Exception as problem:  # noqa: BLE001 - one group's failure must not lose the others' scores
            for evaluator in chosen:
                found.failed[evaluator.key] = failure_code(problem)
            found.unreported.append((chosen, eligible))
            return
        found.runs.append({"evaluation": eval_id, "run": run_id, "evidence": need})
        if usage:
            found.usage.extend(usage)
        else:
            found.unreported.append((chosen, eligible))
        for entry in eligible:
            scores = found.scores.setdefault(entry.row_id, {})
            for evaluator in chosen:
                scores[evaluator.key] = score_of(results.get(entry.row_id, {}).get(evaluator.key), evaluator)

    tasks = [asyncio.ensure_future(one(*group)) for group in plan]
    try:
        await asyncio.gather(*tasks)
    except asyncio.CancelledError:
        # gather returns at the first canceled group; the others are still asking Foundry to stop.
        await asyncio.wait(tasks)
        raise
    return found


FAILURE_TEXT = {
    "permission": ("Foundry could not call the judge deployment as the Lab's identity. It needs the Foundry User "
                   "role on the Foundry account, not only the project."),
    "busy": "The judge deployment was too busy.",
    "timeout": ("The evaluation did not finish in time. The Lab asked Foundry to stop it, but it may still finish in the "
                "Foundry project."),
    "ended": "The evaluation ended without results.",
    "error": "Foundry returned an error.",
    "cancelled": "Scoring was stopped before it finished.",
}
LEFT_OUT = {CONVERSATION: "were too long to judge within the estimate", CONTEXT: "had no tool results",
            TOOL_CALLS: "had no tool calls"}


def rollup(evaluators, judge, rows, answered, scored=None, *, model=None, version=None, skipped=None):
    """`evaluator_scores` for one result: one entry per evaluator, with its source and judge deployment, plus the
    judge's underlying model and version when known (Compare only puts runs side by side when they match).

    `rows` are the answers that could be judged and `answered` how many answers the result scored. An evaluator is
    unavailable when no answer had the evidence it needs (or nothing was scored, or scoring was `skipped`, with that
    reason), measured when every answer sent to it was scored, and incomplete otherwise. Missing evidence is named
    in `reason`; it is never a 0.
    """
    scored = scored or Scored()
    entries = {}
    for evaluator in evaluators:
        entry = {"label": evaluator.label, "source": f"Foundry {evaluator.service_name}", "judge_deployment": judge,
                 "scale": evaluator.scale, "mean": None, "stdev": None, "scored": 0, "sent": 0}
        if model:
            entry["judge_model"] = model
        if version:
            entry["judge_model_version"] = version
        eligible = [row for row in rows if evaluator.needs in row.has]
        if skipped and eligible:
            entries[evaluator.key] = {**entry, "status": UNAVAILABLE, "reason": skipped[:300]}
            continue
        if not eligible:
            reason = (MISSING[CONVERSATION] if not rows else MISSING[evaluator.needs])
            entries[evaluator.key] = {**entry, "status": UNAVAILABLE,
                                      "reason": f"{evaluator.label} {reason}."[:300]}
            continue
        values = [scored.scores.get(row.row_id, {}).get(evaluator.key) for row in eligible]
        values = [value for value in values if value is not None]
        entry.update(sent=len(eligible), scored=len(values))
        failure = scored.failed.get(evaluator.key)
        if failure is None and len(values) == len(eligible):
            entry.update(status=MEASURED, mean=round(statistics.fmean(values), 2),
                         stdev=round(statistics.stdev(values), 2) if len(values) > 1 else None)
            if len(eligible) < answered:
                entry["reason"] = f"Scored on {len(eligible)} of {answered} answers. The others {LEFT_OUT[evaluator.needs]}."
        else:
            why = FAILURE_TEXT.get(failure, "") if failure else ""
            entry.update(status=INCOMPLETE,
                         reason=(f"Foundry scored {len(values)} of {len(eligible)} answers sent, so no mean is "
                                 f"shown. {why}").strip()[:300])
        entries[evaluator.key] = entry
    return entries
