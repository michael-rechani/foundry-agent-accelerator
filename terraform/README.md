# Microsoft Foundry Terraform deployment

[Home](../README.md) / Infrastructure

The platform infrastructure for the Microsoft Foundry hosted agent samples. The
`terraform/` root deploys Foundry and its shared private services. The Lab,
Azure Bastion, and agent monitoring each deploy from their own Terraform roots,
with their own protected state files.

- **Platform root:** the Azure Verified Modules (AVM)
  [`Azure/avm-ptn-aiml-ai-foundry/azurerm`](https://registry.terraform.io/modules/Azure/avm-ptn-aiml-ai-foundry/azurerm/latest)
  pattern module deploys the Foundry account and project, model deployment,
  Agent Service capability host, and the supporting services the standard Agent
  Service setup needs.
- **Optional gateway:** the AVM
  [`Azure/avm-res-apimanagement-service/azurerm`](https://registry.terraform.io/modules/Azure/avm-res-apimanagement-service/azurerm/latest)
  module, pinned to 0.9.0.
- **Names:** the account is
  `foundry-hosted-agents-<base>-<environment>-<unique>`, and the project is
  `hosted-agents-<environment>`.

For how this relates to Microsoft's baseline and landing-zone designs, see the
[Terraform-first architecture guide](../docs/architecture-assessment.md#terraform-first-deployment).
The official baseline chat sample uses Bicep. This repository keeps its
Terraform implementation instead of deploying a second foundation.

## At a glance

| Area | Terraform root | State guidance | What it deploys |
| --- | --- | --- | --- |
| State backend | `terraform/bootstrap/` | Local first, then `ai-foundry/bootstrap.tfstate` | The private state storage account, container, private endpoint and DNS. Run once, first. See [its guide](bootstrap/README.md). |
| Platform infrastructure | `terraform/` | `ai-foundry/<environment>.tfstate` | Foundry account and project, model deployment, Agent Service capability host, private workload services, diagnostics, and optional jumpbox or Azure API Management (APIM). |
| The Lab | `workbench/infra/` | `ai-foundry/workbench-dev.tfstate` | The browser app, backend, registry integration, history storage, and alert delivery described in the Lab guide. |
| Bastion | `terraform/bastion/` | `ai-foundry/bastion-dev.tfstate` | The dedicated Standard Azure Bastion host, `AzureBastionSubnet`, and static public IP for browser-based private access. |
| Agent monitoring | `terraform/monitoring/` | `ai-foundry/monitoring-dev.tfstate` | Workspace-based Application Insights and private trace routing for metadata-only hosted agent monitoring. |
| CI runner | `terraform/runner/` | `ai-foundry/runner-dev.tfstate` | The private Ubuntu VM for approved main-only GitHub jobs, with a subnet on the existing management VNet and its NAT gateway. PR validation remains GitHub-hosted. Needs `approve_shared_egress`. |
| Identity | `terraform/identity/` | `ai-foundry/identity-dev.tfstate` | The Entra apps, federated credentials, roles and GitHub environments the Lab deploy and library recording workflows use. Applied by someone with Entra and repo admin rights. See [its guide](identity/README.md). |
| State access | `terraform/github-state-access/` | `ai-foundry/state-access-dev.tfstate` (adoption pending) | The dedicated OIDC blob-only identity and main-only approval environment for the private backend check. No infrastructure deployment rights. See [its guide](github-state-access/README.md). |
| Runner planning access | `terraform/runner-plan-access/` | `ai-foundry/runner-plan-access-dev.tfstate` | Three scoped Reader assignments for runner planning, adopted by an import-only GitHub job. No Azure resource writes or Entra/GitHub administration rights. See [its guide](runner-plan-access/README.md). |

`deploy.ps1` uses Terraform defaults and creates missing ignored input files in each
root. `-BaseName` and `-Environment` set naming in new platform inputs; existing
input files are never overwritten.
For a **new installation only**, the [offline low-cost preparation](../docs/lab-deployment.md#fresh-install-low-cost-profile)
writes explicit JSON inputs for Basic Search, the default Model Router (or a
fixed standard model with `-DisableModelRouter`), and an operator-supplied
budget/recipient. Existing defaults and installations are unchanged. Backend
selection is explicit; automatic state migration is forbidden.
The [fresh-install gates](../docs/lab-deployment.md#fresh-install-approval-and-acceptance-gates)
separate installed infrastructure from working agents, authoring and demo readiness.

## In this guide

- [Deployment order](#deployment-order)
- [Prerequisites](#prerequisites)
- [Region preference](#region-preference)
- [Private access](#private-access)
- [Optional administration resources](#optional-administration-resources)
- [Existing deployments](#existing-deployments)
- [Diagnose the existing platform Router plan](#diagnose-the-existing-platform-router-plan)
- [Coordinator agent access](#coordinator-agent-access)
- [API Management gateway](#api-management-gateway)
- [Foundry safety guardrails](#foundry-safety-guardrails)
- [Local validation](#local-validation)
- [Deploy](#deploy)
- [State](#state)
- [Outputs](#outputs)
- [Separately scoped production considerations](#separately-scoped-production-considerations)
- [Related content](#related-content)

## Deployment order

Deploy each root from its own directory, with its own backend configuration and
state key. Don't reuse the platform state for the Lab, Bastion, or monitoring.

```mermaid
flowchart TD
    A["Confirm subscription and quota"] --> B["Platform root: terraform/"]
    B --> C["Publish prebuilt agents: hosted-agents/"]
    B --> D["Deploy the Lab: workbench/infra/"]
    B --> E["Optional Bastion root: terraform/bastion/"]
    C --> F["Optional monitoring root: terraform/monitoring/"]
    D --> G["Verify private access"]
    E --> G
    F --> G
```

Follow this order for a new environment, or run `./deploy.ps1` to do it in one
command (see [Deploy the Lab](../docs/lab-deployment.md#deployment)):

1. For a new subscription, deploy `terraform/bootstrap/` once to create the
   private state backend and the shared blob DNS zone.
2. Deploy the platform root in `terraform/`, setting `blob_private_dns_zone_id`
   to bootstrap's output. For first-run private access, use the
   [staged bootstrap procedure](bootstrap/README.md#fresh-subscription-staged-private-access):
   initial local state, management peering/DNS, then reviewed remote-state
   migration from a private host. Existing platforms retain their DNS ownership
   until the [explicit adoption](bootstrap/README.md#adopt-an-existing-platform).
3. Publish the prebuilt agents from `hosted-agents/` after the platform outputs
   are available.
4. Deploy the Lab from `workbench/infra/` with its separate state key.
5. Deploy `terraform/bastion/` only when operators need dedicated browser-based
   access through Azure Bastion.
6. Deploy `terraform/monitoring/` only after the metadata-only agent rollout is
   complete and the trace destination is approved.

## Prerequisites

See [tool versions and upgrades](../docs/tool-versions.md) for
version checks and installation troubleshooting.

- Terraform 1.16.4 or a later 1.16 patch release.
- Azure CLI authenticated to the target tenant.
- Contributor and User Access Administrator, or equivalent permissions.
- Model availability and quota in the target region.
- Network connectivity to the deployed virtual network, such as VPN or
  ExpressRoute, for software development kit (SDK) access after public endpoints
  are disabled.
- A pre-created, secured Azure Storage account and blob container for remote
  state, with private access and Storage Blob Data Contributor for the operator
  on that container. The [`bootstrap/`](bootstrap/README.md) root creates this
  for a new subscription. The platform root doesn't create its own backend.

> [!IMPORTANT]
> This isn't a minimal-cost configuration. Applying it creates billable Azure
> resources. Review regional pricing, quota, and a saved plan before approving
> deployment. Agent publication and live model calls need separate approval.

Confirm the selected subscription before deployment:

```powershell
az account show --query "{name:name,id:id,tenantId:tenantId}" --output table
```

Set that subscription ID yourself. The configuration requires an ID in the
variables so a changed Azure CLI default can't redirect a deployment.

## Region preference

The tracked `region-preferences.tf` file defines the default deployment order.
West US 3 (`westus3`) is Priority 1 — the single-region default for the
platform, shared management VNet/NAT and CI runner (`jumpbox_location`),
optional API Management (`api_management_location`), and the ZRS Terraform
state backend (`terraform/bootstrap/`). North Central US (`northcentralus`)
remains supported as Priority 2 for LRS/non-VM-runner setups. Check model
availability, Agent Service support, Search capacity, provider registration,
and Azure Policy in the target subscription before choosing a region. The list
is configuration only. It doesn't guarantee capacity.

| Preference | Region | Storage replication | Cosmos DB paired region |
| --- | --- | --- | --- |
| 1 | West US 3 (`westus3`) | `ZRS` | None for development |
| 2 | North Central US (`northcentralus`) | `LRS` | None for development |
| 3 | South Central US (`southcentralus`) | `ZRS` | North Central US |
| 4 | West US (`westus`) | `ZRS` | None for development |

Azure AI Search physical capacity is dynamic, and its quota API can't guarantee
it. Override the default for a specific deployment with
`-var="location=northcentralus"`. Subscription-specific tfvars remain ignored.
The preference profile also selects region-compatible storage replication and
Cosmos DB topology. Cosmos uses the selected workload region as its primary
region.

Changing regions isn't an automatic migration. Review account topology changes
and resource replacements separately. Deletion protection blocks replacement of
protected accounts, so don't remove it just to make a plan succeed. Resource
groups keep their original location metadata to avoid cascading deletion.

## Private access

Use an authorized execution environment with private Domain Name System (DNS)
resolution and routing to the Foundry data plane and remote state backend. Azure
Resource Manager (ARM) connectivity alone isn't enough. Keep public access
disabled and use scoped managed identities.

Necessary secrets belong in Key Vault, not ordinary Terraform attributes. See
the [credential guidance](../docs/credentials.md) for runtime access, protected
state, and credential recovery requirements.

## Optional administration resources

For agent activity in the Foundry portal, use the separate
[private agent monitoring stack](monitoring/README.md). Account diagnostic
settings alone don't supply project-linked Application Insights traces.
Complete its metadata-only agent rollout before enabling the project connection.

The Windows admin virtual machine (VM) and optional management network address
translation (NAT) egress are disabled by default. Foundry itself doesn't need
them. The shared management virtual network (VNet), subnet, peering, and DNS
links are defined in `management-network.tf` and remain enabled for the Lab.
Set `enable_management_network = false` only when you don't need that network.
Enabling the VM or APIM also enables the network.

To provision outbound NAT egress for the management VNet without creating a
Windows jumpbox VM or local Windows administrator account (for example, to
support the optional [self-hosted CI runner](runner/README.md) on a fresh
zero-jumpbox installation), set `enable_management_nat_gateway = true` and
`approve_management_egress_public_ip = true`. That provisions only the
Standard NAT gateway (`nat-jumpbox-<base_name>-<environment>`) and its static
Standard public IP (`pip-jumpbox-egress-<base_name>-<environment>`), exports
its name via the `management_nat_gateway_name` output, and leaves `snet-jumpbox`
and all Windows VM resources unprovisioned. It requires the management VNet to
be enabled (`enable_management_network = true`, `enable_jumpbox = true`, or
`enable_api_management = true`) and does not require
`approve_jumpbox_admin_account = true` or `jumpbox_admin_secret`.

> [!IMPORTANT]
> Outbound management NAT egress creates a static public IP address (inbound
> access remains disabled). Terraform refuses to plan with
> `enable_management_nat_gateway = true` until you approve it with
> `approve_management_egress_public_ip = true` (or legacy
> `approve_jumpbox_egress_public_ip = true`).
>
> Enabling `enable_jumpbox = true` adds both that static public IP address for
> outbound NAT egress (the VM has no inbound public address) and a local
> Windows administrator account. Terraform refuses to plan with
> `enable_jumpbox = true` until you approve each with
> `approve_jumpbox_egress_public_ip = true` and
> `approve_jumpbox_admin_account = true`. Set them only after that approval.
> Existing deployments that already run the VM must set both once; doing so
> changes no resources, and existing Terraform resource addresses and names are
> preserved with zero state drift.

An enabled VM shuts down and deallocates nightly at 03:00 UTC, without
notifications. Set `jumpbox_auto_shutdown = { time = "1900", timezone =
"Pacific Standard Time" }` to change the schedule, or `null` to remove it.
Start the VM again before using it as a private runner.

APIM can use the shared management network without enabling the VM. Its region
must match `jumpbox_location`, which selects that network's region and defaults
to West US 3 (`westus3`) for single-region deployments. Existing Terraform
addresses and network names are retained for compatibility.

For dedicated browser-based access, the separate
[Standard Bastion stack](bastion/README.md) can adopt an existing Developer host
and upgrade it without changing the VM or platform resources. The Bastion root
uses its own protected state key and incurs continuous Bastion charges. Applying
this parent configuration doesn't enable Bastion. The Bastion root requires
`approve_bastion_public_ip = true` for the same reason. Standard Bastion needs a
static public IP.

For a new VM, pre-provision a strong Windows administrator password in an
accessible Key Vault. Set `jumpbox_admin_secret` to the vault resource ID, secret
name, and a specific secret version. Don't supply the password in tfvars, CLI
arguments, or ordinary Terraform data sources. The deployment identity needs
private DNS and routing to the vault and permission to read that secret.
Terraform reads it ephemerally and passes it only through AzAPI write-only
fields, without exporting secret responses.

Keep the pinned version unchanged during ordinary applies. A version change
requests a credential update in both the VM and access extension. This update
isn't atomic. Retain an independent recovery channel and the prior vault version
until login is verified. After a partial failure, inspect each consumer before
retrying. Use the same pinned version to avoid generating a different password
during recovery. Verify create, unchanged apply, rotation, and failure recovery
on disposable resources before using this path for a real deployment.

For an existing VM, set `enable_jumpbox = true` and preserve its disk ID, name,
size, and storage type in `jumpbox_existing_os_disk` in ignored deployment
inputs. The default `create_option = "FromImage"` preserves an image-provisioned
VM's configuration. Use `create_option = "Attach"` for a VM booting a retained
specialized Windows disk. This omits the image and OS provisioning profile and
retains the disk's existing login.

A new VM uses the newest Windows Server 2025 image, because `jumpbox_image_version`
defaults to `latest`. To stop a later image from changing what a rebuild produces,
set it to an exact version. For a VM that already exists, use the version it runs
now, which `az vm show --query storageProfile.imageReference.exactVersion` reads
without changing anything. Review a plan first. Azure can reject or replace a VM
whose image reference changes, and the VM has `prevent_destroy`, so stop if the
plan shows anything beyond that one value. The input is ignored for
`create_option = "Attach"`, which omits the image.

Leave `jumpbox_admin_secret` null to leave credentials under external Key Vault
administration and omit the VMAccessAgent extension. If an extension is already
tracked, reconcile its ownership before changing this input. Don't bypass its
destruction guard. Recreating a VM changes its system identity; reconcile role
assignments and Terraform state before the next apply.

## Existing deployments

Before adopting this configuration, preserve existing names with
`cosmosdb_account_name` and `agent_storage_account_name`. The storage override
also determines the Blob endpoint and connection names. Verify these match the
existing resources before applying. The naming defaults are for fresh
installations.

This is steady-state configuration, without one-time resource ownership scripts.
An existing state must already use the resource addresses declared here. Stop if
a plan attempts to recreate an existing service or destroy an older owner.
Resolve that installation's state separately. Preserve state and protected
backups.

Earlier versions gave the deployer Key Vault Secrets Officer on the Agent
Service Key Vault by default. To keep it, set
`deployer_key_vault_secrets_officer = true`. The plan then shows no change.
Otherwise the next apply deletes that role assignment. It doesn't delete any
secret. See [Deployer Key Vault access](../docs/permissions.md#deployer-key-vault-access).

Earlier versions didn't give the Foundry project's managed identity Foundry
User on the Foundry resource, which [live evaluation](../evaluations/README.md)
runs need. The next apply adds `azurerm_role_assignment.project_foundry_user`.
If you already granted that role by hand, the apply fails because the
assignment exists. Import it first with
`terraform import azurerm_role_assignment.project_foundry_user <role assignment ID>`,
or delete the manual assignment. Role assignments can't be updated in place, so
if the manual one has a description, the import plan replaces it. Clear the
description first to import without a change.

The next apply also updates the agent storage account in place to admit the
Foundry project as a resource instance, so live evaluation can store results.
It doesn't change public network access. A rule already added by hand for the
same project ID produces no change.

### Diagnose the existing platform Router plan

The manual
[`Diagnose private platform Router plan`](../.github/workflows/check-platform-router-plan.yml)
workflow prepares a full, normally refreshed plan for the existing dev platform
on the private GitHub runner. It is a diagnostic only: it cannot apply,
publish agents, change the Lab, grant permissions, or start the runner. A clean
plan is not approval for deployment. Live rollout remains tracked in #522.

Before a separately approved run:

1. Review and merge the workflow and Router configuration to `main`. Coordinate
   the merge with the automatic Lab image workflow; merging workbench changes can
   also roll out a new image.
2. Reuse the protected `TF_LAB_PLAN_CONFIG` secret described in the
   [Lab plan runbook](../docs/lab-deployment.md#diagnose-the-existing-lab-plan).
   Set the protected `TF_PLATFORM_INPUT_BLOB` secret to the confirmed canonical
   platform tfvars blob's path relative to `ai-foundry/`, such as
   `platform/example.tfvars.json`. The example is not a known deployed path.
   The workflow reads this existing blob; it does not create or modify inputs.
3. Confirm that the protected inputs explicitly set `deployment_principal_id`
   to the existing platform deployer recorded in state. Otherwise planning under
   the state identity could propose unrelated role replacements. The diagnostic
   stops if the IDs do not match. It also stops before planning if the configured
   jumpbox would require reading its Key Vault secret; that access needs separate
   review, not an automatic new grant.
4. Review and separately approve the least-privileged, temporary read permissions
   required by the **full platform refresh**. The state identity's existing
   runner Reader grants are not platform deployment permissions and may not be
   sufficient for this plan. Do not silently add deployment, secret-access, or
   role-assignment permissions to the state-only identity.
5. Separately approve starting the private runner, which incurs compute cost,
   dispatch the workflow from `main`, and approve its `terraform-state`
   environment gate. Never use public access or a different identity as a
   fallback.

The diagnostic stages the checked-in platform source, verifies that the state
identifies a Foundry account in the approved subscription, requires the
reviewed `lab-baseline` Foundry RAI policy (`terraform/guardrails.tf`) and
default Router inputs (allowing configured fixed model deployments only to stay
unchanged or adopt `lab-baseline`), and checks the preview capability output
against the planned model inputs. It rejects imports, unrelated
managed-resource changes, other deferred reads, unrelated output changes, drift,
and nonpassing checks. The previously paused jumpbox disk and dependent role changes in #485 are not
authorized by a Router plan and must be resolved separately. The report contains
only fixed labels and action counts; raw plans, state, inputs, and provider
diagnostics stay private and are cleaned from the run's scratch directory.

Terraform's backend lease temporarily changes state lock metadata and can create
retained blob versions even when state contents are unchanged. The diagnostic
checks the state contents and post-lock metadata, and the input contents and
version, before accepting its result. A Router readback may be deferred until an
eventual apply; neither a plan nor management-plane readback verifies inference.
The separate deployment identity, guarded apply, Lab configuration change, and
live verification still require review.

### Adopt an existing backend private endpoint

The existing Lab backend is not a fresh-subscription bootstrap deployment. Its
shared storage account/container remain external, and its blob DNS zone and
workload/management links already belong to the platform state. Do not deploy a
second backend or move that zone merely to match the bootstrap layout.

To adopt only the existing Lab-specific state backend private endpoint, retain
this input in the installation's protected platform tfvars:

```hcl
terraform_state_private_endpoint = {
  id                 = "/subscriptions/<subscription-id>/resourceGroups/<platform-rg>/providers/Microsoft.Network/privateEndpoints/pe-foundry-tfstate"
  storage_account_id = "/subscriptions/<subscription-id>/resourceGroups/<state-rg>/providers/Microsoft.Storage/storageAccounts/<state-account>"
  tags               = {}
}
```

Null is the default and does not create or import an endpoint. When enabled,
the platform imports `azurerm_private_endpoint.terraform_state[0]` using the
exact supplied ID. It preserves the endpoint name, `tfstate-blob` automatic
connection, `blob` subresource/zone group, existing workload endpoint subnet
and effective blob DNS zone. Explicit empty tags preserve the existing
untagged endpoint rather than adding platform tags. The shared storage
account and container are not imported or created.

From an approved private Terraform host, initialize the **existing**
`ai-foundry/dev.tfstate` backend and use the installation's existing reviewed
inputs. Generate and inspect a saved full-root plan. For this adoption, require
**one import, zero infrastructure creates, changes or destroys**. Root output
additions may update state metadata only. Stop for unexpected drift; do not
hide it with targeting, disabled refresh or ignored attributes. Apply only
that reviewed plan after approval, then require a fresh no-changes plan.
Keep raw plans, state and sensitive inputs on the protected private host,
never in GitHub or ordinary logs.

The input must remain enabled in every subsequent platform plan. The
endpoint has `prevent_destroy`; omitting the input after adoption must not be
used to remove the endpoint through which Terraform reaches its own backend.
Its nested DNS zone group and automatically registered A record do not need
separate AzureRM import addresses. See #389 and #392 for the live inventory
and reconciliation evidence.

## Coordinator agent access

`coordinator_agent_access` is off by default. When set, Terraform assigns
Foundry Agent Consumer to the review coordinator's agent identity on each
specialist agent, not on the whole project. Foundry creates that identity when
the coordinator is first deployed, so Terraform can't look it up. Copy the
`Agent identity principal ID` that the hosted-agent deployer prints for the
coordinator:

```hcl
coordinator_agent_access = {
  principal_id = "<orchestrator agent identity principal ID>"
  # Optional. Lists the downstream hosted agents this principal may invoke.
  specialist_agents = ["finance-contract-control-agent", "document-intake-agent"]
}
```

List the downstream agents from your [agent profile](../docs/agent-profiles.md)
if you use multi-agent delegation. The identity running Terraform needs permission to create role
assignments. The [prerequisites](#prerequisites) include User Access
Administrator, which per Microsoft Learn
[manages user access to Azure resources](https://learn.microsoft.com/azure/role-based-access-control/built-in-roles/privileged#user-access-administrator).
See
[coordinator agent access](../docs/permissions.md#coordinator-agent-access) for
the first-deployment order and what's still unconfirmed.

## Knowledge search access

`knowledge_search_access` is off by default. When set, Terraform assigns Search
Index Data Reader to a hosted agent's runtime identity on one index of
the Agent Service Search service, not on the service. Retrieval is off by
default, so an environment that doesn't use the
[knowledge-search pilot](../docs/knowledge-retrieval.md) doesn't need it. As with
multi-agent delegation, Foundry creates the identity when the agent is first deployed,
so copy the `Agent identity principal ID` that the hosted-agent deployer prints
for your hosted agent (for example `customer-support-escalation-agent`):

```hcl
knowledge_search_access = {
  principal_id = "<hosted agent identity principal ID>"
  # Optional. Defaults to the pilot's index.
  index_name = "lab-sample-policy-guidance"
}
```

Terraform doesn't create the index. Prepare the index first from the private
network (see [Knowledge retrieval](../docs/knowledge-retrieval.md)). It needs
`enable_agent_service = true`. An environment that already has the grant made
by hand must [import it](../docs/permissions.md#adopt-the-knowledge-search-grant)
before you set the variable.

The [knowledge search add-on package](../addons/knowledge-search/DEPLOY.md) holds a draft module for the
same grant, with a plan check and a runbook. It isn't wired into this root. Don't use both for the same
index.

## API Management gateway

Set `enable_api_management = true` and provide
`api_management_publisher_email` to create a one-unit Standard v2 Azure API
Management service. Its region comes from `api_management_location`, which
defaults to West US 3 (`westus3`). The variable's validation in `variables.tf`
allows only West US 3 (`westus3`), North Central US (`northcentralus`), South
Central US (`southcentralus`), and West US (`westus`). The value must also
equal `jumpbox_location`; see
[Optional administration resources](#optional-administration-resources). APIM
uses a dedicated delegated subnet in the management virtual network and reaches
private agent backends across the global peering connection. Its
system-assigned managed identity receives Foundry User on the primary project,
so APIM policies can use Microsoft Entra ID authentication instead of storing
Foundry keys.

APIM is the governed client-facing entry point for APIs published there. It
provides a stable endpoint for authentication, quotas,
rate limits, policy, versioning, and observability. Trusted internal agents can
continue calling other agents directly with managed identity when gateway policy
isn't required. The configuration creates the service but doesn't publish a
placeholder API. The opt-in coordinator API and policy are implemented. Enable
them only after the backend and caller authorization are verified.

The gateway uses Standard v2 because it supports outbound virtual network integration to
the private backends. The gateway remains publicly reachable for clients, and
the integration subnet isn't an inbound private endpoint. Management-plane
public network access also remains enabled so Terraform and portal operations
work without a separate private management endpoint.

> [!IMPORTANT]
> Because the gateway is public, Terraform refuses to plan with
> `enable_api_management = true` until you also set
> `approve_public_api_management = true`. Set it only after approving public
> exposure for this gateway. Existing deployments that already run APIM must set
> it once; doing so changes no resources.

> [!IMPORTANT]
> Standard v2 is billed continuously, even with no API traffic. Set
> `enable_api_management = false` in environments that don't need the gateway.
> This configuration excludes Azure Managed Redis and APIM semantic caching
> because they're separate recurring-cost resources and agent-to-agent
> communication doesn't need them.

After apply, inspect the deployed gateway with:

```powershell
terraform -chdir=terraform output -raw api_management_name
terraform -chdir=terraform output -raw api_management_id
terraform -chdir=terraform output -raw api_management_gateway_url
```

### Optional review API

After deploying and testing a coordinator, configure `review_api` to select its
named endpoint and a specific Microsoft Entra ID audience, caller object IDs, and
client app IDs. The default is null, so no API is published. See the
[publication runbook and acceptance gates](../docs/apim-review-api.md).

Run `python -m unittest scripts/terraform/test_review_api_validation.py -v` for
isolated input validation and rendered policy checks. These tests don't contact
Azure or validate the live gateway.

## Foundry safety guardrails

[`guardrails.tf`](guardrails.tf) defines the repository-managed Foundry
Responsible AI (RAI) policy `lab-baseline` using the AzAPI provider
(`Microsoft.CognitiveServices/accounts/raiPolicies@2024-10-01`) because the
pinned AzureRM RAI policy resource requires a severity threshold on binary
filters such as `Jailbreak`.

`lab-baseline` extends `Microsoft.DefaultV2` in `Blocking` mode with explicit
rules:

- **Harm categories (`Hate`, `Sexual`, `Selfharm`, `Violence`):** `Medium`
  severity threshold with blocking enabled on both `Prompt` and `Completion`.
- **Direct prompt attacks (`Jailbreak`):** binary blocking enabled on `Prompt`.

Every Terraform-managed model deployment binds `lab-baseline` through
`rai_policy_name`:

- The primary deployment and every entry in `additional_model_deployments` in
  [`main.tf`](main.tf).
- The default Model Router deployment in [`model-router.tf`](model-router.tf)
  and [`modules/model-router/main.tf`](modules/model-router/main.tf).

Referencing `azapi_resource.foundry_rai_policy.name` orders Terraform to create
the Foundry account first, then `lab-baseline`, and then the model deployments
without dependency cycles.

**Known limitations and scope boundaries:**

- **Model and region support:** Foundry content-filter and prompt-attack support
  varies by model and region. Verify Azure support before adding new models or
  changing regions.
- **Indirect prompt injection:** Deployment-level content filters and direct
  `Jailbreak` blocking do not automatically cover indirect prompt injection
  carried in retrieved documents or tool results.
- **Separate authorization controls:** Safety policies do not replace human
  approval, least-privilege identity, or per-tool authorization.
- **No unguarded runtime fallback:** The Lab surfaces Foundry content-filter
  blocks distinctly (`content_filtered`, HTTP 400) rather than retrying through
  an unguarded model or path.
- **Live verification (`#482`):** Offline contract and dependency-graph tests
  verify the policy definition and bindings without Azure. Live inventory and
  fictional-data probes on the `westus3` dev Foundry account confirmed
  `model-router` is bound to `lab-baseline`, benign medical/injury phrasing
  completed (`HTTP 200`), direct jailbreak and embedded override prompts were
  blocked (`HTTP 400`, `content_filtered`) in API and Chat UI without unguarded
  fallback, and an indirect attachment-footnote injection on the hosted
  coordinator was resisted by instructions rather than a deployment filter
  ([governance](../docs/governance.md)). Re-run live checks whenever adding new
  models, changing regions, or enabling new tool/retrieval paths.

## Local validation

Run from the repository root:

```powershell
terraform -chdir=terraform init -backend=false
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform validate
terraform -chdir=terraform test
python -m unittest discover -s scripts/terraform -p 'test_*.py' -v
terraform -chdir=terraform/modules/model-router init -backend=false
terraform -chdir=terraform/modules/model-router test
```

Set `TERRAFORM_BIN=<path-to-terraform>` for the Python suites in
`scripts/terraform/` (or pass `-TerraformCommand <path-to-terraform>` to
remaining PowerShell helpers) when the required version isn't on PATH. The
offline suites in `scripts/terraform/` and the `tests/` directories check
publisher inputs, review API authorization inputs and rendered policy XML,
private presenter mode, shared blob DNS ownership, Entra/GitHub identity
boundaries, RAI policy settings and dependency ordering, zero-jumpbox
management NAT egress gating and approvals, and Model Router bindings without
deployment state or Azure resources. CI runs the same checks and validates each
Terraform root.

Configuration validation and mocked offline tests don't replace live Azure
behavior checks. Use the credential guide's disposable-resource checks before
relying on a new credential path.

### Downloaded-module deprecation notices

Don't edit files under `.terraform/modules` to remove editor warnings. They're
downloaded dependencies, not repository source. Edits would be lost on a fresh
initialization and would make local validation differ from CI.

The pinned Foundry pattern module `0.11.3` includes storage module `0.6.9`, whose
customer-managed-key resource uses deprecated `key_name`, `key_vault_id`, and
`key_version` arguments. These can appear in the editor even though this
configuration passes an existing storage account ID and doesn't instantiate
that module's storage creation path. Terraform validation can also report the
upstream Cosmos module's deprecated `local_authentication_disabled` output.

Check the [Foundry module registry](https://registry.terraform.io/modules/Azure/avm-ptn-aiml-ai-foundry/azurerm/latest)
for releases that address these warnings. The fix belongs in the upstream
dependency, not the test fixture or a provider downgrade. Keep validation enabled
and review any module or provider upgrade with the offline tests and a deployment
plan. Don't change encryption, authentication, or resource ownership just to
silence warnings.

## Deploy

Run commands from the repository root in one PowerShell session, after checking
the [prerequisites](#prerequisites). Each command must succeed before you
continue. Terraform provisions infrastructure. Publishing agent code and
building the Lab image are separate operations. This operator walkthrough isn't
part of the [short demonstration](../docs/demos.md).

### 1. Configure inputs and state

Create or review the ignored `terraform.tfvars` file in this directory. For a
new environment, replace the placeholder and choose names and a supported region:

```hcl
subscription_id       = "<workload-subscription-id>"
base_name             = "aifnd"
environment           = "dev"
location              = "westus3"
enable_api_management = false
```

Leave the `approve_*` inputs at their `false` defaults unless you're enabling
the matching optional piece and have approved its public exposure.

Review [all input defaults](variables.tf), especially model capacity, network
ranges, and optional resources.

Model Router is deployed exclusively by default (`model-router` `2025-11-18`,
with `model_deployment = null`) using a `balanced` route across 21
cost-controlled models in `variables.tf` that require zero extra Foundry
deployments and stay at or below the `gpt-4.1` cost tier (`<= $2.00` input and
`<= $10.00` output per 1M tokens), allowing simple and medium turns to route to
lower-cost models. Higher-cost or superseded models, Anthropic Claude models
(which require separate Foundry deployments), Fireworks models and unentitled
models (not registered on the Lab subscription), and retired models (`o4-mini`)
are excluded by default. New hosted-agent versions use Model Router when
published with the standard deployment inputs; already-published versions do not
change until republished, and the Lab keeps its existing prebuilt-agent budget
declarations until each hosted version is republished.

Fixed model deployments are opt-in. Set `model_deployment` only if you
intentionally want a standalone fixed-model deployment alongside or instead of
Model Router, or add `additional_model_deployments` keyed by deployment name to
let [agents created in the Lab](../docs/agent-creation.md#how-the-lab-picks-a-model)
use a different fixed model for each kind of work. Check regional availability
and quota first:

```hcl
additional_model_deployments = {
  "gpt-5.4"      = { name = "gpt-5.4", version = "2026-03-05", capacity = 10 }
  "gpt-5.4-mini" = { name = "gpt-5.4-mini", version = "2026-03-17", capacity = 10 }
}
```

Each entry defaults to the `OpenAI` format and the `GlobalStandard` SKU, which
bills per token rather than for idle capacity. Don't overwrite an existing
environment's values or reuse another deployment's names and state. Check other
automatically loaded variable files and remove unintended command-line overrides.

To change the Router subset or route, override `model_router_deployment` with a
nonempty `models` list of `{ format, name, version }` entries. Set it to `null`
only when intentionally disabling Router (alongside an explicit
`model_deployment` or `additional_model_deployments`). Check
[supported models, regional availability, and quota](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/model-router)
before applying.
After a successful apply, `model_router_deployment_name` contains its name and
`model_deployment_names` includes it.

The `model_preview_encrypted_reasoning` output records which configured
deployments should omit encrypted reasoning in stateless Lab previews. It
includes the known `gpt-4.1` and `gpt-4.1-mini` versions and includes
`"model-router"` only when its entire configured subset contains those versions.
Because the default 21-model Router subset includes reasoning and other models
beyond `gpt-4.1` and `gpt-4.1-mini`, `model_preview_encrypted_reasoning` omits
`"model-router"` by default and leaves mixed or unknown subsets unclassified.
The output follows the declared configuration, not live
inference; see [tool-enabled previews](../docs/agent-creation.md#tool-enabled-previews-and-encrypted-reasoning)
for overrides and verification. Hosted agents use a separate, default-off
`hosted_agent_encrypted_reasoning` Lab input; the preview output does not enable
it. See [tool-enabled hosted agents](../docs/agent-creation.md#tool-enabled-hosted-agents-and-encrypted-reasoning)
before opting in for a verified deployment.

The Lab reads the Router and preview outputs through `platform_state` and uses
Router for new agents. Set `agent_creation_model` to an existing deployment
such as `gpt-4.1` to use a fixed model for new agents
without a profile-specific choice. If Router is explicitly disabled, the Lab
uses the primary fixed deployment instead. If configured platform state contains
neither model output, or a present Router output is invalid, the Lab plan requires
an explicit `agent_creation_model` or refreshed platform outputs instead of
assuming a deployment exists. After a prebuilt hosted agent is republished and
its active model is verified, set that Lab agent's entry in
`prebuilt_agent_models` to its actual deployment name. This
changes admission budgeting only; it does not switch the hosted agent. Unlisted
agents keep their `agents.json` declarations. The Router can select its
underlying model internally, so fixed-model limits cannot account for that
choice; Router requests are subject to the Lab's global caps unless you
configure an explicit limit for the Router deployment.

Terraform checks the returned management-plane routing mode and model list,
ignoring order but rejecting duplicates or missing or extra models. A failed
apply can leave a deployment using a different or unrestricted model set. Do
not send requests to it until its settings are corrected and verified. The
[documented custom-routing example](https://learn.microsoft.com/azure/foundry/openai/how-to/model-router#configure-custom-settings-with-the-rest-api)
uses a preview PUT. Microsoft's [2025-12-01 API definition](https://github.com/Azure/azure-rest-api-specs/blob/main/specification/cognitiveservices/resource-manager/Microsoft.CognitiveServices/CognitiveServices/Deployment.tsp)
models update as tags and SKU only, not routing; the [official custom-routing
example](https://learn.microsoft.com/azure/foundry/openai/how-to/model-router#configure-custom-settings-with-the-rest-api)
sends routing in the deployment PUT. This module therefore sends routing only
in that documented PUT and retains a strict fresh management-plane readback.
This is a code-contract correction, not a verified live-service fix: [an
unreproduced provider issue](https://github.com/Azure/terraform-provider-azapi/issues/1136)
reports PUT routing silently ignored. If readback fails, the deployment may
still exist with a different or unrestricted model set; do not use it until
corrected and verified. Review a private-runner recovery path before any apply;
neither retrying nor deleting a partial deployment is automatically safe.
Azure notes that routing changes can take up to five minutes to take effect;
management-plane readback alone does not verify inference behavior. Further
guidance and live verification are tracked in the
[follow-up issue](https://github.com/michael-rechani/foundry-agent-accelerator/issues/522).

A deployment capacity of 10 (the default for `model_router_deployment`, or for
an opt-in fixed `model_deployment` such as `gpt-4.1`) allows 10,000 tokens and
10 requests per minute. That is enough for the agents, but too little to use
the deployment as the [live evaluation](../evaluations/README.md) judge.
Foundry grades rows in parallel, and throttled rows fail the run. To judge with
it, raise `model_router_deployment.capacity` (or an opt-in
`model_deployment.capacity`), for example to 50. Because `GlobalStandard` bills
per token, more capacity adds no idle cost, but it uses more regional quota.
Set the value in the environment's variables, or the next apply reverts a
capacity raised by hand.

The Agent Service's AI Search service is the largest fixed cost. It runs one
replica by default (`ai_search_replica_count = 1`), which has no availability
SLA. Each extra replica is billed as a full search unit. Set it to 2 for a read
SLA or 3 for a read-write SLA. Changing it scales the service in place.

The `ai_search_sku` Terraform variable defaults to `"standard"` (roughly
USD 250–350/month for one replica). The dev Lab overrides this to
`ai_search_sku = "basic"` (roughly USD 73/month for one replica — measured at
USD 73.12 over 31 days in the 2026-11-04 baseline) to pay about a third as much
when no agent uses knowledge search or vector stores. Azure can't change the
tier of an existing search service in place, so changing `ai_search_sku`
replaces the service, its private endpoint and its role assignments, and it
deletes any indexes. The service keeps its name, so the project's connection
and capability host stay valid. Before switching, confirm the service has no
indexes and the project has no vector stores. The service stays private. Public
network access is off, and it uses Microsoft Entra ID only.

Configure a pre-created backend as described in [State](#state). Authenticate
before running Terraform, and keep credentials out of configuration. Preserve
existing values and state ownership.

### 2. Initialize and validate

```powershell
terraform -chdir=terraform init
terraform -chdir=terraform validate
```

For a deliberate state migration, follow [State](#state) instead of plain init.
Never initialize empty state for resources already managed in another state.

### 3. Plan and review

```powershell
$plan = Join-Path $env:TEMP ("foundry-" + [guid]::NewGuid().ToString("N") + ".tfplan")
terraform -chdir=terraform plan -var-file=terraform.tfvars "-out=$plan"
terraform -chdir=terraform show "$plan"
```

Stop on any error. Confirm the subscription, names, regions, network ranges,
model capacity, expected costs, and every create, update, or delete action.
Investigate unexpected replacements or deletions before applying. Plans and
state can contain sensitive data. Don't commit them or upload them as build
artifacts. Keep this PowerShell session open for the apply step.

### 4. Apply the approved plan

A saved plan applies without another Terraform confirmation prompt. Run this
block only after review. Cleanup removes the disposable plan even if apply fails.

```powershell
try {
	terraform -chdir=terraform apply "$plan"
	if ($LASTEXITCODE -ne 0) { throw "Apply failed; inspect state before replanning" }
} finally {
	Remove-Item -LiteralPath $plan -Force -ErrorAction SilentlyContinue
}
```

If planning fails or the plan is abandoned, run
`Remove-Item -LiteralPath $plan -Force -ErrorAction SilentlyContinue` as well.
Preserve state and protected backups, and never keep plans as deployment history.
After configuration changes, generate and review a new plan rather than reusing
an earlier one.

### 5. Verify outputs

Use the [Outputs](#outputs) commands after a successful apply. Resource outputs
don't prove that agents or the Lab are healthy. Continue with
[hosted agent publication](../hosted-agents/README.md) and the
[private deployment runbook](../docs/private-deployment.md), then deploy the
separately managed [Lab](../workbench/README.md).

The configuration has no local-exec provisioners or hard-coded credentials.
Terraform authenticates through the AzureRM provider's normal credential chain.
For local use, that is typically Azure CLI authentication.

The workload is private by default. Foundry, AI Search, Cosmos DB, Key Vault,
the workload storage account, and Log Analytics disable public data-plane access
and use private endpoints in the workload virtual network. Hosted Agent Service
uses a separate delegated subnet. The remote Terraform state storage account is
external to this configuration and remains reachable according to its own
network settings.

Terraform resource management still uses ARM. After apply, run the hosted agent
deployment CLI and query Log Analytics only from a machine that can resolve the
private DNS zones and route to the workload virtual network. The default address
ranges can be overridden if they overlap with an existing landing zone.

## State

Without a backend configuration, Terraform defaults to local state. Configure a
secured remote backend before deploying infrastructure, including for
development. Local state is unsuitable for a team or production deployment.

For a team environment, create an ignored `backend.tf` file with the secured,
pre-created state account settings:

```hcl
terraform {
	backend "azurerm" {
		subscription_id      = "<state-subscription-id>"
		resource_group_name  = "<state-resource-group>"
		storage_account_name = "<state-storage-account>"
		container_name       = "<state-container>"
		key                  = "ai-foundry/<environment>.tfstate"
		use_azuread_auth     = true
		use_cli              = true
	}
}
```

Replace every placeholder. The backend subscription can differ from the workload
subscription. Use a unique state key for each independent deployment, and retain
the original key when updating an existing environment. Never put access keys or
passwords in these local settings. Use an authorized network path to the state
account, and don't reopen a private endpoint to public access.

```powershell
terraform -chdir=terraform init
```

If local state already contains resources, migrate it instead of initializing an
empty remote state:

```powershell
terraform -chdir=terraform init -migrate-state
```

Terraform prompts before copying local state. Confirm the destination account,
container, and key, and retain a protected backup before accepting. Never use
empty state for resources that already belong to another state.

`backend.tf` is ignored because backend settings vary by environment.
`use_cli` and `use_azuread_auth` make Terraform use the authenticated Azure CLI
session and authorize directly against the Blob Storage data plane. The user
needs the Storage Blob Data Contributor role on the state container.

Commit the dependency lock file, and update it with
`terraform init -upgrade` after you review provider and module changes.

## Outputs

After apply, retrieve the exact values consumed by the hosted agent deployer:

```powershell
terraform -chdir=terraform output -raw resource_group_name
terraform -chdir=terraform output -raw foundry_project_endpoint
terraform -chdir=terraform output -raw model_router_deployment_name
terraform -chdir=terraform output -raw model_deployment_name
terraform -chdir=terraform output -json model_deployment_names
terraform -chdir=terraform output -json model_preview_encrypted_reasoning
terraform -chdir=terraform output -raw management_virtual_network_name
terraform -chdir=terraform output -raw management_nat_gateway_name
```

Use `model_router_deployment_name` for standard hosted-agent publishing and
`model_deployment_name` when intentionally choosing the fixed primary model.
`model_deployment_names` lists the primary deployment first, followed by any
extra deployments and Model Router unless it was explicitly disabled.
`management_nat_gateway_name` returns `nat-jumpbox-<base_name>-<environment>`
when `enable_management_nat_gateway = true` or `enable_jumpbox = true`, and
`null` when management NAT egress is disabled.

## Separately scoped production considerations

These are future design considerations, not delivered production readiness.
Engagements focus on demonstration and technical validation. Integration with
customer systems and production deployment require separate scoping and
agreement.

The sample's private data-plane design, managed identities, and disabled local
key authentication are foundations. They don't prove production suitability. See the
[architecture and trust boundaries](../docs/architecture.md) for the existing
controls. Before production use:

- Decide which backing services should have a separate platform owner. The AVM
  bring-your-own-resources (BYOR) path is already enabled with Agent Service.
  This root owns Cosmos and agent storage, while the AVM creates Search and Key
  Vault. Moving resources to another state requires an ownership
  migration, not another copy of the module.
- Integrate the workload virtual network and private DNS zones with the
  landing-zone hub, firewall, DNS resolver, and on-premises routing design.
- Send diagnostics to a centrally managed Log Analytics workspace.
- Configure and test alert notification delivery and backup/restore procedures.
  The Lab can [reuse notification groups or create an optional email group](../docs/lab-diagnostics.md#terraform-managed-alert-delivery)
  through its own Terraform stack.
- Add user authorization and owner-scoped history before using confidential data.
- Replace process-local limits with shared admission control before scaling out.
- Assign least-privilege data-plane roles to each hosted agent's dedicated
  Microsoft Entra identity.
- Pin model versions and test Responsible AI policies before promotion.
- Raise `ai_search_replica_count` to at least 2 for an AI Search availability SLA.
- Store Terraform state in an Azure Storage backend with Microsoft Entra ID
  authentication, locking, versioning, and restricted network access.

## Related content

- [Credentials and protected state](../docs/credentials.md)
- [Private deployment runbook](../docs/private-deployment.md)
- [The Lab](../workbench/README.md)
- [Bastion](bastion/README.md)
- [Agent monitoring](monitoring/README.md)
- [CI runner](runner/README.md)
