"""Compare saved runs of the same test set: the Benchmarks Compare step.

Each run is a checked single-setup report (a Lab run, a command-line Quick Check report or a reference report with
one setup). Runs are compared only when they asked the same questions: the dataset id and the dataset fingerprint
must match. Matching runs are merged into one multi-setup report and judged with verdict_rules.compare_all, the
same rules the Analyze step serves, so the two can't disagree. Nothing here calls a model or any Azure service.
"""
import hashlib
import re

import scoring_contract
import verdict_rules
from benchmark_core.comparison_cost import shared_price_table

MIN_RUNS = 2
MAX_RUNS = 4
QUICK_CHECK_CONFIG = "foundry-quick-check"
# Saved suites (#943) name their test set "suite-<id>-v<N>".
SUITE_ID = re.compile(r"suite-(?P<suite>.+)-v(?P<version>\d+)")
UNMEASURED_EVIDENCE = frozenset({"transcribed", "illustrative"})


def _label(report):
    return report["configs"][0]["label"] if report["configs"] else report["title"]


def run_summary(report):
    """What the run picker shows for one report, and why it can't be compared when it can't."""
    single = len(report["configs"]) == 1 and len(report["results"]) == 1
    result = report["results"][0] if single else None
    config = report["configs"][0] if single else None
    completion = report.get("completion", "unknown")
    origin = report.get("origin")
    quick_check = _quick_check(report)
    counts = result.get("outcome_counts") if result is not None else None
    scoring_rule = None
    if result is not None:
        if quick_check:
            scoring_rule = "quick_check"
        else:
            scoring_rule = "legacy" if counts is None and origin != "reference" else "standard"
    if origin == "reference" and result is not None:
        completion = ("complete" if result["case_count"] == report["dataset"]["case_count"] else "partial")
    return {
        "id": report["experiment_id"],
        "title": report["title"],
        "label": _label(report),
        "agent": config["agent"] if config else None,
        "model": config["model"] if config else None,
        "instructions_version": config.get("instructions_version") if config else None,
        "created_at": report["created_at"],
        "origin": origin,
        "mode": report["mode"],
        "evidence_class": report.get("evidence_class"),
        "dataset_id": report["dataset"]["id"],
        "fingerprint": report["dataset"].get("fingerprint"),
        "case_count": result["case_count"] if result else report["dataset"]["case_count"],
        "repeats": result["repeats"] if result else None,
        "completion": completion,
        "pass_rate": ((result or {}).get("pass_rate") or {}).get("mean"),
        "scoring_rule": scoring_rule,
        "inconclusive": counts is not None and scoring_contract.inconclusive(
            counts, scoring_contract.excluded_for(scoring_rule)
        ),
        "unavailable": _own_problem(report),
    }


def _quick_check(report):
    # The recorded scoring mode decides; reports saved before it existed fall back to the setup id and runner, the
    # way experiment_report validates them.
    modes = {result.get("scoring_mode") for result in report["results"]}
    if scoring_contract.QUICK_CHECK_MODE in modes or any(config["id"] == QUICK_CHECK_CONFIG
                                                         for config in report["configs"]):
        return True
    return modes == {None} and scoring_contract.legacy_quick_check(report)


def _own_problem(report):
    """Why this report can't be part of any comparison, or None."""
    if len(report["configs"]) != 1 or len(report["results"]) != 1:
        return "This report already compares several setups. Open it on Analyze to see its own comparison."
    if _quick_check(report):
        return ("Quick Check runs leave blocked and unanswered questions out of their check rate, so they can't be "
                "judged against other runs.")
    if report.get("evidence_class") in UNMEASURED_EVIDENCE:
        return "These numbers were not measured from individual answers, so no verdict can rest on them."
    if not report["dataset"].get("fingerprint"):
        return ("The report has no test-set fingerprint, so the Lab can't confirm which questions were asked. "
                "Custom questions are not stored, so runs of them can't be matched.")
    return None


def _suite(dataset_id):
    found = SUITE_ID.fullmatch(dataset_id)
    return (found["suite"], int(found["version"])) if found else None


