# Tool versions and upgrades

[Home](../README.md) / [Docs](README.md) / Tool versions

Check only the tools your task needs. Reading docs, preparing sample inputs,
and running offline tests need no Azure sign-in or Microsoft Entra setup, and
local tests don't need `azd`.

Two jobs need two different sets of tools: running the Lab on your own computer,
and deploying it to Azure. Install the first set to look at the Lab. Install the
second only when you are ready to deploy ([zero to first reply](zero-to-first-reply.md)).

## What you need

### Run the Lab on your computer (preview)

The preview needs no Azure sign-in and makes no model calls
([Local development](../workbench/README.md#local-development)).

| Tool | What it needs | Where the pin comes from |
| --- | --- | --- |
| Python | The backend ran on Python 3.12 when checked on 2026-12-19: `pip install -r workbench/requirements.txt` succeeded and `/healthz` answered 200. Python 3.14 is what CI, the dev container and the Lab image use, so prefer it if you can. | [`validate.yml`](../.github/workflows/validate.yml), [`workbench/Dockerfile`](../workbench/Dockerfile) |
| Node.js | 22.12 or later. That is the floor in the `engines` fields of [`package-lock.json`](../workbench/frontend/package-lock.json) (`^20.19.0 \|\| >=22.12.0`). CI and the image use Node 24. Run `npm ci` against the lockfile, not an unpinned install. | `workbench/Dockerfile` (first line), [`validate.yml`](../.github/workflows/validate.yml) |

Only Node 24 is exercised by CI. If `npm ci` or the build fails on another
release, use Node 24.

### Deploy to Azure

| Tool | What it needs | When you need it |
| --- | --- | --- |
| Terraform | **1.16.4 or a later 1.16 patch, not 1.17.** Each root's `required_version` is `~> 1.16.4` ([`terraform/versions.tf`](../terraform/versions.tf)), CI uses 1.16.4, and `deploy.ps1 -Stage preflight` rejects anything else. Provider lockfiles are committed for every Terraform root, with hashes for `linux_amd64`, `windows_amd64`, `darwin_arm64`, and `linux_arm64`. On Windows on Arm, use an `amd64` Terraform build because some providers have no `windows_arm64` build. | Every deploy stage. [Install it below](#install-terraform-116). |
| PowerShell | 7 (`pwsh`), no patch pinned. Windows PowerShell 5.1 isn't supported (`deploy.ps1` starts with `#Requires -Version 7.0`). | `deploy.ps1` and the repository scripts. |
| Azure CLI | No minimum pinned. Use an organization-approved current release. | Sign-in, plus the provider and quota checks in preflight. |
| Python | A working interpreter on `PATH`. Hosted-agent publishing is documented against Python 3.14 ([private deployment](private-deployment.md#1-confirm-prerequisites)). The `verify` and `agents` stages haven't been tested on other versions. | Only the `verify` and `agents` stages. |
| Docker | No engine version pinned. Linux `amd64` builds. | Only the `image` stage: preflight fails without `docker` when `image` is selected, and the build must run from a host that reaches the private registry ([`workbench/scripts/build.ps1`](../workbench/scripts/build.ps1)). Not needed for UI or Python tests. |
| GitHub CLI | Signed in with repository admin rights, or a `GITHUB_TOKEN`. | Only the opt-in `identity` stage. |

## Check your tools

Run `./scripts/install-tools.ps1 -Check`. It lists Terraform, PowerShell 7,
Azure CLI, Python, Node.js, Docker and GitHub CLI, with the version it found and
what each is for. It changes nothing, and it flags a Terraform outside 1.16.4 to
1.16.x as `WRONG VERSION`.

To check by hand, run `terraform version`, `python --version`,
`node --version`, `$PSVersionTable.PSVersion` and, when you need them,
`az version` and `docker version`. A full executable path avoids a stale Windows
PATH or a different Python. Python Terraform test suites honor `TERRAFORM_BIN`,
and PowerShell helpers accept `-TerraformCommand`.

Don't lower a pin to make an older local tool pass.

## Install Terraform 1.16

`winget install Hashicorp.Terraform` now installs 1.17.x, which fails the
`~> 1.16.4` pin (`Unsupported Terraform Core version`). This is the one place
that explains how to get a 1.16 release. Other pages link here.

### Option 1: the install script

```powershell
./scripts/install-tools.ps1 -WhatIf   # shows the download and folder, changes nothing
./scripts/install-tools.ps1           # installs 1.16.4
./scripts/install-tools.ps1 -TerraformVersion 1.16.5   # any 1.16 patch from 1.16.4 up
```

[`scripts/install-tools.ps1`](../scripts/install-tools.ps1) downloads the zip
and HashiCorp's `SHA256SUMS` file from `releases.hashicorp.com`, stops without
installing if the checksum differs, and unpacks `terraform` into
`~/.foundry-agent-lab/tools/terraform/<version>/` (override with `-InstallRoot`).
It needs no administrator rights. It doesn't change `PATH`, the registry or
any system folder, and running it again for the same version does nothing.
It picks the zip for your OS and CPU (Windows, Linux or macOS; x64 or Arm64).
On Windows on Arm it installs the `amd64` build, because some providers have no
`windows_arm64` build. It has only been run on Windows. It prints the lines to use the new binary
(see [Use it](#use-it)).

### Option 2: by hand

Pick any 1.16 patch from 1.16.4 up and the zip that matches your system (for
example `windows_amd64` (also for Windows on Arm), `linux_amd64`, `darwin_arm64`). This
example uses Windows PowerShell 7 on x64.

```powershell
$version = '1.16.4'
$zip = "terraform_${version}_windows_amd64.zip"
$base = "https://releases.hashicorp.com/terraform/$version"
Invoke-WebRequest "$base/$zip" -OutFile $zip
Invoke-WebRequest "$base/terraform_${version}_SHA256SUMS" -OutFile "terraform_${version}_SHA256SUMS"

$expected = ((Get-Content "terraform_${version}_SHA256SUMS" | Where-Object { $_ -like "*  $zip" }) -split '\s+')[0]
$actual = (Get-FileHash $zip -Algorithm SHA256).Hash
if (-not $expected -or $actual -ne $expected) { throw 'Checksum does not match. Do not use this file.' }

Expand-Archive $zip -DestinationPath '<folder-for-terraform-1.16>'
```

Stop if the check fails and download again. HashiCorp also publishes a signature
for the checksum file (`terraform_<version>_SHA256SUMS.sig`) if you want to
verify that too.

### Use it

Put the folder that holds `terraform` first on your `PATH` for the session, or
remove the 1.17 install:

```powershell
$env:PATH = '<folder-for-terraform-1.16>' + [IO.Path]::PathSeparator + $env:PATH
terraform version   # must show 1.16.x
```

You can also pass the full path: `TERRAFORM_BIN` for the Python test suites, or
`-TerraformCommand` on `deploy.ps1` and the other PowerShell helpers. Setting
`PATH` also covers the `terraform` commands you type yourself.

## Upgrade

After pulling an update:

1. Recreate or update the affected Python environment.
2. Rerun `npm ci` when the frontend lock changes.
3. Initialize each Terraform root. Each root's committed lockfile pins provider
   versions and hashes. Use `init -upgrade` only for an intentional, reviewed
   provider or module update, and then refresh the lockfile hashes for every
   platform ([State](../terraform/README.md#state)).
4. Review SDK and API compatibility, lockfile and image-digest changes, and the
   [automated checks](../README.md#automated-checks) together.

A package-mirror 404 or TLS failure is an installation problem, not a reason to
rewrite the lockfile. Use an approved source or exact-pin CI, and disclose any
local version differences.

Passing offline checks isn't a deployment acceptance test. A private rollout or
billable live check still needs separate approval.

For version, import, and dependency-install failures, see
[tools and dependencies troubleshooting](lab-diagnostics.md#tools-and-dependencies).
