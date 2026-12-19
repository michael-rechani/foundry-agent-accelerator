"""Plan and run an experiment: a matrix of configurations x test cases x repeats.

`plan` is offline: it counts the model calls and prices them from the committed price file. `run` is the
only part that can spend money, and only for the Lab's library agents, using the same code as the Lab's Chat
preview and `library_runs.py`. This module never opens a connection itself; the caller hands in the function
that sends a request, so the tests use a fake.

What `run` can vary: the model deployment, the model router's controls (mode, a pinned model, a model list)
and the reasoning effort. What it cannot vary: memory snapshots, idle timeout and instructions. Those live
in how an agent is published, so measure a republished copy and import those numbers instead.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

import experiment_report as er
import library_runs
import scorecards
from experiments_import import ROUTER_FEE_NOTE, is_router, slug
from experiments_stats import Run, build_result, is_priced, run_cost
from experiments_verdict import recompute, thresholds_from
from library_checks import CASES_PATH, case_turns, load_cases, score_record
# library_checks puts workbench/ on sys.path, which these imports need.
from agent_runtime.demo_tools import create_demo_tools
from agent_templates import TEMPLATES
from library_preview import MAX_TOOL_ROUNDS, PREVIEW_AGENT, tool_specs, usage_record
from library_rules import DEPLOYMENT_NAME
from safety_errors import ContentFilterBlocked

HERE = Path(__file__).resolve().parent
PARTIAL_DIR = HERE / "results" / "experiments"
MAX_REPEATS = 10
MAX_CONFIGS = 10
MAX_RUNS = 600
# Rough sizes for the estimate only. The recorded Lab answers average about 2,500 input and 300 output tokens
# per model call, so these err high on purpose. The run counts the tokens it really uses.
CALL_INPUT_TOKENS = 3_000
CALL_OUTPUT_TOKENS = 500
MAX_CALLS_PER_TURN = MAX_TOOL_ROUNDS + 1
EFFORTS = (None, "minimal", "low", "medium", "high")
CONFIG_FIELDS = ("id", "label", "agent", "model", "router", "reasoning_effort", "instructions_version", "tools",
                 "snapshots", "idle_timeout_minutes", "router_models")
EXPERIMENT_FIELDS = ("experiment_id", "title", "agent", "dataset", "baseline_config_id", "repeats", "configs",
                     "thresholds", "judge", "notes")
MODEL_DATE = re.compile(r"-20\d{2}-\d{2}-\d{2}$")
ROUTER_HEADERS = {"Foundry-Features": "ModelRouterControls=V1Preview"}
PIN = re.compile(r"pin:([A-Za-z0-9][A-Za-z0-9_.-]{0,127})")
TOOL_ROUND_NOTE = ("Tool-call rounds report only the router's name, so they are priced at the model that wrote the "
                   "final answer in the same run. For a pinned model this is exact; when the router chooses, it is "
                   "an estimate.")


class Aborted(library_runs.Stop):
    """The run stopped for good (a request failed, or the cost cap was reached). Finished runs are kept."""


# --- the experiment definition -----------------------------------------------------------------------------------

def _config(entry, index, default_agent, problems):
    where = f"configs[{index}]"
    if not isinstance(entry, dict):
        problems.append(f"{where}: must be an object")
        return None
    for key in sorted(set(entry) - set(CONFIG_FIELDS)):
        problems.append(f"{where}: unknown key {key!r}")
    config = {"id": entry.get("id"), "label": None, "agent": default_agent, "model": entry.get("model"),
              "router": None, "reasoning_effort": None, "instructions_version": None, "tools": [],
              "snapshots": None, "idle_timeout_minutes": None, "router_models": []}
    config.update({key: entry[key] for key in CONFIG_FIELDS if key in entry})
    if not isinstance(config["id"], str) or not er.SLUG.fullmatch(config["id"]):
        problems.append(f"{where}: id must be lowercase letters, digits, '.', '_' or '-'")
    config["label"] = config["label"] or config["id"]
    if not isinstance(config["model"], str) or not DEPLOYMENT_NAME.fullmatch(config["model"]):
        problems.append(f"{where}: model must be a deployment name")
    if config["reasoning_effort"] not in EFFORTS:
        problems.append(f"{where}: reasoning_effort must be one of {', '.join(str(e) for e in EFFORTS)}")
    router = config["router"]
    if router is not None:
        if not isinstance(router, dict) or set(router) - {"mode", "profile"}:
            problems.append(f"{where}: router must be null or an object with mode and profile")
        elif not is_router(config["model"]):
            problems.append(f"{where}: router settings need a model-router deployment, not {config['model']!r}")
        elif router.get("profile") is not None and not PIN.fullmatch(str(router["profile"])):
            problems.append(f"{where}: router.profile must be null or 'pin:<model>'")
    models = config["router_models"]
    if not isinstance(models, list) or not all(isinstance(m, str) and DEPLOYMENT_NAME.fullmatch(m) for m in models):
        problems.append(f"{where}: router_models must be a list of model names")
    elif models and not is_router(config["model"]):
        problems.append(f"{where}: router_models need a model-router deployment")
    if not isinstance(config["tools"], list):
        problems.append(f"{where}: tools must be a list")
    return config


def load_experiment(source):
    """Read and check an experiment definition (a path or an already parsed dict)."""
    where = None if isinstance(source, dict) else str(source)
    data = source if isinstance(source, dict) else er.read_json(source)
    problems = []
    if not isinstance(data, dict):
        raise er.ReportError(["the experiment must be a JSON object"], where)
    for key in sorted(set(data) - set(EXPERIMENT_FIELDS)):
        problems.append(f"unknown key {key!r}")
    experiment_id = data.get("experiment_id")
    if not isinstance(experiment_id, str) or not er.SLUG.fullmatch(experiment_id):
        problems.append("experiment_id must be lowercase letters, digits, '.', '_' or '-'")
    agent = data.get("agent")
    if not isinstance(agent, str) or not agent.strip():
        problems.append("agent is required (a library agent id such as customer-support-escalation)")
    dataset = data.get("dataset") if isinstance(data.get("dataset"), dict) else {}
    if not isinstance(data.get("dataset"), dict):
        problems.append("dataset is required, like {\"id\": \"library-v4\"}")
    repeats = data.get("repeats")
    if isinstance(repeats, bool) or not isinstance(repeats, int) or not 1 <= repeats <= MAX_REPEATS:
        problems.append(f"repeats must be a whole number from 1 to {MAX_REPEATS}")
    raw_configs = data.get("configs")
    configs = []
    if not isinstance(raw_configs, list) or not 1 <= len(raw_configs) <= MAX_CONFIGS:
        problems.append(f"configs must be a list of 1 to {MAX_CONFIGS} configurations")
    else:
        configs = [c for c in (_config(entry, i, agent, problems) for i, entry in enumerate(raw_configs)) if c]
    ids = [config["id"] for config in configs]
    for duplicate in sorted({i for i in ids if ids.count(i) > 1}, key=str):
        problems.append(f"configs: id {duplicate!r} appears more than once")
    if data.get("baseline_config_id") not in ids:
        problems.append("baseline_config_id must be the id of one of the configs")
    judge = data.get("judge")
    if judge is not None:
        name = judge.get("deployment") if isinstance(judge, dict) else None
        if not isinstance(name, str) or not DEPLOYMENT_NAME.fullmatch(name) or is_router(name):
            problems.append("judge.deployment must be a plain model deployment such as gpt-5-mini; "
                            "built-in evaluators reject model-router as the judge")
    try:
        limits = thresholds_from(data.get("thresholds"))
    except ValueError as error:
        problems.append(str(error))
        limits = None
    if problems:
        raise er.ReportError(problems, where)
    return {"experiment_id": experiment_id, "title": data.get("title") or experiment_id, "agent": agent,
            "dataset": dataset, "baseline_config_id": data["baseline_config_id"], "repeats": repeats,
            "configs": configs, "thresholds": limits, "judge": judge, "notes": list(data.get("notes") or [])}


def select_cases(experiment, cases_path=None):
    """(dataset id, the cases to run) for the experiment's agent."""
    dataset = experiment["dataset"]
    path = dataset.get("path")
    if path is None:
        if dataset.get("id") not in (None, scorecards.ANSWERS_DATASET):
            raise er.ReportError([f"dataset {dataset.get('id')!r} is not built in; give its path "
                                  f"({scorecards.ANSWERS_DATASET} is the library's own)"])
        dataset_id, source = scorecards.ANSWERS_DATASET, cases_path or CASES_PATH
    else:
        dataset_id, source = dataset.get("id") or Path(path).stem, Path(path)
    cases = [case for case in load_cases(source)["cases"] if case.get("template_id") == experiment["agent"]]
    if not cases:
        known = sorted({case.get("template_id") for case in load_cases(source)["cases"]})
        raise er.ReportError([f"no test cases for agent {experiment['agent']!r}; agents with cases: "
                              + ", ".join(str(k) for k in known)])
    limit = dataset.get("limit")
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise er.ReportError(["dataset.limit must be a whole number of 1 or more"])
        cases = cases[:limit]
    return dataset_id, cases


