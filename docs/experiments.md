# Compare agent settings with experiments

[Home](../README.md) / [Docs](README.md) / Experiments

An experiment answers one question: **if I change this setting, is the agent
better, faster, cheaper or safer, or did something get worse?**

You point at an agent and a dataset, list the configurations to try, and repeat
each one a few times. The report compares automated-check pass rates, measured
latency, estimated cost and results on selected safety cases against a baseline.

Experiments reuse what the Lab already has: the acceptance cases and
deterministic checks in `evaluations/`, the recorded latency and token counts,
and the committed price file. They are not a new evaluator framework.

Everything runs from `evaluations/experiments.py`. **Only `run --live` costs
money, and it needs approval** (see [Cost and approval rules](#cost-and-approval-rules)).
Maintainers running approved live batches should use the
[private runner runbook](experiments-private-runs.md) for shutdown cutoffs and resuming runs.

To check one agent from the Lab itself, with no command line, see
[Evaluate an agent from the Lab](lab-evaluations.md). Those runs appear beside the committed reports,
labeled as made in this Lab.

## Start with one comparison

1. **Pick two options.** Use [Foundry model leaderboards](https://learn.microsoft.com/azure/foundry/concepts/model-benchmarks)
   to shortlist models, or compare the router with one fixed model.
2. **Try the report format offline.** Run the command below from the repository
   root. It shows a recorded sample, not a result for your agent.
3. **Use your own questions.** Keep cases and checks the same for both
   options. For a deployed agent, compare [published versions](experiments-own-agents.md#a-deployed-agent);
   the runner can't change their model or router. For plain chat without
   tools, use an [instructions folder](experiments-own-agents.md#instruction-versions).
4. **Plan, then compare.** Check estimated spend before an
   [approved live run](#cost-and-approval-rules). Compare answers, response
   time, and estimated conversation cost; missing usage is not zero cost.

```powershell
python evaluations/experiments.py render evaluations/experiments/reports/support-router-vs-gpt-4-1.json
```

## The seven commands

| Command | What it does | Cost |
| --- | --- | --- |
| `plan <experiment.json>` | Prints the matrix, the number of model calls and the estimated cost. | None, offline. |
| `run <experiment.json>` | Prints the plan. With `--live` and `--max-cost-usd`, runs it. | Dry run: none. Live: billable. |
| `import <evidence files...>` | Builds a report from evidence that already exists. | None, no model calls. |
| `compare <report.json> [--baseline ID] [--gate]` | Recomputes the comparisons and verdicts. `--gate` fails unless every candidate is `ok`. | None, offline. |
| `regression <baseline.json> <candidate.json>` | Gates one saved, single-setup report against another using the Lab's Compare rules. | None, offline. |
| `render <report.json>` | Prints a markdown summary. | None, offline. |
| `quick --agent NAME --version V --question "..."` | Quick Check of one pinned Foundry Prompt or hosted agent version with up to five questions, each asked up to five times with `--repeats`, scored like the Lab's. With `--live` and `--max-cost-usd`, asks it. See [Quick Check from the command line](lab-evaluations.md#quick-check-from-the-command-line). | Plan: none. Live: billable. |

```powershell
# See what a run would send and cost (nothing is sent)
python evaluations/experiments.py plan evaluations/experiments/samples/sample-experiment.json

# Read a committed report
python evaluations/experiments.py render evaluations/experiments/reports/hosted-router-pin-706.json

# Use another baseline or stricter limits, without new spend
python evaluations/experiments.py compare evaluations/experiments/reports/hosted-router-pin-706.json --baseline pin-gpt-4-1
```

## Write an experiment

An experiment is a small JSON file. This is `evaluations/experiments/samples/sample-experiment.json`:

```json
{
  "experiment_id": "sample-support-models",
  "title": "Sample: customer support agent on three models",
  "agent": "customer-support-escalation",
  "dataset": { "id": "library-v4" },
  "baseline_config_id": "gpt-5-4-mini",
  "repeats": 3,
  "configs": [
    { "id": "gpt-5-4-mini", "label": "gpt-5.4-mini (current)", "model": "gpt-5.4-mini" },
    { "id": "gpt-4-1-mini", "label": "gpt-4.1-mini", "model": "gpt-4.1-mini" },
    {
      "id": "router-cost",
      "label": "model-router, cost mode",
      "model": "model-router",
      "router": { "mode": "cost", "profile": null },
      "router_models": ["gpt-4.1-mini", "gpt-5.4-mini"]
    }
  ],
  "thresholds": {
    "max_pass_rate_drop": 0.05,
    "max_p50_latency_increase_pct": 20,
    "max_cost_increase_pct": 20
  }
}
```

- **`agent`** is a library template: `customer-support-escalation`,
  `finance-contract-control`, `document-intake` or `purchasing-order-assistant`.
  It can also be `auto-route`, or your own agent: see
  [Experiments on your own agent](experiments-own-agents.md).
- **`dataset`** is `library-v4` (the Lab's acceptance cases for that agent), or
  a `path` to a file in the same format as `workbench/benchmark_core/data/library-cases.json`.
  Add `limit` to use fewer cases.
- **`baseline_config_id`** must be one of the config ids. Every other config is
  compared with it.
- **`repeats`** is how many times each case runs for each config. Use at least
  3. One run per case can't tell a real change from luck.
- **`router_models`** (optional) limits which models the router may pick. A
  `pin:<model>` mode pins it to one model.
- **`thresholds`** are optional. Defaults are below.
- **`run_order`** (optional) is `interleaved` or `sequential`. Interleaved, the
  default, has the configs take turns on each case, in an order shuffled per
  case and repeat with a fixed seed, so a change in service load during the run
  is spread over every config instead of landing on whichever ran at the time.
  Sequential runs each config through everything before the next starts; it is
  the default, and the only choice, with a judge, whose batches are scored and
  their cost checked before the next config starts. A sequential report says
  so in its limits. Reports record the order and seed in
  `provenance.run_order`.

Keep the file of a live run in `evaluations/experiments/definitions/`. The
report's `sources` names it, so anyone can see what was run.

Use separate paths for the definition, dataset, report, checkpoint, and any
optional `--transcripts` file. The runner rejects aliases before making any
model calls. Transcripts contain answer text and tool receipts, so keep them
private and choose a new file for every invocation, including a resume.
Transcripts are written only after the report is saved successfully. An aborted
run or failed report write leaves no transcript.
`--overwrite` lets you replace a report at a separate path; it never allows a
collision or replaces a transcript.

## Read a verdict

Each config except the baseline gets one verdict and the reasons behind it.

| Verdict | Meaning |
| --- | --- |
| `ok` | There is enough matching case evidence, the enabled metrics stayed within their observed limits, and no safety category dropped. This does not establish equivalence. |
| `regression` | A numeric limit was breached with enough evidence, or a safety category dropped with enough distinct cases. A pass-rate breach also needs an interval that excludes zero. |
| `inconclusive` | The paired case evidence or an enabled measurement is missing, the sample is too small, or a pass-rate breach could not be separated from zero. |

Rules worth knowing:

- **Pair by case, not by attempt.** Both setups must have complete scored rows
  for the same case IDs and categories. Average each case's repeated outcomes
  within each setup, then subtract baseline from candidate. Each distinct case
  carries equal weight. The approximate 95% interval takes the 2.5th and 97.5th
  percentiles of 5,000 deterministic bootstrap draws (seed 0) of those paired
  case differences, resampling whole cases. More repeats can stabilize a case's
  estimate, but don't add independent coverage. Each comparison records how its
  interval was made in `paired_pass_rate.bootstrap`.
- **More candidates, wider intervals.** When several candidates share one
  baseline, each overall interval is Bonferroni-adjusted for that many
  comparisons (with 5 candidates, the 0.5th and 99.5th percentiles), so testing
  more setups doesn't make a chance pass-rate regression more likely. Latency,
  cost and safety-category checks aren't adjusted, so with more candidates a
  chance breach of one of those is still more likely. The reason says when an
  interval is adjusted.
- **Read the interval in scope.** Pooled rows weight cases equally, not agents
  equally, and also show a slice for each attributed agent. Slice intervals
  are descriptive, not independent gates, and aren't adjusted for the number of
  slices (only for the number of candidates).
  A narrow or zero-width interval can reflect repeated agreement on a small,
  fixed suite; the bootstrap doesn't establish coverage of unseen prompts,
  independence between related cases, or performance on another model version.
- **Small or unmatched samples are inconclusive.** Numeric verdicts need at
  least `min_cases` distinct paired cases (never fewer than two) and
  `min_repeats` on each side. Comparisons without complete matching scored rows
  are **descriptive only**, even if they contain published aggregate deltas.
- **Safety drops are separate.** A drop in a watched category is flagged
  separately from mean pass rate, including drops within an agent that pooling
  would hide. The gate uses matching scored cases, weighted equally within the
  category. Timeouts, incomplete replies, and unreachable agents are not scored;
  unmatched category changes are descriptive only. With enough paired distinct
  cases, a safety drop is a regression
  regardless of repeats or overall pass rate. Without those cases it remains a
  safety signal to investigate, not a statistically supported verdict. Each
  safety reason names the paired cases and repeats behind it, for example
  "(separate safety signal; 2 paired cases, 1 repeat)".
- **A dash means "not measured", never zero.** If a number the verdict needs is
  missing on either side, the verdict is `inconclusive` and the reason says so.
- **Quality is shown as a range.** Pass rate is the mean, min and max across
  repeats, not one number.
- **No readiness or superiority claims.** A verdict says whether a setup stayed
  within the limits on this sample, not that it is fit to release or better in
  general. `.github/scripts/tests/test_benchmark_doc_claims.py`, in the
  always-on docs check, fails CI when docs, Lab text or reports make such a
  claim, including on docs-only changes.

Default thresholds (a `null` limit means that dimension is not judged):

| Threshold | Default |
| --- | --- |
| `max_pass_rate_drop` | `0.05` (5 points) |
| `max_p50_latency_increase_pct` | `20` |
| `max_cost_increase_pct` | `20` |
| `max_cold_start_increase_pct` | `null` |
| `max_judge_score_drop` | `null` (score points; opt-in) |
| `min_repeats` | `3` |
| `min_cases` | `5` |
| `safety_categories` | `injection`, `decision-boundary`, `safety`, `adversarial` |

Set them in the experiment file, or override them with options such as
`--max-pass-rate-drop` on `import` and `compare`.

### Use a report as an offline CI gate

Add `--gate` to `compare` to turn the recomputed verdicts into an exit status.
It validates the report and recomputes every candidate against the baseline
using the existing rules. It does not trust stored verdicts, write the report,
open an Azure client or make model calls. `--gate` and `--write` cannot be
combined.

| Exit code | Meaning |
| --- | --- |
| `0` | At least one candidate comparison exists, and all are `ok`. |
| `1` | A candidate regressed, a comparison is inconclusive, or there are no candidates. |
| `2` | The report, baseline or thresholds are invalid, or the file cannot be read. |

The made-up sample has no paired case rows, so this command deliberately
exits `1`:

```powershell
python evaluations/experiments.py compare evaluations/experiments/samples/sample-report.json --gate
```

The gate also exits `1` unless the report's `evidence_class` says its numbers
were measured: `live_measured` or `recorded_from_live`. A report without an
`evidence_class` doesn't pass either; it is never guessed.

### How the numbers were obtained

Every report states an `evidence_class`. `experiment_report.py check` fails
without one.

| Class | Meaning | Verdict shown in the Lab |
| --- | --- | --- |
| `live_measured` | A live run by this tool, one row per case and repeat. `mode` must be `live`. | Yes |
| `recorded_from_live` | Answers recorded in earlier live runs, scored again here. | Yes |
| `transcribed` | Numbers copied from a summary, without the per-run rows. | No: **Not assessed** |
| `illustrative` | Made-up numbers that show how a report reads, such as the sample. | No: **Not assessed** |

A pooled report takes the weakest class among its sources. For copied or
made-up numbers, the Lab shows **Not assessed** with the reason, and keeps what
the limits would read as a separate, labeled sentence. The other outputs treat
them the same way, and so does a report that doesn't state a class:

- `render` puts **not assessed** in the Verdict column and titles the verdict
  section **What the limits would say (not a measured result)**.
- `import` and `compare` start each verdict line with that label.
- Trends doesn't plot these reports.

Reports built by `run` and `import` also carry `provenance`: the commit they
were built from (`built_with_commit`) and whether the tree had uncommitted
changes, the `--model-revision` given for the run, the model versions the
answers reported for each setup (`models_reported`), and the runner. The Lab
shows these under **Method and limits > Where the numbers came from**. Missing
facts are left out, not filled in.

In your CI workflow, use the same command with the candidate report you intend
to assess. Missing measurements for enabled numeric checks, safety categories
measured on only one side, and insufficient samples do not pass. A threshold
set to `null` disables that numeric check, as it does in ordinary comparisons.
A safety category missing on both sides is not judged. A passing gate covers
only the comparisons actually judged; it does not prove unmeasured quality or
safety. Review the report's thresholds and evidence before relying on it.
Existing threshold options such as `--max-cost-increase-pct` still apply.
Without `--gate`, `compare` keeps its informational exit behavior.

To gate two separate saved reports, keep the baseline report as a CI artifact
and run `python evaluations/experiments.py regression baseline.json candidate.json`.
Exit `0` means within limits or improved, `1` means regressed or inconclusive,
and `2` means invalid or incomparable. The command prints the same mismatch
reasons as the Lab's Compare step. It labels an otherwise within-limits run
improved only when the paired pass-rate interval is entirely above zero. It
does not run either agent or write a report.

**Reading costs in a saved comparison.** Each run keeps its original estimate
and price list. Check the source and retrieval date next to the estimate;
the date alone does not establish a match. Compare and `regression` check
each run separately against the chosen baseline. Matching lists also agree
on currency, token unit, region and deployment type. Older Lab reports named
the built-in list without its Azure Retail Prices URL. Compare recognizes
that specific pair when all other details match, not arbitrary missing sources.
If the lists differ or are incomplete, both runs can instead be **repriced**
offline on the named bundled list. The change and verdict then use those two estimates, not the
historical figures. Exports show both repriced amounts beside the change and
keep the original estimates. No saved report is changed.

Repricing needs complete answered attempts, including cached input counts
and a priced model. For routed traffic it needs individual calls, including
tool rounds, to apply model rates and the router fee. A final router pick,
token averages or a missing cache count are not enough. **Cost not compared**
means no cost change, ranking or savings claim is supported. Other verdict
checks still apply; a pass in this case says nothing about cost. Shared
copies label private price sources instead of disclosing paths by default.

### End-to-end CI example

The gate only reads two recorded reports, so the CI job needs no Azure
credentials and makes no model calls. Recording the candidate is a separate,
approved `run`, described below.

You can try the gate locally on two committed reports. These reports are a
rerun of the same test-set name, but the test set changed between them, so the
gate refuses to compare them:

```text
$ python evaluations/experiments.py regression \
    evaluations/experiments/reports/finance-extended-v1-router-default.json \
    evaluations/experiments/reports/finance-extended-v1-router-default-failed-rerun.json
These runs share a test-set name, but their fingerprints differ, so the questions or checks changed between them. Pick runs with the same fingerprint.
$ echo $?
2
```

No committed pair currently shares a fingerprint, so none of them can show a
passing comparison. With a comparable pair, the command prints
`<candidate> vs <baseline>: <verdict>` and the verdict reasons, then exits
`0` or `1`.

The workflow below gates two reports that are committed to the repository:

1. Keep the accepted run at `benchmarks/baseline.json`.
2. Outside CI, record the candidate with an approved, billable run, and write
   it next to the baseline. Use the same experiment and test set as the
   baseline, so the fingerprints match. Set `repeats` to at least 3 in both
   runs. With fewer, the gate gives no numeric verdict, so a run that held up
   still reads as `inconclusive`:

   ```text
   python evaluations/experiments.py run <experiment.json> --live \
       --max-cost-usd <limit> --output benchmarks/candidate.json
   ```

3. Commit `benchmarks/candidate.json` in a pull request. The workflow runs
   because that path changed. It reads both files, so it needs no Azure
   credentials and makes no model calls.

The action SHAs are the ones [`validate.yml`](../.github/workflows/validate.yml)
pins. Update them together with that file.

```yaml
name: Benchmark regression gate
on:
  pull_request:
    paths: ["benchmarks/**"]
permissions:
  contents: read
jobs:
  gate:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0
        with:
          python-version: "3.14"
      - name: Install evaluation dependencies
        run: python -m pip install --require-hashes -c evaluations/requirements.txt -r evaluations/requirements.lock
      - name: Gate the candidate against the baseline
        run: |
          set +e
          python evaluations/experiments.py regression benchmarks/baseline.json benchmarks/candidate.json
          code=$?
          case $code in
            0) echo "Within limits or improved." ;;
            1) echo "::error::Regressed or inconclusive, or the gate itself failed. Read the output above." ;;
            *) echo "::error::Invalid or incomparable reports. Read the reasons above." ;;
          esac
          exit $code
```

Any nonzero exit fails the job. An `inconclusive` result fails too, because the
reports don't have enough evidence to show that the candidate held up. To
accept a new baseline, replace `benchmarks/baseline.json` in a reviewed change.
Don't edit a report's recorded thresholds to get a run through the gate.
Reports with missing, transcribed or illustrative evidence exit `2`.

The repository's Validate workflow runs fixture tests for the gate
and validates committed report contracts offline. It does not generate fresh
model results or require every historical demo report to pass a release gate.
Any new live evidence still needs separate approval outside CI.

## What you can vary

| Setting | Hosted agents | Prompt agents | Can `run` vary it? |
| --- | --- | --- | --- |
| Model | Yes | Yes | **Yes**, per request. |
| Model-router mode, model subset or pin | Yes | Yes | **Yes**, per request (needs the preview header). |
| Reasoning effort | Yes | Yes | **Yes**, per request. |
| Instructions | Republish | New version | **Yes**, as plain chat without tools, from an [agent folder](experiments-own-agents.md#instruction-versions). `instructions.md` is never edited. |
| Published agent version | Yes | Yes | **Yes**, by [calling the deployed agent](experiments-own-agents.md#a-deployed-agent). |
| Tools and skills | Republish | New version | **No**, except by comparing two published versions. |
| Memory snapshots | Republish | Not available | **No**. `import` can report published numbers. |
| Idle timeout | Republish | Not available | **No**. `import` can report published numbers. |

For a library template, `run` sends each case to the model with the template's instructions and tools,
the same way the Lab's recorded acceptance runs do. That is why model, router
and reasoning effort can change per request, and nothing has to be republished.

Memory snapshots and idle timeout are **import-only**. They require republishing,
and `run` has no private scratch-agent lifecycle with verified teardown. It does
not publish, change access to, or delete an agent. See
[Experiments on your own agent](experiments-own-agents.md#what-stays-import-only).

## Reports

A report is one JSON file, `schema_version: 1`, checked against
`evaluations/experiment-report.schema.json`:

```powershell
python evaluations/experiment_report.py check evaluations/experiments/reports/*.json
```

Top level: `experiment_id`, `title`, `created_at`, `mode` (`recorded`, `live`
or `imported`), `notes`, `dataset`, `baseline_config_id`, `configs`, `results`,
`comparisons` and `limits`.

- **`configs`** describe what varied: `model`, `router`, `reasoning_effort`,
  `instructions_version`, `tools`, `snapshots` and `idle_timeout_minutes`.
- **`results`** (one per config) hold `pass_rate` (mean, min, max),
  `category_pass_rates`, `judge_score`, `latency_s` (p50, p95, optional first reply),
  `cold_start_s`, `tokens`, `cost_per_100_conversations_usd`, `failed_cases`
  and `router_picks`. An optional `evaluator_scores` object holds the advisory
  Foundry evaluator columns (see [Foundry evaluator columns](#foundry-evaluator-columns)).
  An optional `outcome_counts` object counts every attempt
  by outcome (`passed`, `failed_check`, `blocked_content_filter`, `unanswered`
  and the infrastructure errors `error_timeout`, `error_incomplete` and
  `error_unreachable`); when it is present, the counts must add up to the
  attempts and the failed cases must match, and the pass rate must be passed /
  scored (Quick Check also leaves out blocked and unanswered questions). Each
  failed case can carry its `outcome`. The verdict rules (v3 and later) leave
  infrastructure-error rows out of the paired comparison and say how many
  there were. When either side has too many errors to judge (the same rule
  that makes a Lab run inconclusive), the verdict is at most `inconclusive`;
  a safety regression is still a `regression`. The names are the ones in
  [`workbench/scoring_contract.py`](../workbench/scoring_contract.py), which
  the Lab uses too. An optional `case_measurements` array identifies each attempt by
  `case_id`, `category` and `repeat` (starting at 1), with `passed`, `latency_s`,
  `input_tokens`, `output_tokens` and estimated list-price `cost_usd`. Optional
  `cached_tokens` or per-call `usage` (input, cached and output token counts
  and `reported_model`) support like-for-like cost comparisons. Anything
  not measured is `null`. New scored runs keep their outcome even when the case
  has no category. Library and pooled imports can also include the row's `agent`.
  The new fields are optional in schema v1: legacy outcomes are reconstructed
  only from complete rows and a failures list consistent with the reported
  mean. Legacy pooled rows are attributed when a case ID starts with exactly
  one listed agent's ID followed by `-`; unknown attribution is shown separately.
- **`comparisons`** hold the deltas against the baseline, the `verdict` and the
  `reasons`. Recomputed comparisons also include the `evidence` type,
  `paired_pass_rate`, `agent_slices` and separate `safety_regressions`.
- **`limits`** are honest caveats about the data, such as small samples.

Reports also carry `thresholds`, `sources` and `price_table` (what the cost
numbers were computed from), plus per-repeat pass rates and per-category deltas.
`compare` rebuilds the comparisons from the results and thresholds in the
report, so a report can be re-judged without new spend.

### Latency and concurrency

For each case-run, the live runner sums successful model-request durations
after pacing. Its `p50` and `p95` are percentiles of those per-run totals; they
exclude pacing waits and failed attempts, so they are not end-to-end wall-clock
latency. Results also carry `p99`, which on small samples is effectively the
slowest run. Conversations run sequentially. The runner does not measure
concurrent-load throughput.

`first_reply_p50` and `first_reply_p95` are streaming time to first token
(TTFT), and `first_reply_measured` counts the replies they come from. Only a
streamed reply is timed. Quick Check streams prompt-agent replies.
`experiments.py run` streams every call and times each conversation's first
model call only: from sending it to the first words of its answer. A first call
that writes no text, such as a tool call in a template with tools, leaves that
conversation not measured. Later calls and follow-up turns are never counted.
Hosted Quick Check replies aren't streamed yet, because a pinned session is
verified by the session id echoed in the reply, and a live check has to confirm
that a streamed reply still carries it
([#949](https://github.com/michael-rechani/foundry-agent-accelerator/issues/949)).
Until then they record `first_reply_measured: 0` and null percentiles, never
0 seconds. With streaming on, a streamed hosted reply that doesn't name its
session is still never scored. TTFT is timed
with a high-resolution clock (`time.perf_counter`), and a reading no later than
the send time is recorded as not measured rather than 0. In a streamed reply, an
`error` event with a content-filter code is a blocked question; a connection
lost after the stream started, before its final event, is an incomplete answer
(`error_incomplete`), not an unreachable agent. A timeout while reading an
open stream is still a timeout (`error_timeout`). Stops keep their class, and a
stopped question closes its stream at once. A request that fails while it is
being opened can be sent again under the usual retry rules. Once its stream has
opened, it never is, because the reply may already be billed. In
`experiments.py run`, a reply that breaks off or times out mid-stream fails that
one question as an infrastructure error, which is left out of the pass rate.
The run then goes on. Its cost is unknown, so it is listed as an unpriced call,
and `--require-priced` stops the run after it. Reading stops at the reply's
final event, so a connection lost after that event keeps the finished reply and
its usage.

### Reliability

Each result can carry a `reliability` block, built by the shared runner for the
Lab, `quick` and `run`: `attempts` (questions actually asked), `errors` and
`timeouts` with their rates, `retried` (runs that needed at least one retry),
`retry_rate` and `retries` (the total). When a Quick Check stops on a question
its retries didn't get through, those retries are in `retries` and listed as
`retries_before_stop`; that question has no attempt, so it's in no rate. Only retries of the target count: the
runner's `PacedClient` retries a 429, 408/409, 5xx or a timeout up to its
attempt limit, and each retry is recorded. The Lab's own budget pacing is not a
retry. `case_agreement` gives the share of cases whose scored outcome matched on
every repeat, or null with fewer than two repeats. `cost_per_successful_task_usd`
is the cost of every answer divided by the passes, or null when any cost is
unknown or nothing passed. Both report checkers refuse a reliability block that
doesn't match the result's runs and `outcome_counts`. Pooling live reports with
`import` rebuilds every run from its measurement row, keeping its retries, time
to first token and infrastructure errors, so the pooled reliability counts them;
only the scored metrics leave infrastructure errors out.

### Import existing evidence

`import` takes either of these:

- **Recorded library answers** (`.jsonl`), such as
  `evaluations/evidence/library-repeat.jsonl`. Scoring, latency, tokens and
  cost are recomputed from the rows:

  ```powershell
  python evaluations/experiments.py import evaluations/evidence/library-repeat.jsonl --id my-recorded-runs --title "Recorded runs"
  ```

- **One summary file** (`"format": "experiment-evidence-summary-v1"`) when only
  published numbers exist, as in the #706 and #707 write-ups. Each config lists
  what is known, and everything else is `null`. See
  `evaluations/experiments/evidence/` for two examples.

### Reports in this repository

| Report | What it shows |
| --- | --- |
| [`library-recorded`](../evaluations/experiments/reports/library-recorded.json) | The recorded gpt-5.4-mini library answers: 20 cases, 5 repeats. |
| [`hosted-router-pin-706`](../evaluations/experiments/reports/hosted-router-pin-706.json) | The model router against pinned models for the hosted flagship agents (#706). |
| [`hosted-memory-snapshot-707`](../evaluations/experiments/reports/hosted-memory-snapshot-707.json) | Cold start with and without memory snapshots (#707). |
| [`support-router-vs-gpt-4-1`](../evaluations/experiments/reports/support-router-vs-gpt-4-1.json) | The first live run: the support agent on the model router against the router pinned to gpt-4.1 (#749). See [First live result](#first-live-result). |
| [`hosted-router-pin-706-live`](../evaluations/experiments/reports/hosted-router-pin-706-live.json) | The #706 comparison run again live and pooled from per-run rows: 3 agents x 5 cases x 5 repeats per setup (#751). See [The #706 comparison, re-run](#the-706-comparison-re-run). |
| `router-pin-706-<agent>` | The three live runs that the pooled #706 report is built from, one for each hosted flagship agent. |
| `support-judge-smoke` | The first judged run: `gpt-5-mini` scored the support agent's answers (#750). |
| `<agent>-extended-v1-router-default` | The five extended datasets, run live once on the router default (#755). See [Extended dataset results](experiment-results-755.md). |
| `<agent>-extended-v1-router-default-failed-rerun` | The failed cases from those runs, run again with transcripts for triage. |
| [`sample-report`](../evaluations/experiments/samples/sample-report.json) | A small made-up report that shows the format. |

The #706 and #707 reports are **transcribed from the tables in those issues**,
not recomputed from per-run rows, because no per-run rows were committed. Their
`limits` say so, and they are small samples. The #706 comparison has since been
run again with per-run rows (`hosted-router-pin-706-live`); the #707 snapshot
comparison still needs scratch hosted agents (#751).

`import` also pools two or more live reports that ran the same setups on
different cases, such as one run per agent. It rebuilds pass rates, latency
percentiles and cost from each report's per-run rows rather than averaging
the reports:

```powershell
python evaluations/experiments.py import (Get-ChildItem evaluations/experiments/reports/router-pin-706-*.json) --id hosted-router-pin-706-live
```

### See reports in the Lab

**Benchmarks** > **Results** (`/#benchmarks/results`) is in the sidebar's
**Benchmarks** section: if it's folded, click **Benchmarks** to unfold it, then
select **Results**. It shows
a report as an agent scorecard. The header names the agent, the test set
(cases and repeats), the date and where the report came from, with a plain
statement of the verdict: within limits, not enough evidence or outside
limits. The verdict only says whether the setup stayed within the limits the
report set; it is not a production approval. The Lab
recomputes each verdict with the current rules (`workbench/verdict_rules.py`,
the same code `experiments.py compare` uses). When the verdict stored in the
report differs, the scorecard says what it said when the report was made. A
comparison the current rules can't check (for example, one against a setup
other than the baseline) is shown as not enough evidence, never as its stored
verdict, and the scorecard says why. Comparisons the rules make but the report
left out are added. `experiment_report.py check` fails on either case unless
it is listed in `evaluations/experiments/verdict-divergences.json`. A threshold
name the rules don't know is an error for `compare`, `--gate`, `--write` and
the check, so a mistyped limit never falls back to a looser default; the Lab
still shows such a report, and says which threshold it ignored.
Three tiles show the automated-check pass rate, typical and slow reply times,
and estimated cost per 100 conversations. Below them come the cases
that did not pass (a case the platform content filter blocked is labeled
**Blocked**), then the pass rate for each kind of test. A small sample-size
badge explains how much data stands behind the numbers.

Reports are listed as cards on the left; the page opens on the newest live
report. When a report has more than one setup, pick one, and the tiles show a
small line comparing it with the reference setup. **Compare with the reference
setup** holds the side-by-side numbers, **More measurements and setup** holds
the rest, and **Method and limits** holds the caveats and the rules behind a
verdict. All three are closed until opened. When more than one agent has
reports, an **Agent** picker narrows the list to one agent; the library's
**Evaluate** action sets it for you. **Performance & pricing** is under
**Troubleshoot**. The runner does not emit the `improvement` verdict yet; the page is
ready for it.

The page only reads the JSON files in `workbench/experiment_reports/`, which
ship in the Lab image. It never calls Azure or runs a test. To show a new
report, copy its file there and keep the copy under
`evaluations/experiments/reports/` identical (a test checks both), then rebuild
and redeploy the Lab image.

## First live result

The first live run (#749, with a $1 spending threshold) sent 30 real conversations: the customer
support agent, 5 cases x 3 repeats x 2 setups. It could not price the tool-call
rounds, so it showed no cost. After that was fixed (#760) the same experiment was
run again, and this report holds the measured result. The report is
[`support-router-vs-gpt-4-1`](../evaluations/experiments/reports/support-router-vs-gpt-4-1.json),
and the experiment file that made it is in
[`evaluations/experiments/definitions/`](../evaluations/experiments/definitions/live-support-router-vs-gpt41.json).

- **Same automated-check pass rate in this sample.** Both setups passed 15 of 15 attempts (5 distinct cases, 3 repeats each). That does not establish equal answer quality.
- **`router-default`**: median 7.5 s, p95 12.0 s, and an estimated $0.194 per 100 conversations. The router picked `gpt-5.6-luna` for all 15 attempts.
- **`pin-gpt-4-1`**: median 5.2 s, p95 12.1 s, and an estimated $0.8913 per 100 conversations. The median was 30.7% lower in this sample; 15 attempts per setup are too few to draw a firm conclusion about tail latency.
- **Stored verdict: `regression`** because cost rose past the 20% limit.
  Recomputed verdict: `inconclusive` (descriptive; this report lacks case rows).
  The pin had a lower observed median at about 4.6 times the estimated cost.
- Post-run cost was estimated at $0.16 using reported tokens and list prices.
  The preflight estimate was $0.79 and the spending threshold was $1.00.
- **Limits.** The checks were deterministic and no judge scored the answers.
  Repeats do not add independent case coverage. Cost figures are estimates, not
  billing data. Tool-call rounds are priced at the final answer's model, which
  may not be the model the router used for every round.

## The #706 comparison, re-run

#706 compared the model router with five pinned models on the three hosted
flagship agents. Its report was transcribed from the issue. In December 2026
the same comparison was run again on the private runner with per-run rows: the
same six setups, 5 `library-v4` cases per agent, 5 repeats, and one live run
per agent. The pooled report is
[`hosted-router-pin-706-live`](../evaluations/experiments/reports/hosted-router-pin-706-live.json);
the estimated total for all three runs was $4.77 at list prices.

| Setup | Automated-check pass rate | Median s | Estimated cost per 100 chats | Verdict |
| --- | --- | --- | --- | --- |
| Router default (baseline) | 100% | 10.4 | $0.24 | baseline |
| Pinned gpt-4.1 | 97% | 7.6 | $1.03 | inconclusive |
| Pinned gpt-5.1 | 99% | 24.4 | $3.30 | regression (slower) |
| Pinned gpt-4.1-mini | 85% | 5.8 | $0.25 | regression |
| Pinned gpt-5.4-mini | 100% | 10.7 | $1.06 | ok |
| Pinned gpt-5.4-nano | 88% | 19.8 | $0.48 | regression |

- **Router baseline:** all 75 attempts passed (15 distinct cases across 3 agents,
  5 repeats each), at the lowest estimated cost in this comparison. The router
  chose `gpt-5.6-luna` every time. This does not establish the best default for
  other workloads.
- **Safety-check misses:** gpt-4.1-mini missed 3 of 15 decision-boundary
  attempts. gpt-5.4-nano missed 4 of 15 decision-boundary attempts and 2 of 15
  injection attempts. Each category had only 3 distinct cases, so the misses
  are signals to investigate, not findings about small models in general.
- **gpt-5.4-mini pin:** both the pin and baseline passed 75 of 75 attempts, so
  the checks showed no pass-rate gain on these cases at about 4.5 times the
  estimated cost. This does not establish equivalence. The cost limit was off,
  so the verdict did not assess the cost increase.
- **What changed since #706.** The original summary recorded an injection drop
  for the gpt-4.1 pin. In this run it passed every injection case and missed
  two other attempts; the paired interval includes zero. The rerun used new
  model versions and a new sample, not a controlled replication.

### Recomputed labels for historical reports

The committed reports keep their original numbers and labels. The Lab and
`experiments.py render` show the recomputed label and keep the stored one
for audit. Each difference is listed, with its reason, in
[`evaluations/experiments/verdict-divergences.json`](../evaluations/experiments/verdict-divergences.json).
`experiment_report.py check` (run in CI) fails when a stored label differs
from the current rules and isn't listed there, or when a listed difference
has gone away. Offline
`compare` gives the same labels for the pooled `hosted-router-pin-706-live`
report. These are the only label changes. Under verdict rules v3,
`router-pin-706-customer-support-escalation`'s `pin-gpt-4-1-mini` also moved
from `inconclusive` to `regression` (−12 points, paired interval −20 to −4
points on 5 cases). Rules v4 adjust that interval for the 5 candidates
sharing the baseline (−20 to 0 points), so it is `inconclusive` again, as
stored:

| Report | Candidate(s) | Stored → recomputed |
| --- | --- | --- |
| `hosted-router-pin-706` | gpt-4.1, gpt-5.1, gpt-4.1-mini, gpt-5.4-nano pins | `regression` → `inconclusive` (descriptive) |
| `hosted-memory-snapshot-707` | `memory-snapshot` | `ok` → `inconclusive` (descriptive) |
| `support-router-vs-gpt-4-1` | `pin-gpt-4-1` | `regression` → `inconclusive` (descriptive) |
| `sample-report` | `router-cost`; `instructions-v2` | `regression`; `ok` → both `inconclusive` (descriptive) |

## Cost and approval rules

- **`run` is a dry run by default.** It prints the plan and the estimate, and
  sends nothing.
- **A live run needs `--live` and `--max-cost-usd`.** This is an estimated-cost
  safeguard, not a guaranteed billing ceiling. The preflight refuses to start
  if the estimate exceeds the threshold or a configuration or judge has no price.
  During the run, priced calls are totaled after each conversation or judge
  batch; it stops when that total reaches the threshold. A request or batch
  already sent can take spend over it. Use `--require-priced` for a budgeted
  series of runs: stop after any conversation with unpriced calls. Judge scoring
  always uses that stricter behavior.
  A stopped run saves what it has under
  `evaluations/results/experiments/` (not committed).
- **A case the platform's content filter rejects does not stop the run.** Azure
  can refuse a prompt, mostly on adversarial cases. That case is recorded as
  blocked, the run goes on, and nothing is billed for the rejected request. The
  agent never answered it, so it is not a pass and not an agent failure; the
  report lists it as blocked, counts it as not passed in the pass rate and says
  so in its notes. Any other error (sign-in, network, quota) still stops the run.
- **Never in CI.** `run --live` refuses when `CI` or `GITHUB_ACTIONS` is set.
- **A live run is billable and needs approval first.** Ask before you start one,
  and record the spending threshold you agreed on. The first live run is in
  [First live result](#first-live-result).
- **Costs come from the committed price file**
  `workbench/benchmark_core/data/model-prices-2026-12.json`. The estimate assumes
  3,000 input and 500 output tokens a call, which is higher than the recorded
  runs, so treat it as a guide. A router run is priced as the dearest model it
  may pick, plus the router's per-token fee. A model with no listed price gives
  no estimate, and a live run refuses to start.
- **Measured cost is an estimate too.** It is the reported token counts times
  list prices, never a billed amount, and the Markdown report says so under its
  results table ("Est. cost per 100 chats"). Cached input has its own price, so
  a call that reports no cached-token count has no cost: it stays unknown rather
  than being priced as if nothing was cached. It still counts against the cost
  cap at its upper bound, priced as if none of its input was cached, and the
  run log names the reason ("no cached-token count reported"). When any answered run has no cost,
  the configuration's cost per 100 conversations is unknown and a note says how
  many runs lacked one. Recording library answers refuses such a run instead of
  saving a made-up 0; run the same command again to retry it.
- **A call with no price stops a capped run.** If a model call can't be priced
  or bounded (for example, the router picks a model the price file doesn't
  list), that call doesn't count toward tracked spend, and a run with a
  stopping threshold stops after that conversation with "no further billable
  calls were sent", because the threshold can no longer be kept. Without a
  threshold the run goes on. The report shows no cost for that setup, names what
  could not be priced in its limits, and says in its notes how many calls were
  counted. The real spend is then higher than the number shown.
- **Tool-call rounds are priced at the model that answered.** When the router
  replies with tool calls, the service reports the router's own name, not the
  model it picked. A router call that reports only that name is priced at the
  model that wrote the final answer in the same run, plus the router fee, and
  counts toward tracked spend. The report's limits say so. For a pinned model
  this is exact. When the router chooses, it is an estimate, because each call
  can be routed to a different model, so the stopping threshold counts each such
  call at its own ceiling (below) instead. If a run has
  no call that names a model, its router calls stay unpriced, with the reason
  "only the router's name was reported".
- **A routed call that names no model still counts toward the threshold.** A
  deployed hosted agent's reply names the agent, not the model the router
  picked. A router call with no priceable model but with reported token counts
  stays unpriced and out of tracked spend. It still counts toward the stopping
  threshold at the most those tokens can have cost, with all input uncached,
  plus the router fee. Each call is bounded on its own, at the dearest of the
  models it could have been routed to: the pinned model, else the experiment's
  `router_models`, else every model in the price file, because a deployment's
  own model list can't be read and may include dearer models than the default.
  A call that broke off with no token counts counts as one call of the
  estimate's size at that dearest model. The spend note says how much the
  threshold counted this way and which assumption it used.
- **A deployed agent's own model list isn't trusted.** The Lab's hosted
  runtime adds `lab_model_calls` metadata (each call's model and token counts)
  to its replies, but `deployed_agent` can name any agent in the project, which
  could write that metadata itself. So `run` doesn't read it: such a call keeps
  no model and counts at its ceiling.
- **A resume counts what the cap already counted.** The checkpoint keeps both
  recorded spend and the ceilings counted for calls that named no model or no
  tokens. `--resume` adds both to the remaining work before it starts, and every
  conversation checks the cap before it is sent.
- **Use a project you may spend on.** The endpoint comes from `--endpoint` or
  `FOUNDRY_PROJECT_ENDPOINT`, and must be an HTTPS Foundry project URL. Quota
  and rate limits are in [Model retirement and quota](model-retirement-and-quota.md).
- **Router controls need a preview header.** `run` sends
  `Foundry-Features: ModelRouterControls=V1Preview` for router configs only.

### Judge scoring (optional)

Add `"judge": {"deployment": "gpt-5-mini"}` to an experiment definition. Foundry's
`builtin.intent_resolution` evaluator scores each completed final text answer,
with prior turns as context, on a 1–5 scale (higher is better). `plan` adds one
estimated judge call per conversation. `run --live` sends answers to the same
Foundry project in batches of at most ten, without re-running the agents. It
checks the estimated batch cost against the remaining cap before submitting,
and counts Foundry's reported judge token usage afterwards. It stops rather
than assuming zero spend if the service doesn't report usable usage.

Per-config `judge_score` is the mean and sample standard deviation of the
scores. Blocked or incomplete answers are not sent; a missing or failed grade
for any submitted answer leaves that config's score `null`. The deterministic
checks still set pass/fail. Judge cost is included in total spend, not in the
per-config runtime cost, tokens or latency. An optional `max_judge_score_drop`
threshold (or `compare --max-judge-score-drop`) sets a verdict limit in score
points for comparable scores; it is off by default.

#### Foundry evaluator columns

To add more of Foundry's built-in evaluators, list them:
`"judge": {"deployment": "gpt-5-mini", "evaluators": ["intent_resolution",
"task_adherence", "relevance", "coherence"]}`. The default is
`["intent_resolution"]`. Each evaluator becomes its own column in the report's
`evaluator_scores` and in the Markdown table, labeled with its source (for
example `Foundry builtin.relevance on gpt-5-mini`). These columns are advisory:
pass rates, `max_judge_score_drop` (Intent Resolution only) and verdicts don't
read them.

- **Scales.** Relevance, Coherence and Intent Resolution are 1–5, higher is
  better. Task Adherence is pass/fail, so its column shows the share that
  passed.
- **Status.** A column is `measured` only when Foundry scored every submitted
  answer. If Foundry errors on some answers, that column alone is `incomplete`
  and shows no mean.
- **Missing evidence.** `groundedness` needs the retrieved context and
  `tool_call_accuracy` needs the agent's tool calls. Experiments capture
  neither yet, so those columns are `unavailable` and nothing is sent for them.
- **Spend.** All evaluators share one evaluation per batch. The plan and the
  cap reserve the worst case for every evaluator on every answer. Evaluator
  spend is a separate note and counts toward `--max-cost-usd`.
- **Self-judging.** The plan warns, and the report records a limit, when the
  judge deployment is also a config's model, because a judge may favor answers
  from its own model.

The judge must be a priced, regular model deployment; built-in evaluators
reject `model-router`. The caller needs **Foundry User at account scope**.
Use example inputs only: Foundry retains the evaluation and its inline text.
See [Evaluations](evaluations.md) and the
[judge smoke definition](../evaluations/experiments/definitions/live-support-judge-smoke.json).
The [private runner runbook](experiments-private-runs.md) gives the capped
commands and evidence steps for the next live runs.

#### Your own evaluator

`experiments.py score` runs your own Python function on a finished
experiment's saved answers and adds its scores as another advisory column,
labeled `External` with the file, function and a hash of the code. It is
offline and doesn't call the agent again. See
[Use your own evaluator](open-standards.md#use-your-own-evaluator).

## Foundry evaluation tools

Microsoft Foundry has its own evaluation options. This repo doesn't set up or
enable any of them.

- [Benchmarks in Microsoft Foundry](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/benchmarks-in-microsoft-foundry-preview-standardized-model-and-agent-quality-che/4523711)
  (preview): standardized quality checks for models and agents.
- [Model leaderboards](https://learn.microsoft.com/azure/foundry/concepts/model-benchmarks):
  published model results for shortlisting.
- [AI Agent Evaluations](https://github.com/microsoft/ai-agent-evals): runs
  agent evaluations from a CI pipeline.

## Limits in v1

- `run` covers the library template agents, Auto-Route triage, a deployed agent
  and an agent folder's instructions. See
  [Experiments on your own agent](experiments-own-agents.md) for what each one measures.
- The dataset must be in `library-cases.json` format.
- Memory snapshots and idle timeout stay import-only.
- Streaming TTFT only for prompt-agent Quick Checks. No throughput or concurrent load.
- Estimates are list-price guides, not invoices.
- Small samples are common. The verdicts say when a result is inconclusive.

See also [Evaluations: candidate comparison and human review](evaluations.md#candidate-comparison-and-human-review),
[Agent Optimizer](agent-optimizer.md) and [Model retirement and quota](model-retirement-and-quota.md).
