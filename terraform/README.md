# Microsoft Foundry Terraform deployment

[Home](../README.md) / Infrastructure

Platform infrastructure for the Microsoft Foundry hosted agent samples. The
`terraform/` root deploys Foundry and its shared private services via Azure
Verified Modules (`avm-ptn-aiml-ai-foundry` `0.14.0` and optional
`avm-res-apimanagement-service` `0.10.0`). The Lab, Bastion, monitoring,
runner, and identity stacks each deploy from their own roots with separate
remote state files.

- **New deployment:** follow [Zero to your first agent reply](../docs/zero-to-first-reply.md)
  for the stage order, prerequisites and approval gates.
- **Names:** Account `foundry-hosted-agents-<base>-<environment>-<unique>`,
  project `hosted-agents-<environment>`.
- **Architecture alignment:** See
  [Terraform-first deployment](../docs/reference/architecture-assessment.md#terraform-first-deployment).

## At a glance

| Area | Terraform root | State key | What it deploys |
| --- | --- | --- | --- |
| State backend | `terraform/bootstrap/` | Local first, then `ai-foundry/bootstrap.tfstate` | Private state storage account, container, private endpoint, and shared blob DNS zone ([guide](bootstrap/README.md)). |
| Platform infrastructure | `terraform/` | `ai-foundry/<environment>.tfstate` | Foundry account & project, model deployments, Agent Service capability host, private backing services, diagnostics, optional jumpbox/NAT/APIM. |
| The Lab | `workbench/infra/` | `ai-foundry/workbench-dev.tfstate` | Container Apps frontend/backend, private ACR, Cosmos DB history, optional Front Door/Entra auth, and alerts. |
| Bastion | `terraform/bastion/` | `ai-foundry/bastion-dev.tfstate` | Dedicated Standard Azure Bastion host, `AzureBastionSubnet`, and static public IP. |
| Agent monitoring | `terraform/monitoring/` | `ai-foundry/monitoring-dev.tfstate` | Workspace-based Application Insights and private metadata-only trace routing. |
| CI runner | `terraform/runner/` | `ai-foundry/runner-dev.tfstate` | Private Ubuntu VM for approved `main`-only GitHub jobs on the management VNet (`approve_shared_egress` required; PR CI stays GitHub-hosted). |
| Identity | `terraform/identity/` | `ai-foundry/identity-dev.tfstate` | Entra OIDC apps, federated credentials, custom roles, and GitHub environments ([guide](identity/README.md)). |
| State access | `terraform/github-state-access/` | `ai-foundry/state-access-dev.tfstate` | Dedicated OIDC blob-only state writer identity and `main`-only `terraform-state` environment ([guide](github-state-access/README.md)). |
| Runner planning access | `terraform/runner-plan-access/` | `ai-foundry/runner-plan-access-dev.tfstate` | Three scoped Reader grants for runner planning ([guide](runner-plan-access/README.md)). |

`deploy.ps1` initializes missing ignored input files without overwriting
existing ones. For a **new installation only**, the
[reduced-size preparation](../docs/lab-deployment.md#fresh-install-reduced-size-profile)
writes explicit JSON inputs for Basic Search, Model Router (or fixed model via
`-DisableModelRouter`), and budget alerts; see
[fresh-install gates](../docs/lab-deployment.md#fresh-install-approval-and-acceptance-gates).

## In this guide

- [At a glance](#at-a-glance)
- [Deployment order](#deployment-order)
- [Prerequisites](#prerequisites)
- [Region preference](#region-preference)
- [Private access](#private-access)
- [Optional administration resources](#optional-administration-resources)
- [Existing deployments](#existing-deployments)
- [Evaluation caller access](#evaluation-caller-access)
- [Coordinator agent access](#coordinator-agent-access)
- [Knowledge search access](#knowledge-search-access)
- [API Management gateway](#api-management-gateway)
- [Foundry safety guardrails](#foundry-safety-guardrails)
- [Hardening options](#hardening-options)
- [Local validation](#local-validation)
- [Deploy](#deploy)
- [State](#state)
- [Outputs](#outputs)
- [Separately scoped production considerations](#separately-scoped-production-considerations)
- [Related content](#related-content)

## Deployment order

Deploy each root from its own directory with its own state key (or run `./deploy.ps1`;
see [Deploy the Lab](../docs/lab-deployment.md#deployment), or
[Zero to first reply](../docs/zero-to-first-reply.md) for the fresh-install checklist):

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

1. **New subscription only:** deploy `terraform/bootstrap/` once for the private state backend and shared blob DNS zone. With `deploy.ps1` this is `-Stage bootstrap`, which isn't in the default stage list and runs first, before `scripts/prepare-fresh-install.ps1` and `-Stage preflight`.
2. Deploy `terraform/` with `blob_private_dns_zone_id` from bootstrap (use [staged private access](bootstrap/README.md#fresh-subscription-staged-private-access) on a fresh subscription; existing platforms follow [explicit adoption](bootstrap/README.md#adopt-an-existing-platform)).
3. Publish prebuilt agents from `hosted-agents/`.
4. Deploy the Lab from `workbench/infra/`.
5. Optionally deploy `terraform/bastion/` and/or `terraform/monitoring/` (after metadata-only agent rollout).

## Prerequisites

See [tool versions and upgrades](../docs/tool-versions.md).

- Terraform `1.16.4`+ (`1.16.x`, not 1.17; see [install Terraform 1.16](../docs/tool-versions.md#install-terraform-116)), authenticated Azure CLI, and subscription **Contributor** + **User Access Administrator** (or equivalent).
- Model availability and quota in the target region. The [fresh-install checklist](../docs/zero-to-first-reply.md#before-you-start) links to the runbook checks for providers, roles, and quota.
- Private network connectivity (VPN, ExpressRoute, or private runner) for data-plane SDK and private state access.
- Secured remote state storage account/container with Entra auth (created by [`bootstrap/`](bootstrap/README.md) on a fresh subscription).

> [!IMPORTANT]
> Applying creates billable Azure resources. Review regional pricing, quota, and
> a saved plan before applying; agent publication and live model calls need
> separate approval.

Confirm and explicitly set `subscription_id` in `.tfvars`:

```powershell
az account show --query "{name:name,id:id,tenantId:tenantId}" --output table
```

## Region preference

[`region-preferences.tf`](region-preferences.tf) sets the default region order
and compatible storage/Cosmos topology (`westus3` is Priority 1 for single-region
platform, management VNet/NAT, CI runner, optional APIM, and ZRS state backend).
Override with `-var="location=northcentralus"`. Check model, Agent Service, and
dynamic AI Search capacity before deploying—changing regions later is not an
automatic migration, and deletion protection guards protected accounts.

| Preference | Region | Storage replication | Cosmos DB paired region |
| --- | --- | --- | --- |
| 1 | West US 3 (`westus3`) | `ZRS` | None for development |
| 2 | North Central US (`northcentralus`) | `LRS` | None for development |
| 3 | South Central US (`southcentralus`) | `ZRS` | North Central US |
| 4 | West US (`westus`) | `ZRS` | None for development |

## Private access

Run Terraform, hosted-agent deploys, and Log Analytics queries from an
authorized host with private DNS resolution and VNet routing to Foundry and the
state backend. Keep public access disabled, use managed identities, and store
necessary secrets only in Key Vault ([credential guidance](../docs/credentials.md)).

To use a private host in a VNet you already own (Path A in
[Zero to first reply](../docs/zero-to-first-reply.md#2-write-the-inputs)), list
it in `private_host_virtual_networks` (short name => `{ id, create_peering }`,
empty by default). Each entry gets two-way peering with the workload VNet
(skip it with `create_peering = false` when the VNet already routes there) and
a link to every platform-owned private DNS zone. The
`private_host_virtual_network_ids` output lets the Lab root link its registry
and Container Apps zones to the same VNets. The shared blob zone stays with
bootstrap: add the VNet to bootstrap's `peered_virtual_network_ids` too. The
deployer needs Network Contributor on the host VNet. Nothing here is public.
The Lab's ingress still admits only the management subnet; see
[#841](https://github.com/michael-rechani/foundry-agent-accelerator/issues/841).

## Optional administration resources

- **Shared management VNet (`management-network.tf`):** Enabled by default for the Lab (`enable_management_network = true`; also forced on by jumpbox or APIM).
- **Zero-jumpbox NAT egress:** For a private [CI runner](runner/README.md) without a Windows VM, set `enable_management_nat_gateway = true` and `approve_management_egress_public_ip = true` to create only `nat-jumpbox-<base>-<env>` and its static outbound public IP (`management_nat_gateway_name` output).
- **Windows jumpbox VM (`enable_jumpbox = true`, off by default):** Requires both `approve_jumpbox_egress_public_ip = true` (static outbound NAT IP; no inbound public IP) and `approve_jumpbox_admin_account = true`. Auto-shuts down nightly at `03:00` UTC (override via `jumpbox_auto_shutdown` or `null`).
- **Standard Bastion:** Managed separately in [`terraform/bastion/`](bastion/README.md) (`approve_bastion_public_ip = true`, continuous billing).
- **Jumpbox credentials & OS disk:** For a new VM, pre-provision the password in Key Vault and pass its vault ID, secret name, and pinned version in `jumpbox_admin_secret` (read ephemerally via AzAPI write-only fields—never pass passwords in tfvars/CLI). Keep the version pinned during normal applies; rotations update the VM and VMAccessAgent non-atomically, so retain a recovery channel and prior version until login succeeds. For an existing VM, preserve disk metadata in `jumpbox_existing_os_disk` (`create_option = "Attach"` for specialized disks) and pin `jumpbox_image_version` from `az vm show --query storageProfile.imageReference.exactVersion`. Recreating a VM changes its managed identity—reconcile RBAC first.
- **Agent monitoring:** Managed separately in [`terraform/monitoring/`](monitoring/README.md).

## Existing deployments

Preserve existing names via `cosmosdb_account_name` and
`agent_storage_account_name` before adopting an installation; stop if any plan
proposes recreating existing services. `deploy.ps1` refuses a plan that deletes or
replaces anything, including the expected cases below, until you
[name each address](../docs/upgrading.md#plans-that-delete-or-replace-resources).

- **Deployer Key Vault role:** Earlier releases granted Key Vault Secrets Officer on the Agent Service Key Vault by default; set `deployer_key_vault_secrets_officer = true` to keep it, or leave `false` to remove only the role assignment ([permissions](../docs/permissions.md#deployer-key-vault-access)).
- **Deployer principal:** `deployment_principal_id` is required for a full platform plan, including fresh installs. It controls `azurerm_role_assignment.deployer_foundry_user` and the opt-in Key Vault role. The Foundry User grant no longer falls back to the caller. For an existing deployment, look up the current `principal_id` with `terraform -chdir=terraform state show azurerm_role_assignment.deployer_foundry_user` and pin that ID in your private inputs. If the matching ID is already pinned, switching callers does not change the grant. Change the pin only for an intentional grant transfer and review the replacement in the plan before applying.
- **AVM telemetry:** `enable_telemetry` now defaults to `false`, so platform applies need only resource-group scope. On an install that ran with telemetry on, the first plan destroys the empty subscription-scope `Microsoft.Resources/deployments` telemetry records once; that needs `Microsoft.Resources/deployments/delete` at subscription scope for that one apply, or set `enable_telemetry = true` to keep them.
- **Defender for Storage:** the agent storage account keeps Defender's `storageDataScanner` resource access rule in Azure's exact casing, so a plan no longer removes and re-adds it. The first plan after upgrading may show that rule's casing change in place.
- **Live evaluation prerequisites:** Applies add `azurerm_role_assignment.project_foundry_user` (import with `terraform import azurerm_role_assignment.project_foundry_user <id>` if manually granted; clear manual descriptions first) and admit the Foundry project as a storage resource instance in place without opening public access. Judge callers need [separate, opt-in account access](#evaluation-caller-access).

### Adopt an existing backend private endpoint

For an existing Lab whose shared state storage account/container stay external
and whose blob DNS zone belongs to platform state, adopt only its private
endpoint via protected platform `.tfvars`:

```hcl
terraform_state_private_endpoint = {
  id                 = "/subscriptions/<subscription-id>/resourceGroups/<platform-rg>/providers/Microsoft.Network/privateEndpoints/pe-foundry-tfstate"
  storage_account_id = "/subscriptions/<subscription-id>/resourceGroups/<state-rg>/providers/Microsoft.Storage/storageAccounts/<state-account>"
  tags               = {}
}
```

From an approved private host against the existing `ai-foundry/dev.tfstate`,
verify the full-root plan shows **1 import, 0 creates/changes/destroys**, apply
after approval, confirm a clean no-changes plan, and keep the variable set on
all later runs (`prevent_destroy` protects the backend path).

## Evaluation caller access

Foundry calls the judge deployment as the evaluation caller, not the project
identity. Approve each standing caller before adding its Entra object ID (not
its client ID) to `evaluation_caller_principal_ids` in private platform inputs.
For `terraform.tfvars.json`, use `"evaluation_caller_principal_ids": ["<principal-object-id>"]`.
The default empty list grants nothing. An approved platform apply adds one
**Foundry User** assignment per selected caller on this Foundry account, not the
resource group or subscription. This built-in role is not limited to the judge
model. Leave the project identity out of the list; it already has this role.
For occasional users, prefer a temporary account grant that is revoked after
the run.

If the exact caller already has a manually managed account assignment, don't
create a second one. Either leave it out of Terraform or, after approval, have
the state-writing runner import the assignment by its full ARM ID:

```powershell
terraform -chdir=terraform import 'azurerm_role_assignment.evaluation_caller_foundry_user["<lowercase-principal-object-id>"]' '<role-assignment-ARM-ID>'
```

Review the plan before applying. Removing a caller from the list and applying
revokes its Terraform-managed grant. See [evaluation prerequisites](../docs/evaluations.md#staging-prerequisites).

## Coordinator agent access

Off by default. After a coordinator's first deploy prints
`Agent identity principal ID`, grant it **Foundry Agent Consumer** on each
downstream specialist agent:

```hcl
coordinator_agent_access = {
  principal_id      = "<orchestrator agent identity principal ID>"
  specialist_agents = ["finance-contract-control-agent", "document-intake-prompt-agent"]
}
```

Requires RBAC-write rights (User Access Administrator); see
[coordinator agent access](../docs/permissions.md#coordinator-agent-access) and
[agent profiles](../docs/reference/agent-profiles.md).

## Knowledge search access

Off by default. Assigns **Search Index Data Reader** to a hosted agent's
runtime identity on one AI Search index (`enable_agent_service = true` required;
create/populate the index separately per [knowledge retrieval](../docs/knowledge-retrieval.md)):

```hcl
knowledge_search_access = {
  principal_id = "<hosted agent identity principal ID>"
  index_name   = "lab-sample-policy-guidance"
}
```

Environments with a manual grant must
[import it](../docs/permissions.md#adopt-the-knowledge-search-grant) first. Do
not use alongside the standalone draft module in
[`addons/knowledge-search/DEPLOY.md`](../addons/knowledge-search/DEPLOY.md) for
the same index.

## API Management gateway

Disabled by default (`enable_api_management = false`). Enabling creates a
one-unit Standard v2 APIM service (`api_management_location` must equal
`jumpbox_location`, in `westus3`, `northcentralus`, `southcentralus`, or
`westus`) integrated outbound into the management VNet, with **Foundry User**
assigned to its system-assigned managed identity.

> [!IMPORTANT]
> Outbound VNet integration does **not** make APIM private, and Standard v2
> bills continuously even when idle. Enabling requires both
> `enable_api_management = true`, `api_management_publisher_email`, and
> `approve_public_api_management = true`. Redis and semantic caching are omitted.

```powershell
terraform -chdir=terraform output -raw api_management_name
terraform -chdir=terraform output -raw api_management_id
terraform -chdir=terraform output -raw api_management_gateway_url
```

- **Optional review API (`review_api`, default `null`):** Publishes a governed coordinator endpoint with Entra audience/caller/client allowlists and optional `tokens_per_minute`, `emit_token_metrics`, and `enable_streaming` ([runbook](../docs/reference/apim-review-api.md)).
- **Optional Foundry AI Gateway (`ai_gateway`, default `null`, `ai-gateway.tf`):**
  - **Model API (`/ai-gateway/openai`):** `POST /v1/responses` and `POST /deployments/{deployment-id}/chat/completions` with Entra JWT allowlists, RPM + `azure-openai-token-limit`, 64 KiB body cap + forced `store: false`, optional `llm-content-safety` (`shield-prompt="true"`), `azure-openai-emit-token-metric`, managed-identity backend auth, circuit breaking, optional `secondary_openai_endpoints` failover, and SSE toggle.
  - **MCP Tool API (`/ai-gateway/mcp`, when `mcp_backend_url` is set):** `POST /` (-> `/api/mcp`) and `GET /tools` with Entra JWT allowlist, rate limit, `X-Workbench-Request: 1`, caller `Authorization` stripping, and optional Key Vault bearer token injection (`mcp_backend_token_secret_id`, paired with `workbench/infra` `mcp_token_secret_*` and `mcp_gateway_subnet_prefix`). If Lab EasyAuth (`entra_auth_enabled = true`) is on, align `/api/mcp` route/audience access before fronting with APIM.

Offline policy validation:
`python -m unittest discover -s scripts/terraform/tests -t scripts/terraform -p test_review_api_validation.py -v`.

## Foundry safety guardrails

[`guardrails.tf`](guardrails.tf) deploys the AzAPI RAI policy `lab-baseline`
(`Microsoft.CognitiveServices/accounts/raiPolicies@2024-10-01`), extending
`Microsoft.DefaultV2` in `Blocking` mode:

- **Harm categories (`Hate`, `Sexual`, `Selfharm`, `Violence`):** `Medium` severity threshold blocked on both `Prompt` and `Completion`.
- **Direct prompt attacks (`Jailbreak`):** binary blocking enabled on `Prompt`.
- **Indirect prompt attacks (`Indirect Attack`):** Prompt Shields for documents blocks on `Prompt`.
- **Protected material:** text blocks and code annotates only on `Completion`, matching `Microsoft.DefaultV2`.

Every Terraform-managed deployment binds `lab-baseline` (`main.tf`,
`model-router.tf`, `modules/model-router/main.tf`).

**Boundaries & verification:** Filter support varies by model/region;
the document shield requires [supported document formatting](https://learn.microsoft.com/azure/foundry/openai/concepts/content-filter#embedding-documents-in-your-prompt),
so it doesn't automatically cover every attachment, retrieval path, or tool result.
Filters don't replace human approval or least-privilege RBAC. The Lab classifies Foundry blocks as `content_filtered` (HTTP 400) with no
unguarded fallback. Live `westus3` verification confirmed `model-router` ->
`lab-baseline` passed benign medical phrasing (`200`) and blocked direct
jailbreaks (`400`, `content_filtered`). Before the document shield was configured,
an indirect footnote injection was resisted by instructions rather than blocked
by the filter ([governance](../docs/governance.md)).

## Hardening options

These options add controls without changing a Lab that is already deployed.
Every default keeps today's behaviour, so an existing deployment plans no
change. A fresh install gets the recommended values, because
`scripts/prepare-fresh-install.ps1` (and the `terraform.tfvars` that
`./deploy.ps1 -Stage platform` writes when none exists) sets them. Alerts are
the one exception: they need a real email address, so you turn them on yourself.

| Variable | Default (existing) | Recommended (fresh install) | What it does |
| --- | --- | --- | --- |
| `log_analytics_daily_quota_gb` | `-1` (no cap) | `1` | Daily ingestion cap for the platform Log Analytics workspace ([#732](https://github.com/michael-rechani/foundry-agent-accelerator/issues/732)). The smallest Azure cap is `0.023`. At the cap, Azure stops ingesting most log tables until the next daily reset, so logs go dark for the rest of that day. Raise it if you hit it. |
| `enable_private_endpoints_subnet_nsg` | `false` | `true` | Network security group on `snet-private-endpoints`. Allows TCP from the virtual networks only. Denies internet and all other inbound. Also turns on private endpoint network policies for that subnet, which Azure needs before the rules apply. |
| `enable_agent_services_subnet_nsg` | `false` | `true` | Network security group on the delegated `snet-agent-services` subnet. One rule: deny inbound from the internet. See [Delegated subnets](#delegated-subnets). |
| `enable_jumpbox_subnet_nsg` | `false` | `true` | Network security group on `snet-jumpbox`. Allows RDP only from the management network and the Azure platform address that Bastion Developer uses. Denies internet inbound and the other remote-management ports. Has no effect when there is no management network. |
| `enable_platform_alerts` | `false` | `true`, with an email | Action group plus two Azure Monitor metric alerts on the Foundry account (below). Needs `alert_email_address`. |
| `alert_email_address` | none | your team mailbox | Receives the alerts. No default. Keep the real address in an ignored tfvars file. |
| `model_latency_alert_threshold_ms` | `30000` | `30000`, then tune | Average time to last byte over 15 minutes that raises the latency alert. |
| `model_throttling_alert_threshold` | `5` | `5`, then tune | Number of 429 responses in 5 minutes that raises the throttling alert. |
| `platform_monthly_budget` | `null` (none) | optional | Monthly Cost Management budget on the platform resource group, with actual (50, 80, 100 percent) and forecast (100 percent) emails to the same action group. Needs `enable_platform_alerts`. |
| `egress_firewall_mode` | `none` | `none` (`create` for production) | Optional Azure Firewall for outbound traffic from the agent subnet and, through the `egress_route_table_id` output, the Lab subnet. `create` builds a deny-by-default firewall (`egress_firewall_sku_tier`, default `Standard`, or `Basic`/`Premium`) and needs `approve_egress_firewall_public_ip = true`. `existing` routes to your own firewall at `egress_firewall_private_ip`. Extra destinations go in `egress_firewall_allowed_fqdns`. Not on by default because it costs about $913 a month (Standard) or $296 (Basic). See [Production security for agents](../docs/agent-security.md). |

Example for `terraform.tfvars.json` of an existing deployment, after you review
the plan:

```json
{
  "log_analytics_daily_quota_gb": 1,
  "enable_private_endpoints_subnet_nsg": true,
  "enable_platform_alerts": true,
  "alert_email_address": "platform-team@example.com"
}
```

### Alerts

- **High model latency:** metric `AzureOpenAITTLTInMS` (time to last byte),
  average, on the Foundry account. Time to last byte grows with the length of the
  answer, so the default threshold is high. Tune it after you see normal values.
- **Throttling:** metric `AzureOpenAIRequests`, total, filtered to the `StatusCode`
  dimension value `429`. The metric names come from the Microsoft Learn monitoring
  reference for Azure OpenAI. The `429` dimension value comes from community
  guidance, not the reference. After the first apply, open the account in Metrics
  explorer and confirm that `StatusCode` lists `429`.
- **Cost:** Azure budgets are monthly, quarterly, or yearly, so there is no daily
  budget. The optional monthly budget is the closest control. It is an alert only,
  not a spending cap. The Lab has its own `lab_budget` on the same resource group,
  so set only one of the two to avoid duplicate emails.
- The action group only sends email. It adds no paid resource, but Azure may
  charge a small fee per alert rule and for notifications.

### Delegated subnets

- **`snet-agent-services`** is delegated to Foundry Agent Service. The network
  security group there only denies inbound from the internet. It adds no outbound
  rules and no allow list, because Agent Service needs outbound access to
  dependencies (including Microsoft Entra ID) that this repo does not enumerate,
  and a wrong rule can break agents. Attaching a network security group to a
  subnet that is already in use is an in-place change. Check that the plan shows
  only the new group and its association before you apply.
- **The Lab's Container Apps subnet** (`workbench/infra`) is not covered. It is
  managed by the Lab's own Terraform and still has no network security group.
- **Jumpbox rule to confirm:** the `168.63.129.16` allow rule exists because Azure
  Bastion Developer connects from the Azure platform address. That address is
  from Microsoft Q&A, not the official Bastion page. After you apply, confirm that
  Bastion still connects to the jumpbox. If it does not, set
  `enable_jumpbox_subnet_nsg` back to `false`, re-apply, and check the rule.

### State account access

`terraform/bootstrap` gives the identity that applies it Storage Blob Data
Contributor on the whole state account. The variable
`grant_bootstrap_operator_state_access` (default `true`, no change) turns that off.
Set it to `false` only after the GitHub runner, or another writer you list in
`state_contributor_object_ids`, is verified to write state. The root rejects
`false` when `state_contributor_object_ids` is empty, so nobody can lock state out.
If the runner managed identity runs platform Terraform, it needs Storage Blob
Data Contributor on the state container. List its object ID in
`state_contributor_object_ids` in your private bootstrap inputs, so the grant is
managed by bootstrap rather than kept only as a manual role assignment. Don't
commit real object IDs.
The narrower role in [`github-state-access`](github-state-access/README.md) is the
recommended long-term writer. See
[Permissions](../docs/permissions.md#github-state-access).

## Local validation

```powershell
terraform -chdir=terraform init -backend=false
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform validate
terraform -chdir=terraform test
python -m unittest discover -s scripts/terraform -p 'test_*.py' -v
terraform -chdir=terraform/modules/model-router init -backend=false
terraform -chdir=terraform/modules/model-router test
```

Set `TERRAFORM_BIN=<path>` when Terraform isn't on `PATH`. Offline tests verify
inputs, APIM policy XML, presenter mode, blob DNS ownership, Entra/GitHub
identity boundaries, RAI guardrails, zero-jumpbox NAT approvals, and Model
Router bindings without Azure; they do not replace live deployment checks.

### Downloaded-module deprecation notices

Never edit files under `.terraform/modules`—they are downloaded dependencies and
edits diverge from CI. Pinned AVM `0.14.0` carries upstream deprecation notices
from `storage 0.6.9` (`key_name`/`key_vault_id`/`key_version` on an unused CMK
path) and `cosmos` (`local_authentication_disabled` output). Track fixes in the
[AVM registry](https://registry.terraform.io/modules/Azure/avm-ptn-aiml-ai-foundry/azurerm/latest)
and validate upgrades with offline tests and a reviewed plan.

## Deploy

> [!NOTE]
> There are two ways to deploy, and they use different input files.
>
> - **`deploy.ps1` (recommended):** it writes `backend.hcl` and `backend.tf` for
>   you. Its preflight reads only `terraform/terraform.tfvars.json`, which
>   [`scripts/prepare-fresh-install.ps1`](../scripts/prepare-fresh-install.ps1)
>   writes. The script requires `-DeploymentPrincipalId <operator-object-id>`
>   (`az ad signed-in-user show --query id -o tsv`), because the platform needs it. Preflight refuses an HCL `terraform.tfvars`, `*.auto.tfvars`, `TF_VAR_*` and
>   `TF_CLI_ARGS*`. The default stage list is `preflight, platform, lab-foundation,
>   image, lab, verify`; `bootstrap` isn't in it, so run `-Stage bootstrap` by itself first. Follow the
>   [stage order](../docs/lab-deployment.md#stage-order-on-a-fresh-clone) or
>   [Zero to first reply](../docs/zero-to-first-reply.md).
> - **Manual Terraform:** the steps below, where you create `terraform.tfvars`
>   (HCL) and `backend.tf` yourself. Don't create those two files in a checkout
>   you also use with `deploy.ps1`.
>
> The dev override `ai_search_sku = "basic"` isn't in any committed file. The
> fresh-install script writes it to `terraform.tfvars.json`; on the manual path,
> add it to your own `terraform.tfvars`.

Run from the repo root in one PowerShell session after confirming
[prerequisites](#prerequisites).

### 1. Configure inputs and state

Create or review gitignored `terraform/terraform.tfvars`:

```hcl
subscription_id         = "<workload-subscription-id>"
deployment_principal_id = "<operator-object-id>"
base_name               = "aifnd"
environment             = "dev"
location                = "westus3"
enable_api_management   = false
```

Leave all `approve_*` switches `false` unless explicitly approving that public
resource. Review [`variables.tf`](variables.tf) for network ranges, capacity,
and optional resources.

- **Model Router default:** Deploys `model-router` `2025-11-18` (set another version with `router_version` in `model_router_deployment`; `balanced` across the 17 models listed in [`variables.tf`](variables.tf), default `capacity = 250` = 250k TPM / 250 RPM; `model_deployment = null`). Routed models are billed at their own rates plus the router fee. Some, including GPT-5.1, GPT-6-Sol and GPT-6.1-Sol, have higher output rates than GPT-4.1 in the [checked-in price list](../workbench/benchmark_core/data/model-prices-2026-12.json). The Lab uses the verified routed model list for its cost reservation when available ([evaluation settings](../docs/lab-evaluations.md#settings)). Fixed models are opt-in via `model_deployment` or `additional_model_deployments` (`GlobalStandard` bills per token; raise capacity above `10` for tool loops or live evals):

  ```hcl
  additional_model_deployments = {
    "gpt-5.4"      = { name = "gpt-5.4", version = "2026-03-05", capacity = 10 }
    "gpt-5.4-mini" = { name = "gpt-5.4-mini", version = "2026-03-17", capacity = 10 }
  }
  ```

- <a id="evaluation-judge-deployment"></a>**Evaluation judge deployment (opt-in, off by default):** Foundry's built-in agent evaluators need a regular chat deployment as the judge model, and Foundry rejects `model-router` there. Add one small deployment through `additional_model_deployments` (no new variable or module). `gpt-5-mini` `2025-08-07` is a `GlobalStandard` GA model in `westus3` (at the time of writing the project had 2,000 units of quota for it, and `gpt-4.1-mini` was marked Legacy). A judge needs about `capacity = 50`: at `10`, parallel grading was throttled with HTTP 429 ([Foundry evaluations guide](../docs/evaluations.md#staging-prerequisites)).

  `deploy.ps1` reads only `terraform/terraform.tfvars.json`, so set it there (the file is ignored by Git):

  ```json
  "additional_model_deployments": {
    "gpt-5-mini": { "name": "gpt-5-mini", "version": "2025-08-07", "sku_name": "GlobalStandard", "capacity": 50 }
  }
  ```

  On the manual path, the same entry in HCL is `additional_model_deployments = { "gpt-5-mini" = { name = "gpt-5-mini", version = "2025-08-07", capacity = 50 } }`. Merge it with any extra deployments you already have; the quota preflight counts it. If the deployment doesn't already exist, the entry adds one deployment (`extra-gpt-5-mini`) to the plan. **Cost:** the deployment costs nothing while idle and bills only the tokens the judge reads and writes, at the public `gpt-5-mini` rate (about $0.25 per 1M input and $2 per 1M output tokens; check the Azure pricing page). `capacity` is a speed limit, not a charge. Nothing calls it unless someone runs an evaluator with `--judge-model gpt-5-mini`. To remove it, delete the entry and apply.

  **If the deployment already exists outside Terraform** (as in the Lab, tracked in [#740](https://github.com/michael-rechani/foundry-agent-accelerator/issues/740)), add the matching entry to the private platform inputs first. Using those same inputs, confirm the address with a plan, then have the state-writing runner import it after approval and before any platform apply:

  ```powershell
  terraform -chdir=terraform import 'module.ai_foundry.azapi_resource.ai_model_deployment["extra-gpt-5-mini"]' '<ARM ID of the deployment: the Foundry account ID followed by /deployments/gpt-5-mini>'
  ```

  Copy the address from the plan if it differs from the example. Plan again with the same inputs: there must be no create, replacement, or deletion of `gpt-5-mini`. The current Lab deployment uses `Microsoft.DefaultV2`; the platform configures `lab-baseline`, so review any in-place filter change separately before approving an apply. The import itself writes state, not Azure resources. Keep the judge entry in all later plans to avoid removing the imported deployment.
- **Encrypted reasoning & Lab integration:** `model_preview_encrypted_reasoning` marks known `gpt-4.1`/`gpt-4.1-mini` deployments (omits `"model-router"` by default because its routed-model subset includes reasoning models; see [preview reasoning](../docs/agent-creation.md#tool-enabled-previews-and-encrypted-reasoning) and separate opt-in `hosted_agent_encrypted_reasoning`). The Lab reads `platform_state` for Router defaults unless overridden by `agent_creation_model`; update `prebuilt_agent_models` after republishing a hosted agent to match its active deployment for admission budgeting.
- **Model Router PUT readback caveat:** The module sends custom routing in the documented deployment PUT and runs a strict management-plane readback (ignoring model order, rejecting duplicates/mismatches). Because [azapi#1136](https://github.com/Azure/terraform-provider-azapi/issues/1136) reports PUT routing can be ignored, treat a failed readback as an unsafe partial deployment—do not send traffic until corrected and verified, and allow up to 5 minutes for routing updates to take effect.
- **AI Search cost & SLA:** Largest fixed cost. Defaults to `ai_search_sku = "standard"` (~$250–350/mo) and `ai_search_replica_count = 1` (no SLA; 2 = read SLA, 3 = read-write SLA, scaled in place). Dev overrides `ai_search_sku = "basic"` (~$73/mo), which is what `prepare-fresh-install.ps1` writes. Changing `ai_search_sku` replaces the Search service and deletes indexes—confirm zero indexes and zero Foundry vector stores first. See [Search tier](../docs/lab-configuration-and-cost.md#search-tier) for the trade-off.

### 2. Initialize and validate

```powershell
terraform -chdir=terraform init
terraform -chdir=terraform validate
```

### 3. Plan and review

```powershell
$plan = Join-Path $env:TEMP ("foundry-" + [guid]::NewGuid().ToString("N") + ".tfplan")
terraform -chdir=terraform plan -var-file=terraform.tfvars "-out=$plan"
terraform -chdir=terraform show "$plan"
```

Confirm subscription, names, regions, CIDRs, capacity, costs, and every
create/update/delete. Never commit or upload plan files.

On an existing install, a plan that creates `azurerm_resource_group.this` (or
everything) means Terraform is using empty or wrong state, usually a missing
`backend.tf` or a wrong `key`. Stop and fix the backend; don't apply. Check
before planning:

```powershell
terraform -chdir=terraform state list | Select-String '^azurerm_resource_group\.this$'
```

No match on an existing install means the state is empty. `deploy.ps1 -Stage
platform` runs the same check automatically: it stops when the plan would create
a resource group that already exists in Azure.

### 4. Apply the approved plan

```powershell
try {
	terraform -chdir=terraform apply "$plan"
	if ($LASTEXITCODE -ne 0) { throw "Apply failed; inspect state before replanning" }
} finally {
	Remove-Item -LiteralPath $plan -Force -ErrorAction SilentlyContinue
}
```

### 5. Verify outputs

Inspect [Outputs](#outputs), then publish [hosted agents](../hosted-agents/README.md)
(via the [private deployment runbook](../docs/private-deployment.md)) and deploy
[the Lab](../workbench/README.md). All workload data planes (Foundry, AI Search,
Cosmos DB, Key Vault, Storage, Log Analytics) disable public access and use
private endpoints; Hosted Agent Service uses a delegated subnet.

## State

Configure a secured remote backend in gitignored `terraform/backend.tf`
before deploying (Entra auth, no access keys), unless you are following the
[staged fresh-install path](bootstrap/README.md#fresh-subscription-staged-private-access):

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

```powershell
terraform -chdir=terraform init
```

Every Terraform root commits its provider lock file (`.terraform.lock.hcl`) with
hashes for `linux_amd64` (CI and the runner), `windows_amd64`, `darwin_arm64`, and
`linux_arm64`, so `terraform init` installs the same provider builds everywhere.
Don't delete them. Run `terraform init -upgrade` only for an intentional, reviewed
provider update, then refresh the hashes for every platform:

```powershell
terraform -chdir=<root> init -backend=false -upgrade
terraform -chdir=<root> providers lock -platform=linux_amd64 -platform=windows_amd64 -platform=darwin_arm64 -platform=linux_arm64
```

(see [tool versions](../docs/tool-versions.md)). Windows on Arm has no
`windows_arm64` build of some providers, so use an `amd64` Terraform there.

### Migrate fresh-install platform state

Use this only after `deploy.ps1 -Stage platform -LocalState` on a fresh
install. Normal `deploy.ps1` still refuses to migrate local state. This move
does not apply a plan, change infrastructure or migrate bootstrap's state.

1. Get the owner's approval for the exact subscription, account, container and
   `ai-foundry/<environment>.tfstate` key, and for the
   [temporary writer exception](github-state-access/README.md#temporary-maintenance-writers).
   Pause Terraform and CI writers for this key. Confirm the local platform
   inputs and state correspond to that target. Do not migrate over an existing
   remote state.
2. On an approved host with private DNS and routing to the state account, sign
   in to Azure CLI as the approved writer. Use a clean checkout if moving
   hosts: transfer the reviewed inputs, default-workspace `terraform.tfstate`
   and any recovery copies securely, **not** the old `.terraform` directory.
   Preserve the original state and any existing backups. Use the pinned Terraform
   CLI on `PATH` and a clean shell (no `TF_CLI_ARGS*`, `TF_DATA_DIR`,
   `TF_WORKSPACE`, `TF_INPUT`, `TF_IN_AUTOMATION`, `TF_LOG*` or `ARM_*` overrides).
3. From the repository root, point the script at an existing, access-restricted,
   encrypted backup directory outside any checkout:

   ```powershell
   .\scripts\migrate-platform-state.ps1 -Subscription '<subscription-id>' `
       -StateResourceGroup '<state-resource-group>' -StateAccount '<state-account>' `
       -StateContainer '<container>' -Environment dev `
       -BackupDirectory '<protected-backup-directory>' -ApproveStateMigration
   ```

   Review the displayed destination and backup path; type `migrate` only
   when both are correct. The script checks private backend settings and an
   unused blob key, verifies a local recovery copy, then runs
   `terraform init -migrate-state -backend-config=backend.hcl`. At Terraform's
   prompt, accept only the copy from local state to the empty Azure backend.
   Stop if Terraform asks to overwrite remote state or migrate other workspaces.
4. Wait for the script to verify the remote state lineage, serial and exact
   resource instance inventory (including the count). Only then archive any
   remaining platform `terraform.tfstate` and `terraform.tfstate.backup` files
   outside the checkout. Keep the verified recovery copy and the generated
   `backend.tf` and `backend.hcl`. Have the approved writer run
   `deploy.ps1 -Stage platform -ApproveBackendInitialization -PlanOnly`
   with the same target selection, **without** `-LocalState`. Stop if the plan
   proposes recreating existing resources or shows other unexpected changes.
   Verify the intended runner can use the backend before revoking the
   temporary grant and handing off subsequent stages.

If Terraform is interrupted or verification fails, stop before any rerun,
plan or apply. Keep all local state, the protected backup, backend config and
any remote blob versions. Have the owner inspect the destination and compare it
to the backup privately to determine which snapshot is authoritative. If nothing
was copied, the owner can approve retrying in a clean checkout from the verified
local backup. If a blob exists, use a separately reviewed recovery procedure;
do not delete it, force a state push, or initialize a different key to work around
the failure. Never commit state or attach it to GitHub.

## Outputs

```powershell
terraform -chdir=terraform output -raw resource_group_name
terraform -chdir=terraform output -raw foundry_project_endpoint
terraform -chdir=terraform output -raw model_router_deployment_name
terraform -chdir=terraform output -raw model_deployment_name
terraform -chdir=terraform output -json model_deployment_names
terraform -chdir=terraform output -json model_preview_encrypted_reasoning
terraform -chdir=terraform output -raw management_virtual_network_name
terraform -chdir=terraform output -json private_host_virtual_network_ids
terraform -chdir=terraform output -raw management_nat_gateway_name
```

Use `model_router_deployment_name` for standard publishing (`model_deployment_name`
for fixed models). `management_nat_gateway_name` returns
`nat-jumpbox-<base>-<env>` when management NAT or jumpbox is enabled, else `null`.

## Separately scoped production considerations

These are future production-hardening items outside the sample scope:

- Separate platform ownership of BYOR backing services via deliberate state migration (never duplicate modules).
- Integrate VNets and private DNS with enterprise hub/firewall/DNS resolver and route diagnostics to a central Log Analytics workspace.
- Configure and test alert delivery ([Lab alerts](../docs/lab-diagnostics.md#terraform-managed-alert-delivery)) and backup/restore runbooks.
- Enforce user authz, owner-scoped history, distributed admission limits before scale-out, and per-agent least-privilege Entra roles.
- Pin model versions, test RAI policies before promotion, raise `ai_search_replica_count >= 2` for SLA, and enforce locked, versioned, Entra-only private Terraform state.

## Related content

- [Credentials and protected state](../docs/credentials.md) · [Private deployment](../docs/private-deployment.md)
- [The Lab](../workbench/README.md) · [Bastion](bastion/README.md) · [Agent monitoring](monitoring/README.md) · [CI runner](runner/README.md)
