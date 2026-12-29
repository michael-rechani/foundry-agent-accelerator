# Evaluate your own agent

1. **Pick your target.** Use the name of an agent already published to your
   Foundry project. The runner doesn't accept a standalone endpoint URL.
2. **Write a few example questions.** Add what a good answer should contain.
   Keep customer cases out of Git. The runner currently needs a cases JSON file
   and an experiment definition; there isn't a paste-and-run form for a
   deployed agent.
3. **Plan before you spend.** Use the [deployed-agent example](#a-deployed-agent)
   and run the command below from the repository root after saving your
   definition as `my-experiment.json`. A plan checks the setup and shows
   estimated cost. It doesn't call your agent or produce a report.
4. **Run and read the report.** With approval, follow the
   [live run rules](experiments.md#cost-and-approval-rules) and pass your
   Foundry project endpoint. Read the resulting scorecard for answer checks,
   response time, and estimated conversation cost when usage can be priced.

```powershell
python evaluations/experiments.py plan my-experiment.json
```

<details>
<summary>More options</summary>

- [Lab evaluations](lab-evaluations.md) accept a few typed questions for a
  Lab agent. An imported blueprint runs its instructions only, not its
  original tools or runtime.
- The [native Foundry evaluation workflow](../evaluations/README.md) uses
  [agent evaluators](https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/agent-evaluators)
  such as Task Adherence, Intent Resolution, and Tool Call Accuracy. The
  basic own-agent experiment uses answer checks; it can't verify deployed
  tool calls without tool evidence.

</details>

`python evaluations/experiments.py` can run an experiment on an agent that is not a library template. Two
setups are supported. The settings that need a republish are not.

Everything below works in `plan` and in a dry run without any Azure access. A live run needs an
[estimated-cost limit](experiments.md#cost-and-approval-rules) (`--max-cost-usd`), never runs in CI,
and needs your approval first because it spends money.

For a quick, capped check from the Lab's own pages, see [Evaluate an agent from the Lab](lab-evaluations.md).
To run that same Quick Check on one pinned agent version from a terminal, use
`python evaluations/experiments.py quick --agent NAME --version V --question "..."`; see
[Quick Check from the command line](lab-evaluations.md#quick-check-from-the-command-line).

## A deployed agent

Name the agent in the definition. `run` calls it by reference through the project endpoint, so it answers with
the instructions, tools and model it was published with. Nothing is created or exposed.

Every benchmark turn, including follow-ups, sets `store=False` to ask Foundry not to store the response.
That setting does not turn off independent tracing. If you enable a Foundry judge, the runner still sends it
the conversations to score. Local transcript files are separate and only written when you use `--transcripts`.

```json
{
  "experiment_id": "my-agent-v1-vs-v2",
  "deployed_agent": {"name": "my-agent"},
  "dataset": {"path": "my-cases.json"},
  "baseline_config_id": "v1",
  "repeats": 3,
  "configs": [
    {"id": "v1", "agent_version": "1", "model": "gpt-4.1-mini"},
    {"id": "v2", "agent_version": "2", "model": "gpt-4.1-mini"}
  ]
}
```

- `agent` is optional. It defaults to the deployed name and picks the cases whose `template_id` matches it, so
  give `dataset.path` for your own cases.
- `agent_version` picks a version for that config. Leave it out for the latest.
- `model` is optional. It is only used to price the run when the service reports no model. Without it the plan
  shows the cost as unknown, and `run` will not start without a price.
- Router settings, `reasoning_effort` and `instructions_version` are refused: the published agent keeps its own.
- The agent runs its tools on the service side, so its tool receipts are not visible. Cases that check receipts
  (`expected_tools` and the calculator and quote checks) are refused.

## Instruction versions

Point the definition at the agent's folder. The folder's `instructions.md` stays the source of truth and is
never edited. Each config picks a version:

| `instructions_version` | Read from |
| --- | --- |
| left out, or `current` | `<folder>/instructions.md` |
| `baseline` (any other name) | `<folder>/.agent_configs/baseline/instructions.md` |

```json
{
  "experiment_id": "my-agent-wording",
  "agent": "my-agent",
  "agent_folder": "hosted-agents/my-agent",
  "dataset": {"path": "my-cases.json"},
  "baseline_config_id": "current",
  "repeats": 3,
  "configs": [
    {"id": "current", "model": "gpt-4.1-mini"},
    {"id": "baseline", "model": "gpt-4.1-mini", "instructions_version": "baseline"}
  ]
}
```

Each config sends its text to its model deployment as plain chat, with no tools and no memory. This measures
how the wording changes the answers, not the published agent. The report records each version with a digest,
for example `baseline@sha256:0123456789ab`, so a result can be tied to the exact text.

## What stays import-only

Memory snapshots and the idle timeout are set when an agent is published. Measuring them needs a scratch copy
of the agent that is published, tested and torn down afterwards. `run` still refuses them and says so. Measure
a republished copy yourself and use `import`.

The runner deliberately does not publish or delete agents. There is no supported
private scratch-agent lifecycle with verified teardown in `run`. Keep these settings
import-only; do not enable public access to measure them. The separate snapshot
evidence rerun is tracked in #751.

## Report

The report format is unchanged. Config `agent` is the deployed name with its version (for example
`my-agent@2`), `model` is `agent-default` when the definition names none, `instructions_version` carries the
digest, and `sources` has a `deployed-agent` or `agent-folder` entry.
