# Zero to your first agent reply

[Home](../README.md) / [Docs](README.md) / Zero to first reply

Use this checklist to get a first agent reply from a private Lab in a new
Azure subscription, then run your first comparison.
[Deploy the Lab](lab-deployment.md#stage-order-on-a-fresh-clone)
owns the commands, required settings, and troubleshooting.

> [!IMPORTANT]
> Comparing your own agents needs three settings that are **off by default**.
> Set them in the Lab inputs (`workbench/infra`) **after the first Lab
> deployment**, then plan, approve, and apply the Lab again. Setting them before
> step 6 fails, because the foundation pass of a first deployment rejects
> `benchmark_suites_enabled`.
>
> ```hcl
> lab_evaluations_enabled                = true # run benchmarks (model calls are billable)
> lab_evaluation_durable_storage_enabled = true # keep runs and suites (about $23 a month)
> benchmark_suites_enabled               = true # save your own questions; needs sign-in
> lab_evaluation_cap_usd                 = 10   # most one run may cost; default is 1
> ```
>
> The default $1 cap can be too low for a two-agent Benchmark on Model Router.
> Get approval for the cap you set. Saved suites hold your test data, so get
> approval to store it. Your agents must be in the Foundry project the Lab
> connects to. [Settings](lab-evaluations.md#settings).

> [!NOTE]
> The stage order has offline test coverage, but this path hasn't been run
> end to end on a fresh subscription. Follow the [live rehearsal issue](https://github.com/michael-rechani/foundry-agent-accelerator/issues/731)
> for that work. If you just want to try the interface, use the
> [offline Lab preview](../workbench/README.md#local-development) instead.

## At a glance

You need an Azure subscription, deployment roles, model quota, and an
approved private host. The reduced-size platform and Lab don't create public
endpoints or public IPs. Any public resource for an optional host needs its
own approval. The install still creates billable services; see
[what the Lab costs](costs.md) and get approval using the
[fresh-install cost estimate](lab-configuration-and-cost.md#what-a-fresh-install-costs).
Allow roughly a working day, plus time for approvals and networking. That
estimate hasn't been measured on a fresh subscription yet.

## The first 30 minutes

A signed-in Lab doesn't fit in 30 minutes on a fresh subscription. These
things stand in the way, and none of them can be skipped:

- **Approvals.** Cost, the state backend, the private host, each Terraform
  plan, the image push and admin consent are separate human approvals.
- **Quota.** A quota request can take from minutes to days.
- **Applies.** The platform and the Lab create billable services. Nobody has
  timed these steps on a fresh subscription yet
  ([#731](https://github.com/michael-rechani/foundry-agent-accelerator/issues/731)).
- **Private access.** The state account and Lab are private only. You need a
  host with private DNS and routing even to plan against remote state.

So spend the first 30 minutes on the checks below. They change nothing in
Azure, and they tell you whether this subscription can host the Lab before
you start the approvals. Then continue with
[From a checked subscription to a signed-in Lab](#from-a-checked-subscription-to-a-signed-in-lab).

1. **Install the tools** (about 10 minutes): run `./scripts/install-tools.ps1 -Check`
   and install whatever it reports missing. See [tool versions](tool-versions.md).
2. **Sign in:** run `az login --tenant '<tenant-id>'`, then
   `az account set --subscription '<subscription-id>'`.
3. **Check the subscription** (about 2 minutes). This is read-only:

   ```powershell
   ./scripts/check-subscription.ps1 -Subscription '<subscription-id>' -Location westus3
   ```

   Review every FAIL and WARN. The usual blockers are a missing role, an
   unregistered resource provider, or too little Model Router quota. A pass
   doesn't establish capacity, policy compliance, or private access.
4. **Arrange approved fixes.** If the check reports too little quota, request
   more or check another supported region. Quota approval can take from
   minutes to days. Keep the chosen region the same in the input writer and
   deployment commands.
5. **Plan the sign-in app registration.** The Lab requires Microsoft Entra
   sign-in by default. You create the registration after bootstrap; if you
   can't register apps, ask someone with Application Developer now.
   [Create the sign-in app registration](lab-deployment.md#create-the-sign-in-app-registration).
6. **Choose a path** for the private host: [Path A or Path B](#choose-your-path).
   Path B needs approval for a temporary host before you start.
7. **Get the cost estimate approved** with [what the Lab costs](costs.md) and the [fresh-install cost estimate](lab-configuration-and-cost.md#what-a-fresh-install-costs).

When the required checks pass and you have the approvals, continue below.

## From a checked subscription to a signed-in Lab

Each step names its gate. **Billable** steps create resources that cost money.
On Path A, run the remote platform plan and apply from the private host. On
Path B, the initial platform plan and apply use local state; move to an
approved private host and verify the state migrations before deploying the Lab.
The [stages](#the-stages) below are the same path as a checklist.

| Step | What you do | Gate | Procedure |
| --- | --- | --- | --- |
| 1 | Bootstrap the private state backend. | Approval, billable | [Bootstrap](lab-deployment.md#bootstrap-the-private-state-backend) |
| 2 | Create the sign-in app registration, and record its tenant and client IDs. | Microsoft Entra right to register apps | [Sign-in registration](lab-deployment.md#create-the-sign-in-app-registration) |
| 3 | Run the linked input-writer command with backend, budget, Entra, and deployer details in a separate clean checkout. Then run preflight against those inputs. | Confirm new installation and unused state keys; preflight is read-only | [Inputs](lab-deployment.md#fresh-install-reduced-size-profile), [preflight](lab-deployment.md#run-fresh-install-preflight) |
| 4 | Apply the platform using private remote state (A) or the approved local-state exception (B). | Plan review, billable | [Platform](lab-deployment.md#apply-the-platform) |
| 5 | Establish and verify private access. | Path B: approval for a temporary host | [Private access](lab-deployment.md#establish-and-verify-private-access) |
| 6 | Run `lab-foundation`, `image`, then `lab` on the private host. | Plan review, image push, billable | [Deploy the Lab](lab-deployment.md#deploy-the-lab-from-the-private-host) |
| 7 | Add the redirect URI, assign yourself to the app, and get admin consent. | Microsoft Entra admin, if you aren't one | [Sign-in registration](lab-deployment.md#create-the-sign-in-app-registration) |
| 8 | Run `verify` with the explicit backend flags. With sign-in on, it checks `/healthz` and that the API requires sign-in. It doesn't call a model. | Approved private state access | [Verify](lab-deployment.md#publish-the-agents-and-verify-a-first-reply) |
| 9 | Run `terraform -chdir=workbench/infra output -raw private_url`. Open the URL it prints in a browser on the approved private network and sign in. | Assigned test user | [Signed-in checks](lab-deployment.md#7-verify-the-deployed-application) |

Sign-in is working when the Lab shows your account and labels its history page
**Recent chats**. Check isolation with a second assigned user during the
rehearsal. If you see
**Shared history** instead, sign-in is off, so check `entra_auth_enabled`
in your inputs.

A first agent reply is a separate gate: publishing the agents and sending a
test message are billable, so each needs its own approval
([stage 7](#7-publish-agents-and-get-your-first-reply)). Then
[run your first comparison](#8-run-your-first-comparison).

## In this guide

[The first 30 minutes](#the-first-30-minutes) · [To a signed-in Lab](#from-a-checked-subscription-to-a-signed-in-lab) · [Choose your path](#choose-your-path) · [The stages](#the-stages) ·
[First comparison](#8-run-your-first-comparison) · [Common failures](#common-failures)

## Choose your path

- **Existing install:** stop here and [adopt the existing platform](../terraform/bootstrap/README.md#adopt-an-existing-platform).
- **Path A — you have a private host:** connect its network to the private
  backend during bootstrap. Use that host for the remote-state platform plan
  and apply and all later deployment stages.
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

- [ ] Add the sign-in redirect URI, assign your test user and get admin consent.
  Verify signed-out access, then sign in. Approve publication, check
  dependencies, and send one separately approved billable test message.
  Authoring and broader demo readiness are separate
  gates. [Publication and verification procedure](lab-deployment.md#publish-the-agents-and-verify-a-first-reply).

### 8. Run your first comparison

Every benchmark question calls a model and is billable. Get approval first.
This needs the [settings above](#zero-to-your-first-agent-reply): set them now,
then plan, approve, and apply the Lab again.

- [ ] Have two agents, or two agent versions, in the Foundry project the Lab
  connects to.
- [ ] Open **Benchmarks** > **New benchmark** and pick the first agent.
- [ ] Choose **Your own questions** > **Import CSV or JSONL**. The CSV needs a
  `question` column; `expected_point` is an optional phrase the answer must
  contain. Use at least 5 questions so Compare can give a verdict. Choose
  **Save as suite** (up to 50 questions, kept 30 days by default).
- [ ] Under **How to run it**, choose **Benchmark** (3 repeats by default).
- [ ] Under **Compare with other targets**, add the second agent, and choose
  which one is the baseline. Review the estimated cost and cap, then start. A
  run whose upper estimate is over `lab_evaluation_cap_usd` won't start.
- [ ] Choose **Open in Compare** to see the verdict, latency, and estimated cost.

See [Imported questions and saved suites](lab-evaluations.md#imported-questions-and-saved-suites)
and [Compare](lab-evaluations.md#compare).

## Common failures

See [Fresh-install troubleshooting](lab-deployment.md#fresh-install-troubleshooting)
for preflight, state, networking, image, and agent readiness errors.

## Related content

- [Deploy the Lab](lab-deployment.md): commands, approval gates, and recovery.
- [Terraform roots](../terraform/README.md): what each stage creates.
- [Day 2 operations](day-2.md): what to do after the Lab is running.
