"""Compare agent settings side by side: plan, run, import, compare and render an experiment.

An experiment runs one agent on one set of test cases under several configurations, several times each, and
produces one report: quality, speed, cost and safety, with a verdict for each configuration against a baseline.

  python evaluations/experiments.py plan experiment.json      what would run and what it would cost (offline)
  python evaluations/experiments.py run experiment.json       the same plan; add --live --max-cost-usd to spend
  python evaluations/experiments.py import evidence...        a report from evidence that already exists (free)
  python evaluations/experiments.py compare report.json       recompute the verdicts, maybe against another baseline
  python evaluations/experiments.py compare report.json --gate  fail unless every comparison is ok (offline CI)
  python evaluations/experiments.py render report.json        a markdown summary
  python evaluations/experiments.py score report.json --definition experiment.json --transcripts answers.jsonl
      --evaluator my_evaluators.py:function                   add your own evaluator's scores as a column (offline)
  python evaluations/experiments.py quick --agent A --version V --question "..."
                                                              Quick Check one Foundry agent version (offline plan;
                                                              add --live --max-cost-usd to ask it)
"""
from __future__ import annotations

import argparse
import asyncio
import functools
import json
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import experiment_report as er
import experiment_compare
import experiments_external
import experiments_import as importer
import experiments_judge as judge_scoring
import experiments_quick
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


def refusals(plan, max_cost_usd, environ, *, resume=False):
    """Reasons `run --live` must not start, in plain words. Empty means it may."""
    reasons = []
    if library_runs.in_ci(environ):
        reasons.append("An experiment calls Foundry and costs money, so it never runs in CI.")
    reasons += plan["run_problems"]
    if plan["unpriced"]:
        reasons.append("No price in the committed price file, so the cap could not be checked: "
                       + ", ".join(plan["unpriced"]))
    elif not resume and plan["total"]["cost_likely"] > max_cost_usd:
        reasons.append(f"The estimate (about ${plan['total']['cost_likely']:,.2f}) is over your cap of ${max_cost_usd:,.2f}. "
                       "Use fewer configs, cases or repeats, or raise the cap on purpose.")
    return reasons


def valid_cap(value):
    return value is not None and math.isfinite(value) and value > 0


def shutdown_time(value):
    try:
        parsed = datetime.strptime(value, "%H:%M").time()
    except ValueError:
        raise argparse.ArgumentTypeError("use a UTC time in HH:MM format, e.g. 03:00") from None
    return parsed