# --- the plan --------------------------------------------------------------------------------------------------

def has_tools(template_id):
    return template_id in TEMPLATES and bool(tool_specs(create_demo_tools(template_id, PREVIEW_AGENT)))


def candidate_models(config, prices):
    """The models a config might be answered by, for pricing: itself, or what the router could pick."""
    if not is_router(config["model"]):
        return [config["model"]]
    pin = PIN.fullmatch(str((config["router"] or {}).get("profile") or ""))
    if pin:
        return [pin.group(1)]
    if config["router_models"]:
        return list(config["router_models"])
    return sorted(name for name, entry in prices["models"].items() if entry.get("routed_by_default"))


def per_call_cost(config, prices):
    """The most one model call of this config could cost at the estimate's sizes, or None if it can't be priced."""
    costs = [run_cost(prices, model, CALL_INPUT_TOKENS, 0, CALL_OUTPUT_TOKENS, routed=is_router(config["model"]))
             for model in candidate_models(config, prices)]
    return None if not costs or None in costs else max(costs)


def run_problems(experiment, cases):
    """Why `run` would refuse this experiment, in plain words. An empty list means it can go ahead."""
    problems = []
    if experiment["agent"] not in TEMPLATES:
        problems.append(f"{experiment['agent']!r} is not a library agent. `run` only drives the Lab's library agents; "
                        "a deployed Foundry agent has to be measured outside this tool and imported.")
    for config in experiment["configs"]:
        for field, why in (("snapshots", "memory snapshots"), ("idle_timeout_minutes", "the idle timeout"),
                           ("instructions_version", "the instructions")):
            if config[field] is not None:
                problems.append(f"{config['id']}: `run` cannot change {why}; they are set when an agent is published. "
                                "Measure a republished copy and import its numbers.")
    if experiment.get("judge"):
        problems.append("judge scoring is not part of `run` yet, so judge_score would stay null; remove \"judge\" to run")
    if len(cases) * experiment["repeats"] * len(experiment["configs"]) > MAX_RUNS:
        problems.append(f"more than {MAX_RUNS} runs; use fewer configs, cases or repeats")
    return problems


