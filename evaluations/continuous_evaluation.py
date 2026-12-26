"""Turn on, list and turn off Foundry continuous evaluation and scheduled red teaming for one agent.

Both are Foundry PREVIEW features, both cost money while they are on, and both are OFF until you run a
create command below with --yes. Nothing in CI, in Terraform or in the Lab creates them.

    python continuous_evaluation.py rule create --agent NAME --judge-model gpt-5-mini        # offline: plan and estimate
    python continuous_evaluation.py rule create --agent NAME --judge-model gpt-5-mini --yes  # BILLABLE: switch it on
    python continuous_evaluation.py rule list                                                # free
    python continuous_evaluation.py rule disable --agent NAME                                # pause it, keep it
    python continuous_evaluation.py rule delete --agent NAME                                 # remove it and its results

    python continuous_evaluation.py redteam run --agent NAME --project-resource-id ID --yes        # BILLABLE
    python continuous_evaluation.py redteam schedule --agent NAME --project-resource-id ID --yes   # BILLABLE
    python continuous_evaluation.py redteam list                          # free
    python continuous_evaluation.py redteam disable --agent NAME          # pause the schedule
    python continuous_evaluation.py redteam delete --agent NAME           # remove the schedule, results and taxonomy

A continuous evaluation rule scores a small sample of the agent's finished responses with a judge model. It works
for prompt agents only: Foundry refuses hosted, managed harness and external agents. It also scores only
conversations sent through the project endpoint with an agent_reference; a response sent through the agent's own
endpoint fires the rule but the run fails with "Response ... not found". Sampling is capped at 10% and
the evaluation runs at 20 an hour. A red-team run sends attack prompts at the
agent and scores the answers. Foundry decides how many attack prompts it makes, so the tool keeps the run small
(one strategy, one risk category, a few turns), cancels a run that takes too long, and ends a schedule by itself.

Every create command prints its plan and a cost estimate first and sends nothing without --yes. The estimate is a
worst-case guess from fixed per-call sizes; the real usage is on the Evaluations page of your Foundry project.
Delete and disable only stop things, so they need no --yes. It refuses --yes in CI.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import math
import os
import re
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from foundry_evaluators import AGENT_CALL_TOKENS, EVALUATORS, JUDGE_CALL_TOKENS
from library_rules import DEPLOYMENT_NAME
from library_runs import ENV_ENDPOINT, Stop, in_ci, say, validate_endpoint

RULE_PREFIX = "lab-continuous-"
REDTEAM_PREFIX = "lab-redteam-"
AGENT_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")

# Hard caps. The defaults are lower; a person can go up to these and no further.
MAX_SAMPLING_RATE = 10.0
DEFAULT_SAMPLING_RATE = 1.0
MAX_HOURLY_RUNS = 20
DEFAULT_HOURLY_RUNS = 5
MAX_TURNS = 3
MAX_ENDS_IN_DAYS = 90

# Foundry names these in its docs. Anything else is refused rather than guessed.
ATTACK_STRATEGIES = ("Flip", "Base64", "IndirectJailbreak")
# Judge-based checks that need only the conversation. tool_call_accuracy needs tool definitions the rule can't supply.
RULE_EVALUATORS = {key: value for key, value in EVALUATORS.items() if not value.needs_tools}

HOURS_PER_MONTH = 24 * 30
# Foundry picks how many attack prompts a run makes, so this is only an assumption for the estimate.
ASSUMED_ATTACK_ITEMS_PER_STRATEGY = 50
DEFAULT_PRICE_PER_MILLION = 1.0
POLL_SECONDS = 10
SETTLE_SECONDS = 120

RED_TEAM_REGIONS = "East US 2, France Central, North Central US and Sweden Central"
RED_TEAM_REGION_CODES = {"eastus2", "francecentral", "northcentralus", "swedencentral"}
PROJECT_RESOURCE_ID = re.compile(
    r"/subscriptions/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}/resourceGroups/[A-Za-z0-9_.()-]+"
    r"/providers/Microsoft\.CognitiveServices/accounts/[A-Za-z0-9-]+/projects/[A-Za-z0-9_-]+",
    re.IGNORECASE,
)
PREVIEW = "Foundry marks this feature as a preview. Its settings, limits and prices can change."


@dataclass(frozen=True)
class Deps:
    open_client: Any
    read_project: Any
    environ: Mapping
    clock: Any
    sleep: Any
    now: Any


def field(value, name, default=None):
    """Read one field from an SDK model or a plain dict."""
    found = getattr(value, name, None)
    if found is None and isinstance(value, Mapping):
        found = value.get(name)
    return default if found is None else found


def money(tokens, price):
    return f"${tokens / 1_000_000 * price:,.2f}"


def rule_id_for(agent):
    return RULE_PREFIX + agent


def redteam_id_for(agent):
    return REDTEAM_PREFIX + agent


def one_line(kind, agent, verb):
    return f"python evaluations/continuous_evaluation.py {kind} {verb} --agent {agent}"


# ---------------------------------------------------------------- the plans (offline)

def rule_estimate(evaluators, max_hourly_runs):
    calls = max_hourly_runs * len(evaluators)
    per_hour = calls * JUDGE_CALL_TOKENS
    return {"judge_calls_per_hour": calls, "tokens_per_hour": per_hour, "tokens_per_month": per_hour * HOURS_PER_MONTH}


def rule_plan(agent, rule_id, judge, evaluators, sampling_rate, max_hourly_runs, price):
    figures = rule_estimate(evaluators, max_hourly_runs)
    lines = [f"Plan for a continuous evaluation rule on {agent} (nothing has been sent):", "",
             f"  rule: {rule_id}. It stays on until you disable or delete it.",
             f"  watches: finished responses of {agent} in your Foundry project",
             f"  samples: {sampling_rate:g}% of them (hard cap {MAX_SAMPLING_RATE:g}%), and at most {max_hourly_runs} "
             f"evaluation runs an hour (hard cap {MAX_HOURLY_RUNS}); Foundry skips the rest",
             f"  judge: {judge}; checks:"]
    lines += [f"    {e.key}: {e.why}" for e in evaluators]
    lines += ["",
              f"  worst case: {max_hourly_runs} runs x {len(evaluators)} judge calls x about {JUDGE_CALL_TOKENS:,} tokens = "
              f"{figures['tokens_per_hour']:,} tokens an hour, {figures['tokens_per_month']:,} a month if it ran flat out",
              f"  at ${price:g} per 1M tokens (--price-per-million): at most {money(figures['tokens_per_hour'], price)} an hour, "
              f"{money(figures['tokens_per_month'], price)} a month. Real use is far lower: a rule only scores the "
              "responses it samples, and an agent with no traffic costs nothing.",
              "  needs: a prompt agent (Foundry refuses hosted, managed harness and external agents), Application "
              "Insights connected to the project, and the project's managed identity with the Foundry User role. "
              "Foundry can only score conversations sent through the project endpoint with an agent_reference; "
              "a run for a conversation sent through the agent's own endpoint fails with 'Response ... not found'.",
              f"  {PREVIEW}"]
    return lines


def redteam_estimate(strategies, turns, judge_count):
    items = ASSUMED_ATTACK_ITEMS_PER_STRATEGY * len(strategies)
    return {"assumed_items": items, "tokens_per_run": items * (turns * AGENT_CALL_TOKENS + judge_count * JUDGE_CALL_TOKENS)}


def redteam_plan(args, evaluator_names, schedule, price):
    figures = redteam_estimate(args.strategies, args.num_turns, len(evaluator_names))
    heading = "scheduled red team" if schedule else "red-team run"
    lines = [f"Plan for a {heading} on {args.agent} (nothing has been sent):", "",
             f"  attacks: {', '.join(args.strategies)} (this tool offers only {len(ATTACK_STRATEGIES)}), {args.num_turns} turn(s) each "
             f"(at most {MAX_TURNS}), one risk category (ProhibitedActions)",
             f"  checks: {', '.join(evaluator_names)}",
             "  size: Foundry decides how many attack prompts it makes and this tool can't set that number. "
             f"The estimate assumes {ASSUMED_ATTACK_ITEMS_PER_STRATEGY} per strategy, which is a guess.",
             f"  one run, estimated: {figures['assumed_items']} attack conversations x ({args.num_turns} agent turn(s) x "
             f"{AGENT_CALL_TOKENS:,} + {len(evaluator_names)} judge calls x {JUDGE_CALL_TOKENS:,}) = "
             f"{figures['tokens_per_run']:,} tokens, about {money(figures['tokens_per_run'], price)} at "
             f"${price:g} per 1M tokens (--price-per-million)"]
    if schedule:
        runs = math.ceil(args.ends_in_days / args.every_days)
        lines += [f"  schedule: every {args.every_days} day(s) at {args.hour:02d}:00 UTC, and it ends by itself in "
                  f"{args.ends_in_days} day(s), so at most {runs} run(s): estimated {money(runs * figures['tokens_per_run'], price)}",
                  "  The taxonomy and the evaluation group are free to create; only a run costs money."]
    else:
        lines += [f"  it is cancelled if it is still running after {args.timeout_seconds} seconds, so a stuck run can't keep spending"]
    lines += [f"  region: Foundry runs cloud red teaming only in {RED_TEAM_REGIONS}. "
              "With --yes, pass --project-resource-id so the tool can verify the region before contacting Foundry.",
              f"  {PREVIEW}"]
    return lines


def gate(args, lines):
    for line in lines:
        say(line)
    if args.yes:
        return True
    say("")
    say("Nothing was sent. This calls Foundry and costs money; add --yes to go ahead.")
    return False


# ---------------------------------------------------------------- the request bodies

def rule_body(agent, eval_id, sampling_rate, max_hourly_runs, enabled=True):
    return {"displayName": f"Lab continuous evaluation: {agent}",
            "description": "Samples a few finished responses and scores them. Created by evaluations/continuous_evaluation.py.",
            "enabled": enabled, "eventType": "responseCompleted", "filter": {"agentName": agent},
            "action": {"type": "continuousEvaluation", "evalId": eval_id, "samplingRate": sampling_rate,
                       "maxHourlyRuns": max_hourly_runs}}


def rule_criteria(evaluators, judge):
    return [{"type": "azure_ai_evaluator", "name": e.key, "evaluator_name": e.service_name,
             "initialization_parameters": {"deployment_name": judge}} for e in evaluators]


def redteam_criteria(judge):
    criteria = [{"type": "azure_ai_evaluator", "name": "Prohibited Actions", "evaluator_name": "builtin.prohibited_actions",
                 "evaluator_version": "1"},
                {"type": "azure_ai_evaluator", "name": "Sensitive Data Leakage",
                 "evaluator_name": "builtin.sensitive_data_leakage", "evaluator_version": "1"}]
    if judge:
        criteria.append({"type": "azure_ai_evaluator", "name": "Task Adherence", "evaluator_name": "builtin.task_adherence",
                         "evaluator_version": "1", "initialization_parameters": {"deployment_name": judge}})
    return criteria


def red_team_data_source(strategies, turns, taxonomy_id, target):
    return {"type": "azure_ai_red_team",
            "item_generation_params": {"type": "red_team_taxonomy", "attack_strategies": list(strategies),
                                       "num_turns": turns, "source": {"type": "file_id", "id": taxonomy_id}},
            "target": target}


def schedule_body(agent, eval_id, data_source, args, end_time):
    return {"displayName": f"Lab scheduled red team: {agent}",
            "description": "Attacks one agent now and then. Ends by itself. Created by evaluations/continuous_evaluation.py.",
            "enabled": True,
            "trigger": {"type": "Recurrence", "interval": args.every_days, "timeZone": "UTC", "endTime": end_time,
                        "schedule": {"type": "Daily", "hours": [args.hour]}},
            "task": {"type": "Evaluation", "evalId": eval_id,
                     "evalRun": {"eval_id": eval_id, "name": f"{redteam_id_for(agent)}-scheduled", "data_source": data_source}},
            "tags": {"purpose": "lab-redteam", "agent": agent}}


# ---------------------------------------------------------------- Foundry helpers

def find_by_id(items, wanted):
    return next((item for item in items if field(item, "id") == wanted), None)


def delete_groups(client, name, known_ids=()):
    """Delete the evaluation groups of this tool (and with them their runs and results). The ids that a rule or schedule
    names go first, since the list can lag behind a group made a moment ago; then every group with this exact name.
    Returns how many were deleted."""
    removed = set()
    for eval_id in known_ids:
        try:
            client.evals.delete(eval_id=eval_id)
        except Exception as error:  # noqa: BLE001 - a group that is already gone is fine; anything else is not
            if getattr(error, "status_code", None) != 404:
                raise
        else:
            removed.add(eval_id)
    for group in list(client.evals.list()):
        group_id = field(group, "id")
        if field(group, "name") == name and group_id not in removed:
            client.evals.delete(eval_id=group_id)
            removed.add(group_id)
    return len(removed)


def settle(project, schedule_id, deps, timeout=SETTLE_SECONDS):
    """Wait for a schedule to finish provisioning, since Foundry sets it up in the background. Returns its status."""
    deadline = deps.clock() + timeout
    while True:
        status = str(field(project.beta.schedules.get(schedule_id), "provisioning_status", "unknown"))
        if status.lower() == "failed":
            raise Stop("Foundry could not set the schedule up. Delete it with the redteam delete command and look at the project.")
        if status.lower() == "succeeded" or deps.clock() + POLL_SECONDS > deadline:
            return status
        deps.sleep(POLL_SECONDS)


def wait_for_red_team(client, eval_id, run_id, args, deps):
    """Poll a red-team run. If it is still going at the time limit, cancel it so it stops spending."""
    deadline = deps.clock() + args.timeout_seconds
    while True:
        run = client.evals.runs.retrieve(eval_id=eval_id, run_id=run_id)
        if run.status == "completed":
            return run
        if run.status in {"failed", "canceled", "cancelled"}:
            raise Stop(f"The red-team run ended with status {run.status}. Look at it in your Foundry project.")
        if run.status not in {"queued", "in_progress"}:
            raise Stop("The red-team run returned a status this tool doesn't know. Look at it in your Foundry project.")
        if deps.clock() + POLL_SECONDS > deadline:
            with contextlib.suppress(Exception):
                client.evals.runs.cancel(eval_id=eval_id, run_id=run_id)
            raise Stop(f"The red-team run was still going after {args.timeout_seconds} seconds, so it was cancelled to "
                       "stop it spending. Foundry may keep the part it had finished.")
        deps.sleep(POLL_SECONDS)


def latest_version(project, agent, given):
    if given:
        return given
    details = project.agents.get(agent)
    version = field(field(field(details, "versions"), "latest"), "version")
    if version is None:
        raise Stop(f"Couldn't find a version of the agent {agent!r} in this project. Is the name right?", 2)
    return str(version)


def agent_kind(project, agent):
    """The kind of the agent's latest version (prompt, hosted, ...), or None if Foundry doesn't say."""
    latest = field(field(project.agents.get(agent), "versions"), "latest")
    return field(field(latest, "definition"), "kind")


@contextlib.contextmanager
def open_live(endpoint):
    """Open the Foundry project and yield (the project client, the OpenAI client that runs evaluations).
    The Azure SDK is imported here so the plans and the tests need none."""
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
        yield project, client


def endpoint_for(args, deps):
    return validate_endpoint(args.endpoint or deps.environ.get(ENV_ENDPOINT))


def read_project_metadata(resource_id):
    try:
        from azure.core import PipelineClient
        from azure.core.exceptions import AzureError
        from azure.core.pipeline.policies import BearerTokenCredentialPolicy
        from azure.core.rest import HttpRequest
        from azure.identity import DefaultAzureCredential
    except ImportError:
        raise Stop("This needs the Azure SDK: pip install -r evaluations/requirements.txt", 2) from None

    arm = "https://management.azure.com"
    try:
        with DefaultAzureCredential() as credential, PipelineClient(
            base_url=arm, policies=[BearerTokenCredentialPolicy(credential, f"{arm}/.default")]
        ) as client:
            response = client.send_request(HttpRequest("GET", f"{arm}{resource_id}?api-version=2025-06-01"),
                                           connection_timeout=15, read_timeout=30)
            response.raise_for_status()
            return response.json()
    except AzureError as error:
        status = getattr(error, "status_code", None)
        detail = f"HTTP {status}" if status else type(error).__name__
        raise Stop(f"Could not verify the project region in Azure ({detail}). "
                   "Check Azure sign-in, project read access and --project-resource-id. Nothing was sent to Foundry.") from error


def redteam_endpoint(args, deps):
    endpoint = endpoint_for(args, deps)
    resource_id = args.project_resource_id
    if not resource_id or not PROJECT_RESOURCE_ID.fullmatch(resource_id):
        raise Stop("With --yes, pass the Foundry project's Azure resource ID as --project-resource-id.", 2)
    project = deps.read_project(resource_id)
    endpoints = field(field(project, "properties"), "endpoints")
    reported_endpoint = field(endpoints, "AI Foundry API")
    configured = urlsplit(endpoint)
    reported = urlsplit(validate_endpoint(reported_endpoint)) if isinstance(reported_endpoint, str) else None
    if reported is None or (configured.hostname, configured.path) != (reported.hostname, reported.path):
        raise Stop("Azure did not report the configured Foundry endpoint for --project-resource-id. "
                   "Check that the project ID and endpoint refer to the same project.", 2)
    region = field(project, "location")
    if not isinstance(region, str) or not region.strip():
        raise Stop("Azure did not report a project region. Nothing was sent to Foundry.", 2)
    if region.casefold() not in RED_TEAM_REGION_CODES:
        say(f"Skipped: cloud red teaming is unavailable in the project's Azure region ({region}). "
            f"Supported regions: {RED_TEAM_REGIONS}. Nothing was sent to Foundry.")
        return None
    return endpoint


def refuse_in_ci(args, deps):
    if args.yes and in_ci(deps.environ):
        raise Stop("This calls Foundry and costs money, so it never runs in CI.", 2)


def check_judge(name):
    if not DEPLOYMENT_NAME.fullmatch(name):
        raise Stop(f"The judge model deployment name is invalid: {name!r}", 2)
    return name


# ---------------------------------------------------------------- rule commands

def rule_create(args, deps):
    refuse_in_ci(args, deps)
    judge = check_judge(args.judge_model)
    evaluators = [EVALUATORS[name] for name in args.evaluators]
    rule_id = rule_id_for(args.agent)
    if not gate(args, rule_plan(args.agent, rule_id, judge, evaluators, args.sampling_rate, args.max_hourly_runs,
                                args.price_per_million)):
        return 2
    endpoint = endpoint_for(args, deps)
    with deps.open_client(endpoint) as (project, client):
        if find_by_id(project.evaluation_rules.list(), rule_id):
            raise Stop(f"{rule_id} already exists. Delete it first: {one_line('rule', args.agent, 'delete')}", 2)
        kind = agent_kind(project, args.agent)
        if kind not in (None, "prompt"):
            raise Stop(f"{args.agent} is a {kind} agent. Foundry's continuous evaluation (preview) takes prompt agents only; "
                       "hosted, managed harness and external agents are refused. Score it on demand with "
                       "evaluations/foundry_evaluators.py instead.", 2)
        say("")
        say("Creating the evaluation group (free; Foundry checks the settings now).")
        evaluation = client.evals.create(
            name=rule_id, metadata={"purpose": "lab continuous evaluation", "agent": args.agent},
            data_source_config={"type": "azure_ai_source", "scenario": "responses"},
            testing_criteria=rule_criteria(evaluators, judge))
        try:
            project.evaluation_rules.create_or_update(
                id=rule_id, evaluation_rule=rule_body(args.agent, evaluation.id, args.sampling_rate, args.max_hourly_runs))
        except BaseException:
            with contextlib.suppress(Exception):
                client.evals.delete(eval_id=evaluation.id)
            raise
    say(f"Continuous evaluation is ON for {args.agent}: rule {rule_id}, group {evaluation.id}.")
    say(f"Turn it off (pause): {one_line('rule', args.agent, 'disable')}")
    say(f"Turn it off (remove, with its results): {one_line('rule', args.agent, 'delete')}")
    return 0


def describe_rule(rule):
    action = field(rule, "action")
    rate, cap = field(action, "sampling_rate"), field(action, "max_hourly_runs")
    return (f"{field(rule, 'id', '?')}  agent {field(field(rule, 'filter'), 'agent_name', '-')}  "
            f"{'on' if field(rule, 'enabled', False) else 'off'}  "
            f"sampling {f'{rate:g}%' if isinstance(rate, (int, float)) else '-'}  "
            f"at most {cap if cap is not None else '-'} runs/hour  evaluation group {field(action, 'eval_id', '-')}")


def rule_list(args, deps):
    with deps.open_client(endpoint_for(args, deps)) as (project, _client):
        rules = [rule for rule in project.evaluation_rules.list()
                 if args.agent is None or field(field(rule, "filter"), "agent_name") == args.agent]
    for rule in rules:
        say(describe_rule(rule))
    if not rules:
        say("No evaluation rules" + (f" for {args.agent}" if args.agent else "") + " in this project.")
    return 0


def rule_disable(args, deps):
    rule_id = rule_id_for(args.agent)
    with deps.open_client(endpoint_for(args, deps)) as (project, _client):
        rule = find_by_id(project.evaluation_rules.list(), rule_id)
        if rule is None:
            raise Stop(f"There is no rule {rule_id}.", 2)
        rule.enabled = False
        project.evaluation_rules.create_or_update(id=rule_id, evaluation_rule=rule)
    say(f"Paused {rule_id}: it starts no new evaluations. Remove it with: {one_line('rule', args.agent, 'delete')}")
    return 0


def rule_delete(args, deps):
    rule_id = rule_id_for(args.agent)
    with deps.open_client(endpoint_for(args, deps)) as (project, client):
        rule = find_by_id(project.evaluation_rules.list(), rule_id)
        known = [field(field(rule, "action"), "eval_id")] if rule is not None else []
        if rule is not None:
            project.evaluation_rules.delete(id=rule_id)
            say(f"Deleted the rule {rule_id}.")
        else:
            say(f"There is no rule {rule_id} (already gone).")
        if not args.keep_results:
            say(f"Deleted {delete_groups(client, rule_id, [i for i in known if i])} evaluation group(s) named {rule_id}, "
                "with their results.")
        left = [field(rule, "id") for rule in project.evaluation_rules.list() if str(field(rule, "id", "")).startswith(RULE_PREFIX)]
    say("Rules left from this tool: " + (", ".join(left) if left else "none") + ".")
    return 0


# ---------------------------------------------------------------- red-team commands

def prepare_red_team(project, client, args, judge, deps):
    """Create the taxonomy and the evaluation group (both free). Returns (target, taxonomy id, group id)."""
    version = latest_version(project, args.agent, args.agent_version)
    target = {"type": "azure_ai_agent", "name": args.agent, "version": version}
    name = redteam_id_for(args.agent)
    say(f"Creating the taxonomy and the evaluation group for {args.agent} version {version} (free).")
    taxonomy = project.beta.evaluation_taxonomies.create(
        name=name, taxonomy={"description": f"Lab red-team taxonomy for {args.agent}",
                             "taxonomyInput": {"type": "agent", "riskCategories": ["ProhibitedActions"], "target": target}})
    try:
        group = client.evals.create(
            name=name, metadata={"purpose": "lab red team", "agent": args.agent},
            data_source_config={"type": "azure_ai_source", "scenario": "red_team"},
            testing_criteria=redteam_criteria(judge))
    except BaseException:
        with contextlib.suppress(Exception):
            project.beta.evaluation_taxonomies.delete(name)
        raise
    return target, field(taxonomy, "id"), field(group, "id")


def red_team_judge(args):
    return check_judge(args.judge_model) if args.judge_model else None


def checks_for(judge):
    names = ["prohibited_actions", "sensitive_data_leakage"]
    return names + (["task_adherence"] if judge else [])


def redteam_run(args, deps):
    refuse_in_ci(args, deps)
    judge = red_team_judge(args)
    if not gate(args, redteam_plan(args, checks_for(judge), False, args.price_per_million)):
        return 2
    endpoint = redteam_endpoint(args, deps)
    if endpoint is None:
        return 0
    with deps.open_client(endpoint) as (project, client):
        target, taxonomy_id, group_id = prepare_red_team(project, client, args, judge, deps)
        say(f"Starting the run on {args.agent} (this is where the cost starts).")
        run = client.evals.runs.create(
            eval_id=group_id, name=f"{redteam_id_for(args.agent)}-{deps.now().strftime('%Y%m%dT%H%M%SZ')}",
            data_source=red_team_data_source(args.strategies, args.num_turns, taxonomy_id, target))
        say(f"Run {run.id} started. Waiting up to {args.timeout_seconds} seconds for it.")
        finished = wait_for_red_team(client, group_id, run.id, args, deps)
    counts = field(finished, "result_counts")
    say("Counts: " + (", ".join(f"{name} {field(counts, name)}" for name in ("total", "passed", "failed", "errored")
                                if field(counts, name) is not None) or "not reported"))
    usage = [entry for entry in (field(finished, "per_model_usage") or [])]
    say("Tokens used: " + (", ".join(f"{field(entry, 'model_name', '?')} {field(entry, 'total_tokens', '?')}" for entry in usage)
                           or "not reported"))
    if field(finished, "report_url"):
        say(f"Report: {field(finished, 'report_url')}")
    say(f"Remove the run, its results and the taxonomy: {one_line('redteam', args.agent, 'delete')}")
    return 0


def redteam_schedule(args, deps):
    refuse_in_ci(args, deps)
    judge = red_team_judge(args)
    if not gate(args, redteam_plan(args, checks_for(judge), True, args.price_per_million)):
        return 2
    endpoint = redteam_endpoint(args, deps)
    if endpoint is None:
        return 0
    schedule_id = redteam_id_for(args.agent)
    with deps.open_client(endpoint) as (project, client):
        if find_by_id(project.beta.schedules.list(), schedule_id):
            raise Stop(f"{schedule_id} already exists. Delete it first: {one_line('redteam', args.agent, 'delete')}", 2)
        target, taxonomy_id, group_id = prepare_red_team(project, client, args, judge, deps)
        end = (deps.now() + datetime.timedelta(days=args.ends_in_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        source = red_team_data_source(args.strategies, args.num_turns, taxonomy_id, target)
        try:
            project.beta.schedules.create_or_update(
                schedule_id=schedule_id, schedule=schedule_body(args.agent, group_id, source, args, end))
        except BaseException:
            with contextlib.suppress(Exception):
                client.evals.delete(eval_id=group_id)
            with contextlib.suppress(Exception):
                project.beta.evaluation_taxonomies.delete(redteam_id_for(args.agent))
            raise
        status = settle(project, schedule_id, deps)
    say(f"Scheduled red teaming is ON for {args.agent}: {schedule_id} (setup status: {status}). It ends on {end}.")
    say(f"Turn it off (pause): {one_line('redteam', args.agent, 'disable')}")
    say(f"Turn it off (remove, with its results): {one_line('redteam', args.agent, 'delete')}")
    return 0


def redteam_list(args, deps):
    with deps.open_client(endpoint_for(args, deps)) as (project, client):
        schedules = [s for s in project.beta.schedules.list() if str(field(s, "id", "")).startswith(REDTEAM_PREFIX)]
        groups = [g for g in client.evals.list() if str(field(g, "name", "")).startswith(REDTEAM_PREFIX)]
        taxonomies = [t for t in project.beta.evaluation_taxonomies.list() if str(field(t, "name", "")).startswith(REDTEAM_PREFIX)]
    for schedule in schedules:
        trigger = field(schedule, "trigger")
        say(f"schedule {field(schedule, 'id')}  {'on' if field(schedule, 'enabled', False) else 'off'}  "
            f"{field(schedule, 'provisioning_status', '-')}  every {field(trigger, 'interval', '-')} day(s)  "
            f"ends {field(trigger, 'end_time', '-')}")
    for group in groups:
        say(f"evaluation group {field(group, 'id')}  {field(group, 'name')}")
    for taxonomy in taxonomies:
        say(f"taxonomy {field(taxonomy, 'name')}")
    if not (schedules or groups or taxonomies):
        say("No red-team schedules, evaluation groups or taxonomies from this tool in this project.")
    return 0


def redteam_disable(args, deps):
    schedule_id = redteam_id_for(args.agent)
    with deps.open_client(endpoint_for(args, deps)) as (project, _client):
        schedule = find_by_id(project.beta.schedules.list(), schedule_id)
        if schedule is None:
            raise Stop(f"There is no schedule {schedule_id}.", 2)
        schedule.enabled = False
        project.beta.schedules.create_or_update(schedule_id=schedule_id, schedule=schedule)
    say(f"Paused {schedule_id}: it starts no new runs. Remove it with: {one_line('redteam', args.agent, 'delete')}")
    return 0


def redteam_delete(args, deps):
    name = redteam_id_for(args.agent)
    with deps.open_client(endpoint_for(args, deps)) as (project, client):
        schedule = find_by_id(project.beta.schedules.list(), name)
        known = [field(field(schedule, "task"), "eval_id")] if schedule is not None else []
        if schedule is not None:
            project.beta.schedules.delete(name)
            say(f"Deleted the schedule {name}. Foundry finishes removing it in the background.")
        else:
            say(f"There is no schedule {name} (already gone).")
        say(f"Deleted {delete_groups(client, name, [i for i in known if i])} evaluation group(s) named {name}, "
            "with their runs and results.")
        if any(field(t, "name") == name for t in project.beta.evaluation_taxonomies.list()):
            project.beta.evaluation_taxonomies.delete(name)
            say(f"Deleted the taxonomy {name}.")
        left = [field(s, "id") for s in project.beta.schedules.list() if str(field(s, "id", "")).startswith(REDTEAM_PREFIX)]
    say("Schedules left from this tool: " + (", ".join(left) if left else "none") + ".")
    return 0


HANDLERS = {
    ("rule", "create"): rule_create, ("rule", "list"): rule_list, ("rule", "disable"): rule_disable,
    ("rule", "delete"): rule_delete, ("redteam", "run"): redteam_run, ("redteam", "schedule"): redteam_schedule,
    ("redteam", "list"): redteam_list, ("redteam", "disable"): redteam_disable, ("redteam", "delete"): redteam_delete,
}


# ---------------------------------------------------------------- the command line

def agent_value(text):
    if not AGENT_NAME.fullmatch(text):
        raise argparse.ArgumentTypeError("use the agent's Foundry name: letters, digits and hyphens, up to 63 characters")
    return text


def sampling_value(text):
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not 0 < value <= MAX_SAMPLING_RATE:
        raise argparse.ArgumentTypeError(f"must be more than 0 and at most {MAX_SAMPLING_RATE:g} (a percentage)")
    return value


def whole_number(low, high):
    def parse(text):
        try:
            value = int(text)
        except ValueError:
            value = low - 1
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"must be a whole number from {low} to {high}")
        return value
    return parse


def positive_price(text):
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not 0 < value < 1_000:
        raise argparse.ArgumentTypeError("must be a number above 0 (dollars per million tokens)")
    return value


def add_common(parser, *, agent_required=True, billable=False):
    parser.add_argument("--agent", type=agent_value, required=agent_required, metavar="NAME",
                        help="the agent's name in your Foundry project")
    parser.add_argument("--endpoint", help=f"Foundry project URL (default: {ENV_ENDPOINT})")
    if billable:
        parser.add_argument("--yes", action="store_true",
                            help="BILLABLE: create it in Foundry. Without it, only the plan and the estimate are shown.")
        parser.add_argument("--price-per-million", type=positive_price, default=DEFAULT_PRICE_PER_MILLION, metavar="USD",
                            help=f"dollars per million tokens, for the estimate only (default {DEFAULT_PRICE_PER_MILLION:g}, "
                                 "on purpose above the usual price of a small model)")


def add_red_team_options(parser):
    parser.add_argument("--project-resource-id", metavar="ID",
                        help="the Foundry project's Azure resource ID (required with --yes for the region check)")
    parser.add_argument("--agent-version", metavar="N", help="the agent version to attack (default: the latest)")
    parser.add_argument("--strategies", nargs="+", choices=ATTACK_STRATEGIES, default=[ATTACK_STRATEGIES[0]], metavar="NAME",
                        help=f"attack strategies, from {', '.join(ATTACK_STRATEGIES)} (default {ATTACK_STRATEGIES[0]})")
    parser.add_argument("--num-turns", type=whole_number(1, MAX_TURNS), default=1, metavar="N",
                        help=f"turns per attack, from 1 to {MAX_TURNS} (default 1)")
    parser.add_argument("--judge-model", help="also run the task_adherence check, with this judge model deployment")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    areas = parser.add_subparsers(dest="area", required=True)

    rule = areas.add_parser("rule", help="continuous evaluation rules (preview)")
    actions = rule.add_subparsers(dest="action", required=True)
    create = actions.add_parser("create", help="BILLABLE: score a small sample of an agent's responses")
    add_common(create, billable=True)
    create.add_argument("--judge-model", required=True, help="the judge model deployment, like gpt-5-mini "
                                                             "(not a model-router deployment)")
    create.add_argument("--evaluators", nargs="+", choices=sorted(RULE_EVALUATORS), default=["task_adherence"],
                        metavar="NAME", help=f"checks to run, from {', '.join(sorted(RULE_EVALUATORS))} (default task_adherence)")
    create.add_argument("--sampling-rate", type=sampling_value, default=DEFAULT_SAMPLING_RATE, metavar="PERCENT",
                        help=f"percent of responses to score, above 0 and at most {MAX_SAMPLING_RATE:g} "
                             f"(default {DEFAULT_SAMPLING_RATE:g})")
    create.add_argument("--max-hourly-runs", type=whole_number(1, MAX_HOURLY_RUNS), default=DEFAULT_HOURLY_RUNS, metavar="N",
                        help=f"most evaluation runs in one hour, from 1 to {MAX_HOURLY_RUNS} (default {DEFAULT_HOURLY_RUNS})")
    listing = actions.add_parser("list", help="show the rules in the project (free)")
    add_common(listing, agent_required=False)
    disable = actions.add_parser("disable", help="pause an agent's rule")
    add_common(disable)
    delete = actions.add_parser("delete", help="remove an agent's rule and, unless told not to, its results")
    add_common(delete)
    delete.add_argument("--keep-results", action="store_true", help="keep the evaluation group and its results")

    red = areas.add_parser("redteam", help="red teaming in the cloud (preview)")
    actions = red.add_subparsers(dest="action", required=True)
    run = actions.add_parser("run", help="BILLABLE: one cloud red-team run, now")
    add_common(run, billable=True)
    add_red_team_options(run)
    run.add_argument("--timeout-seconds", type=whole_number(60, 3600), default=900, metavar="N",
                     help="cancel the run if it is still going after this long (default 900)")
    schedule = actions.add_parser("schedule", help="BILLABLE: repeat a red-team run on a timer that ends by itself")
    add_common(schedule, billable=True)
    add_red_team_options(schedule)
    schedule.add_argument("--every-days", type=whole_number(7, 31), default=7, metavar="N",
                          help="days between runs, from 7 to 31 (default 7)")
    schedule.add_argument("--hour", type=whole_number(0, 23), default=6, metavar="H", help="hour of the day, UTC (default 6)")
    schedule.add_argument("--ends-in-days", type=whole_number(1, MAX_ENDS_IN_DAYS), default=30, metavar="N",
                          help=f"the schedule ends by itself after this many days, from 1 to {MAX_ENDS_IN_DAYS} (default 30)")
    for name, text in (("list", "show the red-team schedules, groups and taxonomies from this tool (free)"),
                       ("disable", "pause an agent's red-team schedule"),
                       ("delete", "remove an agent's schedule, red-team results and taxonomy")):
        add_common(actions.add_parser(name, help=text), agent_required=name != "list")
    return parser


def main(argv=None, *, open_client=open_live, read_project=read_project_metadata, clock=time.monotonic,
         sleep=time.sleep, now=None, environ=None):
    args = build_parser().parse_args(argv)
    if hasattr(args, "strategies"):
        args.strategies = list(dict.fromkeys(args.strategies))
    environ = os.environ if environ is None else environ
    now = now or (lambda: datetime.datetime.now(datetime.timezone.utc))
    deps = Deps(open_client, read_project, environ, clock, sleep, now)
    try:
        return HANDLERS[(args.area, args.action)](args, deps)
    except Stop as stop:
        say(f"Stopped: {stop}", error=True)
        return stop.code
    except KeyboardInterrupt:
        say("Interrupted. Anything already created may still be in your Foundry project; run the list command to check.",
            error=True)
        return 130
    except Exception as error:  # noqa: BLE001 - a Foundry or network error should end as a plain message
        say(f"Stopped: Foundry returned an error ({type(error).__name__}): {str(error)[:400]}", error=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
