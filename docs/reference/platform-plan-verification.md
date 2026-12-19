# Platform plan verification

[Home](../../README.md) / [Docs](../README.md) / [Diagnostics, alerts, and caching](../lab-diagnostics.md) / Platform plan verification

This maintainer reference documents the manual, approval-gated GitHub Actions
verification workflows that inspect OIDC identity claims and historical
platform-input candidates on protected `main` without running a Terraform plan
or apply. For customer-facing runtime diagnostics, alerts, and browser caching,
see [Lab diagnostics, alerts, and caching](../lab-diagnostics.md).

## In this guide

- [Platform plan identity claim preview](#platform-plan-identity-claim-preview)
- [Historical platform-input candidate](#historical-platform-input-candidate)

## Platform plan identity claim preview

The manual **Check platform plan OIDC claims** workflow runs only on protected
`main` and the private Lab runner, after `platform-plan-read` environment
approval. It uses no checkout, Azure identity, protected input, or Terraform
state. It reads public repository metadata and requests a GitHub OIDC assertion
with a fresh random preview-only audience over direct HTTPS without redirects or
proxies. The requested audience is not an Azure token-exchange audience.

The assertion is decoded in memory and only fixed issuer, audience, subject,
repository-binding, and lifetime categories are printed. An ID-qualified
subject and matching claims are required for success; a name-only subject or
unexpected claims fail the check. No assertion, request token, repository IDs,
or response contents are printed or saved.

This is a claim preview over HTTPS, not JWT signature verification, proof that
an Azure token-exchange audience or federated credential works, effective Azure
authorization, or proof of private-runner host isolation. The environment is
main-only and has a required reviewer, but self-approval is allowed. Repository
administrators can change environment protections; verify the live administrator
bypass setting before relying on an approval.
Do not treat this check as authority to run a Terraform plan or apply.

## Historical platform-input candidate

The manually dispatched **Check historical platform input candidate** workflow
checks the historically documented `ai-foundry/dev.tfvars.json` candidate in
the private state backend. This location comes from old issue comments and has
not been verified live. The check runs only from protected `main`, on the
private Lab runner, after `terraform-state` environment approval; it uses the
existing masked Lab configuration and GitHub OIDC identity.

The workflow makes one blob HEAD request and prints only
`candidate_platform_input=present` or `candidate_platform_input=absent`.
An unexpected or ambiguous response fails the check. It does not list blobs,
read the candidate contents or state, invoke Terraform, acquire a lease, start a
VM, or change Azure or GitHub configuration. A present result establishes only
that this candidate existed at that instant, not that it is canonical, current,
valid, or suitable for a plan. An absent result rules out only this exact
candidate at that instant; it does not rule out other locations. No live check
is implied by adding this workflow.

The separate **Compare historical platform input candidate** workflow is also
manual, main-only and approval-gated. Its workflow-owned isolated Python
bootstrap fetches four fixed source files at the exact workflow commit over
HTTPS without proxies or redirects, verifies their pinned hashes, and loads
them in memory; it does not check out the persistent workspace. A context or
source verification or loading failure stops the check with the fixed
`source_verification` category. An exception while invoking the verified module
stops it with the fixed `unexpected` category instead; neither path prints
exception details or a traceback. CI checks
the pins against the committed sources, so changes to those sources require
updating the pins.

This mitigates reuse of an existing checkout; it does not isolate a persistent
host, its Python runtime, Docker, credentials, or other same-UID processes.
The runner and its global configuration remain part of the trust boundary.
The workflow reads only the candidate and platform state into memory, and
checks their blob versions and lock metadata before and
after comparison. It requires the candidate's explicit subscription and
deployment principal to match the approved subscription and the persisted
Foundry User assignment scoped to the state-recorded project and account. It
requires the candidate's enabled jumpbox OS disk identity to match the
state-recorded jumpbox disk and the candidate's disk intent to specify
`Premium_LRS`; the state disk tier is not compared. A successful
`candidate_platform_comparison=matched` is limited to these attributes and
the observed snapshots; it does **not** establish current canonical authority,
validate all inputs, or prove that infrastructure matches desired disk intent.
Missing or ambiguous information, a mismatch, a lock or changing versions
fails closed. It does not list blobs, write Azure resources, acquire leases, or
invoke Terraform. Failure output uses generic identity pin, input mismatch,
protected state invalid, snapshot instability, read failure, secret-read review
required or unexpected categories
without revealing values. Multiple independent blockers may be reported.
Protected state failures distinguish the envelope, resource inventory, account
and project outputs, role representation, role scope mismatch, and disk
representation, without printing their contents. An unclassified state failure
remains generic.
Disk failures use fixed categories for missing or duplicate resources, instance
shape and selection, body shape, and each required nested object or identity
being absent or of the wrong type. These report shape only, never field values;
they do not diagnose disk health or establish the correct representation.
The comparison also accepts a strictly validated Terraform dynamic-value
wrapper around an object body. It rejects ambiguous wrappers and type/value
disagreement as `disk_dynamic_invalid`, then applies the same disk identity
checks; it does not compare the persisted disk tier. This representation is
supported by [AzAPI 2.12's dynamic body schema](https://github.com/Azure/terraform-provider-azapi/blob/v2.12.0/docs/resources/resource.md)
and Terraform's [instance encoding](https://github.com/hashicorp/terraform/blob/v1.16.6/internal/states/instance_object.go)
using [cty dynamic serialization](https://github.com/zclconf/go-cty/blob/v1.18.1/cty/json/marshal.go).
These sources establish a possible encoding, not the encoding of any particular
private state. Unsupported or malformed descriptors fail closed.
The secret-read category checks only whether the reference is non-null; it
does not inspect the reference or access a secret. No run is implied by adding
this workflow. A separate generic category indicates only whether a Router
override key is absent or explicitly present, including null; it does not
inspect the override or establish its Terraform-resolved value.

After stable snapshots and a successful comparison, the workflow additionally
reports `candidate_storage_inventory` and `candidate_apim_inventory` as
`present`, `absent`, or `ambiguous`. These describe active, non-deposed
`azurerm_storage_account` and `azurerm_api_management` managed instances in
the whole recorded state, including child modules; they do not include other
Terraform types that might represent the same Azure resources and never report
counts or identities. Malformed, duplicate, deposed, or otherwise
ambiguous resource or instance envelopes produce `ambiguous`, not `absent`.
`candidate_pinned_secret_read` uses the same three categories for the
candidate's optional jumpbox secret reference and its pinned-version shape;
it does not fetch a secret. The categories are also reported when the only
comparison blocker is secret-read review. Other comparison failures suppress
them, and changed or locked snapshots take precedence over all results.
An invalid internal result fails with a fixed category rather than reporting
a successful comparison without its inventory.

Inventory is a snapshot of recorded instances, not a prediction of resources or
data actions a future plan may evaluate, proof of effective permissions, or
evidence that a broader plan is safe. Provider refresh behavior, a separate
plan identity and trust boundary, and the full dependency graph remain subject
to review in [#534](https://github.com/michael-rechani/foundry-agent-accelerator/issues/534) (fail-closed private platform plan design). The paused disk-tier decision in [#485](https://github.com/michael-rechani/foundry-agent-accelerator/issues/485) is unchanged.

## Related content

- [Lab diagnostics, alerts, and caching](../lab-diagnostics.md)
- [Deploy the Lab](../lab-deployment.md)
- [Documentation index](../README.md)