def match_problems(reports):
    """Why these reports can't be compared, as sentences. Empty when they ask the same questions the same way."""
    problems = []
    for report in reports:
        own = _own_problem(report)
        if own:
            problems.append(f"{_label(report)}: {own}")
    if problems:
        return problems
    datasets = sorted({report["dataset"]["id"] for report in reports})
    if len(datasets) > 1:
        suites = {_suite(name) for name in datasets}
        if None not in suites and len({suite for suite, _ in suites}) == 1:
            versions = ", ".join(f"v{version}" for _, version in sorted(suites, key=lambda item: item[1]))
            problems.append(f"These runs used different versions of the same saved suite ({versions}). The questions "
                            "or checks may have changed, so pick runs of one version.")
        else:
            problems.append(f"These runs used different test sets ({', '.join(datasets)}). Pick runs of one test set.")
        return problems
    if len({report["dataset"]["fingerprint"] for report in reports}) > 1:
        problems.append("These runs share a test-set name, but their fingerprints differ, so the questions or checks "
                        "changed between them. Pick runs with the same fingerprint.")
    if len({report["mode"] for report in reports}) > 1:
        problems.append("These runs were made in different ways (live, recorded or imported), so their numbers "
                        "aren't measured alike.")
    if len({report.get("evidence_class") for report in reports}) > 1:
        problems.append("These runs hold different kinds of evidence, so their numbers aren't measured alike.")
    if len({result.get("scoring_mode") for report in reports for result in report["results"]}) > 1:
        problems.append("These runs were scored differently, so their pass rates aren't measured alike.")
    return problems


def _recorded_model(report):
    model = report["configs"][0].get("model") if report["configs"] else None
    return model if isinstance(model, str) and model.strip() and model != "unknown" else None


def _recorded_instructions(report):
    version = report["configs"][0].get("instructions_version") if report["configs"] else None
    if not isinstance(version, str) or not version.strip():
        return None
    return f"instructions {version.removeprefix('sha256:')[:8]}"


def _setup_hints(report, twins):
    """What the report itself recorded that tells it apart from runs with the same name: the model, then the
    instructions version. A hint is used only when every twin recorded it and the twins don't all share it."""
    hints = []
    for read in (_recorded_model, _recorded_instructions):
        values = [read(twin) for twin in twins]
        if None not in values and len(set(values)) > 1:
            hints.append(read(report))
    return hints


def _unique_labels(reports):
    labels, seen = [], {}
    for report in reports:
        label = _label(report)
        twins = [other for other in reports if _label(other) == label]
        if len(twins) > 1:
            hints = _setup_hints(report, twins)
            twin_hints = [tuple(_setup_hints(twin, twins)) for twin in twins]
            if not hints or twin_hints.count(tuple(hints)) > 1:
                hints.append(report["created_at"][:16].replace("T", " "))
            label = " · ".join([label, *hints])
        seen[label] = seen.get(label, 0) + 1
        labels.append(label if seen[label] == 1 else f"{label} ({seen[label]})")
    return [label[:120] for label in labels]


def merged_report(reports, baseline_id):
    """One multi-setup report with a setup per run, the baseline run first. Each setup's id is its run's id."""
    ordered = sorted(reports, key=lambda report: report["experiment_id"] != baseline_id)
    labels = _unique_labels(ordered)
    baseline = ordered[0]
    configs, results, limits = [], [], []
    categories = {}
    for report, label in zip(ordered, labels, strict=True):
        run_id = report["experiment_id"]
        configs.append({**report["configs"][0], "id": run_id, "label": label})
        results.append({**report["results"][0], "config_id": run_id, "price_table": report.get("price_table")})
        for name, size in report["dataset"]["categories"].items():
            categories[name] = max(size, categories.get(name, 0))
        limits += [item for item in report["limits"] if item not in limits]
    digest = hashlib.sha256("\n".join(report["experiment_id"] for report in ordered).encode()).hexdigest()[:12]
    return {
        "schema_version": 1,
        "experiment_id": f"compare-{digest}",
        "title": f"Comparison of {len(ordered)} runs",
        "created_at": max(report["created_at"] for report in ordered),
        "mode": baseline["mode"],
        "notes": [f"Built in this Lab from {len(ordered)} saved runs of the test set {baseline['dataset']['id']}. "
                  "Each setup is one run; the first is the baseline."],
        "dataset": {**baseline["dataset"], "case_count": max(r["dataset"]["case_count"] for r in ordered),
                    "categories": categories},
        "baseline_config_id": baseline_id,
        "configs": configs,
        "results": results,
        "comparisons": [],
        "limits": limits[:50],
        "thresholds": verdict_rules.thresholds_from(),
        "price_table": shared_price_table([result["price_table"] for result in results]),
        "evidence_class": baseline.get("evidence_class"),
        "provenance": None,
    }


