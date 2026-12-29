"""Build an experiment report from evidence that already exists. No network, no new spend.

Two kinds of evidence:

* Library recordings (`evaluations/evidence/library-*.jsonl`): recorded answers plus their timing and token
  counts. The answers are scored again with the Lab's own deterministic checks, and the cost comes from the
  committed price file. One config per recorded model.
* A summary file (`"format": "experiment-evidence-summary-v1"`): the published totals of an earlier run, for
  evidence that never kept its per-run rows. Only what the file states goes into the report; anything it
  leaves out stays null.
"""
from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import experiment_report as er
from experiments_stats import BLOCKED_REASON, Run, build_result, case_outcomes, run_cost
from experiments_verdict import case_agent, recompute, thresholds_from

HERE = Path(__file__).resolve().parent
SUMMARY_FORMAT = "experiment-evidence-summary-v1"
ROUTER_FEE_NOTE = "The cost of a model-router run includes the router's per-input-token fee."
ANSWER_KEYS = ("text", "receipts", "turns")
CONFIG_KEYS = ("id", "label", "agent", "model", "router", "reasoning_effort", "instructions_version", "tools",
               "snapshots", "idle_timeout_minutes")
RESULT_KEYS = ("repeats", "case_count", "passed", "runs", "pass_rate", "category_runs", "category_pass_rates",
               "judge_score", "latency_s", "cold_start_s", "tokens", "cost_per_100_conversations_usd",
               "failed_cases", "router_picks")


def slug(text):
    """A report id made from free text: lower case letters, digits, dots, dashes and underscores."""
    value = re.sub(r"[^a-z0-9._-]+", "-", str(text).strip().lower()).strip("-._")[:64].strip("-._")
    if not value:
        raise ValueError(f"cannot make an id from {text!r}")
    return value


def is_router(model):
    return isinstance(model, str) and "router" in model.casefold()


def _relative(path):
    path = Path(path).resolve()
    try:
        return path.relative_to(HERE.parent).as_posix()
    except ValueError:
        return path.name


# --- library recordings ---------------------------------------------------------------------------------------

def read_rows(paths):
    """Merge JSON-lines rows by (case_id, run). A row without a run is run 1. Rows may split one run's answer
    and its metrics across files; the same key with two different values is an error."""
    merged = {}
    for path in paths:
        path = Path(path)
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = er.loads(line)
            except ValueError as error:
                raise ValueError(f"{path.name} line {number}: {error}") from None
            if not isinstance(row, dict) or not isinstance(row.get("case_id"), str):
                raise ValueError(f"{path.name} line {number}: each row needs a case_id")
            run = row.get("run", 1)
            if isinstance(run, bool) or not isinstance(run, int) or run < 1:
                raise ValueError(f"{path.name} line {number}: run must be a whole number of 1 or more, not {run!r}")
            target = merged.setdefault((row["case_id"], run), {"case_id": row["case_id"], "run": run})
            for key, value in row.items():
                if key in ("case_id", "run"):
                    continue
                if key in target and target[key] != value:
                    raise ValueError(f"{path.name} line {number}: {row['case_id']} run {run} has two different values "
                                     f"for {key!r} across the evidence files")
                target[key] = value
    if not merged:
        raise ValueError("the evidence files have no rows")
    return merged


def _tools(record):
    names = set()
    for part in [record, *(record.get("turns") or [])]:
        receipts = part.get("receipts") if isinstance(part, dict) else None
        for receipt in receipts if isinstance(receipts, list) else []:
            if isinstance(receipt, dict) and isinstance(receipt.get("tool"), str) and receipt["tool"].strip():
                names.add(receipt["tool"])
    return names


def _number(record, key, where):
    value = record.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise ValueError(f"{where}: {key} must be a number of 0 or more, not {value!r}")
    return value