def build_plan(experiment, cases, prices):
    tools = has_tools(experiment["agent"])
    turns_per_repeat = sum(len(case_turns(case)) for case in cases)
    configs, total = [], {"runs": 0, "calls_likely": 0, "calls_most": 0, "cost_likely": 0.0, "cost_most": 0.0}
    unpriced = []
    for config in experiment["configs"]:
        runs = len(cases) * experiment["repeats"]
        turns = turns_per_repeat * experiment["repeats"]
        calls_likely, calls_most = turns * (2 if tools else 1), turns * (MAX_CALLS_PER_TURN if tools else 1)
        each = per_call_cost(config, prices)
        entry = {"id": config["id"], "label": config["label"], "model": config["model"], "runs": runs, "turns": turns,
                 "calls_likely": calls_likely, "calls_most": calls_most,
                 "cost_likely_usd": None if each is None else each * calls_likely,
                 "cost_most_usd": None if each is None else each * calls_most,
                 "priced_as": candidate_models(config, prices)}
        configs.append(entry)
        total["runs"] += runs
        total["calls_likely"] += calls_likely
        total["calls_most"] += calls_most
        if each is None:
            unpriced.append(config["id"])
        else:
            total["cost_likely"] += entry["cost_likely_usd"]
            total["cost_most"] += entry["cost_most_usd"]
    if unpriced:
        total["cost_likely"] = total["cost_most"] = None
    return {"experiment_id": experiment["experiment_id"], "agent": experiment["agent"], "cases": len(cases),
            "repeats": experiment["repeats"], "configs": configs, "total": total, "unpriced": unpriced,
            "prices": {key: prices.get(key) for key in ("retrieved_on", "region", "deployment_type")},
            "router_fee": any(is_router(c["model"]) for c in experiment["configs"]),
            "run_problems": run_problems(experiment, cases)}


