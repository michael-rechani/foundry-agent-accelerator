# Evaluate an agent from the Lab

A person can chat with an agent, then check how good it is without leaving the Lab. The Lab asks the agent a small
test set, scores the answers, and saves a report in the same format as the committed experiment reports
([experiments.md](experiments.md)). It works for library agents, agents made in this Lab, and a local imported
blueprint. Import a blueprint in the designer first; it then appears in the Evaluate agent picker while it is loaded.
The imported option is a tool-free simulation of its instructions, not a run of the uploaded agent's original
runtime or tools. Reports and saved run labels state that limitation.

Running is **off by default**. Until a Lab admin turns it on, every read route below works and a start is refused as
`not_enabled`.

These runs use fixed checks, not a Foundry judge model. The separate
[Foundry evaluation runner](evaluations.md#staging-prerequisites) needs judge access;
enabling in-Lab runs through Terraform is tracked in
[#776](https://github.com/michael-rechani/foundry-agent-accelerator/issues/776).

## Settings

| Environment variable | Meaning |
| --- | --- |
| `WORKBENCH_LAB_EVALUATIONS_ENABLED` | `true` allows starting runs. Unset or `false` keeps it off. Any other value stops the Lab from starting. |
| `WORKBENCH_LAB_EVALUATION_CAP_USD` | Hard cost cap per run in US dollars, above 0 and at most 100. Default `1.00`. |
| `WORKBENCH_LAB_EVALUATION_RUNS_DIR` | Where finished runs are saved. Default: a temporary folder. |

Saved runs live on the container's local disk, so they are lost when the Lab restarts or is redeployed. The newest 20
are kept. Durable storage is tracked as follow-up work.

## Guard rails

- **Pause switch.** A start is refused with `paused` while `WORKBENCH_PAUSED` is `true`.
- **Daily turn budgets.** Each question is one turn in the per-person and per-Lab daily budgets
  ([lab-configuration-and-cost.md](lab-configuration-and-cost.md#daily-limits-and-the-pause-switch)). A run that does not
  fit in what is left is refused with `over_budget`. If the budget runs out mid-run, the run stops and keeps its
  report so far.
- **Cost cap.** A run is refused with `over_budget` when its worst-case estimate is over the cap. While it runs, it
  stops before a question whose worst-case estimate could pass the cap, and stops once the amount counted reaches it.
  - A model with no list price is refused with `no_list_price`, because the cap can't be enforced. No model call is
    made and no daily turn is used.
  - A question's cost is unknown when its reply has no token counts, reports an unlisted model, fails, or is cut off.
    Its worst-case estimate then counts towards the cap. That estimate is kept apart from measured spend and is never
    shown as actual cost.
  - The worst-case estimate assumes a typical call size, not the largest possible one, so a very long question or
    reply can cost more than its estimate.
- **One run at a time**, Lab-wide (`busy`). A busy model is retried a few times, then the run stops.
- **No text is kept.** Imported instructions, replies, typed questions and expected points are used only during the run. Reports and logs hold counts,
  timings, costs and plain reasons built from a fixed phrase list. Content-filter rejections are recorded as `blocked`.
- The same request header, origin and model-busy checks as chat apply. Calls go through the Lab's existing gateway and
  private network; nothing new is opened.

## Test sets

| Id | What it is |
| --- | --- |
| `standard` | The reviewed library cases for that kind of agent (`evaluations/library-cases.json`), without follow-up cases. Checked by the same fixed rules as the CLI runner. Offered for the four reference agents and for agents made in this Lab from those templates. |
| `samples` | The agent's own example prompts, for agents without library cases. Checked only for an answer. |
| `custom` | Up to 5 questions, each up to 1000 characters, with an optional expected point up to 1000 characters. An expected point is checked as a case-insensitive literal substring, not for meaning or correctness; without one, only the presence of an answer is checked. |

Reports identify the checks actually used on answers. They do not include questions, expected points, or replies.

The Lab image does not include `evaluations/`, so `workbench/lab_evaluation_cases.json` and
`workbench/lab_model_prices.json` are copies; a unit test keeps them identical to their sources.

## API

All routes need the `X-Workbench-Request: 1` header. Errors look like `{"error": {"code", "message"}, "request_id"}`.

| Route | Result |
| --- | --- |
| `GET /api/evaluate/status` | `{enabled, paused, perRunCapUsd, budget: {remainingTurns?}, reason?}` |
| `GET /api/evaluate/agents` | `[{id, label, kind: "library" \| "own", testSetIds}]` |
| `GET /api/evaluate/test-sets?agent=<id>` | `[{id, label, description, caseCount, estimate}]`. `estimate` is `{calls, callsAtMost, usdLikely, usdAtMost}`; dollars are `null` when the model has no list price. `custom` also has `maxQuestions`, `maxQuestionCharacters` and `perQuestion`. |
| `POST /api/evaluate/runs` | Body `{agent, testSetId, customQuestions?, agentSource?}`. Custom questions may be strings or `{question, expectedPoint?}` objects. For `agent: "imported-blueprint"`, `agentSource` must contain `{name, instructions}`; it is not accepted for other agents. `202 {runId}`, or `400 invalid`, `409 not_enabled`, `409 paused`, `409 no_list_price`, `409 busy`, `429 over_budget`. |
| `GET /api/evaluate/runs/{runId}` | `{runId, agent, testSetId, state, progress: {done, total}, spentUsd, unknownCostQuestions, unknownCostEstimateUsd, capUsd, startedAt, finishedAt?, stopReason?, message?, report?, error?}`. `state` is `queued`, `running`, `done`, `stopped` or `failed`. `stopReason` is `user`, `cost_cap`, `daily_budget`, `busy` or `unavailable`. `spentUsd` is measured spend only, and `null` when some cost is unknown and none was measured. `unknownCostQuestions` counts questions with no known cost, and `unknownCostEstimateUsd` is the worst-case estimate counted towards the cap for them. |
| `POST /api/evaluate/runs/{runId}/stop` | `{state}`. Only the person who started the run can stop it. The report covers the questions answered so far. |
| `GET /api/evaluate/runs` | `[{runId, agent, label, state, finishedAt, headline}]`, newest first. |
| `GET /api/evaluate/trends?agent=<id>&days=<1-365>` | `{source, asOf, agents, points}`. See [Trends](#trends). |

`GET /api/config` also reports `lab_evaluations: {enabled, cap_usd}`.

## On the Evaluate page

`GET /api/experiments` and `GET /api/experiments/{id}` now include a Lab run beside the committed reports, with
`origin: "lab"`; committed reports have `origin: "reference"`. Committed reports are never changed, and a committed id
always wins over a Lab run with the same id. A Lab report names itself as a run made in this Lab, has the single
configuration `this-agent`, and has no comparisons.

A finished run opens as the same agent scorecard the Evaluate page uses: a header with a plain readiness statement,
three tiles (quality, speed and cost), the cases that did not pass, results by kind of test, and a closed
**Method and limits** panel. A case the platform content filter blocked is labelled **Blocked**, not failed.

Above the cases that did not pass, a stacked bar shows passed, did not pass and blocked, and a strip shows the typical
and slow reply time of the run. Each case that did not pass has a **View trace** button that opens the step-by-step
trace. New Lab reports keep reply time, input and output token counts, and estimated list-price cost for each
attempted case, including passes. Missing measurements stay unknown, not zero. When a report has no matching
case record, the trace labels the run median time and average tokens and cost instead. Blocked cases show no
answer measurements. The trace does not show the question or the answer.

## Trends

`GET /api/evaluate/trends` returns one point per finished run, oldest first, so the Evaluate page can show how quality,
speed and cost move over time. `agent` is optional and `days` defaults to 30 (1 to 365). Bad values return
`400 invalid`.

Each point is `{runId, finishedAt, agent, testSet, origin, cases, passRate, typicalReplyMs, slowReplyMs, costPer100,
blocked}`. `origin` is `lab` for a saved Lab run and `reference` for a committed report. The numbers come from the
same readers as the scorecard, so they match it. A value that a run does not have is `null`; nothing is estimated or
filled in. `agents` lists every agent with a point in the window, ignoring the `agent` filter. `source` is `lab`
unless the optional log reader below answered, when it is `telemetry`.

Custom runs each get a separate test set in Trends, including older saved or logged runs. Even identical questions
entered again are not treated as comparable: no question text or question-derived fingerprint is stored. When the
charts mix test sets, Trends warns that changes may reflect different questions. Quality, speed and cost comparisons
with the previous period use only results from the same test set.

### Optional telemetry events

When Application Insights is already turned on (`APPLICATIONINSIGHTS_CONNECTION_STRING`), each finished Lab run
sends one `evaluate.run.completed` event. It holds only the run id, agent id, test set id, case count, pass rate,
typical and slow reply times, cost per 100 conversations, blocked count, outcome and finish time. It never holds
questions, replies, names, emails or tokens. The same switch also sends a run counter and histograms of reply time,
cost and pass rate, plus case and blocked counters, labelled only by agent, test set, outcome and model. Nothing is sent
when telemetry is off, and no new setting is needed. The metric list and how to send them to an OTLP endpoint are in
[Lab telemetry metrics](lab-telemetry.md).

### Optional log reader

Set `WORKBENCH_TRENDS_LOG_ANALYTICS_WORKSPACE_ID` to the Log Analytics workspace that receives those events and the
trends route also reads past runs from it. It needs the `azure-monitor-query` package and a managed identity that can
read the workspace; neither is installed or granted by default. The read has a short timeout. If the package, the
setting or the query is unavailable, the route answers from saved Lab runs and `source` stays `lab`. Logged and saved
runs are merged by `runId`, so a run is never counted twice and a run that has not reached the log yet still appears.