def library_runs(rows, cases, prices, score_record):
    """{model: [Run]} plus the tools and instruction digests seen per model."""
    by_model, tools, digests = {}, {}, {}
    for (case_id, run_number), row in sorted(rows.items()):
        where = f"{case_id} run {run_number}"
        case = cases.get(case_id)
        if case is None:
            raise ValueError(f"{where}: not a case in the dataset")
        if not any(key in row for key in ANSWER_KEYS):
            raise ValueError(f"{where}: no recorded answer in the evidence")
        model = row.get("model")
        if not isinstance(model, str) or not model.strip():
            raise ValueError(f"{where}: no model recorded, so the run can't be placed in a config")
        passed, failures = score_record(case, row)
        seconds = _number(row, "seconds", where)
        input_tokens = _number(row, "input_tokens", where)
        cached = _number(row, "cached_tokens", where)
        output = _number(row, "output_tokens", where)
        cost = run_cost(prices, model, input_tokens, cached, output, routed=is_router(model))
        by_model.setdefault(model, []).append(Run(
            case_id=case_id, category=case.get("category"), repeat=run_number, passed=bool(passed),
            failures=tuple(failures), seconds=seconds, input_tokens=input_tokens, cached_tokens=cached,
            output_tokens=output, cost_usd=cost, agent=case["template_id"]))
        tools.setdefault(model, set()).update(_tools(row))
        if row.get("instructions_sha256"):
            digests.setdefault(model, set()).add(row["instructions_sha256"])
    return {model: _dense_repeats(runs) for model, runs in by_model.items()}, tools, digests


def _dense_repeats(runs):
    """Number a model's repeats 1..n in order. Evidence files can hold only some run numbers (a repeat
    file with runs 2 to 5, say), and a report's repeat must not pass its repeat count."""
    numbers = sorted({run.repeat for run in runs})
    if numbers == list(range(1, len(numbers) + 1)):
        return runs
    position = {number: index for index, number in enumerate(numbers, 1)}
    return [replace(run, repeat=position[run.repeat]) for run in runs]


def _instructions_version(digests):
    if not digests:
        return None
    if len(digests) == 1:
        return f"sha256:{next(iter(digests))[:12]}"
    return f"multiple ({len(digests)} agents)"


def from_library(paths, *, experiment_id, title=None, baseline=None, thresholds=None, created_at=None,
                 cases_path=None, prices_path=None):
    """A report from recorded library answers, with new scoring and cost but no model calls."""
    import library_checks
    import scorecards

    cases_path = cases_path or library_checks.CASES_PATH
    prices_path = prices_path or scorecards.PRICES
    cases = {case["id"]: case for case in library_checks.load_cases(cases_path)["cases"]}
    prices = er.read_json(prices_path)
    rows = read_rows(paths)
    by_model, tools, digests = library_runs(rows, cases, prices, library_checks.score_record)

    case_sets = {model: {run.case_id for run in runs} for model, runs in by_model.items()}
    used = sorted(set().union(*case_sets.values()))
    if any(found != set(used) for found in case_sets.values()):
        raise ValueError("the models ran different cases; compare them only on the same cases")
    categories = {}
    for case_id in used:
        category = cases[case_id].get("category")
        if category is not None:
            categories[category] = categories.get(category, 0) + 1

    configs, results, notes = [], [], []
    for model, runs in sorted(by_model.items()):
        result, run_notes = build_result(slug(model), runs, routed=is_router(model))
        notes += run_notes
        agents = sorted({cases[run.case_id]["template_id"] for run in runs})
        config = {
            "id": slug(model), "label": model,
            "agent": agents[0] if len(agents) == 1 else "agent-library",
            "model": model, "router": None, "reasoning_effort": None,
            "instructions_version": _instructions_version(digests.get(model)),
            "tools": sorted(tools.get(model, ())), "snapshots": None, "idle_timeout_minutes": None,
        }
        configs.append(config)
        results.append(result)
    baseline = baseline or (configs[0]["id"] if len(configs) == 1 else None)
    if baseline is None:
        raise ValueError("the evidence has several models; say which one is the baseline (--baseline)")

    runs_each = {r["config_id"]: (r["repeats"], r["case_count"]) for r in results}
    limits = [
        "Offline checks only: each answer passed or failed the Lab's deterministic checks. No judge scored these "
        "answers, so there is no judge score.",
        "Time is taken from the recording machine. It can differ from the latency of the same agent in the Lab.",
        "Cost is at list prices from the committed price file. It ignores discounts, and an unpriced model has no cost.",
        *[f"{model}: {runs_each[slug(model)][1]} cases x {runs_each[slug(model)][0]} repeats is a small sample; "
          "it cannot show small differences." for model in sorted(by_model)],
    ]
    if any(is_router(model) for model in by_model):
        limits.append(ROUTER_FEE_NOTE)
    prices_meta = {key: prices[key] for key in ("retrieved_on", "currency", "unit", "region", "deployment_type")
                   if isinstance(prices.get(key), str)}
    report = {
        "schema_version": er.SCHEMA_VERSION,
        "experiment_id": experiment_id,
        "title": title or f"Recorded library answers: {', '.join(sorted(by_model))}",
        "created_at": created_at or er.now_utc(),
        "mode": "imported",
        "evidence_class": "recorded_from_live",
        "provenance": er.provenance("evaluations/experiments.py import (recorded library evidence)"),
        "notes": ["Built from recorded evidence. No model was called and nothing was spent.",
                  *(["Only one model was recorded, so there is nothing to compare it with."] if len(configs) == 1 else []),
                  *notes],
        "dataset": {"id": scorecards.ANSWERS_DATASET,
                    "fingerprint": er.fingerprint([cases[case_id] for case_id in used]),
                    "case_count": len(used), "categories": dict(sorted(categories.items()))},
        "baseline_config_id": baseline,
        "configs": configs,
        "results": results,
        "comparisons": [],
        "limits": limits,
        "thresholds": thresholds_from(thresholds),
        "sources": [{"kind": "evidence", "ref": _relative(path)} for path in paths],
        "price_table": {"file": _relative(prices_path), **prices_meta},
    }
    return recompute(report, baseline, thresholds)


