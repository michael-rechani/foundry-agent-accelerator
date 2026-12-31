# Upgrade to a new release

[Home](../README.md) / [Docs](README.md) / [Day 2](day-2.md) / Upgrade to a new release

> [!NOTE]
> **Status:** this runbook is written from the code (Terraform, `deploy.ps1`,
> the workflows and the existing runbooks). It has not been exercised on a live
> environment yet. Treat every step as a plan to check, not as a tested
> procedure. Test it on a copy of your environment before you use it on one you
> care about.

This page covers moving an existing deployment from one release to the next. It
links the detailed procedures instead of copying them.

## At a glance

| Question | Answer |
| --- | --- |
| Which release do I deploy? | The latest commit on `main`. Only `main` gets fixes, and the version number marks milestones, not compatibility ([CHANGELOG](../CHANGELOG.md), [SECURITY.md](../SECURITY.md)). |
| Is there a migration tool or a compatibility table? | No. The repo has neither. The reviewed Terraform plan is your compatibility check. |
| Can I skip a release? | Nothing in the repo says you can't, and nothing says it is tested. Read every CHANGELOG entry between your version and `main`. |
| Does rebuilding the Lab image change my agents? | No. Hosted agents change only when you publish them again (see [section 5](#5-decide-whether-to-publish-the-agents-again)). |
| Is there an automatic rollback? | For the image and for a failed agent promotion only. Nothing rolls back Terraform, Cosmos DB data or agent versions together (see [section 7](#7-roll-back)). |

## 1. Read first

1. Read the [CHANGELOG](../CHANGELOG.md) from your version to `[Unreleased]`.
   `[Unreleased]` currently changes the hosted-agent runtime dependencies, so it
   matters for [section 5](#5-decide-whether-to-publish-the-agents-again).
1. Find what changed in the parts that run in Azure. The image reference uses a
   digest, so it doesn't show the commit. Use the commit you wrote down at your
   last deploy:

   ```powershell
   git fetch origin main
   git log --oneline <last-deployed-commit>..origin/main -- terraform workbench/infra workbench/agent_runtime hosted-agents evaluations deploy.ps1 .github/workflows
   ```

1. Check [tool versions](tool-versions.md). Terraform is pinned to 1.16.x and
   the Python pins live in the requirements files. A new release can move a pin.
1. Read [Deploy the Lab](lab-deployment.md) once through. The stage order and the
   private-host rules there apply to an upgrade too.

## 2. Before you start (pre-upgrade checklist)

- [ ] You are on an approved private host, and the runner is the state writer
  (see [prerequisites and state ownership](lab-deployment.md#1-confirm-prerequisites-and-state-ownership)).
- [ ] The commit you will deploy has a green `Validate` run:
  `gh run list --workflow Validate --commit <sha> --json status,conclusion`.
- [ ] Private backups exist of the ignored inputs: `terraform/terraform.tfvars.json`,
  each root's `backend.hcl` and `dev.tfvars`, `image.auto.tfvars`, and your
  allowed-IP lists. `deploy.ps1` never overwrites them, but nothing restores
  them for you.
- [ ] You recorded the running image digest ([step 1 of the runner runbook](lab-release-and-rollback.md#1-record-the-running-image)).
  This is your image rollback point.
- [ ] You recorded the live routes and versions of every hosted agent, and the
  Lab settings `agent_creation_model`, `agent_creation_models`, the reasoning
  maps and `prebuilt_agent_models`. The
  [Model Router rollback checklist](lab-release-and-rollback.md#prepare-a-model-router-rollback)
  lists them.
- [ ] You wrote down the current UTC time. It's the restore point if Cosmos DB data
  is damaged ([Restore Cosmos DB](restore-cosmos.md)). Backups cover 30 days.
- [ ] Nobody else is deploying. A hosted agent allows one deployment at a time.
- [ ] Your Lab inputs set `entra_auth_enabled` explicitly. Sign-in is now on by
  default, so a Lab without sign-in needs `entra_auth_enabled = false` in its
  `dev.tfvars`, or the Lab plan fails. To turn sign-in on instead, follow
  [Turn on Entra sign-in](lab-pages-and-access.md#turn-on-entra-sign-in).

## 3. Re-run order and which stages are safe

`deploy.ps1` runs the stages in this order: `preflight`, `bootstrap`,
`platform`, `runner`, `lab-foundation`, `image`, `lab`, `identity`, `verify`,
`agents`. With no `-Stage`, it runs `preflight`, `platform`, `lab-foundation`,
`image`, `lab` and `verify`. `bootstrap`, `runner`, `identity` and `agents` are
opt-in: they run only when you name them. Each Terraform stage prints its plan
and applies only after you type `apply`. `-PlanOnly` stops at the first stage
that has changes, so run it first. A plan that deletes or replaces anything is
[refused](#plans-that-delete-or-replace-resources), with `-PlanOnly` too.

| Stage (root) | Safe to run again? | What to check |
| --- | --- | --- |
| `preflight` | Yes. Read-only. | It reads only `terraform/terraform.tfvars.json` and refuses `TF_VAR_*`. |
| `bootstrap` (`terraform/bootstrap`) | Don't. It is opt-in, and `deploy.ps1` refuses it once the prepared inputs exist. | Touch the state backend only if a CHANGELOG entry says so, and then through a reviewed plan. |
| `platform` (`terraform`) | Yes, from a reviewed plan. | Stop on any destroy or replace. Terraform itself guards only [some of these resources](#plans-that-delete-or-replace-resources), and Foundry isn't one of them. Changing `ai_search_sku` replaces the Search service and its indexes. A new module pin means re-reading [permissions](permissions.md#assigned-by-the-pinned-avm-module). |
| `runner` (`terraform/runner`) | Opt-in. Run it only if its files changed. | It needs the explicit egress approval flags. |
| `lab-foundation` | Skipped when the Lab app already exists. | `bootstrap_only` must never run against an existing app. |
| `image` | Yes. It builds and pushes, and writes no Terraform state on the runner path. | It reuses the digest in `image.auto.tfvars` unless you pass `-Tag`. Terraform reads that digest only when it first creates the app. |
| `lab` (`workbench/infra`) | Yes, from a reviewed plan. | It applies Terraform-owned settings (`WORKBENCH_*` values, alerts, Cosmos DB indexing, role assignments). It does **not** change the running image. Env var changes create a new revision. |
| `identity` (`terraform/identity`) | Opt-in. Run it only if its files changed. | Needs Entra and GitHub admin rights. Changes the `lab-deploy` and `library-recording` environments. |
| `verify` | Yes. | No model calls unless you pass `-IncludeAgentCall`. |
| `agents` | Only when [section 5](#5-decide-whether-to-publish-the-agents-again) says so. | Billable, and it changes routing. Needs approval. |

The optional roots (`terraform/bastion`, `terraform/monitoring`,
`terraform/github-state-access`, `terraform/runner-plan-access`) each have their
own state key. Re-apply one only if the `git log` above shows it changed.

### Plans that delete or replace resources

Two separate checks stand between a plan and a deleted resource.

**`deploy.ps1` checks every plan.** After each Terraform plan, and before it asks
for `apply`, it reads the saved plan and lists every resource the plan would
delete or replace. If there is one, it stops without asking for `apply`. It also
stops if it can't read the plan. A normal first install or upgrade only creates
and updates resources, so treat a refusal as a sign that something is wrong: a
changed name, region or SKU, a feature turned off, or a create that failed
partway and left a resource Terraform now wants to replace.

If you reviewed the plan and accept losing those resources, run that one stage
again and name each address. The refusal prints the exact text to add:

```powershell
./deploy.ps1 <same arguments> -Stage platform -ApproveDelete 'azurerm_private_endpoint.cosmosdb'
```

You still have to type `apply`. The script plans again on each run, so if a
different resource would now be deleted, it refuses again. The check covers only
`deploy.ps1`. It doesn't cover `terraform` commands you run yourself, or changes
made in the portal or with the Azure CLI.

**Terraform guards some resources with `prevent_destroy`.** For these, the plan
itself fails, and `-ApproveDelete` doesn't change that. Treat the error as a stop,
not as something to remove.

| Root | Guarded by `prevent_destroy` | Not guarded |
| --- | --- | --- |
| `platform` | Cosmos DB account, agent storage account and its private endpoint, platform Log Analytics workspace, private DNS zones, and, if you use them, the state-backend private endpoint and the jumpbox VM with its VM access extension | Foundry account, project and model deployments; AI Search; the private endpoints for Foundry, AI Search, Cosmos DB and Azure Monitor; and everything else in this root |
| `lab` | Container App, `history` database and container in Cosmos DB, the `evaluation_runs` container in Cosmos DB (if you turned it on), Lab Log Analytics workspace | Container registry and its private endpoint, and everything else in this root |

Foundry and AI Search come from a pinned module that has no `prevent_destroy`,
and Terraform doesn't let this repo add it from outside the module. For the other
roots, see [Resources Terraform won't delete](remove-the-lab.md#resources-terraform-wont-delete).

Two ordering rules from the code and docs:

- Apply additive Cosmos DB indexing before the image that needs it
  ([Storage and cost](lab-configuration-and-cost.md#storage-and-cost)). The
  reindex runs online and uses some of the container's 400 RU/s.
- Apply platform changes before Lab changes. The Lab reads the platform state
  outputs (Cosmos DB account name, Router defaults) unless you override them.

## 4. Roll out the Lab image

Terraform doesn't roll the image, so use one of the two documented paths:

- [Deploy a new image from GitHub Actions](lab-release-and-rollback.md#deploy-a-new-image-from-github-actions).
  It needs a green `Validate`, the recorded current digest and a confirm box, and
  it restores the previous image if the new one fails. It also needs the
  `lab-deploy` environment variables to point at your subscription. Try
  [a dry run](lab-release-and-rollback.md#check-the-workflow-with-a-dry-run) first.
- [Redeploy the image fast from the private runner](lab-release-and-rollback.md#redeploy-the-lab-image-fast-from-the-private-runner)
  when the workflow can't run.

Then check the new revision from a host in `snet-jumpbox` with
[`demo-check.ps1`](../workbench/scripts/demo-check.ps1). It makes no model calls.

## 5. Decide whether to publish the agents again

A Lab rebuild doesn't change deployed hosted agents. They keep the runtime
bundle, instructions and model setting they were published with. Check what
changed:

| What changed | Publish again? | Why |
| --- | --- | --- |
| Only Lab code, UI or Lab Terraform settings | No. | Hosted agents are separate Foundry resources ([Lab conversations](lab-conversations.md)). |
| A file in `workbench/agent_runtime/` (`main.py`, `demo_tools.py`, `mcp_client.py`, `router_context.py`, `requirements.txt`) | Yes, for any agent that should get the change. | `workbench/agent_package.py` zips those five files and hashes them (`runtime_hash`). Lab-created agent setups that haven't started fail with `runtime_changed`; delete the unused record and prepare a new setup. Started publications reconcile against their saved version ([Agent creation](agent-creation.md)). `bundle.py export-created` also needs the hash to match. |
| Agent instructions, shared policy or tool context (`agents.json`, library templates, `demo_policy`) | Yes. | "Agent instruction and output-integrity changes take effect only after you publish a new agent version" ([Lab conversations](lab-conversations.md)). It also changes the scorecard fingerprints (below). |
| A dependency in the runtime requirements, such as the agent-framework move in `[Unreleased]` | Yes, to get it. | The remote build runs at publish time. Existing versions keep the old build. |
| The model deployment name for an agent | Yes. | `FOUNDRY_MODEL_NAME` is stored in the agent version when you publish. See [Model retirement and quota](model-retirement-and-quota.md). |

How to publish: `./deploy.ps1 -Stage agents -Agent flagship` (or one agent ID),
or the [private deployment runbook](private-deployment.md). It is billable and
changes routing, so it needs owner approval. Take an inventory first. The tool
restores the prior route if a promotion or smoke test fails, but that isn't an
atomic lock and doesn't fix a regression you find later
([Roll back and recover](../hosted-agents/README.md#roll-back-and-recover)).
After you publish, update `prebuilt_agent_models` in the Lab so admission
budgeting matches the active deployment.

**Scorecards.** Library scorecard rows carry `instructions_sha256` and
`context_sha256`. If the instructions or the test context change,
`scorecards.py` refuses to build and `library_runs.py status` reports the agent as
stale. Check offline (no cost):

```powershell
cd evaluations
python library_runs.py status
python scorecards.py check
```

Recording answers again is billable and needs owner approval
([Library scorecards](reference/library-scorecards.md)). Live evaluations of a
changed agent need a separately approved staging publication first
([Evaluations](evaluations.md)).

## 6. Does Cosmos DB data or an agent definition need a reseed?

From the code, no release so far needs one. Nothing in the repo seeds data:

- The `workbench` database and `conversations` container come from
  `workbench/infra/history.tf`, and use of the Lab fills them. Saved conversations expire
  after 30 days. Index changes are additive and online.
- Lab-created agent records live in the same container and don't expire. A new
  runtime hash affects only setups that haven't started (see above).
- Foundry agent definitions aren't touched by a Lab rebuild. Published versions
  stay as they are until you publish again.
- Foundry Agent Service keeps its own state in the same Cosmos DB account
  (`enterprise_memory`), managed by the platform.

The CHANGELOG has no per-release "needs reseed" or "needs migration" note. If a
future release needs one, it should say so there.

## 7. Roll back

| Part | How | What it doesn't undo |
| --- | --- | --- |
| Lab image | `az containerapp update --image <registry>.azurecr.io/workbench@sha256:<previous-digest>`, then re-check ([Roll back](lab-release-and-rollback.md#roll-back)). | "Rolling back doesn't undo anything in Cosmos DB or in the agents." |
| Hosted agent route | Restore the recorded route ([Roll back and recover](../hosted-agents/README.md#roll-back-and-recover)). Keep a failed candidate until a fresh route read shows nothing references it. | Instructions or runtime already shipped to other agents. |
| Lab Terraform settings | Check out the previous commit and run a reviewed plan. Not exercised. | A plan from older code may want to delete things the newer code added. Stop if it does. Don't use targeted state edits. |
| Cosmos DB data | [Restore into a new account](restore-cosmos.md). It's a recovery, not an undo button. | Anything older than 30 days, and TTL-expired conversations. |
| Model Router | [Prepare a Model Router rollback](lab-release-and-rollback.md#prepare-a-model-router-rollback). | |

## 8. After the upgrade (post-upgrade checklist)

- [ ] `demo-check.ps1` has no `FAIL` line and ends with `Ready to present.`
- [ ] `/api/health/dependencies` is healthy (Foundry, Cosmos DB, MCP tool plane).
  See [Lab diagnostics](lab-diagnostics.md).
- [ ] The new revision is `Healthy` and `Running`, and its image ends in the
  digest you built.
- [ ] A fresh `terraform plan` for the platform and Lab roots shows no changes.
- [ ] Hosted agents show the versions and routes you expect.
- [ ] `python library_runs.py status` and `python scorecards.py check` pass
  offline, or you listed the agents that need a new recording.
- [ ] Lab alerts and the budget alert still exist
  ([alerts](lab-diagnostics.md#terraform-managed-alert-delivery)).
- [ ] You wrote down the deployed commit and image digest for next time.

## Related content

- [Day 2 operations](day-2.md) · [Deploy the Lab](lab-deployment.md) · [Lab diagnostics](lab-diagnostics.md)
- [Restore Cosmos DB](restore-cosmos.md) · [Model retirement and quota](model-retirement-and-quota.md) · [Remove the Lab](remove-the-lab.md)
- [CHANGELOG](../CHANGELOG.md) · [Tool versions](tool-versions.md) · [Private deployment](private-deployment.md)
