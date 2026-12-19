# Synthetic review evaluations

[Home](../README.md) / Evaluations

Checks the quality of the review samples without changing runtime dependencies,
publishing agent versions, changing endpoint routes, or building a Lab
dashboard. Offline validation checks dataset structure. Approved live evaluation
checks an already deployed staging stack and records native Microsoft Foundry
results.

> [!IMPORTANT]
> Running [the CLI](run.py) without `--run` is offline and needs only Python.
> Live mode requires `--run --approve-billable-run --authorize-content-capture`
> and approval for billable calls and synthetic content retention. It
> creates and retains a custom evaluator, an evaluation, and a run in your
> Foundry project. No live evaluation has been run as part of these changes, so
> there are no captured quality or cost results here. Project tracing is
> connected separately through the
> [private monitoring root](../terraform/monitoring/README.md) and has been
> verified with metadata-only synthetic requests, but no evaluation run has been
> correlated with its traces.

In this guide, SDK means the pinned Azure AI Projects and OpenAI client
libraries.

## Offline and approved live modes

| Mode | What it does | What it doesn't do |
| --- | --- | --- |
| Offline, default | Validates the dataset schema, profile coverage, source identifiers, and local tests. | It doesn't invoke Azure, acquire credentials, mutate cloud resources, grade quality, or prove model performance. |
| Approved live, with `--run` | Invokes routed staging agents, creates a native Foundry evaluator/evaluation/run, and gates every selected case through the rubric. | It doesn't publish agents, promote routes, run a production canary, estimate cost, or authorize a production release. |

## Offline validation

From the repository root:

```powershell
python evaluations\run.py
python evaluations\run.py --sample customer-support-escalation-agent
python evaluations\run.py --sample finance-contract-control-agent
python evaluations\run.py --sample document-intake-prompt-agent
python evaluations\run.py --sample purchasing-order-assistant-agent
python evaluations\run.py --sample auto-route
python evaluations\run.py --profile support-escalation
python evaluations\run.py --profile auto-route
python evaluations\library_checks.py validate
python evaluations\scorecards.py check
python -m unittest discover -s evaluations -p 'test_*.py' -v
```

These commands validate acceptance-case structure only. They don't run a
model. You can also check packaging with the existing standard-library tests,
without installing tools:

```powershell
python -m unittest discover -s hosted-agents -p 'test_bundle.py' -v
```

Without the evaluation dependencies, the real SDK contract tests are skipped.
With the pinned dependencies, [test_sdk_contract.py](test_sdk_contract.py)
uses real SDK serialization with **in-memory transports and fake credentials**,
not Azure. These offline tests need no deployment, credential acquisition,
endpoint invocation, cloud mutation, or live grading. A green offline run
isn't evidence of model performance or a production-ready demo.

## Built-in agent evaluators (advisory, billable)

[foundry_evaluators.py](foundry_evaluators.py) asks Microsoft Foundry's own
built-in agent evaluators for a second opinion on one agent. It sends up to 10 of
that agent's test cases to Foundry, then a judge model scores each conversation.
It is a quick check for you to read. It is **not** a release gate: it doesn't
read or change the [scorecards](../docs/reference/library-scorecards.md),
the recorded answers, or any sign-off, and a low score blocks nothing.

| Evaluator | What it asks | Runs on |
| --- | --- | --- |
| `task_adherence` | Did the agent follow its own instructions and rules? | Every agent |
| `intent_resolution` | Did it understand what the person asked for? | Every agent |
| `task_completion` | Did it finish the job with something usable? | Every agent |
| `tool_call_accuracy` | Did it call the right tool with the right arguments? | Agents with tools only |

The built-in catalog has more evaluators. Response completeness needs a
written "right answer" for each case, which our test cases don't have, so it
isn't used here. Pick a subset with `--evaluators`.

The agent runs the same way the recorder runs it: the Lab's Chat preview, with
the agent's instructions and demo tools on your model deployment. It isn't the
deployed hosted agent.

Run it where the Foundry project is reachable (for the private project, that is
the runner VM, not a laptop):

```powershell
python evaluations\foundry_evaluators.py --template customer-support-escalation          # plan only, free
python evaluations\foundry_evaluators.py --template customer-support-escalation --limit 5 --yes   # billable
```

- **Nothing is sent without `--yes`.** Without it, you see the plan: how many
  agent and judge calls, and a rough token count.
- **The cap is 10 conversations per run**, and it won't run in CI. It creates the
  (free) evaluation first, so a setting Foundry rejects stops the run before any
  agent call is paid for.
- **It needs** `FOUNDRY_PROJECT_ENDPOINT` (or `--endpoint`) and a model
  deployment, set the same ways as for `library_runs.py record`. The judge is the
  agent's deployment unless you pass `--judge-model`. **Foundry doesn't accept a
  `model-router` deployment as a judge**, so a project whose only deployment is
  the router needs a second, regular chat deployment for `--judge-model`. The
  [opt-in judge deployment](../terraform/README.md#evaluation-judge-deployment)
  adds `gpt-5-mini` for this. The tool says so if Foundry rejects the judge.
- **When to run it:** after you change an agent's instructions or tools, or to
  see what the scorecards' checks miss. It isn't needed for every change.
- **What it costs:** model tokens on your deployments. Each conversation costs
  about 2 agent calls (more with tools) plus one judge call per evaluator. A
  5-conversation run with 4 evaluators is about 12 agent calls and 20 judge
  calls. The run prints the tokens it used, and the plan's token count is a
  guess. The Foundry evaluation service keeps the run and its content, so use
  only synthetic data, and add `--delete-after` to remove the evaluation when
  it's done.
- **Output:** a table in the terminal, plus the details (answers, scores, and the
  judge's reasons) in `evaluations/results/foundry-evaluators/`, which Git
  ignores.

The private-network and quota prerequisites in the
[Foundry evaluations guide](../docs/evaluations.md) apply: the judge deployment
needs enough capacity, or the run is throttled.

**Not included, on purpose:** continuous evaluation (a rule that scores live
traffic) and scheduled red teaming. Both are billable on their own and need the
owner's approval. They are tracked in
[#699](https://github.com/michael-rechani/foundry-agent-accelerator/issues/699).
This tool never creates a rule, a schedule, or a red-team run.

## Reference pages

- [Foundry evaluations guide](../docs/evaluations.md): test cases and acceptance profiles, staging setup and live run steps, costs and retention, offline SDK contracts, candidate comparison, and tracing.
- [Agent library scorecards](../docs/reference/library-scorecards.md): the library's acceptance cases, the Lab's **Test results** tab, re-recording answers, and sign-off.

## Related content

- [Hosted agents](../hosted-agents/README.md)
- [Post-demo handoff](../docs/demos.md#post-demo-handoff)
- [Agent monitoring](../terraform/monitoring/README.md)
- [Agent evaluation guidance](https://learn.microsoft.com/azure/foundry/observability/how-to/evaluate-agent)
- [Agent evaluators](https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/agent-evaluators)
- [Rubric evaluators](https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/rubric-evaluators)
- [Cloud evaluation results and cancellation](https://learn.microsoft.com/azure/foundry/observability/how-to/cloud-evaluation-results)
- [Evaluation regions, limits, and private networking](https://learn.microsoft.com/azure/foundry/concepts/evaluation-regions-limits-virtual-network)
- [Agent tracing setup](https://learn.microsoft.com/azure/foundry/observability/how-to/trace-agent-setup)