# --- summary evidence -----------------------------------------------------------------------------------------

def _summary_config(entry, where):
    unknown = sorted(set(entry) - set(CONFIG_KEYS) - {"result"})
    if unknown:
        raise ValueError(f"{where}: unknown keys {', '.join(unknown)}")
    for key in ("id", "model"):
        if not isinstance(entry.get(key), str):
            raise ValueError(f"{where}: {key} is required")
    config = {"label": entry["id"], "agent": None, "router": None, "reasoning_effort": None,
              "instructions_version": None, "tools": [], "snapshots": None, "idle_timeout_minutes": None}
    config.update({key: entry[key] for key in CONFIG_KEYS if key in entry})
    if config["agent"] is None:
        raise ValueError(f"{where}: agent is required")
    return config


def _summary_result(config_id, given, where):
    unknown = sorted(set(given) - set(RESULT_KEYS))
    if unknown:
        raise ValueError(f"{where}.result: unknown keys {', '.join(unknown)}")
    for key in ("repeats", "case_count"):
        if not isinstance(given.get(key), int) or isinstance(given.get(key), bool) or given[key] < 1:
            raise ValueError(f"{where}.result: {key} must be a whole number of 1 or more")
    result = {"config_id": config_id, "repeats": given["repeats"], "case_count": given["case_count"]}
    total_runs = given["repeats"] * given["case_count"]
    if "pass_rate" in given:
        rate = {"mean": None, "min": None, "max": None, **given["pass_rate"]}
    elif "passed" in given:
        if given.get("runs", total_runs) != total_runs:
            raise ValueError(f"{where}.result: runs must be repeats x case_count ({total_runs})")
        if not 0 <= given["passed"] <= total_runs:
            raise ValueError(f"{where}.result: passed must be from 0 to {total_runs}")
        rate = {"mean": round(given["passed"] / total_runs, 4), "min": None, "max": None}
    else:
        rate = {"mean": None, "min": None, "max": None}
    result["pass_rate"] = rate
    categories = dict(given.get("category_pass_rates") or {})
    for name, counts in (given.get("category_runs") or {}).items():
        categories[name] = round(counts["passed"] / counts["runs"], 4)
    result["category_pass_rates"] = categories
    result["judge_score"] = given.get("judge_score")
    result["latency_s"] = {"p50": None, "p95": None, "first_reply_p50": None, **(given.get("latency_s") or {})}
    result["cold_start_s"] = given.get("cold_start_s")
    result["tokens"] = given.get("tokens")
    result["cost_per_100_conversations_usd"] = given.get("cost_per_100_conversations_usd")
    result["failed_cases"] = [{"case_id": None, "category": None, "repeat": None, "reason": "", **failure}
                              for failure in given.get("failed_cases") or []]
    result["router_picks"] = given.get("router_picks")
    return result


