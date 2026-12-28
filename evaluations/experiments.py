"""Compare agent settings side by side: plan, run, import, compare and render an experiment.

An experiment runs one agent on one set of test cases under several configurations, several times each, and
produces one report: quality, speed, cost and safety, with a verdict for each configuration against a baseline.

  python evaluations/experiments.py plan experiment.json      what would run and what it would cost (offline)
  python evaluations/experiments.py run experiment.json       the same plan; add --live --max-cost-usd to spend
  python evaluations/experiments.py import evidence...        a report from evidence that already exists (free)
  python evaluations/experiments.py compare report.json       recompute the verdicts, maybe against another baseline
  python evaluations/experiments.py compare report.json --gate  fail unless every comparison is ok (offline CI)
  python evaluations/experiments.py render report.json        a markdown summary
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time
from pathlib import Path

import experiment_report as er
import experiments_import as importer
import experiments_judge as judge_scoring
import experiments_run as runner
import foundry_evaluators
import library_runs
import scorecards
from experiments_render import render
from experiments_verdict import recompute

THRESHOLD_FLAGS = {
    "max_pass_rate_drop": ("--max-pass-rate-drop", float, "the most the pass rate may fall, as a fraction (0.05 = 5 points)"),
    "max_p50_latency_increase_pct": ("--max-latency-increase-pct", float, "the most the median latency may rise, in percent"),
    "max_cost_increase_pct": ("--max-cost-increase-pct", float, "the most the cost may rise, in percent"),
    "max_cold_start_increase_pct": ("--max-cold-start-increase-pct", float, "the most the cold start may rise, in percent"),
    "max_judge_score_drop": ("--max-judge-score-drop", float, "the most the mean judge score may fall, in score points"),
    "min_repeats": ("--min-repeats", int, "fewer repeats than this makes a difference inconclusive"),
    "min_cases": ("--min-cases", int, "fewer cases than this makes a difference inconclusive"),
}


def add_threshold_flags(parser):
    for key, (flag, kind, help_text) in THRESHOLD_FLAGS.items():
        parser.add_argument(flag, dest=key, type=kind, default=None, metavar="N", help=help_text)


def threshold_overrides(args):
    return {key: getattr(args, key) for key in THRESHOLD_FLAGS if getattr(args, key) is not None}


def say(text="", *, error=False):
    library_runs.say(text, error=error)


def load_prices(path=None):
    return er.read_json(path or scorecards.PRICES)


def prepare(path):
    """The experiment definition, its cases and the plan. No network."""
    experiment = runner.load_experiment(path)
    dataset_id, cases = runner.select_cases(experiment)
    return experiment, dataset_id, cases, runner.build_plan(experiment, cases, load_prices())


def command_plan(args):
    _, _, _, plan = prepare(args.experiment)
    for line in runner.plan_lines(plan):
        say(line)
    return 0


def refusals(plan, max_cost_usd, environ):
    """Reasons `run --live` must not start, in plain words. Empty means it may."""
    reasons = []
    if library_runs.in_ci(environ):
        reasons.append("An experiment calls Foundry and costs money, so it never runs in CI.")
    reasons += plan["run_problems"]
    if plan["unpriced"]:
        reasons.append("No price in the committed price file, so the cap could not be checked: "
                       + ", ".join(plan["unpriced"]))
    elif plan["total"]["cost_likely"] > max_cost_usd:
        reasons.append(f"The estimate (about ${plan['total']['cost_likely']:,.2f}) is over your cap of ${max_cost_usd:,.2f}. "
                       "Use fewer configs, cases or repeats, or raise the cap on purpose.")
    return reasons


def valid_cap(value):
    return value is not None and math.isfinite(value) and value > 0


def save_transcripts(path, tally):
    """Each finished run's answer and tool receipts, one JSON line each, for triaging failures by hand."""
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in tally.transcripts), encoding="utf-8")
    say(f"Saved {len(tally.transcripts)} transcripts to {path}.")


