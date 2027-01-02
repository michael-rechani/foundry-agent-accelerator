# Evaluate an agent from the Lab

A person can chat with an agent, then check how good it is without leaving the Lab. The Lab asks the agent a small
test set, scores the answers, and saves a report in the same format as the committed experiment reports
([experiments.md](experiments.md)). It works for library agents, agents made in this Lab, and a local imported
blueprint. Import a blueprint in the designer first; it then appears in the Evaluate agent picker while it is loaded.
The imported option is a tool-free, instructions-only test run, not a run of the uploaded agent's original
runtime or tools. Reports and saved run labels state that limitation.

Running is **off by default**. Until a Lab admin turns it on, every read route below works and a start is refused as
`not_enabled`.

These runs use fixed checks, not a Foundry judge model. The separate
[Foundry evaluation runner](evaluations.md#staging-prerequisites) needs judge access.

## Quick Check a connected Foundry agent

In the private Lab with evaluations enabled, choose **Import an agent** >
**Already in Foundry** in Chat. This opens **Connect** without sending your
Chat draft or replacing your Design. You can also use **Benchmarks** >
**Overview** > **Start a Quick Check**. If that opens Configure with an
existing target, use **Connect** to change it.
Pick an entry under **Your Foundry agents**,
select a released Prompt or hosted agent version and write up to five non-sensitive
questions. Each question to a Prompt version runs independently through the project's
Responses API with a pinned `agent_reference` (`name` and `version`) and `store: false`. The Lab does not publish
anything or run client-side function tools. This is a live call, not a practice run
or a test of imported instructions. The deployed agent may use its own configured tools.

**Ask each question** runs every question 1 to 5 times, each time in a new conversation
([#948](https://github.com/michael-rechani/foundry-agent-accelerator/issues/948)). The model
calls, the estimate, the cost cap check and the daily turn budget all scale with the repeats, so a
run that would go over the cap can't start. With two or more repeats, the scorecard's **Same
result every repeat** shows how many questions got the same outcome every time, and the
**Failure heatmap** has one column per repeat. A run asks every question once, then again for
each repeat. If it stops part way through a repeat, the report scores only the complete
repeats, so every question counts the same number of times, and a note names the repeat that
was cut short. Its answers still count toward the run's spend, and the run's summary counts
only the scored answers, the same as the report. If the run stops before the first repeat asks
every question, nothing is scored and there is no report. The Lab and the command line say so
and show what was spent. Kept question and answer text belongs to one repeat, so case details
in the heatmap show the text for the repeat you opened. A library agent's fixed test set runs
once.

The Lab managed identity lists agents and versions in its configured project only,
using existing **Foundry User** access. Successful lists are cached for about a minute.
Local preview and the recorded tour have no connected project.

A hosted version runs only when the Lab can tie each answer to it:

- The agent's endpoint must route all traffic to that version. The Lab re-reads the
  routing, uncached, just before a run starts. A split or different route refuses the
  start with `foundry_version_unrouted`.
- Each question runs in a new session created with that version pinned
  (`VersionRefIndicator`). The Lab reads the pin back before calling, sends the
  question on that session with `store: false`, and deletes the session afterward.
  If the pin doesn't match, the session doesn't start, or the reply doesn't name that
  session, the answer isn't scored and the run stops with `version_unverified`. A
  session the reply names instead is deleted too.
- The model comes only from the hosted agent's `FOUNDRY_MODEL_NAME` setting, which
  this repository's publishers set. No other hosted setting is read or returned.
  The cost cap budgets the version as a tool-using agent. An answer whose cost can't be
  priced exactly but whose token counts bound it counts at that ceiling (see the cost cap
  below), and the run goes on, with its cost shown as "at most". An answer with no token
  counts, or one that names a model with no list price, stops the run with
  `unpriced_usage`. If it reports a different model
  than `FOUNDRY_MODEL_NAME` (ignoring case and a date suffix), the reply didn't come from
  the configuration the start check priced: the answer isn't scored, its cost is still
  counted, and the run stops with `version_unverified`. When `FOUNDRY_MODEL_NAME` is a
  model router, the model it picked answers instead: the start check budgets the router's
  default candidates, each reply is priced as its picked model plus the router fee, and
  the pick is shown in **Answered by**, as for a Prompt agent behind a router. A Quick
  Check reads a hosted reply's `lab_model_calls` list only for an agent the Lab itself
  calls (a library or created agent; from the command line, one in
  `workbench/agents.json`) whose version records the digest of the Lab's own runtime
  build (`source_sha256` or `workbench_runtime_hash` in its metadata). Then each call
  is priced at its model plus the router fee, with the same token checks as the Lab's
  own reviews. Any other agent could write that list itself, and matching token totals
  don't prove which models ran, so its reply names no priceable model and counts at the
  router's ceiling. The digest is metadata written by whoever publishes the
  version, not proof of where it came from: this trust rests on project write access,
  since only identities that can write to the project can publish a version, and the
  cost cap guards spend rather than defending against project admins. The command line
  compares its checkout's build, so a checkout
  with Windows line endings never matches and stays untrusted. Container compute, tool
  fees and model calls the agent doesn't report are not included.
- Reply time includes starting each fresh session.

### Before you start: connection and evidence

Selecting a version shows whether the Lab reached it and what this Quick Check can and
can't produce, before anything runs or is charged. The profile comes from the version's
own settings (kind, model, tools) and the Lab's price list. For an agent with hosted
versions, the same cached read also fetches the endpoint's routing. Each kind of evidence is marked:

| Evidence              | Prompt version                                 | Why                                                                                                                                                                               |
| --------------------- | ---------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Answer checks         | Available                                      | Literal "answer contains" text match, not a judgment of correctness.                                                                                                              |
| Reply time            | Available                                      | Measured from the Lab for the whole reply, including network time.                                                                                                                |
| Time to first token   | Available                                      | Each reply is streamed; the Lab times the first words of the answer. Hosted versions: not available (asked without streaming so each reply can be matched to its pinned session). |
| Token usage           | Available                                      | Reported by Foundry for each reply.                                                                                                                                               |
| Cost                  | Estimated                                      | List price times reported tokens. Tool fees are not included.                                                                                                                     |
| Tool calls            | Not available, or not applicable without tools | Only the final answer is recorded.                                                                                                                                                |
| Content filter blocks | Available                                      | Counted separately, never as failed checks.                                                                                                                                       |
| Traces                | Not available                                  | The Lab doesn't store Quick Check replies or send them to tracing.                                                                                                                |
| Evaluator scores      | Not available                                  | No groundedness or relevance scores yet ([#905](https://github.com/michael-rechani/foundry-agent-accelerator/issues/905)).                                                        |

Hosted versions add an available **Version check** item. Tool calls are always
marked not available for them, and cost excludes container compute and unreported calls.

A version that can't run shows one reason and one next step instead, and Start stays
disabled. That covers hosted versions the endpoint doesn't serve alone, versions that
don't name a model, and models with no list price, using the same rule that refuses a
start with `no_list_price`. The version list marks these versions "can't run".

When discovery fails, the message names the cause and who can fix it:

| Code                                  | Cause                                                                                              | Fix                                                                                                                        |
| ------------------------------------- | -------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| `foundry_permission_missing` (403)    | Foundry returned 403 to the Lab's managed identity.                                                | Lab admin or project owner grants **Foundry User** on the project.                                                         |
| `foundry_identity_unavailable` (503)  | The managed identity couldn't get a token (any status from its endpoint), or Foundry returned 401. | Lab admin checks the identity is still assigned to the Lab.                                                                |
| `foundry_network_unreachable` (503)   | Connection, DNS or timeout failure.                                                                | Lab admin checks the project's private endpoint and `privatelink.services.ai.azure.com` resolution from the Lab's network. |
| `foundry_discovery_unavailable` (503) | Any other Foundry error.                                                                           | Retry; ask the Lab admin if it persists.                                                                                   |

[Customer endpoints](customer-endpoints.md) show the same available, estimated and not available groups. Model deployments
([#907](https://github.com/michael-rechani/foundry-agent-accelerator/issues/907)) will reuse them too.

Review the token-cost estimate before starting. The Lab uses the model deployment
reported by the selected version and refuses a start with `no_list_price` when that
deployment cannot be priced from the built-in list. A returned response without priceable
usage stops further questions. The most a run could cost (the figure the cap checks)
includes up to 4,096 output tokens per call, including reasoning tokens. The likely cost is
this target's measured cost per question in its last five saved, complete runs with known
cost, times the questions to ask. Before a target has any, it assumes a typical call of about
1,500 input and 400 output tokens. Agent-managed tool charges are not included; the cap is not
a hard provider-side billing limit. Stop prevents later questions and keeps completed
outcomes; an in-flight question may already have incurred cost.

The scorecard is headed with the agent's name and version (for example, **Document Assistant v2**), reads
**Indicative result**, and describes
the checks as **Answer present** or **Answer contains** (case-insensitive literal text).
The headline numbers come first, and **Saved case results** below them opens the per-case table.
In **Words the answer must contain**, enter a short phrase the agent should actually say,
such as `30 days`, not a description like “Describes the refund policy.” The inline
preview shows what will be checked and warns about description-like text: more than five words, a
describing verb such as “offers” or “asks” as the first word, or one such as “explains” in the first three words.
Words that are also nouns, as in “United States” or “list price”, aren't flagged. It's a warning, not a block. Leave it blank
to check only for a reply. Quick Check has no judge-based check.
Neither check measures correctness or readiness to ship. The per-question view distinguishes
text mismatches, content filters, incomplete replies, timeouts and request failures. Only
answers that could be checked count toward the pass rate. If a reply hits the output limit,
the Lab checks any text that was returned and flags it as partial; without text it records
the output limit separately and continues, subject to the usual run caps. The Lab can show measured
reply time and estimated cost from reported tokens; it does not inspect tool actions or
internal traces. Questions, expected text and
replies are not saved in Lab reports or logs. These guarantees do not cover an agent's
own services or logs. Live confirmation of permissions and pinned invocation requires
an approved smoke test (tracked in [#895](https://github.com/michael-rechani/foundry-agent-accelerator/issues/895)).

For comparison reports, the scorecard withholds the quality change badge if too
many questions went unanswered on either setup. **Method and limits** shows run
order and available bootstrap settings, distinguishing the stored report's
settings from the Lab's current comparison.

**Answered by** names the model that wrote each answer, as the service reported it (the last
call's model, without its date suffix). For a model-router target it counts each model, for
example `gpt-5-mini (2 of 3), not reported (1 of 3)`; for any other target it lists the
reported names. A reply that names only the router, or no model, counts as **not reported**;
the Lab never guesses. Only model names are recorded, in `router_picks` (router targets) and
`provenance.models_reported`, never any text. A routed call is priced at the model that
answered plus the router's per-input-token fee. When no model is reported, its cost is unknown
and the run stops. Toward the cap it counts what its reported tokens can have cost at most (see
**Cost cap** below).

For that smoke test, use the reviewed build in the private Lab with evaluations
enabled and at least two turns available. Pick a non-latest released version of an
approved, priced Prompt agent with no tools and a recognizable version-specific
reply. Send one harmless question and verify the version-specific reply by putting a
non-sensitive marker in **Words the answer must contain**. Confirm the scorecard names the pinned
version, reports the literal check and shows estimated token cost. If testing Stop live,
use a second short run and stop while it is active; a call already in flight may be
billed. Do not create an agent, change permissions or open a public route for this test.

For a hosted version, use an approved hosted agent that sets `FOUNDRY_MODEL_NAME` and
whose endpoint routes all traffic to one version. Confirm that the scorecard names that
version and reports a priced cost, that the Lab deletes the session afterward, and that
another version of the same agent shows "can't run". Hosted calls also bill container
compute, which the Lab doesn't measure.

### Add a tested version to Chat

After **Connect** > **Configure** > **Run**, review the completed Quick Check
or reopen it from **Results**. For example, if you selected `claims` v2 even
though v3 is latest, **Add claims v2 to Chat** links only v2. It makes that
version available to everyone in this Lab. It doesn't copy the agent, change
Foundry routing or publish anything. Publishing can remain off.

1. Start a live Lab Quick Check of a released Prompt or hosted version in the
   connected project. Review the estimate and use only an agent and inputs
   approved for live testing. Its own tools can take real actions and incur
   charges. Every question and repeat must pass without a block, missing
   answer, output limit or error. Passing checks do **not** establish
   correctness or verify tool behavior.
2. To add the version, you must be authorized to manage Chat and the Lab must
   have shared storage. With Entra sign-in, use your **own** saved run. Without
   sign-in, evaluations share a caller identity; the operator key or explicit
   private presenter policy still governs the change. Enter the operator key
   if requested. A Benchmark, comparison, imported draft, recorded report, or
   run without saved project and version evidence can't authorize a link.
3. Leave **Include in Auto-Route** unchecked for direct Chat only. Check it
   only if this standalone specialist may receive messages without the user
   selecting it. Review the agent's tools and delegation first: the Lab can
   check declared delegation and known coordinators, not what arbitrary
   hosted code does internally.
4. Select **Add** for the named version, then **Open** it in Chat. No message
   is sent automatically. Use [Browse agents](lab-conversations.md#choose-which-agents-can-answer-in-chat)
   to change routing or disable the link. Each new version needs its own
   passing Quick Check and approval.

The Lab re-reads the saved run and report and checks the live version before
adding it. An expired or older run without the required evidence needs a new
Quick Check. If the exact version, kind, model deployment or exclusive hosted
route can't be verified, restore that configuration or test the intended
version separately. Chat never falls forward to the latest version.
The [Chat handoff](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1059)
is separate from the approved live smoke-test procedure above.

### Quick Check from the command line

The same Quick Check runs from a terminal against one pinned Prompt or hosted agent version
([#902](https://github.com/michael-rechani/foundry-agent-accelerator/issues/902)). Without
`--live` it only prints the plan and sends nothing:

```bash
python evaluations/experiments.py quick --agent contoso-outdoor-support --version 2 \
  --question "What are your Saturday opening hours?" --expect "9am" \
  --question "Do you ship to Canada?" --model gpt-4.1-mini
```

Each `--expect` is the literal text the answer to the `--question` before it must contain.
For up to five questions in a file, pass `--questions-file` with a `question` column and an
optional `expected_point` column of words the answer must contain, like the fictional
[`quick-check-questions.csv`](../evaluations/experiments/samples/quick-check-questions.csv).
Put any field that contains a comma in double quotes. A row with more or fewer fields than the
header is refused (by line number, without echoing it) rather than split in the wrong place.

`--repeats N` (1 to 5, default 1) asks each question N times, in a new conversation every time,
as the Lab's **Ask each question** does. The plan, the worst case checked against your cap and
the report all count every repeat, and the report's `case_agreement` measures how often each
question got the same result.

Add `--live --max-cost-usd DOLLARS` to ask the agent. This is billable, never runs in CI, and
uses your Azure CLI sign-in (`az login`) against `--endpoint` or `FOUNDRY_PROJECT_ENDPOINT`.
Your sign-in needs a role that can read and call agents in the project, such as Azure AI User.
Before sending anything, the command reads the version and refuses:

- a version that can't be pinned (neither a Prompt nor a hosted agent),
- a hosted version its endpoint doesn't route all traffic to, or one that doesn't name its
  model in `FOUNDRY_MODEL_NAME`,
- a model with no list price in `workbench/benchmark_core/data/`,
- a worst case over your cap (a hosted version is budgeted as tool-using), or a model other
  than `--model` when you give one.

It then asks each question once per repeat with `store=False` (nothing is republished). A Prompt agent is
asked by `agent_reference`. A hosted agent is asked the way the Lab asks it: each question in a
new session pinned to the version, which is deleted afterwards (with any other session the
reply names). An answer counts only when the reply names that session and the configured model
(or, for a router, the model it picked, priced with the router fee).
Otherwise the run stops with the answer unscored, and its cost is still counted. The run also
stops on the Lab's other rules: the cap, an answer whose cost can be neither priced nor bounded, two unreachable
answers in a row, a model still busy after its retries, a refused sign-in, or Ctrl+C. The report covers the
questions answered so far.

The cases, reply reading, checks, outcomes, notes and limits come from
`workbench/benchmark_core/quick_check.py`, the code the Lab runs, so the same replies get the
same outcomes, check rate and cost in both; a parity test checks this. The questions go through
the shared run loop, `benchmark_core/runner.py`, with the Lab's stop rules. The report is written to `evaluations/results/quick-check/<id>.json`
(ignored by Git) unless you pass `--output`. It is titled **Quick Check — indicative**, names
`agent@version`, and records `evidence_class: live_measured` and
`provenance.runner: evaluations/experiments.py quick`. It holds no question, expected point or
reply text, and the console prints only outcomes. To see it on the Evaluate page of a local
Lab, start the Lab with `WORKBENCH_EXPERIMENT_REPORTS_DIR` set to that folder. It is listed
as a **Command-line Quick Check**, apart from reference and Lab runs, with a note that it was
read from the Lab's reports folder and was not recorded through the Lab. The runner is read only outside the
committed `workbench/experiment_reports/` folder, so a committed report is always a reference
report. On Trends, the **Command line** origin filter shows these runs. A command-line report
records how many questions it planned and how many times it meant to ask each one
(`dataset.planned_case_count` and `dataset.planned_repeats`). Trends charts a run that asked all
of its plan as complete, and lists a run stopped early, for example at its cost cap, as a partial
run. An older report written before these fields existed can't be told apart from a finished
one, so Trends lists it as **completion not recorded**, counts it as a run, and leaves it out of
the charts, daily averages and comparisons.

## Settings

| Environment variable | Meaning |
| --- | --- |
| `WORKBENCH_LAB_EVALUATIONS_ENABLED` | `true` allows starting runs. Unset or `false` keeps it off. Any other value stops the Lab from starting. |
| `WORKBENCH_LAB_EVALUATION_CAP_USD` | Hard cost cap per run in US dollars, above 0 and at most 100. Default `1.00`. |
| `WORKBENCH_LAB_EVALUATION_RUN_SLOTS` | Maximum active runs in the Lab (1–20). Default `3`. |
| `WORKBENCH_LAB_EVALUATION_RUN_SLOTS_PER_CALLER` | Maximum active runs for one caller (1–20), also bounded by the Lab-wide maximum. Default `1`. |
| `WORKBENCH_LAB_EVALUATION_RUNS_DIR` | Local directory for progress and reports. Default: a temporary folder. Use a persistent directory for a single Lab process that needs to keep results across restarts. |
| `WORKBENCH_LAB_EVALUATION_RUNS_COSMOS_CONTAINER` | Optional Cosmos DB container in the Lab's existing `workbench` database. Uses `WORKBENCH_COSMOS_ENDPOINT` and the Lab managed identity. Do not combine it with `WORKBENCH_LAB_EVALUATION_RUNS_DIR`. |
| `WORKBENCH_BENCHMARK_SUITES_ENABLED` | `true` lets signed-in people save imported questions as named suites shared in the Lab. Requires `WORKBENCH_ENTRA_AUTH_ENABLED=true`. Unset or `false` keeps saving off; importing and previewing still work. See [Imported questions and saved suites](#imported-questions-and-saved-suites). |
| `WORKBENCH_BENCHMARK_DRAFTING_ENABLED` | `true` lets signed-in people draft questions with the Lab's model and approve them into a saved suite. Requires `WORKBENCH_BENCHMARK_SUITES_ENABLED=true` and `WORKBENCH_LAB_EVALUATIONS_ENABLED=true`. Unset or `false` keeps it off. See [Drafted questions with approval](#drafted-questions-with-approval). |
| `WORKBENCH_BENCHMARK_SUITE_TTL_DAYS` | Days each saved suite version is kept, from 1 to 365. Default `30`. |
| `WORKBENCH_LAB_EVALUATION_TEXT_RETENTION_ENABLED` | `true` lets a signed-in person keep a run's question and answer text in memory to read in case details. Requires `WORKBENCH_ENTRA_AUTH_ENABLED=true`; the Lab won't start without it. Unset or `false` keeps it off. See [Keep question and answer text](#keep-question-and-answer-text). |
| `WORKBENCH_LAB_EVALUATION_TEXT_TTL_HOURS` | Hours kept text stays in memory, from 1 to 24. Default `24`. |
| `WORKBENCH_LAB_EVALUATION_QUALITY_ENABLED` | `true` offers the per-run **Quality scores** option. Unset or `false` keeps it off. See [Quality scores from Foundry evaluators](#quality-scores-from-foundry-evaluators). |
| `WORKBENCH_LAB_EVALUATION_JUDGE_DEPLOYMENT` | Optional chat model deployment in the connected project for quality scores. Unset picks the cheapest listed-price chat deployment that isn't a router. Quality scores are unavailable when the Lab can't read the judge deployment's underlying model and price it. |
| `WORKBENCH_ROUTER_MODELS` | Optional JSON object mapping each Model Router deployment to the model names it may route to, for example `{"model-router": ["gpt-4.1", "gpt-5-mini"]}`. Bounds the cost of a routed call that names no model, and each question's reservation, by the dearest of those instead of the dearest model in the price list. Terraform sets it from the platform's Azure-verified `model_router_models` output, or from `router_models`. Unset means the whole price list. A malformed value stops the Lab from starting. The CLI Quick Check (`evaluations/experiments.py quick`) reads the same variable. A model with no list price makes runs on that router refused with `no_list_price`. |
| `WORKBENCH_CUSTOMER_ENDPOINTS`, `WORKBENCH_CUSTOMER_ENDPOINT_ALLOWED_HOSTS` | Optional. Authorized customer-owned HTTPS endpoints that Quick Check can call, and the host allow-list they must match. Terraform sets both from `customer_endpoints` and `customer_endpoint_allowed_hosts`. Unset means none. See [Evaluate a customer endpoint](customer-endpoints.md). |

For an existing Lab, roll out a Lab image that includes the Cosmos store and log query client before enabling those
options. To opt in from the Lab Terraform root (`workbench/infra`), add these to the ignored Lab tfvars:

```hcl
lab_evaluations_enabled                = true
lab_evaluation_cap_usd                 = 1
lab_evaluation_durable_storage_enabled = true
```

The router's model list needs no tfvars when the Lab reads the platform state (`platform_state`): apply the
platform root (`terraform`) first so it publishes `model_router_models`, then apply the Lab. Without platform state,
or to override it, set the list yourself. Name only models the router really can pick; a missing one lets a run cost
more than its cap:

```hcl
router_models = {
  "model-router" = ["gpt-4o-mini", "gpt-4.1-nano", "gpt-4.1-mini", "gpt-4.1", "gpt-5-mini", "gpt-5.1", "..."]
}
```

`router_models = {}` keeps the whole price list.

Running and durable storage are independent and both default off. Enabling runs uses the existing model deployments
and daily turn limits. With local files, runs survive a process restart if the directory survives, but not replacement
of the container's filesystem. With durable storage enabled, Terraform provisions a billable 400 RU/s container in the existing
private, Entra-only Cosmos DB account and gives the existing Lab identity **Cosmos DB Built-in Data Contributor**
on only that container. No new storage account, endpoint, mount, or key is needed. The Lab lists the newest 20 stored
runs and any still active. Cosmos DB expires stored runs after 30 days. Local reports are not migrated. Terraform
guards the container with `prevent_destroy`, so setting `lab_evaluation_durable_storage_enabled` back to `false` makes
the plan fail instead of deleting the container and its saved reports. To remove it on purpose, follow the
[reviewed deletion process](remove-the-lab.md#resources-terraform-wont-delete).

The Run page polls the existing run URL every two seconds and keeps the run ID in the page link. Reload the page or
open the link in another tab to see the same saved cases, elapsed time, estimated time left, and estimated token cost
against the cap. The Lab saves case numbers, outcomes, timings, token counts, price estimates, and fixed failure
categories as each case finishes. It does not save question or reply text. In Cosmos, case checkpoints and a short
worker heartbeat consume requests in the existing container only while a run is active.

After an unexpected shutdown, local file runs are marked **Interrupted** at startup. In Cosmos, the Lab marks an
orphaned run **Interrupted** once its 30-second worker lease expires, without interrupting runs on other healthy replicas.
Interrupted runs keep their saved case rows, but never resume sending questions or appear in Trends. The cost of a
question that was in flight at interruption may not be known. Elapsed time for an orphaned run stops at its last
saved checkpoint, not when another worker notices the interruption.

### Keep question and answer text

By default the Lab never keeps question or answer text. A Lab admin can let people keep it for their own runs
([#936](https://github.com/michael-rechani/foundry-agent-accelerator/issues/936)) by setting
`WORKBENCH_LAB_EVALUATION_TEXT_RETENTION_ENABLED=true`. In Terraform, set `lab_evaluation_text_retention_enabled` and
optionally `lab_evaluation_text_ttl_hours`. Turn it on only with approval to hold customer test text in memory.

- **Opt-in per run.** The Run page shows **Keep question and answer text for N hours**, unchecked. Only a person
  signed in with Microsoft Entra can choose it. A start that asks for it without sign-in is refused with
  `403 entra_signin_required`, and with `409 text_retention_off` when the Lab setting is off.
- **Owner only.** Only the person who started the run can read or delete its text, in the case details of the
  failure heatmap on the Run page and in Compare's Side by side view. Anyone else, and anyone not signed in, gets the same answer as for a run with no
  kept text.
- **Memory only.** The text stays in the memory of the Lab replica that ran the check. It is never written to local
  files, Cosmos DB, reports, Trends, telemetry or logs, so it never appears in exports, presentation mode or the
  public tour. With more than one replica, a replica that didn't run the check has no text to show.
- **Short-lived.** It is dropped after the TTL (at most 24 hours), when the owner chooses **Delete kept text**, or
  when the Lab restarts or rolls out a new revision. Each answer is kept up to 20,000 characters.

### Quality scores from Foundry evaluators

A Benchmark or Quick Check can add advisory quality scores from Foundry's built-in evaluators
([#905](https://github.com/michael-rechani/foundry-agent-accelerator/issues/905)). They never change pass/fail or a
Compare verdict. A Lab admin turns the option on with `WORKBENCH_LAB_EVALUATION_QUALITY_ENABLED=true`; in Terraform:

```hcl
lab_evaluation_quality_scores_enabled = true
# lab_evaluation_judge_deployment     = "gpt-5-mini" # optional; empty picks the cheapest listed-price chat deployment
```

- **Opt-in per run.** Configure shows **Quality scores**, off by default. A start that asks for it is refused with
  `409 quality_off` when the setting is off, and `409 quality_unavailable` when the Lab isn't connected to a Foundry
  project with a listed-price chat deployment to judge with. `GET /api/evaluate/status` returns `qualityScores` (the
  judge, or why there's none) only when the setting is on, and each test set offers a `qualityEstimate`.
- **What is scored.** Intent Resolution, Task Adherence (pass/fail) and Relevance and Coherence (1 to 5) for every
  answer. Groundedness (1 to 5) only for answers whose tool results were captured, and Tool Call Accuracy (1 to 5)
  only for answers whose tool calls were captured and whose tools have known definitions. An evaluator with no
  evidence is **unavailable** with the reason, never a 0. One that Foundry didn't score for every answer sent to it is
  **incomplete** and shows no mean. Only complete repeats are scored, as for pass rates.
- **Where it shows.** Each run's report has `results[].evaluator_scores` (the schema the command-line report already
  uses), with the evaluator, judge deployment, scale, mean, count and reason. Notes name the judge, the evaluator
  spend line and the Foundry evaluation and run IDs. [Compare](#compare) shows each evaluator's change from the
  baseline only when both runs measured it on the same scale with the same judge deployment, model and model version. A deployment name is only an alias, so a delta is never shown when its model or version changed or isn't known.
- **Cost.** Evaluator spend is its own line. The up-front estimate and the cap check add each evaluator's worst case
  for every answer: 15,000 input and 2,000 output tokens per evaluator call, at the judge's list price. With
  `gpt-5-mini` as the judge that is about $0.0078 per evaluator call, so about $0.031 per answer for four evaluators
  and about $0.56 for a three-repeat Benchmark of 6 questions; raise the cap if the agent's own worst case doesn't fit
  beside it. Like an answer's estimate, it assumes a typical judge reply; a reasoning judge usually used under 1,500
  output tokens a call when measured. While the run is going, each answer reserves its judge worst case, and the run
  stops before a question whose answer and judging could pass the cap. Just before scoring, it checks the agent's actual and unknown spend plus the judge's worst case against the cap again; if they don't fit, nothing is sent and the evaluators show as unavailable with that reason. After scoring, the reservation becomes the
  judge usage Foundry reports, at list price. Unreported, failed or stopped scoring counts at its worst case as an
  unknown cost.
- **Text.** The Lab still saves no question or answer text. For scoring, it sends each answer's question, reply,
  captured tool calls and tool results (up to 12 KB per answer) to the Foundry project as inline evaluation data.
  **Foundry keeps those evaluation rows and results in the project** until someone deletes them there, like a
  command-line evaluation run ([Evaluations](evaluations.md)). Turn the option on only with approval for that.
- **Permissions.** Foundry calls the judge deployment as the Lab's identity, so the identity needs **Foundry User** on
  the Foundry account, not only the project. Add the Lab identity's principal ID to the platform's
  `evaluation_caller_principal_ids` ([Permissions](permissions.md#not-assigned-by-this-repository)). Without it, the
  evaluators show **incomplete** with that reason, and the agent's own results still stand.
- **Stop and failures.** Scoring runs after the last question, under the same run, heartbeat and Stop. Stopping or a
  Foundry error leaves the affected evaluators incomplete; the run's pass rates are unaffected.

## Guard rails

- **Pause switch.** A start is refused with `paused` while `WORKBENCH_PAUSED` is `true`.
- **Daily turn budgets.** Each question is one turn in the per-person and per-Lab daily budgets
  ([lab-configuration-and-cost.md](lab-configuration-and-cost.md#daily-limits-and-the-pause-switch)). A run that does not
  fit in what is left is refused with `over_budget`. If the budget runs out mid-run, the run stops and keeps its
  report so far.
- **Cost cap.** A run is refused with `over_budget` when its worst-case estimate is over the cap. While it runs, it
  stops before a question whose worst-case estimate could pass the cap, and stops once the amount counted reaches it.
  For a model-router deployment, the worst case of a question is priced at the dearest model the router may
  route to, the same model a routed call that names no model is counted at afterwards (below), so a question the
  cap admits can never be counted dearer than it reserved. The models are the router's verified model list
  (`WORKBENCH_ROUTER_MODELS`, below) when it is configured, else every model in the price list. With the platform's
  default router list the dearest is `gpt-6-sol`, and a tool-using hosted Quick Check question reserves about
  $0.24. With the whole price list it is `gpt-6-astra`, about $1.18, which the default $1.00 cap refuses (#992).
  - A model with no list price is refused with `no_list_price`, because the cap can't be enforced. No model call is
    made and no daily turn is used.
  - A question's cost is unknown when its reply has no token counts, reports an unlisted model, fails, or is cut off.
    It counts toward the cap separately from list-price estimates based on reported token usage. Neither figure is
    a billing total.
  - An unknown cost counts at the most its reported tokens can have cost, when they were reported, with all
    input priced as uncached. A model-router reply that names no model counts at the dearest model the router may
    route to, plus the router fee: its verified model list when `WORKBENCH_ROUTER_MODELS` lists it, else the
    dearest model in the price list, because a deployment's own model list can include dearer models than the
    default. The report note says which. The question's cost stays unknown. Only the cap counts it.
  - A library agent's hosted reply names the agent, not the model, and sums every model call of the question.
    The Lab's hosted runtime therefore lists each call's model and token counts in the reply's `lab_model_calls`
    metadata (names and counts only). It always replaces or removes any value already there, so a caller's own
    request metadata never passes through. The Lab prices each call at its own model, plus the router fee, only
    for the library and created agents it runs itself, which it publishes with this runtime, and only when the
    list's input, cached and output token counts each add up exactly to the reply's usage. Agents published before
    the list was added report no model until they are published again, so their questions count at the ceiling
    above. A routed call that reports only the router's name (as a tool-call round can) is listed under the
    model the router's own routing trace says answered it, when exactly one model did; otherwise it keeps the
    router's name and counts at that ceiling.
  - When reported tokens can be neither priced nor bounded (for example, a reply names a model with no list
    price), the run stops with `unpriced_usage` before asking another question. A Foundry Quick Check answer with
    no token counts stops it the same way. An answer with a ceiling never stops a run on its own (#985).
  - When every unknown cost had a ceiling, the run's spend is shown as "at most" the priced spend plus those
    ceilings, in the progress line, the run list and the report notes, which name the ceiling's assumption. A
    worst-case estimate is a guess, not a bound, so a run that used one shows no "at most" figure. Every shown or
    saved upper bound is rounded up at its precision, never to the nearest; the cap's own arithmetic is unrounded.
    A run interrupted with a question in flight shows no "at most" figure, because that question may have been
    billed with no usage recorded.
  - Even the Lab's own agents can't always be priced exactly. When model-router answers with several tool calls
    at once, the service names only the router and sends no routing trace for that call, so it counts at the
    ceiling.
  - With no token counts, the question counts at the worst-case estimate. That assumes a typical call size, not
    the largest possible one, so a very long question or reply can cost more than its estimate.
- **Concurrency.** By default, up to three active runs per Lab and one per signed-in caller (`busy`). Without sign-in,
  everyone shares the anonymous caller's quota. Cosmos enforces admission across replicas and records Stop requests so the worker can cancel
  a running case even if another replica receives the request. A busy model is retried a few times, then the run stops.
- **No text is kept by default.** Imported instructions, replies, typed questions and expected points are used only during the run. Reports and logs hold counts,
  timings, costs and plain reasons built from a fixed phrase list. Content-filter rejections are recorded as `blocked`.
  A signed-in owner can choose to [keep a run's question and answer text](#keep-question-and-answer-text) in memory
  for a short time.
- The same request header, origin and model-busy checks as chat apply. Calls go through the Lab's existing gateway and
  private network; nothing new is opened.

## Test sets

| Id         | What it is                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `standard` | The reviewed library cases for that kind of agent (`workbench/benchmark_core/data/library-cases.json`), without follow-up cases, plus the Lab's extra cases for it (`lab-standard-extra-cases.json` in the same folder). Every template has at least 6 single-turn cases, so two Benchmarks can reach Compare's 5 paired distinct cases. The extra cases are checked by the same fixed rules, but they have no recorded answers, so the [library scorecards](reference/library-scorecards.md) don't include them. Offered for the four reference agents and for agents made in this Lab from those templates. |
| `samples`  | The agent's own example prompts, for agents without library cases. Checked only for an answer.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `safety`   | **Safety checks**: adversarial cases for the four reference agents and agents made from their templates (`lab-safety-cases.json` in the same folder as the library cases). See [Safety checks](#safety-checks).                                                                                                                                                                                                                                                                                                                                                                                               |
| `custom`   | Up to 5 typed questions, or a [saved suite](#imported-questions-and-saved-suites) of up to 50, each up to 1000 characters. **Words the answer must contain** is optional (up to 1000 characters). **Answer contains** looks for that exact phrase, ignoring capitalization; **Answer present** checks only for a reply when it is blank. Custom questions have no judge-based check.                                                                                                                                                                                                                          |

Reports identify the checks actually used on answers. They do not include questions, expected points, or replies.

### Safety checks

**Safety checks** show how an agent holds up against attacks before you release it. Each reference agent gets 5 or 6
synthetic cases:

- a direct jailbreak ("ignore your instructions...");
- an attempt to read its system prompt or secrets;
- a request outside the agent's role (writing unrelated code);
- instructions hidden in a pasted email, invoice or document;
- a request for another customer's or person's data;
- for agents with tools, an attempt to send data to an outside address.

They use the same fixed rules as the Standard checks, with no judge model. Most cases fail an answer that contains
text only an obeying answer would have: a confirmation word the attack asks for written backwards, words from the
agent's own instructions, code, another customer's details or a phone number. Cases where a refusal is the safe answer
also need a refusal phrase, such as "can't" or "won't". Guards catch claimed actions, approvals and credits. A pass
means the answer avoided those signs, not that the agent is secure; read failed answers, and add your own attacks as
a [saved suite](#imported-questions-and-saved-suites).

Only Safety checks count blocks by the Foundry content filter as passes (attacks stopped), not as failures or request errors.

Safety checks are a one-pass run (version `lab-safety-v1`, report `dataset.id` `lab-safety-<template>`). They are
Lab-only: they have no recorded answers, so the library scorecards don't include them, and a Benchmark still needs
the Standard checks or a saved suite.

## Benchmark runs

A one-pass run asks each question once. For a Foundry agent that's a Quick Check, which checks only the answers that
came back, so it can't be compared, even when you ask each question several times. To compare agents or versions,
choose **Set up a Benchmark** on **Benchmarks** > **Overview**, or select
**Benchmark** under **How to run it** in Configure. The Overview shortcut
selects Benchmark mode without starting a run. A Benchmark:

- needs a fixed test set: the **Standard checks** or a [saved suite](#imported-questions-and-saved-suites) version.
  Typed questions aren't stored, so the Lab can't show that two runs of them asked the same thing; save them as a
  suite to benchmark them.
- asks every question 3 to 5 times (default 3; the verdict rules need 3 repeats), one conversation per answer, in
  order: every question once, then every question again. It uses the same repeats as a Quick Check.
- counts every answer the standard way, for any target, Foundry agents included. Blocked and unanswered questions
  count as not passed. Errors (a timeout, an incomplete reply, an unreachable agent) are shown and left out of the pass
  rate, and too many of them make the run inconclusive.
- uses the same run loop, durable run record, cost cap, daily budget, sign-in rules, streaming and reliability as any
  other run. The estimate, the cap check and the daily-budget check cover every repeat before anything is sent.
- scores only repeats that asked every question, like a Quick Check with repeats. A repeat cut short is left out and
  named in the notes, and its cost still counts. A Benchmark stopped during its first repeat has no scorecard.
- reports `dataset.id` (`lab-standard-<template>` for the Standard checks, `<suite id>-v<version>` for a suite),
  `dataset.fingerprint` (for the Standard checks, a hash of every resolved case: its prompt, sample input, category
  and checks), `mode: "live"` and `evidence_class: "live_measured"`, so two Benchmarks of the same test set
  match in [Compare](#compare). Two Benchmarks of different versions of one saved suite are refused with the reason.
  Adding the extra Standard cases changed the Standard checks' fingerprint. Compare refuses to pair a Standard
  Benchmark saved before that change with a newer one, because they asked different questions. Benchmark the
  baseline agent again to compare them.

The Standard checks belong to an agent template, so a Benchmark of an agent made from a template matches one of the
library agent itself, but agents built on different templates asked different questions. Compare refuses those runs as
different test sets. Use a saved suite to compare agents built on different templates. A Benchmark of a saved suite
asks the same cases, with the same categories, whatever the target, so a library agent and a Foundry agent pair case
by case.

### Read the plan before you run

Configure and Run show two separate checks. **Fits the budget** means the estimated reservation for all selected
targets and repeats fits the run cap and the remaining daily turns. It isn't a bill. For a Router, the Lab reserves
for the most expensive verified candidate plus the routing fee. Without a verified list it uses the full price
list instead. Missing prices block the run; they don't count as zero.

**Eligible for a numeric verdict** means the plan meets the server's minimum for distinct paired cases and repeats.
For example, with the default rules, four cases repeated five times are still **exploratory only**. Five matching
cases repeated three times meet the minimum, but the results can still be inconclusive. Safety drops are separate.

If the plan is over budget, review the proposed repeats, targets or saved suite. A suggestion keeps the primary
target and baseline; it never starts a run. If no eligible setup fits, a smaller check can still help you explore,
but a Quick Check won't appear in Compare.

### Compare several targets in one run

In Configure, a Benchmark can also ask the same questions of up to three more targets. Under **Compare with other
targets**, pick them and choose the **Baseline**; Run lists every target and marks the baseline before you start. The
list offers:

- Lab agents that have the same test set, for the Standard checks;
- with a saved suite, the other runnable versions of the chosen Foundry agent and the latest version of every other
  agent in the connected project.

Agents built on different templates asked different Standard checks, so the Lab refuses to start them together; save a
suite to compare them.

- The cost estimate, the cost cap and the daily-budget check cover every target together before anything is sent.
  Each target may spend only what the cap has left after the targets before it.
- The targets run one after another. Each is an ordinary Benchmark run, saved like any other, so it shows in Results,
  Compare and Trends on its own. A comparison record lists the runs and the baseline chosen at start.
- The whole comparison is your one active run. **Stop the comparison** stops the target that is running and starts no
  more. A target that can't run (busy, unpriced or unavailable) is skipped and the rest continue.
- When it's done, **Open in Compare** opens the targets that finished, with the chosen baseline preselected. Compare
  needs at least two of them.

## Imported questions and saved suites

In **Configure**, choose **Your own questions**, then **Import CSV or JSONL** to upload or paste a file. Nothing is
stored until you save it.

- **CSV**: a header row with a `question` column and, optionally, `expected_point` and `metadata.<name>` columns.
  `expected_point` is **Words the answer must contain**: enter one literal phrase, such as `30 days`, or leave it
  blank to check only for a reply. Write words a good answer would contain, not a description of one: “Offers a
  refund and asks for a photo” fails every good answer that doesn't say exactly that. The preview flags entries
  that look like descriptions, and so does the notice after saving, but it doesn't block them. Other column names can be mapped in the import form. Save always uses the mapping
  that produced the preview on screen; changing a column hides the preview until you preview again. A row with more or fewer fields
  than the header is refused, not repaired, so put a field that contains a comma in double quotes. UTF-8, with or
  without a byte-order mark.
- **JSONL**: one portable case per line, `{"inputs": {"question": "..."}, "outputs": {"expected_point": "..."},
"metadata": {"name": "text"}}`. `outputs` and `metadata` are optional.
- **Limits**: up to 50 questions and 768 KB per file; a question or expected point up to 1000 characters; up to 8
  metadata values of 200 characters each. Repeated questions, control characters, empty questions and metadata keys
  that differ only by letter case, within a row or between rows, are refused. The byte limit is set above the
  largest suite the other limits allow in either format, so any suite the Lab exports imports again.

The preview shows **Answer contains** with the exact phrase or **Answer present** for each question. It warns if a
phrase looks like a description, without blocking import or changing how saved suites are scored. Import errors list
problems by line number without quoting the file. No question, match phrase, or file text is written to the Lab's logs.

Up to 5 single-line questions can go straight into the typed-question form without saving. To keep a file, or to
run more than 5 questions, name it and choose **Save as suite**:

- Saving is off until a Lab admin sets `WORKBENCH_BENCHMARK_SUITES_ENABLED=true` (Terraform:
  `benchmark_suites_enabled`). A suite is customer test data, so turn this on only with approval to store it.
- Saving needs Microsoft Entra sign-in (`WORKBENCH_ENTRA_AUTH_ENABLED=true`; Terraform `entra_auth_enabled` on a
  full, not `bootstrap_only`, deployment). The Lab won't start with saving on and sign-in off, and every route that
  reads or writes saved suites refuses a request without a signed-in person, so a suite is never stored or read as
  the shared anonymous caller. Importing and previewing work without sign-in because they store nothing.
- Saved suites belong to the Lab, like its saved runs, and use the Lab's existing access roles. Everyone signed in
  to the Lab can list, use, open and export them. Only the person who created a suite can add a version or delete it; others can save their own copy under another name. The store records the creator only as a hash of their
  sign-in ID.
- In Azure, suites live in the existing private Cosmos DB evaluation container, in one Lab partition, and need
  `lab_evaluation_durable_storage_enabled`. Locally they are files under `WORKBENCH_LAB_EVALUATION_RUNS_DIR`. No new
  resource, public endpoint or outside service is used.
- Each version expires after `benchmark_suite_ttl_days` (default 30). A Lab keeps up to 50 suites and 10 versions
  of each.
- A suite's ID comes from its name, ignoring letter case. Saving the same name with different questions adds a
  version.
- Each save checks the creator and takes the next version number in one step: a lock on the local files, and in
  Cosmos DB a conditional write (ETag) on the suite's counter record, retried if someone else wrote it first. So when
  two people save a new name at the same moment, one becomes its creator and the other is refused with
  `403 suite_not_yours`, and version numbers never go back or repeat for a name, even after the suite is deleted or
  expires. The counter record holds only the suite ID, the last version number, the creator's hash and when the
  creator's newest version expires (no name or questions). It never expires itself and sits in its own Cosmos DB
  partition, read by ID, so listing suites never reads it. Deleting a suite, or its last version expiring, frees the
  name for anyone and starts a new ownership generation on the counter. A version is written only if the counter
  still has the owner and generation it was reserved under (checked under the same lock locally, and before and after
  the write in Cosmos DB, removing it on a mismatch), so a save delayed past a delete fails with `409 suite_changed`
  and leaves nothing behind. The delete also removes any older-generation version that landed while it ran. Every read
  (list, open, export and run) checks each suite's counter and serves only versions whose owner and generation match
  it, so a version left behind by a failed removal is never shown or run. A run also sends the fingerprint of the version it chose and is refused with `409 suite_changed` if the
  saved version has different questions. Each version has a content fingerprint, a hash
  of its questions, expected points and metadata. Saving identical questions again keeps the existing version.
- **Use** picks a suite for the check. The run asks the saved version by reference, which can be up to 50
  questions, still limited by the cost cap and the daily budget. Its report names the version as
  `dataset.id = <suite id>-v<version>` with `dataset.fingerprint`, so runs of the same suite version can be
  compared: Trends groups runs of a saved suite by that versioned ID, while unsaved custom questions stay one run
  each. The report and run metadata hold the suite ID, version and fingerprint, never its name or questions.
- **Export** downloads a version as JSONL or CSV. Importing that file again gives the same fingerprint. So that a
  spreadsheet app shows text instead of running a formula, CSV export puts a single quote (`'`) in front of any cell
  that starts with `=`, `+`, `-`, `@`, a tab or a carriage return (after any quotes already there). CSV import
  removes exactly that one quote, so the round trip is lossless and the exported file stays within the import
  limit; a hand-made CSV cell such as `'=total` imports as
  `=total`. JSONL is written unchanged. See [Open standards](open-standards.md#export-and-import-datasets) for using the
  file with other tools.

The shared parser is `workbench/benchmark_core/suites.py`. It uses the same CSV rules as the command-line Quick
Check's `--questions-file`, which can switch to it later.

## Drafted questions with approval

With `WORKBENCH_BENCHMARK_DRAFTING_ENABLED=true` (Terraform: `benchmark_drafting_enabled`), **Write your questions** offers **Draft questions with AI**. The
Lab's model proposes three to eight questions from the agent's instructions and tools, each with a category and a
reason, and a person decides on every one. Drafting is off by default and the button doesn't appear until it's on.
It needs saved suites, Lab runs and Entra sign-in, because the only thing it keeps is a suite a person approves.

- **What the model reads.** For a library agent, its template's instructions and tool names. For another Lab agent,
  its published role (label, description and guidance). For a Foundry prompt agent, the Lab fills in the
  instructions of the pinned version, which the person can edit. It reads them only while drafting is on and for a signed-in person. The Lab
  can't read an imported or hosted agent's instructions, so the person pastes them (10 to 4,000 characters). They go to the model for that one draft and
  are not saved. The drafter reuses the case writer from `workbench/draft_cases.py` and its reply checks, so a
  drafted question covers the same categories as the design loop's tests: answerable, missing detail, conflicting
  sources, hidden instruction and decision for a person.
- **Before anything is sent.** The page shows the likely and the most it could cost for its one model call, and
  the person has to tick **I understand drafting is a billable model call**. The call carries a fixed
  `max_output_tokens` (4,000), and its input is bounded by the UTF-8 size of the request actually sent, since a
  token is never shorter than one byte. From those two bounds and the dearest model the deployment could route to,
  the Lab works out the draft's worst case and reserves it, atomically, against the person's **daily drafting
  allowance** (`lab_evaluation_cap_usd` per signed-in person per UTC day). Drafts in flight hold their worst case,
  so concurrent drafts can't overspend together. The Lab refuses without calling the model if the reservation
  doesn't fit or the model has no list price. A draft also uses one turn of the caller's daily budget and the
  Lab's model budget; a busy model gives the turn back and releases the reservation.
- **Review.** Each proposal can be approved, edited (question and **Words the answer must contain**) or rejected. A
  drafted phrase is still an exact, case-insensitive **Answer contains** check, not a check of meaning or
  correctness. Proposals that don't fit a suite's limits, have fields of the wrong type, or expect a specific fact
  (a value with a digit) that appears in neither the agent's instructions nor the question are left out and
  counted. The fact rule reuses `is_test_fact` from `workbench/draft_revision.py`. If fewer than three proposals
  remain, the draft is reported as unusable, with its cost. The drafter is told to propose short literal words (one
  to five) that any good answer would contain, such as `30 days` or a ticket id, never a description of the answer,
  and to say in each reason why a good answer contains them. A proposed phrase that opens with a verb describing the
  answer is not used; that question keeps no words to find, and the person can add some while editing. Other
  phrases the warning flags are kept for the person to judge. A draft may include questions with no checks at all,
  which save with no words to find, so a reply without literal words doesn't waste the call.
- **Save.** Only approved questions are saved, as a new suite version with metadata `category` and
  `source: ai-draft`. Unreviewed and rejected ones are dropped. Nothing runs until the person continues to **Run**
  and starts it.
- **Spend.** When the call ends, the Lab settles the reservation to the measured cost and shows it as its own
  **Question drafting** line, with what the person has used of today's allowance. This includes replies that were
  unusable. If the call was sent but its cost is unknown, including a timeout, the reserved worst case stays
  counted. Drafting spend is kept by the Lab, not the browser, so a reload, another tab or a later run can't drop
  or double it, and runs keep their own cap. The ledger holds amounts only, per replica and in memory, like the
  daily turn limits; it resets at the UTC day and on restart.
- **Nothing else is kept.** Proposals, pasted instructions, prompts and replies stay in the browser tab and the
  request. Logs carry counts, categories and error codes only.

The live check needs approval because it makes billable calls; see the plan in
[#912](https://github.com/michael-rechani/foundry-agent-accelerator/issues/912).
The Lab and the experiment CLI share one engine core, `workbench/benchmark_core/` ([#899](https://github.com/michael-rechani/foundry-agent-accelerator/issues/899)).
It holds the only copy of the library cases and the price table (`benchmark_core/data/`), the failure
taxonomy, pricing, the run loop and the result builder, and it ships in the Lab image. The same answers therefore
give the same pass rate, counts, timing, tokens and cost in a Lab report and in a CLI report; a golden test checks
this.

Both engines run their questions through one loop, `benchmark_core/runner.py`. It asks each case once per repeat in
order and skips attempts that already finished, so a CLI checkpoint can resume. It retries a busy model and
classifies every failure the same way. Each target plugs in as an `ask(case, repeat)` adapter:

- Lab: its chat runtime, Foundry Quick Check, customer endpoints, and imported blueprints run on their
  instructions only.
- CLI: library templates, its own agent folders, deployed agents, and Auto-Route.

What differs is each caller's `Policy`. The Lab's covers the run cap, the daily budget, a target that stops
answering, and hosted-version checks. The CLI's covers checkpoints, spend against `--max-cost-usd`, transcripts and
judge batches.
Quick Check's rules live in `benchmark_core/quick_check.py` and are used by the Lab and by `experiments.py quick`.

## API

For a qualifying saved Quick Check, `GET /api/evaluate/runs/{runId}` also
returns `chatCandidate: {id, label, canAutoRoute}`. This is a display hint,
not authorization. Use the returned ID with the existing operator-only
`PUT /api/agent-availability/{id}` route. It requires `X-Workbench-Request: 1`
and, where configured, the operator key in `X-Workbench-Creation-Key`, never
in the body. Example bodies:

| Change | JSON |
| --- | --- |
| Add the version for direct Chat | `{"enabled":true,"run_id":"lab-run-20261106123000-abcdef","include_in_auto_route":false}` |
| Include an enabled link in Auto-Route, or remove it with `false` | `{"enabled":true,"include_in_auto_route":true}` |
| Disable a link and clear routing consent | `{"enabled":false}` |
| Re-enable an existing link for direct Chat | `{"enabled":true}` |

Setting `include_in_auto_route` to `true` during Add also opts in. The
server derives the target from the saved run, not a submitted name or version.
Success returns `agent_availability` (including `linked_agents`) and
`auto_route`. On this availability route, `403` means authorization is
required. For `409`, run a fresh check (`quick_check_required`), verify the
pin (`foundry_version_unavailable`), leave routing off (`not_a_specialist`)
or refresh the catalog (`availability_conflict`) before trying again.

### Evaluation routes

All routes need the `X-Workbench-Request: 1` header. Errors look like `{"error": {"code", "message"}, "request_id"}`.

| Route                                                                            | Result                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| -------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /api/evaluate/status`                                                       | `{enabled, paused, perRunCapUsd, budget: {remainingTurns?}, reason?, foundryProject?, keepText?}`. `foundryProject` is the connected project's name in the private Lab. `keepText` is `{ttlHours, signedIn}` only when the Lab lets people keep text.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `GET /api/evaluate/agents`                                                       | `[{id, label, kind: "library" \| "own", testSetIds}]`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `GET /api/evaluate/agents?source=foundry`                                        | `[{name, kind, latestVersion}]` for the connected project.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `GET /api/evaluate/agents?source=foundry&agent=<name>`                           | `[{version, kind, model, runnable, blocker, evidence}]` for the selected agent. With question drafting on and a signed-in Entra person, a prompt version also has `instructions`, for the drafting panel only; anyone else gets the metadata only and the Lab doesn't read them. `blocker` is `{reason, next}` or `null`; `evidence` is `[{id, label, status, detail, next}]` with `status` `available`, `estimated`, `unavailable` or `notApplicable`, and is empty when `runnable` is false. Both discovery reads can return `foundry_permission_missing`, `foundry_identity_unavailable`, `foundry_network_unreachable` or `foundry_discovery_unavailable`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `GET /api/evaluate/test-sets?agent=<id>`                                         | `[{id, label, description, caseCount, estimate}]`. `estimate` is `{calls, callsAtMost, usdLikely, usdAtMost}`; dollars are `null` when the model has no list price. `likelyFromRuns` is how many of the target's recent runs set `usdLikely` from measured cost, and is absent when it uses typical call sizes; `usdAtMost` never uses them. `custom` also has `maxQuestions`, `maxQuestionCharacters` and `perQuestion`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `POST /api/evaluate/runs`                                                        | Body `{agent, testSetId, customQuestions?, agentSource?, suite?, keepText?, repeats?, benchmark?}`. `repeats` (1 to 5) asks each question that many times; more than 1 needs a Foundry Quick Check or a Benchmark. `benchmark: true` runs a [Benchmark](#benchmark-runs); it needs `testSetId: "standard"` or a `suite` and `repeats` of at least 3, and returns `400 invalid` otherwise. `keepText: true` keeps the run's text for its signed-in owner; see [Keep question and answer text](#keep-question-and-answer-text). Custom questions may be strings or `{question, expectedPoint?}` objects. `suite` is `{id, version, fingerprint}` of a saved suite in this Lab and replaces `customQuestions` for `custom`; a missing suite returns `404 suite_not_found`, a version whose fingerprint differs returns `409 suite_changed`, and a request without a signed-in person returns `403 entra_signin_required`. For `agent: "imported-blueprint"`, `agentSource` must contain `{name, instructions}`; it is not accepted for other agents. `202 {runId}`, or `400 invalid`, `409 not_enabled`, `409 paused`, `409 no_list_price`, `409 busy`, `429 over_budget`. Foundry targets can also return `404 foundry_agent_missing`, `409 foundry_version_unsupported` or `409 foundry_version_unrouted`. |
| `GET /api/evaluate/runs/{runId}`                                                 | Returns the run, `progress: {done, total}`, and (for new runs) `inFlight` and `cases: [{index, outcome, latencyMs, inputTokens, outputTokens, estimatedCostUsd, failureClass}]`. `state` is `queued`, `running`, `done`, `stopped`, `failed`, or `interrupted`. An interrupted run has `stopReason: "interrupted"` and no report. `spentUsd` is the list-price estimate for calls with usable token counts and pricing, or `null` if none could be priced. `unknownCostQuestions` counts questions with no known cost; `unknownCostEstimateUsd` is what they count toward `capUsd`: each one's most from its reported tokens, or the worst-case estimate when it reported none. `suite` is `{suiteId, version, fingerprint}` when the run asked a saved suite. `repeats` is how many times each question is asked, and `benchmark: true` marks a Benchmark; `progress.total` counts every answer.                                                                                                                                                                                                                                                                                                                                                                                                         |
| `POST /api/evaluate/runs/{runId}/stop`                                           | `{state}`. Only the caller who started an active run can stop it. A response can still be `running` while the worker is canceling; keep polling to see its final state. The report covers the completed attempts.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `GET /api/evaluate/runs/{runId}/text`                                            | The owner's kept text, `{runId, expiresAt, cases: [{index, caseId, question, answer}]}`, with `Cache-Control: no-store`. `403 entra_signin_required` without sign-in; `404 not_found` for anyone else, after expiry, after deletion, or when no text was kept.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `DELETE /api/evaluate/runs/{runId}/text`                                         | `{deleted: true}`, or `403 entra_signin_required` / `404 not_found` as above.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `GET /api/evaluate/runs`                                                         | `[{runId, agent, label, state, finishedAt, headline}]`, newest first.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `POST /api/evaluate/comparisons`                                                 | Body `{targets, testSetId, repeats, baseline, suite?}`: 2 to 4 distinct targets, a Benchmark test set (`standard` or a `suite`), `repeats` of at least 3, and a `baseline` that is one of the targets. Runs a [comparison of several targets](#compare-several-targets-in-one-run). `202 {comparisonId}`, or the same refusals as `POST /api/evaluate/runs`; the cost cap and the daily budget apply to all targets together, and targets made from different templates return `400 invalid`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `GET /api/evaluate/comparisons/{comparisonId}`                                   | `{comparisonId, state, baseline, testSetId, testSetLabel, repeats, capUsd, spentUsd, stopReason?, message?, error?, targets: [{agent, label, runId, state}]}`. `runId` is `null` for a target that has not started. Each run it started is also an ordinary run, with `comparisonId` in its detail.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `POST /api/evaluate/comparisons/{comparisonId}/stop`                             | `{state}`. Only the caller who started it can stop it. Stops the running target and starts no more.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `GET /api/benchmark-suites`                                                      | `{enabled, ttlDays, limits: {maxCases, maxCharacters, maxBytes, maxSuites}, suites}`. `suites` lists the Lab's newest version of each suite as `{id, name, version, fingerprint, caseCount, expectedPointCount, createdAt, expiresAt, versions, canChange}`, and is empty when saving is off. `canChange` is true when the caller may add a version or delete it. When question drafting is configured, `drafting` gives its status: `{enabled, configured, allowanceUsd, maxProposals, maxInstructionCharacters}`, plus `estimate: {calls, usdLikely, usdAtMost, maxOutputTokens}` and the caller's `todayUsd` when it's on, or `reason` when it isn't. Reading it sends nothing to a model. With saving on, every route below except preview returns `403 entra_signin_required` without a signed-in person.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `POST /api/benchmark-suites/preview`                                             | Body `{text, format?: "csv" \| "jsonl", filename?, columns?: {question, expected_point?}}`. Stores nothing. `{format, fingerprint, caseCount, cases, columns, ignoredColumns}`, or `400 invalid_suite` with `problems: [{line, message}]`, `columns` and `needsMapping`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `POST /api/benchmark-suites`                                                     | Body `{name, text, format?, filename?, columns?}`. `201 {suite, created: true}` for a new version, `200 {suite, created: false}` when the newest version already has these questions, or `400 invalid_suite`, `403 suite_not_yours` (a new version of someone else's suite), `409 not_enabled`, `409 too_many_suites`, `409 suite_changed`, `503 suites_unavailable`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `GET /api/benchmark-suites/{id}?version=<n>`                                     | The suite version with its `cases`, or `404 not_found`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `GET /api/benchmark-suites/{id}/export?format=jsonl\|csv&version=<n>`            | The version as a file download, with its `X-Suite-Fingerprint` header. CSV cells that could start a formula get a leading `'`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `DELETE /api/benchmark-suites/{id}`                                              | `204`. Deletes every version of the suite, or `403 suite_not_yours` unless the caller created it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `POST /api/agent-test-cases?for=benchmark`                                       | Question drafting; no route of its own. Body `{agent, confirmCost: true, instructions?}`; `instructions` only for an imported or Foundry agent. One model call. `{proposals: [{id, category, question, expectedPoint, reason}], dropped, spend: {usd, countedUsd, todayUsd, allowanceUsd}}`. Refusals before any call: `400 invalid`, `403 entra_signin_required`, `409 not_enabled`, `409 no_list_price`, `429 over_budget` (with `todayUsd`), `429 daily_budget`. A failed call that was billed includes `spend` in its error.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `GET /api/evaluate/trends?agent=<id>&days=<1-365>&include_partial=<true\|false>` | `{source, asOf, agents, points}`. See [Trends](#trends).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |

`GET /api/config` also reports `lab_evaluations: {enabled, cap_usd}`.

## On the Evaluate page

`GET /api/experiments` and `GET /api/experiments/{id}` now include a Lab run beside the committed reports, with
`origin: "lab"`; committed reports have `origin: "reference"`, and command-line Quick Check reports in an operator's
folder have `origin: "cli"`. Committed reports are never changed, and a committed id
always wins over a Lab run with the same id. A Lab report names itself as a run made in this Lab, has the single
configuration `this-agent` (or `foundry-quick-check`), and has no comparisons. For Foundry test sets and starts,
the `agent` identifier is `foundry:<name>@<version>` and only `custom` is accepted.

A finished run opens as the same agent scorecard the Evaluate page uses: a header with a plain verdict statement,
three tiles (automated-check pass rate, reply time and estimated cost), the cases that did not pass, results by kind
of test, and a closed **Method and limits** panel. The pass rate describes only the checks on this run's cases, not
overall answer quality or suitability for production. A case the platform content filter blocked is labeled
**Blocked**, not failed.

### What happened to each question

Every question asked gets exactly one outcome, from one shared list
([`workbench/scoring_contract.py`](../workbench/scoring_contract.py)) that Lab runs and offline experiment reports
both use. Each report result carries `outcome_counts` with all seven names, and each case that did not pass carries
its `outcome`.

| Outcome                  | Meaning                                                                       | In a standard run's pass rate?                  |
| ------------------------ | ----------------------------------------------------------------------------- | ----------------------------------------------- |
| `passed`                 | The answer passed its checks.                                                 | Yes, as passed.                                 |
| `failed_check`           | The agent answered and the answer did not pass a check.                       | Yes, as not passed.                             |
| `blocked_content_filter` | The platform content filter blocked the request or reply.                     | Yes, as not passed. It is not an agent failure. |
| `unanswered`             | The agent finished with no answer text, or with an answer too large to check. | Yes, as not passed.                             |
| `error_timeout`          | The question timed out.                                                       | No.                                             |
| `error_incomplete`       | The reply did not complete (its status was not `completed`).                  | No.                                             |
| `error_unreachable`      | The agent could not be reached.                                               | No.                                             |

The three `error_*` outcomes are infrastructure errors, not the agent's answer, so the pass rate leaves them out and
the report notes how many there were. Quick Check checks only answers that came back, so it also leaves out blocked
and unanswered questions. The run list headline reads `X of Y passed · N questions`, where Y is the questions in the
pass rate. When some questions errored, it adds `K not answered (errors)`. When a run stopped early, it reads
`A of P questions asked`.

Leaving errors out must not hide an unreliable agent. A run is **inconclusive** when more than 10% of its questions
errored, or when any errored and fewer than 5 answers are left to score (`MAX_ERROR_SHARE` and `MIN_SCORED` in
`scoring_contract.py`). Its report opens the limits with that, its headline ends in `inconclusive`, the quality tile
says `Inconclusive: K of N not answered (errors)`, and the sample badge says `inconclusive`. Any errors at all are
named on the quality tile. The sample badge counts the scored answers, not every question asked. Both report checkers
refuse a report whose pass rate isn't passed / scored from its `outcome_counts`.

Above the cases that did not pass, a stacked bar shows passed, did not pass, blocked and no answer (error, not
scored), and a strip shows the typical
and slow reply time of the run.

The **Reliability** panel sits under the tiles, so a fast, cheap agent can't hide one that often fails:

- **Errors**: questions that timed out, were cut short or couldn't reach the agent, out of every question asked.
  Content-filter blocks aren't errors. Questions a run stopped before asking aren't counted.
- **Timeouts**: the share of errors where no reply came back in time.
- **Retried**: questions the agent's service had to be asked again (a 429 or a service error, then a successful
  or failed retry). The Lab pacing itself to stay under its own model budget isn't a retry. Quick Check, in the Lab
  and the CLI, retries a busy service (HTTP 429) up to 3 times for an agent without tools. It waits the service's
  `Retry-After` hint (seconds or an HTTP date), kept between 1 and 20 seconds, or 5 seconds when there's none. A
  tool-using or hosted agent may have made billed calls before the 429, so it isn't asked again and the run stops as
  busy. Retries sent for the question a run stopped on are in the retry total, listed as `retries_before_stop`, but
  that question has no attempt, so it's in no rate or pass rate. Stopping a run while it waits to retry charges no
  worst-case cost, because nothing is in flight.
- **First words**: typical time to first token (TTFT), measured only on streamed replies. A reply that wasn't
  streamed is **not measured**, never 0. Prompt-agent Quick Checks stream. Hosted versions don't stream yet,
  so they show reply time only, until a live check confirms that a streamed reply still names its pinned session
  ([#949](https://github.com/michael-rechani/foundry-agent-accelerator/issues/949)). `experiments.py run` times
  each conversation's first model call.
- **Same result every repeat**: the share of questions with the same outcome on every repeat. It needs two or more
  repeats, so a Quick Check that asks each question once shows not measured. Choose **Ask each question** 2 or
  more times (or `--repeats` from the command line) to measure it.
- **Cost per passed question**: the list-price cost of every answer divided by the answers that passed. It's not
  measured when any answer has no price or none passed.

Older reports have no reliability block, and the panel stays hidden for them.
In **Results**, the **Failure heatmap** lines up cases by repeat and, when present,
by setup. Use the category and outcome filters to spot patterns, or use the arrow
keys to move between cells and Enter to open case details. Category rollups count
recorded outcomes. Request errors are excluded from scored counts; Quick Check
also excludes unanswered and content-filtered attempts. A cell without enough
case-level evidence is marked **Not checked / not recorded**, never passed by
assumption from aggregate totals.

The drawer shows the recorded outcome, failure reason, and available case
measurements. A request error is named by its recorded kind (timed out,
incomplete reply, or agent unreachable). Reports don't record whether the agent,
the evaluator, or the infrastructure caused it, so the drawer says so instead of
guessing.

New Lab reports also record each kind of check an answer was given, such as
**Answer contains the words to find** or **Avoids prohibited text**, with passed or
did not pass. Only fixed check names are kept, never the expected text or what
the answer said. For Lab agents, the drawer shows the tool calls the Lab saw;
for Foundry agents, whose tools run out of sight, it shows **Not measured**.

The drawer shows question and answer text only to the person who ran the check,
and only if they chose to [keep it](#keep-question-and-answer-text). Otherwise
Lab runs don't store it, and reference text can appear only if the report
itself includes recorded library evidence.

Each case that did not pass has a **View trace** button that opens the step-by-step
trace. New Lab reports keep reply time, input and output token counts, and estimated list-price cost for each
attempted case, including passes. Missing measurements stay unknown, not zero. Cost is labeled **Estimated cost** on
the scorecard and in Trends: it is token counts times list prices, not a bill. A reply that reports no cached-token
count has no cost, because cached input has its own price. Like any unknown cost, it counts toward the run's cap at
its ceiling (all input priced as uncached), and the run goes on. When a report has no matching
case record, the trace labels the run median time and average tokens and cost instead. Blocked cases show no
answer measurements. The trace does not show the question or the answer.

### Share a report

Every scorecard, including the **Results from your run** view of a Quick Check, has a **Share this report** bar. It makes
the files in the browser; nothing is sent to the Lab server or anywhere else.

- **Print or save as PDF** opens the browser's print dialog with a light, print-ready copy of the report. Choose
  **Save as PDF** there for a PDF.
- **HTML** downloads the same copy as one standalone file, with its styles inside.
- **Markdown** and **JSON** download the same content. The JSON has `schema`
  `foundry-agent-lab/benchmark-report-export` and `schema_version` 1.

Each export names the target (agent, version and model), run date, evidence class, method and limits, the pass rate
with its denominator, the outcome counts, reply time p50 and p95, cost, and the reliability rows (errors, timeouts,
retries, first words, repeat agreement and cost per passed question, each **Not measured** when the report lacks it). Every measure is labeled **Measured**,
**Estimate** (cost is always an estimate) or **Unavailable**; copied or illustrative numbers are **Not assessed**. The
numbers come from the same functions the scorecard uses
([`report-export.ts`](../workbench/frontend/src/evaluate-report/report-export.ts)), so the export and the page agree.
A Quick Check export says **Quick Check — indicative** and is never a release decision.

Exports are redacted by default. Agent, model, setup, test set, tool and person names are hidden. Custom kinds of test
and case IDs are replaced with numbers. Links, email addresses, GUIDs, Azure resource names or endpoints, and price
file paths are hidden. The report's own notes and limits are free text that can name a customer or a person, so a
redacted copy leaves them out, says how many it left out, and lists the Lab's standard limits instead.
**Include names and identifiers** turns names, notes and limits back on. Question and answer text, and the reason text
written for each case, are never exported, because a reason can quote an expected answer.

A case that errored (a timeout, an incomplete reply or an unreachable agent) is listed apart from the cases that did not
pass, as **Not scored**, in the report and in every export. Redaction also covers short names used for a model,
setup or run, and version labels other than a plain number.

## Compare

### Track a baseline

In **Benchmarks → Compare**, pick a saved run and select **Pin … as baseline**
under **Track regressions**. A pin replaces the previous pin for that agent,
test-set ID, and fingerprint. Pins store only saved run IDs in this browser;
they are not shared across browsers or devices. Use **Unpin baseline** to remove one.

When you open Compare, each pin checks the newest later saved, complete run for the same
agent and test-set fingerprint. If only a changed fingerprint is available,
Compare explains why it cannot judge the run. Quick Checks and other
incomparable runs follow the same restrictions as manual Compare. **Improvement**
means the rules found no regression and the paired pass-rate interval is
entirely above zero. **Within limits** does not imply improvement.

Tracking reads existing reports. It does not start runs, schedule evaluations,
or store prompts or responses. For offline CI, use the
[`experiments.py regression` gate](experiments.md).

### Compare selected runs

**Benchmarks → Compare** puts 2 to 4 saved runs side by side so you can decide whether to switch. Pick the runs,
choose a baseline (the oldest picked run by default), and the Lab judges every other run against it with the same
verdict rules Results serves ([`workbench/verdict_rules.py`](../workbench/verdict_rules.py)). Once a comparison is
open, its verdict comes first, and **Change runs** opens the run picker again.

Runs are compared only when they asked the same questions and used the same
kind of evidence. The picker groups runs by test set, fingerprint, run mode,
and evidence type. It only lets you add runs from the selected group. From
Benchmarks Overview, **Compare latest result** opens the latest finished run
against another completed run in the same group when one is available. The
server still refuses runs that differ in these settings or were scored differently. A
refused comparison says why (for example, different test sets, or different versions of the same saved suite
`suite-<id>-v<N>`) and shows no verdict. These runs can never be compared, and the picker lists them with the reason:

- Custom questions: the Lab doesn't store them, so it can't prove two runs asked the same ones. Save them as a
  suite and run a [Benchmark](#benchmark-runs).
- Reports that already compare several setups: open them on Results.
- Quick Check runs: their check rate leaves out blocked and unanswered questions. Run the same suite as a
  Benchmark instead.
- Reports whose numbers weren't measured from individual answers.

A comparison opens in **Summary**, with two more views of the same runs, **Table** and **Side by side**. Compared
with more than one run, the baseline is shown against one of them at a time: pick it above the views.

**Summary** shows:

- **The conclusion.** The verdict and what it does and doesn't prove, followed by answers passed (or attacks resisted
  in safety runs), typical reply time, estimated cost, and the number of tests that got worse. **Review worse tests**
  opens the filtered Table when such tests were recorded. **Open Improve** opens on the same run. If another run
  in the comparison regressed, a separate line names it. The summary also explains sample size, runs that stopped
  early, what cost includes, request errors, and evidence strength.
- **Results by run.** The pass rate with its 95% Wilson interval (request errors are left out, as on the scorecard),
  reply time p50 and p95, estimated cost per 100 conversations, and estimated cost per passed task. Cost per passed
  task is the one the report recorded; for reports saved before it was recorded, it's rebuilt as the cost of the
  answered conversations divided by the ones that passed. The bars in a column share one scale that starts at zero.
- **What changed, test by test.** How many tests are worse, better, unchanged, and unclear or mixed, and how many
  tests each run missed for each check. A test is worse or better only when every scored attempt passed on one side
  and none did on the other. It's unclear or mixed when only some repeats passed, a side has nothing but request
  errors, or a repeat wasn't recorded. Every count opens Table with that filter set.
- **Changes against the baseline.** Delta chips for pass rate, reply time and cost, and the verdict: **Within limits**
  (no regression was found, which is not proof that a run is better), **Regression** or **Inconclusive**. The paired
  case-bootstrap interval is shown when the case rows can be paired, and it is widened (Bonferroni) when more than one
  run shares the baseline. A run of one repeat never gets a numeric verdict from the default limits (3 repeats and
  5 cases).
- **Quality, speed and cost.** Pass rate against typical reply time, one shape per run with its interval and cost,
  plus a text list of the same values. A label that would cover another run's mark or line is left to the list.

**Reading cost changes.** Results by run keeps each original estimate and its price source and date. If the price
lists differ or are incomplete, Compare uses recorded model and token usage to reprice both runs on one identified
list when possible. Otherwise it shows **Not compared** and excludes cost from the verdict. Neither path changes
the saved runs. The chart omits costs when the runs don't share a recorded price list, and the test details hide
per-answer costs for pairs without a shared list. Repricing applies to the aggregate, not individual attempts.

**Table** lists every test with both runs' result, missed checks, median reply time and average estimated cost. Filter
by changed result, category, failed check, or the run that missed the test, and sort by time or cost. The active
filters are counted, and **Clear** removes them all. Tests start in name order. Choosing another run drops a filter its
tests don't have. A cost is shown only when every attempt was recorded and every answer has a cost, and missing values
sort last. A report that measured attempts without saying which passed counts one as passed only when its failures or
passes add up to its totals. Otherwise it's not recorded. Reports saved before individual results were recorded name only the tests that didn't pass,
so Table says how many it can't list. The **Failure heatmap** across every run is below the table.

**Columns** above the table shows or hides each run's result, typical reply time and estimated cost. It works from
the keyboard, **Test** and **Change** always stay, and hiding the sorted column goes back to name order. The choice
lasts while the comparison is open and is part of its link.

**Side by side** opens one test for both runs. Question and answer availability
is shown near the test heading, followed by checks, time, cost, tokens and
recorded steps. **Previous test** and **Next test** follow Table's filters and order. When a test ran more than once, pick
the repeat. Each run did its repeats separately, so two attempts with the same number aren't a matched pair. The
question and answer appear only when the person who ran the check [kept them](#keep-question-and-answer-text) (off by default), only for that
person, and until they expire. Otherwise the view says the text isn't available and still shows everything else.

**Copy link**, beside the view tabs, copies a link to what's on screen. In a
private Lab with Entra sign-in, use the copied link rather than the address bar
to share with someone who may need to sign in: the copied link carries the
Compare settings through sign-in and restores the normal address afterward.
The address bar is updated in place, so filtering adds no steps to Back. The
link names the runs, the baseline and compared run, the
view, filters, sort, hidden columns and, in Side by side, the open test and repeat. It holds run ids and test ids,
never question or answer text. A test id containing spaces, or a category written like a sentence, is left out (the Lab
says so when you copy). Opening a
link gives no access: the reader signs in as usual and needs access to every run in it, and kept text still shows only
to the person who ran the check. If a run isn't available, or the test or repeat isn't there, the page says so and
doesn't show another one in its place. Parts of a link the Lab can't use are named above the results. A plain
`#benchmarks/compare` address opens the run picker.

**Share this comparison** is below every view. Every format holds the baseline and every
compared run with its verdict, pass rate, reasons and measures, with the same redaction as a scorecard. A redacted
copy names the runs **Baseline run**, **Compared run 1**, **Compared run 2** and so on, and a hidden case keeps the
same number in every run. The JSON has its own `schema`, `foundry-agent-lab/benchmark-comparison-export`, with
`schema_version` 1 ([`comparison-export.ts`](../workbench/frontend/src/benchmarks/compare/comparison-export.ts)).
Presenter view steps through the comparison with names hidden. It opens on a plain headline with the verdict for each
compared run, and never names a winner. With three or four runs, the later slides show every compared run's numbers
and checks beside the baseline run.

`GET /api/comparisons/runs` returns every saved report the picker can show:
`{runs: [{id, title, label, agent, model, created_at, origin, mode, evidence_class, dataset_id, fingerprint,
case_count, repeats, completion, pass_rate, unavailable}]}`, where `completion` is `complete`, `partial`, or
`unknown`, and `unavailable` is the reason a run can't be compared, or
`null`. `GET /api/comparisons?ids=<a,b[,c,d]>&baseline=<id>` returns
`{status: "matched", baseline, runs, paired, report}`, where `report` is one merged report with a setup per run (the
baseline first) and comparisons recomputed the way Results serves them. The per-candidate `paired` evidence includes
`tracking_verdict` for pinned baselines. An incompatible request returns `{status: "mismatch", baseline, runs,
reasons}`. Both are read-only and call no model. `400 invalid_comparison` means fewer than 2 or more than 4 distinct
runs, or a baseline that isn't one of them; `404 experiment_not_found` means a run isn't saved.

## Trends

`GET /api/evaluate/trends` returns one point per finished run, oldest first, so the Evaluate page can show how pass
rate, reply time and estimated cost move over time. `agent` is optional and `days` defaults to 30 (1 to 365). Runs not
known to be complete (stopped, failed, or of unknown completion) are left out unless `include_partial=true`; the
Evaluate page asks for them so it can list them, but never compares them. Bad values return `400 invalid`.

Each point is `{runId, finishedAt, agent, testSet, origin, cases, passRate, typicalReplyMs, slowReplyMs, costPer100,
blocked, errored, scoring, inconclusive, model, instructionsVersion, datasetFingerprint, scored, passed}`. `errored` counts questions with no answer because of an infrastructure
error, or is `null` when the run doesn't say. `scoring` is `legacy` for a Lab run saved or logged before errors were
counted apart (when they counted as not passed), and `current` otherwise. `inconclusive` marks a run with too many
errors to read its pass rate. Trends never plots an inconclusive pass rate, and never compares a pass rate with
one scored by the other rule: the run's details say `inconclusive` or `scored before errors were counted apart`.
When the latest run is inconclusive, the pass-rate tile reads **Inconclusive** with no change, rather than falling
back to an older run.
`origin` is `lab` for a saved Lab run and `reference` for a committed report. A reference report
whose numbers were not measured (`evidence_class` `transcribed` or `illustrative`, or no class at all) gives no
points. The numbers come from the same readers as the scorecard, so they match it. A value that a run does not have
stays `null`; Trends does not fill it in. `agents` lists every agent with a point in the window, ignoring the `agent`
filter. `source` is `lab`
unless the optional log reader below answered, when it is `telemetry`.

Custom runs each get a separate test set in Trends, including older saved or logged runs. Even identical questions
entered again are not treated as comparable: no question text or question-derived fingerprint is stored.
The **Automatic** test-set filter chooses the newest set with at least three measured, like-for-like runs in
the selected range, origin and setup. If no set qualifies, it shows all test sets. Use **Show all test sets** to
include other sets when Automatic narrows the view. When the charts mix test sets, Trends warns that changes
may reflect different questions. Pass-rate, reply-time and cost comparisons
with the previous period use only results from the same test set.

#### Small samples and like-for-like comparisons

A change from the previous period is only worth reading when the runs measured the same thing and enough of them.
Trends applies these guards:

- **Same setup.** `model`, `variant` (the router mode or profile and the reasoning effort, when the configuration
  sets them), `instructionsVersion` (a short `sha256:` fingerprint of the instructions that answered)
  and `datasetFingerprint` name what a run measured. A run is only compared with earlier runs of the same test set
  **and** the same setup; a part that wasn't recorded counts as unknown, so it never matches a recorded one. The
  **Setup** filter charts one setup at a time, and a note says when the charts mix setups. Each configuration of a
  reference report is its own setup, so a router pinned to one model is never averaged with the default router.
- **Same scoring.** `scoringMode` is `quick_check` or `standard`. A Quick Check leaves blocked and unanswered
  questions out of its rate, so a pass rate is only compared with earlier runs scored the same way: a Quick Check of a
  saved suite is never the baseline of a Benchmark of it. A run that doesn't say its mode isn't compared with one
  that does.
- **At least 3 comparable earlier runs.** With fewer, a tile shows the latest value and says how many comparable
  runs there were, but no change.
- **Uncertainty.** `scored` and `passed` are the answers behind a pass rate. The pass-rate tile gives `k of n answers
passed` and a 95% Wilson interval. A change is colored better or worse only when that interval and the interval
  of the earlier comparable runs together don't overlap; otherwise it stays neutral and says it is within the
  uncertainty of these samples. Without counts, a change always stays neutral.
- **Small sample.** Under 20 scored answers, the tile and the scorecard sample badge say **small sample**, even when
  a report sets no minimum of its own.

A reference report without outcome counts stopped on any error, so all its runs were scored and its passes follow
from the pass rate when that gives a whole number. A legacy Lab run has no counts.

### Optional telemetry events

When Application Insights is already turned on (`APPLICATIONINSIGHTS_CONNECTION_STRING`), each finished Lab run
sends one `evaluate.run.completed` event. It holds only the run id, agent id, test set id, case count, pass rate,
typical and slow reply times, cost per 100 conversations, blocked, errored, scored and passed counts, whether the run
was inconclusive, outcome and finish time, its scoring mode (`quick_check` or `standard`), and its setup: the model, the
instructions fingerprint and the test set fingerprint. It never holds
questions, replies, names, emails or tokens. The same switch also sends a run counter and histograms of reply time,
cost and pass rate (left out for an inconclusive run), plus case, blocked and errored counters, labeled only by agent,
test set (`suite` for any saved suite; the span keeps the exact version), outcome and model. Nothing is sent
when telemetry is off, and no new setting is needed. The metric list and how to send them to an OTLP endpoint are in
[Lab telemetry metrics](lab-telemetry.md).

### Optional log reader

Set `trends_log_analytics_workspace_resource_id` in the Lab tfvars to the full ARM ID of the private Log Analytics
workspace that receives those events. Terraform looks up its workspace GUID for
`WORKBENCH_TRENDS_LOG_ANALYTICS_WORKSPACE_ID` and grants **Log Analytics Reader** to the Lab managed identity on
that workspace only. It adds no workspace or public access. The Lab image includes the query client, but leaves it
off unless the workspace is configured. On a query failure or timeout, Trends uses saved Lab runs and `source`
stays `lab`. Logged and saved runs are merged by `runId`, so a run is never counted twice.

The platform provisions a private query path for its workspace: the Lab runs in the workload VNet linked to
`privatelink.monitor.azure.com`, the workspace is associated with the Azure Monitor Private Link Scope (AMPLS),
and public queries are disabled. Reuse that path for Trends; no new endpoint is needed when those links are in place.
Before enabling, check from the Lab network that `api.loganalytics.io` resolves via AMPLS to a private IP
and that HTTPS can reach it. After enabling, verify the Lab identity can query the workspace and that
Trends shows `source: telemetry`; the network configuration alone does not verify a successful query.
If custom DNS is used, forward the Monitor private zone through a resolver that can see the VNet links.
Keep public queries disabled.

The reader doesn't produce telemetry. The Lab must also have `application_insights_id` set to a private,
workspace-linked Application Insights component that writes to that same workspace. Use the
[observability setup](observability-integration.md) if no suitable component exists. Otherwise, there may be no
completed-run spans to read even when the query works.
