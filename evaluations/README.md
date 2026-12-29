# Review evaluations with example data

[Home](../README.md) / Evaluations

Checks the quality of the review samples without changing runtime dependencies,
publishing agent versions, changing endpoint routes, or building a Lab
dashboard. Offline validation checks dataset structure. Approved live evaluation
checks an already deployed staging stack and records native Microsoft Foundry
results.

> [!IMPORTANT]
> Running [the CLI](run.py) without `--run` is offline and needs only Python.
> Live mode requires `--run --approve-billable-run --authorize-content-capture`
> and approval for billable calls and retention of example content. It
> creates and retains a custom evaluator, an evaluation, and a run in your
> Foundry project. No live evaluation has been run as part of these changes, so
> there are no captured quality or cost results here. Project tracing is
> connected separately through the
> [private monitoring root](../terraform/monitoring/README.md) and has been
> verified with metadata-only example requests, but no evaluation run has been
> correlated with its traces.

In this guide, SDK means the pinned Azure AI Projects and OpenAI client
libraries. The live agent-evaluation flow uses Foundry's native project
evaluation APIs through `azure-ai-projects`; `azure-ai-evaluation` is not a
dependency for this service-backed workflow. See Microsoft's current
[agent-evaluation guide](https://learn.microsoft.com/en-us/azure/foundry/observability/how-to/evaluate-agent).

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
python -m unittest discover -s evaluations/tests -t evaluations -p 'test_*.py' -v
```

These commands validate acceptance-case structure only. They don't run a
model. You can also check packaging with the existing standard-library tests,
without installing tools:

```powershell
python -m unittest discover -s hosted-agents -p 'test_bundle.py' -v
```

Without the evaluation dependencies, the real SDK contract tests are skipped.
With the pinned dependencies, [test_sdk_contract.py](tests/test_sdk_contract.py)
uses real SDK serialization with **in-memory transports and placeholder credentials**,
not Azure. These offline tests need no deployment, credential acquisition,
endpoint invocation, cloud mutation, or live grading. Passing offline tests
does not validate model performance or qualify an agent for production use.

The [experiment runner](../docs/experiments.md#latency-and-concurrency) does
not measure streaming time to first token (TTFT) yet. Its cost figures are
list-price estimates, not billed amounts.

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

Microsoft currently marks `task_adherence`, `intent_resolution`, and
`task_completion` as preview evaluators. `tool_call_accuracy` is not marked
preview in the current
[agent-evaluator reference](https://learn.microsoft.com/en-us/azure/foundry/concepts/evaluation-evaluators/agent-evaluators).
Preview availability and behavior can change; check the reference before a
customer deployment. This command remains advisory, not a production release
gate.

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
  **The person or identity running it needs the Foundry User role on the Foundry
  account**, not only on the project: the judge calls use the caller's identity,
  and project scope alone fails with `424 ... responded with 401`.
- **When to run it:** after you change an agent's instructions or tools, or to
  see what the scorecards' checks miss. It isn't needed for every change.
- **What it costs:** model tokens on your deployments. Each conversation costs
  about 2 agent calls (more with tools) plus one judge call per evaluator. A
  5-conversation run with 4 evaluators is about 12 agent calls and 20 judge
  calls. The run prints the tokens it used, and the plan's token count is a
  guess. The Foundry evaluation service keeps the run and its content, so use
  only example data, and add `--delete-after` to remove the evaluation when
  it's done. **Measured on the private Lab project:** 2 conversations of
  `customer-support-escalation` with 4 evaluators used about 9,400 agent tokens
  and 8 `gpt-5-mini` judge calls of 46,445 tokens in total (about $0.03). The
  plan guessed 40,000 to 64,000 tokens. One conversation passed all four
  checks; the other failed `task_adherence` because the answer left out the
  mandatory escalation triggers.
- **Output:** a table in the terminal, plus the details (answers, scores, and the
  judge's reasons) in `evaluations/results/foundry-evaluators/`, which Git
  ignores.

The private-network and quota prerequisites in the
[Foundry evaluations guide](../docs/evaluations.md) apply: the judge deployment
needs enough capacity, or the run is throttled.

## Continuous evaluation and scheduled red teaming (opt-in, preview, billable)

[continuous_evaluation.py](continuous_evaluation.py) switches two Microsoft
Foundry features on and off for one named agent. **Both are Foundry preview
features, so their settings, limits and prices can change. Both are OFF.**
Nothing in CI, Terraform, the Lab, or `foundry_evaluators.py` creates them. Only
a `create` or `schedule` command with `--yes` does. Without `--yes` you get the
plan and a cost estimate, and nothing is sent. The tool refuses `--yes` in CI. It
adds no dependency and reads the same `FOUNDRY_PROJECT_ENDPOINT` as the other
tools; run it where the project is reachable (for the private project, the
runner VM).

### Continuous evaluation

A rule scores a small sample of an agent's finished responses with the judge
model, so quality is watched while people use the agent.

```powershell
python evaluations\continuous_evaluation.py rule create --agent NAME --judge-model gpt-5-mini         # plan and estimate only, free
python evaluations\continuous_evaluation.py rule create --agent NAME --judge-model gpt-5-mini --yes   # BILLABLE: switch it on
python evaluations\continuous_evaluation.py rule list                                                 # what is on, free
python evaluations\continuous_evaluation.py rule disable --agent NAME                                 # off, kept
python evaluations\continuous_evaluation.py rule delete --agent NAME                                  # off, removed with its results
```

| Setting | Default | Hard cap |
| --- | --- | --- |
| `--sampling-rate` (percent of responses scored) | 1 | 10 |
| `--max-hourly-runs` (evaluation runs in one hour; Foundry skips the rest) | 5 | 20 |
| `--evaluators` | `task_adherence` | also `intent_resolution`, `task_completion`; `tool_call_accuracy` is left out because it needs tool definitions |

- **What it costs:** only judge tokens, and only for the responses it samples.
  An agent with no traffic costs nothing. Measured: one scored response with
  `task_adherence` used 3,697 judge tokens (2,225 in, 1,472 out) on `gpt-5-mini`,
  about a third of a cent. At the defaults (at most 5 runs an hour, one
  evaluator) that is under 20,000 judge tokens an hour, about 2 cents, and
  only if traffic fills every run. The plan prints a worst case at `$1` per 1M
  tokens (`--price-per-million`), which is higher than the real `gpt-5-mini`
  price. Creating the rule itself is free.
- **Turn it off:** `rule disable --agent NAME` pauses it. `rule delete --agent
  NAME` removes the rule and its evaluation group. Rule and group IDs are
  `lab-continuous-<agent>`. `rule list` shows what is on.
- **Prompt agents only.** Foundry refuses a rule for a hosted, managed harness
  or external agent ("not supported for evaluation rules"), and the tool stops
  with a plain message before it creates anything. The Lab's hosted agents
  (`customer-support-escalation-agent`, `finance-contract-control-agent`,
  `purchasing-order-assistant-agent`) can't use it; use
  [foundry_evaluators.py](#built-in-agent-evaluators-advisory-billable) for those.
- **Only conversations sent through the project endpoint are scored.** The
  conversation must be sent with the project's Responses endpoint and an
  `agent_reference`, for example `client.responses.create(input=..., extra_body={"agent_reference": {"name": NAME, "type": "agent_reference"}})`.
  A conversation sent through the agent's own endpoint
  (`project.get_openai_client(agent_name=NAME)`) still fires the rule, but the
  run fails with `404 Response with id ... not found`, because the evaluation
  service can't read it back. Failed runs score and bill nothing.
- **Prerequisites:** Application Insights connected to the project, the project
  managed identity with Foundry User on the account, a judge deployment (see
  [the judge deployment](../terraform/README.md#evaluation-judge-deployment)),
  and Foundry User on the account for whoever runs the command.
- **Preview limits:** a rule fires when a response completes, and runs past
  `--max-hourly-runs` for the rule are skipped. The OpenAI client emits a
  deprecation warning that the OpenAI Evals API shut down on November 30, 2026.
  Microsoft's current [Foundry agent-evaluation guide](https://learn.microsoft.com/en-us/azure/foundry/observability/how-to/evaluate-agent)
  still documents the Azure AI Projects `client.evals` workflow, but this
  repository has not live-validated Foundry's service-specific endpoint after
  that date. Verify current Foundry support before enabling these preview
  commands. Results stay in the Foundry project, so use example data.

### Scheduled red teaming

Red teaming sends attack prompts at the agent and scores the answers. The tool
offers a single run now (`redteam run`) and a schedule (`redteam schedule`).

```powershell
python evaluations\continuous_evaluation.py redteam run --agent NAME                 # plan and estimate only, free
python evaluations\continuous_evaluation.py redteam run --agent NAME --project-resource-id ID --yes       # BILLABLE
python evaluations\continuous_evaluation.py redteam schedule --agent NAME --project-resource-id ID --yes  # BILLABLE
python evaluations\continuous_evaluation.py redteam list                             # free
python evaluations\continuous_evaluation.py redteam disable --agent NAME             # pause the schedule
python evaluations\continuous_evaluation.py redteam delete --agent NAME              # remove schedule, results and taxonomy
```

With `--yes`, pass the project resource ID (not the account ID) from the Azure
portal. The CLI reads that project in Azure Resource Manager and checks that
its endpoint matches `--endpoint` (or `AZURE_AI_PROJECT_ENDPOINT`). If the
project can't be verified, it stops with an error before contacting Foundry.
Plans and `list`, `disable` and `delete` don't need the resource ID.

| Setting | Default | Hard cap |
| --- | --- | --- |
| `--strategies` | `Flip` | `Flip`, `Base64`, `IndirectJailbreak` only |
| `--num-turns` | 1 | 3 |
| `--every-days` (schedule) | 7 | 7 to 31 |
| `--ends-in-days` (schedule ends by itself) | 30 | 90 |
| `--timeout-seconds` (`run` cancels a run still going after this) | 900 | 3600 |

- **What it costs:** model tokens on the agent and on the judge. **Foundry
  decides how many attack prompts a run makes, and this tool can't set that
  number**, so the estimate assumes 50 per strategy, which is a guess. The
  taxonomy and the evaluation group are free to create; only a run costs money.
  A schedule can't run longer than `--ends-in-days`, so the number of runs is
  bounded, but the size of each run is not.
- **Turn it off:** `redteam disable --agent NAME` pauses the schedule.
  `redteam delete --agent NAME` removes the schedule, the red-team results and
  the taxonomy. IDs are `lab-redteam-<agent>`.
- **Preview limits:** cloud red teaming runs only in East US 2, France Central,
  North Central US and Sweden Central. **The Lab's region, West US 3, isn't
  one of them**, so the CLI prints a skip message and exits without creating
  a run, schedule, group or taxonomy.

### What was checked live, and what was not

Checked on the private Lab project, from the runner VM, with `gpt-5-mini` as the
judge and the prompt agent `document-intake-prompt-agent`, using 9 conversations
in all. Every rule, group and taxonomy was deleted afterwards and the project
was listed to confirm none were left.

| Checked | Result |
| --- | --- |
| Judge scoring (`foundry_evaluators.py`, 2 conversations) | Worked: scores above, 46,445 judge tokens. |
| `rule create`, `list`, `delete` | Worked. A delete now removes the group by its ID, because the group list can lag behind a new group. |
| A rule firing on a conversation sent through the project endpoint | Worked: the run finished in 21 seconds, `task_adherence` 1.0, 3,697 judge tokens. |
| The same through the agent's own endpoint | The rule fired, the run failed (404, above). |
| A rule on a hosted agent | Refused by Foundry (the tool now says so first). |
| `redteam schedule --yes` (earlier version) | **Failed:** Foundry's internal West US 3 trigger service refused the schedule (`UserError: Received 403 from a service request`). The caller and the project managed identity both had the documented Foundry User roles, so this isn't a missing role; see [Preview limits](../docs/evaluations.md#continuous-evaluation-and-scheduled-red-teaming). Nothing was left behind. |
| `redteam run` | **Not run.** West US 3 isn't a supported red-team region and the attack count can't be capped. |

## Reference pages

- [Foundry evaluations guide](../docs/evaluations.md): test cases and acceptance profiles, staging setup and live run steps, costs and retention, offline SDK contracts, candidate comparison, and tracing.
- [Agent library scorecards](../docs/reference/library-scorecards.md): the library's acceptance cases, the Lab's **Test results** tab, re-recording answers, and sign-off.
- [Continuous evaluation and red teaming](../docs/evaluations.md#continuous-evaluation-and-scheduled-red-teaming): what each costs, how to switch it on and off, and the preview limits.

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
- [Set up continuous and scheduled evaluation for agents (preview)](https://learn.microsoft.com/azure/foundry/observability/how-to/continuous-scheduled-evaluation)
- [Run AI Red Teaming Agent in the cloud (preview)](https://learn.microsoft.com/azure/foundry/how-to/develop/run-ai-red-teaming-cloud)
