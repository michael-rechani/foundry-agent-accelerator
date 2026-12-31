# Open standards: traces, datasets and your own evaluators

[Home](../README.md) / [Docs](README.md) / Open standards

Use the accelerator with other evaluation and observability tools. Everything here is off until you turn it on. Nothing
leaves your Azure tenant unless you choose a destination outside it.

| What | Format | Turn it on |
| --- | --- | --- |
| [Traces](#export-traces) | OpenTelemetry spans that follow the GenAI conventions, over OTLP | Add the OTLP exporter package to the Lab image, then set an endpoint |
| [Datasets](#export-and-import-datasets) | JSONL with `inputs`, `outputs` and `metadata` | Use **Export** or **Import CSV or JSONL** in the Lab |
| [Evaluators](#use-your-own-evaluator) | A Python function that returns `key`, `score` and `comment` | Run `experiments.py score` |

## Export traces

The default Lab image can't send OTLP yet: add `opentelemetry-exporter-otlp-proto-http` to it first. Then set
`OTEL_EXPORTER_OTLP_ENDPOINT` as described in [Lab telemetry](lab-telemetry.md), and the Lab sends these spans to the OTLP
backend or Collector you chose. Without the package, the Lab logs a warning and runs with telemetry off.

| Span | Kind | Attributes from the GenAI conventions |
| --- | --- | --- |
| `invoke_agent <agent>` | Client | `gen_ai.operation.name`, `gen_ai.provider.name` (`microsoft.foundry`), `gen_ai.agent.name`, and when reported `gen_ai.response.model`, `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens`. Failures add `error.type`. |
| `execute_tool <tool>` | Internal | `gen_ai.operation.name`, `gen_ai.tool.name`, `gen_ai.agent.name`. Failures add `error.type`. |

A test checks both spans against the required names, kinds and attributes in the
[OpenTelemetry GenAI conventions](https://github.com/open-telemetry/semantic-conventions-genai) v0.1.0. Those
conventions are still marked Development, so names can change. They list no provider value for Foundry agents;
`microsoft.foundry` is the value Microsoft's `azure-ai-projects` package uses.

The Lab leaves out some attributes that the conventions ask for when they are known: conversation, agent and tool-call
IDs, the agent version, whether the reply was streamed, and the server port. The IDs could link a trace to one person's
session. A strict validator may list these as missing.

**Privacy:** spans never hold questions, replies, tool arguments or tool results, and there is no setting that adds
them. Agent and tool names, models, token counts and timings do leave the Lab, so choose the destination with that in
mind.

## Export and import datasets

A saved suite exports as JSONL, one case per line:

```json
{"inputs": {"question": "What is the refund window?"}, "outputs": {"expected_point": "30 days"}, "metadata": {"topic": "refunds"}}
```

Importing the file again gives the same fingerprint, so nothing is lost. See
[Imported questions and saved suites](lab-evaluations.md#imported-questions-and-saved-suites) for the limits and the CSV
form.

**Privacy:** the file holds your questions, expected answers and metadata as plain text. After you download it, the
Lab's access rules and expiry no longer apply. Don't commit a file with customer data.

## Use your own evaluator

Foundry's built-in evaluators stay the default. To add your own score next to them, write a function and run it on the
saved answers of a finished experiment. It adds a column to the report and changes no pass rate or verdict.

### 1. Save the answers when you run the experiment

```powershell
python evaluations\experiments.py run my-experiment.json --live --max-cost-usd 2 `
  --output evaluations\results\report.json --transcripts evaluations\results\answers.jsonl
```

This is the billable step. Scoring afterwards doesn't call the agent again. `evaluations\results\` is ignored by Git.

### 2. Write the evaluator

```python
# my_evaluators.py
def short_answer(*, inputs, outputs, reference_outputs):
    words = len(outputs["answer"].split())
    return {"key": "short_answer", "score": words <= 120, "comment": f"{words} words"}
```

| Argument | What it holds |
| --- | --- |
| `inputs` | `question`, the last thing the user asked, and `history`, the earlier turns as `question` and `answer` |
| `outputs` | `answer`, the agent's last reply, and `receipts`, the results its tools returned in that turn |
| `reference_outputs` | `checks`, the test case's checks for that turn, and `rubric` when it has one |

Return a dictionary:

- `key`: the column's name, the same for every answer. Use letters, digits, `.`, `_` and `-`, and not the name of a
  Foundry evaluator.
- `score`: `True` or `False` for pass/fail, or a number from 0 to 1. Use one kind for every answer. Return `None` when
  the evaluator can't score an answer.
- `comment`: optional text about the score.

Other fields are ignored. This is the shape several open-source evaluators already use, so many work unchanged. Install
any package they need yourself.

### 3. Add the column

```powershell
python evaluations\experiments.py score evaluations\results\report.json --definition my-experiment.json `
  --transcripts evaluations\results\answers.jsonl --evaluator my_evaluators.py:short_answer `
  --output evaluations\results\report-scored.json --details evaluations\results\short-answer.jsonl
```

Use `--overwrite` without `--output` to update the report itself. `--overwrite` also replaces an earlier column with the
same key.

The command stops without writing when the report, definition and transcripts are not from the same run. It can't score
Auto-Route experiments, which record the agent picked rather than an answer, or the transcripts of a resumed run, which
hold only the answers asked after the resume.

### Read the result

- The column is labeled with its source, such as `External my_evaluators.py:short_answer sha256:1a2b3c4d5e6f`. The hash
  covers that one file. Keep the whole evaluator in it, or a change elsewhere won't show.
- A mean appears only when every answer has a score. Otherwise the column is `incomplete`. If your function raises an
  error, that answer has no score and the command prints the error's type.
- Compare shows a change between two runs only when both used the same version of the evaluator.
- The Lab shows the column wherever it shows a report's quality scores.

**Privacy and safety:**

- The evaluator's file runs on your computer with your permissions. Use only code you trust.
- The command makes no network calls, but your function can. An evaluator that calls a hosted model sends the question
  and answer to that service, and you pay for those calls. They aren't in the report's cost or its spending cap.
- Comments can quote answers, so they are never saved in the report. They go only to the `--details` file. Keep that
  file and the transcripts out of Git.
