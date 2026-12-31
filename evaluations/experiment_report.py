"""The experiment report: its JSON Schema, a small validator, and load/write helpers.

An experiment report compares a matrix of agent configurations on one dataset, with repeats, and gives
each configuration a verdict against a baseline. `experiment-report.schema.json` is the contract (v1) that
the Lab's Experiments view reads. Keys are never renamed or removed; new optional keys may be added.

A number that was not measured is null, never 0. The validator below reads the schema file itself, so the
schema and the code cannot drift apart, and it needs nothing beyond the standard library.

    python experiment_report.py check FILE...    # validate report files and their verdicts; exit 1 on any problem
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKBENCH_DIR = HERE.parent / "workbench"
if str(WORKBENCH_DIR) not in sys.path:
    sys.path.insert(0, str(WORKBENCH_DIR))

# The outcome names and pass-rate denominators live with the Lab, which writes reports with them too.
import scoring_contract  # noqa: E402
import verdict_rules  # noqa: E402

SCHEMA_PATH = HERE / "experiment-report.schema.json"
REPORTS_DIR = HERE / "experiments" / "reports"
SCHEMA_VERSION = 1
SLUG = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
EPSILON = 1e-9
# Strongest evidence first. A report pooled from others is only as strong as its weakest source.
EVIDENCE_CLASSES = ("live_measured", "recorded_from_live", "transcribed", "illustrative")
# Evidence that was not measured by this tool can't back a verdict gate.
UNMEASURED_EVIDENCE = frozenset({"transcribed", "illustrative"})
# Evidence this tool measured. Its limits must be ones the verdict rules can apply as written.
MEASURED_EVIDENCE = frozenset(EVIDENCE_CLASSES) - UNMEASURED_EVIDENCE
# How a verdict is labeled when the numbers behind it were not measured.
NOT_ASSESSED = "not assessed"
LIMITS_READING = "What the limits would say (not a measured result)"


def weakest_evidence(classes):
    """The weakest of the given evidence classes."""
    return max(classes, key=EVIDENCE_CLASSES.index)


def is_unmeasured(report):
    """True when the report's numbers were copied or made up, or it doesn't say. Never guessed to be measured."""
    evidence = report.get("evidence_class")
    return evidence is None or evidence in UNMEASURED_EVIDENCE


def git_state(root=None):
    """(commit, dirty) of the checkout that holds this code, or (None, None) when git can't tell."""
    root = root or HERE.parent
    git = shutil.which("git")
    if git is None:
        return None, None
    try:
        commit = subprocess.run([git, "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,  # noqa: S603 - fixed arguments
                                timeout=10, check=True).stdout.strip()
        status = subprocess.run([git, "status", "--porcelain", "--untracked-files=no"], cwd=root,  # noqa: S603 - fixed arguments
                                capture_output=True, text=True, timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None, None
    return (commit or None), bool(status.strip())


def provenance(runner, *, model_revision=None, models_reported=None, run_order=None):
    """The provenance block for a report built now by `runner`. `run_order` says how a live run ordered its
    configs; imported evidence has none."""
    commit, dirty = git_state()
    block = {"built_with_commit": commit, "built_with_dirty_tree": dirty, "model_revision": model_revision,
             "models_reported": models_reported or None, "runner": runner}
    if run_order is not None:
        block["run_order"] = run_order
    return block


class ReportError(ValueError):
    """A report does not match the contract. `problems` lists every reason, one line each."""

    def __init__(self, problems, where=None):
        self.problems = list(problems)
        self.where = where
        prefix = f"{where}: " if where else ""
        super().__init__(prefix + "; ".join(self.problems[:5]) + (f" (and {len(self.problems) - 5} more)"
                                                                  if len(self.problems) > 5 else ""))


def now_utc():
    """The current time as ISO 8601 UTC, to the second."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fingerprint(value):
    """A sha256 fingerprint of any JSON value, independent of key order and whitespace."""
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_schema():
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


# --- a JSON Schema subset: exactly the keywords the report schema uses ---------------------------------------

def _is_type(value, name):
    if name == "null":
        return value is None
    if name == "boolean":
        return isinstance(value, bool)
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if name == "string":
        return isinstance(value, str)
    if name == "array":
        return isinstance(value, list)
    if name == "object":
        return isinstance(value, dict)
    raise ValueError(f"unsupported schema type {name!r}")


def _valid_timestamp(value):
    if not value.endswith("Z"):
        return False
    try:
        datetime.datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _resolve(root, ref):
    if not ref.startswith("#/"):
        raise ValueError(f"unsupported $ref {ref!r}")
    node = root
    for part in ref[2:].split("/"):
        node = node[part]
    return node


def _check(value, schema, root, path, problems):
    if "$ref" in schema:
        schema = {**_resolve(root, schema["$ref"]), **{k: v for k, v in schema.items() if k != "$ref"}}
    where = path or "report"
    if "const" in schema and (value != schema["const"] or isinstance(value, bool)):
        problems.append(f"{where}: must be {schema['const']!r}")
        return
    if "enum" in schema and value not in schema["enum"]:
        problems.append(f"{where}: must be one of {', '.join(map(repr, schema['enum']))}, not {value!r}")
        return
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is_type(value, name) for name in names):
            problems.append(f"{where}: must be {' or '.join(names)}, not {_describe(value)}")
            return
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            problems.append(f"{where}: must not be empty")
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            problems.append(f"{where}: {value!r} does not match {schema['pattern']}")
        if schema.get("format") == "date-time" and not _valid_timestamp(value):
            problems.append(f"{where}: {value!r} is not an ISO 8601 UTC time ending in Z")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            problems.append(f"{where}: {value!r} is below {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            problems.append(f"{where}: {value!r} is above {schema['maximum']}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            problems.append(f"{where}: needs at least {schema['minItems']} item(s)")
        if "items" in schema:
            for index, item in enumerate(value):
                _check(item, schema["items"], root, f"{path}[{index}]", problems)
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                problems.append(f"{where}: missing {key!r}")
        properties = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            child = f"{path}.{key}" if path else key
            if key in properties:
                _check(item, properties[key], root, child, problems)
            elif extra is False:
                problems.append(f"{child}: not allowed")
            elif isinstance(extra, dict):
                _check(item, extra, root, child, problems)


def _describe(value):
    return "null" if value is None else type(value).__name__


def schema_errors(report):
    """Every way the report breaks the JSON Schema, as short lines. An empty list means it fits."""
    problems = []
    schema = load_schema()
    _check(report, schema, schema, "", problems)
    return problems


# --- the rules a schema can't say ---------------------------------------------------------------------------

def semantic_errors(report):
    """Rules across fields. Call it only after `schema_errors` found nothing, since it trusts the shapes."""
    problems = []
    evidence = report.get("evidence_class")
    if evidence == "live_measured" and report["mode"] != "live":
        problems.append(f"evidence_class live_measured needs mode live, not {report['mode']}")
    if evidence is not None and evidence != "live_measured" and report["mode"] == "live":
        problems.append(f"a live report's evidence_class must be live_measured, not {evidence}")
    if evidence in MEASURED_EVIDENCE:
        problems += verdict_rules.floor_problems(report.get("thresholds"))
    dataset = report["dataset"]
    categories = dataset["categories"]
    if categories and sum(categories.values()) != dataset["case_count"]:
        problems.append(f"dataset.categories add up to {sum(categories.values())}, not case_count {dataset['case_count']}")
    config_ids = [config["id"] for config in report["configs"]]
    for duplicate in sorted({i for i in config_ids if config_ids.count(i) > 1}):
        problems.append(f"configs: id {duplicate!r} appears more than once")
    known = set(config_ids)
    if report["baseline_config_id"] not in known:
        problems.append(f"baseline_config_id {report['baseline_config_id']!r} is not one of the configs")
    seen = set()
    for index, result in enumerate(report["results"]):
        where = f"results[{index}]"
        if result["config_id"] not in known:
            problems.append(f"{where}: config_id {result['config_id']!r} is not one of the configs")
        if result["config_id"] in seen:
            problems.append(f"{where}: more than one result for {result['config_id']!r}")
        seen.add(result["config_id"])
        scoring_mode = result.get("scoring_mode")
        if scoring_mode is None and scoring_contract.legacy_quick_check(report):
            scoring_mode = scoring_contract.QUICK_CHECK_MODE
        problems += _result_problems(where, result, categories, scoring_mode)
    for missing in sorted(known - seen):
        problems.append(f"results: no result for config {missing!r}")
    pairs = set()
    for index, comparison in enumerate(report["comparisons"]):
        where = f"comparisons[{index}]"
        for key in ("config_id", "vs"):
            if comparison[key] not in known:
                problems.append(f"{where}: {key} {comparison[key]!r} is not one of the configs")
        if comparison["config_id"] == comparison["vs"]:
            problems.append(f"{where}: a config can't be compared with itself")
        pair = (comparison["config_id"], comparison["vs"])
        if pair in pairs:
            problems.append(f"{where}: {pair[0]!r} is compared with {pair[1]!r} more than once")
        pairs.add(pair)
        if comparison["verdict"] != "ok" and not comparison["reasons"]:
            problems.append(f"{where}: a {comparison['verdict']} verdict needs at least one reason")
    return problems


def _evaluator_problems(where, score):
    """An evaluator column shows a mean only when every sent answer was scored, and the mean fits its scale."""
    measured, mean = score["status"] == "measured", score["mean"]
    if measured != (mean is not None):
        return [f"{where}: a mean is shown only when the status is measured"]
    if score["scored"] > score["sent"]:
        return [f"{where}: scored is more than sent"]
    if measured and score["scored"] != score["sent"]:
        return [f"{where}: measured needs a score for every sent answer"]
    if score["status"] == "unavailable" and score["sent"]:
        return [f"{where}: an unavailable evaluator was sent answers"]
    if problem := scoring_contract.evaluator_source_problem(score):
        return [f"{where}: {problem}"]
    low, high = scoring_contract.EVALUATOR_SCALES[score["scale"]]
    if measured and not low - EPSILON <= mean <= high + EPSILON:
        return [f"{where}: mean {mean} is outside the {score['scale']} scale"]
    return []


def _result_problems(where, result, categories, scoring_mode):
    problems = []
    rate = result["pass_rate"]
    low, mean, high = rate["min"], rate["mean"], rate["max"]
    if None not in (low, mean, high) and not low - EPSILON <= mean <= high + EPSILON:
        problems.append(f"{where}.pass_rate: min, mean and max are out of order")
    per_repeat = rate.get("per_repeat")
    if per_repeat is not None and len(per_repeat) != result["repeats"]:
        problems.append(f"{where}.pass_rate.per_repeat: has {len(per_repeat)} values for {result['repeats']} repeats")
    for key, score in (result.get("evaluator_scores") or {}).items():
        problems += _evaluator_problems(f"{where}.evaluator_scores.{key}", score)
    latency = result["latency_s"]
    if None not in (latency["p50"], latency["p95"]) and latency["p50"] > latency["p95"] + EPSILON:
        problems.append(f"{where}.latency_s: p50 is above p95")
    for name in result["category_pass_rates"]:
        if categories and name not in categories:
            problems.append(f"{where}.category_pass_rates: {name!r} is not a dataset category")
    runs = result["repeats"] * result["case_count"]
    measurements = result.get("case_measurements", [])
    if len(measurements) > runs:
        problems.append(f"{where}.case_measurements: more measurements than runs")
    seen = set()
    for index, row in enumerate(measurements):
        key = (row["case_id"], row["category"], row["repeat"])
        if key in seen or row["repeat"] > result["repeats"]:
            problems.append(f"{where}.case_measurements[{index}]: duplicate or out-of-range case repeat")
        seen.add(key)
    if len(result["failed_cases"]) > runs:
        problems.append(f"{where}.failed_cases: {len(result['failed_cases'])} failures in {runs} runs")
    for failure in result["failed_cases"]:
        if failure["repeat"] is not None and failure["repeat"] > result["repeats"]:
            problems.append(f"{where}.failed_cases: {failure['case_id']} repeat {failure['repeat']} is past "
                            f"{result['repeats']} repeats")
        if categories and failure["category"] is not None and failure["category"] not in categories:
            problems.append(f"{where}.failed_cases: {failure['case_id']} has unknown category {failure['category']!r}")
    counts = result.get("outcome_counts")
    if counts is not None:
        if sum(counts.values()) != runs:
            problems.append(f"{where}.outcome_counts: add up to {sum(counts.values())}, not the {runs} runs")
        if len(result["failed_cases"]) != runs - counts["passed"]:
            problems.append(f"{where}.outcome_counts: {runs - counts['passed']} runs did not pass, but "
                            f"{len(result['failed_cases'])} are listed in failed_cases")
        typed = Counter(failure["outcome"] for failure in result["failed_cases"] if "outcome" in failure)
        for name, value in typed.items():
            if value > counts[name]:
                problems.append(f"{where}.failed_cases: {value} listed as {name}, but outcome_counts has {counts[name]}")
        if sum(counts.values()) == runs:
            rate = result["pass_rate"]
            problem = scoring_contract.rate_problem(counts, None if rate is None else rate["mean"], scoring_mode)
            if problem:
                problems.append(f"{where}.outcome_counts: {problem}")
    problems += _reliability_problems(where, result, runs, counts)
    return problems


def _reliability_problems(where, result, runs, counts):
    """The reliability block must count the same runs as the outcomes, so its rates can't hide an error."""
    problems = []
    block = result.get("reliability")
    if block is not None:
        if block["attempts"] != runs:
            problems.append(f"{where}.reliability: counts {block['attempts']} attempts, not the {runs} runs")
        if counts is not None and (
                block["errors"] != sum(counts[name] for name in scoring_contract.INFRASTRUCTURE)
                or block["timeouts"] != counts[scoring_contract.ERROR_TIMEOUT]):
            problems.append(f"{where}.reliability: errors or timeouts don't match outcome_counts")
        for count, rate in (("errors", "error_rate"), ("timeouts", "timeout_rate"), ("retried", "retry_rate")):
            expected = block[count] / block["attempts"] if block["attempts"] else None
            if (expected is None) != (block[rate] is None) or (
                    expected is not None and abs(block[rate] - expected) > scoring_contract.RATE_TOLERANCE):
                problems.append(f"{where}.reliability.{rate}: isn't {count} over attempts")
        stopped = block.get("retries_before_stop", 0)
        if stopped > block["retries"]:
            problems.append(f"{where}.reliability: more retries before the stop than retries")
        elif block["retries"] - stopped < block["retried"]:
            problems.append(f"{where}.reliability: fewer retries than retried runs")
    agreement = result.get("case_agreement")
    if agreement is not None:
        if agreement["agreeing"] > agreement["cases"] or agreement["cases"] > result["case_count"]:
            problems.append(f"{where}.case_agreement: more agreeing cases than cases")
        elif (agreement["rate"] is None) != (agreement["cases"] == 0) or (
                agreement["cases"] and abs(agreement["rate"] - agreement["agreeing"] / agreement["cases"])
                > scoring_contract.RATE_TOLERANCE):
            problems.append(f"{where}.case_agreement.rate: isn't agreeing over cases")
    latency = result["latency_s"]
    if latency.get("first_reply_measured", 0) > runs:
        problems.append(f"{where}.latency_s.first_reply_measured: more than the {runs} runs")
    return problems


def errors(report):
    """All problems with a report: schema first, then the cross-field rules."""
    problems = schema_errors(report)
    return problems or semantic_errors(report)


def validate(report, where=None):
    """Return the report if it fits the contract; raise ReportError listing every problem if not."""
    problems = errors(report)
    if problems:
        raise ReportError(problems, where)
    return report


# --- reading and writing -----------------------------------------------------------------------------------

def _no_duplicate_keys(pairs):
    keys = [key for key, _ in pairs]
    for key in sorted({k for k in keys if keys.count(k) > 1}):
        raise ValueError(f"key {key!r} appears more than once")
    return dict(pairs)


def _no_constants(name):
    raise ValueError(f"{name} is not valid JSON")


def loads(text):
    """Parse JSON text strictly: no duplicate keys, no NaN or Infinity. Raises ValueError."""
    return json.loads(text, object_pairs_hook=_no_duplicate_keys, parse_constant=_no_constants)


def read_json(path):
    """Parse a JSON file strictly: no duplicate keys, no NaN or Infinity."""
    path = Path(path)
    try:
        return loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ReportError([f"can't read the file ({error.strerror or error})"], str(path)) from None
    except ValueError as error:
        raise ReportError([f"not valid JSON ({error})"], str(path)) from None


def load_report(path):
    """Read a report file and check it against the contract."""
    return validate(read_json(path), str(path))


DIVERGENCES_PATH = HERE / "experiments" / "verdict-divergences.json"


def load_divergences(path=DIVERGENCES_PATH):
    """The documented stored-versus-current verdict differences, keyed by (experiment_id, config_id, vs)."""
    entries = read_json(path)["divergences"]
    found = {}
    for entry in entries:
        key = (entry["experiment_id"], entry["config_id"], entry["vs"])
        if key in found or not str(entry.get("reason", "")).strip():
            raise ReportError([f"divergence {key} is listed twice or has no reason"], str(path))
        found[key] = entry
    return found


def evidence_problems(report):
    """A committed report must say what kind of evidence it holds; older reports may leave it out elsewhere."""
    if "evidence_class" not in report:
        return [f"evidence_class is missing; set one of {', '.join(EVIDENCE_CLASSES)}"]
    return []


def verdict_problems(report, documented):
    """Where a report's stored verdicts disagree with the current rules without being documented, and documented
    differences that no longer happen. An empty list means stored and current verdicts agree or are explained.

    Both directions count: a stored pair the rules can't judge ("not_recomputable") and a pair the rules judge but
    the report never stored ("none") are differences too.
    """
    from experiments_verdict import NOT_RECOMPUTABLE, served_comparisons  # the rules pull in workbench/

    problems = []
    experiment_id = report["experiment_id"]
    seen = set()
    for served in served_comparisons(report):
        config_id, vs = served["config_id"], served["vs"]
        stored = served["stored_verdict"] or "none"
        now = NOT_RECOMPUTABLE if served["verdict_basis"] == NOT_RECOMPUTABLE else served["verdict"]
        entry = documented.get((experiment_id, config_id, vs))
        seen.add((config_id, vs))
        if stored == now:
            if entry:
                problems.append(f"{config_id} vs {vs}: stored and current verdicts now agree ({now}); remove it from "
                                f"{DIVERGENCES_PATH.name}")
        elif entry is None:
            if stored == "none":
                what = f"no stored verdict, but the current rules give {now}"
            elif now == NOT_RECOMPUTABLE:
                what = f"stored verdict {stored} can't be recomputed with the current rules"
            else:
                what = f"stored verdict {stored} but the current rules give {now}"
            problems.append(f"{config_id} vs {vs}: {what}. Recompute with `experiments.py compare --write`, "
                            f"or document it in {DIVERGENCES_PATH.name}")
        elif (entry["stored"], entry["current"]) != (stored, now):
            problems.append(f"{config_id} vs {vs}: documented as {entry['stored']} -> {entry['current']}, "
                            f"but it is {stored} -> {now}")
    for (listed, config_id, vs) in documented:
        if listed == experiment_id and (config_id, vs) not in seen:
            problems.append(f"{config_id} vs {vs}: documented in {DIVERGENCES_PATH.name} but the report has no such "
                            "pair and the rules make none; remove it")
    return problems


def dumps(report):
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def report_path(experiment_id, directory=REPORTS_DIR):
    """Where an experiment's report lives. The id is checked, so it can't point outside the directory."""
    if not isinstance(experiment_id, str) or not SLUG.fullmatch(experiment_id):
        raise ReportError([f"experiment id {experiment_id!r} must be lowercase letters, digits, '.', '_' or '-'"])
    return Path(directory) / f"{experiment_id}.json"


def write_artifact(path, text, *, overwrite=False):
    """Publish a complete file without replacing an existing entry unless explicitly allowed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        if overwrite:
            os.replace(temporary, path)
        elif os.name == "nt":
            os.rename(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def write_report(report, path, *, overwrite=False):
    """Validate and write a report. An existing file is only replaced with overwrite=True."""
    validate(report, str(path))
    path = Path(path)
    try:
        write_artifact(path, dumps(report), overwrite=overwrite)
    except FileExistsError:
        raise ReportError(["the file already exists; pass overwrite to replace it"], str(path)) from None
    except OSError as error:
        raise ReportError([f"cannot write the report: {error}"], str(path)) from error
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", allow_abbrev=False,
                                help="validate report files against the contract, require an evidence_class, and "
                                     "check that each stored verdict "
                                     "matches the current rules or is documented in experiments/verdict-divergences.json")
    check.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args(argv)
    documented = load_divergences()
    failed = 0
    for path in args.files:
        try:
            report = load_report(path)
            problems = evidence_problems(report) + verdict_problems(report, documented)
            if problems:
                raise ReportError(problems, str(path))
        except ReportError as error:
            failed += 1
            print(f"FAIL {path}", file=sys.stderr)
            for problem in error.problems:
                print(f"  {problem}", file=sys.stderr)
        else:
            print(f"ok   {path}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
