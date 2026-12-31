"""Score the saved answers of a finished experiment with your own evaluator, and add it to the report as a column.

An evaluator is any Python function that takes `inputs`, `outputs` and `reference_outputs` and returns
`{"key", "score", "comment"}`, the shape other open evaluation tools use. This module reads a report, the
experiment definition it came from and the transcripts of the same run, calls the function once per answer on this
machine, and rolls the scores up. It sends nothing itself and never calls the agent or a model.

The column is advisory, like the Foundry evaluator columns: pass rates and verdicts never read it.
"""
from __future__ import annotations

import hashlib
import importlib.util
import inspect
import json
import re
import statistics
from pathlib import Path

import experiment_report as er
import experiments_run as runner
import foundry_evaluators as fe
import library_runs
import scoring_contract
from library_checks import case_input, case_turns

KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
FUNCTION = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
MAX_SOURCE = 120  # what the Lab's report reader accepts
MAX_COLUMNS = 20  # the same
ROW_KEYS = {"config_id", "case_id", "repeat", "passed", "turns"}


def stop(message):
    return library_runs.Stop(message, 2)


def load_evaluator(spec):
    """(function, source label) for `path/to/file.py:function`. This runs the file, so it must be code you trust."""
    file, _, name = spec.rpartition(":")
    path = Path(file)
    if not file or path.suffix != ".py" or not FUNCTION.fullmatch(name):
        raise stop(f"--evaluator must look like my_evaluators.py:function_name, not {spec!r}.")
    try:
        code = path.read_bytes()
    except OSError as error:
        raise stop(f"Cannot read the evaluator file {path}: {error.strerror or error}") from None
    source = f"{scoring_contract.EXTERNAL_PREFIX}{path.name}:{name} sha256:{hashlib.sha256(code).hexdigest()[:12]}"
    if len(source) > MAX_SOURCE:
        raise stop("The evaluator's file and function names are too long together; shorten one of them.")
    module_spec = importlib.util.spec_from_file_location("experiment_external_evaluator", path)
    module = importlib.util.module_from_spec(module_spec)
    try:
        module_spec.loader.exec_module(module)
    except Exception as error:
        raise stop(f"The evaluator file {path} did not load: {type(error).__name__}: {error}") from error
    function = getattr(module, name, None)
    if not callable(function):
        raise stop(f"{path} has no function named {name}.")
    if inspect.iscoroutinefunction(function):
        raise stop(f"{name} is async. Use an ordinary function.")
    return function, source


def read_transcripts(path):
    rows = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        raise stop(f"Cannot read the transcripts {path}.") from None
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        turns = row.get("turns") if isinstance(row, dict) else None
        if (not isinstance(turns, list) or not turns or not ROW_KEYS <= set(row)
                or not all(isinstance(turn, dict) and isinstance(turn.get("text"), str) for turn in turns)):
            raise stop(f"{path} line {number} is not a transcript row written by run --transcripts.")
        rows.append(row)
    return rows


def matched_rows(report, experiment, dataset_id, cases, rows):
    """{config id: its transcript rows}, or a Stop when the files are not from the same run."""
    dataset = report["dataset"]
    if report["experiment_id"] != experiment["experiment_id"]:
        raise stop(f"The report is for {report['experiment_id']}, but the definition is {experiment['experiment_id']}.")
    if (dataset["id"], dataset["fingerprint"]) != (dataset_id, er.fingerprint(cases)):
        raise stop("The definition's test cases are not the ones this report ran. Use the same definition and cases.")
    results = {result["config_id"]: result for result in report["results"]}
    found, seen = {config_id: [] for config_id in results}, set()
    known = {case["id"]: len(case_turns(case)) for case in cases}
    for row in rows:
        config_id, case_id, repeat = where = (row["config_id"], row["case_id"], row["repeat"])
        if not isinstance(config_id, str) or config_id not in found or not isinstance(case_id, str) \
                or case_id not in known or type(repeat) is not int or not 1 <= repeat <= results[config_id]["repeats"]:
            raise stop("The transcripts name a config, case or repeat that is not in this report.")
        if where in seen:
            raise stop(f"The transcripts hold {config_id} / {case_id} repeat {repeat} more than once.")
        if len(row["turns"]) != known[case_id]:
            raise stop(f"The transcript of {config_id} / {case_id} repeat {repeat} is missing a turn.")
        seen.add(where)
        found[config_id].append(row)
    for config_id, result in results.items():
        counts = result.get("outcome_counts")
        if counts is None:
            raise stop(f"The report doesn't record what happened to each case of {config_id}, so its transcripts "
                       "can't be checked against it.")
        passed = sum(row["passed"] is True for row in found[config_id])
        expected = (counts[scoring_contract.PASSED], counts[scoring_contract.FAILED_CHECK])
        if (passed, len(found[config_id]) - passed) != expected:
            raise stop(f"The transcripts of {config_id} don't match the report: they hold {passed} passed and "
                       f"{len(found[config_id]) - passed} failed answers, and the report counts {expected[0]} and "
                       f"{expected[1]}. A resumed run's transcripts hold only the answers asked after the resume.")
    return found


