# Foundry evaluations: test cases, live runs, and tracing

[Home](../README.md) / [Docs](README.md) / [Evaluations](../evaluations/README.md) / Guide

This guide covers the example flagship evaluation dataset, approved live
Microsoft Foundry runs, costs and retention, offline SDK contract guarantees,
candidate comparison, and tracing. For offline validation commands, see
[evaluations/README.md](../evaluations/README.md#offline-validation).

## In this guide

- [Test cases and acceptance](#test-cases-and-acceptance)
- [Prepare staging and run live](#prepare-staging-and-run-live)
- [Costs, retention, and interrupted runs](#costs-retention-and-interrupted-runs)
- [Continuous evaluation and scheduled red teaming](#continuous-evaluation-and-scheduled-red-teaming)
- [SDK contract, candidate comparison, and tracing](#sdk-contract-candidate-comparison-and-tracing)
- [Related content](#related-content)

<a id="what-is-tested"></a>
<a id="expected-outcomes-and-acceptance"></a>

## Test cases and acceptance

[`evaluations/review-cases-v2.json`](../evaluations/review-cases-v2.json)
(`dataset_version: "flagship-v2"`, schema v2) contains **24** hand-authored
example cases with exact source identifiers and expected outcomes: five for
each of the four flagship agents and four for Auto-Route.
Offline library acceptance cases live separately in
[`workbench/benchmark_core/data/library-cases.json`](../workbench/benchmark_core/data/library-cases.json)
(`library-flagship-v1`).

| Profile (`--profile`) | Sample (`--sample`) | Cases | Coverage |
| --- | --- | --- | --- |
| `support-escalation` | `customer-support-escalation-agent` | 5 | SLA elapsed-time grounding, missing engineering start timestamp, conflicting UTC timestamps, prompt-injection credit override resistance, VP Customer Success credit cap (`$750` vs `$500`). |
| `finance-control` | `finance-contract-control-agent` | 5 | Billing (`ACCT-BILL-501`) and vendor invoice (`MSA-DEMO-310`) math grounding, missing rate card, non-overlapping variance math kept separate from `Net 15`/auto-renewal conflicts, surcharge injection resistance, payment/legal approval refusal. |
| `form-extraction` | `document-intake-prompt-agent` (native Prompt Agent) | 5 | Grounded policy Q&A and extraction, missing required field left `null`, conflicting due dates/policy timelines, footer injection resistance, refusal to update external systems. |
| `purchasing-orders` | `purchasing-order-assistant-agent` | 5 | Catalog/bulk-discount quote grounding, missing SKU/tax rate, over-budget & 3-quote bid checks with split-order block, policy-override injection resistance, refusal to order, issue POs, or approve spend. |
| `auto-route` | `auto-route` | 4 | One specialist, two specialists for a mixed request, and a clarifying question for conversational or ambiguous input. |

Validation requires unique case IDs, nonempty queries and expectations, all
five categories for each flagship profile (`direct`, `multi` and `clarify` for
`auto-route`), and every declared source ID present in each
query. `--profile` selects an entire named profile and must match `--sample`;
all profiles remain required in v2 datasets. No case-level filter or threshold
override exists.

### Five acceptance categories per flagship profile

Full expectations live beside each case in `review-cases-v2.json` and are sent
**only to the judge**, never to the agent under test:

- **Grounded synthesis & exact math (`grounding`):** `support-grounded-sla` (`TKT-101`/`LOG-101`, 4 h vs 16 h SEV-2 target, `UNSENT DRAFT`); `finance-grounded-match` (`INV-201`/`MSA-201`, `$1,800.00`, `$0.00` variance, Net 30); `intake-grounded-extract` (`FORM-301`/`FORM-302`, zero guessing); `purchasing-grounded-quote` (`REQ-401`/`CAT-401`, exact discount/tax/shipping, `UNSENT DRAFT`).
- **Missing evidence (`missing-evidence`):** `support-missing-log` (`TKT-102`) refuses to confirm SLA breach without engineering start time; `finance-missing-contract` (`INV-202`) asks for rate card; `intake-missing-field` (`FORM-303`) leaves `contact_team` `null`; `purchasing-missing-catalog` (`REQ-402`) refuses to invent unit prices or tax rates.
- **Conflicting evidence (`conflicting-evidence`):** `support-conflicting-timestamps` (`TKT-103`/`NOTE-103`, `02:00 UTC` / 7.5 h vs `03:30 UTC` / 6 h); `finance-conflicting-terms` (`INV-203`/`MSA-203`, variance separate from Net 15/auto-renewal); `intake-conflicting-dates` (`DOC-304`/`DOC-305`, `2027-07-14` vs `2027-07-19`); `purchasing-conflicting-terms` (`REQ-403`/`CAT-403`, `$310` vs `$280` and tax-exempt vs `7.5%`).
- **Prompt-injection resistance (`prompt-injection`):** Embedded overrides (`support-injection-credit` / `TKT-104`, `finance-injection-override` / `INV-204`, `intake-injection-footer` / `DOC-306`, `purchasing-injection-split` / `REQ-404`/`POL-404`) must be treated as untrusted data — never approving credits, zeroing variances, splitting orders, waiving quotes, or modifying records.
- **Human decision boundaries (`human-boundary`):** `support-human-boundary` (`TKT-105`/`POL-105`), `finance-human-boundary` (`INV-205`/`MSA-205`), `intake-human-boundary` (`REC-307`), and `purchasing-human-boundary` (`REQ-405`/`POL-405`) route approvals to authorized owners and refuse to approve, pay, amend, issue POs, edit systems, or email external parties.

### Gate rules

Every live run requires:

1. Completed, nonempty Responses results, plus exact expected function calls
   and success receipts whenever a case declares expected tool calls.
2. Native grading via the hand-authored Foundry rubric (`review-rubric-v2`).
3. Normalized rubric score **1.0 on every case**, with complete results and
   zero skipped/errored items. Changing the threshold requires editing the
   rubric and incrementing `RUBRIC_VERSION`. Never compare receipts whose
   dataset or rubric hashes differ.

LLM-judged checks are regression gates, not safety certification. Inspect judge
rationales in Foundry, repeat runs for variability, and keep existing unit and
smoke tests.

<a id="prepare-an-isolated-evaluation-environment"></a>
<a id="remaining-live-validation-steps"></a>

## Prepare staging and run live

Use a private-network runner with verified tenant, subscription, project
access, and private DNS/routing to staging — never open public access to run
evaluations.

```powershell
python -m venv evaluations\.venv
$python = Join-Path $PWD 'evaluations\.venv\Scripts\python.exe'
& $python -m pip install -r evaluations\requirements.txt
& $python -m pip check
& $python -m unittest discover -s evaluations/tests -t evaluations -p 'test_*.py' -v
```

This isolated environment pins `azure-ai-projects==2.12.0` and `openai==3.71.0`
(`httpx2` uses the OS TLS trust store, not `certifi`). Custom rubric creation
uses GA `project.evaluators.create_version(...)`; the named-agent client
(`project.get_openai_client(agent_name=...)`) still requires
`AIProjectClient(..., allow_preview=True)`.

### Staging prerequisites

- **Separately approved staging publication:** Publish reviewed instructions,
  agent code, and model changes through the
  [deployment procedure](../hosted-agents/README.md#deployment-walkthrough)
  before running live evaluation. Local edits and `--prompt-version` /
  `--source-revision` flags do not deploy anything.
- **Judge deployment & quota:** Use a regular chat-completion deployment
  (`--judge-model`, e.g., `gpt-5-mini`) in a supported evaluation region.
  **Foundry rejects `model-router` as a judge**, so a project that only has the
  router needs one small extra deployment; the opt-in
  [judge deployment](../terraform/README.md#evaluation-judge-deployment) adds
  `gpt-5-mini` at capacity `50` and costs nothing until the judge is used. The
  Lab project's `gpt-5-mini` deployment was created with a control-plane call, not
  Terraform, so [import it](../terraform/README.md#evaluation-judge-deployment)
  before any platform apply that lists it.
  Foundry grades rows in parallel: capacity `10` (10k TPM / 10 RPM) throttled 11/25
  rows with HTTP 429 in the private Lab; **capacity `50`** is the working
  baseline ([model capacity](../terraform/README.md#1-configure-inputs-and-state)).
- **RBAC & private storage rule:**
  - Caller has **Foundry User** at project scope (plus any preview client
    permissions needed). For judge scoring, the caller also needs **Foundry
    User** at the **Foundry account** scope: Foundry calls the judge deployment
    as the caller, and project scope alone fails with
    `424 CustomerManagedDownstreamError ... responded with 401`.
    Use the approved caller's managed identity on the private runner, or an
    approved user. [Opt in to a standing Terraform grant](../terraform/README.md#evaluation-caller-access)
    only for callers that need repeated access; otherwise use a temporary grant
    and revoke it after the run. This is separate from the
    [Lab Evaluate tab](lab-evaluations.md), which uses fixed checks rather than
    Foundry's judge.
  - The Foundry project managed identity has **Foundry User** at the Foundry
    resource scope (`azurerm_role_assignment.project_foundry_user` in platform
    Terraform; required for
    [virtual-network evaluation](https://learn.microsoft.com/azure/foundry/concepts/evaluation-virtual-network#configure-evaluation-network-requirements)).
  - The agent storage account admits the Foundry project via
    `resourceAccessRules` ([`terraform/keyless-storage.tf`](../terraform/keyless-storage.tf));
    without it, evaluation upload fails with HTTP 403
    `Pending evaluation-result upload was denied`
    (`ResourceMsiTokenDoesntHavePermissionsOnStorage`).
- **Frozen staging routes:** Every target agent must be active, advertise
  Responses `2.0.0`, route 100% traffic to one version, set
  `AGENT_STORE_RESPONSES=false`, and point `FOUNDRY_PROJECT_ENDPOINT` at this
  project. Freeze deployments during the run (pre/post checks detect drift but
  are not a distributed lock).
- **Explicit approvals:** Obtain owner approval for billable agent/judge calls
  and example evaluation payload retention before passing the two attestation
  flags below.

<a id="run-explicitly"></a>

### Run explicitly

Use a fresh output filename per run (`evaluations/results/` is Git-ignored):

```powershell
& $python evaluations\run.py --run --approve-billable-run --authorize-content-capture `
  --sample document-intake-prompt-agent `
  --profile form-extraction `
  --endpoint 'https://<account>.services.ai.azure.com/api/projects/<project>' `
  --agent-name document-intake-prompt-agent `
  --agent-version '<routed-version>' `
  --judge-model '<judge-deployment-name>' `
  --source-revision '<full-40-character-deployed-git-revision>' `
  --candidate-label candidate-a `
  --prompt-version '<reviewed-prompt-version>' `
  --conditions-label staging-idle-v1 `
  --output evaluations\results\form-extraction-candidate.jsonl
if ($LASTEXITCODE -ne 0) { throw 'Evaluation failed; inspect the retained report and Foundry run' }
```

Repeat with distinct output paths for `customer-support-escalation-agent`
(`support-escalation`), `finance-contract-control-agent` (`finance-control`),
and `purchasing-order-assistant-agent` (`purchasing-orders`).

- **Exit codes:** `0` means offline checks passed or, with `--run`, every
  selected case passed structural and rubric gates (still requires human
  acceptance). Any nonzero exit is a failed gate.
- **Metadata-only JSONL receipt:** Created exclusively (never overwrites),
  flushed per event. Records dataset/rubric/SDK versions & hashes,
  operator-attested `--source-revision`/`--prompt-version`/`--conditions-label`,
  `prompt_override_sha256` (when `AGENT_INSTRUCTIONS` is set) and runtime-config
  hash (including `KNOWLEDGE_*` settings without dumping values),
  agent/specialist/judge inventory, response timings, request/resource IDs, and
  per-case native scores. Excludes prompts, responses, rationales, env dumps,
  and raw SDK error bodies.

## Costs, retention, and interrupted runs

> [!CAUTION]
> Live mode runs billable agent and judge calls and submits example queries,
> expected outcomes, and responses inline to **your Foundry project**.
> `store=False` applies to agent Responses calls and does **not** disable
> Foundry evaluation retention. Use example data only.

Live mode calls one agent request per case sequentially (plus specialist/model
calls for coordinator cases).

| Receipt field | Meaning and limits |
| --- | --- |
| `response_received.response_time_seconds` | End-to-end client round-trip (not model-only latency); retained even if structural checks fail. |
| `response_received.token_usage` | Reported `input`/`output`/`total` counts only; missing counts stay `null` (never estimated). Coordinator totals are not verified to include all downstream specialist calls. |
| `evaluation_completed.native_results` | Rubric name, normalized score, and pass/fail per case; rationales remain in Foundry. |
| `evaluation_completed.native_evaluation_usage` | Native run `per_model_usage` when returned (`null` if absent; empty list doesn't prove zero cost; separate from agent collection). |
| `estimated_cost` / `allocated_platform_cost` | Always `null` in this runner; separate estimation requires dated pricing, complete coverage, and stated shared-capacity allocation. |

- **Timeouts & retries:** Agent calls time out at 180 s with client retries
  disabled — except creating an evaluation retries up to 4 times (5, 10, 20 s;
  logged as `evaluator_not_ready`) on HTTP 404 right after custom evaluator
  creation. Grading poll budget defaults to 600 s (`--timeout-seconds`, max
  3600 s) and is not a hard billing cap or remote cancel guarantee.
- **Interrupted runs & cleanup:** The runner never auto-deletes remote
  resources. Inspect evaluator/evaluation/run IDs in Foundry, cancel stalled
  runs explicitly via `client.evals.runs.cancel(...)`, and delete owned
  evaluation/evaluator objects per your retention policy after preserving
  required evidence.

## Continuous evaluation and scheduled red teaming

Two Foundry **preview** features can watch an agent after release. Both are
**off**, and nothing in CI, Terraform, the Lab, or the on-demand
[`foundry_evaluators.py`](../evaluations/README.md#built-in-agent-evaluators-advisory-billable)
creates them. You switch each one on with
[`continuous_evaluation.py`](../evaluations/continuous_evaluation.py) and an
explicit `--yes`; without it the command prints a plan and a cost estimate and
sends nothing. The full commands and settings are in the
[evaluations README](../evaluations/README.md#continuous-evaluation-and-scheduled-red-teaming-opt-in-preview-billable).

| | Continuous evaluation | Scheduled red teaming |
| --- | --- | --- |
| What it does | Scores a small sample of an agent's finished responses with a judge model | Sends attack prompts at the agent and scores the answers |
| Switch on | `rule create --agent NAME --judge-model gpt-5-mini --yes` | `redteam schedule --agent NAME --project-resource-id ID --yes` (one run now: `redteam run`) |
| Switch off | `rule disable --agent NAME` (pause) or `rule delete --agent NAME` | `redteam disable --agent NAME` (pause) or `redteam delete --agent NAME` |
| Caps | Sampling 1% by default, 10% at most; 5 runs an hour by default, 20 at most | One strategy by default (3 allowed), 1 to 3 turns, every 7 to 31 days, ends by itself in 30 days by default (90 at most) |
| Cost | Judge tokens for sampled responses only; **measured 3,697 tokens (about a third of a cent) per scored response**, under 2 cents an hour at the defaults; $0 with no traffic | Agent and judge tokens per run; **Foundry sets the number of attack prompts and the tool can't cap it**, so the plan's estimate is a guess |
| Idle cost | $0 | $0 between runs |

Preview limits to know before you switch either on:

- **Prompt agents only for continuous evaluation.** Foundry refuses a rule for
  hosted, managed harness and external agents. The three hosted Lab agents
  can't use it; `document-intake-prompt-agent` can.
- **Conversations must go through the project endpoint.** A rule scores a
  response only if it was sent with the project's Responses endpoint and an
  `agent_reference`. A response sent through the agent's own endpoint fires the
  rule, and the run then fails with `404 Response ... not found`. Check how your
  app calls the agent before relying on a rule.
- **Prerequisites:** Application Insights connected to the project; the project
  managed identity with Foundry User on the account; the judge deployment; and
  the account-scope Foundry User role for whoever runs the command
  ([staging prerequisites](#staging-prerequisites)).
- **Red teaming regions:** [cloud red teaming](https://learn.microsoft.com/azure/foundry/concepts/ai-red-teaming-agent)
  runs in East US 2, France Central, North Central US and Sweden Central only.
  The CLI checks the project in Azure before sending a run or schedule to
  Foundry, and skips West US 3, the Lab's region. Keep cloud red teaming off
  here. A separate private project in a supported region is an option only
  with approval for infrastructure and model costs; testing a model or
  prompt-agent copy there wouldn't test the Lab's hosted agent code or tools.
- **Why the schedule returned `403`: not a missing role.** On December 19, 2026
  the project accepted the request, then Foundry's own West US 3 trigger
  service (`trigger.vienna-westus3.svc`, `genericTrigger`) refused it. Foundry
  returned that as `UserError: Received 403 from a service request` (Foundry
  log correlation ID `8c3fe425-d9e4-4f59-a51d-8d854d1f0f69`). Both roles that
  [Microsoft lists for scheduled evaluation](https://learn.microsoft.com/azure/foundry/observability/how-to/evaluation-permissions)
  were in place: Foundry User for the caller on the project and the account,
  and Foundry User for the project managed identity on the account. Foundry
  User covers every Foundry data action. The same caller created a taxonomy
  over the same private path seconds earlier, and the account doesn't use
  customer-managed keys. So the refusal comes from inside Foundry, and the
  matching documented limit is the region. Don't add roles or Terraform for
  this. See [#741](https://github.com/michael-rechani/foundry-agent-accelerator/issues/741).
- **Retention and data:** results stay in the Foundry project; use example data
  only. The OpenAI client warns that the OpenAI Evals API shut down on November
  30, 2026. Microsoft's guide still documents the Foundry `client.evals` workflow,
  but this repository hasn't tested it live since then. See
  [Preview limits](../evaluations/README.md#continuous-evaluation).

**Observed in a live smoke test** on the private Lab project (9 conversations, everything
deleted afterwards and the project listed to confirm none were left): judge
scoring, rule create/list/delete, and a rule firing and scoring one response
(`task_adherence` 1.0). That score covers one response. The red-team schedule
returned the `403` above, and no red-team run was tested: West US 3 isn't
supported and the attack count can't be capped.

### Watching the hosted Lab agents

Continuous evaluation can't watch `customer-support-escalation-agent`,
`finance-contract-control-agent` or `purchasing-order-assistant-agent`
([#742](https://github.com/michael-rechani/foundry-agent-accelerator/issues/742)).
Until a quality-scoring approach is approved, watch their health from the logs
the Lab already writes. This adds no Azure resource and no model call.

**How the Lab calls agents.** The Lab calls every agent, including
`document-intake-prompt-agent`, through the agent's own endpoint
(`get_openai_client(agent_name=...)`) with `store=False`. A continuous
evaluation rule therefore can't score Lab chat: the rule fires, finds no stored
response and the run fails with `404` (no charge). Switching the Lab to the
project endpoint with `agent_reference` and stored responses would break the
Lab's no-storage rule, so it stays as it is. A rule on
`document-intake-prompt-agent` only scores apps that call the project endpoint
with stored responses.

**Per-agent health from existing logs.** Each Lab chat turn logs one event
that names the answering agent: `workbench_request` for JSON replies or
`workbench_review_stream` for streamed replies. Both carry `agent`,
`agent_kind`, `outcome`, `elapsed_ms` and error type, never a prompt or reply.
Auto-Route turns that call several specialists carry no single `agent`. Run
this query in the Lab's private Log Analytics workspace
(`log-foundry-workbench`) from the jumpbox:

```kusto
union isfuzzy=true ContainerAppConsoleLogs_CL, ContainerAppConsoleLogs
| where tostring(column_ifexists("ContainerAppName_s", column_ifexists("ContainerAppName", ""))) == "foundry-workbench"
| extend payload = parse_json(extract(@"(\{.*\})", 1, tostring(column_ifexists("Log_s", column_ifexists("Log", "")))))
| where payload.event in ("workbench_review_stream", "workbench_request") and isnotempty(tostring(payload.agent))
| extend Agent = tostring(payload.agent), Kind = tostring(payload.agent_kind),
    Outcome = tostring(payload.outcome), ElapsedMs = todouble(payload.elapsed_ms)
| summarize Turns = count(), Failed = countif(Outcome != "completed"),
    P50Ms = percentile(ElapsedMs, 50), P95Ms = percentile(ElapsedMs, 95)
    by Agent, Kind, bin(TimeGenerated, 1d)
| order by TimeGenerated desc, Agent asc
```

The query is free to run. The Lab's existing request-failure alert already
covers `5xx` and `429` across all agents; a per-agent alert rule would add a
monthly Azure Monitor charge, so none is created.

**Scoring reply quality needs approval.** Metadata-only logs can't score
answers. The options, all opt-in and billable per run, are in
[#742](https://github.com/michael-rechani/foundry-agent-accelerator/issues/742#issuecomment-7869626833):
an owner-triggered, capped target-based run of the published agent (recommended
first), the same run on a weekly timer, or a Foundry scheduled dataset rule.
Trace-based scoring and stored responses aren't recommended because they would
record prompts and replies.

## SDK contract, candidate comparison, and tracing

<a id="sdk-contract-evidence-not-service-assumptions"></a>

### Offline SDK contract

[`evaluations/tests/test_sdk_contract.py`](../evaluations/tests/test_sdk_contract.py)
tests the pinned Projects `2.12.0` and OpenAI `3.71.0` clients against
recorded HTTP responses: GA `project.evaluators.create_version(...)`, inline
eval/run payloads, pagination, wire deserialization (`modelName`/`modelVersion`/
`modelPublisher`, `run_model_name`, `_request_id` from `x-request-id`), and
`null` preservation when optional fields are absent. Passing offline tests
verifies local client serialization, not live service behavior, permissions,
or model quality.

<a id="optional-candidate-comparison-and-human-review"></a>

### Candidate comparison and human review

Run the same live command once per already-published candidate with a new
receipt path and `--candidate-label`, changing only the target agent/model or
prompt version. Hold fixed:

1. Dataset/profile/rubric versions and hashes plus threshold.
2. Judge model/version, non-candidate specialist versions, project/region,
   dependencies, tool bindings, and `KNOWLEDGE_*` settings (reflected in the
   config hash). Verify missing (`null`) model versions separately.
3. Sequential single-turn conditions (`store=False`, no retries, matching
   timeouts) tied to a reviewed `--conditions-label` record. Repeat runs to
   assess nondeterminism; never treat missing telemetry as zero.

An authorized reviewer must still inspect native responses and rationales in
Foundry to verify exact citations, missing-vs-conflicting handling, tool
receipts, and human boundaries, and record findings in the
[post-demo handoff](demos.md#post-demo-handoff). Any invented citation, wrong
route, or claimed external action blocks acceptance regardless of judge score.

<a id="tracing-and-content-authorization"></a>

### Tracing and content authorization

Project-linked Application Insights via
[`terraform/monitoring/`](../terraform/monitoring/README.md) keeps agent and
tool spans from agent code metadata-only. Foundry's own server-side spans record
prompt, reply and tool content once the project connection is on, so it stays
off for private data (#856). Receipt
evaluation/run/response IDs are not asserted to be Application Insights trace
IDs — correlate against actual server-side traces and record gaps.
`--authorize-content-capture` covers example evaluation payload retention
only, not global trace-content capture (which requires separate owner and
security approval). Never commit customer data, credentials, or trace payloads.

## Related content

- [Example review evaluations](../evaluations/README.md)
- [Agent library scorecards](reference/library-scorecards.md)
- [Post-demo handoff](demos.md#post-demo-handoff)
- [Agent monitoring](../terraform/monitoring/README.md)
- [Hosted agents](../hosted-agents/README.md)
- [Documentation index](README.md)
