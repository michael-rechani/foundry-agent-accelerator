# Deploy identities and GitHub environments

[Home](../../README.md) / [Infrastructure](../README.md) / Deploy identities

Creates the keyless Azure identities that GitHub workflows sign in with, their
narrow roles, and the GitHub environments and variables that use them. It
replaces `setup-deploy-identity.ps1`, `setup-runner-start.ps1` and
`setup-recording-identity.ps1`.

This is the only root that needs Microsoft Entra and GitHub admin rights.
Everything else needs Azure resource rights only, so run it separately, once per
subscription, and let a smaller group run the other roots.

## At a glance

| Setting | Value |
| --- | --- |
| Run after | The Lab root (`workbench/infra`) and the runner root, because the roles are scoped to their resources. |
| Run by | Someone who can create Entra app registrations, create role definitions and assignments on the Lab and runner resource groups, and administer the repository's environments. |
| Deploy identity | `gh-lab-image-deploy`. A federated credential for the `lab-deploy` environment only. No secret. |
| Deploy roles | Custom **Lab image deployer** (import an image, update the one Container App), **AcrPush** on the registry, and custom **Lab runner starter** (read and start one VM). |
| Recording identity | `gh-library-recording`, with Foundry User on the one Foundry account and a required reviewer on its environment. Optional. |
| GitHub | The `lab-deploy` and `library-recording` environments, limited to `main`, and the variables the workflows read. |
| Public resources | None. |

