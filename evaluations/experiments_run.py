"""Plan and run an experiment: a matrix of configurations x test cases x repeats.

`plan` is offline: it counts the model calls and prices them from the committed price file. `run` is the
only part that can spend money. This module never opens a connection itself; the caller hands in the function
that sends a request, so the tests use a fake.

An experiment runs in one of four ways:

* template (default): a library agent, using the same code as the Lab's Chat preview and `library_runs.py`.
  It can vary the model deployment, the model router's controls and the reasoning effort.
* agent folder (`agent_folder`): the folder's instructions on each config's model deployment, as plain chat.
  A config's `instructions_version` picks the text: `current` (or null) is `<folder>/instructions.md`, any
  other name is `<folder>/.agent_configs/<name>/instructions.md`. `instructions.md` is never edited.
* deployed agent (`deployed_agent`): an agent that is already published, called by reference through the
  project endpoint. It keeps its own instructions, tools and model; configs can differ by `agent_version`.
* Auto-Route (`agent` is `auto-route`, with an `auto-route` dataset): one triage call per case, the way the Lab's
  router sends it. It scores the router's choice, and for a clarifying reply also the case's `forbidden_patterns`.
  It does not run the specialists.

What `run` cannot vary: memory snapshots and idle timeout. Those live in how an agent is published, which
needs a scratch agent that is approved and torn down afterwards, so measure a republished copy and import
those numbers instead.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path

import auto_route_checks as arc
import experiment_report as er
import experiments_judge as judge_scoring
import library_runs
import scorecards
from experiments_import import ROUTER_FEE_NOTE, is_router, slug
from experiments_stats import BLOCKED_REASON, REASON_LIMIT, Run, build_result, is_priced, run_cost
from experiments_verdict import floor_problems, recompute, thresholds_from
from library_checks import CASES_PATH, case_input, case_turns, load_cases, score_record
# library_checks puts workbench/ on sys.path, which these imports need.
import intent_router
from agent_runtime.demo_tools import create_demo_tools
from agent_templates import TEMPLATES
from library_preview import MAX_TOOL_ROUNDS, PREVIEW_AGENT, summarize_usage, tool_specs, usage_record, usage_records
from library_rules import DEPLOYMENT_NAME
from safety_errors import ContentFilterBlocked, response_content_filtered
from benchmark_core.pricing import (CALL_INPUT_TOKENS, CALL_OUTPUT_TOKENS, CEILING_ASSUMPTION, call_cost_at_most,
                                    ceiling_models)
from benchmark_core import runner
import scoring_contract

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
PRICE_FILE = scorecards.PRICES.relative_to(REPO_ROOT).as_posix()
PARTIAL_DIR = HERE / "results" / "experiments"
MAX_REPEATS = 10
MAX_CONFIGS = 10
MAX_RUNS = 600
# The estimate's call size (benchmark_core.pricing) errs high on purpose: the recorded Lab answers average about
# 2,500 input and 300 output tokens per model call. The run counts the tokens it really uses.
MAX_CALLS_PER_TURN = MAX_TOOL_ROUNDS + 1
EFFORTS = (None, "minimal", "low", "medium", "high")
CONFIG_FIELDS = ("id", "label", "agent", "model", "router", "reasoning_effort", "instructions_version", "tools",
                 "snapshots", "idle_timeout_minutes", "router_models", "agent_version")
# The keys of a config in the report. The rest of CONFIG_FIELDS only steer the run.
REPORT_CONFIG_FIELDS = tuple(key for key in CONFIG_FIELDS if key not in ("router_models", "agent_version"))
EXPERIMENT_FIELDS = ("experiment_id", "title", "agent", "dataset", "baseline_config_id", "repeats", "configs",
                     "thresholds", "judge", "notes", "deployed_agent", "agent_folder", "run_order")
DEPLOYED_FIELDS = ("name", "version")
AGENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}")
VERSION_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
CURRENT_VERSION = "current"
# The model column of the report when a deployed agent's own model is not named in the definition.
AGENT_MODEL = "agent-default"
ROUTE_AGENT = "auto-route"
MAX_INSTRUCTIONS_CHARS = 100_000
# Checks that read the receipts of the library's simulated tools. Only the template mode can see them.
RECEIPT_CHECKS = ("expected_tools", "expected_verified_tools", "expected_calculator_result",
                  "expected_calculator_lines", "expected_calculator_reconciliation", "expected_quote_result")
MODEL_DATE = re.compile(r"-20\d{2}-\d{2}-\d{2}$")
NO_CACHED_COUNT = "no cached-token count reported"
BLOCKED_LIMIT = ("A case the platform's content filter rejected is not a pass and not an agent failure: the agent "
                 "never answered it. It is listed in the failed cases as blocked and counts as not passed in the "
                 "pass rate, so read the pass rate with that in mind.")
# How each kind of unanswered question counts, in the terms of scoring_contract.
OUTCOME_LIMIT = ("A timeout, an incomplete reply or an unreachable agent is an infrastructure error: it is counted "
                 "apart and left out of the pass rate. A reply blocked by the content filter or with no answer text "
                 "counts as not passed. None of these has timing.")
# The seed of the order configs take turns in on each case (`run_order`); reports record it in provenance.
RUN_ORDER_SEED = 0
INTERLEAVED, SEQUENTIAL = "interleaved", "sequential"
SEQUENTIAL_LIMIT = ("The configs ran one after another, so a change in service load during the run can look like a "
                    "difference between them.")


def run_order_record(order):
    """The provenance entry for how a run ordered its configs."""
    if order == INTERLEAVED:
        return {"method": "configs take turns on each case, in an order shuffled per case and repeat",
                "seed": RUN_ORDER_SEED}
    return {"method": "configs one after another, in the order of the experiment file", "seed": None}
ROUTER_HEADERS = {"Foundry-Features": "ModelRouterControls=V1Preview"}
PIN = re.compile(r"pin:([A-Za-z0-9][A-Za-z0-9_.-]{0,127})")
TOOL_ROUND_NOTE = ("Tool-call rounds report only the router's name, so they are priced at the model that wrote the "
                   "final answer in the same run. For a pinned model this is exact; when the router chooses, it is "
                   "an estimate.")
CHECKPOINT_VERSION = 2
# Include the code that runs the cases, classifies replies, builds receipts, and scores the resulting evidence.
SCORING_SOURCES = (
    "evaluations/auto_route_checks.py", "evaluations/experiment_report.py",
    "evaluations/experiments.py", "evaluations/experiments_import.py",
    "evaluations/experiments_judge.py", "evaluations/experiments_run.py", "evaluations/experiments_stats.py",
    "evaluations/experiments_verdict.py", "evaluations/foundry_evaluators.py", "evaluations/library_checks.py",
    "evaluations/library_runs.py", "evaluations/scorecards.py",
    "workbench/agent_runtime/demo_tools.py", "workbench/agent_runtime/main.py", "workbench/agent_templates/_loader.py",
    "workbench/agent_templates/catalog.py", "workbench/benchmark_core/datasets.py", "workbench/benchmark_core/pricing.py",
    "workbench/benchmark_core/results.py", "workbench/benchmark_core/runner.py",
    "workbench/benchmark_core/streaming.py", "workbench/benchmark_core/targets.py",
    "workbench/case_scoring.py", "workbench/intent_router.py", "workbench/library_preview.py",
    "workbench/library_rules.py", "workbench/model_budget.py", "workbench/safety_errors.py",
    "workbench/scoring_contract.py", "workbench/tool_receipts.py", "workbench/verdict_rules.py",
)


class Aborted(library_runs.Stop):
    """The run stopped for good (a request failed, or the cost cap was reached). Finished runs are kept."""


def scoring_fingerprint():
    """Hash the source that decides, records and compares outcomes, including uncommitted changes."""
    return er.fingerprint({name: (REPO_ROOT / name).read_text(encoding="utf-8") for name in SCORING_SOURCES})


def checkpoint_identity(experiment, dataset_id, cases, prices, endpoint, model_revision):
    instructions, problems = resolve_instructions(experiment)
    if problems:
        raise er.ReportError(problems)
    mode = mode_of(experiment)
    context = {key: er.fingerprint(text) for key, (_, text) in instructions.items()}
    if mode == "template":
        agent = experiment["agent"]
        context = [scorecards.instructions_digest(agent), scorecards.tool_context(agent)]
    elif mode == "route":
        context = intent_router.build_triage_instructions(route_specialists())
    return {
        "schema": CHECKPOINT_VERSION, "configuration": er.fingerprint(experiment),
        "dataset": er.fingerprint([dataset_id, cases]), "context": er.fingerprint(context),
        "prices": er.fingerprint(prices), "project": er.fingerprint(endpoint), "model_revision": model_revision,
        "scoring_fingerprint": scoring_fingerprint(),
    }


@contextmanager
def open_checkpoint(path, identity, *, resume):
    """Keep an exclusive SQLite lock across paid calls; transactions survive process death."""
    if path.exists() != resume:
        message = "already exists; use --resume or choose a new checkpoint" if not resume else "does not exist"
        raise library_runs.Stop(f"Checkpoint {path} {message}.", 2)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation closes the race between two fresh invocations.
        if not resume:
            path.touch(mode=0o600, exist_ok=False)
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=0)
        try:
            db.execute("PRAGMA locking_mode=EXCLUSIVE")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN EXCLUSIVE")
            if not resume:
                db.execute("CREATE TABLE state (identity TEXT NOT NULL, progress TEXT NOT NULL, pending TEXT)")
                db.execute("INSERT INTO state VALUES (?, '{}', NULL)", (json.dumps(identity),))
            stored, progress, pending = db.execute("SELECT identity, progress, pending FROM state").fetchone()
            stored = json.loads(stored)
            changed = [key for key, value in identity.items() if key != "scoring_revisions" and stored.get(key) != value]
            if changed:
                raise library_runs.Stop(f"Checkpoint does not match: {', '.join(changed)}. No calls were sent.", 2)
            commit, dirty = er.git_state()
            revision = {"commit": commit, "dirty": dirty}
            revisions = stored.setdefault("scoring_revisions", [])
            if not resume or revision not in revisions[1:]:
                revisions.append(revision)
                db.execute("UPDATE state SET identity = ?", (json.dumps(stored),))
            db.commit()
            yield Checkpoint(db, json.loads(progress), json.loads(pending) if pending else None, stored)
        finally:
            db.close()
    except (OSError, sqlite3.Error) as error:
        raise library_runs.Stop(f"Cannot use checkpoint {path}: {error}", 2) from error


class Checkpoint:
    """Metadata only: a paid operation is marked before sending and cleared with its recorded outcome."""

    def __init__(self, db, progress, pending, identity=None):
        self.db, self.progress, self.pending = db, progress, pending
        self.identity = identity or {}

    def scoring_provenance(self):
        return {key: self.identity[key] for key in ("scoring_fingerprint", "scoring_revisions")}

    def begin(self, kind, config_id, case_id=None, repeat=None):
        self.pending = {"kind": kind, "config_id": config_id, "case_id": case_id, "repeat": repeat}
        with self.db:
            self.db.execute("UPDATE state SET pending = ?", (json.dumps(self.pending),))

    def save(self, tally):
        self.progress = tally.progress()
        with self.db:
            self.db.execute("UPDATE state SET progress = ?, pending = NULL", (json.dumps(self.progress),))
        self.pending = None

    def reject_drift(self):
        self.pending["kind"] = "model drift"
        with self.db:
            self.db.execute("UPDATE state SET pending = ?", (json.dumps(self.pending),))

    def tally(self, cap, instructions=None):
        tally = Tally(cap, instructions)
        for field in tally.progress():
            if field in self.progress:
                setattr(tally, field, self.progress[field])
        tally.runs = {key: [Run(**{**row, "failures": tuple(row["failures"])}) for row in rows]
                      for key, rows in tally.runs.items()}
        return tally

    def reconcile(self, charge, cases):
        if not self.pending:
            if charge is not None:
                raise library_runs.Stop("There is no interrupted operation to reconcile.", 2)
            return
        kind, config_id = self.pending["kind"], self.pending["config_id"]
        if kind == "model drift":
            raise library_runs.Stop(f"{config_id}: the reported model changed. This checkpoint cannot be resumed.", 2)
        if charge is None:
            where = (f"{self.pending['case_id']} repeat {self.pending['repeat']}"
                     if kind == "case" else "judge batch")
            raise library_runs.Stop(f"{config_id}: interrupted {where} may have been billed. Reconcile its full "
                                    "charge, then pass --interrupted-cost-usd. It will not be sent again.", 2)
        tally = self.tally(None)
        tally.spent += charge
        tally.interrupted_spent += charge
        if kind == "case":
            case = next(case for case in cases if case["id"] == self.pending["case_id"])
            tally.runs.setdefault(config_id, []).append(
                Run(case["id"], case.get("category"), self.pending["repeat"], False,
                    failures=("interrupted; reconciled without resending",), outcome=scoring_contract.ERROR_INCOMPLETE))
        else:
            tally.judge_spent += charge
        self.save(tally)


def remaining_work(experiment, cases, prices, tally):
    """Remaining conversations, agent call upper bounds by pacing key, and likely cost. The cost starts from what
    the cap has already counted: recorded spend plus the ceiling counted for calls that named no model or tokens."""
    tools = mode_of(experiment) == "template" and has_tools(experiment["agent"])
    calls, count, judge_batches, estimate = {}, 0, 0, tally.spent + tally.unpriced_at_most
    for config in experiment["configs"]:
        done = {(run.case_id, run.repeat) for run in tally.runs.get(config["id"], [])}
        pending = [case for repeat in range(1, experiment["repeats"] + 1) for case in cases
                   if (case["id"], repeat) not in done]
        if not pending:
            continue
        count += len(pending)
        turns = sum(len(case_turns(case)) for case in pending)
        key = (f"agent:{experiment['deployed_agent']['name']}" if mode_of(experiment) == "deployed"
               else config["model"])
        calls[key] = calls.get(key, 0) + turns * (MAX_CALLS_PER_TURN if tools else 1)
        estimate += per_call_cost(config, prices) * turns * (2 if tools else 1)
        if experiment["judge"]:
            estimate += len(pending) * judge_scoring.estimate(prices, experiment["judge"]["deployment"],
                                                              evaluators=len(judge_scoring.runnable(experiment["judge"])))
            judge_batches += (len(pending) + judge_scoring.BATCH_SIZE - 1) // judge_scoring.BATCH_SIZE
    return count, calls, judge_batches, estimate


# --- the experiment definition -----------------------------------------------------------------------------------

def _config(entry, index, default_agent, problems, deployed):
    where = f"configs[{index}]"
    if not isinstance(entry, dict):
        problems.append(f"{where}: must be an object")
        return None
    for key in sorted(set(entry) - set(CONFIG_FIELDS)):
        problems.append(f"{where}: unknown key {key!r}")
    config = {"id": entry.get("id"), "label": None, "agent": default_agent, "model": entry.get("model"),
              "router": None, "reasoning_effort": None, "instructions_version": None, "tools": [],
              "snapshots": None, "idle_timeout_minutes": None, "router_models": [], "agent_version": None}
    config.update({key: entry[key] for key in CONFIG_FIELDS if key in entry})
    config["deployed"] = deployed
    if not isinstance(config["id"], str) or not er.SLUG.fullmatch(config["id"]):
        problems.append(f"{where}: id must be lowercase letters, digits, '.', '_' or '-'")
    config["label"] = config["label"] or config["id"]
    if config["model"] is None and deployed:
        pass  # a deployed agent has its own model; naming it only lets the plan price the run
    elif not isinstance(config["model"], str) or not DEPLOYMENT_NAME.fullmatch(config["model"]):
        problems.append(f"{where}: model must be a deployment name")
    if config["reasoning_effort"] not in EFFORTS:
        problems.append(f"{where}: reasoning_effort must be one of {', '.join(str(e) for e in EFFORTS)}")
    version = config["agent_version"]
    if version is not None and (not isinstance(version, str) or not VERSION_NAME.fullmatch(version)):
        problems.append(f"{where}: agent_version must be a version name such as 3")
    instructions = config["instructions_version"]
    if instructions is not None and (not isinstance(instructions, str) or not VERSION_NAME.fullmatch(instructions)):
        problems.append(f"{where}: instructions_version must be 'current' or the name of a folder in .agent_configs")
    router = config["router"]
    if router is not None:
        if not isinstance(router, dict) or set(router) - {"mode", "profile"}:
            problems.append(f"{where}: router must be null or an object with mode and profile")
        elif not is_router(config["model"]):
            problems.append(f"{where}: router settings need a model-router deployment, not {config['model']!r}")
        elif router.get("profile") is not None and not PIN.fullmatch(str(router["profile"])):
            problems.append(f"{where}: router.profile must be null or 'pin:<model>'")
        else:
            config["router"] = {"mode": router.get("mode"), "profile": router.get("profile")}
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
    deployed = _deployed_agent(data.get("deployed_agent"), problems)
    if agent is None and deployed:
        agent = deployed["name"]
    if not isinstance(agent, str) or not agent.strip():
        problems.append("agent is required (a library agent id such as customer-support-escalation, or the "
                        "name of the cases' agent when deployed_agent is given)")
    folder = _agent_folder(data.get("agent_folder"), problems)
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
        configs = [c for c in (_config(entry, i, agent, problems, deployed is not None)
                               for i, entry in enumerate(raw_configs)) if c]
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
        elif not set(judge) <= {"deployment", "evaluators"}:
            problems.append("judge only accepts deployment and evaluators")
        else:
            problems.extend(judge_scoring.problems(judge))
    order = data.get("run_order", SEQUENTIAL if judge is not None else INTERLEAVED)
    if order not in (INTERLEAVED, SEQUENTIAL):
        problems.append("run_order must be interleaved or sequential")
    elif order == INTERLEAVED and judge is not None:
        problems.append("run_order interleaved can't be used with a judge yet: judge batches are per config, and "
                        "their cost is checked before the next config starts. Use sequential.")
    problems += floor_problems(data.get("thresholds"))
    try:
        limits = thresholds_from(data.get("thresholds"))
    except ValueError as error:
        problems.append(str(error))
        limits = None
    if problems:
        raise er.ReportError(problems, where)
    return {"experiment_id": experiment_id, "title": data.get("title") or experiment_id, "agent": agent,
            "deployed_agent": deployed, "agent_folder": folder,
            "dataset": dataset, "baseline_config_id": data["baseline_config_id"], "repeats": repeats,
            "configs": configs, "thresholds": limits, "judge": judge, "run_order": order,
            "notes": list(data.get("notes") or [])}


def _deployed_agent(value, problems):
    """The checked `deployed_agent` reference: {"name", "version"}, or None when the experiment has none."""
    if value is None:
        return None
    if not isinstance(value, dict):
        problems.append("deployed_agent must be an object like {\"name\": \"my-agent\"}")
        return None
    for key in sorted(set(value) - set(DEPLOYED_FIELDS)):
        problems.append(f"deployed_agent: unknown key {key!r}")
    name, version = value.get("name"), value.get("version")
    if not isinstance(name, str) or not AGENT_NAME.fullmatch(name):
        problems.append("deployed_agent.name must be the agent's name: letters, digits, '-' or '_'")
    if version is not None and (not isinstance(version, str) or not VERSION_NAME.fullmatch(version)):
        problems.append("deployed_agent.version must be a version name such as 3, or left out for the latest")
    return {"name": name, "version": version}


def _agent_folder(value, problems):
    """The checked `agent_folder`: a path inside the repository, written with forward slashes."""
    if value is None:
        return None
    parts = value.replace("\\", "/").split("/") if isinstance(value, str) else []
    if not parts or not all(part and part not in (".", "..") and ":" not in part for part in parts) or value.startswith(("/", "\\")):
        problems.append("agent_folder must be a folder inside this repository, like hosted-agents/my-agent")
        return None
    return "/".join(parts)


# --- the instructions of an agent folder --------------------------------------------------------------------------

def mode_of(experiment):
    """How `run` would drive the experiment: "deployed", "folder", "route" or "template"."""
    if experiment.get("deployed_agent"):
        return "deployed"
    if experiment.get("agent_folder"):
        return "folder"
    return "route" if experiment["agent"] == ROUTE_AGENT else "template"


def instructions_path(experiment, version):
    """Where a version's instructions live in the agent folder. `current` is instructions.md itself."""
    folder = REPO_ROOT / experiment["agent_folder"]
    if version in (None, CURRENT_VERSION):
        return folder / "instructions.md"
    return folder / ".agent_configs" / version / "instructions.md"


