"""Run Foundry's built-in agent evaluators over a few of an agent's test conversations. Advisory only.

    python foundry_evaluators.py --template ID                  # offline: show the plan and the estimate
    python foundry_evaluators.py --template ID --limit 5 --yes  # BILLABLE: run it

This is a second opinion next to the signed-off scorecards, not a release gate. It never reads or writes
the scorecards, the evidence files or the sign-offs, and its results change nothing in the Lab.

Without --yes nothing is sent anywhere. With --yes it:

  1. sends the first N test cases of one agent (default and highest N: 10) to Foundry, the same way
     library_runs.py does (the Lab's Chat preview on your model deployment), one conversation per case;
  2. creates one evaluation in your Foundry project and runs the built-in evaluators over those
     conversations with a judge model (one judge call per conversation per evaluator);
  3. prints a short result table and saves the details under evaluations/results/foundry-evaluators/
     (Git-ignored).

It never creates a continuous evaluation rule, a schedule or a red-team run. Those are separate, opt-in
commands in continuous_evaluation.py. It refuses to run in CI.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from library_checks import CASES_PATH, case_input, case_turns, load_cases
# library_checks puts workbench/ on sys.path, which these imports need.
from agent_runtime.demo_tools import create_demo_tools
from agent_runtime.main import demo_policy
from agent_templates import TEMPLATES
from library_preview import MAX_TOOL_ROUNDS, PREVIEW_AGENT, run_preview, summarize_usage, tool_specs
from library_rules import DEPLOYMENT_NAME
from library_runs import (
    ENV_ENDPOINT, PacedClient, Pacer, Stop, in_ci, parse_limits, resolve_models, responses_sender, say,
    validate_endpoint,
)
from safety_errors import ContentFilterBlocked

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results" / "foundry-evaluators"
HARD_CAP = 10
# Rough sizes used only for the estimate. The run reports the tokens it really used.
AGENT_CALL_TOKENS = 4_000
JUDGE_CALL_TOKENS = 3_000
MAX_CALLS_PER_TURN = MAX_TOOL_ROUNDS + 1


@dataclass(frozen=True)
class Evaluator:
    key: str
    service_name: str
    needs_tools: bool
    scaled: bool
    why: str


EVALUATORS = {evaluator.key: evaluator for evaluator in (
    Evaluator("task_adherence", "builtin.task_adherence", False, False,
              "did the agent follow its own instructions and rules (for example, no promises it can't keep)"),
    Evaluator("intent_resolution", "builtin.intent_resolution", False, True,
              "did it understand what the person actually asked for"),
    Evaluator("task_completion", "builtin.task_completion", False, False,
              "did it finish the job with something usable"),
    Evaluator("tool_call_accuracy", "builtin.tool_call_accuracy", True, True,
              "did it call the right lookup or arithmetic tool with the right arguments"),
)}

MESSAGES = {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "object"}}]}
ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "case_id": {"type": "string"},
        "query": MESSAGES,
        "response": MESSAGES,
        "tool_definitions": {"type": "array", "items": {"type": "object"}},
    },
    "required": ["case_id", "query", "response"],
}


def tool_definitions(template_id):
    """The tools the agent was given, in the shape the evaluators read."""
    return [{"type": "function", "name": spec["name"], "description": spec["description"],
             "parameters": spec["parameters"]} for spec in tool_specs(create_demo_tools(template_id, PREVIEW_AGENT))]


def agent_instructions(template_id):
    return demo_policy(template_id) + TEMPLATES[template_id]["instructions"]


def _json_or_text(value):
    try:
        return json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return value


def to_messages(items):
    """Turn Responses API output items into the message list the evaluators read."""
    messages = []
    for item in items:
        kind = item.get("type")
        if kind == "message":
            text = "".join(part.get("text", "") for part in item.get("content", []) if isinstance(part, dict))
            if text:
                messages.append({"role": "assistant", "content": [{"type": "text", "text": text}]})
        elif kind == "function_call":
            arguments = _json_or_text(item.get("arguments"))
            messages.append({"role": "assistant", "content": [{
                "type": "tool_call", "tool_call_id": item.get("call_id"), "name": item.get("name"),
                "arguments": arguments if isinstance(arguments, dict) else {"raw": arguments}}]})
        elif kind == "function_call_output":
            result = _json_or_text(item.get("output"))
            messages.append({"role": "tool", "tool_call_id": item.get("call_id"), "content": [{
                "type": "tool_result", "tool_result": result if isinstance(result, dict) else {"output": result}}]})
    return messages


def select_cases(data, template_id, limit):
    cases = [case for case in data["cases"] if case["template_id"] == template_id]
    if not cases:
        known = ", ".join(sorted({case["template_id"] for case in data["cases"]}))
        raise Stop(f"No test cases for {template_id!r}. Agents with cases: {known}.", 2)
    chosen = cases[:limit]
    if len(chosen) > HARD_CAP:
        raise Stop(f"At most {HARD_CAP} conversations can be evaluated in one run.", 2)
    return chosen


def pick_evaluators(names, has_tools):
    """The evaluators to run, and the ones left out because the agent has no tools."""
    chosen = [EVALUATORS[name] for name in names]
    return [e for e in chosen if has_tools or not e.needs_tools], [e for e in chosen if e.needs_tools and not has_tools]


def estimate(cases, evaluators, has_tools):
    turns = sum(len(case_turns(case)) for case in cases)
    likely = turns * (2 if has_tools else 1)
    most = turns * (MAX_CALLS_PER_TURN if has_tools else 1)
    judge = len(cases) * len(evaluators)
    return {"conversations": len(cases), "turns": turns, "agent_calls_likely": likely, "agent_calls_most": most,
            "judge_calls": judge, "tokens_likely": likely * AGENT_CALL_TOKENS + judge * JUDGE_CALL_TOKENS,
            "tokens_most": most * AGENT_CALL_TOKENS + judge * JUDGE_CALL_TOKENS}


def plan_lines(template_id, model, source, judge, cases, evaluators, skipped, figures):
    lines = [f"Plan for built-in agent evaluators on {template_id} (nothing has been sent):", "",
             f"  agent model: {model} (from {source}); judge model: {judge}",
             f"  conversations: {figures['conversations']} (one per test case; at most {HARD_CAP} per run)",
             "  evaluators:"]
    lines += [f"    {e.key}: {e.why}" for e in evaluators]
    lines += [f"    {e.key}: left out, this agent has no tools" for e in skipped]
    lines += ["",
              f"  agent model calls: about {figures['agent_calls_likely']}, at most {figures['agent_calls_most']}",
              f"  judge calls: {figures['judge_calls']} ({len(cases)} conversations x {len(evaluators)} evaluators)",
              f"  rough size: {figures['tokens_likely']:,} tokens, up to {figures['tokens_most']:,}. "
              "This is a guess from fixed per-call sizes; the run prints the tokens it really used.",
              "  cost: priced by your deployments' token rates; no continuous evaluation, schedule or red team is created."]
    return lines


async def collect(template_id, model, cases, client, log):
    """Send each case to the agent. Returns (rows for the evaluators, cases that got no usable answer)."""
    instructions = agent_instructions(template_id)
    definitions = tool_definitions(template_id)
    reasoning = TEMPLATES[template_id]["model_profile"] != "tool_calling"
    rows, failed = [], []
    for number, case in enumerate(cases, 1):
        history = [{"role": "system", "content": instructions}]
        prompts, usage, last, problem = [], [], None, None
        for turn_case in case_turns(case):
            prompt = case_input(turn_case)
            prompts.append({"role": "user", "content": prompt})
            history.append({"role": "user", "content": prompt})
            try:
                status, text, transcript = await run_preview(client, template_id=template_id, model=model, prompt=prompts,
                                                             reasoning=reasoning, usage=usage, instructions=instructions)
            except ContentFilterBlocked:
                status, text, transcript = "blocked by the content filter", "", []
            if status != "completed" or not isinstance(text, str) or not text.strip():
                last, problem = None, f"the agent's reply was {status!r}"
                break
            last = {"query": [dict(message) for message in history], "response": to_messages(transcript), "text": text}
            history.extend(to_messages(transcript))
            prompts.append({"role": "assistant", "content": text})
        total = summarize_usage(usage) or {}
        log(f"  {number} of {len(cases)} conversations sent ({case['id']}, "
            f"{(total.get('input_tokens') or 0) + (total.get('output_tokens') or 0):,} tokens)")
        if problem:
            failed.append({"case_id": case["id"], "reason": problem, "tokens": total})
        elif last is not None:
            row = {"case_id": case["id"], "query": last["query"], "response": last["response"]}
            if definitions:
                row["tool_definitions"] = definitions
            rows.append({"item": row, "answer": last["text"], "tokens": total})
    return rows, failed


def build_criteria(evaluators, judge, has_tools):
    criteria = []
    for evaluator in evaluators:
        mapping = {"query": "{{item.query}}", "response": "{{item.response}}"}
        if has_tools:
            mapping["tool_definitions"] = "{{item.tool_definitions}}"
        criteria.append({"type": "azure_ai_evaluator", "name": evaluator.key, "evaluator_name": evaluator.service_name,
                         "initialization_parameters": {"deployment_name": judge}, "data_mapping": mapping})
    return criteria


def wait_for_run(client, eval_id, run_id, timeout, interval, *, clock, sleep):
    deadline = clock() + timeout
    while True:
        run = client.evals.runs.retrieve(eval_id=eval_id, run_id=run_id)
        if run.status == "completed":
            return run
        if run.status in {"failed", "canceled", "cancelled"}:
            raise Stop(f"The evaluation run ended with status {run.status}. Look at it in your Foundry project.")
        if run.status not in {"queued", "in_progress"}:
            raise Stop("The evaluation run returned a status this tool doesn't know.")
        if clock() + interval > deadline:
            raise Stop("Stopped waiting for the evaluation run. It may still finish in your Foundry project.")
        sleep(interval)


def _dump(value):
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return dict(value) if isinstance(value, dict) else {}


def _norm(text):
    return re.sub(r"[^a-z]", "", str(text).lower())


def read_results(items, evaluators):
    """{case id: {evaluator key: {passed, score, status, reason}}} from the run's output items."""
    by_name = {_norm(e.key): e.key for e in evaluators}
    cases = {}
    for item in items:
        source = getattr(item, "datasource_item", None) or {}
        case_id = source.get("case_id") if isinstance(source, dict) else None
        found = cases.setdefault(case_id, {})
        for result in getattr(item, "results", None) or []:
            data = _dump(result)
            key = by_name.get(_norm(data.get("name"))) or by_name.get(_norm(data.get("metric")))
            if key is None:
                continue
            found[key] = {name: data.get(name) for name in ("passed", "score", "status", "reason", "threshold")}
    return cases