The recording identity uses keyless GitHub OIDC, but its account-scoped
[Foundry User](https://learn.microsoft.com/azure/role-based-access-control/built-in-roles/ai-machine-learning#foundry-user)
role also includes `Microsoft.CognitiveServices/accounts/listKeys/action` and
broad Foundry data actions; it is not inference-only. Verify the recording
workflow's project Responses API requirements and other consumers before
replacing or narrowing that role.

## Model retirement monitoring

Set `enable_model_retirement_check = true` in this root's ignored `dev.tfvars`
to enable the weekly check. The repository must be private with protected
`main`, Issues enabled, and GitHub Actions enabled. Configure `platform_state`
or set `foundry_resource_group_name` and `foundry_account_name` directly;
this check does not need a project endpoint. Do not make the monitoring
repository public: its issues contain deployment and model names.

The identity root creates a separate Entra app, service principal, and
ID-qualified federated credential for `model-retirement-read`, plus a
**Reader** assignment on the one Foundry account. It sets up that GitHub
environment with a `main`-only branch policy and the workflow's configuration.
The monitor makes no model calls, uses no Azure client secret, and needs no
access to Terraform state, project data, account keys, or Azure write permissions.
After the approved identity apply, dispatch **Check Foundry model retirements**
from `main` to verify OIDC access, or wait for the schedule.

## Terraform version

This root needs Terraform 1.16.4 or a later 1.16 patch. `winget install
Hashicorp.Terraform` now installs 1.17.x, which fails the pin. Install a 1.16.x
release from `releases.hashicorp.com` and check its SHA256 checksum first. The
[steps are in tool versions](../../docs/tool-versions.md#install-terraform-116).

## Deploy

1. Sign in to Azure with `az login`, and set `GITHUB_TOKEN` for this shell only.
   The token needs repository administration and environments access. It never
   goes in a file:

   ```powershell
   $env:GITHUB_TOKEN = gh auth token
   ```

1. Copy `backend.hcl.example` to an ignored `backend.hcl` and
   `dev.tfvars.example` to an ignored `dev.tfvars`. Fill in your values. Set
   `lab_state`, `runner_state` and `platform_state` so Terraform reads the names
   from those roots' outputs.

   To build `dev.tfvars` from your `az` session instead, run
   `./scripts/terraform/new-identity-tfvars.ps1`. It only reads from Azure, lists
   the values it could not find, and will not replace an existing file without
   `-Force`. It writes the names directly, so it also works when this machine
   cannot read the other roots' state.

   Never commit a local `backend_override.tf`. It is only for a machine that
   cannot reach a private state account, and git ignores it.

1. Run from this directory and review the saved plan before applying:

   ```powershell
   terraform init -backend-config=backend.hcl
   terraform plan -var-file=dev.tfvars -out=identity.tfplan
   terraform show identity.tfplan
   terraform apply identity.tfplan
   Remove-Item identity.tfplan
   ```

1. To test sign-in, dispatch **Deploy Lab image** with **Dry run** ticked. It
   pushes an image to the registry but never changes the Lab. Without that box,
   a dispatch can deploy an image, so follow the separately approved
   [staged rollout](../../docs/lab-release-and-rollback.md#deploy-a-new-image-from-github-actions)
   and establish an approved private-runner bootstrap first. Steps are in
   [Check the workflow with a dry run](../../docs/lab-release-and-rollback.md#check-the-workflow-with-a-dry-run).
   Inspect the live federated credential and environment branch restriction
   before a rollout; an environment-based OIDC subject does not itself encode
   the branch.

The runner-starter role is scoped to one VM, but the **same deploy identity**
also has Lab deployment and registry-push roles. It is not a start-only
identity. A hosted bootstrap exception or a distinct start-only identity would
need separate approval and a live effective-permission review; neither is
authorized by this configuration.

`recording_reviewer_user_ids` takes numeric GitHub user IDs. Read yours with
`gh api user --jq .id`. Library recording is billable when it runs, so the plan
fails until at least one reviewer is set. Set `enable_library_recording = false`
to skip it.

## Adopt identities the old scripts created

The scripts used the same names, and `prevent_duplicate_names` makes a second
copy fail instead of appearing beside the old one. Import what exists before the
first apply. Imports change only Terraform state.

```powershell
terraform import -var-file=dev.tfvars azuread_application.deploy "/applications/<application-object-id>"
terraform import -var-file=dev.tfvars azuread_service_principal.deploy "/servicePrincipals/<service-principal-object-id>"
terraform import -var-file=dev.tfvars azuread_application_federated_identity_credential.deploy "<application-object-id>/federatedIdentityCredential/<credential-id>"
terraform import -var-file=dev.tfvars azurerm_role_definition.deployer "<role-definition-resource-id>|<lab-resource-group-id>"
terraform import -var-file=dev.tfvars azurerm_role_definition.runner_starter "<role-definition-resource-id>|<runner-vm-id>"
terraform import -var-file=dev.tfvars 'azurerm_role_assignment.deployer["registry"]' "<role-assignment-id>"
```

Do the same for the other role assignments, the recording identity and the GitHub
environments (`github_repository_environment` imports as
`<repository>:<environment>`). For the environment variables, see
[Moving to a new tenant](#moving-to-a-new-tenant--variables-already-exist). Run
`terraform plan` afterward. It must show no changes, or only the differences you
expect.

## Moving to a new tenant / variables already exist

If the `lab-deploy` and `library-recording` environments already hold variables
from an old tenant, apply fails with `409 ... already exists` on each
`github_actions_environment_variable`. Import the variables before the first
apply. The import id is `<repo>:<environment>:<NAME>`, with the repository name
only, for example `foundry-agent-accelerator:lab-deploy:AZURE_CLIENT_ID`.

| Environment | Variable names (from `github.tf`) | Address in state |
| --- | --- | --- |
| `lab-deploy` | `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP`, `LAB_REGISTRY`, `LAB_CONTAINER_APP`, `LAB_RUNNER_VM`, `LAB_RUNNER_RESOURCE_GROUP` | `github_actions_environment_variable.deploy["<NAME>"]` |
| `library-recording` | `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `FOUNDRY_PROJECT_ENDPOINT` | `github_actions_environment_variable.recording["<NAME>"]` |

```powershell
terraform import -var-file=dev.tfvars 'github_actions_environment_variable.deploy["AZURE_CLIENT_ID"]' 'foundry-agent-accelerator:lab-deploy:AZURE_CLIENT_ID'
```

To get every command at once, run the helper from the repository root. It reads
the names from `github.tf` and only prints by default:

```powershell
./scripts/terraform/import-identity-github-variables.ps1
```

Add `-Run` to run the imports from this directory. It skips variables already in
state. Use `-SkipRecording` if `enable_library_recording` is `false`, and
`-Repository`, `-DeployEnvironment` or `-RecordingEnvironment` if your names
differ. Run it where you run the apply, after `terraform init`, with
`GITHUB_TOKEN` set. Imports change only Terraform state.

Then run `terraform plan`. A variable that holds an old value shows an in-place
update to the new one. Review that, then apply.

## Test without Azure or GitHub

From the repository root:

```powershell
terraform -chdir=terraform/identity init -backend=false
terraform -chdir=terraform/identity validate
terraform -chdir=terraform/identity test
python -m unittest discover -s scripts/terraform/tests -t scripts/terraform -p test_identity_validation.py -v
```

The native `terraform/identity/tests/identity.tftest.hcl` suite and its isolated
Python runner plan with test providers and scrubbed environment variables.
They check the identity trust, scoped roles, GitHub branch restrictions,
recording approval and disabled-recording behavior without creating Azure or
GitHub resources.