def read_instructions(experiment, version):
    """(label, text) for one instruction version, or raise ValueError saying what is wrong, in plain words.

    The label is what the report records: the version and the first 12 characters of the text's digest.
    """
    name = version or CURRENT_VERSION
    path = instructions_path(experiment, version)
    where = path.relative_to(REPO_ROOT).as_posix() if path.is_relative_to(REPO_ROOT) else path.name
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise ValueError(f"instructions version {name!r}: can't read {where}") from None
    if not text.strip():
        raise ValueError(f"instructions version {name!r}: {where} is empty")
    if len(text) > MAX_INSTRUCTIONS_CHARS:
        raise ValueError(f"instructions version {name!r}: {where} is over {MAX_INSTRUCTIONS_CHARS:,} characters")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return f"{name}@sha256:{digest[:12]}", text


def resolve_instructions(experiment):
    """({config id: (label, text)}, problems) for an agent-folder experiment. Reads files only."""
    found, problems = {}, []
    if mode_of(experiment) != "folder":
        return found, problems
    for config in experiment["configs"]:
        try:
            found[config["id"]] = read_instructions(experiment, config["instructions_version"])
        except ValueError as error:
            problems.append(f"{config['id']}: {error}")
    return found, problems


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
    source_data = load_cases(source)
    if source_data.get("kind") == "auto-route":
        if mode_of(experiment) != "route":
            raise er.ReportError([f"{dataset_id} is an Auto-Route dataset; set \"agent\" to \"{ROUTE_AGENT}\" "
                                  "and leave out deployed_agent and agent_folder"])
        cases = list(source_data["cases"])
    else:
        cases = [case for case in source_data["cases"] if case.get("template_id") == experiment["agent"]]
    if not cases:
        known = sorted({case.get("template_id") for case in source_data["cases"]})
        hint = ""
        if mode_of(experiment) != "template" and path is None:
            hint = ("; for your own agent, give dataset.path to a cases file whose cases have "
                    f"\"template_id\": \"{experiment['agent']}\"")
        raise er.ReportError([f"no test cases for agent {experiment['agent']!r}; agents with cases: "
                              + ", ".join(str(k) for k in known) + hint])
    limit = dataset.get("limit")
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise er.ReportError(["dataset.limit must be a whole number of 1 or more"])
        cases = cases[:limit]
    wanted = dataset.get("case_ids")
    if wanted is not None:
        if not isinstance(wanted, list) or not wanted or any(not isinstance(i, str) for i in wanted):
            raise er.ReportError(["dataset.case_ids must be a non-empty list of case ids"])
        unknown = sorted(set(wanted) - {case["id"] for case in cases})
        if unknown:
            raise er.ReportError(["dataset.case_ids names cases that are not in the dataset: " + ", ".join(unknown)])
        cases = [case for case in cases if case["id"] in set(wanted)]
    return dataset_id, cases