def cell(evaluator, result):
    if result is None:
        return "-"
    if result.get("passed") is None or str(result.get("status") or "completed").lower() in {"error", "errored", "failed"}:
        return "error"
    text = "pass" if result["passed"] else "fail"
    score = result.get("score")
    return f"{text} ({score:g})" if evaluator.scaled and isinstance(score, (int, float)) else text


def table_lines(rows, evaluators, template_id, not_answered=0):
    """The results table. Totals count only conversations that got an answer, and say so when some did not."""
    short = [row["case_id"].removeprefix(f"{template_id}-") for row in rows]
    header = ["case", *[e.key for e in evaluators]]
    body = [[name, *[cell(e, row["results"].get(e.key)) for e in evaluators]] for name, row in zip(short, rows, strict=True)]
    totals = ["passed"]
    for e in evaluators:
        verdicts = [row["results"].get(e.key) for row in rows]
        totals.append(f"{sum(1 for v in verdicts if v and v.get('passed') is True)}/{len(rows)}")
    table = [header, *body, totals]
    widths = [max(len(line[i]) for line in table) for i in range(len(header))]
    lines = ["  ".join(text.ljust(width) for text, width in zip(line, widths, strict=True)).rstrip() for line in table]
    if not_answered:
        lines.append(f"Totals are out of the {len(rows)} conversations that got an answer. {not_answered} more did "
                     f"not answer, so they were not evaluated and are not in the totals.")
    return lines