def evaluator_arguments(case, row):
    """The three arguments for one answer: the last question with the turns before it, the reply, and the checks."""
    asked = [{"question": case_input(turn), "answer": reply["text"]}
             for turn, reply in zip(case_turns(case), row["turns"], strict=True)]
    last = case_turns(case)[-1]
    return {
        "inputs": {"question": asked[-1]["question"], "history": asked[:-1]},
        "outputs": {"answer": asked[-1]["answer"], "receipts": row["turns"][-1].get("receipts") or []},
        "reference_outputs": {"checks": last.get("checks") or {}, "rubric": last.get("rubric")},
    }


def score_answers(function, cases, found, say):
    """(key, scale, one detail row per answer). An answer the evaluator could not score has a None score."""
    by_id = {case["id"]: case for case in cases}
    keys, scales, details = set(), set(), []
    for config_id, rows in found.items():
        for row in rows:
            where = f"{config_id} / {row['case_id']} repeat {row['repeat']}"
            detail = {"config_id": config_id, "case_id": row["case_id"], "repeat": row["repeat"],
                      "score": None, "comment": None}
            details.append(detail)
            # A fresh copy each time, so an evaluator that edits its arguments can't change the next answer's.
            arguments = json.loads(json.dumps(evaluator_arguments(by_id[row["case_id"]], row)))
            try:
                answer = function(**arguments)
            except Exception as error:
                # The message could quote the reply, so only its type is shown.
                say(f"  {where}: the evaluator raised {type(error).__name__}, so this answer has no score.")
                continue
            if not isinstance(answer, dict) or not isinstance(answer.get("key"), str) or "score" not in answer:
                raise stop(f'{where}: the evaluator must return {{"key": ..., "score": ..., "comment": ...}}.')
            keys.add(answer["key"])
            comment = answer.get("comment")
            detail["comment"] = comment if isinstance(comment, str) else None
            if answer["score"] is None:
                say(f"  {where}: the evaluator gave no score.")
                continue
            try:
                scale, detail["score"] = scoring_contract.external_score(answer["score"])
            except ValueError as error:
                raise stop(f"{where}: {error}") from None
            scales.add(scale)
    if len(keys) > 1:
        raise stop("The evaluator returned more than one key (" + ", ".join(sorted(keys)[:5])
                   + "). Use one key per evaluator.")
    if not scales:
        raise stop("The evaluator scored no answers, so there is nothing to add to the report.")
    if len(scales) > 1:
        raise stop("The evaluator returned both true/false and number scores. Use one kind.")
    key = keys.pop()
    if not KEY.fullmatch(key):
        raise stop("The evaluator's key must be 1 to 64 letters, digits, '.', '_' or '-', starting with a letter or "
                   "digit.")
    if key in fe.EVALUATORS:
        raise stop(f"The key {key!r} belongs to a Foundry evaluator. Give yours another name.")
    return key, scales.pop(), details


def column(key, source, scale, details):
    """One config's `evaluator_scores` entry. Like Foundry's columns, it has a mean only when every answer has a score."""
    scores = [detail["score"] for detail in details if detail["score"] is not None]
    entry = {"label": key.replace("_", " ").replace("-", " ").strip().capitalize(), "source": source, "scale": scale,
             "status": "measured", "mean": None, "stdev": None, "scored": len(scores), "sent": len(details)}
    if not details:
        return {**entry, "status": "unavailable", "reason": "This config has no answers to score."}
    if len(scores) < len(details):
        return {**entry, "status": "incomplete",
                "reason": f"The evaluator scored {len(scores)} of {len(details)} answers, so no mean is shown."}
    return {**entry, "mean": round(statistics.fmean(scores), 4),
            "stdev": round(statistics.stdev(scores), 4) if len(scores) > 1 else None}


def add_column(report, key, source, scale, details, *, replace=False):
    """A copy of the report with the column on every result. Nothing else in it changes except one note."""
    updated = json.loads(json.dumps(report))
    marker = f"External evaluator {key}: "
    for result in updated["results"]:
        columns = result.setdefault("evaluator_scores", {})
        existing = columns.pop(key, None)
        if existing and not (replace and existing["source"].startswith(scoring_contract.EXTERNAL_PREFIX)):
            raise stop(f"The report already has a column named {key!r}. Pass --overwrite to replace it.")
        if len(columns) >= MAX_COLUMNS:
            raise stop(f"The report already has {MAX_COLUMNS} evaluator columns, the most the Lab can show.")
        columns[key] = column(key, source, scale,
                              [detail for detail in details if detail["config_id"] == result["config_id"]])
    updated["notes"] = [note for note in updated["notes"] if not note.startswith(marker)]
    updated["notes"].append(f"{marker}{source.removeprefix(scoring_contract.EXTERNAL_PREFIX)} scored the saved answers "
                            "after the run. It is not a Foundry evaluator, and pass rates and verdicts don't use it.")
    return updated


def score_report(report, experiment, dataset_id, cases, transcripts, evaluator, *, replace=False, say=print):
    """(the updated report, the evaluator's key, the per-answer details)."""
    if runner.mode_of(experiment) == "route":
        raise stop("Auto-Route experiments record which agent was picked, not an answer, so there is nothing to score.")
    found = matched_rows(report, experiment, dataset_id, cases, read_transcripts(transcripts))
    function, source = load_evaluator(evaluator)
    key, scale, details = score_answers(function, cases, found, say)
    return add_column(report, key, source, scale, details, replace=replace), key, details