# --- the plan --------------------------------------------------------------------------------------------------

def has_tools(template_id):
    return template_id in TEMPLATES and bool(tool_specs(create_demo_tools(template_id, PREVIEW_AGENT)))


def candidate_models(config, prices):
    """The models a config might be answered by, for pricing: itself, or what the router could pick."""
    if not config["model"]:
        return []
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


def needs_receipts(case):
    """True when a case checks the receipts of the library's simulated tools."""
    return any((turn.get("checks") or {}).get(key) not in (None, [], "") for turn in case_turns(case)
               for key in RECEIPT_CHECKS)


REPUBLISH = ("they are set when an agent is published, and measuring them means a scratch copy of the agent that "
             "has to be approved and torn down afterwards. Measure a republished copy and import its numbers.")


def run_problems(experiment, cases, *, instruction_problems=None):
    """Why `run` would refuse this experiment, in plain words. An empty list means it can go ahead."""
    problems = []
    mode = mode_of(experiment)
    if mode == "template" and experiment["agent"] not in TEMPLATES:
        problems.append(f"{experiment['agent']!r} is not a library agent. Without `deployed_agent` or `agent_folder`, "
                        "`run` only drives the Lab's library agents.")
    if mode == "deployed" and experiment.get("agent_folder"):
        problems.append("agent_folder and deployed_agent can't be used together: a deployed agent runs the "
                        "instructions it was published with.")
    for config in experiment["configs"]:
        for field, why in (("snapshots", "memory snapshots"), ("idle_timeout_minutes", "the idle timeout")):
            if config[field] is not None:
                problems.append(f"{config['id']}: `run` cannot change {why}; {REPUBLISH}")
        if mode != "folder" and config["instructions_version"] is not None:
            problems.append(f"{config['id']}: instructions_version needs agent_folder, the agent's folder with "
                            "instructions.md. `run` never edits instructions.md.")
        if mode != "deployed" and config["agent_version"] is not None:
            problems.append(f"{config['id']}: agent_version needs deployed_agent.")
        if mode == "deployed":
            for field, why in (("router", "the model router's controls"), ("reasoning_effort", "the reasoning effort"),
                               ("router_models", "the router's model list")):
                if config[field]:
                    problems.append(f"{config['id']}: `run` cannot change {why} of a deployed agent; it keeps the "
                                    "settings it was published with. Compare versions with agent_version instead.")
    problems += (resolve_instructions(experiment)[1] if instruction_problems is None else instruction_problems)
    if mode in ("deployed", "folder"):
        blind = [case["id"] for case in cases if needs_receipts(case)]
        if blind:
            problems.append("these cases check tool receipts, which only the library's own agents produce: "
                            + ", ".join(blind))
    if len(cases) * experiment["repeats"] * len(experiment["configs"]) > MAX_RUNS:
        problems.append(f"more than {MAX_RUNS} runs; use fewer configs, cases or repeats")
    return problems


