# Agent governance and risk map

[Home](../README.md) / [Docs](README.md) / Agent governance

This guide maps the sample's controls to the
[OWASP Top 10 for Agentic Applications 2026](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/)
(ASI01 to ASI10), lists the gaps, and consolidates the known limitations. Use it
to decide what to fix before real data or production use.

This is a self-assessment of a sample, not a certification, audit, or
production-readiness claim. It describes what the repository does today. It
doesn't add controls. For the attack paths behind these risks, the gaps, and the
recommended controls, see the [threat model](threat-model.md).

**In this guide:**
[How to read it](#how-to-read-it) · [Risk map](#risk-map) ·
[Traceability](#traceability) · [Stop everything fast](#stop-everything-fast) ·
[Known limitations](#known-limitations) ·
[Supply-chain checks](#supply-chain-checks) · [Closing gaps](#closing-gaps) ·
[References](#references)

## How to read it

Governance here means three questions, in order:

1. **Is this action allowed?** What stops an agent from doing something it
   shouldn't, whatever its prompt says?
2. **Who did it?** Which identity acted, and with what access?
3. **Can you show what happened?** What record exists, and how far can you
   trust it?

A prompt instruction is a request to a model, not a control. The risk map
therefore separates **enforced** controls (network, identity, code, Terraform,
CI) from **model-level** controls (instructions the model might not follow).

| Status | Meaning |
| --- | --- |
| **Covered** | An enforced control exists and a test or check protects it. |
| **Partly covered** | A control exists, but it's model-level, process-local, or untested live. |
| **Gap** | No control today. |

## Risk map

| Risk | Controls today | Status | Gap or next step |
| --- | --- | --- | --- |
| **ASI01 Agent goal hijack** | Instructions treat supplied evidence, criteria, and retrieved passages as untrusted data ([hosted runtime policy](../workbench/agent_runtime/main.py), [review schema](../workbench/reviews.py)). Terraform defines the repository-managed `lab-baseline` Foundry RAI policy (`Microsoft.DefaultV2`, blocking mode, `Medium` severity threshold on `Hate`, `Sexual`, `Selfharm`, and `Violence` for prompts and completions, plus direct `Jailbreak` prompt blocking) and binds it to the primary, additional, and Model Router deployments ([guardrails](../terraform/guardrails.tf), [platform root](../terraform/main.tf), [Model Router](../terraform/model-router.tf)). The Lab surfaces Foundry content-filter blocks distinctly (`content_filtered`, HTTP 400) without retrying through an unguarded fallback ([request guard](../workbench/request_guard.py)). Live verification in the dev Foundry account confirmed `model-router` is bound to `lab-baseline`, benign medical/injury phrasing completed (`HTTP 200`), direct jailbreak and embedded override prompts were blocked (`HTTP 400`, `content_filtered`) in both API and Chat UI with metadata-only logs, and a hosted indirect-injection footnote was treated as untrusted text rather than an approval ([Foundry safety policy verification](https://github.com/michael-rechani/foundry-agent-accelerator/issues/482)). Offline prompt-injection cases check the expected behavior across all four flagship agents ([evaluations](evaluations.md)). A person makes every decision. | Partly covered | Live probing confirmed the expected indirect-injection boundary: deployment-level filters did not block an attachment-footnote injection (`HTTP 200`, resisted by instructions rather than a platform block). Deployment-level filters depend on model and region support, do not automatically cover indirect prompt injection in retrieved documents or tool results, and do not replace human approval or tool authorization. The Foundry filters for indirect attacks, Protected Material, and PII aren't configured today; the [threat model](threat-model.md#turn-on-more-foundry-content-filters) shows how to turn them on. Automated live adversarial suites across all templates are not yet wired into CI ([demo handoff](demos.md#what-needs-further-validation)). |
| **ASI02 Tool misuse** | In the live Lab, **Auto-Route** validates triage JSON strictly against the visible flagship catalog with bounded timeouts and concurrency limits (and an optional custom coordinator profile can call only the specialists in its profile), while receipts correlate each call to its expected target ([architecture](architecture.md#chat-and-delegation)). Created agents have no tools (prompt-only native Prompt Agents) or fixed built-in read-only sample lookups and deterministic local calculators ([agent creation](agent-creation.md#configuration-ownership)). Knowledge search and MCP lookups are read-only ([design](knowledge-retrieval.md)). | Partly covered | There's no declarative per-call policy such as allow, deny, or require approval. Foundry's hosted Search tool can't enforce a field allowlist ([knowledge retrieval](knowledge-retrieval.md)). |
| **ASI03 Identity and privilege abuse** | Managed identity everywhere, local key authentication disabled, container-scoped Cosmos DB role, and a [role-by-role reference](permissions.md). The Lab accepts traffic only from the private network and checks origin on every data API ([request guard](../workbench/request_guard.py)). Opt-in Microsoft Entra sign-in (`WORKBENCH_ENTRA_AUTH_ENABLED=true`, off by default) adds per-user identity, creator allowlists, `created_by` attribution, retired operator keys by default, and owner-scoped saved conversations ([agent creation](agent-creation.md#microsoft-entra-sign-in-opt-in)); verified live in the dev Lab with secretless Entra OIDC ([Entra sign-in rollout](https://github.com/michael-rechani/foundry-agent-accelerator/issues/278)). | Partly covered | In the default configuration (`WORKBENCH_ENTRA_AUTH_ENABLED=false`), the Lab has no sign-in, so every caller shares one identity and one set of records. Even with Entra sign-in enabled, created-agent setups remain shared across Lab users, and a separate live non-creator Entra account has not yet been exercised outside automated tests. Who can sign in depends on requiring user assignment on the enterprise application ([steps](lab-pages-and-access.md#turn-on-entra-sign-in)). The Search roles are write-capable and shared by every agent in the project ([permissions](permissions.md)). Per-agent identity and least-privilege roles are listed as future work in the [production considerations](../terraform/README.md#separately-scoped-production-considerations). |
| **ASI04 Agentic supply chain** | Actions pinned by commit SHA. The Lab image is pinned by digest. Gitleaks scans every commit, `pip-audit` runs on Python dependencies, CodeQL default setup scans Python, TypeScript, and Actions, and Dependabot proposes monthly updates ([validate workflow](../.github/workflows/validate.yml), [dependabot](../.github/dependabot.yml)). OpenSSF Scorecard scores the repository weekly. | Partly covered | The agent hosting package is a preview build and is upgraded by hand. The deployed image has no SBOM or build-provenance attestation yet; `build.ps1 -Attest` is opt-in. Agent templates and add-ons are checked by manifest, not signed. |
| **ASI05 Unexpected code execution** | The sample agents don't enable a shell or code tool. A [draft code interpreter package](../addons/code-interpreter/DEPLOY.md) documents the optional Foundry tool; the package doesn't enable it. The Lab image runs as non-root. | Covered for the sample configuration | Review this risk again before enabling the tool. |
| **ASI06 Memory and context poisoning** | Foundry calls use `store=false`. Follow-ups reuse a chat's Foundry session for up to 25 minutes after the last use. Chats save only when the user saves them. Retrieved passages carry an untrusted header and are paraphrased and cited ([architecture](architecture.md#chat-and-delegation)). When opt-in Microsoft Entra sign-in is enabled (`WORKBENCH_ENTRA_AUTH_ENABLED=true`, verified live in the dev Lab during the [Entra sign-in rollout](https://github.com/michael-rechani/foundry-agent-accelerator/issues/278)), saved conversations are partitioned and scoped per signed-in user (`owner:<oid>`) so cross-user and legacy unowned records cannot be listed, opened, updated, or deleted. | Partly covered | In the default configuration (`WORKBENCH_ENTRA_AUTH_ENABLED=false`), saved history is shared, not per-user, and poisoned content in shared history could reach another user. Even with Entra sign-in enabled, clients can still submit transcript data, so saved receipts are marked unverified ([conversations](lab-conversations.md)). |
| **ASI07 Insecure inter-agent communication** | In the live Lab, **Auto-Route** dispatches directly or in parallel (`multi`) to the four flagship specialists (three Hosted Agents plus one native Foundry Prompt Agent) by named Foundry endpoint with managed identity; optional custom coordinator profiles call specialists as bounded tools. There are no specialist-to-specialist calls, and tool wrappers accept only a completed, nonempty response ([architecture](architecture.md#agent-collaboration)). | Partly covered | Messages aren't signed, and each call relies on Foundry's transport and identity. Optional profile-based coordinator bindings need per-tool target checks ([trust boundaries](architecture.md#trust-boundaries)). |
| **ASI08 Cascading failures** | Four shared agent slots, 20 starts per minute, per-model request and token budgets, bounded deadlines, and no automatic model retry. A failed or timed-out call is reported as incomplete, never replaced ([failure and capacity boundaries](architecture.md#failure-and-capacity-boundaries)). | Partly covered | The limits are process-local and need one worker and one replica. There's no circuit breaker or shared admission control. |
| **ASI09 Human-agent trust exploitation** | Agents don't approve, deny, rank, or act. Structured-review schemas end with a human-review notice and keep missing evidence distinct from noncompliance ([review schema](../workbench/reviews.py)). A library agent isn't **Reviewed** until a person signs off its recorded answers ([scorecards](reference/library-scorecards.md)). | Partly covered | Confident, well-cited output can still be wrong, and nothing measures reviewer over-reliance. If any agent gains an action tool, add an approval step bound to that action. |
| **ASI10 Rogue agents** | Only curated and operator-created agents appear. Creation is off until an operator turns it on. The Lab calls named agent endpoints, not a browser-chosen model ([agent creation](agent-creation.md)). | Partly covered | There's no runtime behavior monitoring and no automatic kill switch. An operator can stop things by hand ([Stop everything fast](#stop-everything-fast)). Optional [agent monitoring](../terraform/monitoring/README.md) records metadata-only traces. |

## Traceability

The OWASP list doesn't include an audit requirement, but regulators and
incident responders ask for one.

| Record | What it shows | What it doesn't |
| --- | --- | --- |
| Lab request metadata in Log Analytics | That a request happened, when, and how it ended. | Prompt or answer content. |
| Optional agent traces in Application Insights | Metadata-only agent and tool activity. | Content, and it's off unless monitoring is deployed. |
| Specialist receipts | That a configured specialist call completed for this answer. | That the finding is true. |
| Saved conversations | What a person chose to save, and the checks run at the time. When opt-in Entra sign-in (`WORKBENCH_ENTRA_AUTH_ENABLED=true`) is enabled, records are owner-scoped with `created_by` metadata. | Anything tamper-evident. Clients can submit transcript data, and history is editable by its owner (or shared in default non-Entra mode). |

There's no immutable, tamper-evident audit ledger, and default deployments have
no end-user identity to attribute actions to;
opt-in Entra sign-in adds per-user identity and owner-scoped saved history
(verified live in the dev Lab during the [Entra sign-in rollout](https://github.com/michael-rechani/foundry-agent-accelerator/issues/278)).
Both user attribution and tamper-evident auditing are needed before confidential
data.

## Stop everything fast

Use this when spend is running away, an agent misbehaves, or the Lab shouldn't
be reachable. No single command or script stops everything, and nothing shuts
the Lab down when it's idle. Each step below stops one thing. Do them in this
order: stop new traffic, stop the agents, then cut off the models. You need
Azure rights on the resources, and these commands call Azure Resource Manager,
so they don't need the private network.

Placeholders come from Terraform outputs:

- Lab (`workbench/infra`): `resource_group_name` (`<lab-rg>`),
  `container_app_name` (`<lab-app>`), and `managed_identity_principal_id`
  (`<lab-principal-id>`) (`workbench/infra/main.tf:886-892`).
- Platform (`terraform/`): `resource_group_name` (`<foundry-rg>`),
  `foundry_account_name` (`<foundry-account>`), `foundry_project_id`
  (`<foundry-project-id>`), and `model_deployment_names`
  (`terraform/outputs.tf`).

Run `terraform -chdir=<root> output` to read them.

**Quickest first move: pause the Lab.** This keeps the Lab's pages and saved
chats up but makes it refuse new model turns and voice sessions ("The Lab is
paused by its owner"):

```powershell
az containerapp update -g <lab-rg> -n <lab-app> --set-env-vars WORKBENCH_PAUSED=true
```

That makes a new revision, so it takes about a minute. It needs no image rebuild
and no Terraform. Set it back to `false` to resume. The next `terraform apply`
puts back whatever `lab_paused` says, so set `lab_paused = true` in the Lab tfvars
to make it last. It doesn't stop agent creation or agents that already exist, so
keep going with the steps below. See
[Daily limits and the pause switch](lab-configuration-and-cost.md#daily-limits-and-the-pause-switch).

1. **Stop the Lab taking requests.** This turns off its ingress, so nobody can
   reach it:

   ```powershell
   az containerapp ingress disable -g <lab-rg> -n <lab-app>
   ```

   To also stop the container, deactivate its running revision. List revisions
   with the command in [Check the new revision](lab-release-and-rollback.md#4-check-the-new-revision),
   then:

   ```powershell
   az containerapp revision deactivate -g <lab-rg> -n <lab-app> --revision <revision-name>
   ```

   Don't use `--min-replicas 0` as a stop: a Container App with ingress starts
   again on the next request, and Terraform pins one replica
   (`workbench/infra/main.tf:739-740`).

2. **Stop new agents and voice sessions.** In the Lab tfvars set
   `agent_creation_enabled = false` and `voice_live_enabled = false`, then
   plan, review, and apply `workbench/infra`. This stops new creation only.
   Agents that already exist keep running and billing until you delete them.

3. **Stop the agents.** There's no script that stops all of them.
   - Agents created in the Lab: delete each from **Agent library** >
     **Published**. That needs the creation gate, and it calls
     `agents.delete(..., force=True)` (`workbench/agent_publisher.py:354`).
   - Flagship and hosted agents: delete the version in the Foundry portal, or
     call `client.agents.delete_version` (`hosted-agents/deployment.py:552`).
   - [Lab configuration and cost](lab-configuration-and-cost.md) notes that
     closing the tab or disabling creation doesn't stop an existing hosted
     runtime. Retire it to stop it.

4. **Cut off model traffic.** Pick one:
   - Delete a model deployment. Calls to it fail until you recreate it with
     `terraform apply` in `terraform/`:

     ```powershell
     az cognitiveservices account deployment delete -g <foundry-rg> -n <foundry-account> --deployment-name <deployment-name>
     ```

   - Remove the Lab's access to Foundry. This takes away the Foundry User role
     the Lab identity holds on the project (`workbench/infra/main.tf:462`):

     ```powershell
     az role assignment delete --assignee-object-id <lab-principal-id> --role 53ca6127-db72-4b80-b1b0-d745d6d5456d --scope <foundry-project-id>
     ```

     The role is the Foundry User built-in role. Azure role changes can take a
     few minutes to take effect.

5. **Reconcile with Terraform afterward.** Terraform owns the ingress, the
   replica count, and the role assignment, so the next `terraform apply` in
   `workbench/infra` puts them back, and in `terraform/` recreates a deleted
   deployment ([What causes Terraform drift](lab-release-and-rollback.md#what-causes-terraform-drift)).
   Decide first whether you want that. To restore ingress, run `terraform apply`
   rather than `az containerapp ingress enable`: the Azure CLI command has no
   option for the `jumpbox-only` source-subnet rule that Terraform sets
   (`workbench/infra/main.tf:704-716`).

For spend you can see coming, set limits instead of stopping late: model
limits and the optional budget alert are in
[Lab configuration and cost](lab-configuration-and-cost.md). The budget only
alerts.

## Known limitations

The same limits appear across the guides. This list collects them.

- **No sign-in by default.** In the default configuration
  (`WORKBENCH_ENTRA_AUTH_ENABLED=false`), the private network (or allowlisted
  Front Door) is the only access control and everyone with access shares saved
  records ([README](../README.md#scope-and-limitations),
  [SECURITY](../SECURITY.md#known-limitations)). Opt-in Microsoft Entra sign-in
  ([agent creation](agent-creation.md#microsoft-entra-sign-in-opt-in)) adds
  per-user sign-in, creator allowlists, `created_by` attribution, and
  owner-scoped saved conversations (verified live in the
  dev Lab during the [Entra sign-in rollout](https://github.com/michael-rechani/foundry-agent-accelerator/issues/278)),
  while created-agent setups remain shared across Lab users and each
  environment's Entra app setup and rollout require operator configuration.
- **Model-level controls can fail.** Instructions to treat evidence as
  untrusted lower the risk but don't remove it. OWASP's own guidance says
  prompt injection has no known fool-proof prevention.
- **Deployment-level guardrails have scope limits.** The repository-managed
  `lab-baseline` policy ([`terraform/guardrails.tf`](../terraform/guardrails.tf))
  configures `Medium`-threshold harm filters and direct `Jailbreak` blocking on
  the primary, additional, and Model Router deployments, and live checks in the
  dev Lab confirmed `model-router` binding, benign medical/injury handling, and
  `content_filtered` (`HTTP 400`) blocking of direct jailbreak and override
  prompts without unguarded fallback ([Foundry safety policy verification](https://github.com/michael-rechani/foundry-agent-accelerator/issues/482)).
  Filter enforcement still depends on model and region support, did not block an
  indirect attachment-footnote injection routed through the hosted coordinator
  (resisted at the instruction layer instead), doesn't automatically cover
  indirect prompt injection in retrieved documents or tool results, and doesn't
  replace human approval or tool authorization.
- **Offline tests don't show live behavior.** Offline checks don't establish
  model behavior, cloud connectivity, or RBAC ([demo handoff](demos.md#post-demo-handoff)).
- **Limits are process-local.** Request limits assume one worker and one
  replica ([architecture](architecture.md#failure-and-capacity-boundaries)).
- **Example data.** Template lookups return sample, read-only data and don't
  touch customer systems.
- **Sample, not product.** This isn't an official Microsoft product and has no
  support commitment.
- **Runner wake-up has one gate that is a script.** `deploy-lab.yml` doesn't
  start the private runner VM. The `start-runner` job in
  [record-library-answers.yml](../.github/workflows/record-library-answers.yml)
  does. It runs in the `lab-deploy` environment, which has no required
  reviewer, and signs in as the deploy identity. A script makes it wait for
  the `library-recording` reviewer first. See
  [permissions](permissions.md#grants-made-by-hand) and the
  [threat model](threat-model.md#6-the-self-hosted-runner).

## Supply-chain checks

| Check | Where | Notes |
| --- | --- | --- |
| Credential scan | `secrets` job in [validate](../.github/workflows/validate.yml) | Scans every commit with Gitleaks. See [credentials](credentials.md). |
| Python dependency audit | `python` and `evaluations` jobs in [validate](../.github/workflows/validate.yml) | `pip-audit` on both the combined install and the isolated evaluation dependency graph. |
| Static analysis | CodeQL default setup in the repository's security settings | Python, JavaScript and TypeScript, and Actions, scanned weekly and on changes. It isn't a workflow file, so it's configured in repository settings. |
| Dependency updates | [Dependabot](../.github/dependabot.yml) | Monthly, one grouped pull request per ecosystem. |
| Repository practices | [Scorecard workflow](../.github/workflows/scorecard.yml) | Weekly OpenSSF Scorecard. Results appear in the Security tab. |

## Closing gaps

Work that needs a decision, billable calls, or infrastructure is opened as a
GitHub issue when someone takes it on. The main candidates, in order:

1. Expand live adversarial and indirect-injection testing across
   **Auto-Route**, MCP/retrieval paths, optional custom coordinators, and every
   flagship template beyond the baseline `lab-baseline` probes already verified
   (the baseline is in the closed
   [Foundry safety policy verification](https://github.com/michael-rechani/foundry-agent-accelerator/issues/482) issue).
2. Exercise a separate live non-creator Microsoft Entra account alongside the
   verified creator rollout (see the closed
   [Entra sign-in rollout](https://github.com/michael-rechani/foundry-agent-accelerator/issues/278) issue),
   then add per-agent identities with least-privilege roles.
3. Decide on a tamper-evident audit record before any confidential data.
4. Add a per-call tool policy only if agents gain action tools.

## References

- [OWASP Top 10 for Agentic Applications 2026](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/)
- [Microsoft Agent Governance Toolkit](https://github.com/microsoft/agent-governance-toolkit):
  a public-preview runtime governance toolkit. This guide borrows its
  risk-to-control mapping approach. The repository doesn't depend on it.
- [AI Red Teaming Agent in Foundry](https://learn.microsoft.com/azure/ai-foundry/concepts/ai-red-teaming-agent)
- [Architecture](architecture.md#trust-boundaries) and
  [permissions](permissions.md)
- [Threat model](threat-model.md)