def usage_text(report):
    agent = report["agent_tokens"]
    judge = [entry for entry in report["judge_usage"] if isinstance(entry, dict)]
    judge_tokens = sum(entry.get("total_tokens") or 0 for entry in judge)
    return (f"Used {agent:,} agent tokens and "
            f"{f'{judge_tokens:,} judge tokens' if judge else 'an unreported number of judge tokens'}.")


def create_evaluation(client, template_id, judge, evaluators, has_tools, report):
    """Create the evaluation (the criteria and the data shape). It costs nothing and Foundry checks it right away,
    so a wrong setting fails here, before any agent call is paid for."""
    try:
        evaluation = client.evals.create(
            name=f"builtin-agent-evaluators-{template_id}", metadata=_metadata(template_id),
            data_source_config={"type": "custom", "item_schema": ITEM_SCHEMA, "include_sample_schema": False},
            testing_criteria=build_criteria(evaluators, judge, has_tools))
    except Exception as error:
        if "invalid parameters: 'model'" in str(error):
            raise Stop(f"Foundry rejected {judge!r} as the judge model. It doesn't accept a model-router deployment as "
                       "a judge. Pass --judge-model with a deployment of a regular chat model, like gpt-5-mini.",
                       2) from error
        raise
    report["eval_id"] = evaluation.id
    return evaluation.id


