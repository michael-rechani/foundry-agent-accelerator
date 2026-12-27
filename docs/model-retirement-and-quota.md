# Model retirement and quota

[Home](../README.md) / [Docs](README.md) / [Day 2](day-2.md) / Model retirement and quota

> [!NOTE]
> **Status:** this runbook is written from the code (Terraform variables, the
> Lab settings, the hosted-agent and evaluation tooling) and from Microsoft
> Learn. The retirement and quota recovery steps have not been exercised end
> to end on a live environment. Run the [read-only check](#check-for-retirements)
> manually, or opt into the scheduled workflow in a private repository.

This page covers two events: a model version your deployment uses is being
retired, and quota for a model drops or runs out. Nothing here is billable until
you apply, publish, or record, and each of those needs owner approval.

## What the deployment uses

| Setting | What it deploys | Where |
| --- | --- | --- |
| `model_router_deployment` (default on) | The `model-router` deployment. Its own version is `router_version` (default `2025-11-18`) with `versionUpgradeOption = "OnceNewDefaultVersionAvailable"`. The default subset contains 17 models, each with an explicit version. | [`terraform/variables.tf`](../terraform/variables.tf), [`modules/model-router/main.tf`](../terraform/modules/model-router/main.tf) |
| `model_router_triage_deployment` (opt-in) | A second, cost-mode router for the Lab's Auto-route classifier. | `terraform/variables.tf` |
| `model_deployment` (opt-in) | One fixed model: `deployment_name`, `format`, `name`, `version`, `sku_name`, `capacity`. | `terraform/variables.tf` |
| `additional_model_deployments` (opt-in) | Extra fixed models keyed by name, such as the evaluation judge (`extra-gpt-5-mini`). | `terraform/variables.tf` |
| `agent_creation_model`, `agent_creation_models`, `triage_model`, `voice_live_model` | Which deployment the Lab uses for each job. Null means the platform's router output. | [`workbench/infra/main.tf`](../workbench/infra/main.tf) |
| `prebuilt_agent_models`, `model_limits` | Admission budgeting only. They don't change which model runs or request any quota. | `workbench/infra/main.tf`, [Model limits](lab-configuration-and-cost.md#model-limits) |

Hosted agents are different: each one stores its deployment **name** in
`FOUNDRY_MODEL_NAME` when you publish it. A Lab rebuild or a Terraform apply
doesn't change that. Moving an agent to another deployment name means
publishing it again ([Upgrade](upgrading.md#5-decide-whether-to-publish-the-agents-again)).

## How you find out

The notice comes from Azure. Microsoft Learn says GA models get at least 60 days'
notice before retirement, preview models at least 15 days, and that retired
models answer `410 Gone` ([Foundry Models lifecycle and support policy](https://learn.microsoft.com/azure/foundry/openai/concepts/model-retirements);
dates are on the [retirement schedule](https://learn.microsoft.com/azure/foundry/openai/concepts/model-retirement-schedule)).
Check both against your own deployments from time to time, or run the check
below, which reads the same dates from Azure.

### Check for retirements

`scripts/terraform/check_model_retirements.py` lists every model version your
Foundry deployments use, including each model in a Model Router's list, with the
date Azure stops serving it. It runs two read-only Azure CLI calls
(`az cognitiveservices account deployment list` and `list-models`), makes no
model calls, and costs nothing. You need read access to the Foundry account.

```powershell
az login
python scripts/terraform/check_model_retirements.py `
  --subscription <subscription-id> --resource-group <resource-group>
```

It finds the Foundry account when the group has only one (otherwise pass
`--account`). Each line shows `RETIRED`, `SOON` (within `--warn-days`, default
90), `OK`, or `UNKNOWN` (no date in the catalog), most urgent first, and notes
when Azure's default version has moved on. It exits `1` when anything is retired
or retiring soon, `0` when nothing is, and `2` when it couldn't read Azure, so you
can run it from a scheduler. `--json` prints the findings for other tools.

In a **private** repository, the opt-in **Check Foundry model retirements**
workflow runs from `main` on Mondays at 14:23 UTC or on demand. It uses
[a dedicated OIDC identity](../terraform/identity/README.md#model-retirement-monitoring)
with Reader access on the Foundry account only. It opens or refreshes one
bot-owned issue when Azure reports a retired or soon-to-retire version. Healthy
runs leave issues alone; an Azure read failure fails the run without posting an
issue. The public upstream does not run this workflow or publish findings.

### What you see in this deployment

| Symptom | Meaning | Where to look |
| --- | --- | --- |
| Lab replies `busy` (HTTP 429, `Retry-After` 1–60 s) and logs `workbench_model_busy` | A per-model budget or Foundry throttling. This points at quota or limits, not retirement. | [Lab diagnostics](lab-diagnostics.md#symptom-to-fix-index) |
| Create agent fails with `model_unavailable` | The configured deployment doesn't exist in Foundry. Nothing was uploaded. | [Agent creation troubleshooting](agent-creation.md#troubleshooting) |
| `terraform apply` fails on capacity or availability | Region, quota or model availability. | [Region preference](../terraform/README.md#region-preference) |
| `content_filtered` (HTTP 400) | The guardrail policy. Not a model problem. | [Lab diagnostics](lab-diagnostics.md#symptom-to-fix-index) |
| Calls to a retired deployment fail | Learn says `410 Gone`. How that shows up in the Lab isn't documented here. | **Run live check** (`/api/health/dependencies`, no model calls) shows dependency state ([diagnostics](lab-diagnostics.md#request-and-dependency-diagnostics)). |

Azure alerts the repo defines fire on repeated failures or throttles
([alerts](lab-diagnostics.md#terraform-managed-alert-delivery)). Don't wait for
them if you already have a retirement notice.

## What Azure may do for you

Learn says Global Standard, Data Zone Standard and Standard deployments are
**automatically upgraded** to a replacement version on a published, rolling
schedule, and provisioned deployments aren't. This repo's fixed and extra
deployments default to `GlobalStandard`, so an upgrade can happen behind the
same deployment name. The repo doesn't set a version upgrade option for them
(the platform AVM module does what it does). Read the deployment's real
setting in Azure before you rely on either behaviour.

An upgrade behind the same name changes the model without changing anything the
repo fingerprints. See [Evaluation fingerprints](#evaluation-fingerprints-and-scorecards)
for what the offline checks warn about and what to do.

## When a model is retired

Choose the case that matches.

**A model inside the Router's list.** Edit `model_router_deployment.models` to
drop or replace the entry (the default list is in `terraform/variables.tf`; the
release defaults remove `gpt-5` and `gpt-5-nano` ahead of February 9, 2027).
Remove those entries from any customized standard or triage subset too, keeping
multiple valid candidates for normal routing. The module sends
the routing in the deployment PUT and then reads it back strictly, so a bad
readback means an unsafe partial deployment: don't send traffic, and allow up to
5 minutes for the change to apply
([Terraform README](../terraform/README.md)). If you need to leave the Router, use
the [Model Router rollback](lab-release-and-rollback.md#prepare-a-model-router-rollback).

**The Router's own version.** Set `router_version` in `model_router_deployment`
(and in `model_router_triage_deployment` if you use it). Check the new version
exists in your region first; `list-models` in the check above shows it. The
plan must show only the version change on the Router deployment.

**A fixed deployment** (`model_deployment` or an `additional_model_deployments`
entry). Add the replacement as a **new** deployment next to the old one. Don't
edit `version` in place and hope: an in-place change swaps the model under every
consumer at once and leaves no old deployment to go back to.

**The evaluation judge.** It must be a regular deployment, not `model-router`
([Evaluation judge deployment](../terraform/README.md#evaluation-judge-deployment)).
Keep it at the same capacity (50) and compare candidates with the same judge
([Candidate comparison](evaluations.md#candidate-comparison-and-human-review)).

## When quota drops or runs out

1. **Confirm what dropped.** Check the quota for the model and region in Foundry
   (read-only). `model_limits` and the Lab's caps don't create or change Foundry
   quota ([Model limits](lab-configuration-and-cost.md#model-limits)).
1. **Lower or move the demand.** Options, cheapest first:
   - Reduce `capacity` on a deployment you can spare (for example, the judge or
     the triage router). Check the plan shows only that change.
   - Add `model_limits` entries so the Lab refuses with `busy` before a model call,
     instead of hitting the deployment's limit.
   - Add a second deployment of the same model if the quota is for the model, not the
     deployment, then move some consumers to it.
   - Ask for more quota (an Azure request that needs the owner).
   - Use a different region. Quota is per region, and changing region is a
     platform plan with a real cost ([Region preference](../terraform/README.md#region-preference)).
1. **Keep the preflight honest.** `deploy.ps1`'s quota preflight reads only
   `terraform/terraform.tfvars.json`. It rejects `*.auto.tfvars`, an HCL
   `terraform.tfvars`, `TF_VAR_*` and `TF_CLI_ARGS*`, so put the new capacity in
   the JSON file or the preflight and the plan will disagree. Don't use the old
   `-ModelCapacity` and `-ModelQuotaName` parameters. They now throw an error.

## Safe order for a model change

Each step needs approval where it says so. Stop at the first surprise.

1. **Record the current state privately**, as the Router rollback lists: routes,
   versions and models of every hosted and Lab-created agent,
   `agent_creation_model(s)`, reasoning settings, `prebuilt_agent_models`, and the
   running image digest ([checklist](lab-release-and-rollback.md#prepare-a-model-router-rollback)).
1. **Check quota and availability** for the new model and version in your region.
1. **Add the new deployment** (`additional_model_deployments`, or a new fixed
   `model_deployment` if you moved to a fixed model). The reviewed plan must show
   one new deployment and no other change. Apply it from the approved host.
1. **Switch the Lab** by setting `agent_creation_model`, `agent_creation_models`,
   `triage_model`, the reasoning maps and `model_limits` in the Lab root. Plan
   and apply. Environment settings change on the Container App, so check the new
   revision, `demo-check.ps1` and the live check afterwards
   ([Check the new revision](lab-release-and-rollback.md#4-check-the-new-revision)).
1. **Publish the hosted agents again** with the new deployment name
   (`./deploy.ps1 -Stage agents -Agent <name> -AgentModel <deployment>`, or
   `--model` on the per-agent scripts). Billable, needs approval. Publish
   specialists before coordinators, as the Router rollback does. Then set
   `prebuilt_agent_models` to match what is now live.
1. **Update already-published Lab-created agents** one by one. A Lab rebuild
   doesn't move them.
1. **Check the evidence.** Run `python library_runs.py status` and
   `python scorecards.py check` from `evaluations/` (offline, free). Both pass
   after a model change but print `WARN` lines, so read them and follow
   [When Azure moves a version](#when-azure-moves-a-version). Recording again and
   live evaluation are billable and need approval.
1. **Wait before you remove the old deployment** until every consumer has moved
   and a fresh route read shows nothing uses it. Then remove it through a
   reviewed plan.

## Evaluation fingerprints and scorecards

| Evidence | What it covers | Effect of a model change |
| --- | --- | --- |
| Live evaluation receipts (`evaluations/run.py`) | `configuration_sha256` over `FOUNDRY_MODEL_NAME`, instructions and related settings, plus `model_identity` (deployment name, model name, **version** and publisher read from Foundry). | A new deployment name changes the hash. A new version behind the same name changes `model_identity`. Compare candidates with the judge, dataset and other settings held fixed ([Evaluations](evaluations.md#candidate-comparison-and-human-review)). Check null versions yourself. |
| Library scorecards (`evaluations/scorecards.py`, `library_runs.py`) | Per-row `instructions_sha256` and `context_sha256` (input, fixtures, the model **profile** name such as `reasoning`, and tool context). Each recorded row also keeps the deployment **name** it ran on, and newer rows keep `served_model`, the model name and version the service reported (optional, so earlier rows stay valid). | Moving a profile to another deployment doesn't change either fingerprint, because the profile name is what is hashed, not the deployment. The rows stay valid, because the answers are still what the old model said, but `scorecards.py check` and `library_runs.py status` print `WARN` lines (and still exit 0) when a row has no `served_model`, when an agent's rows were served by different versions, or when the Lab's settings name another deployment from the one the answers were recorded on. |

A model change never fails the offline checks by itself, so read the warnings.
They can't tell you Azure upgraded a version behind the same deployment name
unless the rows already carry `served_model`. The rows recorded before the
field existed don't, and warn for that reason until they're recorded again.

### When Azure moves a version

Use this when Azure retires a model version, upgrades a deployment to a
replacement version, or you move an agent's profile to another deployment.

1. **Read the warnings.** `python library_runs.py status` and
   `python scorecards.py check`, from `evaluations/`. To compare with the Lab's
   current deployments, set `WORKBENCH_AGENT_CREATION_MODELS` or
   `WORKBENCH_AGENT_CREATION_MODEL` in your shell to the Lab's values first.
   Both are offline and free.
1. **Decide whether the recorded answers still describe the agent.** If the
   version changed, treat the recorded test results, and any sign-off that rests
   on them, as describing the old model. If only a warning about a missing
   version shows and nothing moved, the answers are still the best evidence
   you have; record them again when you next need to.
1. **Record the affected agents again on the new deployment.**
   `python library_runs.py record --templates <id> --model <deployment>` shows the
   plan and sends nothing. Adding `--yes` is billable and needs the owner's
   approval ([how](reference/library-scorecards.md#record-an-agents-test-answers-again)).
   The new rows carry `served_model`.
1. **Sign off again.** Recording changes the answers, so each agent's sign-off
   stops matching and `scorecards.py write` fails with "the answers changed after
   the sign-off". A person must read the new answers and run
   `python scorecards.py signoff --reviewer "Name" <id>`. Never copy an old
   sign-off forward. Until then, keep the agent's readiness at `sample`.
1. **Rebuild and deploy.** `python scorecards.py write`, commit the evidence and
   the Lab's copy, and the Lab shows the new results after the next deploy.

## Related content

- [Day 2 operations](day-2.md) · [Upgrade](upgrading.md) · [Deploy the Lab](lab-deployment.md)
- [Lab configuration, storage, and cost](lab-configuration-and-cost.md) · [Evaluations](evaluations.md) · [Terraform infrastructure](../terraform/README.md)
- Microsoft Learn: [Foundry Models lifecycle and support policy](https://learn.microsoft.com/azure/foundry/openai/concepts/model-retirements), [Model migration](https://learn.microsoft.com/azure/foundry/foundry-models/concepts/model-migration)