def command_run(args, *, open_client, clock, sleep, environ):
    experiment, dataset_id, cases, plan = prepare(args.experiment)
    for line in runner.plan_lines(plan):
        say(line)
    if not args.live:
        say("")
        say("Dry run: nothing was sent. To run it for real, add --live and --max-cost-usd <dollars>.")
        return 0
    if not valid_cap(args.max_cost_usd):
        raise library_runs.Stop("--live needs --max-cost-usd, a cap in dollars above zero. The run stops when it is reached.", 2)
    reasons = refusals(plan, args.max_cost_usd, environ)
    if reasons:
        say("")
        for reason in reasons:
            say(f"Not running: {reason}")
        return 2
    endpoint = library_runs.validate_endpoint(args.endpoint or environ.get(library_runs.ENV_ENDPOINT))
    output = Path(args.output) if args.output else er.report_path(experiment["experiment_id"])
    if output.exists() and not args.overwrite:
        raise library_runs.Stop(f"{output} already exists; pass --overwrite to replace it, or --output to write elsewhere.", 2)
    pacer = library_runs.Pacer(library_runs.parse_limits(args.limits), clock, sleep)
    say("")
    say(f"Running {plan['total']['runs']} conversations, stopping at ${args.max_cost_usd:,.2f}.")
    prices = load_prices()
    created_at = er.now_utc()
    judge_config = experiment["judge"]
    if open_client is None:
        open_client = foundry_evaluators.open_live if judge_config else library_runs.open_live_client
    try:
        with open_client(endpoint) as connection:
            judge = None
            if judge_config:
                send, eval_client = connection
                judge = judge_scoring.FoundryJudge(eval_client, experiment["experiment_id"], judge_config["deployment"])
            else:
                send = connection
            client = library_runs.PacedClient(send, pacer, clock=clock, sleep=sleep, log=say)
            tally = asyncio.run(runner.run_experiment(experiment, cases, prices, client,
                                                      today=created_at[:10], max_cost_usd=args.max_cost_usd, log=say,
                                                      judge=judge, require_priced=args.require_priced))
    except runner.Aborted as stop:
        save_transcripts(args.transcripts, stop.tally)
        saved = runner.save_partial(experiment["experiment_id"], stop.tally)
        say(f"Finished runs were saved to {saved}.", error=True)
        raise
    save_transcripts(args.transcripts, tally)
    try:
        report = runner.build_report(experiment, cases, dataset_id, tally, prices, created_at=created_at,
                                     definition_name=Path(args.experiment).name)
        er.write_report(report, output, overwrite=args.overwrite)
    except Exception:
        saved = runner.save_partial(experiment["experiment_id"], tally)
        say(f"The report could not be written; the finished runs (about ${tally.spent:,.2f} spent at list prices) "
            f"were saved to {saved}.", error=True)
        raise
    spent = f"about ${tally.spent:,.2f} spent at list prices"
    if tally.unpriced_calls():
        spent = (f"about ${tally.spent:,.2f} spent at list prices on the {tally.priced_calls()} calls that could be "
                 f"priced; {tally.unpriced_calls()} calls had no price and are not counted")
    say(f"Wrote {output} ({spent}).")
    if tally.blocked_runs():
        say(f"{tally.blocked_runs()} runs were blocked by the platform content filter, so the agent did not answer "
            "them. They are listed as blocked and count as not passed.")
    return 0


def command_import(args):
    paths = [Path(path) for path in args.evidence]
    overrides = threshold_overrides(args)
    summaries = [importer.is_summary(path) for path in paths]
    reports = [not summary and importer.is_report(path) for path, summary in zip(paths, summaries, strict=True)]
    if any(reports):
        if not all(reports):
            raise ValueError("pool reports only with other reports, not with evidence files")
        if not args.id:
            raise ValueError("--id is required when pooling reports")
        report = importer.from_reports(paths, experiment_id=args.id, title=args.title, baseline=args.baseline,
                                       thresholds=overrides, created_at=args.created_at)
    elif any(summaries):
        if len(paths) > 1:
            raise ValueError("a summary evidence file stands alone; import it without other files")
        report = importer.from_summary(paths[0], experiment_id=args.id, title=args.title, baseline=args.baseline,
                                       thresholds=overrides, created_at=args.created_at)
    else:
        if not args.id:
            raise ValueError("--id is required when importing library answers")
        report = importer.from_library(paths, experiment_id=args.id, title=args.title, baseline=args.baseline,
                                       thresholds=overrides, created_at=args.created_at)
    output = Path(args.output) if args.output else er.report_path(report["experiment_id"])
    er.write_report(report, output, overwrite=args.overwrite)
    say(f"Wrote {output}")
    for comparison in report["comparisons"]:
        say(f"  {comparison['config_id']} vs {comparison['vs']}: {comparison['verdict']}")
    return 0


def command_compare(args):
    report = er.load_report(args.report)
    updated = recompute(report, args.baseline, threshold_overrides(args))
    if args.write:
        er.write_report(updated, args.output or args.report, overwrite=True)
        say(f"Wrote {args.output or args.report}")
    labels = {config["id"]: config["label"] for config in updated["configs"]}
    say(f"Baseline: {labels[updated['baseline_config_id']]}")
    for comparison in updated["comparisons"]:
        say(f"{labels[comparison['config_id']]}: {comparison['verdict']}")
        for reason in comparison["reasons"]:
            say(f"  {reason}")
    changed = [after["config_id"] for before, after in zip(report["comparisons"], updated["comparisons"], strict=False)
               if before != after]
    if not args.write and (changed or len(report["comparisons"]) != len(updated["comparisons"])):
        say("")
        say("These differ from the stored comparisons. Add --write to save them.")
    if args.gate:
        if not updated["comparisons"]:
            say("Gate failed: the report has no candidate comparisons.", error=True)
            return 1
        if any(comparison["verdict"] != "ok" for comparison in updated["comparisons"]):
            say("Gate failed: every comparison must be ok; regression and inconclusive verdicts do not pass.", error=True)
            return 1
        say("Gate passed: every comparison is ok.")
    return 0


