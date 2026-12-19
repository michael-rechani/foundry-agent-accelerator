# Read-only runner planning access

[Home](../../README.md) / [Infrastructure](../README.md) / Runner plan access

This ARM-only root adopts exactly three **Reader** assignments for the dedicated
[GitHub OIDC state identity](../github-state-access/README.md): the existing
runner resource group, management VNet and management NAT gateway. It grants no
Azure writes, Graph permissions, GitHub administration, secrets access or rights
to the ambient runner VM identity. It owns neither the shared network nor the
identity itself. Its state is `ai-foundry/runner-plan-access-dev.tfstate`.

The separate root avoids requiring tenant/repository administration credentials
for an ordinary Azure plan. Adoption of the original Entra/GitHub/blob-role
resources remains in `terraform/github-state-access` and is tracked in [#389](https://github.com/michael-rechani/foundry-agent-accelerator/issues/389) (private Terraform state backend).

## Approved initial setup

An authorized administrator can run
[`configure-runner-plan.ps1`](../../scripts/terraform/configure-runner-plan.ps1)
with explicit subscription, principal, runner and management network arguments
and `-ApproveReaderGrants`. Review those scopes first. The script inventories
existing VM, subnet, shutdown and private HTTPS settings; it creates only missing
Reader assignments and records their IDs plus non-secret inputs in the existing
reviewed `terraform-state` environment's `TF_RUNNER_PLAN_CONFIG` **secret**.
Although these inputs contain no credential, storing the JSON as a variable
would expose it in GitHub's automatic step-environment logging. The setup removes
the old unmasked variable after saving its masked replacement.
It never connects to the private backend or writes state. Reruns reuse existing
exact-scope assignments. No operator credentials are copied to GitHub.

## Runner-only state adoption and verification

The one-off runner reconciliation workflow used to import the three Reader
assignments and persist refreshed runner state was retired after completing the
reviewed rollout runs recorded under [Lab evidence](#lab-evidence) below.

These grants cover **planning and guarded state-only writes**, not permission
to deploy infrastructure. They do not start a VM, touch the platform root,
or revoke the jumpbox exception. The broader deployment permission design and
administrative-root adoption remain in [#393](https://github.com/michael-rechani/foundry-agent-accelerator/issues/393) (one `deploy.ps1` for every stage).

## Lab evidence

The approved first main run after [#486](https://github.com/michael-rechani/foundry-agent-accelerator/issues/486) (guarded private-runner state reconciliation) imported the three Reader assignments,
verified three persisted instances and passed a fresh no-change plan. Its full
runner plan rejected a format-only backend NSG difference without applying it.
The source now matches Azure's single-address representation while retaining
plural support for multiple approved endpoints. Bootstrap configuration is
masked because GitHub automatically logs ordinary step-environment variables;
the first run's unmasked configuration-only log was removed.

Latest full-runner verification and remaining acceptance are recorded in
[#389](https://github.com/michael-rechani/foundry-agent-accelerator/issues/389) and
[#318](https://github.com/michael-rechani/foundry-agent-accelerator/issues/318). The original Entra/GitHub/blob-role root is still a separate adoption
task; these Reader imports do not silently adopt it or grant deployer rights.
