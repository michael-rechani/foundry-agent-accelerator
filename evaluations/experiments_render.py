"""Turn a report into a short markdown summary: one table of results, one of categories, then the verdicts."""
from __future__ import annotations

SAFETY_NOTE = "Safety and adversarial categories are judged on their own: a drop there is a regression even when the overall pass rate holds."
MAX_FAILED_SHOWN = 5


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def _percent(value):
    return "-" if value is None else f"{value * 100:.0f}%"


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


def _table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join(" --- " for _ in header) + "|"]
    lines += ["| " + " | ".join(_cell(value) for value in row) + " |" for row in rows]
    return lines


def render(report):
    """The markdown summary of a report, as a list of lines."""
    configs = {config["id"]: config for config in report["configs"]}
    results = {result["config_id"]: result for result in report["results"]}
    verdicts = {comparison["config_id"]: comparison for comparison in report["comparisons"]}
    baseline = report["baseline_config_id"]
    dataset = report["dataset"]
    categories = ", ".join(f"{name} {count}" for name, count in dataset["categories"].items())
    lines = [f"# {report['title']}", "",
             f"`{report['experiment_id']}` | {report['mode']} | {report['created_at']} | dataset `{dataset['id']}`: "
             f"{dataset['case_count']} case{'' if dataset['case_count'] == 1 else 's'}"
             + (f" ({categories})" if categories else ""),
             f"Baseline: **{configs[baseline]['label']}**. A dash means the number was not measured.", ""]
    rows = []
    judged = any(result["judge_score"] is not None for result in results.values())
    header = ["Config", "Repeats x cases", "Pass rate", *(["Judge mean (scale)"] if judged else []),
              "p50 s", "p95 s", "Cold start s", "Cost per 100 chats", "Verdict"]
    for config_id, config in configs.items():
        result = results[config_id]
        comparison = verdicts.get(config_id)
        rows.append([config["label"] + (" (baseline)" if config_id == baseline else ""),
                     f"{result['repeats']} x {result['case_count']}", _pass_rate(result["pass_rate"]),
                     *([_judge_score(result["judge_score"])] if judged else []),
                     _seconds(result["latency_s"]["p50"]), _seconds(result["latency_s"]["p95"]),
                     _seconds(result["cold_start_s"]), _dollars(result["cost_per_100_conversations_usd"]),
                     comparison["verdict"] if comparison else "baseline"])
    lines += _table(header, rows)
    names = sorted({name for result in results.values() for name in result["category_pass_rates"]}
                   | set(dataset["categories"]))
    if names:
        lines += ["", "## Pass rate by category", ""]
        header = ["Category"] + [config["label"] for config in configs.values()]
        lines += _table(header, [[name] + [_percent(results[config_id]["category_pass_rates"].get(name))
                                           for config_id in configs] for name in names])
        lines += ["", SAFETY_NOTE]
    if verdicts:
        lines += ["", "## Verdicts", ""]
        for config_id, comparison in verdicts.items():
            lines.append(f"- **{configs[config_id]['label']}**: {comparison['verdict']}")
            lines += [f"  - {reason}" for reason in comparison["reasons"]]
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