def from_summary(path, *, experiment_id=None, title=None, baseline=None, thresholds=None, created_at=None):
    """A report from a summary evidence file, with fresh comparisons."""
    path = Path(path)
    data = er.read_json(path)
    if not isinstance(data, dict) or data.get("format") != SUMMARY_FORMAT:
        raise ValueError(f"{path.name}: not a summary evidence file (expected \"format\": \"{SUMMARY_FORMAT}\")")
    configs, results = [], []
    for index, entry in enumerate(data.get("configs") or []):
        where = f"{path.name}: configs[{index}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{where}: must be an object")
        config = _summary_config(entry, where)
        configs.append(config)
        results.append(_summary_result(config["id"], entry.get("result") or {}, where))
    if not configs:
        raise ValueError(f"{path.name}: no configs")
    limits = list(data.get("limits") or [])
    if any(r["pass_rate"]["min"] is None and r["pass_rate"]["mean"] is not None for r in results):
        limits.append("Only totals were published for some configs, so the spread across repeats (min and max) "
                      "is unknown for them.")
    report = {
        "schema_version": er.SCHEMA_VERSION,
        "experiment_id": experiment_id or data["experiment_id"],
        "title": title or data.get("title") or experiment_id or data["experiment_id"],
        "created_at": created_at or data.get("created_at") or er.now_utc(),
        "mode": "imported",
        # A summary only restates published totals, so it is transcribed unless the file says it is weaker.
        "evidence_class": data.get("evidence_class") if data.get("evidence_class") in er.UNMEASURED_EVIDENCE
        else "transcribed",
        "provenance": er.provenance("evaluations/experiments.py import (summary)"),
        "notes": list(data.get("notes") or []),
        "dataset": data["dataset"],
        "baseline_config_id": baseline or data.get("baseline_config_id") or configs[0]["id"],
        "configs": configs,
        "results": results,
        "comparisons": [],
        "limits": limits,
        "thresholds": thresholds_from(data.get("thresholds")),
        "sources": list(data.get("sources") or []),
    }
    if "price_table" in data:
        report["price_table"] = data["price_table"]
    # Overrides go through recompute, which rejects limits below the rules' floors; the source's own (historical)
    # thresholds are kept as they were when no override is given.
    return recompute(report, report["baseline_config_id"], thresholds)


# --- live reports pooled ---------------------------------------------------------------------------------------

POOLED_SETTINGS = ("model", "router", "reasoning_effort", "snapshots", "idle_timeout_minutes")


def _pooled_models(reports):
    """Per config, every model name the source reports say the service reported."""
    pooled = {}
    for _, report in reports:
        for config_id, models in ((report.get("provenance") or {}).get("models_reported") or {}).items():
            pooled.setdefault(config_id, set()).update(models)
    return {config_id: sorted(models) for config_id, models in pooled.items()}


def _report_runs(result, where, agent):
    """Rebuild every one of a config's runs, preserving their source agent when known.

    Each run is rebuilt from its own measurement row, with its retries, time to first token and typed outcome, and
    infrastructure errors are kept: they count in reliability, and build_result leaves them out of the scored
    metrics. `case_outcomes` only checks that the rows are complete and consistent.
    """
    if case_outcomes(result) is None:
        raise ValueError(f"{where}: the report has no complete scored per-run rows (case_measurements), "
                         "so it can't be pooled")
    failed = {(item["case_id"], item["repeat"]): item for item in result["failed_cases"]}
    runs = []
    for row in result["case_measurements"]:
        failure = failed.get((row["case_id"], row["repeat"]))
        reason = None if failure is None else failure["reason"]
        runs.append(Run(case_id=row["case_id"], category=row["category"], repeat=row["repeat"],
                        passed=failure is None, failures=() if reason is None else (reason,),
                        seconds=row["latency_s"], first_reply_seconds=row.get("first_reply_s"),
                        retries=row.get("retries", 0), input_tokens=row["input_tokens"],
                        output_tokens=row["output_tokens"], cost_usd=row["cost_usd"],
                        blocked=reason == BLOCKED_REASON, outcome=None if failure is None else failure.get("outcome"),
                        output_limited=row.get("output_limited", False),
                        agent=row.get("agent") or case_agent(row["case_id"], agent) or None))
    return runs


