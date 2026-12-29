# Operator scripts

[Home](../README.md) / Scripts

These scripts install tools, prepare local deployment inputs, and help operate
the private Foundry platform. For a new deployment, start with
[Zero to your first agent reply](../docs/zero-to-first-reply.md); use the
root [`deploy.ps1`](../deploy.ps1) for the staged deployment.

| Script | When to use it |
| --- | --- |
| [`start_local_preview.py`](start_local_preview.py) | Build and open the [local Lab preview](../workbench/README.md#local-development) without Azure. |
| [`install-tools.ps1`](install-tools.ps1) | Install the tools listed in [Tool versions](../docs/tool-versions.md). |
| [`check-subscription.ps1`](check-subscription.ps1) | Check, read-only, whether a subscription can host the Lab before any inputs exist: tools, Azure roles, Entra app-registration rights, region, providers, service availability and Model Router quota. It reports PASS, WARN or FAIL with a fix. |
| [`prepare-fresh-install.ps1`](prepare-fresh-install.ps1) | Write ignored Terraform inputs for a confirmed new installation, after bootstrap. It does not call Azure or deploy resources. |
| [`migrate-platform-state.ps1`](migrate-platform-state.ps1) | Move fresh-install platform state to its private backend in an approved maintenance window. Follow the [migration runbook](../terraform/README.md#migrate-fresh-install-platform-state). |
| [`terraform/check_model_retirements.py`](terraform/check_model_retirements.py) | Read deployment and catalog metadata, or check saved JSON offline. See [Model retirement and quota](../docs/model-retirement-and-quota.md#check-for-retirements). |
| [`terraform/`](terraform/) | Runner and identity setup helpers, plus Terraform regression tests. See the [runner](../terraform/runner/README.md) and [identity](../terraform/identity/README.md) guides. |

Build, smoke-test, and image scripts for the app live in
[`workbench/scripts/`](../workbench/scripts/).