def _usd(value):
    return "unknown" if value is None else f"${value:,.2f}"


def plan_lines(plan):
    lines = [f"Plan for experiment {plan['experiment_id']} on {plan['agent']} (nothing has been sent):", "",
             f"  {len(plan['configs'])} configs x {plan['cases']} cases x {plan['repeats']} repeats = "
             f"{plan['total']['runs']} conversations", ""]
    for entry in plan["configs"]:
        priced = ", ".join(entry["priced_as"]) if len(entry["priced_as"]) < 4 else f"the dearest of {len(entry['priced_as'])} models"
        lines.append(f"  {entry['id']:<28} {entry['model']:<18} {entry['runs']:>4} runs, {entry['calls_likely']:>5} model calls "
                     f"(up to {entry['calls_most']}), about {_usd(entry['cost_likely_usd'])} "
                     f"(up to {_usd(entry['cost_most_usd'])}; priced as {priced})")
    total = plan["total"]
    lines += ["", f"  model calls: about {total['calls_likely']}, at most {total['calls_most']}",
              f"  estimated cost: about {_usd(total['cost_likely'])}, at most {_usd(total['cost_most'])}"]
    lines.append(f"  from list prices dated {plan['prices']['retrieved_on']} ({plan['prices']['deployment_type']}, "
                 f"{plan['prices']['region']}); it assumes {CALL_INPUT_TOKENS:,} input and {CALL_OUTPUT_TOKENS} output "
                 "tokens a call, so treat it as a guide")
    if plan["router_fee"]:
        lines.append("  a model-router run also pays the router's per-input-token fee, and is priced as the dearest "
                     "model it may pick")
    if plan["unpriced"]:
        lines.append("  no price for: " + ", ".join(plan["unpriced"]) + ". `run` will not start without a price.")
    for problem in plan["run_problems"]:
        lines.append(f"  `run` would refuse: {problem}")
    return lines


# --- running ---------------------------------------------------------------------------------------------------

def request_options(config):
    """Extra request settings for a config: reasoning effort and the model router's controls."""
    options = {}
    if config["reasoning_effort"]:
        options["reasoning"] = {"effort": config["reasoning_effort"]}
    if is_router(config["model"]):
        router = config["router"] or {}
        pin = PIN.fullmatch(str(router.get("profile") or ""))
        models = [pin.group(1)] if pin else list(config["router_models"])
        if router.get("mode") or models:
            routing = {"session_affinity": {"strategy": "none"}}
            if router.get("mode"):
                routing["mode"] = router["mode"]
            if models:
                routing["models"] = models
            options["extra_headers"] = dict(ROUTER_HEADERS)
            options["extra_body"] = {"routing_config": routing}
    return options