def _metadata(template_id):
    return {"purpose": "advisory built-in agent evaluators", "template": template_id}


def run_evaluation(client, eval_id, template_id, evaluators, rows, args, *, clock, sleep, report):
    run = client.evals.runs.create(
        eval_id=eval_id, name=f"{template_id}-{len(rows)}-conversations", metadata=_metadata(template_id),
        data_source={"type": "jsonl", "source": {"type": "file_content", "content": [{"item": row["item"]} for row in rows]}})
    report["run_id"] = run.id
    completed = wait_for_run(client, eval_id, run.id, args.timeout_seconds, args.poll_seconds,
                             clock=clock, sleep=sleep)
    report["counts"] = _dump(getattr(completed, "result_counts", None))
    report["judge_usage"] = [_dump(entry) for entry in getattr(completed, "per_model_usage", None) or []]
    items = list(client.evals.runs.output_items.list(eval_id=eval_id, run_id=run.id))
    return read_results(items, evaluators)


def save(report, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


@contextlib.contextmanager
def open_live(endpoint, *, stream=False):
    """Open the Foundry project and yield (an async function that sends one Responses API request, streamed when
    `stream` (library_runs.responses_sender), the OpenAI client that runs evaluations). The Azure SDK is imported
    here so the plan and the tests need none."""
    try:
        from azure.ai.projects import AIProjectClient
        from azure.identity import DefaultAzureCredential
    except ImportError:
        raise Stop("This needs the Azure SDK: pip install -r evaluations/requirements.txt", 2) from None
    with (
        DefaultAzureCredential() as credential,
        AIProjectClient(endpoint=endpoint, credential=credential, allow_preview=True, retry_total=0,
                        connection_timeout=30, read_timeout=60) as project,
        project.get_openai_client(timeout=240, max_retries=0) as client,
    ):
        yield responses_sender(client, stream=stream), client


def limit_value(text):
    try:
        value = int(text)
    except ValueError:
        value = 0
    if not 1 <= value <= HARD_CAP:
        raise argparse.ArgumentTypeError(f"must be a whole number from 1 to {HARD_CAP}")
    return value


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument("--template", required=True, metavar="ID", help="the agent to try, like customer-support-escalation")
    parser.add_argument("--limit", type=limit_value, default=HARD_CAP, metavar="N",
                        help=f"conversations to evaluate, from 1 to {HARD_CAP} (default {HARD_CAP}; {HARD_CAP} is a hard cap)")
    parser.add_argument("--evaluators", nargs="+", choices=sorted(EVALUATORS), default=list(EVALUATORS),
                        help="built-in evaluators to run (default: all of them)")
    parser.add_argument("--yes", action="store_true",
                        help="BILLABLE: send the requests to Foundry. Without it, only the plan is shown.")
    parser.add_argument("--endpoint", help=f"Foundry project URL (default: {ENV_ENDPOINT})")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--model", help="the agent's model deployment")
    choice.add_argument("--models", help='JSON mapping model profiles to deployments, like {"reasoning": "gpt-5.4"}')
    parser.add_argument("--judge-model", help="the judge model deployment (default: the agent's)")
    parser.add_argument("--limits", help='JSON per-minute limits for the agent deployment, like '
                                         '{"gpt-5.4": {"tokens": 30000, "requests": 30}}')
    parser.add_argument("--output", type=Path, help=f"where to save the details (default: under {RESULTS.relative_to(HERE.parent)})")
    parser.add_argument("--timeout-seconds", type=int, default=600, help="how long to wait for the judge (default 600)")
    parser.add_argument("--poll-seconds", type=int, default=10, help="how often to check the run (default 10)")
    parser.add_argument("--delete-after", action="store_true",
                        help="delete the evaluation from the project after the results are saved")
    return parser


def command(args, *, open_client, clock, sleep, wait, now, environ):
    if args.yes and in_ci(environ):
        raise Stop("This calls Foundry and costs money, so it never runs in CI.", 2)
    if not 1 <= args.timeout_seconds <= 3600 or not 1 <= args.poll_seconds <= 300:
        raise Stop("--timeout-seconds must be 1 to 3600 and --poll-seconds 1 to 300.", 2)
    data = load_cases(CASES_PATH)
    template_id = args.template
    cases = select_cases(data, template_id, args.limit)
    model, source = resolve_models([template_id], model=args.model, models=args.models, environ=environ,
                                   recorded={})[template_id]
    judge = args.judge_model or model
    if not DEPLOYMENT_NAME.fullmatch(judge):
        raise Stop(f"The judge model deployment name is invalid: {judge!r}", 2)
    definitions = tool_definitions(template_id)
    evaluators, skipped = pick_evaluators(args.evaluators, bool(definitions))
    if not evaluators:
        raise Stop("None of the chosen evaluators apply to an agent without tools.", 2)
    figures = estimate(cases, evaluators, bool(definitions))
    for line in plan_lines(template_id, model, source, judge, cases, evaluators, skipped, figures):
        say(line)
    if not args.yes:
        say("")
        say("Nothing was sent. This calls Foundry and costs money; add --yes to go ahead.")
        return 2
    endpoint = validate_endpoint(args.endpoint or environ.get(ENV_ENDPOINT))
    pacer = Pacer(parse_limits(args.limits), clock, sleep)
    stamp = now().strftime("%Y%m%dT%H%M%SZ")
    output = args.output or RESULTS / f"{template_id}-{stamp}.json"
    if output.exists():
        raise Stop(f"{output} already exists. Pick another --output.", 2)
    report = {"advisory": True, "note": "Built-in evaluators are advisory. They are not a release gate and change no scorecard.",
              "template_id": template_id, "created": stamp, "agent_model": model, "judge_model": judge,
              "evaluators": [e.service_name for e in evaluators], "left_out": [e.key for e in skipped],
              "estimate": figures, "agent_tokens": 0, "judge_usage": [], "cases": [], "failed_to_answer": []}
    say("")
    try:
        with open_client(endpoint) as (send, client):
            say(f"Creating the evaluation with {len(evaluators)} evaluators (free; Foundry checks the settings now).")
            eval_id = create_evaluation(client, template_id, judge, evaluators, bool(definitions), report)
            say(f"Sending {len(cases)} conversations to {template_id} on {model}.")
            rows, failed = asyncio.run(collect(
                template_id, model, cases, PacedClient(send, pacer, clock=clock, sleep=sleep, log=say), say))
            report["failed_to_answer"] = failed
            report["agent_tokens"] = sum((entry["tokens"].get("input_tokens") or 0)
                                         + (entry["tokens"].get("output_tokens") or 0) for entry in [*rows, *failed])
            if not rows:
                client.evals.delete(eval_id=report.pop("eval_id"))
                raise Stop("No conversation got a usable answer, so there is nothing to evaluate.")
            report["cases"] = [{"case_id": row["item"]["case_id"], "answer": row["answer"], "results": {}}
                               for row in rows]
            say(f"Running {len(evaluators)} evaluators over {len(rows)} conversations with {judge}.")
            results = run_evaluation(client, eval_id, template_id, evaluators, rows, args,
                                     clock=clock, sleep=wait, report=report)
            for entry in report["cases"]:
                entry["results"] = results.get(entry["case_id"], {})
            if args.delete_after:
                client.evals.delete(eval_id=report["eval_id"])
                report["deleted_after"] = True
    finally:
        if report.get("eval_id") or report["cases"] or report["agent_tokens"]:
            save(report, output)
            say(f"Details saved to {output}")
    say("")
    for line in table_lines(report["cases"], evaluators, template_id, len(report["failed_to_answer"])):
        say(line)
    counts = report.get("counts") or {}
    if counts:
        say("Run counts: " + ", ".join(f"{name} {value}" for name, value in counts.items()))
    for failure in report["failed_to_answer"]:
        say(f"Not evaluated: {failure['case_id']} ({failure['reason']})")
    say(usage_text(report))
    say("Advisory only: this changes no scorecard and is not a release gate.")
    if not args.delete_after:
        say("The evaluation stays in your Foundry project; see evaluations/README.md to delete it.")
    return 0


def main(argv=None, *, open_client=open_live, clock=time.monotonic, sleep=asyncio.sleep, wait=time.sleep, now=None,
         environ=None):
    args = build_parser().parse_args(argv)
    environ = os.environ if environ is None else environ
    now = now or (lambda: datetime.datetime.now(datetime.timezone.utc))
    try:
        return command(args, open_client=open_client, clock=clock, sleep=sleep, wait=wait, now=now, environ=environ)
    except Stop as stop:
        say(f"Stopped: {stop}", error=True)
        return stop.code
    except KeyboardInterrupt:
        say("Interrupted. Anything already sent may still be in your Foundry project.", error=True)
        return 130
    except Exception as error:  # noqa: BLE001 - a Foundry or network error should end as a plain message
        say(f"Stopped: Foundry returned an error ({type(error).__name__}): {str(error)[:400]}", error=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