def command_render(args):
    for line in render(er.load_report(args.report)):
        print(line)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", allow_abbrev=False, help="show the matrix, the model calls and the cost (offline)")
    plan.add_argument("experiment", type=Path)
    run = commands.add_parser("run", allow_abbrev=False,
                              help="show the plan; with --live and --max-cost-usd, run it (BILLABLE)")
    run.add_argument("experiment", type=Path)
    run.add_argument("--live", action="store_true", help="BILLABLE: send the requests to Foundry. Without it, a dry run.")
    run.add_argument("--max-cost-usd", type=float, metavar="DOLLARS",
                     help="required with --live: refuse to start above this estimate, and stop when this much is spent")
    run.add_argument("--require-priced", action="store_true",
                     help="stop after any agent call that cannot be priced instead of continuing with unknown spend")
    run.add_argument("--endpoint", help=f"Foundry project URL (default: {library_runs.ENV_ENDPOINT})")
    run.add_argument("--limits", help='JSON per-minute limits for deployments with more quota than the default, '
                                      'like {"gpt-5.4": {"tokens": 30000, "requests": 30}}')
    run.add_argument("--output", type=Path, help="where to write the report (default: evaluations/experiments/reports/<id>.json)")
    run.add_argument("--transcripts", type=Path, metavar="JSONL",
                     help="also save each finished run's answer text and tool receipts here, for triage; "
                          "keep it out of Git")
    run.add_argument("--overwrite", action="store_true", help="replace the report file if it exists")
    imp = commands.add_parser("import", allow_abbrev=False,
                              help="build a report from evidence that already exists, with no model calls")
    imp.add_argument("evidence", nargs="+", type=Path,
                     help="recorded library answers (.jsonl), one summary evidence file (.json), or two or more "
                          "live reports of the same configs on different cases, pooled from their per-run rows")
    imp.add_argument("--id", help="experiment id (required for library answers)")
    imp.add_argument("--title")
    imp.add_argument("--baseline", help="config id to compare the others with")
    imp.add_argument("--created-at", help="ISO 8601 UTC time to record (default: now)")
    imp.add_argument("--output", type=Path, help="where to write the report (default: evaluations/experiments/reports/<id>.json)")
    imp.add_argument("--overwrite", action="store_true", help="replace the report file if it exists")
    add_threshold_flags(imp)
    compare = commands.add_parser("compare", allow_abbrev=False,
                                  help="recompute the comparisons, maybe against another baseline or limits")
    compare.add_argument("report", type=Path)
    compare.add_argument("--baseline", help="config id to compare the others with")
    compare_mode = compare.add_mutually_exclusive_group()
    compare_mode.add_argument("--write", action="store_true",
                              help="save the new comparisons (to --output, or into the report)")
    compare_mode.add_argument("--gate", action="store_true",
                              help="offline CI: exit 1 unless at least one comparison exists and every verdict is ok")
    compare.add_argument("--output", type=Path)
    add_threshold_flags(compare)
    show = commands.add_parser("render", allow_abbrev=False, help="print a markdown summary of a report")
    show.add_argument("report", type=Path)
    return parser


def main(argv=None, *, open_client=None, clock=time.monotonic, sleep=asyncio.sleep,
         environ=None):
    args = build_parser().parse_args(argv)
    environ = os.environ if environ is None else environ
    try:
        if args.command == "plan":
            return command_plan(args)
        if args.command == "run":
            return command_run(args, open_client=open_client, clock=clock, sleep=sleep, environ=environ)
        if args.command == "import":
            return command_import(args)
        if args.command == "compare":
            return command_compare(args)
        return command_render(args)
    except library_runs.Stop as stop:
        say(f"Stopped: {stop}", error=True)
        return stop.code
    except er.ReportError as error:
        say(f"Error: {error}", error=True)
        for problem in error.problems[5:]:
            say(f"  {problem}", error=True)
        return 2
    except (ValueError, KeyError) as error:
        say(f"Error: {error}", error=True)
        return 2
    except KeyboardInterrupt:
        say("Interrupted.", error=True)
        return 130


if __name__ == "__main__":
    sys.exit(main())
