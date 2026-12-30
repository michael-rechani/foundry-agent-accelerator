# Permissions reference

[Home](../README.md) / [Docs](README.md) / Permissions

Every Azure role this sample's Terraform assigns, the identity and scope for
each, and the permissions you must arrange yourself. Each row cites source code,
a repository guide, or Microsoft Learn: **Confirmed from source** (repository or
pinned module code) vs. **Per Microsoft Learn** (Microsoft docs). This is a
sample access model, not a production authorization design.

## At a glance

| Area | Summary |
| --- | --- |
| Assigned by this repository | 14 role assignments across platform, Lab, and monitoring roots (jumpbox, APIM, coordinator, knowledge-search, deployer Key Vault, Lab operator-key verifier, and Lab Entra client-secret grants are off by default). |
| Assigned by pinned AVM module | 6 additional assignments on the Foundry project managed identity when Agent Service is enabled (`v0.14.0`). |
| Not assigned by this repository | Operator prerequisites, state access, secret reads, image push, trace viewing, and Foundry's built-in runtime access. |
| Role IDs | Most assignments use role definition IDs; names come from Azure's built-in catalog. |

## In this guide

- [Role IDs used in the code](#role-ids-used-in-the-code)
- [Assigned by this repository](#assigned-by-this-repository)
- [Assigned by the pinned AVM module](#assigned-by-the-pinned-avm-module)
- [GitHub state access](#github-state-access)
- [Not assigned by this repository](#not-assigned-by-this-repository)
- [Foundry User and Foundry Project Manager](#foundry-user-and-foundry-project-manager)
- [Least-privilege guidance](#least-privilege-guidance)
- [Unconfirmed items](#unconfirmed-items)
- [Related content](#related-content)

## Role IDs used in the code

Built-in names come from `az role definition list --name <id>` and the
[Cosmos DB data plane security reference](https://learn.microsoft.com/azure/cosmos-db/reference-data-plane-security#built-in-roles).

| Role ID | Role name | Referenced in |
| --- | --- | --- |
| `53ca6127-db72-4b80-b1b0-d745d6d5456d` | Foundry User | [`terraform/agent-access.tf`](../terraform/agent-access.tf) (`deployer_foundry_user`, `project_foundry_user`, `api_management_foundry_user`), [`workbench/infra/main.tf`](../workbench/infra/main.tf) (`foundry`) |
| `eadc314b-1a2d-4efa-be10-5d325db5065e` | Foundry Project Manager | [`terraform/jumpbox.tf`](../terraform/jumpbox.tf) (`jumpbox_foundry_project_manager`) |
| `eed3b665-ab3a-47b6-8f48-c9382fb1dad6` | Foundry Agent Consumer | [`terraform/agent-access.tf`](../terraform/agent-access.tf) (`local.agent_consumer_role_id`) |
| `3913510d-42f4-4e42-8a64-420c390055eb` | Monitoring Metrics Publisher | [`terraform/monitoring/main.tf`](../terraform/monitoring/main.tf) (`local.publisher_role_id`) |
| `1407120a-92aa-4202-b7e9-c0e197c71c8f` | Search Index Data Reader | [`terraform/agent-access.tf`](../terraform/agent-access.tf) (`knowledge_search_reader`) |
| `4633458b-17de-408a-b874-0445c86b69e6` | Key Vault Secrets User | [`workbench/infra/main.tf`](../workbench/infra/main.tf) (`creation_key_verifier`), [`workbench/infra/entra-auth.tf`](../workbench/infra/entra-auth.tf) (`entra_auth_client_secret`) |
| `00000000-0000-0000-0000-000000000002` (Cosmos SQL) | Cosmos DB Built-in Data Contributor | [`workbench/infra/history.tf`](../workbench/infra/history.tf) (`history`) |

Two assignments use role names directly: **AcrPull** (`workbench/infra/main.tf`) and **Key Vault Secrets Officer** (`terraform/key-vault-access.tf`).

## Assigned by this repository

Covers platform, Lab, and monitoring roots (auxiliary runner/identity roots have
their own READMEs; [runner planning setup](../terraform/runner-plan-access/README.md)
handles three scoped Reader grants). The Lab app never assigns roles itself.

| Principal | Role | Scope | Assigned by | What breaks without it |
| --- | --- | --- | --- | --- |
| Platform deployer (`deployment_principal_id` or runner) | Foundry User | Foundry project (`hosted-agents-<env>`) | [`terraform/agent-access.tf`](../terraform/agent-access.tf): `deployer_foundry_user` | Not needed for ARM apply; per Learn, developers need it for Foundry data actions ([standard setup](https://learn.microsoft.com/azure/foundry/agents/concepts/standard-agent-setup#troubleshoot-common-issues)). |
| Foundry project system-assigned identity | Foundry User | Foundry resource (account) | [`terraform/agent-access.tf`](../terraform/agent-access.tf): `project_foundry_user` | Per Learn, prevents [live evaluation](../evaluations/README.md) failures ([evaluation VNet](https://learn.microsoft.com/azure/foundry/concepts/evaluation-virtual-network#configure-evaluation-network-requirements)). Private Lab also needed storage `resourceAccessRules` ([`keyless-storage.tf`](../terraform/keyless-storage.tf)). |
| Platform deployer | Key Vault Secrets Officer | Agent Service Key Vault | [`terraform/key-vault-access.tf`](../terraform/key-vault-access.tf) (opt-in `deployer_key_vault_secrets_officer = true`) | Nothing in this repo; only for operators storing custom secrets in that vault. See [Deployer Key Vault access](#deployer-key-vault-access). |
| Jumpbox VM system-assigned identity | Foundry Project Manager | Foundry project | [`terraform/jumpbox.tf`](../terraform/jumpbox.tf) (opt-in `enable_jumpbox = true`) | Jumpbox cannot publish with its managed identity; reconcile RBAC if the VM is recreated. |
| APIM system-assigned identity | Foundry User | Foundry project | [`terraform/agent-access.tf`](../terraform/agent-access.tf) (opt-in `enable_api_management = true`) | APIM policy (`review.xml.tftpl`) backend calls fail. See [API Management gateway](../terraform/README.md#api-management-gateway). |
| Coordinator agent identity (`coordinator_agent_access.principal_id`) | Foundry Agent Consumer | Each specialist `<project ID>/agents/<name>` | [`terraform/agent-access.tf`](../terraform/agent-access.tf): `coordinator_agent_consumer` (opt-in) | Per Learn, agent-to-agent interaction needs `endpoints/interact/action` ([agent interaction](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agent-permissions#agent-interaction)). See [Coordinator agent access](#coordinator-agent-access). |
| Retrieval hosted agent identity (`knowledge_search_access.principal_id`) | Search Index Data Reader | One index (default `lab-sample-policy-guidance`) | [`terraform/agent-access.tf`](../terraform/agent-access.tf): `knowledge_search_reader` (opt-in) | [Knowledge-search](knowledge-retrieval.md#identity-and-rbac) queries fail closed. |
| Lab user-assigned identity (`id-<name>`) | AcrPull | Lab container registry | [`workbench/infra/main.tf`](../workbench/infra/main.tf): `pull` | Container App cannot pull images (admin user is disabled). |
| Lab user-assigned identity | Foundry User | Foundry project | [`workbench/infra/main.tf`](../workbench/infra/main.tf): `foundry` | Chat, dependency checks, and created-agent publication (`operator_permissions_required`) fail. Live-verified without Foundry Project Manager ([details](#foundry-user-and-foundry-project-manager)). |
| Lab user-assigned identity (opt-in) | Key Vault Secrets User | One operator-key verifier secret | [`workbench/infra/main.tf`](../workbench/infra/main.tf): `creation_key_verifier` (`agent_creation_key_secret_resource_id`) | Container App cannot resolve `agent-creation-key-verifier` Key Vault reference. Precondition enforces same vault/secret as `agent_creation_key_secret_id`. |
| Lab user-assigned identity (opt-in) | Key Vault Secrets User | One Entra sign-in client secret | [`workbench/infra/entra-auth.tf`](../workbench/infra/entra-auth.tf): `entra_auth_client_secret` (`entra_auth_enabled` + `entra_auth_client_secret_resource_id`) | EasyAuth cannot read `microsoft-provider-authentication-secret`. Not needed with secretless Entra OIDC. |
| Lab user-assigned identity | Cosmos DB Built-in Data Contributor | `workbench/conversations` container only | [`workbench/infra/history.tf`](../workbench/infra/history.tf): `history` | Saved chats and created-agent metadata fail. With `WORKBENCH_ENTRA_AUTH_ENABLED=true`, app enforces per-owner (`owner:<oid>`) partitions in this same container. |
| Foundry project system-assigned identity | Monitoring Metrics Publisher | Monitoring Application Insights | [`terraform/monitoring/main.tf`](../terraform/monitoring/main.tf): `publisher["project"]` | Project-connected traces fail (`DisableLocalAuth = true`). |
| Each listed hosted agent (`agent_principal_ids`) | Monitoring Metrics Publisher | Same Application Insights | [`terraform/monitoring/main.tf`](../terraform/monitoring/main.tf): `publisher[<agent>]` | That agent's SDK exporter cannot publish traces. |

Validate each root offline (`terraform validate`), then review scopes in a live
plan—configuration validation alone doesn't prove least privilege.

### Coordinator agent access

Foundry generates the coordinator's Entra agent identity on first version
creation (`hosted-agents/deployment.py` prints `instance_identity.principal_id`).
Because Foundry Project Manager can only assign Foundry User, the platform
deployer (with User Access Administrator) grants Foundry Agent Consumer via
`coordinator_agent_access`. If the first deploy fails delegation checks, copy
the printed principal ID into `coordinator_agent_access`, apply platform
Terraform, wait for propagation, and redeploy (`cleanup_failed_version` preserves
a failed first version). Update the ID if the coordinator resource is recreated.

### Knowledge search access

Copy the hosted agent's printed `Agent identity principal ID` into
`knowledge_search_access.principal_id` (see [Knowledge search access](../terraform/README.md#knowledge-search-access)).
Create and populate the index separately before enabling. Any environment that
already has a manual grant must [import it](#adopt-the-knowledge-search-grant)
first.

### Deployer Key Vault access

`deployer_key_vault_secrets_officer` defaults to `false`. Earlier releases
granted Key Vault Secrets Officer on the Agent Service Key Vault by default for
a legacy generated jumpbox password; set `true` only if the deployer manages
custom secrets there (leaving it `false` removes the role assignment, not any
secrets). To read a single secret, grant Key Vault Secrets User at secret scope.
`jumpbox_key_vault_name` and `jumpbox_admin_password_secret_name` are sensitive
outputs (`terraform -chdir=terraform output -raw jumpbox_key_vault_name`).

### Grants made by hand

In a clean environment, the Lab identity (`id-foundry-workbench`) holds only
Terraform-managed roles (**Foundry User**, **Cognitive Services User** for Voice
Live, **AcrPull**, and **Cosmos DB Built-in Data Contributor**). An older
environment may also have two grants made by hand:

- **Key Vault Secrets User on operator-key verifier secret:** Now optional Terraform (`agent_creation_key_secret_resource_id`); environments with a manual grant must [adopt it](#adopt-the-key-vault-grant).
- **Foundry Project Manager:** Not in Terraform and not needed; see [Test whether the Lab needs Foundry Project Manager](#test-whether-the-lab-needs-foundry-project-manager).

**Deploy workflow identity:** `terraform/identity` manages the `lab-deploy` OIDC
custom role (`Lab runner starter`: read, instance view, and start on one VM) in
private remote state. Two things can use that role to start the runner VM:

- `.github/workflows/record-library-answers.yml` has a `start-runner` job. It runs
  in the `lab-deploy` environment, which has a `main` branch policy but no
  required reviewer. It signs in as the deploy identity and runs `az vm start`.
  Before it does, a script (`.github/scripts/wait_for_approval.py`) waits until a
  reviewer has approved the `library-recording` environment for the same run. The
  recording identity itself has no VM permission.
- `.github/workflows/start-private-runner.yml` is a one-shot workflow that now
  refuses every dispatch. See
  [Private runner wake](lab-release-and-rollback.md#check-the-workflow-with-a-dry-run).

The Deploy Lab image workflow (`deploy-lab.yml`) does not start the runner.

#### Original dev environment history

These grants were made on an earlier dev Lab that has been retired. They were
absent from the clean `westus3` dev Lab verified on 2026-12-08. The dev Lab's manual
knowledge-search grant (2026-10-01) was imported into Terraform state on
2026-10-04.

### Adopt the Key Vault grant

Import an existing manual grant before setting `agent_creation_key_secret_resource_id`:

1. Fetch the assignment ID:

   ```powershell
   az role assignment list --assignee <Lab identity principal ID> --scope <secret resource ID> --query "[].id" --output tsv
   ```

2. Set `agent_creation_key_secret_resource_id` in local untracked `.tfvars` (must match the vault and secret in `agent_creation_key_secret_id`).
3. Add a temporary local `import` block:

   ```hcl
   import {
     to = azurerm_role_assignment.creation_key_verifier[0]
     id = "<assignment ID from step 1>"
   }
   ```

4. Run `terraform plan` and require `1 to import, 0 to add, 0 to change, 0 to destroy` (stop and compare descriptions if it plans a replacement).
5. Apply, then remove the temporary `import` block.

### Adopt the knowledge-search grant

Import an existing manual grant before setting `knowledge_search_access`:

1. Fetch the assignment ID (scope `<Search service resource ID>/indexes/<index name>`):

   ```powershell
   az role assignment list --assignee <agent principal ID> --scope <index resource ID> --query "[].id" --output tsv
   ```

2. Set `knowledge_search_access` in local untracked `.tfvars`.
3. Add a temporary local `import` block:

   ```hcl
   import {
     to = azurerm_role_assignment.knowledge_search_reader[0]
     id = "<assignment ID from step 1>"
   }
   ```

4. Run `terraform plan` and require `1 to import, 0 to add, 0 to change, 0 to destroy` (stop if it proposes a replacement or unrelated drift such as a jumpbox resize).
5. Apply, remove the `import` block, and confirm a clean follow-up plan.

## Assigned by the pinned AVM module

`module.ai_foundry` (`Azure/avm-ptn-aiml-ai-foundry/azurerm` `v0.14.0`) assigns
these six roles to the Foundry project system-assigned identity when
`enable_agent_service = true` (the first four precede `time_sleep.wait_rbac_before_capability_host`
and capability-host creation; the last two follow it). Re-review on any module
upgrade.

| Principal | Role | Scope | Module source (`v0.14.0`) | What breaks without it |
| --- | --- | --- | --- | --- |
| Foundry project SMI | Search Index Data Contributor | Agent Service AI Search | [`dependent-resource-rbac.tf:34`](https://github.com/Azure/terraform-azurerm-avm-ptn-aiml-ai-foundry/blob/v0.14.0/modules/ai-foundry-project/dependent-resource-rbac.tf#L34) | Per Learn: `SearchIndexNotFound` or `403` on search ops. |
| Foundry project SMI | Search Service Contributor | Agent Service AI Search | Same resource | Same; Learn requires both Search roles. |
| Foundry project SMI | Cosmos DB Operator | Platform Cosmos DB account | [`dependent-resource-rbac.tf:46`](https://github.com/Azure/terraform-azurerm-avm-ptn-aiml-ai-foundry/blob/v0.14.0/modules/ai-foundry-project/dependent-resource-rbac.tf#L46) | Per Learn: project runtime role at account scope (symptom undocumented). |
| Foundry project SMI | Storage Blob Data Contributor | Agent storage account | [`dependent-resource-rbac.tf:58`](https://github.com/Azure/terraform-azurerm-avm-ptn-aiml-ai-foundry/blob/v0.14.0/modules/ai-foundry-project/dependent-resource-rbac.tf#L58) | Per Learn: `403 Forbidden` reading/writing agent files. |
| Foundry project SMI | Cosmos DB Built-in Data Contributor | `enterprise_memory` database | [`dependent-resource-rbac.tf:77`](https://github.com/Azure/terraform-azurerm-avm-ptn-aiml-ai-foundry/blob/v0.14.0/modules/ai-foundry-project/dependent-resource-rbac.tf#L77) | Covers `agent-definitions-v1` and `run-state-v1` containers created on first agent deploy. |
| Foundry project SMI | Storage Blob Data Owner (ABAC condition) | Agent storage account (`<projectGuid>*-azureml-agent` containers) | [`dependent-resource-rbac.tf:115`](https://github.com/Azure/terraform-azurerm-avm-ptn-aiml-ai-foundry/blob/v0.14.0/modules/ai-foundry-project/dependent-resource-rbac.tf#L115) | Per Learn: `403 Forbidden` on agent file reads/writes. |

This repo creates neither user-assigned variants nor CMK Key Vault roles, and
the module assigns no default roles or secrets to the Agent Service Key Vault.

## GitHub state access

The default Terraform state writer is a protected GitHub job on the private
runner (the runner VM identity is **not** the state-writing identity); any
non-runner writer requires an explicitly documented maintenance exception.
[`terraform/github-state-access`](../terraform/github-state-access/README.md)
defines the secretless OIDC app, custom role `Lab Terraform state blob operator`
(blob read/write/delete/add + container metadata read only—no infra deploy or
RBAC writes), container-scoped ABAC restricted to `ai-foundry/`, and the
reviewed `main`-only `terraform-state` environment. Live verification and state
adoption are covered by the closed issues
[Bootstrap root: create the private Terraform state backend](https://github.com/michael-rechani/foundry-agent-accelerator/issues/389)
and [One deploy.ps1 to run every stage](https://github.com/michael-rechani/foundry-agent-accelerator/issues/393).

`terraform/bootstrap` also grants Storage Blob Data Contributor, on the whole
state account, to the identity that applies it. That is broader than the custom
role above. The `grant_bootstrap_operator_state_access` variable (default `true`,
so no change) removes that grant once the runner path is verified; see
[Hardening options](../terraform/README.md#state-account-access).

When the runner managed identity runs platform Terraform itself, it needs
Storage Blob Data Contributor on the state container. Add its object ID to
`state_contributor_object_ids` in the private bootstrap inputs so that grant is
managed in code. Also set the platform `deployment_principal_id` to the human
operator's object ID; otherwise the runner apply moves the operator's Foundry
User grant (`deployer_foundry_user`) to the runner. Keep real object IDs in
ignored inputs only.

## Not assigned by this repository

| Who | Permission | Scope | Documented in | Needed for |
| --- | --- | --- | --- | --- |
| Platform deployer | Contributor + User Access Administrator (or equivalent) | Subscription for first apply (creates the RG); resource group afterwards. AVM telemetry is off by default (`enable_telemetry = false`); setting it `true` needs subscription-scope `Microsoft.Resources/deployments/*` | [Infrastructure prerequisites](../terraform/README.md#prerequisites) | Creating platform resources, RBAC grants, and optional AVM telemetry. |
| Approved maintenance operator (exception only) | Least-privilege blob data access (or Storage Blob Data Contributor) | State container and approved prefix | [State](../terraform/README.md#state), [GitHub state access](#github-state-access) | Temporary backend maintenance only; remove after verified handoff. |
| Lab Terraform identity | `Microsoft.App/containerApps/listSecrets/action` | Target Container App | [Terraform access](credentials.md#terraform-access) | AzureRM provider refresh of the Container App. |
| Lab Terraform identity | Resource, RBAC, and state-container access | Platform RG (plus secret scope if `agent_creation_key_secret_resource_id` is set, and subscription deployments if Front Door `enable_telemetry = true`) | [Lab prerequisites](lab-deployment.md#1-confirm-prerequisites-and-state-ownership) | Creating Lab resources, role assignments, and optional Front Door telemetry. |
| Platform deployer (`jumpbox_admin_secret` set) | Key Vault Secrets User | That Key Vault secret | [VM credentials](credentials.md#optional-virtual-machine-credentials) | Ephemeral read in `terraform/jumpbox-credentials.tf`. |
| Hosted-agent publisher (CLI user or private runner) | Foundry User (live-verified 2026-12-08; Learn also mentions Foundry Project Manager when creating RBAC) | Foundry project | [Hosted agents](../hosted-agents/README.md#1-confirm-prerequisites), [Private deployment](private-deployment.md#1-confirm-prerequisites) | Creating versions and updating endpoint routing. |
| Lab image build runner | Registry push and pull | Lab container registry | [Build the Lab image](lab-deployment.md#4-build-and-select-an-immutable-image) | Pushing images and verifying digest pulls. |
| Lab user-assigned identity (manual secret grant) | Key Vault Secrets User | Operator-key verifier secret (when `agent_creation_key_secret_resource_id` is unset) | [Enable publication](agent-creation.md#enable-publication) | Container App Key Vault reference resolution. |
| Hosted agent runtime identity | Model invocation & session storage | Foundry project | [Hosted agents](../hosted-agents/README.md#scope-and-safety-boundaries) | Provided by Foundry by default; grant extra least-privilege roles explicitly. |
| Sample index script operator (temporary) | Search Service Contributor + Search Index Data Contributor | Agent Service Search service | [Knowledge retrieval](knowledge-retrieval.md#identity-and-rbac) | Creating/loading/removing the sample index; remove immediately afterward. |
| Portal trace viewers | Monitoring Reader (and Log Analytics Reader for direct queries) | Monitoring Application Insights | [Agent monitoring](../terraform/monitoring/README.md#at-a-glance) | Viewing private traces (Foundry User shows metrics only). |
| Monitoring Terraform identity | Monitoring, project-connection, and scoped RBAC rights | Platform RG, Foundry project, Application Insights | [Monitoring deployment](../terraform/monitoring/README.md#deployment) | Creating Application Insights, connection, and publisher grants. |
| Bastion Terraform identity | Manage Bastion host, subnet, and public IP | Platform RG / management VNet | [Bastion](../terraform/bastion/README.md#existing-host-upgrade) | Creating or adopting Bastion resources. |
| Live evaluation runner | Foundry User (+ any preview feature requirement) | Foundry project; **Foundry account** when the evaluation invokes a model deployment, such as the judge | [Evaluation environment](evaluations.md#prepare-an-isolated-evaluation-environment), [Learn: evaluation permissions](https://learn.microsoft.com/azure/foundry/observability/how-to/evaluation-permissions) | Reading inventory, invoking agents/models, managing evaluators and runs. A project-only grant gives `424`/`401` when the judge scores; Foundry calls the deployment as the caller. |
| Lab user-assigned identity (quality scores on) | Foundry User | **Foundry account** (it already has it on the project) | [Quality scores](lab-evaluations.md#quality-scores-from-foundry-evaluators) | Foundry evaluators calling the judge deployment as the Lab. Add the Lab identity's principal ID to the platform's `evaluation_caller_principal_ids` and apply the platform root. Without it, quality scores show **incomplete**. |
| Review API callers | Delegated/app permission + consent + caller/client allowlists | Entra API registration | [Publication prerequisites](reference/apim-review-api.md#publication-prerequisites) | Obtaining APIM-accepted Entra tokens. |
| Lab sign-in app registration (fresh install) | Application Developer, or a tenant that lets users register apps; Cloud Application Administrator or Application Administrator to grant admin consent | Entra tenant | [Create the sign-in app registration](lab-deployment.md#create-the-sign-in-app-registration) | Creating the Lab's app registration before the `lab` stage. `./scripts/check-subscription.ps1` checks the first right. |
| Lab Entra sign-in operator (`entra_auth_enabled = true`, the default) | Entra app registration, **Assignment required?** set to Yes on the enterprise application with users or groups assigned ([steps](lab-pages-and-access.md#turn-on-entra-sign-in)), Key Vault client secret (if not secretless OIDC), creator security group membership | Entra tenant & target Key Vault secret | [Microsoft Entra sign-in](agent-creation.md#microsoft-entra-sign-in-opt-in) | Configuring EasyAuth and creator allowlists. |

## Foundry User and Foundry Project Manager

**Confirmed live on 2026-12-08:** Both publishing paths in
this repository succeed with **Foundry User** alone at Foundry project scope—no
**Foundry Project Manager** assignment is required:

- **Lab authoring (`workbench/agent_publisher.py`):** `id-foundry-workbench` with only Foundry User created, provisioned (`ready`), invoked (`200 completed`), and deleted a live test agent (`0` remaining).
- **Standalone CLI (`hosted-agents/deployment.py` / `publish_flagship.py`):** A private runner managed identity with only Foundry User created, provisioned, and promoted all four flagship agents to `active` (`100%` routing).

Both built-in roles share identical `Microsoft.CognitiveServices/*` data actions
(with the same three exclusions); Foundry Project Manager adds only control-plane
project, RBAC write/delete, and App Insights alert actions. Learn mentions
Foundry Project Manager for workflows that also assign roles to generated agent
identities, which this repository's publishers never do.

### Test whether the Lab needs Foundry Project Manager

**Status: Confirmed unnecessary on 2026-12-08.** Keep
`azurerm_role_assignment.foundry` (`Foundry User`) in `workbench/infra/main.tf`
and do not add Foundry Project Manager. The background is in the closed issue
[Record the Lab identity's two hand-made access grants and check it needs Foundry Project Manager](https://github.com/michael-rechani/foundry-agent-accelerator/issues/128).

To re-verify after an SDK or Foundry service change (with environment-owner
approval, since created agents bill until deleted):

1. Confirm the Lab identity holds only **Foundry User** on the Foundry project.
2. Create one test agent in the Lab, invoke it (`POST /api/reviews`), and delete it.
3. Confirm `0` created agents remain in the Lab and Foundry.

If publication returns [`operator_permissions_required`](agent-creation.md#troubleshooting)
after an RBAC change, wait 15 minutes for role propagation and retry once.

## Least-privilege guidance

[`terraform/runner-plan-access`](../terraform/runner-plan-access/README.md) adds
**Reader only** on the runner RG, management VNet, and NAT gateway (no resource
writes or RBAC rights; runner VM identity receives none).

- Use managed identity for every runtime principal.
- Scope every grant to the narrowest resource (`listSecrets` on one Container App; Key Vault Secrets User on one secret; Foundry Agent Consumer on each target specialist agent; Cosmos SQL role on one container).
- Remove temporary deployment/index-load grants immediately after verification.
- Grant temporary VM runner roles **before** starting the VM (managed-identity tokens cache up to 24h; deallocate and start to refresh).
- Give each hosted agent's own identity only the data-plane roles it actually uses.

## Unconfirmed items

- **Coordinator agent-scope grant:** Whether Foundry's default agent access already permits same-project agent calls and whether ARM accepts agent-scope `azapi_resource.coordinator_agent_consumer` (`coordinator_agent_access` stays off by default; project-scope Foundry Agent Consumer is Learn's documented fallback).
- **Cosmos DB AVM role symptoms:** Learn lists Cosmos DB Operator and Built-in Data Contributor without naming failure symptoms.
- **Storage Account Contributor on project SMI:** Mentioned in Learn's standard setup but not assigned by AVM `0.14.0`.
- **Built-in roles for Lab/Bastion/monitoring operators:** Scopes are confirmed from source; guides don't prescribe a single built-in role.
- **Azure role names:** Names can change in Azure's catalog; GUIDs remain stable.

## Related content

- [Lab diagnostics & troubleshooting](lab-diagnostics.md) · [Credentials and protected state](credentials.md)
- [Infrastructure](../terraform/README.md) · [The Lab](../workbench/README.md) · [Hosted agents](../hosted-agents/README.md) · [Agent monitoring](../terraform/monitoring/README.md)
