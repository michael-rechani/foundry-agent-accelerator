# Experiments on your own agent

`python evaluations/experiments.py` can run an experiment on an agent that is not a library template. Two
setups are supported. The settings that need a republish are not.

Everything below works in `plan` and in a dry run without any Azure access. A live run is still capped
(`--max-cost-usd`), never runs in CI, and needs your approval first because it spends money.

For a quick, capped check from the Lab's own pages, see [Evaluate an agent from the Lab](lab-evaluations.md).

## A deployed agent

Name the agent in the definition. `run` calls it by reference through the project endpoint, so it answers with
the instructions, tools and model it was published with. Nothing is created or exposed.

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

Doing this from `run` stays open until it is approved and the scratch-agent teardown is designed. It must not
create a public endpoint. This is tracked in issue #752.

## Report

The report format is unchanged. Config `agent` is the deployed name with its version (for example
`my-agent@2`), `model` is `agent-default` when the definition names none, `instructions_version` carries the
digest, and `sources` has a `deployed-agent` or `agent-folder` entry.

## Follow-up

`docs/experiments.md` needs a line pointing here once the docs changes in the open Lab pull request have landed.
