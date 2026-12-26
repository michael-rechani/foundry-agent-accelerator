# GitHub-only Terraform state access

[Home](../../README.md) / [Infrastructure](../README.md) / State access

This root defines a dedicated Microsoft Entra application and service principal,
GitHub OIDC trust, a narrow blob data role, and the `terraform-state` GitHub
environment. It does not own the shared storage account, container, endpoint or
DNS zone. It grants no infrastructure deployment or role-assignment permissions.
This root does not manage the runner VM identity or any state grant that
bootstrap gives it through `state_contributor_object_ids`.

The default state writer is a GitHub job on the private runner. Any non-GitHub
maintenance writer, including the jumpbox, requires an explicitly documented
exception. Network access alone does not grant state access.

## Temporary maintenance writers

The owner must approve and record the named operator's Entra object ID, exact
container and state keys, purpose, private host, start and expiration time, and
who will revoke the grant. Keep those details in a protected change record, not
in public GitHub. Prefer a time-bound **Storage Blob Data Contributor** grant
at the existing container, not the storage account, resource group or
subscription. This built-in grant covers all blobs in that container, so
review that scope explicitly. If expiry is not enforced automatically, name
the person responsible for removing it at the deadline. The blob role does not
grant any of the Azure management permissions needed for Terraform plans or
deletes; review those separately. Do not enable a public endpoint or use
storage keys.

- **Fresh-install migration:** The approved private-host operator writes the
  new platform key once and verifies it using the
  [platform migration runbook](../README.md#migrate-fresh-install-platform-state).
  Include any subsequent stages run before a runner is available in the approved
  window, or stop after migration. Revoke the temporary grant once the runner
  is verified, or at the approved expiry if sooner.
- **Full teardown:** A named operator takes over before the private runner is
  removed. Prove access, stop runner jobs and revoke the runner grant, use the
  temporary grant for the remaining remote roots, then revoke it once bootstrap
  has been safely moved to local state. See
  [teardown state handoff](../../docs/remove-the-lab.md#hand-off-state-before-removing-the-runner).

## Configuration and approval

Supply `subscription_id`, the existing `storage_account_id`, `container_name`,
approved `private_endpoint_ip`, and `reviewer_user_ids` (GitHub numeric IDs) in
protected inputs (and optionally `role_definition_name` if another storage account
in the same tenant already uses the default `"Lab Terraform state blob operator"`
role name). The GitHub owner must be a personal account, matching this
repository's existing ID-qualified OIDC subject convention. No client secret is
created. The provider uses operator credentials only for provisioning identity,
RBAC and GitHub settings; do not copy those credentials to the runner.

The custom role allows only blob read/write/delete/add and container metadata
read. Its assignment is at the existing container, with an ABAC condition
restricting blob paths and list prefixes to `ai-foundry/`. It cannot change or
delete containers, storage settings, networking or infrastructure. Terraform
workspace keys outside that prefix are not authorized.

Only `main` can use the `terraform-state` environment, and each job requires a
reviewer. An owner may review their own manually dispatched check; this is still
an explicit approval rather than an automatic deployment. Nothing grants this
identity permissions through the runner's always-available managed identity.

Configure `state_backend_private_endpoint_ips` in the runner's protected inputs
to allow only TCP 443 to the existing blob private endpoint. Preserve the
registry and Foundry input lists and all deny rules. Use the existing management
VNet's private DNS/peering; do not add a public storage exception or a new backend.

## Verification and security boundaries

The one-off connectivity probe and November 2026 private-rollout plan
diagnostic workflows that exercised this identity were retired after completing
their reviewed rollout runs (see [Current Lab rollout](#current-lab-rollout)
below for the historical evidence).

Blob connectivity and lease verification prove backend access and locking,
**not** permission to deploy Terraform-managed infrastructure. Locked AzureRM
Terraform plans acquire state-blob leases and write temporary lock metadata,
which can create retained blob versions and change ETags under the storage
account's retention policy even when state contents are unchanged.

The separately approved
[runner planning path](../runner-plan-access/README.md) adds only three scoped
Reader grants without infrastructure-write permissions. Do not add deployment
permissions to this identity silently, and do not remove the jumpbox exception
until the intended replacement has been verified, unless explicitly directed to
revoke it anyway.

## State adoption

For initial setup, an approved administrator may create the exact identity,
environment and access grant using management APIs because a runner without
backend access cannot bootstrap its own remote state. Such provisioning does
not authorize a non-runner to write Terraform state.

Import those resources from a separately approved GitHub Terraform job into a
dedicated `ai-foundry/state-access-dev.tfstate` key before applying this root.
Use `terraform import` addresses matching `main.tf`, including each
`github_actions_environment_variable.state` instance. Inventory existing IDs
privately; do not recreate or duplicate the app/role/environment or publish
protected inputs and plans. State adoption and the eventual infrastructure deployment identity are separate,
approved steps. A connectivity check alone does not prove either one.

## Current Lab rollout

The approved private backend HTTPS rule and the resources in this root were
configured through management APIs during the maintainers' rollout. Private-only DNS and
certificate-validated HTTPS were verified from the actual Linux runner without
reading or writing state. No jumpbox startup, disk change, public exception or
grant to the runner VM identity was involved.

The connectivity workflow ([PR #484](https://github.com/michael-rechani/foundry-agent-accelerator/pull/484)) is merged. Its approved main run
[41948909763](https://github.com/michael-rechani/foundry-agent-accelerator/actions/runs/41948909763)
passed private DNS, OIDC, namespace isolation and disposable-blob lease checks
on the actual runner. No Terraform state contents were read or changed by it.
It isn't permitted on a PR branch.
The new access resources are defined in this root. This page doesn't record that
they were imported into Terraform state, so check state before you plan. The runner's next reviewed plan must also retain
`state_backend_private_endpoint_ips` and the existing registry/Foundry inputs
so an inline-NSG apply does not remove any live exceptions. The issues that
tracked these adoption tasks are closed: the
[private state backend issue](https://github.com/michael-rechani/foundry-agent-accelerator/issues/389)
was merged into the
[one `deploy.ps1` issue](https://github.com/michael-rechani/foundry-agent-accelerator/issues/393),
and the [runner NSG issue](https://github.com/michael-rechani/foundry-agent-accelerator/issues/318)
was completed. The jumpbox permission-removal condition is still not met by this
check: a connectivity identity is not a verified Terraform infrastructure deployer.
