# Zero to your first agent reply

[Home](../README.md) / [Docs](README.md) / Zero to first reply

This page takes you from an Azure subscription and nothing else to your first
agent reply in the Lab. It puts the stages in the order that works, gives the
commands, and says what each stage needs. Each stage links to the runbook that
owns the detail.

> [!NOTE]
> The stage order and commands were checked against
> [`deploy.ps1`](../deploy.ps1),
> [`scripts/prepare-fresh-install.ps1`](../scripts/prepare-fresh-install.ps1),
> [Deploy the Lab](lab-deployment.md), and the
> [bootstrap README](../terraform/bootstrap/README.md). The offline tests
> `workbench/scripts/test-deploy.ps1` and `workbench/scripts/test-fresh-install.ps1`
> cover the stage order. This path has **not** been run end to end on a fresh
> Azure subscription, and the times below are rough expectations, not
> measurements.

## At a glance

| Item | Value |
| --- | --- |
| Result | The Lab running privately in your subscription, and one reply from a hosted agent. |
| Roles | Owner, or Contributor plus User Access Administrator, on the subscription. |
| Region | `westus3` by default. Model quota must exist there. |
| Cost | About USD 280 to 310 a month idle with Basic search, before model tokens. See [What a fresh install costs](lab-configuration-and-cost.md#what-a-fresh-install-costs). |
| Time | A working day, mostly waiting for applies. Approvals and private-network setup can take longer. |
| Nothing is public | The profile creates private endpoints and no public IP. Shared egress, a jumpbox, a runner and Bastion each need their own approval. |

## In this guide

- [Choose your path](#choose-your-path)
- [The stages](#the-stages)
- [Before you start](#before-you-start)
- [1. Bootstrap the state backend](#1-bootstrap-the-state-backend)
- [2. Write the inputs](#2-write-the-inputs)
- [3. Run preflight](#3-run-preflight)
- [4. Deploy the platform](#4-deploy-the-platform)
- [5. Work from a private host](#5-work-from-a-private-host)
- [6. Deploy the Lab](#6-deploy-the-lab)
- [7. Publish agents and get your first reply](#7-publish-agents-and-get-your-first-reply)
- [Common failures](#common-failures)
- [Related content](#related-content)

## Choose your path

Answer in order.

```mermaid
flowchart TD
    A["You have an Azure subscription"] --> B{"Owner, or Contributor plus<br/>User Access Administrator?"}
    B -- No --> B1["Stop. Ask for the roles.<br/>See permissions.md"]
    B -- Yes --> C{"Does this subscription already<br/>hold an install of this repo?"}
    C -- Yes --> C1["Not this page. Use<br/>Adopt an existing platform"]
    C -- No --> D{"Do you have a private host in a VNet<br/>you can peer, with DNS for Azure<br/>private endpoints?"}
    D -- Yes --> E["Path A: peer your VNet in bootstrap<br/>and list it in private_host_virtual_networks.<br/>Run stages 3 to 7 from that host."]
    D -- No --> F["Path B: apply the platform on local state,<br/>then build a private host."]
```

1. **Roles.** The stages create resources and role assignments. Without
   Owner, or Contributor plus User Access Administrator, they stop part way.
   See [Permissions](permissions.md#not-assigned-by-this-repository).
2. **Existing install.** If the subscription already has this platform, don't
   follow this page. Use
   [Adopt an existing platform](../terraform/bootstrap/README.md#adopt-an-existing-platform).
3. **Private host.** A private host is a VM or runner that reaches Azure private
   endpoints. The state account is private, so every stage after bootstrap
   needs one.
   - **Path A: you have one.** Its VNet gets peered to the state VNet and linked
     to the shared blob DNS zone in stage 1. In stage 2 you also list it in
     `private_host_virtual_networks`, so the platform peers it to the workload
     VNet and links the other private DNS zones to it. See
     [stage 5](#5-work-from-a-private-host).
   - **Path B: you have none.** The platform creates a management VNet. You
     apply the platform once on local state, then build a host in that VNet.
     This path has the most manual steps.

## The stages

```mermaid
flowchart LR
    S0["0 Before you start"] --> S1["1 Bootstrap<br/>retained copy"]
    S1 --> S2["2 Write inputs<br/>clean checkout"]
    S2 --> S3["3 Preflight"]
    S3 --> S4["4 Platform"]
    S4 --> S5["5 Private host"]
    S5 --> S6["6 Foundation, image, Lab"]
    S6 --> S7["7 Agents, verify,<br/>first reply"]
```

| Stage | Where | Needs | Rough time |
| --- | --- | --- | --- |
| 0. Before you start | Any machine | Tools, sign-in, roles, providers, quota | 15 to 30 minutes |
| 1. Bootstrap | Retained working copy | Contributor and User Access Administrator, Terraform 1.16, ARM access only | 5 to 15 minutes |
| 2. Write inputs | Clean checkout | PowerShell 7, bootstrap's DNS zone ID. Offline. | Under 1 minute |
| 3. Preflight | Clean checkout | Providers registered, model quota | 1 to 3 minutes |
| 4. Platform | Clean checkout | Preflight passed. Quota for the model. | 30 to 60 minutes |
| 5. Private host | Your host, or a new one | Approvals for any public IP or shared egress | 30 minutes to a day |
| 6. Foundation, image, Lab | Private host | Docker, a host that reaches the private registry | 30 to 60 minutes |
| 7. Agents, verify | Private host | Python, Foundry User for publishing, a billable model call | 15 to 30 minutes |

The retained working copy keeps bootstrap's local state and inputs. The clean
checkout is a second copy of the repository with none of those files. Once
`prepare-fresh-install.ps1` has written its inputs, `deploy.ps1` refuses
`-Stage bootstrap`, which is why bootstrap runs in its own copy.

The default stage list is `preflight, platform, lab-foundation, image, lab,
verify`. `bootstrap`, `runner`, `identity` and `agents` run only when you name
them.

## Before you start

Do these once, from a machine that can reach Azure Resource Manager (ARM). They
change nothing in Azure except the optional provider registration.

**Tools.** Terraform must be 1.16.4 or a later 1.16 patch, not 1.17. The
[tool versions](tool-versions.md) page lists every tool and
[how to install Terraform 1.16](tool-versions.md#install-terraform-116).

```powershell
./scripts/install-tools.ps1 -Check
```

**Sign in and pick the subscription.**

```powershell
az login
az account set --subscription '<subscription-id>'
az account show --query '{name:name,id:id,tenantId:tenantId}' --output table
```

**Roles.** The output should contain `Owner`, or both `Contributor` and
`User Access Administrator`. A role you can activate but haven't (for example in
Privileged Identity Management) won't appear. Azure Policy can still deny an
action your roles allow.

```powershell
$me = az ad signed-in-user show --query id --output tsv
az role assignment list --assignee $me --include-inherited --include-groups `
  --subscription '<subscription-id>' --query '[].roleDefinitionName' --output tsv
```

Publishing agents in stage 7 also needs Foundry User on the Foundry project.
That role comes later, and the repository doesn't assign it for you. See
[Foundry User and Foundry Project Manager](permissions.md#not-assigned-by-this-repository).

**Resource providers.** Preflight checks the same list. This prints the
providers that aren't registered yet:

```powershell
$required = 'Microsoft.App', 'Microsoft.Authorization', 'Microsoft.CognitiveServices',
  'Microsoft.Compute', 'Microsoft.ContainerRegistry', 'Microsoft.DocumentDB',
  'Microsoft.Insights', 'Microsoft.KeyVault', 'Microsoft.ManagedIdentity',
  'Microsoft.Network', 'Microsoft.OperationalInsights', 'Microsoft.Search',
  'Microsoft.Storage'
$registered = az provider list --subscription '<subscription-id>' `
  --query "[?registrationState=='Registered'].namespace" --output tsv
$required | Where-Object { $_ -notin $registered }
```

Register each one it prints. Registration takes a few minutes:

```powershell
az provider register --subscription '<subscription-id>' --namespace '<namespace>' --wait
```

**Model quota.** The default install deploys Model Router (`GlobalStandard`) in
`westus3` and asks for a capacity of 250. This lists the quota lines for that
region; look for the Model Router line and check that `limit - currentValue` is
at least the capacity you will request:

```powershell
az cognitiveservices usage list --location westus3 --subscription '<subscription-id>' `
  --query "[?contains(name.value, 'GlobalStandard')].{name:name.value,used:currentValue,limit:limit}" `
  --output table
```

If the Model Router line is missing or too small, request quota in the Azure
portal or choose another region before stage 2 (`prepare-fresh-install.ps1
-Location` accepts `westus3`, `northcentralus`, `southcentralus` and `westus`).
Stage 3 repeats this check against the inputs you wrote.

Preflight checks providers and model quota only. Quota for other services, such
as AI Search, Cosmos DB and Container Apps, isn't pre-checked, so a shortage
there appears during the apply.

**Money and approvals.** Applying creates billable resources. Read
[What a fresh install costs](lab-configuration-and-cost.md#what-a-fresh-install-costs)
first. Each apply prints a plan and waits for you to type `apply`.

## 1. Bootstrap the state backend

Bootstrap creates the private storage account that holds every other stage's
Terraform state, plus the shared blob private DNS zone. It needs only ARM
access, so it can run from your laptop. Its own state stays local in this
working copy.

**Needs:** Contributor and User Access Administrator; Terraform 1.16; no private
network. **Time:** 5 to 15 minutes.

```powershell
./deploy.ps1 -Subscription '<subscription-id>' `
  -StateAccount '<new-storage-account-name>' -StateContainer '<container-name>' `
  -Stage bootstrap
```

Do not run `-Stage preflight` first. It reads
`terraform/terraform.tfvars.json`, which doesn't exist yet and which stage 2
writes from this stage's output.

- `-StateAccount` is a new, globally unique name of 3 to 24 lowercase letters
  and digits. `-StateContainer` can't contain `--`.
- `-StateResourceGroup` defaults to `rg-tfstate`. Pass it only to change the name.
- Keep this working copy. It holds `terraform/bootstrap/dev.tfvars` and the
  bootstrap state. Never put either in Git, an issue or a chat.

Record the zone ID, which stage 2 needs:

```powershell
terraform -chdir=terraform/bootstrap output -raw blob_private_dns_zone_id
```

**Path A only: peer your host's VNet.** Edit the ignored
`terraform/bootstrap/dev.tfvars` and add your host's VNet, then run the same
`-Stage bootstrap` command again and review the plan:

```hcl
peered_virtual_network_ids = {
  host = "/subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.Network/virtualNetworks/<vnet>"
}
```

Bootstrap adds two-way peering and links the shared blob zone to that VNet.
Stage 2 connects the same VNet to the platform's other private zones.
Don't link a VNet that already uses a different blob zone for the same
namespace; see
[Adopt an existing platform](../terraform/bootstrap/README.md#adopt-an-existing-platform).

## 2. Write the inputs

`prepare-fresh-install.ps1` writes the ignored input files for a new install. It
is offline and creates nothing in Azure. Run it in a **clean checkout** of the
same commit: it refuses to run where any `.tfvars`, `.terraform`, state or
backend file already exists.

**Needs:** PowerShell 7; the zone ID from stage 1. **Time:** under 1 minute.

```powershell
./scripts/prepare-fresh-install.ps1 -ConfirmNewInstallation `
  -Subscription '<subscription-id>' `
  -StateAccount '<new-storage-account-name>' -StateContainer '<container-name>' `
  -StateResourceGroup 'rg-tfstate' `
  -BlobPrivateDnsZoneId '<blob_private_dns_zone_id from stage 1>' `
  -MonthlyBudget <amount> -BudgetRecipient '<you@example.com>' `
  -BudgetStartDate '<YYYY-MM-01T00:00:00Z>'
```

Use the same account, container and resource group as stage 1. On Path A, make
this clean checkout on your private host and run stages 3 to 7 there.

**Path A only: connect your host to the platform.** Add your host's VNet to the
ignored `terraform/terraform.tfvars.json` that the script just wrote, using the
same VNet ID as stage 1:

```json
"private_host_virtual_networks": {
  "host": {
    "id": "/subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.Network/virtualNetworks/<vnet>"
  }
}
```

The platform apply in stage 4 then adds two-way peering between that VNet and
the workload VNet, and links every platform-owned private DNS zone (Foundry,
Cosmos DB, AI Search, Key Vault, Azure Monitor) to it. The Lab stages read the
same list from the platform's outputs and link the container registry and
Container Apps zones too. Nothing is made public. The key (`host` here) is a
short name of up to 30 lowercase letters, digits or hyphens, used in the link
and peering names.

- The host VNet's address space must not overlap the workload VNet
  (`10.42.0.0/16` by default) or Azure rejects the peering.
- Whoever runs stage 4 needs Network Contributor on the host VNet, because the
  host side of the peering and the DNS links are written there.
- If the host VNet already routes to the workload VNet (for example through a
  hub you manage), add `"create_peering": false` next to `id`. Only the DNS
  links are created then.
- If your host's DNS doesn't use Azure-provided DNS (168.63.129.16) for its
  VNet, for example a custom DNS server or a hub resolver, link the zones to the
  VNet that resolver sits in instead, or forward the `privatelink.*` names and
  the Container Apps domain to it.

The three budget values are required: the script writes a monthly cost alert
for the Lab's resource group. It is a delayed notification, not a spend cap.

The profile it writes:

- `westus3`, AI Search Basic with one replica, and Terraform's cost-capped Model
  Router (`GlobalStandard`, no fixed model, nothing billed while idle).
- Agent authoring off (`agent_creation_enabled = false`).
- `-DisableModelRouter` pins `gpt-4.1-mini` instead, and only then does
  `-ModelCapacity` apply. `-Location`, `-BaseName` and `-Environment` are the
  other optional switches.

Details: [Fresh install: reduced-size profile](lab-deployment.md#fresh-install-reduced-size-profile).

## 3. Run preflight

Preflight checks, without changing anything, that the tools are the right
versions, you're signed in to the right subscription, the providers are
registered, and the model quota covers the inputs from stage 2.

**Needs:** the files from stage 2. **Time:** 1 to 3 minutes.

```powershell
./deploy.ps1 -Subscription '<subscription-id>' -Stage preflight
```

Fix everything it reports before you continue. It also checks Docker when the
`image` stage is selected, Python for `verify` and `agents`, and `gh` or
`GITHUB_TOKEN` for `identity`.

## 4. Deploy the platform

The platform root creates the Foundry account and project, Cosmos DB, AI Search,
the container registry, the private endpoints and DNS zones, and a management
VNet.

**Needs:** preflight passed; model quota. **Time:** 30 to 60 minutes.

- **Path A (you have a private host):** run stages 2 to 7 from a clean checkout
  on that host. First check that the state account resolves to a private
  address (`nslookup <account>.blob.core.windows.net`) and that you can read the
  container with your Microsoft Entra sign-in. Then:

  ```powershell
  ./deploy.ps1 -Subscription '<subscription-id>' `
    -StateAccount '<account>' -StateContainer '<container>' `
    -ApproveBackendInitialization -Stage platform
  ```

  `-ApproveBackendInitialization` says you have confirmed who owns this state
  and that the key `ai-foundry/<environment>.tfstate` is unused. It isn't a
  check on its own.

- **Path B (no private host yet):** run it on local state from where you are.
  Review the plan, apply, and stop. Run no later stage from this machine.

  ```powershell
  ./deploy.ps1 -Subscription '<subscription-id>' -Stage platform -LocalState
  ```

  This is a documented exception, not the normal flow; see
  [Stage order on a fresh clone](lab-deployment.md#stage-order-on-a-fresh-clone).
  The local state file contains secrets. Protect it and never commit it.

Add `-PlanOnly` to any stage to stop at the first stage with changes and apply
nothing.

## 5. Work from a private host

Every later stage needs a host that resolves and reaches the state account, the
registry, Foundry and the Lab's private address.

**Path A.** Your host is already on a peered network. Bootstrap linked the
shared blob zone to it in stage 1, and the platform apply in stage 4 peered it
to the workload VNet and linked the platform's other zones, because you listed
it in `private_host_virtual_networks` in stage 2. If you skipped that, add it
now and rerun `-Stage platform`. Check from the host before stage 6:

```powershell
nslookup <foundry-account>.services.ai.azure.com
nslookup <cosmos-account>.documents.azure.com
```

Both must return private addresses in the workload VNet (`10.42.x.x` by
default). The registry and Lab names resolve only
after stage 6 creates their zones (`lab-foundation` and `lab`). Without the
links, stage 6 fails at the `image` stage with "can't reach the private
registry".

Before stage 6, have the environment owner approve the source range and set
these values in the ignored **Lab** tfvars. Use the same host key as
`private_host_virtual_networks` in the platform tfvars and replace the example
CIDR with the host subnet or a single host address (`/32`) inside that VNet:

```hcl
approve_private_host_ingress = true
private_host_ingress_cidrs   = { host = ["10.52.0.10/32"] }
```

The Lab reads the host IDs from platform state; supply `private_host_virtual_network_ids`
if you configure the Lab without platform state. The rules accept only RFC 1918
IPv4 ranges within the named host VNet and don't open the internal Container Apps
environment to the internet. After the Lab stage, run `verify` and open the Lab
from that private host. If DNS resolves privately but the Lab returns HTTP 403,
check that the request's source IP is in the approved range.

Also migrate bootstrap's own state into its container, as in step 3 of Path B
below, so it isn't left only on the machine that ran stage 1.

**Path B.** After the local-state platform apply:

1. Read the management VNet ID and add it to `peered_virtual_network_ids` in the
   retained bootstrap `dev.tfvars`, then rerun `-Stage bootstrap` there and
   review both peering directions and the link to the shared blob zone:

   ```powershell
   terraform -chdir=terraform output -raw management_virtual_network_id
   ```

2. Create a private host in the management VNet. Pick one; each is off by
   default and **each needs its own approval** before you enable it, because it
   creates a public IP (egress) or a continuous charge:
   - A Windows jumpbox: `enable_jumpbox` with `approve_jumpbox_egress_public_ip`
     and `approve_jumpbox_admin_account`. It shuts down nightly.
   - Standard Bastion to reach it: [`terraform/bastion`](../terraform/bastion/README.md).
   - A private [CI runner](../terraform/runner/README.md) (`-Stage runner`).

   See [Optional administration resources](../terraform/README.md#optional-administration-resources)
   for the settings and costs.
3. Move the retained bootstrap state and inputs to that host over a secure
   channel, then migrate bootstrap's state into its container as described in
   [Move this root's own state into the container](../terraform/bootstrap/README.md#move-this-roots-own-state-into-the-container).
4. Follow [Migrate fresh-install platform state](../terraform/README.md#migrate-fresh-install-platform-state)
   for the reviewed migration and temporary state-writer approval. Later stages
   read the platform state from the container, so do not continue until the
   remote state is verified.
5. Check that the state account, agent storage and Azure Monitor blob names
   resolve to private endpoints from the host, and that your Entra sign-in can
   read the state container.
6. Rerun `-Stage platform` from the host, without `-LocalState` and with
   `-ApproveBackendInitialization`, and review the plan before you apply.

[Fresh subscription: staged private access](../terraform/bootstrap/README.md#fresh-subscription-staged-private-access)
is the authority for this sequence.

## 6. Deploy the Lab

From the private host, in the clean checkout:

```powershell
./deploy.ps1 -Subscription '<subscription-id>' `
  -StateAccount '<account>' -StateContainer '<container>' `
  -ApproveBackendInitialization -Stage lab-foundation, image, lab
```

- `lab-foundation` applies the Lab root in its `bootstrap_only` mode, which
  creates what must exist before an image does, such as the Lab's private
  container registry. It skips itself if the Lab app already exists.
- `image` builds the Lab container image with Docker and pushes it to that
  registry. It needs Docker and a host that reaches the registry.
- `lab` rolls the Container App to the digest `image` recorded. It fails with
  "No image digest" if `image` hasn't run.

**Needs:** Docker (Linux `amd64` builds), the private registry reachable.
**Time:** 30 to 60 minutes the first time. Later image updates take about 10
minutes ([fast redeploy](lab-deployment.md#redeploy-the-lab-image-fast-from-the-private-runner)).

Add `-StateResourceGroup '<group>'` to any stage that uses the state backend if
you changed it from `rg-tfstate`.

## 7. Publish agents and get your first reply

The Lab needs published hosted agents before Foundry reports ready. Publishing
is billable and changes routing, so the `agents` stage is opt-in and asks you
to confirm each agent.

**Needs:** Python; Foundry User on the Foundry project. **Time:** 15 to 30
minutes.

```powershell
./deploy.ps1 -Subscription '<subscription-id>' `
  -StateAccount '<account>' -StateContainer '<container>' `
  -ApproveBackendInitialization -Stage agents -Agent flagship
```

`flagship` publishes the four Lab flagship agents; it reads the Foundry project
endpoint and model from the platform's outputs. To publish one agent or a
custom set, see [Private deployment](private-deployment.md).

Then verify the Lab from the private network. This checks the Lab's private
address, its dependencies and storage, and, with `-IncludeAgentCall`, sends
**one billable sample request** to the default agent and requires a completed
reply:

```powershell
./deploy.ps1 -Subscription '<subscription-id>' `
  -StateAccount '<account>' -StateContainer '<container>' `
  -ApproveBackendInitialization -Stage verify -IncludeAgentCall
```

Your first reply is that request's response. To chat yourself, open the Lab
from a machine on the private network. Its address is:

```powershell
terraform -chdir=workbench/infra output -raw private_url
```

Without `-IncludeAgentCall`, `verify` makes no model call.

## Common failures

| What you see | Why | Fix |
| --- | --- | --- |
| "this is a fresh clone: run -Stage bootstrap first", or `terraform.tfvars.json` is missing | You ran preflight or platform before stages 1 and 2. | Do [stage 1](#1-bootstrap-the-state-backend) and [stage 2](#2-write-the-inputs) first. |
| "Prepared JSON platform/Lab inputs forbid the bootstrap stage" | You ran bootstrap in the clean checkout, where stage 2 already wrote its inputs. | Run bootstrap in the retained working copy. |
| "Existing installation artifacts in ..." from `prepare-fresh-install.ps1` | The checkout already has inputs, state or a `.terraform` folder. | Use a clean checkout. Don't delete state to make it pass. |
| `Unsupported Terraform Core version`, or preflight says Terraform 1.17 was found | The roots pin `~> 1.16.4` and `winget` installs 1.17. | [Install Terraform 1.16](tool-versions.md#install-terraform-116). |
| "This host can't reach the state account ... privately" | The host isn't on a network peered to the state VNet, or its DNS returns a public address. | [Stage 5](#5-work-from-a-private-host). |
| "Backend initialization can access state ... -ApproveBackendInitialization" | The flag is missing. | After you've confirmed state ownership and the key, add it. |
| "Local state or a local backup exists. Automatic migration is forbidden" | The platform was applied with `-LocalState`. | Migrate the state by hand, as in [stage 5](#5-work-from-a-private-host) step 4. |
| "`<quota name>` has N units free; effective Terraform inputs request 250" | Not enough Model Router quota in the region. | Request quota, choose another region before stage 2, or review a smaller `capacity` in `model_router_deployment` in the reviewed inputs. |
| "-ModelCapacity and -ModelQuotaName no longer override deployment inputs" | `deploy.ps1` stopped taking those two flags. | Set `model_router_deployment` or `model_deployment` in the reviewed inputs, or use `prepare-fresh-install.ps1 -ModelCapacity` with `-DisableModelRouter`. |
| "This host can't reach the private registry ..." | The `image` stage ran from a host without a private route to the registry. | Run it from the private host or runner ([stage 5](#5-work-from-a-private-host)). |
| "No image digest. Run -Stage image first." | `lab` ran before `image`. | Run `-Stage image`, then `lab`. |
| "Runner requires -RunnerNatGatewayName ..." | The runner stage needs an existing, reviewed NAT gateway and `-ApproveSharedEgress`. | See [Deploy the Lab](lab-deployment.md#stage-order-on-a-fresh-clone). |
| "Name the hosted agents to publish with -Agent" | The `agents` stage needs agent names. | Pass `-Agent flagship`. |
| "... doesn't resolve to a private address from this host" | `verify` ran from outside the private network. | Run it from the private host. |
| "Foundry or Cosmos dependency checks are not ready" | The agents aren't published, or a dependency isn't up. | Finish [stage 7](#7-publish-agents-and-get-your-first-reply); then see [Lab diagnostics](lab-diagnostics.md). |

For other symptoms, start at the
[symptom-to-fix index](lab-diagnostics.md#symptom-to-fix-index).

## Related content

- [Deploy the Lab](lab-deployment.md): the full runbook, including the GitHub
  Actions image workflow and fast redeploys.
- [State backend (bootstrap)](../terraform/bootstrap/README.md): backend,
  shared DNS, and staged private access.
- [Terraform roots](../terraform/README.md): what each root creates.
- [Private deployment](private-deployment.md): publishing hosted-agent updates
  from a private host.
- [Tool versions](tool-versions.md): what to install, and how to get Terraform 1.16.
- [Lab configuration and cost](lab-configuration-and-cost.md): limits and cost
  estimates.
- [Permissions](permissions.md): roles the stages need and don't assign.
