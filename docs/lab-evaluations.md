# Evaluate an agent from the Lab

A person can chat with an agent, then check how good it is without leaving the Lab. The Lab asks the agent a small
test set, scores the answers, and saves a report in the same format as the committed experiment reports
([experiments.md](experiments.md)). It works for library agents and agents made in this Lab.

Running is **off by default**. Until a Lab admin turns it on, every read route below works and a start is refused as
`not_enabled`.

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
  stops before a question that could pass the cap, and stops once measured spend reaches it.
- **One run at a time**, Lab-wide (`busy`). A busy model is retried a few times, then the run stops.
- **No text is kept.** Replies and typed questions are used only to score the answer. Reports and logs hold counts,
  timings, costs and plain reasons built from a fixed phrase list. Content-filter rejections are recorded as `blocked`.
- The same request header, origin and model-busy checks as chat apply. Calls go through the Lab's existing gateway and
  private network; nothing new is opened.

## Test sets

| Id | What it is |
| --- | --- |
| `standard` | The reviewed library cases for that kind of agent (`evaluations/library-cases.json`), without follow-up cases. Checked by the same fixed rules as the CLI runner. Offered for the four reference agents and for agents made in this Lab from those templates. |
| `samples` | The agent's own example prompts, for agents without library cases. Checked only for an answer. |
| `custom` | Up to 5 questions the person writes, up to 1000 characters each. Checked only for an answer. |

The Lab image does not include `evaluations/`, so `workbench/lab_evaluation_cases.json` and
`workbench/lab_model_prices.json` are copies; a unit test keeps them identical to their sources.

## API

All routes need the `X-Workbench-Request: 1` header. Errors look like `{"error": {"code", "message"}, "request_id"}`.

| Route | Result |
| --- | --- |
| `GET /api/evaluate/status` | `{enabled, paused, perRunCapUsd, budget: {remainingTurns?}, reason?}` |
| `GET /api/evaluate/agents` | `[{id, label, kind: "library" \| "own", testSetIds}]` |
| `GET /api/evaluate/test-sets?agent=<id>` | `[{id, label, description, caseCount, estimate}]`. `estimate` is `{calls, callsAtMost, usdLikely, usdAtMost}`; dollars are `null` when the model has no list price. `custom` also has `maxQuestions`, `maxQuestionCharacters` and `perQuestion`. |
| `POST /api/evaluate/runs` | Body `{agent, testSetId, customQuestions?}`. `202 {runId}`, or `400 invalid`, `409 not_enabled`, `409 paused`, `409 busy`, `429 over_budget`. |
| `GET /api/evaluate/runs/{runId}` | `{runId, agent, testSetId, state, progress: {done, total}, spentUsd, capUsd, startedAt, finishedAt?, stopReason?, message?, report?, error?}`. `state` is `queued`, `running`, `done`, `stopped` or `failed`. `stopReason` is `user`, `cost_cap`, `daily_budget`, `busy` or `unavailable`. |
| `POST /api/evaluate/runs/{runId}/stop` | `{state}`. Only the person who started the run can stop it. The report covers the questions answered so far. |
| `GET /api/evaluate/runs` | `[{runId, agent, label, state, finishedAt, headline}]`, newest first. |

`GET /api/config` also reports `lab_evaluations: {enabled, cap_usd}`.

## On the Evaluate page

`GET /api/experiments` and `GET /api/experiments/{id}` now include a Lab run beside the committed reports, with
`origin: "lab"`; committed reports have `origin: "reference"`. Committed reports are never changed, and a committed id
always wins over a Lab run with the same id. A Lab report names itself as a run made in this Lab, has the single
configuration `this-agent`, and has no comparisons.

A finished run opens as the same agent scorecard the Evaluate page uses: a header with a plain readiness statement,
three tiles (quality, speed and cost), the cases that did not pass, results by kind of test, and a closed
**Method and limits** panel. A case the platform content filter blocked is labelled **Blocked**, not failed.
