# Use-case library

[Home](../README.md) / [Docs](README.md) / Use-case library

The library describes the four built flagship agents in plain words, so a
person can browse what agents can do before trying one. It holds only agents
that exist in this repo, with their own prompts, tools and recorded test
results. It has no ideas or concept sketches. It uses example data only.

The data is [`workbench/use_case_library.json`](../workbench/use_case_library.json).
Its fields are described in
[`use_case_library.schema.json`](../workbench/use_case_library.schema.json) and
checked by `workbench/use_case_library.py`.

## What each entry holds

| Fields | Use |
| --- | --- |
| `title`, `category`, `problem`, `who_asks` | What the use case is and who asks for it |
| `example_prompts` | The agent's real prompts from `agents.json`, word for word |
| `features_shown`, `tools`, `data_sources` | What it uses. All of it is example data |
| `what_to_notice` | Behaviour that is already documented in the repo |
| `caveats` | Honest limits, including test results that were not clean |
| `agent_id`, `scorecard_ref`, `recorded_answer_keys`, `dataset_refs` | Links to the agent, its scorecard, its recorded answer and its Experiments datasets (empty until a dataset exists) |

## How an entry links to the Lab

- **Try it:** open Chat (`/#chat`) with `agent_id` and offer `example_prompts`.
- **Test it:** use `dataset_refs` for an experiment and `scorecard_ref` for the recorded results.
- **Make your own:** link to **Agent library** > **Design in plain English** (`/#build`). Nothing is prefilled. See [agent creation](agent-creation.md).

## Change the library

Edit the JSON by hand, then run this from the repo root:

```powershell
python workbench/use_case_library.py
```

The check fails if an entry names an agent, prompt, tool, scorecard or recorded
answer that does not exist, uses a feature outside the list, or has a web
address, secret or ID in its text. It also runs in the workbench unit tests in CI.

To add an entry, first build the agent and its scorecard. Then add the entry
with only facts from the repo. Do not add numbers that no scorecard holds.