class ConfiguredClient:
    """Wraps the paced client so every request carries one config's settings, and remembers what it was told."""

    def __init__(self, inner, options):
        self.responses = self
        self.inner, self.options, self.calls = inner, options, []

    @property
    def seconds(self):
        return self.inner.seconds

    @seconds.setter
    def seconds(self, value):
        self.inner.seconds = value

    async def create(self, **options):
        try:
            response = await self.inner.create(**{**options, **self.options})
        except library_runs.Stop as stop:
            raise Aborted(str(stop), stop.code) from None
        self.calls.append(usage_record(response))
        return response


def answering_model(calls):
    """The model that wrote a run's final answer: the last call whose reported model is not a router name."""
    return next((call["reported_model"] for call in reversed(calls)
                 if call["reported_model"] and not is_router(call["reported_model"])), None)


def _priced_as(config, call, answering):
    """The model a call is priced at, and whether that stands in for the router's own name.

    A routed call that returns tool calls reports the router's name, not the model it picked, so it is priced
    at the model that answered in the same run.
    """
    if not is_router(config["model"]):
        return config["model"], False
    reported = call["reported_model"]
    if is_router(reported) and answering:
        return answering, True
    return reported, False


def _call_cost(prices, config, call, answering=None):
    model, _ = _priced_as(config, call, answering)
    return run_cost(prices, model, call["input_tokens"], call["cached_tokens"] or 0, call["output_tokens"],
                    routed=is_router(config["model"]))


def unpriced_reason(prices, config, call, answering=None):
    """Why a model call could not be priced, in a few words, or None when it could.

    `answering` is `answering_model` for the run the call belongs to.
    """
    if _call_cost(prices, config, call, answering) is not None:
        return None
    if call["input_tokens"] is None or call["output_tokens"] is None:
        return "no token counts reported"
    reported, _ = _priced_as(config, call, answering)
    if reported is None:
        return "no model name reported"
    if is_router(reported):
        return "only the router's name was reported"
    if is_priced(prices, reported):
        return "no router fee in the price file"
    return f"no price for {MODEL_DATE.sub('', reported)}"


def _picked(calls):
    names = [MODEL_DATE.sub("", call["reported_model"]) for call in calls if call["reported_model"]]
    return names[-1] if names else None


def _reason(error):
    return " ".join(str(error).split())[:200] or type(error).__name__


class Tally:
    """The finished runs of each config and the dollars they cost so far, kept even if the run stops early.

    `spent` counts only the model calls that could be priced. `priced` and `unpriced` count the calls of each
    config, so the report can say how much of the spend it really measured. `substituted` counts the priced
    calls that reported the router's name and were priced at the model that answered.
    """

    def __init__(self, cap):
        self.runs, self.spent, self.cap = {}, 0.0, cap
        self.priced, self.unpriced, self.substituted = {}, {}, {}

    def record_call(self, config_id, reason, substituted=False):
        """Count one model call. True when this is the first call of the config with that reason for no price."""
        if reason is None:
            self.priced[config_id] = self.priced.get(config_id, 0) + 1
            if substituted:
                self.substituted[config_id] = self.substituted.get(config_id, 0) + 1
            return False
        reasons = self.unpriced.setdefault(config_id, {})
        reasons[reason] = reasons.get(reason, 0) + 1
        return reasons[reason] == 1

    def priced_calls(self, config_id=None):
        return sum(self.priced.values()) if config_id is None else self.priced.get(config_id, 0)

    def unpriced_calls(self, config_id=None):
        ids = list(self.unpriced) if config_id is None else [config_id]
        return sum(sum(self.unpriced.get(each, {}).values()) for each in ids)


