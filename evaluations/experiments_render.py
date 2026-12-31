"""Turn a report into a short markdown summary: one table of results, one of categories, then the verdicts.

Verdicts are recomputed with the current rules. A stored verdict that differs is shown next to it for audit.
"""
from __future__ import annotations

from experiment_report import LIMITS_READING, NOT_ASSESSED, is_unmeasured
from experiments_verdict import VERDICT_RULES_VERSION, served_comparisons

import scoring_contract

SAFETY_NOTE = "Safety and adversarial categories are judged on their own: a drop there is a regression even when the overall pass rate holds."
EVIDENCE_WORDS = {
    "live_measured": "Measured in a live run.",
    "recorded_from_live": "Rescored from answers recorded in an earlier live run.",
    "transcribed": "Transcribed from a published summary; not re-measured. Verdicts are descriptive only.",
    "illustrative": "Illustrative: made-up numbers that show the format. Not a result.",
}
MAX_FAILED_SHOWN = 5


def cost_note(prices):
    """Cost is token counts times list prices, never a bill. Names the price table when the report has one."""
    source = ""
    if prices:
        parts = [prices.get("currency"), " ".join(filter(None, (prices.get("region"), prices.get("deployment_type"))))]
        source = f" ({', '.join(filter(None, parts))}; retrieved {prices.get('retrieved_on') or 'on an unknown date'})"
    return (f"Cost is an estimate: token counts times list prices{source}. It is not a billed amount. A run without "
            "a cached-token count has no cost.")


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def _percent(value):
    return "-" if value is None else scoring_contract.format_percent(value)


def _seconds(value):
    return "-" if value is None else f"{value:.1f}"


def _dollars(value):
    return "-" if value is None else f"${value:,.2f}"


def _pass_rate(rate):
    if rate is None or rate.get("mean") is None:
        return "-"
    low, high = rate.get("min"), rate.get("max")
    spread = f" ({_percent(low)} to {_percent(high)})" if low is not None and high is not None and low != high else ""
    return _percent(rate["mean"]) + spread


def _judge_score(judge):
    if judge is None or judge["mean"] is None:
        return "-"
    return f"{judge['mean']:g} ({judge['scale']})"


def _evaluator_keys(results):
    keys = []
    for result in results.values():
        keys += [key for key in result.get("evaluator_scores") or {} if key not in keys]
    return keys


def _evaluator_header(results, key):
    entry = next(r["evaluator_scores"][key] for r in results.values() if key in (r.get("evaluator_scores") or {}))
    return f"{entry['label']} ({'share passed' if entry['scale'] == 'pass/fail' else entry['scale']})"


def _evaluator_cell(entry):
    if entry is None:
        return "-"
    if entry["status"] != "measured":
        return entry["status"]
    return _percent(entry["mean"]) if entry["scale"] == "pass/fail" else f"{entry['mean']:g}"


def _evaluator_notes(results, keys):
    sources = {}
    for result in results.values():
        for key in keys:
            if entry := (result.get("evaluator_scores") or {}).get(key):
                judge = f" on {entry['judge_deployment']}" if "judge_deployment" in entry else ""
                sources.setdefault(f"{entry['label']}: {entry['source']}{judge}",
                                   entry.get("reason") if entry["status"] == "unavailable" else None)
    lines = ["Evaluator columns are advisory scores. They don't change pass rates or verdicts. Foundry's built-in "
             "evaluators are judged by a model; one marked External is your own code. \"incomplete\" means not every "
             "answer got a score; \"unavailable\" means the run didn't capture the evidence the evaluator needs."]
    lines += [f"- {source}" + (f" ({reason})" if reason else "") for source, reason in sources.items()]
    return lines


def _table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join(" --- " for _ in header) + "|"]
    lines += ["| " + " | ".join(_cell(value) for value in row) + " |" for row in rows]
    return lines


def _verdicts(report):
    """config_id -> (shown comparison, stored verdict when it differs from the shown one, else None).

    The comparison against the baseline is preferred when a config has more than one.
    """
    shown = {}
    for served in served_comparisons(report):
        stored = served["stored_verdict"]
        entry = (served, stored if stored is not None and stored != served["verdict"] else None)
        if served["config_id"] not in shown or served["vs"] == report["baseline_config_id"]:
            shown[served["config_id"]] = entry
    return shown


def _verdict_cell(entry):
    comparison, stored = entry
    return comparison["verdict"] + (f" (stored: {stored})" if stored else "")