def shutdown_preflight(args, calls, judge_batches, pacer, *, now):
    if not calls:
        return
    shutdown = datetime.combine(now.date(), args.shutdown_utc, tzinfo=timezone.utc)
    if shutdown <= now:
        shutdown += timedelta(days=1)
    seconds = judge_batches * 600
    for model, count in calls.items():
        limit = pacer.limit(model)
        tokens_per_call = runner.CALL_INPUT_TOKENS + runner.CALL_OUTPUT_TOKENS
        per_minute = min(limit["requests"], max(1, limit["tokens"] // tokens_per_call))
        seconds += count * args.seconds_per_call + ((count - 1) // per_minute) * 60
    if now + timedelta(seconds=seconds) >= shutdown:
        message = (f"Estimated remaining duration ({math.ceil(seconds / 60)} min) reaches the next daily runner "
                   f"shutdown ({shutdown:%Y-%m-%d %H:%M} UTC). Start earlier or use a shorter run.")
        if args.shutdown_policy == "refuse":
            raise library_runs.Stop(message, 2)
        say(f"Warning: {message}", error=True)


def resolve_run_path(path):
    if os.name != "nt":
        return Path(path).resolve()
    # Normalize Win32 trailing dots and spaces even for paths that do not exist yet.
    resolved = str(Path(os.path.abspath(path)).resolve())
    if resolved.upper().startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + resolved[8:])
    if resolved.startswith("\\\\?\\") and Path(resolved[4:]).drive:
        return Path(resolved[4:])
    return Path(resolved)


def check_distinct_paths(paths):
    """Refuse aliases before the checkpoint or any result file is written."""
    seen = []
    for label, path in paths.items():
        if path is None:
            continue
        try:
            resolved = resolve_run_path(path)
            try:
                info = resolved.stat()
            except FileNotFoundError:
                info = None
        except (OSError, RuntimeError) as error:
            raise library_runs.Stop(f"Cannot check the {label} path {path}: {error}", 2) from error
        for other_label, other, other_info in seen:
            same_file = info is not None and other_info is not None and os.path.samestat(info, other_info)
            if same_file or resolved.is_relative_to(other) or other.is_relative_to(resolved):
                raise library_runs.Stop(f"The {label} and {other_label} paths must be distinct: {resolved} and {other}.", 2)
        seen.append((label, resolved, info))


def save_transcripts(path, tally):
    """Each finished run's answer and tool receipts, one JSON line each, for triaging failures by hand."""
    if path is None:
        return
    try:
        er.write_artifact(path, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in tally.transcripts))
    except FileExistsError:
        raise library_runs.Stop(f"Transcript {path} already exists; use a new --transcripts path.", 2) from None
    except OSError as error:
        raise library_runs.Stop(f"Cannot save transcript {path}: {error}", 2) from error
    say(f"Saved {len(tally.transcripts)} transcripts to {path}.")


def command_run(args, *, open_client, clock, sleep, environ):
    experiment, dataset_id, cases, plan = prepare(args.experiment)
    for line in runner.plan_lines(plan):
        say(line)
    if not args.live:
        if args.resume or args.interrupted_cost_usd is not None:
            raise library_runs.Stop("--resume and --interrupted-cost-usd require --live.", 2)
        say("")
        say("Dry run: nothing was sent. To run it for real, add --live and --max-cost-usd <dollars>.")
        return 0
    if not valid_cap(args.max_cost_usd):
        raise library_runs.Stop("--live needs --max-cost-usd, a cap in dollars above zero. The run stops when it is reached.", 2)
    if not valid_cap(args.seconds_per_call) or args.seconds_per_call > 3600:
        raise library_runs.Stop("--seconds-per-call must be above zero and at most 3600.", 2)
    charge = args.interrupted_cost_usd
    if charge is not None and (not args.resume or not math.isfinite(charge) or charge < 0):
        raise library_runs.Stop("--interrupted-cost-usd requires --resume and a finite, nonnegative amount.", 2)
    if args.resume and not args.model_revision:
        raise library_runs.Stop("--resume needs the same --model-revision recorded before the first run.", 2)
    if args.model_revision and experiment["deployed_agent"] and any(
        "version" not in runner.agent_reference(experiment, config) for config in experiment["configs"]
    ):
        raise library_runs.Stop("Set an explicit version for each deployed-agent reference in a resumable run.", 2)
    reasons = refusals(plan, args.max_cost_usd, environ, resume=args.resume)
    if reasons:
        say("")
        for reason in reasons:
            say(f"Not running: {reason}")
        return 2
    endpoint = library_runs.validate_endpoint(args.endpoint or environ.get(library_runs.ENV_ENDPOINT))
    experiment_id = experiment["experiment_id"]
    output = args.output or er.report_path(experiment_id)
    checkpoint_base = output if args.output else runner.PARTIAL_DIR / experiment_id
    checkpoint_path = args.checkpoint or checkpoint_base.with_suffix(".checkpoint.sqlite3")
    check_distinct_paths({
        "definition": args.experiment, "dataset": experiment["dataset"].get("path") or runner.CASES_PATH,
        "report": output, "transcript": args.transcripts, "checkpoint": checkpoint_path,
        "partial report": runner.partial_path(experiment_id),
    })
    if (output.exists() or output.is_symlink()) and not args.overwrite:
        raise library_runs.Stop(f"{output} already exists; pass --overwrite to replace it, or --output to write elsewhere.", 2)
    if args.transcripts and (args.transcripts.exists() or args.transcripts.is_symlink()):
        raise library_runs.Stop(f"Transcript {args.transcripts} already exists; use a new --transcripts path.", 2)
    pacer = library_runs.Pacer(library_runs.parse_limits(args.limits), clock, sleep)
    prices = load_prices()
    identity = runner.checkpoint_identity(experiment, dataset_id, cases, prices, endpoint, args.model_revision)
    now = datetime.now(timezone.utc)
    if not args.resume:
        _, calls, judge_batches, _ = runner.remaining_work(experiment, cases, prices, runner.Tally(None))
        shutdown_preflight(args, calls, judge_batches, pacer, now=now)
    with runner.open_checkpoint(checkpoint_path, identity, resume=args.resume) as checkpoint:
        say(f"Checkpoint: {checkpoint_path}")
        checkpoint.reconcile(charge, cases)
        previous = checkpoint.tally(args.max_cost_usd)
        count, calls, judge_batches, estimate = runner.remaining_work(experiment, cases, prices, previous)
        if count and args.resume:
            if previous.unpriced_calls():
                raise library_runs.Stop("Checkpoint contains unpriced calls; remaining spend cannot be capped safely.", 2)
            counted = previous.spent + previous.unpriced_at_most
            if counted >= args.max_cost_usd or estimate > args.max_cost_usd:
                raise library_runs.Stop(f"Recorded spend (${previous.spent:.4f}"
                                        + (f", plus ${previous.unpriced_at_most:.4f} the cap counted for calls that "
                                           "named no model or no tokens" if previous.unpriced_at_most else "")
                                        + f") plus remaining work exceeds your cap of ${args.max_cost_usd:.4f} or "
                                        "leaves no room for more calls.", 2)
            shutdown_preflight(args, calls, judge_batches, pacer, now=now)
        say(f"Running {count} remaining conversations, stopping at ${args.max_cost_usd:,.2f} "
            f"(already recorded ${previous.spent:.4f}).")
        return finish_run(args, experiment, dataset_id, cases, prices, endpoint, output, checkpoint, count,
                          open_client=open_client, clock=clock, sleep=sleep, pacer=pacer)


def finish_run(args, experiment, dataset_id, cases, prices, endpoint, output, checkpoint, count, *,
               open_client, clock, sleep, pacer):
    created_at = er.now_utc()
    judge_config = experiment["judge"]
    if open_client is None:
        # Streamed, so each conversation's first call is timed to its first token (benchmark_core.streaming).
        opener = foundry_evaluators.open_live if judge_config else library_runs.open_live_client
        open_client = functools.partial(opener, stream=True)
    try:
        if count:
            with open_client(endpoint) as connection:
                judge = None
                if judge_config:
                    send, eval_client = connection
                    judge = judge_scoring.FoundryJudge(eval_client, experiment["experiment_id"], judge_config["deployment"],
                                                       judge_scoring.runnable(judge_config))
                else:
                    send = connection
                client = library_runs.PacedClient(send, pacer, clock=clock, sleep=sleep, log=say)
                tally = asyncio.run(runner.run_experiment(experiment, cases, prices, client, today=created_at[:10],
                                                          max_cost_usd=args.max_cost_usd, log=say, judge=judge,
                                                          require_priced=args.require_priced, checkpoint=checkpoint))
        else:
            instructions, problems = runner.resolve_instructions(experiment)
            if problems:
                raise er.ReportError(problems)
            tally = checkpoint.tally(args.max_cost_usd, instructions)
    except runner.Aborted as stop:
        saved = runner.save_partial(experiment["experiment_id"], stop.tally)
        say(f"Finished runs were saved to {saved}.", error=True)
        raise
    try:
        report = runner.build_report(experiment, cases, dataset_id, tally, prices, created_at=created_at,
                                     definition_name=Path(args.experiment).name, model_revision=args.model_revision)
        report["provenance"].update(checkpoint.scoring_provenance())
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
    save_transcripts(args.transcripts, tally)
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
    prefix = limits_prefix(report)
    for comparison in report["comparisons"]:
        say(f"  {prefix}{comparison['config_id']} vs {comparison['vs']}: {comparison['verdict']}")
    return 0


def limits_prefix(report):
    """The label in front of each verdict line when the report's numbers were not measured, else nothing."""
    return f"{er.LIMITS_READING}: " if er.is_unmeasured(report) else ""


def command_regression(args):
    baseline, candidate = [er.load_report(path) for path in (args.baseline, args.candidate)]
    baseline_id, candidate_id = baseline["experiment_id"], candidate["experiment_id"]
    if baseline_id == candidate_id:
        raise ValueError("Pick two different saved runs.")
    found = experiment_compare.compare([baseline, candidate], baseline_id)
    if found["status"] == "mismatch":
        for reason in found["reasons"]:
            say(reason, error=True)
        return 2
    for report in (baseline, candidate):
        if er.is_unmeasured(report):
            raise ValueError(f"{report['experiment_id']}: the report's evidence is not recorded, so it can't pass a gate.")
    verdict = found["paired"][candidate_id]["tracking_verdict"]
    say(f"{candidate_id} vs {baseline_id}: {verdict}")
    for reason in found["comparisons"][0]["reasons"]:
        say(f"  {reason}")
    return 0 if verdict in ("ok", "improvement") else 1


def command_compare(args):
    report = er.load_report(args.report)
    updated = recompute(report, args.baseline, threshold_overrides(args))
    if args.write:
        er.write_report(updated, args.output or args.report, overwrite=True)
        say(f"Wrote {args.output or args.report}")
    labels = {config["id"]: config["label"] for config in updated["configs"]}
    say(f"Baseline: {labels[updated['baseline_config_id']]}")
    prefix = limits_prefix(updated)
    for comparison in updated["comparisons"]:
        say(f"{prefix}{labels[comparison['config_id']]}: {comparison['verdict']}")
        for reason in comparison["reasons"]:
            say(f"  {reason}")
    changed = [after["config_id"] for before, after in zip(report["comparisons"], updated["comparisons"], strict=False)
               if before != after]
    if not args.write and (changed or len(report["comparisons"]) != len(updated["comparisons"])):
        say("")
        say("These differ from the stored comparisons. Add --write to save them.")
    if args.gate:
        if er.is_unmeasured(updated):
            evidence = updated.get("evidence_class")
            what = f"is {evidence}, not measured by this tool" if evidence else "is not recorded"
            say(f"Gate failed: the report's evidence {what}, so it can't pass a gate.", error=True)
            return 1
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


def command_score(args):
    if args.output is None and not args.overwrite:
        raise library_runs.Stop("Choose where the scored report goes: --output for a new file, or --overwrite to "
                                "update the report itself.", 2)
    output = args.output or args.report
    if args.output:
        check_distinct_paths({"report": args.report, "output": args.output})
    check_distinct_paths({"definition": args.definition, "transcripts": args.transcripts, "output": output,
                          "details": args.details})
    for path, replaceable in ((output, args.overwrite), (args.details, False)):
        if path and (path.exists() or path.is_symlink()) and not replaceable:
            raise library_runs.Stop(f"{path} already exists; choose another path.", 2)
    report = er.load_report(args.report)
    experiment = runner.load_experiment(args.definition)
    dataset_id, cases = runner.select_cases(experiment)
    updated, key, details = experiments_external.score_report(
        report, experiment, dataset_id, cases, args.transcripts, args.evaluator, replace=args.overwrite, say=say)
    er.write_report(updated, output, overwrite=args.overwrite)
    say(f"Saved {output} with the column {key}. Pass rates and verdicts are unchanged.")
    for result in updated["results"]:
        entry = result["evaluator_scores"][key]
        shown = f"mean {entry['mean']:g}" if entry["status"] == "measured" else entry["status"]
        say(f"  {result['config_id']}: {shown} ({entry['scored']} of {entry['sent']} answers scored)")
    if args.details:
        try:
            er.write_artifact(args.details, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in details))
        except OSError as error:
            raise library_runs.Stop(f"The report was saved, but not the details file {args.details}: {error}", 2) from error
        say(f"Saved each answer's score and comment to {args.details}. Comments can quote answers, so keep it out of Git.")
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
                     help="after the report is saved, write answer text and tool receipts to a new file; keep it out of Git")
    run.add_argument("--overwrite", action="store_true", help="replace the report file if it exists")
    run.add_argument("--checkpoint", type=Path, help="override the path of the private, durable SQLite checkpoint")
    run.add_argument("--resume", action="store_true", help="continue from an existing checkpoint, without replaying cases")
    run.add_argument("--model-revision", help="verified version identifier for the deployment set; record on both runs")
    run.add_argument("--interrupted-cost-usd", type=float, metavar="DOLLARS",
                     help="reconciled full charge for an ambiguous in-flight case or judge batch; do not resend it")
    run.add_argument("--shutdown-utc", type=shutdown_time, default="03:00", metavar="HH:MM",
                     help="daily VM cutoff in UTC (default: 03:00)")
    run.add_argument("--shutdown-policy", choices=("warn", "refuse"), default="warn",
                     help="what to do when estimated work reaches the cutoff (default: warn)")
    run.add_argument("--seconds-per-call", type=float, default=30, metavar="SECONDS",
                     help="agent call duration for shutdown preflight, before pacing (default: 30)")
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
    regression = commands.add_parser("regression", allow_abbrev=False,
                                     help="offline CI gate against a saved single-setup baseline report")
    regression.add_argument("baseline", type=Path)
    regression.add_argument("candidate", type=Path)
    score = commands.add_parser("score", allow_abbrev=False,
                                help="add your own evaluator's scores to a finished report as a column (offline)")
    score.add_argument("report", type=Path)
    score.add_argument("--definition", type=Path, required=True, help="the experiment definition the report came from")
    score.add_argument("--transcripts", type=Path, required=True, metavar="JSONL",
                       help="the answers saved by the same run's --transcripts")
    score.add_argument("--evaluator", required=True, metavar="FILE.py:FUNCTION",
                       help="your function; its file runs on this machine with your permissions")
    score.add_argument("--output", type=Path, help="write the scored report to a new file")
    score.add_argument("--overwrite", action="store_true",
                       help="replace the output file, or the report itself without --output, and a column of the same name")
    score.add_argument("--details", type=Path, metavar="JSONL",
                       help="also write each answer's score and comment to a new local file; keep it out of Git")
    show = commands.add_parser("render", allow_abbrev=False, help="print a markdown summary of a report")
    show.add_argument("report", type=Path)
    experiments_quick.add_parser(commands)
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
        if args.command == "regression":
            return command_regression(args)
        if args.command == "score":
            return command_score(args)
        if args.command == "quick":
            return experiments_quick.command_quick(args, open_client=open_client, environ=environ, clock=clock)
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