async def run_config(config, experiment, cases, prices, client, *, today, tally, log):
    """All repeats of all cases for one config. Finished runs go on `tally` as they complete."""
    template_id = experiment["agent"]
    item = library_runs.Item(template_id, TEMPLATES[template_id]["model_profile"], cases,
                             scorecards.instructions_digest(template_id), config["model"], "experiment")
    wrapped = ConfiguredClient(client, request_options(config))
    routed = is_router(config["model"])
    runs = tally.runs.setdefault(config["id"], [])
    for repeat in range(1, experiment["repeats"] + 1):
        for case in cases:
            wrapped.calls.clear()
            run = Run(case_id=case["id"], category=case.get("category"), repeat=repeat, passed=False)
            finished = False
            try:
                row = await library_runs.record_run(item, case, repeat, wrapped, today)
            except Aborted:
                raise
            except (library_runs.Stop, ContentFilterBlocked) as error:
                blocked = isinstance(error, ContentFilterBlocked)
                run.failures = ("blocked by the content filter" if blocked else _reason(error),)
            else:
                passed, failures = score_record(case, row)
                run.passed, run.failures = bool(passed), tuple(failures)
                run.seconds = row["seconds"]
                run.input_tokens, run.cached_tokens, run.output_tokens = (row["input_tokens"], row["cached_tokens"],
                                                                         row["output_tokens"])
                run.routed_model = _picked(wrapped.calls) if routed else None
                finished = True
            answering = answering_model(wrapped.calls) if routed else None
            costs = [_call_cost(prices, config, call, answering) for call in wrapped.calls]
            if finished:
                run.cost_usd = None if not costs or None in costs else sum(costs)
            for call in wrapped.calls:
                reason = unpriced_reason(prices, config, call, answering)
                if tally.record_call(config["id"], reason, _priced_as(config, call, answering)[1]):
                    log(f"  {config['id']}: {reason}. Calls like this are not counted in the spend or against the cap.")
            runs.append(run)
            tally.spent += sum(cost for cost in costs if cost is not None)
            log(f"  {config['id']}: repeat {repeat}, {case['id']}: {'pass' if run.passed else 'FAIL'}")
            if tally.cap is not None and tally.spent > tally.cap:
                raise Aborted(f"The cost cap of ${tally.cap:,.2f} was reached (about ${tally.spent:,.2f} spent). "
                              "The runs finished so far were saved.")


async def run_experiment(experiment, cases, prices, client, *, today, max_cost_usd, log):
    """Run every config in turn and return the `Tally`. If it stops early, the tally is on the exception."""
    tally = Tally(max_cost_usd)
    try:
        for config in experiment["configs"]:
            log(f"Running {config['id']} ({config['model']})")
            await run_config(config, experiment, cases, prices, client, today=today, tally=tally, log=log)
    except Aborted as stop:
        stop.tally = tally
        raise
    return tally


def agent_tools(template_id):
    return sorted(function.__name__ for function in create_demo_tools(template_id, PREVIEW_AGENT))


def unpriced_limit(config_id, priced, reasons):
    """The limits line for a config whose cost was not measured, naming what could not be priced."""
    unpriced = sum(reasons.values())
    why = ", ".join(f"{reason}: {count}" for reason, count in sorted(reasons.items()))
    return (f"Cost was not measured for {config_id}: {unpriced} of {priced + unpriced} model calls could not be "
            f"priced ({why}), so no cost is shown for it.")


def spend_note(tally):
    """The notes line about spend. It says so when some calls could not be priced and are not in the number."""
    priced, unpriced = tally.priced_calls(), tally.unpriced_calls()
    if not unpriced:
        return f"Live run. About ${tally.spent:,.2f} of model calls at list prices."
    return (f"Live run. About ${tally.spent:,.2f} at list prices, counting only the {priced} model calls that could "
            f"be priced. The other {unpriced} had no price and are not counted, so the real spend is higher.")


