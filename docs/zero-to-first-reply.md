# Zero to your first agent reply

[Home](../README.md) / [Docs](README.md) / Zero to first reply

Use this checklist to get a first agent reply from a private Lab in a new
Azure subscription. [Deploy the Lab](lab-deployment.md#stage-order-on-a-fresh-clone)
owns the commands, required settings, and troubleshooting.

> [!NOTE]
> The stage order has offline test coverage, but this path hasn't been run
> end to end on a fresh subscription. Follow the [live rehearsal issue](https://github.com/michael-rechani/foundry-agent-accelerator/issues/731)
> for that work. If you just want to try the interface, use the
> [offline Lab preview](../workbench/README.md#local-development) instead.

## At a glance

You need an Azure subscription, deployment roles, model quota, and an
approved private host. The reduced-size profile doesn't create public
endpoints or public IPs. It still creates billable services; get approval
using the [fresh-install cost estimate](lab-configuration-and-cost.md#what-a-fresh-install-costs).
Allow roughly a working day, plus time for approvals and networking. That
estimate hasn't been measured on a fresh subscription yet.

## The first 30 minutes

These steps change nothing in Azure. They tell you whether this subscription
can host the Lab before you spend time on approvals.

1. **Install the tools** (about 10 minutes): run `./scripts/install-tools.ps1 -Check`
   and install whatever it reports missing. See [tool versions](tool-versions.md).
2. **Sign in:** `az login`, then pick the subscription.
3. **Check the subscription** (about 2 minutes). This is read-only:

   ```powershell
   ./scripts/check-subscription.ps1 -Subscription '<subscription-id>' -Location westus3
   ```

   Fix each FAIL with the step it prints. The usual ones are a missing role,
   an unregistered resource provider, or too little Model Router quota.
4. **Request quota** if the check reports too little. Approval can take from
   minutes to days, so start it now.
5. **Plan the sign-in app registration.** The Lab requires Microsoft Entra
   sign-in by default. You create the registration after bootstrap; if you
   can't register apps, ask someone with Application Developer now.
   [Create the sign-in app registration](lab-deployment.md#create-the-sign-in-app-registration).
6. **Choose a path** for the private host: [Path A or Path B](#choose-your-path).
   Path B needs approval for a temporary host before you start.
7. **Get the cost estimate approved** with the [fresh-install cost estimate](lab-configuration-and-cost.md#what-a-fresh-install-costs).

When every check passes and you have the approvals, continue with the stages
below.

## Start with private access

1. **Pick your Azure subscription.** Confirm roles and model quota, and review
   the cost estimate above.
2. **Prepare private access and inputs.** Prefer an approved private host
   with access to private DNS and state. Follow the [stages below](#the-stages)
   for bootstrap and inputs. Leave public access options off.
3. **Run preflight.** Once the inputs are ready, run the command below from
   the repository root with your subscription ID. It checks prerequisites;
   it does not deploy the Lab.
4. **Review and deploy in stages.** Approve the Terraform plan, deploy from
   the private host as directed, then separately approve publishing agents and
   making a test call.

```powershell
.\deploy.ps1 -Subscription '<subscription-id>' -Stage preflight
```

## In this guide

[The first 30 minutes](#the-first-30-minutes) · [Choose your path](#choose-your-path) · [The stages](#the-stages) ·
[Common failures](#common-failures)

## Choose your path

- **Existing install:** stop here and [adopt the existing platform](../terraform/bootstrap/README.md#adopt-an-existing-platform).
- **Path A — you have a private host:** connect its network to the private
  backend and platform. Use that host for stages 3–7.
- **Path B — you don't have a private host:** use the reviewed local-state
  exception for the initial platform apply, then establish private access and
  migrate state before continuing.

## The stages

### Before you start

- [ ] Confirm tools, subscription, roles, providers, and quota with
  `./scripts/check-subscription.ps1`. Approve costs before applying.
  [Prerequisite checks](lab-deployment.md#fresh-install-prerequisites).

### 1. Bootstrap the state backend

- [ ] Approve the backend. Bootstrap in a retained working copy, record the
  private blob DNS zone ID, and preserve bootstrap state and inputs. On Path A,
  connect your host's VNet. Don't preflight yet.
  [Bootstrap procedure](lab-deployment.md#bootstrap-the-private-state-backend).
- [ ] Create the sign-in app registration and record its tenant and client IDs.
  [Sign-in registration](lab-deployment.md#create-the-sign-in-app-registration).

### 2. Write the inputs

- [ ] Prepare inputs offline in a separate clean checkout of the same commit.
  Use the recorded zone ID and the sign-in IDs, add the Path A host VNet if
  applicable, and review the monthly alert (not a spending cap).
  [Input procedure](lab-deployment.md#fresh-install-reduced-size-profile).

### 3. Run preflight

- [ ] Check the prepared inputs and resolve preflight errors before planning the
  platform. [Preflight procedure](lab-deployment.md#run-fresh-install-preflight).

### 4. Deploy the platform

- [ ] Review the plan before applying. Path A uses the approved private backend
  and a verified unused state key. Path B uses local state for this apply only.
  [Platform procedure](lab-deployment.md#apply-the-platform).

### 5. Work from a private host

- [ ] Verify private DNS, reachability, and state access. On Path A, approve the
  Lab ingress source range. On Path B, approve the private host and any public
  resource or shared egress separately, then verify the state migration before
  continuing. [Private host procedure](lab-deployment.md#establish-and-verify-private-access).

### 6. Deploy the Lab

- [ ] From the private host, apply the approved Lab foundation, build and push
  the image, then apply the Lab with the recorded digest.
  [Lab deployment procedure](lab-deployment.md#deploy-the-lab-from-the-private-host).

### 7. Publish agents and get your first reply

- [ ] Add the sign-in redirect URI and assign yourself. Approve publication,
  verify agent routes and dependencies, then sign in and send one approved
  billable test message. Authoring and broader demo readiness are separate
  gates. [Publication and verification procedure](lab-deployment.md#publish-the-agents-and-verify-a-first-reply).

## Common failures

See [Fresh-install troubleshooting](lab-deployment.md#fresh-install-troubleshooting)
for preflight, state, networking, image, and agent readiness errors.

## Related content

- [Deploy the Lab](lab-deployment.md): commands, approval gates, and recovery.
- [Terraform roots](../terraform/README.md): what each stage creates.
- [Day 2 operations](day-2.md): what to do after the Lab is running.