def agent_label(experiment, config):
    """The agent named in the report: the library agent, or the deployed agent with its version."""
    deployed = experiment.get("deployed_agent")
    if not deployed:
        return experiment["agent"]
    version = config["agent_version"] or deployed["version"]
    return f"{deployed['name']}@{version}" if version else deployed["name"]


def build_plan(experiment, cases, prices):
    mode = mode_of(experiment)
    tools = mode == "template" and has_tools(experiment["agent"])
    turns_per_repeat = len(cases) if mode == "route" else sum(len(case_turns(case)) for case in cases)
    configs, total = [], {"runs": 0, "calls_likely": 0, "calls_most": 0, "cost_likely": 0.0, "cost_most": 0.0}
    unpriced = []
    instructions, instruction_problems = resolve_instructions(experiment)
    deployment = (experiment["judge"] or {}).get("deployment")
    scored_by = judge_scoring.runnable(experiment["judge"]) if deployment else []
    judge_price = judge_scoring.estimate(prices, deployment, evaluators=len(scored_by)) if deployment else None
    for config in experiment["configs"]:
        runs = len(cases) * experiment["repeats"]
        turns = turns_per_repeat * experiment["repeats"]
        calls_likely, calls_most = turns * (2 if tools else 1), turns * (MAX_CALLS_PER_TURN if tools else 1)
        each = per_call_cost(config, prices)
        entry = {"id": config["id"], "label": config["label"], "model": config["model"] or AGENT_MODEL, "runs": runs,
                 "turns": turns, "calls_likely": calls_likely, "calls_most": calls_most,
                 "cost_likely_usd": None if each is None else each * calls_likely,
                 "cost_most_usd": None if each is None else each * calls_most,
                 "priced_as": candidate_models(config, prices)}
        if mode == "deployed":
            entry["agent"] = agent_label(experiment, config)
        if config["id"] in instructions:
            entry["instructions"] = instructions[config["id"]][0]
        configs.append(entry)
        total["runs"] += runs
        total["calls_likely"] += calls_likely
        total["calls_most"] += calls_most
        if each is None:
            unpriced.append(config["id"])
        else:
            total["cost_likely"] += entry["cost_likely_usd"]
            total["cost_most"] += entry["cost_most_usd"]
    judge = None
    if deployment:
        judge_calls = total["runs"] * len(scored_by)
        judge_cost = total["runs"] * judge_price if judge_price is not None else None
        judge = {"deployment": deployment, "calls": judge_calls, "cost_usd": judge_cost,
                 "evaluators": [e.service_name for e in scored_by],
                 "unavailable": {e.key: e.unavailable_reason() for e in judge_scoring.chosen(experiment["judge"])
                                 if e.unavailable_reason()},
                 "also_a_config_model": sorted({c["id"] for c in experiment["configs"] if c["model"] == deployment})}
        if judge_cost is None:
            unpriced.append(f"judge deployment {deployment}")
        else:
            total["cost_likely"] += judge_cost
            total["cost_most"] += judge_cost
    if unpriced:
        total["cost_likely"] = total["cost_most"] = None
    return {"experiment_id": experiment["experiment_id"], "agent": experiment["agent"], "mode": mode,
            "cases": len(cases),
            "repeats": experiment["repeats"], "configs": configs, "total": total, "unpriced": unpriced,
            "judge": judge,
            "prices": {key: prices.get(key) for key in ("retrieved_on", "region", "deployment_type")},
            "router_fee": any(is_router(c["model"]) for c in experiment["configs"]),
            "run_problems": run_problems(experiment, cases, instruction_problems=instruction_problems)}


def _usd(value):
    return "unknown" if value is None else f"${value:,.2f}"