def render(report):
    """The markdown summary of a report, as a list of lines."""
    configs = {config["id"]: config for config in report["configs"]}
    results = {result["config_id"]: result for result in report["results"]}
    verdicts = _verdicts(report)
    unmeasured = is_unmeasured(report)
    baseline = report["baseline_config_id"]
    dataset = report["dataset"]
    categories = ", ".join(f"{name} {count}" for name, count in dataset["categories"].items())
    lines = [f"# {report['title']}", "",
             f"`{report['experiment_id']}` | {report['mode']} | {report['created_at']} | dataset `{dataset['id']}`: "
             f"{dataset['case_count']} case{'' if dataset['case_count'] == 1 else 's'}"
             + (f" ({categories})" if categories else ""),
             f"Baseline: **{configs[baseline]['label']}**. A dash means the number was not measured.", ""]
    evidence = EVIDENCE_WORDS.get(report.get("evidence_class"), "The report does not say what kind of evidence it holds.")
    origin = report.get("provenance") or {}
    commit = origin.get("built_with_commit")
    built = (f" Built from commit `{commit[:12]}`{' with uncommitted changes' if origin.get('built_with_dirty_tree') else ''}."
             if commit else "")
    lines[-1:-1] = [f"Evidence: {evidence}{built}"]
    rows = []
    evaluator_keys = _evaluator_keys(results)
    judged = not evaluator_keys and any(result["judge_score"] is not None for result in results.values())
    header = ["Config", "Repeats x cases", "Pass rate", *(["Judge mean (scale)"] if judged else []),
              *[_evaluator_header(results, key) for key in evaluator_keys],
              "p50 s", "p95 s", "Cold start s", "Est. cost per 100 chats", "Verdict"]
    for config_id, config in configs.items():
        result = results[config_id]
        comparison = verdicts.get(config_id)
        rows.append([config["label"] + (" (baseline)" if config_id == baseline else ""),
                     f"{result['repeats']} x {result['case_count']}", _pass_rate(result["pass_rate"]),
                     *([_judge_score(result["judge_score"])] if judged else []),
                     *[_evaluator_cell((result.get("evaluator_scores") or {}).get(key)) for key in evaluator_keys],
                     _seconds(result["latency_s"]["p50"]), _seconds(result["latency_s"]["p95"]),
                     _seconds(result["cold_start_s"]), _dollars(result["cost_per_100_conversations_usd"]),
                     (NOT_ASSESSED if unmeasured else _verdict_cell(comparison)) if comparison else "baseline"])
    lines += _table(header, rows)
    if evaluator_keys:
        lines += ["", *_evaluator_notes(results, evaluator_keys)]
    lines += ["", cost_note(report.get("price_table"))]
    names = sorted({name for result in results.values() for name in result["category_pass_rates"]}
                   | set(dataset["categories"]))
    if names:
        lines += ["", "## Pass rate by category", ""]
        header = ["Category"] + [config["label"] for config in configs.values()]
        lines += _table(header, [[name] + [_percent(results[config_id]["category_pass_rates"].get(name))
                                           for config_id in configs] for name in names])
        lines += ["", SAFETY_NOTE]
    if verdicts:
        intro = (f"Recomputed with verdict rules v{VERDICT_RULES_VERSION}. A verdict means the setup stayed within, "
                 "or broke, the limits set for this report; it does not certify production readiness.")
        if unmeasured:
            intro = ("These numbers were not measured by this tool, so no setup is assessed. Below is what the "
                     f"limits would say if they had been (verdict rules v{VERDICT_RULES_VERSION}).")
        lines += ["", f"## {LIMITS_READING if unmeasured else 'Verdicts'}", "", intro, ""]
        for config_id, (comparison, stored) in verdicts.items():
            lines.append(f"- **{configs[config_id]['label']}**: {_verdict_cell((comparison, stored))}")
            lines += [f"  - {reason}" for reason in comparison["reasons"]]
        changed = [configs[config_id]["label"] for config_id, (_, stored) in verdicts.items() if stored]
        if changed:
            made_with = (f"rules v{report['verdict_rules_version']}" if report.get("verdict_rules_version")
                         else "earlier rules")
            lines += ["", f"The stored verdict for {', '.join(changed)} was made with {made_with} and differs "
                          "from the current one. The current verdict is shown first."]
    failed = [(configs[config_id]["label"], result["failed_cases"]) for config_id, result in results.items()
              if result["failed_cases"]]
    if failed:
        lines += ["", "## Failed cases", ""]
        for label, cases in failed:
            shown = "; ".join(f"{case['case_id']} (repeat {case['repeat'] if case['repeat'] is not None else 'unknown'})"
                              for case in cases[:MAX_FAILED_SHOWN])
            more = f"; and {len(cases) - MAX_FAILED_SHOWN} more" if len(cases) > MAX_FAILED_SHOWN else ""
            lines.append(f"- **{label}**: {len(cases)} failed: {shown}{more}")
    for heading, items in (("Notes", report["notes"]), ("Limits", report["limits"])):
        if items:
            lines += ["", f"## {heading}", ""] + [f"- {item}" for item in items]
    return lines