def compare(reports, baseline_id):
    """Return mismatch reasons, or the merged report, recomputed comparisons and paired evidence.

    The merged report has no comparisons: the route serves them the way Analyze does (with_current_verdicts), from
    verdict_rules with the default limits. `paired` holds, per compared run, the evidence behind its pass-rate
    delta from the same rules: "paired" with the case-bootstrap interval, or "descriptive".
    """
    problems = match_problems(reports)
    if problems:
        return {"status": "mismatch", "reasons": problems}
    report = merged_report(reports, baseline_id)
    comparisons = verdict_rules.compare_all(report, baseline_id, report["thresholds"])
    paired = {}
    for entry in comparisons:
        summary = entry["paired_pass_rate"]
        paired[entry["config_id"]] = {
            "evidence": entry["evidence"],
            "case_count": summary["case_count"] if summary else 0,
            "pass_rate_delta_ci95": summary["pass_rate_delta_ci95"] if summary else None,
            "adjusted_for": summary["bootstrap"]["comparisons"] if summary else len(comparisons),
            "safety_regressions": entry["safety_regressions"],
            "tracking_verdict": tracking_verdict(entry["verdict"], summary and summary["pass_rate_delta_ci95"]),
        }
    return {"status": "matched", "report": report, "paired": paired, "comparisons": comparisons,
            "quality": quality_deltas(report, baseline_id)}


def quality_deltas(report, baseline_id):
    """Per compared run, each evaluator's mean against the baseline's: {run id: {evaluator: entry}}.

    A delta is shown only when both runs measured that evaluator on the same scale with the same judge deployment,
    or, for an external evaluator, with the same code; otherwise it is None with the reason. Quality scores are
    advisory and never change a verdict. Empty when no run has quality scores.
    """
    results = {result["config_id"]: result for result in report["results"]}
    baseline = results[baseline_id].get("evaluator_scores") or {}
    found = {}
    for config_id, result in results.items():
        if config_id == baseline_id:
            continue
        scores = result.get("evaluator_scores") or {}
        entries = {}
        for key in [*baseline, *(name for name in scores if name not in baseline)]:
            before, now = baseline.get(key), scores.get(key)
            label = (now or before)["label"]
            entry = {"label": label, "scale": (now or before)["scale"],
                     "baseline": before["mean"] if before else None, "mean": now["mean"] if now else None,
                     "delta": None}
            external = [score["source"] for score in (now, before)
                        if score and score["source"].startswith(scoring_contract.EXTERNAL_PREFIX)]
            if external:
                entry["source"] = external[0]
            if before is None or now is None:
                entry["reason"] = f"Only one of the two runs has {label} scores."
            elif before["status"] != "measured" or now["status"] != "measured":
                entry["reason"] = f"{label} was not measured in both runs."
            elif external:
                if (before["source"], before["scale"]) == (now["source"], now["scale"]):
                    entry["delta"] = round(now["mean"] - before["mean"], 2)
                else:
                    entry["reason"] = f"{label} was scored by different evaluators or versions of one."
            elif before["scale"] != now["scale"] or before["judge_deployment"] != now["judge_deployment"]:
                entry["reason"] = f"{label} was judged by different deployments or on different scales."
            elif not all(before.get(key) and before.get(key) == now.get(key)
                         for key in ("judge_model", "judge_model_version")):
                # A deployment name is only an alias: its model or version may have changed between the runs.
                entry["reason"] = f"{label} was judged by different or unknown judge models or versions."
            else:
                entry["delta"] = round(now["mean"] - before["mean"], 2)
            entries[key] = entry
        if entries:
            found[config_id] = entries
    return found


def tracking_verdict(verdict, interval):
    """Keep the current gate verdict; label a pass-rate gain only when its paired interval is above zero."""
    if verdict == "ok" and interval and interval[0] > 0:
        return "improvement"
    return verdict