def plan_lines(plan):
    lines = [f"Plan for experiment {plan['experiment_id']} on {plan['agent']} (nothing has been sent):", "",
             f"  {len(plan['configs'])} configs x {plan['cases']} cases x {plan['repeats']} repeats = "
             f"{plan['total']['runs']} conversations", ""]
    how = {"deployed": "  runs the deployed agent by reference; it keeps its own instructions, tools and model",
           "folder": "  runs the agent folder's instructions on each config's model, as plain chat (no tools)",
           "route": "  sends each case to the router's triage step on each config's model; the specialists do not run"}
    if plan.get("mode") in how:
        lines[1:1] = [how[plan["mode"]]]
    for entry in plan["configs"]:
        priced = ", ".join(entry["priced_as"]) if len(entry["priced_as"]) < 4 else f"the dearest of {len(entry['priced_as'])} models"
        lines.append(f"  {entry['id']:<28} {entry['model']:<18} {entry['runs']:>4} runs, {entry['calls_likely']:>5} model calls "
                     f"(up to {entry['calls_most']}), about {_usd(entry['cost_likely_usd'])} "
                     f"(up to {_usd(entry['cost_most_usd'])}; priced as {priced or 'nothing'})")
        if "agent" in entry:
            lines.append(f"    agent {entry['agent']}")
        if "instructions" in entry:
            lines.append(f"    instructions {entry['instructions']}")
    total = plan["total"]
    lines += ["", f"  agent model calls: about {total['calls_likely']}, at most {total['calls_most']}"]
    if (judge := plan["judge"]) is not None:
        lines.append(f"  judge: up to {judge['calls']} Foundry evaluator calls ({', '.join(judge['evaluators'])}) on "
                     f"{judge['deployment']}, about {_usd(judge['cost_usd'])} included below "
                     f"({judge_scoring.INPUT_TOKENS:,} input and {judge_scoring.OUTPUT_TOKENS:,} output tokens a call). "
                     "Evaluator scores are separate columns; they don't change pass rates or verdicts.")
        lines += [f"  judge: {key} is unavailable: it {why}" for key, why in judge["unavailable"].items()]
        if judge["also_a_config_model"]:
            lines.append(f"  warning: the judge {judge['deployment']} is also the model of "
                         f"{', '.join(judge['also_a_config_model'])}; a judge may favor answers from its own model.")
    lines += [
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


def agent_reference(experiment, config):
    """The reference that makes a request go to the deployed agent: its name, and a version when one is set."""
    deployed = experiment["deployed_agent"]
    reference = {"name": deployed["name"], "type": "agent_reference"}
    version = config["agent_version"] or deployed["version"]
    if version:
        reference["version"] = version
    return reference


def config_options(experiment, config, instructions=None):
    """What every request of a config carries, on top of the input.

    A deployed agent is called by reference, with no model or instructions: it answers with what it was published
    with. An agent folder's instructions, or the router's triage instructions, go to the config's model deployment
    as a plain Responses call.
    """
    mode = mode_of(experiment)
    if mode == "deployed":
        reference = agent_reference(experiment, config)
        return {"store": False, "extra_body": {"agent_reference": reference}, "pace_key": f"agent:{reference['name']}"}
    if mode in ("folder", "route"):
        return {"model": config["model"], "instructions": instructions, "store": False, **request_options(config)}
    return request_options(config)


class ConfiguredClient:
    """Wraps the paced client so every request carries one config's settings, and remembers what it was told."""

    def __init__(self, inner, options, agent_name=None):
        self.responses = self
        self.inner, self.options, self.calls, self.agent_name = inner, options, [], agent_name
        # Time to first token of this conversation's first model call, when it was streamed and wrote text first.
        self.first_reply_seconds = None

    @property
    def seconds(self):
        return self.inner.seconds

    @seconds.setter
    def seconds(self, value):
        self.inner.seconds = value

    @property
    def retries(self):
        return getattr(self.inner, "retries", 0)

    @retries.setter
    def retries(self, value):
        self.inner.retries = value

    async def create(self, **options):
        try:
            response = await self.inner.create(**{**options, **self.options})
        except library_runs.FilterRejected:
            raise ContentFilterBlocked("content_filter") from None
        except library_runs.ReplyBroke:
            # One reply broke off mid-stream: ConfigRun scores that question by its outcome and goes on. It may be
            # billed with no usage reported, so it is kept as an unpriced call rather than counted as free.
            self.calls.append(usage_record(None, agent_name=self.agent_name))
            raise
        except library_runs.Stop as stop:
            raise Aborted(str(stop), stop.code) from None
        if not self.calls:
            self.first_reply_seconds = getattr(self.inner, "first_token_seconds", None)
        self.calls.extend(usage_records(response, agent_name=self.agent_name))
        return response


def answering_model(calls):
    """The model that wrote a run's final answer: the last call whose reported model is not a router name."""
    return next((call["reported_model"] for call in reversed(calls)
                 if call["reported_model"] and not is_router(call["reported_model"])), None)


def _priced_as(config, call, answering):
    """The model a call is priced at, and whether that stands in for the router's own name.

    A routed call that returns tool calls reports the router's name, not the model it picked, so it is priced
    at the model that answered in the same run. A deployed agent is priced at the model it reported, or else at
    the model the definition says it uses.
    """
    if config["deployed"]:
        return call["reported_model"] or config["model"], False
    if not is_router(config["model"]):
        return config["model"], False
    reported = call["reported_model"]
    if is_router(reported) and answering:
        return answering, True
    return reported, False


def _call_cost(prices, config, call, answering=None):
    model, _ = _priced_as(config, call, answering)
    return run_cost(prices, model, call["input_tokens"], call["cached_tokens"], call["output_tokens"],
                    routed=is_router(config["model"]))


def _cap_cost(prices, config, call, answering=None):
    """What a call counts against the cost cap. A call with no cached-token count has no cost, but still counts at
    its upper bound: priced as if none of its input was cached, since cached input is never dearer."""
    cost = _call_cost(prices, config, call, answering)
    if cost is None and call["cached_tokens"] is None:
        cost = _call_cost(prices, config, {**call, "cached_tokens": 0}, answering)
    return cost


def _pinned(config):
    match = PIN.fullmatch(str((config.get("router") or {}).get("profile") or ""))
    return match.group(1) if match else None


def _ceiling_candidates(config):
    """The models a routed call of this config can have been answered by, when that is known: a pinned model or the
    experiment's declared router_models. None otherwise (pricing.CEILING_ASSUMPTION)."""
    pinned = _pinned(config)
    return [pinned] if pinned else list(config.get("router_models") or []) or None


def _names_model(call):
    model = call["reported_model"]
    return isinstance(model, str) and bool(model) and not is_router(model)


def _routed_ceiling(prices, config, call):
    """The most one routed call that named no model can have cost, bounded on its own: other calls of the same
    conversation can be routed elsewhere, so the model that answered is not assumed. None without token counts."""
    return call_cost_at_most(prices, config["model"], {**call, "reported_model": None},
                             candidates=_ceiling_candidates(config))


def _no_usage_reserve(prices, config):
    """What a call that reported no token counts at all (a reply that broke off) counts against the cap: one call
    of the estimate's size at the dearest model it can have used, as the Lab counts its worst case. None when no
    such model has a price."""
    routed = is_router(config["model"])
    models = ceiling_models(prices, _ceiling_candidates(config)) if routed else [config["model"]]
    costs = [run_cost(prices, model, CALL_INPUT_TOKENS, 0, CALL_OUTPUT_TOKENS, routed=routed) for model in models]
    return None if not costs or None in costs else max(costs)


def unpriced_reason(prices, config, call, answering=None):
    """Why a model call could not be priced, in a few words, or None when it could.

    `answering` is `answering_model` for the run the call belongs to.
    """
    if _call_cost(prices, config, call, answering) is not None:
        return None
    if call["input_tokens"] is None or call["output_tokens"] is None:
        return "no token counts reported"
    if call["cached_tokens"] is None and _cap_cost(prices, config, call, answering) is not None:
        return NO_CACHED_COUNT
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

    def __init__(self, cap, instructions=None, checkpoint=None):
        self.runs, self.spent, self.cap = {}, 0.0, cap
        self.instructions = instructions or {}
        self.priced, self.unpriced, self.substituted = {}, {}, {}
        self.judge_spent, self.judge_unconfirmed, self.judged, self.judge_receipts = 0.0, 0.0, {}, []
        self.pending_judge, self.models, self.interrupted_spent = {}, {}, 0.0
        # What the cap counts beyond spend for calls whose own model or tokens weren't reported: their ceiling.
        self.unpriced_at_most = 0.0
        # The first usage that could neither be priced nor bounded; a capped run stops on it.
        self.unbounded = None
        self.checkpoint = checkpoint
        self.transcripts = []

    def progress(self):
        return {
            "runs": {key: [{**asdict(run), "failures": ["; ".join(run.failures)[:REASON_LIMIT]] if run.failures else []}
                           for run in rows] for key, rows in self.runs.items()},
            **{name: getattr(self, name) for name in (
                "spent", "priced", "unpriced", "substituted", "judge_spent", "judged", "judge_receipts",
                "pending_judge", "models", "interrupted_spent", "unpriced_at_most")},
        }

    def observe_models(self, config, calls):
        if not self.checkpoint:
            return
        seen = self.models.setdefault(config["id"], {})
        dynamic = is_router(config["model"]) and not (config.get("router") or {}).get("profile")
        for call in calls:
            model = call["reported_model"]
            if not model or is_router(model):
                continue
            key = MODEL_DATE.sub("", model) if dynamic else "deployment"
            previous = seen.setdefault(key, model)
            if previous != model:
                self.checkpoint.reject_drift()
                raise Aborted(f"{config['id']}: the reported model changed from {previous} to {model}. "
                              "No further calls were sent; the checkpoint cannot be resumed.")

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

    def blocked_runs(self):
        """How many runs the platform's content filter rejected before the agent answered."""
        return sum(run.blocked for rows in self.runs.values() for run in rows)

    def check_cap(self, reserved=0.0, *, action=None):
        if self.cap is None:
            return
        counted = self.spent + self.unpriced_at_most
        if action and counted + reserved > self.cap:
            raise Aborted(f"The remaining cost cap cannot cover {action} (about ${reserved:,.4f}). "
                          "No judge batch was sent.")
        if counted >= self.cap:
            raise Aborted(f"The cost cap of ${self.cap:,.2f} was reached (about ${self.spent:,.2f} spent"
                          + (f", and up to ${self.unpriced_at_most:,.2f} for calls that named no model or no tokens"
                             if self.unpriced_at_most else "") + "). "
                          "The runs finished so far were saved.")


def judge_batch(judge, config_id, batch, prices, tally, log):
    rows = [row for _, row in batch]
    reserved = judge_scoring.estimate(prices, judge.deployment, rows, evaluators=len(judge.evaluators))
    tally.check_cap(reserved, action=f"{config_id}'s next judge batch")
    if tally.checkpoint:
        tally.checkpoint.begin("judge", config_id)
    receipt = {"config_id": config_id, "eval_id": judge.eval_id}
    tally.judge_receipts.append(receipt)
    try:
        results = judge.score(f"{config_id}-batch-{len(tally.judge_receipts)}", rows, receipt)
    except library_runs.Stop as error:
        raise Aborted(f"{error} Evaluation {judge.eval_id}; no further billable calls were sent.", error.code) from error
    finally:
        usage = receipt.pop("judge_usage", None)
        actual = judge_scoring.usage_cost(prices, judge.deployment, usage)
        if actual is None:
            tally.judge_unconfirmed += reserved
        else:
            tally.spent += actual
            tally.judge_spent += actual
    if actual is None:
        raise Aborted(f"Foundry did not report priceable usage for judge run {receipt['run_id']}. "
                      "Its spend is unknown; no further billable calls were sent.")
    for run, row in batch:
        entry = results.get(row["item"]["case_id"], {})
        run.evaluator_scores = {e.key: judge_scoring.score_of(entry.get(e.key), e) for e in judge.evaluators}
        run.judge_score = run.evaluator_scores.get(judge_scoring.EVALUATOR.key)
        if tally.checkpoint:
            tally.pending_judge[config_id].remove(row["item"]["case_id"])
    scored = sum(all(score is not None for score in run.evaluator_scores.values()) for run, _ in batch)
    tally.judged[config_id] = tally.judged.get(config_id, 0) + len(batch)
    if tally.checkpoint:
        tally.checkpoint.save(tally)
    log(f"  {config_id}: judge scored {scored}/{len(batch)} answers (about ${actual:,.4f}, "
        f"Foundry run {receipt['run_id']}).")
    tally.check_cap()


async def chat_run(client, case, repeat):
    """One run of one case as plain Responses calls: no tools, so no receipts. Returns the row to score.

    It keeps the same stop rules as the library's own runs: a blocked, incomplete or empty reply, or a reply with
    no token counts, ends the run as a failure instead of being scored.
    """
    client.seconds = 0.0
    messages, turns, usage = [], [], []
    for turn_case in case_turns(case):
        prompt = case_input(turn_case)
        messages.append({"role": "user", "content": prompt})
        before = len(client.calls)
        response = await client.responses.create(input=[dict(message) for message in messages])
        if response_content_filtered(response):
            raise ContentFilterBlocked("content_filter")
        text = getattr(response, "output_text", None)
        where = f"{case['id']} run {repeat}"
        if getattr(response, "status", None) != "completed" or not isinstance(text, str) or not text.strip():
            raise library_runs.Stop(f"{where}: the model's reply was {getattr(response, 'status', None)!r}, so it "
                                    "wasn't saved. Run the same command again to retry.",
                                    outcome=library_runs.reply_outcome(getattr(response, "status", None)))
        usage.extend(client.calls[before:])
        total = summarize_usage(client.calls[before:])
        if total is None or total["input_tokens"] is None or total["output_tokens"] is None:
            raise library_runs.Stop(f"{where}: Foundry didn't report token counts, so its cost can't be recorded.",
                                    outcome=scoring_contract.ERROR_INCOMPLETE)
        turns.append({"input": prompt, "text": text, "receipts": []})
        messages.append({"role": "assistant", "content": text})
    total = summarize_usage(usage)
    # A missing cached count stays unknown, and so does the cost it decides.
    cached = total["cached_tokens"]
    if cached is not None and cached > total["input_tokens"]:
        raise library_runs.Stop(f"{case['id']} run {repeat}: Foundry reported more cached tokens than input tokens.",
                                outcome=scoring_contract.ERROR_INCOMPLETE)
    row = {"text": turns[0]["text"], "receipts": [], "input_tokens": total["input_tokens"], "cached_tokens": cached,
           "output_tokens": total["output_tokens"], "seconds": round(client.seconds, 1)}
    if case.get("follow_ups"):
        row["turns"] = turns
    return row


def route_specialists():
    """The specialists the Lab's router can pick, from workbench/agents.json."""
    return intent_router.eligible_specialists({agent["id"]: agent for agent in arc.load_flagship_agents()})


def route_prompt(case):
    """What the router sees of a case: its leading excerpt only, as in the Lab."""
    excerpt = intent_router.extract_intent_excerpt(case["input"])
    if not excerpt:
        raise library_runs.Stop(f"{case['id']}: the case has no text to route.")
    return {"id": case["id"], "template_id": ROUTE_AGENT, "input": excerpt}


def score_route_row(case, row):
    """Score the router's reply to one Auto-Route case.

    A clarify case is scored on the reply the Lab would show, with `screen_clarify_response` and the case's
    optional `forbidden_patterns`.
    """
    specialists = route_specialists()
    outcome = intent_router.parse_triage_outcome(row["text"], {agent["id"] for agent in specialists})
    reply = (intent_router.build_clarification_reply(specialists, outcome.clarifying_question)
             if outcome.action == "clarify" else "")
    return arc.score_route_case(case, outcome.action, list(outcome.agent_ids), reply, specialists)


async def run_config(config, experiment, cases, prices, client, *, today, tally, log, judge, require_priced):
    """All repeats of all cases for one config. Finished runs go on `tally` as they complete."""
    policy = config_run(config, experiment, cases, prices, client, today=today, tally=tally, log=log, judge=judge,
                        require_priced=require_priced)
    await runner.run_cases(cases, policy.ask, policy.score, policy=policy, repeats=experiment["repeats"],
                           finished={(run.case_id, run.repeat) for run in policy.runs})
    policy.flush_judge()


def run_order(config_ids, case_id, repeat, seed=RUN_ORDER_SEED):
    """The order the configs answer one case in one repeat: shuffled with a seed, so it is the same on every run
    and a resumed run, yet no config always goes first. Interleaving per case spreads any change in service load
    over every config instead of landing on whichever ran during it."""
    order = list(config_ids)
    random.Random(f"{seed}:{repeat}:{case_id}").shuffle(order)  # noqa: S311 - run order, not cryptography
    return order


def config_run(config, experiment, cases, prices, client, *, today, tally, log, judge, require_priced):
    """The `ConfigRun` policy, with its client, that asks this config's questions."""
    template_id = experiment["agent"]
    mode = mode_of(experiment)
    if mode == "template":
        item = library_runs.Item(template_id, TEMPLATES[template_id]["model_profile"], cases,
                                 scorecards.instructions_digest(template_id), config["model"], "experiment")
        wrapped = ConfiguredClient(client, request_options(config))
    else:
        if mode == "route":
            text = intent_router.build_triage_instructions(route_specialists())
        elif mode == "folder":
            text = tally.instructions[config["id"]][1]
        else:
            text = None
        deployed = experiment["deployed_agent"]
        wrapped = ConfiguredClient(client, config_options(experiment, config, text),
                                   deployed["name"] if deployed else None)
    return ConfigRun(config, mode, item if mode == "template" else None, wrapped, prices, tally, log=log,
                     judge=judge, require_priced=require_priced, today=today)


class ConfigRun(runner.Policy):
    """One config's rules on the shared run loop (benchmark_core.runner): checkpoints, spend against the cap, the
    transcripts and the judge batches. A run that stopped on its own (a Stop or a content-filter block) is scored as
    its classified outcome; an Aborted stops the whole experiment."""

    passes = (Aborted,)
    classifies = (library_runs.Stop, ContentFilterBlocked)

    def __init__(self, config, mode, item, wrapped, prices, tally, *, log, judge, require_priced, today):
        self.config, self.mode, self.item, self.wrapped, self.prices = config, mode, item, wrapped, prices
        self.tally, self.log, self.judge, self.require_priced, self.today = tally, log, judge, require_priced, today
        self.routed = is_router(config["model"])
        self.runs = tally.runs.setdefault(config["id"], [])
        self.batch = []

    def before(self, case, repeat):
        # Before anything is sent, so a resumed run already at its cap (spend plus counted ceilings) sends nothing.
        self.tally.check_cap()
        if self.tally.checkpoint:
            self.tally.checkpoint.begin("case", self.config["id"], case["id"], repeat)
        self.wrapped.calls.clear()
        self.wrapped.retries = 0
        self.wrapped.first_reply_seconds = None
        return None

    async def ask(self, case, repeat):
        try:
            if self.mode == "template":
                return await library_runs.record_run(self.item, case, repeat, self.wrapped, self.today)
            return await chat_run(self.wrapped, route_prompt(case) if self.mode == "route" else case, repeat)
        except Aborted:
            self.account()
            raise

    def score(self, attempt):
        case, repeat, config = attempt.case, attempt.repeat, self.config
        run = Run(case_id=case["id"], category=case.get("category"), repeat=repeat, passed=False,
                  retries=self.wrapped.retries)
        if attempt.answered:
            row = attempt.reply
            passed, failures = score_route_row(case, row) if self.mode == "route" else score_record(case, row)
            run.passed, run.failures = bool(passed), tuple(failures)
            run.seconds = row["seconds"]
            # Only the conversation's first call is timed to its first token; a tool call first leaves it unmeasured.
            run.first_reply_seconds = self.wrapped.first_reply_seconds
            run.input_tokens, run.cached_tokens, run.output_tokens = (row["input_tokens"], row["cached_tokens"],
                                                                     row["output_tokens"])
            run.routed_model = _picked(self.wrapped.calls) if self.routed else None
            self.tally.transcripts.append({"config_id": config["id"], "case_id": case["id"], "repeat": repeat,
                                           "passed": run.passed, "failures": list(run.failures),
                                           "routed_model": run.routed_model,
                                           "turns": row.get("turns") or [{"text": row.get("text"),
                                                                          "receipts": row.get("receipts")}]})
        else:
            run.outcome = attempt.failure.outcome
            run.blocked = attempt.failure.outcome == scoring_contract.BLOCKED
            run.failures = (BLOCKED_REASON,) if run.blocked else (_reason(attempt.error),)
        self.account(run if attempt.answered else None)
        return run

    def account(self, finished=None):
        """Price this attempt's calls, count them against the cap and check the reported models."""
        config, calls = self.config, self.wrapped.calls
        answering = answering_model(calls) if self.routed else None
        costs = [_call_cost(self.prices, config, call, answering) for call in calls]
        if finished is not None:
            finished.cost_usd = None if not costs or None in costs else sum(costs)
        pinned = _pinned(config)
        for call in calls:
            reason = unpriced_reason(self.prices, config, call, answering)
            counted = _cap_cost(self.prices, config, call, answering)
            ceiling = None
            if self.routed and not pinned and not _names_model(call):
                # A tool round that named only the router is priced at the model that answered, but it may have been
                # routed elsewhere, so the cap counts its own ceiling.
                ceiling = _routed_ceiling(self.prices, config, call)
            elif counted is None and reason and self.routed and not _names_model(call):
                ceiling = _routed_ceiling(self.prices, config, call)
            if ceiling is None and counted is None and (call["input_tokens"] is None or call["output_tokens"] is None):
                ceiling = _no_usage_reserve(self.prices, config)
            if ceiling is None and counted is None and self.tally.unbounded is None:
                self.tally.unbounded = f"{config['id']}: {reason or 'no price'}"
            margin = max(0.0, ceiling - (counted or 0.0)) if ceiling is not None else 0.0
            self.tally.unpriced_at_most += margin
            if self.tally.record_call(config["id"], reason, _priced_as(config, call, answering)[1]):
                self.log(f"  {config['id']}: {reason}. "
                         + ("These calls have no cost in the report, but count against the cap as if none of "
                            "their input was cached." if reason == NO_CACHED_COUNT
                            else "These calls have no cost in the report and are not in the spend, but count against "
                            "the cap at the most they can have cost." if ceiling is not None
                            else "Calls like this can't be priced or bounded, so a capped run stops."))
        self.tally.spent += sum(cost for call in calls
                                if (cost := _cap_cost(self.prices, config, call, answering)) is not None)
        self.tally.observe_models(config, calls)

    def after(self, attempt):
        run, case, repeat, tally, config_id = attempt.scored, attempt.case, attempt.repeat, self.tally, self.config["id"]
        self.runs.append(run)
        if tally.checkpoint:
            if self.judge is not None and attempt.answered:
                tally.pending_judge.setdefault(config_id, []).append(f"{repeat}:{case['id']}")
            tally.checkpoint.save(tally)
        outcome = "BLOCKED by the content filter" if run.blocked else "pass" if run.passed else "FAIL"
        self.log(f"  {config_id}: repeat {repeat}, {case['id']}: {outcome}")
        tally.check_cap()
        if tally.cap is not None and tally.unbounded:
            raise Aborted(f"{tally.unbounded}. Foundry reported usage that can be neither priced nor bounded, so the "
                          "cost cap can't be kept; no further billable calls were sent.")
        if self.require_priced and tally.unpriced_calls(config_id):
            raise Aborted("Agent spend is unknown; no further billable calls were sent.")
        if self.judge is not None and attempt.answered:
            prompt = case_input(route_prompt(case) if self.mode == "route" else case)
            self.batch.append((run, judge_scoring.evaluation_row(case["id"], repeat, prompt, attempt.reply)))
            if len(self.batch) == judge_scoring.BATCH_SIZE:
                self.flush_judge()
        return None

    def flush_judge(self):
        if self.batch:
            judge_batch(self.judge, self.config["id"], self.batch, self.prices, self.tally, self.log)
            self.batch.clear()


async def run_experiment(experiment, cases, prices, client, *, today, max_cost_usd, log, judge=None,
                         require_priced=False, checkpoint=None):
    """Run every config on every case and return the `Tally`. If it stops early, the tally is on the exception.

    With run_order "interleaved" the configs take turns case by case, in the order `run_order` gives; with
    "sequential" each config answers everything before the next starts.
    """
    instructions, problems = resolve_instructions(experiment)
    if problems:
        raise er.ReportError(problems)
    tally = checkpoint.tally(max_cost_usd, instructions) if checkpoint else Tally(max_cost_usd, instructions)
    tally.checkpoint = checkpoint
    try:
        if experiment.get("run_order", SEQUENTIAL) == SEQUENTIAL:
            for config in experiment["configs"]:
                log(f"Running {config['id']} ({config['model'] or agent_label(experiment, config)})")
                await run_config(config, experiment, cases, prices, client, today=today, tally=tally, log=log,
                                 judge=judge, require_priced=require_priced or judge is not None)
            return tally
        policies = {}
        for config in experiment["configs"]:
            log(f"Config {config['id']}: {config['model'] or agent_label(experiment, config)}")
            policies[config["id"]] = config_run(config, experiment, cases, prices, client, today=today, tally=tally,
                                                log=log, judge=judge, require_priced=require_priced or judge is not None)
        log(f"The configs take turns on each case, in a seeded order (seed {RUN_ORDER_SEED}).")
        done = {config_id: {(run.case_id, run.repeat) for run in policy.runs} for config_id, policy in policies.items()}
        for repeat in range(1, experiment["repeats"] + 1):
            for case in cases:
                for config_id in run_order(policies, case["id"], repeat):
                    if (case["id"], repeat) not in done[config_id]:
                        policy = policies[config_id]
                        await runner.run_one(case, repeat, policy.ask, policy.score, policy=policy)
        for policy in policies.values():
            policy.flush_judge()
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
        note = f"Live run. About ${tally.spent:,.2f} of model calls at list prices."
    else:
        note = (f"Live run. About ${tally.spent:,.2f} at list prices, counting only the {priced} model calls that "
                f"could be priced. The other {unpriced} had no price and are not counted, so the real spend is higher.")
    if tally.unpriced_at_most:
        note += (f" The cost cap also counted up to ${tally.unpriced_at_most:,.2f} more for calls that didn't name "
                 "their own model or report tokens: each at the most it can have cost, with all input uncached, at "
                 "the dearest model it could have been routed to. When an experiment declares no router_models, "
                 + CEILING_ASSUMPTION[0].lower() + CEILING_ASSUMPTION[1:])
    return note


def build_report(experiment, cases, dataset_id, tally, prices, *, created_at, definition_name, mode="live",
                 model_revision=None):
    """The report for finished runs, with comparisons against the baseline.

    A config with any model call that could not be priced gets no cost at all: an average over only the calls
    that had a price would look measured and be wrong.
    """
    configs, results, notes, cost_limits = [], [], [], []
    how = mode_of(experiment)
    digest = scorecards.instructions_digest(experiment["agent"]) if how == "template" else None
    instructions = tally.instructions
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
        result, run_notes = build_result(config["id"], runs, routed=is_router(config["model"]),
                                         judge_scale=judge_scoring.SCALE)
        notes += run_notes
        if experiment["judge"]:
            sent = tally.judged.get(config["id"], 0)
            scored = sum(bool(run.evaluator_scores) and None not in run.evaluator_scores.values() for run in runs)
            notes.append(f"{config['id']}: the judge scored {scored} of {sent} submitted answers "
                         f"({len(runs)} case runs).")
            intent = judge_scoring.EVALUATOR in judge_scoring.runnable(experiment["judge"])
            if intent and (sum(run.judge_score is not None for run in runs) != sent
                           or tally.pending_judge.get(config["id"])):
                result["judge_score"] = None
                notes.append(f"{config['id']}: judge score is not shown because the submitted scores were incomplete.")
            result["evaluator_scores"] = judge_scoring.rollup(
                experiment["judge"], runs, sent, complete=not tally.pending_judge.get(config["id"]))
            if unjudged := len(tally.pending_judge.get(config["id"], [])):
                notes.append(f"{config['id']}: {unjudged} checkpointed answers have no recoverable judge score; "
                             "the agent was not called again to regenerate them.")
        if config["router_models"]:
            notes.append(f"{config['id']}: the router could choose only from {', '.join(config['router_models'])}.")
        results.append(result)
        entry = {key: config[key] for key in REPORT_CONFIG_FIELDS}
        if how == "template":
            entry.update(instructions_version=f"sha256:{digest[:12]}", tools=agent_tools(experiment["agent"]))
        else:
            entry.update(agent=agent_label(experiment, config), model=config["model"] or AGENT_MODEL, tools=[],
                         instructions_version=instructions[config["id"]][0] if config["id"] in instructions else None)
        configs.append(entry)
    limits = [
        "Time is the sum of the model requests on the machine that ran the experiment, without waiting for pacing. "
        "It can differ from latency in the Lab.",
        "Cost is at list prices from the committed price file. It ignores discounts.",
        *cost_limits,
        f"{len(cases)} cases x {experiment['repeats']} repeats is a small sample; it cannot show small differences.",
        "router_picks counts the model that wrote each answer, not every model the router called.",
        OUTCOME_LIMIT,
        *([BLOCKED_LIMIT] if any(run.blocked for rows in tally.runs.values() for run in rows) else []),
        *([SEQUENTIAL_LIMIT] if len(experiment["configs"]) > 1 and experiment.get("run_order", SEQUENTIAL) == SEQUENTIAL
          else []),
    ]
    if experiment["judge"]:
        notes.append(f"Evaluator cost: about ${tally.judge_spent:,.4f} at list prices, a separate line that counts "
                     "toward the cost cap and is included in total spend only.")
        names = ", ".join(e.service_name for e in judge_scoring.runnable(experiment["judge"]))
        limits.insert(0, f"Foundry evaluators ({names}) on {experiment['judge']['deployment']} score the final text "
                      "answer with earlier turns as context; 1-5 scales are higher-is-better and pass/fail scales show "
                      "the share that passed. They are advisory columns: the deterministic checks still set pass/fail "
                      "and the verdicts. They do not score tool calls or unanswered cases. "
                      "Per-config latency, tokens and cost measure the agent, not the judge.")
        if same := sorted(c["id"] for c in experiment["configs"] if c["model"] == experiment["judge"]["deployment"]):
            limits.insert(1, f"The judge {experiment['judge']['deployment']} is also the model of {', '.join(same)}; "
                          "a judge may favor answers from its own model.")
    else:
        limits.insert(0, "Offline checks only: each answer passed or failed the Lab's deterministic checks. "
                      "No judge scored these answers, so there is no judge score.")
    if how == "deployed":
        limits.append("The deployed agent was called by reference through the project endpoint. It answered with the "
                      "instructions, tools and model it was published with, which this run cannot read or change, and "
                      "its tool receipts are not visible, so checks that need them are not part of this experiment.")
    if how == "folder":
        limits.append("The agent folder's instructions were sent to each config's model as plain chat, with no tools "
                      "and no memory. This measures how the wording changes the answers, not the published agent.")
    if how == "route":
        limits.append("Only the router's triage step ran, on each config's model. The specialists did not answer, so "
                      "this measures where the router sends a request and what it says when it asks a question, "
                      "not the specialists' answers.")
    if any(is_router(c["model"]) for c in experiment["configs"]):
        limits.append(ROUTER_FEE_NOTE)
        if any(tally.substituted.get(c["id"]) for c in experiment["configs"] if is_router(c["model"])):
            limits.append(TOOL_ROUND_NOTE)
    sources = [{"kind": "experiment", "ref": definition_name}]
    if how == "deployed":
        sources.append({"kind": "deployed-agent", "ref": experiment["deployed_agent"]["name"],
                        "note": "called by reference; versions: " + ", ".join(
                            sorted({agent_label(experiment, c) for c in experiment["configs"]}))})
    if how == "folder":
        sources.append({"kind": "agent-folder", "ref": experiment["agent_folder"],
                        "note": "instructions: " + ", ".join(label for label, _ in instructions.values())})
    report = {
        "schema_version": er.SCHEMA_VERSION,
        "experiment_id": experiment["experiment_id"], "title": experiment["title"], "created_at": created_at,
        "mode": mode,
        "evidence_class": "live_measured",
        "provenance": er.provenance(
            "evaluations/experiments.py run", model_revision=model_revision,
            models_reported={config_id: sorted(set(seen.values())) for config_id, seen in tally.models.items() if seen},
            run_order=run_order_record(experiment.get("run_order", SEQUENTIAL))),
        "notes": [*experiment["notes"], spend_note(tally), *notes],
        "dataset": {"id": dataset_id, "fingerprint": er.fingerprint(cases), "case_count": len(cases),
                    "categories": dict(sorted(categories.items()))},
        "baseline_config_id": experiment["baseline_config_id"],
        "configs": configs, "results": results, "comparisons": [], "limits": limits,
        "thresholds": experiment["thresholds"],
        "sources": sources,
        "price_table": {"file": PRICE_FILE,
                        **{key: prices[key] for key in ("retrieved_on", "currency", "unit", "region", "deployment_type")
                           if isinstance(prices.get(key), str)}},
    }
    if tally.interrupted_spent:
        report["notes"].append(f"Total spend includes ${tally.interrupted_spent:,.4f} reconciled for an interrupted "
                               "operation without resending it.")
    return recompute(report, experiment["baseline_config_id"], None)


def partial_path(experiment_id, directory=None):
    return Path(directory or PARTIAL_DIR) / f"{slug(experiment_id)}-partial.json"


def save_partial(experiment_id, tally, directory=None):
    """Keep what a stopped run already paid for, outside Git (evaluations/results/ is ignored)."""
    path = partial_path(experiment_id, directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    saved = {config_id: [{**vars(run), "failures": list(run.failures)} for run in rows]
             for config_id, rows in tally.runs.items()}
    details = {"spent_usd": round(tally.spent, 4), "runs": saved}
    if tally.judge_receipts:
        details.update(judge_spent_usd=round(tally.judge_spent, 4),
                       judge_unconfirmed_estimate_usd=round(tally.judge_unconfirmed, 4),
                       judge_runs=tally.judge_receipts)
    path.write_text(json.dumps(details, indent=2) + "\n", encoding="utf-8")
    return path