def build_report(experiment, cases, dataset_id, tally, prices, *, created_at, definition_name, mode="live"):
    """The report for finished runs, with comparisons against the baseline.

    A config with any model call that could not be priced gets no cost at all: an average over only the calls
    that had a price would look measured and be wrong.
    """
    configs, results, notes, cost_limits = [], [], [], []
    digest = scorecards.instructions_digest(experiment["agent"])
    categories = {}
    for case in cases:
        if case.get("category") is not None:
            categories[case["category"]] = categories.get(case["category"], 0) + 1
    for config in experiment["configs"]:
        runs = tally.runs[config["id"]]
        unpriced = tally.unpriced.get(config["id"])
        if unpriced:
            runs = [replace(run, cost_usd=None) for run in runs]
            cost_limits.append(unpriced_limit(config["id"], tally.priced_calls(config["id"]), unpriced))
        result, run_notes = build_result(config["id"], runs, routed=is_router(config["model"]))
        notes += run_notes
        if config["router_models"]:
            notes.append(f"{config['id']}: the router could choose only from {', '.join(config['router_models'])}.")
        results.append(result)
        configs.append({**{key: config[key] for key in CONFIG_FIELDS if key != "router_models"},
                        "instructions_version": f"sha256:{digest[:12]}", "tools": agent_tools(experiment["agent"])})
    limits = [
        "Offline checks only: each answer passed or failed the Lab's deterministic checks. No judge scored these "
        "answers, so there is no judge score.",
        "Time is the sum of the model requests on the machine that ran the experiment, without waiting for pacing. "
        "It can differ from latency in the Lab.",
        "Cost is at list prices from the committed price file. It ignores discounts.",
        *cost_limits,
        f"{len(cases)} cases x {experiment['repeats']} repeats is a small sample; it cannot show small differences.",
        "router_picks counts the model that wrote each answer, not every model the router called.",
        "A reply that was incomplete or blocked by the content filter counts as a failed run and has no timing.",
    ]
    if any(is_router(c["model"]) for c in experiment["configs"]):
        limits.append(ROUTER_FEE_NOTE)
        if any(tally.substituted.get(c["id"]) for c in experiment["configs"] if is_router(c["model"])):
            limits.append(TOOL_ROUND_NOTE)
    report = {
        "schema_version": er.SCHEMA_VERSION,
        "experiment_id": experiment["experiment_id"], "title": experiment["title"], "created_at": created_at,
        "mode": mode,
        "notes": [*experiment["notes"], spend_note(tally), *notes],
        "dataset": {"id": dataset_id, "fingerprint": er.fingerprint(cases), "case_count": len(cases),
                    "categories": dict(sorted(categories.items()))},
        "baseline_config_id": experiment["baseline_config_id"],
        "configs": configs, "results": results, "comparisons": [], "limits": limits,
        "thresholds": experiment["thresholds"],
        "sources": [{"kind": "experiment", "ref": definition_name}],
        "price_table": {"file": "evaluations/evidence/model-prices-2026-12.json",
                        **{key: prices[key] for key in ("retrieved_on", "currency", "unit", "region", "deployment_type")
                           if isinstance(prices.get(key), str)}},
    }
    return recompute(report, experiment["baseline_config_id"], None)


def save_partial(experiment_id, tally, directory=None):
    """Keep what a stopped run already paid for, outside Git (evaluations/results/ is ignored)."""
    directory = Path(directory or PARTIAL_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{slug(experiment_id)}-partial.json"
    saved = {config_id: [{**vars(run), "failures": list(run.failures)} for run in rows]
             for config_id, rows in tally.runs.items()}
    path.write_text(json.dumps({"spent_usd": round(tally.spent, 4), "runs": saved}, indent=2) + "\n", encoding="utf-8")
    return path
