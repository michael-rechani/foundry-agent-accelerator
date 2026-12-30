# Deploy the Lab: fresh install

<a id="deploy-the-lab"></a>

[Home](../README.md) / [Docs](README.md) / [The Lab](../workbench/README.md) / Deploy

Follow this runbook to install a new Lab and verify your first agent reply.
Start with the [short deployment checklist](zero-to-first-reply.md), or
[try the Lab without Azure](../workbench/README.md#local-development).
If your Lab is already running, see [Lab releases and rollback](lab-release-and-rollback.md)
or [Day 2 operations](day-2.md).

## In this guide

- [Stage order on a fresh clone](#stage-order-on-a-fresh-clone)
- [Fresh-install prerequisites](#fresh-install-prerequisites)
- [Bootstrap the private state backend](#bootstrap-the-private-state-backend)
- [Create the sign-in app registration](#create-the-sign-in-app-registration)
- [Prepare reduced-size inputs](#fresh-install-reduced-size-profile)
- [Run preflight](#run-fresh-install-preflight) and [apply the platform](#apply-the-platform)
- [Establish private access](#establish-and-verify-private-access)
- [Deploy from the private host](#deploy-the-lab-from-the-private-host)
- [Publish agents and verify a first reply](#publish-the-agents-and-verify-a-first-reply)
- [Fresh-install approval and acceptance gates](#fresh-install-approval-and-acceptance-gates)
- [Fresh-install troubleshooting](#fresh-install-troubleshooting)
- [1. Confirm prerequisites and state ownership](#1-confirm-prerequisites-and-state-ownership)
- [2. Configure and initialize](#2-configure-and-initialize)
- [3. Bootstrap only a new Lab](#3-bootstrap-only-a-new-lab)
- [4. Build and select an immutable image](#4-build-and-select-an-immutable-image)
- [5. Plan and review the image rollout](#5-plan-and-review-the-image-rollout)
- [6. Apply the approved plan and clean up](#6-apply-the-approved-plan-and-clean-up)
- [7. Verify the deployed application](#7-verify-the-deployed-application)
- [Release, rollback, and recovery](#release-rollback-and-recovery)

## Deployment

`deploy.ps1` orchestrates preflight checks, state backend, platform, Lab
foundation, private image build, Lab rollout, and verification. With no
`-Stage`, it runs `preflight`, `platform`, `lab-foundation`, `image`, `lab` and
`verify`. `bootstrap`, `runner`, `identity` and `agents` run only when you name
them. Don't use the default stage list for a first install; follow the
sequence below and run `agents` separately (`verify` runs before `agents`
when both are requested together). Each Terraform
stage prints its plan and applies only after you type `apply`; `-PlanOnly`
stops at the first stage with changes and skips image builds, runtime checks,
and agent publication. A plan that deletes or replaces a resource is
[refused](upgrading.md#plans-that-delete-or-replace-resources). Use an authorized private host for stages that access
remote state; the initial local-state platform apply below is a reviewed
exception. For an existing Lab or a manual image rollout, skip to
[Confirm prerequisites and state ownership](#1-confirm-prerequisites-and-state-ownership).

### Stage order on a fresh clone

This sequence is for a **new** installation only. If an installation already
exists, [adopt the existing platform](../terraform/bootstrap/README.md#adopt-an-existing-platform).
Read the [approval and acceptance gates](#fresh-install-approval-and-acceptance-gates)
before running any stage. The sequence has offline test coverage, but it hasn't
been exercised end to end on a fresh Azure subscription.

0. [Check prerequisites](#fresh-install-prerequisites).
1. [Bootstrap the private state backend](#bootstrap-the-private-state-backend)
   in a retained working copy, then
   [create the sign-in app registration](#create-the-sign-in-app-registration).
2. [Write inputs](#fresh-install-reduced-size-profile) in a clean checkout.
3. [Run preflight](#run-fresh-install-preflight) against those inputs.
4. [Apply the platform](#apply-the-platform). Path A uses remote state from a
   private host; Path B uses local state for the initial apply only.
5. [Establish and verify private access](#establish-and-verify-private-access)
   and confirm the required state is remote.
6. [Deploy the Lab](#deploy-the-lab-from-the-private-host) from the private host.
7. [Publish agents and verify a first reply](#publish-the-agents-and-verify-a-first-reply).

`-StateResourceGroup` defaults to `rg-tfstate`, the resource group that
`terraform/bootstrap` creates. If you choose a different group, pass the same
`-StateResourceGroup` to bootstrap, input preparation, and every stage that
uses the backend. Those stages also need `-StateAccount` and `-StateContainer`.
The examples use the default region (`westus3`), base name (`aifnd`), and
environment (`dev`). If you change them, pass the same `-Location` to the
subscription check and input writer, and keep `-Location`, `-BaseName`, and
`-Environment` consistent with the prepared inputs when invoking `deploy.ps1`.

The helper creates missing ignored input files (`backend.hcl`, `terraform.tfvars`,
`dev.tfvars`) without overwriting existing ones. New non-`dev` registry names
include a subscription+environment hash (`dev` preserves its original name).
Before initializing, the helper checks backend settings via Azure Resource
Manager (ARM), rejects conflicting backend files or local state, and resolves
the blob hostname to a private address. DNS resolution alone does not prove
the host can connect or the selected identity can access blobs.
Confirm unused state keys separately; `-ApproveBackendInitialization` only
acknowledges state access.

The GitHub runner is the default state writer. Document any approved
non-runner exception, including an initial install without a runner. Never use
a public backend fallback. The optional [runner](../terraform/runner/README.md)
and [deploy identity](../terraform/identity/README.md) stages are not needed
for this install and do not replace the Lab's sign-in app registration.

### Fresh-install prerequisites

You need these before you start. Every role is the narrowest one the stage
needs; Owner covers all the Azure ones.

| You need | Scope | Why |
| --- | --- | --- |
| Owner, or Contributor plus User Access Administrator (or Role Based Access Control Administrator) | Subscription | The platform creates the resource group and assigns roles to managed identities. |
| Application Developer, or a tenant that lets users register apps | Microsoft Entra tenant | Create the Lab's [sign-in app registration](#create-the-sign-in-app-registration). |
| Cloud Application Administrator or Application Administrator, or someone who holds it | Microsoft Entra tenant | Grant admin consent and assign users to the sign-in app. |
| Network Contributor | The private host's VNet (Path A only) | Peer the host VNet and link private DNS zones. |
| Storage Blob Data Contributor (or equivalent blob and lease permissions) | Private state account or container | Read, lock, and write remote state. Bootstrap grants this to its operator by default; a different writer needs its own grant. Subscription-level management roles alone don't grant blob access. |
| Registry push and pull | Lab registry, once `lab-foundation` creates it | The identity running `image` must be able to push and pull for the digest check. The Lab's pull identity is separate. |
| Your Microsoft Entra object ID (`az ad signed-in-user show --query id -o tsv`) | Microsoft Entra tenant | The platform requires `deployment_principal_id`. Terraform grants that person **Foundry User** on the project (`deployer_foundry_user` in [`terraform/agent-access.tf`](../terraform/agent-access.tf)), so the deployer can publish the flagship agents. Pass it to the input writer as `-DeploymentPrincipalId`. |
| Foundry User for anyone else who publishes | The Foundry project, after the platform exists | Other people, or a private runner, that publish agents need their own grant. This repository doesn't assign those; see [permissions](permissions.md#not-assigned-by-this-repository). |
| Admin on the GitHub repository | Your fork | Only for the optional `identity` and `runner` stages. |
| Model Router quota: 250 units of `GlobalStandard` | Subscription and region | The default model deployment. |
| A supported region: `westus3` (default), `westus`, `northcentralus` or `southcentralus` | Subscription | Terraform rejects other regions. |
| A private host with Docker, PowerShell 7, Terraform, Azure CLI and Python | Path A or Path B | Path A needs it before the platform plan. Both paths use it for the Lab. Allow approved outbound access for sign-in and for downloading providers, build inputs, and Python dependencies. |

Azure Policy can still deny an action these roles allow, for example a policy
that blocks private endpoints or requires tags.

Run the read-only subscription check first, from any machine that can reach
Azure Resource Manager. It needs no inputs and changes nothing:

```powershell
./scripts/install-tools.ps1 -Check
az login --tenant '<tenant-id>'
az account set --subscription '<subscription-id>'
./scripts/check-subscription.ps1 -Subscription '<subscription-id>' -Location westus3
```

It first checks that the Azure CLI's current tenant is the subscription's
tenant, because the directory lookups use that tenant; if they differ, it
fails and skips the identity checks. It reports PASS, WARN or FAIL, with a fix, for the tools, your Azure roles,
your right to create the sign-in app registration, the region, resource
provider registrations (including `Microsoft.Consumption` for the budget
alert), service availability in the region and the Model Router quota. It
exits with code 1 on any FAIL. Add `-Json` for a machine-readable report or
`-NoSignIn` if you'll deploy a Lab without sign-in. It doesn't check Azure
Policy or live capacity for AI Search, Cosmos DB, Container Apps, or routed
models.

To check the same things by hand, check the [tool versions](tool-versions.md),
permissions and Azure subscription:

```powershell
./scripts/install-tools.ps1 -Check
az login
az account set --subscription '<subscription-id>'
az account show --query '{name:name,id:id,tenantId:tenantId}' --output table
$me = az ad signed-in-user show --query id --output tsv
az role assignment list --assignee $me --include-inherited --include-groups `
  --subscription '<subscription-id>' --query '[].roleDefinitionName' --output tsv
```

Activate Owner, or both Contributor and one of User Access Administrator and
Role Based Access Control Administrator. Azure
Policy can still deny an action those roles allow. Publishing also needs
Foundry User on the project. Terraform grants it to the deployer you name in
`deployment_principal_id`; [anyone else who publishes](permissions.md#not-assigned-by-this-repository)
needs their own grant.
This prints missing providers; register only those required for the approved
deployment:

```powershell
$required = 'Microsoft.App', 'Microsoft.Authorization', 'Microsoft.CognitiveServices',
  'Microsoft.Compute', 'Microsoft.Consumption', 'Microsoft.ContainerRegistry', 'Microsoft.DocumentDB',
  'Microsoft.Insights', 'Microsoft.KeyVault', 'Microsoft.ManagedIdentity',
  'Microsoft.Network', 'Microsoft.OperationalInsights', 'Microsoft.Search',
  'Microsoft.Storage'
$registered = az provider list --subscription '<subscription-id>' `
  --query "[?registrationState=='Registered'].namespace" --output tsv
$required | Where-Object { $_ -notin $registered }
```

For each missing provider needed in the approved subscription, run:

```powershell
az provider register --subscription '<subscription-id>' --namespace '<namespace>' --wait
```

For the default Model Router profile, check that the Model Router
`GlobalStandard` quota has at least 250 units free (`limit - used`) in
`westus3`, or check the region and capacity you intend to use:

```powershell
az cognitiveservices usage list --location westus3 --subscription '<subscription-id>' `
  --query "[?contains(name.value, 'GlobalStandard')].{name:name.value,used:currentValue,limit:limit}" `
  --output table
```

Request more quota or select another supported `-Location` before preparing
inputs. Preflight checks providers and model quota, not AI Search, Cosmos DB
or Container Apps capacity. Approve the
[estimated costs](lab-configuration-and-cost.md#what-a-fresh-install-costs)
before applying.

### Bootstrap the private state backend

From a **retained working copy**, after backend approval, run bootstrap without
preflight. The initial local-state bootstrap needs ARM access, not blob data
access. Use a globally unique storage account name of 3–24 lowercase letters
and digits and a container name without `--`.

```powershell
./deploy.ps1 -Subscription '<subscription-id>' -StateAccount '<approved-account>' `
  -StateContainer '<approved-container>' -Stage bootstrap
terraform -chdir=terraform/bootstrap output -raw blob_private_dns_zone_id
```

Record the zone ID for the next step. Protect `terraform/bootstrap/dev.tfvars`
and bootstrap's local state; don't copy them to the clean checkout, Git,
issues, or chat.

**Path A (existing private host):** add the reviewed VNet ID to
`terraform/bootstrap/dev.tfvars` in the retained copy and rerun the bootstrap
command. Verify peering and the shared blob DNS link in the plan before applying:

```hcl
peered_virtual_network_ids = {
  host = "/subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.Network/virtualNetworks/<vnet>"
}
```

If the VNet already uses a different private blob zone for the same namespace,
follow [the adoption guidance](../terraform/bootstrap/README.md#adopt-an-existing-platform)
instead of creating a conflicting link.

### Create the sign-in app registration

The Lab turns on Microsoft Entra sign-in by default. Create its app
registration before you write the inputs. You add the redirect URI later,
because the Lab's address exists only after the `lab` stage.

Run these commands in the selected subscription's tenant. Stop if any
command fails or the assignment check doesn't print `true`.

```powershell
$app = az ad app create --display-name 'Foundry Agent Lab' `
  --sign-in-audience AzureADMyOrg --enable-id-token-issuance true | ConvertFrom-Json
az ad sp create --id $app.appId
az ad sp update --id $app.appId --set appRoleAssignmentRequired=true
az ad sp show --id $app.appId --query appRoleAssignmentRequired --output tsv
az account show --query tenantId --output tsv   # the tenant ID
$app.appId                                      # the client ID
```

Pass both IDs to the input writer below. The registration needs no client
secret. After the `lab` stage, add the redirect URI, assign users, and have
an administrator grant consent:

```powershell
$url = terraform -chdir=workbench/infra output -raw private_url
az ad app update --id '<client-id>' --web-redirect-uris "$url/.auth/login/aad/callback"
```

Use the exact HTTPS URL from the output, not the private IP. Assign users
under **Enterprise applications** > the app > **Users and groups**. Confirm
**Assignment required?** is **Yes** and ask the tenant administrator to
grant consent. Use a regular assigned test user to verify sign-in; Global
Administrators are exempt from the assignment requirement. See
[Turn on Entra sign-in](lab-pages-and-access.md#turn-on-entra-sign-in).

To deploy without sign-in, skip this section and pass `-NoSignIn` to the
input writer. Everyone who can reach that Lab shares its saved chats, so use
it only with example inputs.

### Fresh install: reduced-size profile

This profile picks smaller sizes where the code allows it. It is not a
low-cost option: the private Container Registry and the platform services still
have fixed monthly costs ([cost guide](lab-configuration-and-cost.md)).
[`prepare-fresh-install.ps1`](../scripts/prepare-fresh-install.ps1) is an
offline input writer for verified **new** installations only. It refuses
existing local inputs, backend files, or initialized roots, and requires a
reviewed bootstrap-owned blob Private DNS zone ID:

Use the existing approved account, container and zone ID from
[bootstrap](#bootstrap-the-private-state-backend). Run the generator from a
**separate clean checkout of the same commit**. On Path A, use a checkout on
the private host:

```powershell
./scripts/prepare-fresh-install.ps1 -ConfirmNewInstallation `
  -Subscription '<subscription-id>' -StateAccount '<approved-account>' `
  -StateContainer '<approved-container>' -StateResourceGroup '<approved-group>' `
  -BlobPrivateDnsZoneId '<reviewed-bootstrap-owned-zone-resource-id>' `
  -MonthlyBudget 100 `
  -BudgetRecipient '<operator-email>' -BudgetStartDate '<YYYY-MM-01T00:00:00Z>' `
  -EntraTenantId '<tenant-id>' -EntraClientId '<client-id>' `
  -DeploymentPrincipalId (az ad signed-in-user show --query id --output tsv)
```

Replace `100` with your approved monthly alert amount in the subscription's
billing currency. The writer needs both sign-in IDs, or `-NoSignIn` for a Lab
without sign-in.
It also needs `-DeploymentPrincipalId`: the deployer's Entra object ID, which
Terraform grants Foundry User on the project. Without it, the platform plan
fails. It rejects the all-zero placeholder GUID for any of these IDs.
[`workbench/infra/minimal.tfvars.example`](../workbench/infra/minimal.tfvars.example)
shows the smallest set of Lab inputs for a manual setup. Don't copy it to
`dev.tfvars` if you used the input writer: `deploy.ps1` refuses both formats
in the same checkout.

Never run `-Stage bootstrap` in this checkout: `deploy.ps1` refuses it
whenever the prepared JSON inputs exist.

By default, `terraform/terraform.tfvars.json` selects single-region `westus3`,
Basic Search (1 replica, the `ai_search_sku = "basic"` override), `model_deployment = null`,
and leaves `model_router_deployment` unset, so Terraform's default cost-capped
Model Router applies (`model-router`, non-Preview, `GlobalStandard`, `$0` idle;
see `model_router_deployment` in [`terraform/variables.tf`](../terraform/variables.tf)
for the model list and the default capacity of `250`). `workbench/infra/dev.tfvars.json` inherits
`model-router` (`agent_creation_model = null`), keeps authoring off, and sets
the resource-group `lab_budget` alert (delayed notification, not a spend cap;
does not cover separate backend/runner groups). Pass `-DisableModelRouter` (and
optionally `-ModelCapacity`) to pin `gpt-4.1-mini` (`2025-04-14`,
`GlobalStandard`) instead. Never copy this profile onto an existing deployment
(Basic Search SKU changes replace the service and drop indexes). Private ACR
and platform services still incur fixed costs.

**Path A only:** add the same VNet to the ignored
`terraform/terraform.tfvars.json`:

```json
"private_host_virtual_networks": {
  "host": {
    "id": "/subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.Network/virtualNetworks/<vnet>"
  }
}
```

The platform adds workload-VNet peering and links the other platform private
DNS zones. The Lab stages use the same host list for the Lab registry and
Container Apps DNS zones. The host key can contain up to 30 lowercase letters,
digits or hyphens, starting with a letter or digit. The host network must
not overlap the networks it peers with: state (`10.44.0.0/24` by default)
and workload (`10.42.0.0/16` by default). The platform operator needs Network
Contributor on the host VNet. If the host already routes to the workload VNet, set
`"create_peering": false` next to `id` to create only DNS links. For custom
DNS, link the zones to the resolver VNet or forward the `privatelink.*` names
and Container Apps domain to a resolver that can answer them.

### Run fresh-install preflight

In the clean checkout, run preflight after writing the inputs:

```powershell
./deploy.ps1 -Subscription '<subscription-id>' -Stage preflight
```

Fix any errors before applying. A standalone `preflight` doesn't check
stage-specific tools, so check Docker and Python on the private host before
you need them. Preflight warns, without failing, when `Microsoft.Consumption`
isn't registered. The generated inputs set `lab_budget`, so register that
provider before applying the Lab unless you have deliberately removed the
alert from the reviewed inputs.

Quota preflight evaluates effective JSON inputs (`terraform/terraform.tfvars.json`,
including default `model-router` and any `model_router_triage_deployment`) and
fails closed on missing/insufficient quota, HCL/env overrides (`TF_VAR_*`,
`TF_CLI_ARGS*`), or unresolved Router capacity.

### Apply the platform

**Path A:** from the private host, confirm private DNS
(`nslookup '<account>.blob.core.windows.net'`), HTTPS reachability, and Entra
blob access. Approve the state writer, including permission to lock state
during a plan. Verify that `ai-foundry/<environment>.tfstate` is unused, then
review the plan:

```powershell
./deploy.ps1 -Subscription '<subscription-id>' -StateAccount '<account>' `
  -StateContainer '<container>' -ApproveBackendInitialization -Stage platform -PlanOnly
```

Repeat without `-PlanOnly` only after approval. `-ApproveBackendInitialization`
acknowledges state access; it does not verify ownership for you.

**Path B:** with the local-state exception approved, review and apply the
initial platform plan only. Protect the local state; it can contain secrets.
Do not run Lab stages from that machine.

```powershell
./deploy.ps1 -Subscription '<subscription-id>' -Stage platform -LocalState
```

**Production egress (optional):** outbound internet access from the agent and
Lab subnets is open by default. For production, turn on the optional Azure
Firewall (`egress_firewall_mode = "create"`) before this apply, so the tier is
chosen at install time. See
[Production security for agents](agent-security.md).

### Establish and verify private access

**Path A:** verify that Foundry and Cosmos resolve to private addresses from
the approved host:

```powershell
nslookup '<foundry-account>.services.ai.azure.com'
nslookup '<cosmos-account>.documents.azure.com'
```

If the DNS links are missing, review the host VNet inputs and rerun the
platform plan. The Lab registry and Container Apps names get their DNS zones
during the next stage. Separately approve the Lab ingress source range, then
use the same host key in `workbench/infra/dev.tfvars.json`. Add these
properties inside the existing JSON object:

```json
"approve_private_host_ingress": true,
"private_host_ingress_cidrs": { "host": ["10.52.0.10/32"] }
```

Use your approved RFC 1918 IPv4 subnet or `/32` inside that VNet. The Lab
reads host VNet IDs from platform state; supply `private_host_virtual_network_ids`
if not using platform state. These rules don't open the internal Container Apps environment to the
internet. To move bootstrap's own state to the private backend, use the
same reviewed procedure as in Path B step 4.

**Path B:** follow the
[staged private access sequence](../terraform/bootstrap/README.md#fresh-subscription-staged-private-access).
After the initial platform apply:

1. Read the management VNet ID with
   `terraform -chdir=terraform output -raw management_virtual_network_id`.
   Add it to `peered_virtual_network_ids` in the retained bootstrap inputs.
   Rerun the bootstrap stage there and review both peering directions and the
   shared blob DNS link.
2. Establish an approved host in the management VNet. The
   [optional administration resources](../terraform/README.md#optional-administration-resources)
   are off by default. A jumpbox, Bastion, runner, public IP, admin account,
   and shared egress each need their own applicable approval; there is no
   public fallback for state access.
3. Before either migration, confirm the state account, agent storage, and
   Azure Monitor blob names resolve privately from the approved host.
   Verify HTTPS reachability and Entra access to the state container.
4. Transfer the retained bootstrap state and inputs over a secure channel.
   [Migrate bootstrap's state](../terraform/bootstrap/README.md#move-this-roots-own-state-into-the-container).
5. Follow [Migrate fresh-install platform state](../terraform/README.md#migrate-fresh-install-platform-state)
   for the reviewed migration and temporary state-writer approval.
   `deploy.ps1` never migrates state automatically. Don't continue until the
   remote state is verified.
   The migration procedure includes a private-host platform plan **without**
   `-LocalState`; stop if it proposes unexpected changes or recreation.

### Deploy the Lab from the private host

From the prepared checkout on the private host, verify that
`ai-foundry/workbench-<environment>.tfstate` is unused. Review and approve the
foundation plan first:

```powershell
$deploy = @{
  Subscription = '<subscription-id>'
  StateAccount = '<account>'
  StateContainer = '<container>'
  ApproveBackendInitialization = $true
}
./deploy.ps1 @deploy -Stage lab-foundation
```

Carry forward any nondefault state group, environment, base name, or region
in `$deploy`. `lab-foundation` creates the private registry before the image
exists and skips if the app already exists. Before approving the image
push, confirm the registry login and regional data endpoint names resolve
privately, the Docker engine can reach them, and your identity can push and
pull. The `image` stage doesn't prompt before the push. Run it only after
approval, then review and apply the Lab plan:

```powershell
./deploy.ps1 @deploy -Stage image
./deploy.ps1 @deploy -Stage lab
```

`image` records the immutable digest in ignored `workbench/infra/image.auto.tfvars`.
It reuses an existing digest unless you pass `-Tag` to build a new image.
`lab` deploys the recorded digest; it doesn't build the image itself.

### Publish the agents and verify a first reply

For the default signed-in Lab, finish the [sign-in registration](#create-the-sign-in-app-registration)
now. Then run the signed-out check from the private host with the same
backend flags:

```powershell
./deploy.ps1 @deploy -Stage verify
terraform -chdir=workbench/infra output -raw private_url
```

This checks `/healthz` and that `/api/config` requires sign-in. It doesn't
check an authenticated session or call a model. Open the output URL on the
approved private network and sign in to confirm browser access.

After separate publication approval, run `agents` from the private host as
the deployer granted Foundry User (or another approved publisher). The stage
asks for confirmation for each of the four flagships and reads the
Foundry project and model deployment from platform outputs. Use `-AgentModel
'<deployment>'` only to override the model deliberately. To publish a
different set, see [Private deployment](private-deployment.md).

```powershell
./deploy.ps1 @deploy -Stage agents -Agent flagship
```

Verify dependencies and routes after publication. For a signed-in Lab, send
one approved sample message in the browser and follow the
[signed-in verification guidance](#7-verify-the-deployed-application).
`verify` refuses `-IncludeAgentCall` when sign-in is enabled. For a Lab
without sign-in, run `verify` after publication; it checks dependencies and
storage without calling a model by default. After separate approval for a
test reply, add `-IncludeAgentCall` to send one sample to the default agent:

```powershell
./deploy.ps1 @deploy -Stage verify -IncludeAgentCall
```

### Fresh-install approval and acceptance gates

Preparing inputs does not authorize live Azure changes. Authorize subscription,
backend ownership, networking, plans, image push, identity setup, agent
publication, and billable checks separately.

Platform defaults omit the jumpbox (no `nat-jumpbox`). The `runner` stage
requires an already-provisioned NAT gateway (verified via ARM), shared-egress
approval, and nonempty RFC1918 endpoint allowlists (outbound HTTPS only; no
data access). If using the optional runner for the image build, run
`lab-foundation` from an already approved private host with state access
first. Collect the Lab registry's `registry` and `data` private endpoint IPs
for the runner allowlist before running `image` there.

Track readiness across distinct gates:

| Status | Required evidence |
| --- | --- |
| Inputs prepared | Reviewed source and ignored inputs only. |
| Infrastructure installed | Approved private resources, immutable image, and healthy `/healthz`. |
| Agent-ready | Explicitly published flagship agents and verified routes (billable approval). |
| Authoring-ready | Operator key or Entra creator allowlist configured, project-scoped **Foundry User** verified (confirmed sufficient without Foundry Project Manager in [permissions](permissions.md#test-whether-the-lab-needs-foundry-project-manager)), and live create/invoke/delete passed. |
| Demo-ready | Approved example end-to-end scenario passes with retained evidence. |

Hosted CI runs `workbench/scripts/build.ps1 -SmokeOnly` (allowlisted context,
non-root imports without Docker networking, static frontend checks; no Azure
push). To reach `foundry: ready` in `/api/health/dependencies` on a fresh
install, [publish the flagship agents first](#publish-the-agents-and-verify-a-first-reply).

### Fresh-install troubleshooting

| What you see | What to do |
| --- | --- |
| Preflight says to bootstrap first or cannot find `terraform.tfvars.json`. | [Bootstrap](#bootstrap-the-private-state-backend) in the retained copy, then [write inputs](#fresh-install-reduced-size-profile) in the clean checkout. |
| Prepared JSON forbids bootstrap, or the input writer finds existing artifacts. | Use the retained copy for bootstrap and a separate clean checkout for the inputs. Don't delete state to make it pass. |
| `Unsupported Terraform Core version` or Terraform 1.17 found. | [Install Terraform 1.16](tool-versions.md#install-terraform-116); the roots pin `~> 1.16.4`. |
| Backend initialization asks for approval, or automatic migration is forbidden. | Verify state ownership and the key before adding `-ApproveBackendInitialization`. If local state or backups exist, follow the [reviewed migration procedure](../terraform/README.md#migrate-fresh-install-platform-state); the deploy script won't migrate them. |
| Too little model quota, or `-ModelCapacity` and `-ModelQuotaName` no longer override inputs. | Request quota, choose a supported region, or review the effective `model_router_deployment` or `model_deployment`. The input writer only uses `-ModelCapacity` with `-DisableModelRouter`. |
| State, registry or Lab names don't resolve privately, or the private host gets HTTP 403. | Check private DNS and network access from the approved host. If Lab DNS is private but ingress returns 403, check the source IP against the approved range. See [private access](#establish-and-verify-private-access). |
| Runner requires `-RunnerNatGatewayName`. | Check the approved existing NAT, shared-egress approval, and private endpoint allowlists in the [runner gates](#fresh-install-approval-and-acceptance-gates). |
| `No image digest. Run -Stage image first.` | Run `image` on the private host, then `lab`. |
| `Name the hosted agents to publish with -Agent`, or Foundry/Cosmos isn't ready. | Use `-Agent flagship` for the sample set. Verify agent routes and dependencies, then see [Lab diagnostics](lab-diagnostics.md#symptom-to-fix-index) if they aren't ready. |

The manual Lab rollout below is for operators managing the Lab root or an
existing deployment.

### 1. Confirm prerequisites and state ownership

The Foundry project comes from the platform stage, so you don't need one before
you start. Agents are published later with `-Stage agents` (billable) and aren't
needed to deploy the Lab. You do need the items in the
[Fresh install prerequisites](#fresh-install-prerequisites) table: authenticated Azure
access, Terraform 1.16.4, and an approved private-network path to the private
state backend and workload. `winget install Hashicorp.Terraform` now installs
1.17.x, which fails the pin; see
[install Terraform 1.16](tool-versions.md#install-terraform-116).

- **Telemetry deployments:** When `enable_front_door = true` and
  `enable_telemetry = true` (the Lab default), `Azure/avm-res-cdn-profile/azurerm`
  creates an empty subscription-scope telemetry deployment. Platform AVM
  telemetry is off by default. Set `enable_telemetry = false` when running
  with a resource-group-scoped identity
  ([Not assigned by this repository](permissions.md#not-assigned-by-this-repository)).
- **Managed identity token cache:** Grant temporary roles before starting a
  runner VM. IMDS caches tokens up to 24 hours; after a late grant, deallocate
  and start the VM before retrying, and remove temporary grants afterward.
- **State isolation and locking:** Lab infrastructure uses its own state key
  (`ai-foundry/workbench-<env>.tfstate`), separate from platform state
  (`ai-foundry/<env>.tfstate`), where `<env>` is your environment (`dev` by
  default), with Entra auth, blob-lease locking, versioning,
  soft-delete, and disabled public/shared-key access. Note that locked AzureRM
  plans update state-blob lock metadata and ETags (creating retained blob
  versions); verify state contents and post-lock metadata rather than expecting
  an unchanged ETag.
- **State safety:** For deliberate local-to-remote migrations, verify the target
  key is unused, use `init -migrate-state -backend-config=backend.hcl`, compare
  lineage and resource IDs, and keep local backups. Stop if any plan tries to
  recreate existing resources. Keep secrets in Azure Key Vault; runtime access
  is keyless managed identity.

### 2. Configure and initialize

Create or review local `workbench/infra/dev.tfvars` and `backend.hcl` from
their `.example` templates (never commit them, or a local `backend_override.tf`).

- **Platform state wiring:** Set `platform_state` in `dev.tfvars` (or `{}` for
  the `terraform/bootstrap` defaults) so the Lab reads resource group, VNet,
  Foundry, Cosmos DB, and AMPLS names from platform outputs via Entra ID.
  Explicit overrides in `dev.tfvars` take precedence. If neither an override
  nor the platform state supplies `monitor_private_link_scope_name`, the Lab
  warns and falls back to `ampls-aifnd-dev`. That fallback is only correct for
  `base_name` `aifnd` and environment `dev`; for any other name, set
  `monitor_private_link_scope_name`. The default state resource group is
  `rg-tfstate` (`platform_state.resource_group_name`).
- **Canonical inputs (operator only):** If you keep one canonical
  `<env>.tfvars` (everything except `image_digest`) alongside the private state
  blob, download it before planning so stale local files never drop agent
  creation, secrets, or alerts. Skip this if you don't keep such a copy; the
  blob name below is your own convention:

```powershell
az storage blob download --auth-mode login --subscription '<state-subscription-id>' --account-name '<state-account>' --container-name '<state-container>' --name '<state-key-prefix>/workbench-<env>.tfvars' --file workbench/infra/dev.tfvars
terraform -chdir=workbench/infra init -backend-config=backend.hcl
terraform -chdir=workbench/infra validate
```

Upload the updated file after reviewed input changes.

### 3. Bootstrap only a new Lab

Skip if the Lab registry already exists. Never run `bootstrap_only=true`
against an existing app (`prevent_destroy` guards the Container App, and
`deploy.ps1` inspects `terraform show -json` before allowing foundation mode):

```powershell
$plan = Join-Path $env:TEMP ("ai-foundry-lab-bootstrap-" + [guid]::NewGuid().ToString("N") + ".tfplan")
terraform -chdir=workbench/infra plan -var-file=dev.tfvars -var=bootstrap_only=true "-out=$plan"
terraform -chdir=workbench/infra show "$plan"
```

Review and apply with step 6, then continue to step 4.

### 4. Build and select an immutable image

`workbench/scripts/build.ps1 -Private` stages only `.dockerignore`-allowed
files: every top-level `*.py` module (except tests and `verify_private.py`),
`agent_runtime/`, `agent_templates/agents/*.json`, and vendored
`basic_agent_source/` (verified against `hosted-agents/basic-responses-agent/`
by `test_image_context.py`). New package directories need matching Dockerfile,
`.dockerignore`, and `build.ps1` entries. Both Docker stages and CI containers
pin base-image digests (refresh deliberately for security patches).

Run from an authorized private-network host with Linux Docker (or Podman as
`docker`), Azure CLI, registry push/pull RBAC, and private DNS to ACR. The
helper validates imports as non-root, verifies digest parity (or config digest
on Podman), and pulls back by immutable digest:

```powershell
./workbench/scripts/test-build.ps1  # offline check
./workbench/scripts/build.ps1 -Private -Subscription '<workload-subscription-id>' -Registry '<registry-name>' -Tag '<unique-release-tag>'
```

Record the returned digest and prior recovery image. Terraform reads
`image_digest` only on initial creation (via local
`workbench/infra/image.auto.tfvars` from
[`image.auto.tfvars.example`](../workbench/infra/image.auto.tfvars.example);
mutable tags are rejected). For subsequent image updates on an existing Lab,
use [Deploy a new image from GitHub Actions](lab-release-and-rollback.md#deploy-a-new-image-from-github-actions).

**Fallback without a private Docker engine (requires explicit public-resource approval):**
Build in a temporary authenticated Basic ACR (admin user & anonymous pull off)
via `build.ps1` without `-Private`, validate as non-root with `az acr run`
(`entryPoint: python`, `workingDirectory: /app`), import into the private ACR
by digest (`az acr import --name '<registry>' --registry '<temp-id>' --source 'workbench@<digest>' --image 'workbench:<tag>'`),
verify from the private host, and delete the temporary registry.

**Optional: SBOM and provenance.** Add `-Attest` to the `-Private` command to
push the image with an SBOM and build provenance
(`docker buildx build --sbom=true --provenance=mode=max`). The script pulls the
image back, re-runs the import check on it, and fails unless both attestations
are on the pushed digest. It then prints `IMAGE_SBOM_AND_PROVENANCE_VERIFIED=True`.

- It's off by default. `deploy.ps1` and the GitHub Actions deploy don't use it.
- It needs Docker with `buildx` and either a `docker-container` builder or the
  containerd image store. Podman and the classic builder can't write
  attestations. The runner installs only `docker.io`, so it has no `buildx`.
- The pushed digest is an image index, so it differs from a plain build of the
  same source. Try it in a test registry before you roll it to the Lab.
- The SBOM covers the final image stage only.

Read the attestations from the registry with:

```powershell
docker buildx imagetools inspect '<registry>.azurecr.io/workbench@sha256:<digest>' --format '{{ json .SBOM.SPDX }}'
docker buildx imagetools inspect '<registry>.azurecr.io/workbench@sha256:<digest>' --format '{{ json .Provenance.SLSA }}'
```

### 5. Plan and review the image rollout

```powershell
$plan = Join-Path $env:TEMP ("ai-foundry-lab-" + [guid]::NewGuid().ToString("N") + ".tfplan")
terraform -chdir=workbench/infra plan -var-file=dev.tfvars "-out=$plan"
terraform -chdir=workbench/infra show "$plan"
```

Verify the exact digest and confirm no unintended resource recreation.

### 6. Apply the approved plan and clean up

Applying a saved plan has no prompt — run only after reviewing step 3 or 5:

```powershell
try {
	terraform -chdir=workbench/infra apply "$plan"
	if ($LASTEXITCODE -ne 0) { throw "Apply failed; inspect state before replanning" }
} finally {
	Remove-Item -LiteralPath $plan -Force -ErrorAction SilentlyContinue
}
```

Always delete saved `.tfplan` files (even failed/abandoned ones) because they
can contain sensitive values.

### 7. Verify the deployed application

Retrieve `private_url` through an authorized private path and open it from an
approved source subnet (see [Access](lab-pages-and-access.md#access)). By
default (`entra_auth_enabled = true`), the Lab requires Microsoft Entra
sign-in. A Lab with `entra_auth_enabled = false` has shared history and no
sign-in; use example inputs only.

```powershell
terraform -chdir=workbench/infra output -raw private_url
./workbench/scripts/test-private.ps1 -BaseUrl '<verified-private-url>' -SignedOut
```

When `entra_auth_enabled = true`, EasyAuth redirects unauthenticated calls
(except `/healthz`). The signed-out command above checks only that `/healthz`
is ready and `/api/config` requires sign-in. Use a signed-in browser on the
approved ingress path to verify the rest. After the approved model call, save,
reopen, and delete an example chat to check storage. If you deliberately
disabled sign-in, use `test-private.ps1 -BaseUrl '<verified-private-url>'
-SkipAgentCall` instead to check dependencies and storage without a model call.
For an internal diagnostic, `verify_private.py --loopback` can run inside the
container with approved console access; it does not verify browser ingress or
Microsoft Entra sign-in.
Offline browser tests do not replace live verification.

Terraform owns runtime environment settings (`WORKBENCH_*`, allowlists,
endpoints, managed identity) and Cosmos data-plane resources; the runtime never
creates them.

## Release, rollback, and recovery

These procedures are in the [release and rollback guide](lab-release-and-rollback.md).

- <a id="prepare-a-model-router-rollback"></a>[Prepare a Model Router rollback](lab-release-and-rollback.md#prepare-a-model-router-rollback)
- <a id="deploy-a-new-image-from-github-actions"></a>[Deploy a new image from GitHub Actions](lab-release-and-rollback.md#deploy-a-new-image-from-github-actions)
  - <a id="which-path-to-use"></a>[Which path to use](lab-release-and-rollback.md#which-path-to-use)
  - <a id="check-the-workflow-with-a-dry-run"></a>[Check the workflow with a dry run](lab-release-and-rollback.md#check-the-workflow-with-a-dry-run)
  - <a id="using-your-own-fork-or-tenant"></a>[Using your own fork or tenant](lab-release-and-rollback.md#using-your-own-fork-or-tenant)
  - <a id="one-time-setup-for-a-new-subscription"></a>[One-time setup for a new subscription](lab-release-and-rollback.md#one-time-setup-for-a-new-subscription)
- <a id="redeploy-the-lab-image-fast-from-the-private-runner"></a>[Redeploy the Lab image fast from the private runner](lab-release-and-rollback.md#redeploy-the-lab-image-fast-from-the-private-runner)
  - <a id="before-you-start"></a>[Before you start](lab-release-and-rollback.md#before-you-start)
  - <a id="1-record-the-running-image"></a>[1. Record the running image](lab-release-and-rollback.md#1-record-the-running-image)
  - <a id="2-build-and-push-on-the-runner"></a>[2. Build and push on the runner](lab-release-and-rollback.md#2-build-and-push-on-the-runner)
  - <a id="3-roll-the-container-app-to-the-new-image"></a>[3. Roll the Container App to the new image](lab-release-and-rollback.md#3-roll-the-container-app-to-the-new-image)
  - <a id="4-check-the-new-revision"></a>[4. Check the new revision](lab-release-and-rollback.md#4-check-the-new-revision)
  - <a id="roll-back"></a>[Roll back](lab-release-and-rollback.md#roll-back)
  - <a id="what-causes-terraform-drift"></a>[What causes Terraform drift](lab-release-and-rollback.md#what-causes-terraform-drift)
- <a id="recover-after-a-subscription-suspension"></a>[Recover after a subscription suspension](lab-release-and-rollback.md#recover-after-a-subscription-suspension)

## Related content

- [The Lab](../workbench/README.md)
- [Zero to first reply](zero-to-first-reply.md) · [Day 2 operations](day-2.md) · [Tool versions](tool-versions.md)
- [Lab configuration, storage, and cost](lab-configuration-and-cost.md)
- [Lab diagnostics, alerts, and caching](lab-diagnostics.md)
- [Private deployment runbook](private-deployment.md)
- [Permissions reference](permissions.md)
- [Production security for agents](agent-security.md)
- [Documentation index](README.md)