def from_reports(paths, *, experiment_id, title=None, baseline=None, thresholds=None, created_at=None):
    """One report pooled from live reports that ran the same configs on different agents' cases.

    Rates, percentiles, tokens and cost are rebuilt from the per-run rows, not averaged from each report.
    """
    reports = [(Path(path), er.load_report(path)) for path in paths]
    if len(reports) < 2:
        raise ValueError("pooling needs two or more reports")
    first = reports[0][1]
    config_ids = [config["id"] for config in first["configs"]]
    for path, report in reports:
        if report["mode"] != "live":
            raise ValueError(f"{path.name}: only live reports can be pooled")
        if [config["id"] for config in report["configs"]] != config_ids:
            raise ValueError(f"{path.name}: the configs differ from {reports[0][0].name}")
        for config, other in zip(first["configs"], report["configs"], strict=True):
            changed = [key for key in POOLED_SETTINGS if config[key] != other[key]]
            if changed:
                raise ValueError(f"{path.name}: {config['id']} has different {', '.join(changed)}")
        if any(result["judge_score"] is not None for result in report["results"]):
            raise ValueError(f"{path.name}: judge scores are not kept per run, so a judged report can't be pooled")
    agents = [sorted({config["agent"] for config in report["configs"]}) for _, report in reports]
    configs, results, notes = [], [], []
    for index, config in enumerate(first["configs"]):
        runs, picks, seen = [], {}, set()
        for path, report in reports:
            result = report["results"][index]
            report_runs = _report_runs(result, f"{path.name}: {config['id']}", report["configs"][index]["agent"])
            overlap = seen & {run.case_id for run in report_runs}
            if overlap:
                raise ValueError(f"{path.name}: case {sorted(overlap)[0]} is in more than one report")
            seen.update(run.case_id for run in report_runs)
            runs += report_runs
            for model, count in (result.get("router_picks") or {}).items():
                picks[model] = picks.get(model, 0) + count
        result, run_notes = build_result(config["id"], runs)
        result["router_picks"] = dict(sorted(picks.items())) if is_router(config["model"]) and picks else None
        notes += run_notes
        results.append(result)
        configs.append({**config, "agent": ", ".join(dict.fromkeys(name for group in agents for name in group)),
                        "instructions_version": None, "tools": sorted({tool for _, report in reports
                                                                       for tool in report["configs"][index]["tools"]})})
    categories = {}
    for _, report in reports:
        for name, count in report["dataset"]["categories"].items():
            categories[name] = categories.get(name, 0) + count
    dataset_ids = sorted({report["dataset"]["id"] for _, report in reports})
    repeats = sorted({result["repeats"] for result in results})
    spent = [note for _, report in reports for note in report["notes"] if note.startswith("Live run.")]
    case_count = sum(report["dataset"]["case_count"] for _, report in reports)
    limits = [limit for limit in dict.fromkeys(limit for _, report in reports for limit in report["limits"])
              if "is a small sample" not in limit]
    limits.append(f"{case_count} cases x {'/'.join(map(str, repeats))} repeats is a small sample; it cannot show "
                  "small differences.")
    limits.append("Each agent's cases ran in its own live run; the pooled rates weight every case run equally, "
                  "so an agent with more cases counts for more. router_picks are summed from each run.")
    report = {
        "schema_version": er.SCHEMA_VERSION,
        "experiment_id": experiment_id,
        "title": title or first["title"],
        "created_at": created_at or er.now_utc(),
        "mode": "live",
        "evidence_class": er.weakest_evidence(
            [report.get("evidence_class", "live_measured") for _, report in reports]),
        "provenance": er.provenance(
            "evaluations/experiments.py import (pooled live reports)",
            models_reported=_pooled_models(reports)),
        "notes": [f"Pooled from {len(reports)} live runs, one for each of: "
                  + "; ".join(", ".join(group) for group in agents) + ". Each run's own spend: "
                  + " ".join(f"{path.stem}: {note.removeprefix('Live run. ')}"
                             for (path, report), note in zip(reports, spent, strict=False)), *notes],
        "dataset": {"id": dataset_ids[0] if len(dataset_ids) == 1 else " + ".join(dataset_ids), "fingerprint": None,
                    "case_count": case_count, "categories": dict(sorted(categories.items()))},
        "baseline_config_id": baseline or first["baseline_config_id"],
        "configs": configs,
        "results": results,
        "comparisons": [],
        "limits": limits,
        "thresholds": thresholds_from(first.get("thresholds")),
        "sources": [{"kind": "report", "ref": _relative(path)} for path, _ in reports],
    }
    if "price_table" in first:
        report["price_table"] = first["price_table"]
    # Overrides go through recompute, which rejects limits below the rules' floors; the source's own (historical)
    # thresholds are kept as they were when no override is given.
    return recompute(report, report["baseline_config_id"], thresholds)


def is_report(path):
    """True when the file is an experiment report rather than evidence."""
    try:
        data = er.read_json(path)
    except ValueError:
        return False
    return isinstance(data, dict) and "results" in data and "schema_version" in data


def is_summary(path):
    """True when the file is a single JSON document in the summary format."""
    try:
        with open(path, encoding="utf-8") as stream:
            text = stream.read(400).lstrip()
    except OSError as error:
        raise ValueError(f"{path}: can't read the file ({error.strerror or error})") from None
    except UnicodeDecodeError:
        return False
    return text.startswith("{") and SUMMARY_FORMAT in text
